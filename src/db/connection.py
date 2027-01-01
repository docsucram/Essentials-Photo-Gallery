"""
Dual-Database SQLite Engine (catalog.db & thumbnails.db).
Manages thread-local WAL connections, PRAGMA tuning, and schema initialization.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Generator
from pathlib import Path

from src.utils.paths import get_schema_path

logger = logging.getLogger(__name__)

# WLPG-clean writable metadata format SQL predicates (shared with CatalogRepository)
EMBEDDED_EXT_SQL = "('jpg','jpeg','jfif','png','webp')"  # lossless in-file XMP (JPEG APP1, PNG iTXt, WebP XMP chunk)
JPEG_EXT_SQL = EMBEDDED_EXT_SQL
EXIFTOOL_EXT_SQL = "('heic','heif','avif','jxl','tif','tiff','dng','mp4','mov','m4v')"
JPEG_AND_RAW_EXT_SQL = (
    "('jpg','jpeg','jfif','png','webp','dng','raf','cr2','cr3','crw','nef','arw','orf','ori','rw2','rwl',"
    "'pef','srw','3fr','iiq','kdc','mrw','nrw','sr2','srf','x3f','gpr')"
)
_BASE_WRITABLE_MEDIA_ROW_SQL = (
    f"COALESCE(is_video, 0) = 0 AND LOWER(LTRIM(COALESCE(ext, ''), '.')) IN {JPEG_AND_RAW_EXT_SQL}"
)
WRITABLE_MEDIA_ROW_SQL = (
    f"({_BASE_WRITABLE_MEDIA_ROW_SQL} "
    f"OR LOWER(LTRIM(COALESCE(ext, ''), '.')) IN {EXIFTOOL_EXT_SQL})"
)
SET_DIRTY_IF_WRITABLE_SQL = (
    f"metadata_dirty = CASE WHEN {WRITABLE_MEDIA_ROW_SQL} THEN 1 ELSE metadata_dirty END"
)


def read_write_raw_sidecars_pref() -> bool:
    """Reads QSettings('EssentialsPhotoGallery', 'EssentialsPhotoGallery') metadata/write_raw_sidecars (default False)."""
    try:
        from PySide6.QtCore import QSettings

        return bool(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("metadata/write_raw_sidecars", False, type=bool))
    except Exception:
        return False


def fetch_writable_dirty_media_ids(
    engine: DualDatabaseEngine,
    limit: int = 50,
    *,
    write_raw_sidecars: bool | None = None,
    exiftool_available: bool | None = None,
) -> list[int]:
    """Clears legacy dirty flags on catalog-only formats and returns up to `limit` writable dirty media IDs."""
    from src.core.exiftool_service import ExifToolService

    allow_raw = read_write_raw_sidecars_pref() if write_raw_sidecars is None else bool(write_raw_sidecars)
    et_avail = ExifToolService.is_available() if exiftool_available is None else bool(exiftool_available)
    ext_sql = JPEG_AND_RAW_EXT_SQL if allow_raw else JPEG_EXT_SQL
    cond = f"(COALESCE(m.is_video, 0) = 0 AND m.width IS NOT NULL AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN {ext_sql})"
    if et_avail:
        cond = f"({cond} OR ((m.width IS NOT NULL OR COALESCE(m.is_video, 0) = 1) AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN {EXIFTOOL_EXT_SQL}))"

    non_writable_sql = WRITABLE_MEDIA_ROW_SQL if et_avail else _BASE_WRITABLE_MEDIA_ROW_SQL
    conn = engine.catalog_conn()
    has_non_writable = conn.execute(
        f"SELECT 1 FROM media WHERE metadata_dirty = 1 AND COALESCE(is_missing, 0) = 0 AND NOT ({non_writable_sql}) LIMIT 1;"
    ).fetchone()
    if has_non_writable is not None:
        with engine.write_lock:
            conn.execute(
                f"""
                UPDATE media SET metadata_dirty = 0
                WHERE metadata_dirty = 1
                  AND COALESCE(is_missing, 0) = 0
                  AND folder_id IN (SELECT id FROM folders WHERE COALESCE(volume_offline, 0) = 0)
                  AND NOT ({non_writable_sql});
                """
            )
            conn.commit()
    rows = conn.execute(
        f"""
        SELECT m.id
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE m.metadata_dirty = 1
          AND COALESCE(m.is_missing, 0) = 0
          AND COALESCE(f.volume_offline, 0) = 0
          AND {cond}
        LIMIT ?;
        """,
        (limit,),
    ).fetchall()
    return [int(r["id"]) for r in rows]


def count_writable_dirty_media(
    engine: DualDatabaseEngine,
    *,
    write_raw_sidecars: bool | None = None,
    exiftool_available: bool | None = None,
) -> int:
    """Returns the count of sync-eligible writable dirty media rows."""
    from src.core.exiftool_service import ExifToolService

    allow_raw = read_write_raw_sidecars_pref() if write_raw_sidecars is None else bool(write_raw_sidecars)
    et_avail = ExifToolService.is_available() if exiftool_available is None else bool(exiftool_available)
    ext_sql = JPEG_AND_RAW_EXT_SQL if allow_raw else JPEG_EXT_SQL
    cond = f"(COALESCE(m.is_video, 0) = 0 AND m.width IS NOT NULL AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN {ext_sql})"
    if et_avail:
        cond = f"({cond} OR ((m.width IS NOT NULL OR COALESCE(m.is_video, 0) = 1) AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN {EXIFTOOL_EXT_SQL}))"

    row = engine.catalog_conn().execute(
        f"""
        SELECT COUNT(*) AS cnt
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE m.metadata_dirty = 1
          AND COALESCE(m.is_missing, 0) = 0
          AND COALESCE(f.volume_offline, 0) = 0
          AND {cond};
        """
    ).fetchone()
    return int(row["cnt"]) if row else 0

THUMBNAILS_SCHEMA_SPLIT_MARKER = "-- === THUMBNAILS_DB_SCHEMA ==="


class DualDatabaseEngine:
    """Thread-safe, thread-local SQLite WAL connection manager for catalog.db and thumbnails.db."""

    def __init__(
        self,
        catalog_path: Path | str,
        thumbnails_path: Path | str,
        schema_sql_path: Path | str | None = None,
        auto_init: bool = True,
    ) -> None:
        self.catalog_path = Path(catalog_path)
        self.thumbnails_path = Path(thumbnails_path)
        if schema_sql_path is None:
            self.schema_sql_path = get_schema_path()
        else:
            self.schema_sql_path = Path(schema_sql_path)

        self._local = threading.local()
        self._lock = threading.Lock()
        self._all_connections: list[sqlite3.Connection] = []
        self.write_lock = threading.RLock()
        self.thumb_write_lock = threading.RLock()

        if str(self.catalog_path) != ":memory:":
            self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        if str(self.thumbnails_path) != ":memory:":
            self.thumbnails_path.parent.mkdir(parents=True, exist_ok=True)

        if auto_init:
            self.initialize_schemas()

    def _configure_catalog_conn(self, conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA cache_size = -64000;")
        conn.execute("PRAGMA mmap_size = 268435456;")

    def _configure_thumbnails_conn(self, conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA cache_size = -32000;")
        conn.execute("PRAGMA mmap_size = 268435456;")

    def catalog_conn(self) -> sqlite3.Connection:
        """Returns the current thread's SQLite connection to catalog.db."""
        conn: sqlite3.Connection | None = getattr(self._local, "catalog_conn", None)
        if conn is None:
            conn = sqlite3.connect(
                str(self.catalog_path),
                check_same_thread=False,
                timeout=5.0,
            )
            conn.row_factory = sqlite3.Row
            self._configure_catalog_conn(conn)
            self._local.catalog_conn = conn
            with self._lock:
                self._all_connections.append(conn)
        return conn

    @contextlib.contextmanager
    def catalog_transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager yielding the thread's catalog_conn with write_lock and atomic transaction commit/rollback."""
        with self.write_lock:
            conn = self.catalog_conn()
            with conn:
                yield conn

    def thumbnails_conn(self) -> sqlite3.Connection:
        """Returns the current thread's SQLite connection to thumbnails.db."""
        conn: sqlite3.Connection | None = getattr(self._local, "thumbnails_conn", None)
        if conn is None:
            conn = sqlite3.connect(
                str(self.thumbnails_path),
                check_same_thread=False,
                timeout=5.0,
            )
            conn.row_factory = sqlite3.Row
            self._configure_thumbnails_conn(conn)
            self._local.thumbnails_conn = conn
            with self._lock:
                self._all_connections.append(conn)
        return conn

    @contextlib.contextmanager
    def thumbnails_transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager yielding the thread's thumbnails_conn with atomic transaction commit/rollback."""
        with self.thumb_write_lock:
            conn = self.thumbnails_conn()
            with conn:
                yield conn

    def initialize_schemas(self) -> None:
        """Executes db/schema.sql against catalog.db and thumbnails.db."""
        raw_sql = self.schema_sql_path.read_text(encoding="utf-8")
        if THUMBNAILS_SCHEMA_SPLIT_MARKER in raw_sql:
            catalog_ddl, thumbnails_ddl = raw_sql.split(THUMBNAILS_SCHEMA_SPLIT_MARKER, 1)
        else:
            catalog_ddl, thumbnails_ddl = raw_sql, ""

        with self.write_lock:
            cat_conn = self.catalog_conn()
            # Run table/trigger DDL first, then migrate existing tables to add any new columns
            # (e.g., location_country, is_favourite), and finally create indexes that reference them.
            import re as _re
            index_pat = _re.compile(r"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+[^;]+;", _re.IGNORECASE)
            index_stmts = index_pat.findall(catalog_ddl)
            non_index_ddl = index_pat.sub("", catalog_ddl)
            cat_conn.executescript(non_index_ddl)
            self._migrate_catalog_schema(cat_conn)
            for idx_sql in index_stmts:
                try:
                    cat_conn.execute(idx_sql)
                except sqlite3.OperationalError as exc:
                    logger.warning("Skipping index creation during schema init: %s", exc)
            cat_conn.commit()
            self._configure_catalog_conn(cat_conn)

        if thumbnails_ddl.strip():
            import re as _re
            thumb_idx_pat = _re.compile(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS\s+[^;]+;", _re.IGNORECASE)
            thumb_index_stmts = thumb_idx_pat.findall(thumbnails_ddl)
            thumb_non_index_ddl = thumb_idx_pat.sub("", thumbnails_ddl)
            with self.write_lock, self.thumb_write_lock:
                thumb_conn = self.thumbnails_conn()
                thumb_conn.executescript(thumb_non_index_ddl)
                self._migrate_thumbnails_schema(thumb_conn)
                for idx_sql in thumb_index_stmts:
                    try:
                        thumb_conn.execute(idx_sql)
                    except sqlite3.OperationalError as exc:
                        logger.warning("Skipping thumbnail index creation during schema init: %s", exc)
                thumb_conn.commit()
                self._configure_thumbnails_conn(thumb_conn)

    def _migrate_catalog_schema(self, conn: sqlite3.Connection) -> None:
        """Adds any newly defined columns to existing tables in catalog.db."""
        cur = conn.cursor()
        cur.row_factory = None

        # 1. People table columns
        try:
            people_cols = {r[1] for r in cur.execute("PRAGMA table_info(people);").fetchall()}
            if people_cols:
                if "avatar_media_people_id" not in people_cols:
                    cur.execute("ALTER TABLE people ADD COLUMN avatar_media_people_id INTEGER REFERENCES media_people(id) ON DELETE SET NULL;")
                if "centroid_embedding" not in people_cols:
                    cur.execute("ALTER TABLE people ADD COLUMN centroid_embedding BLOB;")
                if "confirmed_count" not in people_cols:
                    cur.execute("ALTER TABLE people ADD COLUMN confirmed_count INTEGER NOT NULL DEFAULT 0;")
        except Exception:
            pass

        # 2. Media_people table columns & nullable person_id migration
        try:
            mp_info = cur.execute("PRAGMA table_info(media_people);").fetchall()
            if mp_info:
                mp_cols = {r[1] for r in mp_info}
                # Ensure missing columns exist first
                if "suggested_person_id" not in mp_cols:
                    cur.execute("ALTER TABLE media_people ADD COLUMN suggested_person_id INTEGER REFERENCES people(id) ON DELETE SET NULL;")
                if "similarity_score" not in mp_cols:
                    cur.execute("ALTER TABLE media_people ADD COLUMN similarity_score REAL;")
                if "state" not in mp_cols:
                    cur.execute("ALTER TABLE media_people ADD COLUMN state INTEGER NOT NULL DEFAULT 0;")
                if "embedding" not in mp_cols:
                    cur.execute("ALTER TABLE media_people ADD COLUMN embedding BLOB;")
                if "is_manual" not in mp_cols:
                    cur.execute("ALTER TABLE media_people ADD COLUMN is_manual INTEGER NOT NULL DEFAULT 0;")

                # Check if person_id has legacy NOT NULL constraint (r[3] is notnull flag)
                person_id_info = next((r for r in mp_info if r[1] == "person_id"), None)
                if person_id_info and person_id_info[3] == 1:
                    conn.commit()
                    cur.execute("PRAGMA foreign_keys = OFF;")
                    cur.execute("DROP TRIGGER IF EXISTS trg_media_people_dirty_insert;")
                    cur.execute("DROP TRIGGER IF EXISTS trg_media_people_dirty_update;")
                    cur.execute("DROP TRIGGER IF EXISTS trg_media_people_dirty_delete;")
                    cur.execute("DROP TABLE IF EXISTS media_people_rebuild;")
                    cur.execute("""
                        CREATE TABLE media_people_rebuild (
                            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                            media_id            INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                            person_id           INTEGER REFERENCES people(id) ON DELETE SET NULL,
                            suggested_person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
                            similarity_score    REAL,
                            state               INTEGER NOT NULL DEFAULT 0,
                            is_manual           INTEGER NOT NULL DEFAULT 0,
                            rect_x              REAL NOT NULL,
                            rect_y              REAL NOT NULL,
                            rect_w              REAL NOT NULL,
                            rect_h              REAL NOT NULL,
                            embedding           BLOB
                        );
                    """)
                    cur.execute("""
                        INSERT INTO media_people_rebuild (
                            id, media_id, person_id, suggested_person_id, similarity_score,
                            state, is_manual, rect_x, rect_y, rect_w, rect_h, embedding
                        )
                        SELECT
                            id, media_id, person_id, suggested_person_id, similarity_score,
                            state, is_manual, rect_x, rect_y, rect_w, rect_h, embedding
                        FROM media_people;
                    """)
                    cur.execute("DROP TABLE media_people;")
                    cur.execute("ALTER TABLE media_people_rebuild RENAME TO media_people;")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_media_people_person_media ON media_people(person_id, media_id);")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_media_people_media_id ON media_people(media_id);")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_media_people_suggested ON media_people(suggested_person_id, similarity_score DESC) WHERE state = 0;")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_media_people_state ON media_people(state);")
                    cur.execute("PRAGMA foreign_keys = ON;")
                    conn.commit()

            for _trg in (
                "trg_media_tags_dirty_insert",
                "trg_media_tags_dirty_delete",
                "trg_media_people_dirty_insert",
                "trg_media_people_dirty_update",
                "trg_media_people_dirty_delete",
            ):
                cur.execute(f"DROP TRIGGER IF EXISTS {_trg};")
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS trg_media_tags_dirty_insert
                AFTER INSERT ON media_tags
                BEGIN
                    UPDATE media SET metadata_dirty = 1
                    WHERE id = NEW.media_id AND {WRITABLE_MEDIA_ROW_SQL};
                END;
            """)
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS trg_media_tags_dirty_delete
                AFTER DELETE ON media_tags
                BEGIN
                    UPDATE media SET metadata_dirty = 1
                    WHERE id = OLD.media_id AND {WRITABLE_MEDIA_ROW_SQL};
                END;
            """)
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS trg_media_people_dirty_insert
                AFTER INSERT ON media_people
                WHEN (NEW.state = 1)
                BEGIN
                    UPDATE media SET metadata_dirty = 1
                    WHERE id = NEW.media_id AND {WRITABLE_MEDIA_ROW_SQL};
                END;
            """)
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS trg_media_people_dirty_update
                AFTER UPDATE OF person_id, rect_x, rect_y, rect_w, rect_h, state ON media_people
                WHEN (NEW.state = 1 OR OLD.state = 1)
                BEGIN
                    UPDATE media SET metadata_dirty = 1
                    WHERE id = NEW.media_id AND {WRITABLE_MEDIA_ROW_SQL};
                END;
            """)
            cur.execute(f"""
                CREATE TRIGGER IF NOT EXISTS trg_media_people_dirty_delete
                AFTER DELETE ON media_people
                WHEN (OLD.state = 1)
                BEGIN
                    UPDATE media SET metadata_dirty = 1
                    WHERE id = OLD.media_id AND {WRITABLE_MEDIA_ROW_SQL};
                END;
            """)
        except Exception as exc:
            logger.warning("Error migrating media_people schema: %s", exc)

        # 3. One-time Data Migration: Mark legacy manual/imported face tags as confirmed (state = 1)
        #    Guarded by schema_flags so we never run a 7+ second correlated UPDATE on every launch.
        try:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            mig_people_done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'migrate_confirmed_people_v1';"
            ).fetchone()
            if not mig_people_done:
                cur.execute(
                    """
                    UPDATE media_people
                    SET state = 1, is_manual = 1
                    WHERE person_id IS NOT NULL AND state = 0 AND suggested_person_id IS NULL;
                    """
                )
                cur.execute(
                    """
                    UPDATE people
                    SET confirmed_count = COALESCE(
                        (
                            SELECT cnt
                            FROM (
                                SELECT person_id, COUNT(*) AS cnt
                                FROM media_people
                                WHERE state = 1 AND person_id IS NOT NULL
                                GROUP BY person_id
                            ) agg
                            WHERE agg.person_id = people.id
                        ),
                        0
                    );
                    """
                )
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('migrate_confirmed_people_v1');"
                )
        except Exception:
            pass

        # 4. Face rejection tables
        try:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS face_rejected_suggestions (
                    face_id INTEGER NOT NULL REFERENCES media_people(id) ON DELETE CASCADE,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    PRIMARY KEY (face_id, person_id)
                ) WITHOUT ROWID;
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS face_rejections (
                    face_id INTEGER NOT NULL REFERENCES media_people(id) ON DELETE CASCADE,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    PRIMARY KEY (face_id, person_id)
                ) WITHOUT ROWID;
                """
            )
        except Exception:
            pass

        # 5. Scale Indexes (<10ms 400k covering index)
        try:
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_effective_date ON media(COALESCE(date_taken, mtime, 0) DESC, id ASC);"
            )
        except Exception:
            pass

        # 6. Media table columns: face_scan_version, is_missing
        try:
            media_cols = {r[1] for r in cur.execute("PRAGMA table_info(media);").fetchall()}
            if media_cols:
                if "face_scan_version" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN face_scan_version INTEGER NOT NULL DEFAULT 0;")
                if "is_missing" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN is_missing INTEGER NOT NULL DEFAULT 0;")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_media_face_scan ON media(face_scan_version) WHERE is_video = 0;")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_media_is_missing ON media(is_missing) WHERE is_missing = 1;")
        except Exception:
            pass

        # 7. One-time video re-index: force mtime = 0 so the next sync re-extracts true
        #    date_taken (mvhd/XMP/filename), embedded XMP rating, duration, fps, and orientation.
        #    Guarded by a flag table so it does not repeat on every launch.
        try:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'video_metadata_reindex_v2';"
            ).fetchone()
            if not done:
                if cur.execute("PRAGMA table_info(media);").fetchall():
                    cur.execute("UPDATE media SET mtime = 0 WHERE is_video = 1;")
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('video_metadata_reindex_v2');"
                )
        except Exception:
            pass

        # 8. One-time clean re-import of confirmed face regions:
        #    Ensures 100% deterministic coordinates from XMP on disk, clears metadata_dirty,
        #    and purges stale face thumbnails so Stage 1 backfill can generate clean crops.
        try:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'clean_xmp_media_people_v3';"
            ).fetchone()
            if not done:
                cur.execute("UPDATE media SET metadata_dirty = 0;")

                # Fetch all media records with confirmed media_people
                media_rows = cur.execute("""
                    SELECT DISTINCT m.id, m.filename, m.orientation, f.path AS folder_path
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    JOIN media_people mp ON mp.media_id = m.id
                    WHERE mp.state = 1 AND m.is_missing = 0;
                """).fetchall()

                # Invalidate stale face thumbnails
                if str(self.thumbnails_path) != ":memory:":
                    attached = False
                    try:
                        thumb_path = str(self.thumbnails_path.resolve())
                        cur.execute("ATTACH DATABASE ? AS thumb_db;", (thumb_path,))
                        attached = True
                        cur.execute(
                            "DELETE FROM thumb_db.face_thumbnails WHERE face_id IN (SELECT id FROM media_people WHERE state = 1);"
                        )
                    except Exception:
                        pass
                    finally:
                        if attached:
                            try:
                                conn.commit()
                                cur.execute("DETACH DATABASE thumb_db;")
                            except Exception:
                                pass

                from src.utils.media_metadata import extract_media_metadata
                from src.utils.paths import is_cloud_only_file

                for m_row in media_rows:
                    mid = int(m_row[0])
                    fname = str(m_row[1])
                    folder_path = str(m_row[3])
                    fpath = Path(folder_path) / fname
                    if not fpath.exists() or is_cloud_only_file(fpath):
                        continue
                    try:
                        meta = extract_media_metadata(fpath, is_video=False)
                        xmp_people = meta.get("people", [])
                        if not xmp_people:
                            continue

                        existing_mp = cur.execute("""
                            SELECT mp.id, p.name
                            FROM media_people mp
                            JOIN people p ON p.id = mp.person_id
                            WHERE mp.media_id = ? AND mp.state = 1;
                        """, (mid,)).fetchall()

                        remaining_xmp = list(xmp_people)
                        for emp in existing_mp:
                            mp_id = int(emp[0])
                            pname = (emp[1] or "").strip().lower()
                            matched_idx = next(
                                (i for i, xp in enumerate(remaining_xmp) if (xp.get("name") or "").strip().lower() == pname),
                                None,
                            )
                            if matched_idx is not None:
                                matched_xp = remaining_xmp.pop(matched_idx)
                                rect = matched_xp["rect"]
                                cur.execute("""
                                    UPDATE media_people
                                    SET rect_x = ?, rect_y = ?, rect_w = ?, rect_h = ?, embedding = NULL
                                    WHERE id = ?;
                                """, (float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]), mp_id))

                        cur.execute("UPDATE media SET face_scan_version = 0 WHERE id = ?;", (mid,))
                    except Exception:
                        pass

                cur.execute("UPDATE media SET metadata_dirty = 0;")

                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('clean_xmp_media_people_v3');"
                )
        except Exception as exc:
            logger.warning("Error in clean_xmp_media_people_v3 migration: %s", exc)

        # 9. One-time deduplication of redundant flat root tags:
        try:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'dedup_media_tags_v2';"
            ).fetchone()
            if not done:
                if cur.execute("PRAGMA table_info(media_tags);").fetchall():
                    cur.execute(
                        """
                        DELETE FROM media_tags
                        WHERE (media_id, tag_id) IN (
                            SELECT mt_root.media_id, mt_root.tag_id
                            FROM media_tags mt_root
                            JOIN tags t_root ON mt_root.tag_id = t_root.id
                            JOIN media_tags mt_hier ON mt_root.media_id = mt_hier.media_id AND mt_root.tag_id != mt_hier.tag_id
                            JOIN tags t_hier ON mt_hier.tag_id = t_hier.id
                            WHERE t_root.parent_id IS NULL
                              AND t_hier.parent_id IS NOT NULL
                              AND LOWER(t_root.name) = LOWER(t_hier.name)
                        );
                        """
                    )
                    cur.execute(
                        """
                        DELETE FROM tags
                        WHERE parent_id IS NULL
                          AND id NOT IN (SELECT DISTINCT tag_id FROM media_tags)
                          AND id NOT IN (SELECT DISTINCT parent_id FROM tags WHERE parent_id IS NOT NULL);
                        """
                    )
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('dedup_media_tags_v2');"
                )
        except Exception as exc:
            logger.warning("Error in dedup_media_tags_v2 migration: %s", exc)

        # 10. Geotag location columns (location_country, location_state, location_city) & saved_places
        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS saved_places (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    admin2 TEXT,
                    admin1 TEXT,
                    country TEXT,
                    cc TEXT,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    formatted_address TEXT NOT NULL,
                    source TEXT DEFAULT 'nominatim',
                    created_at REAL
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_saved_places_name ON saved_places(name COLLATE NOCASE);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_saved_places_formatted ON saved_places(formatted_address COLLATE NOCASE);")

            media_cols = {r[1] for r in cur.execute("PRAGMA table_info(media);").fetchall()}
            if media_cols:
                if "location_country" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN location_country TEXT;")
                if "location_state" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN location_state TEXT;")
                if "location_city" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN location_city TEXT;")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_places ON media(location_country, location_state, location_city) WHERE location_country IS NOT NULL;"
                )

            # One-time backfill: populate location_country, location_state, location_city
            # for any geotagged rows (or rows with location_name) whose hierarchy fields are still empty.
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            places_done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'places_location_migration_v1';"
            ).fetchone()
            if media_cols and not places_done:
                missing_place_rows = cur.execute(
                    """
                    SELECT id, lat, lon, location_name
                    FROM media
                    WHERE (
                        (lat IS NOT NULL AND lon IS NOT NULL)
                        OR (location_name IS NOT NULL AND TRIM(location_name) != '')
                    )
                    AND COALESCE(TRIM(location_country), '') = ''
                    AND COALESCE(TRIM(location_state), '') = ''
                    AND COALESCE(TRIM(location_city), '') = '';
                    """
                ).fetchall()
                if missing_place_rows:
                    from src.core.geotag_resolver import resolve_location_hierarchy

                    coord_cache: dict[
                        tuple[float, float],
                        tuple[str | None, str | None, str | None, str | None],
                    ] = {}
                    updates: list[tuple[str | None, str | None, str | None, str | None, int]] = []
                    for row in missing_place_rows:
                        c_country, c_state, c_city, c_fmt = resolve_location_hierarchy(
                            row[1], row[2], row[3], cache=coord_cache
                        )
                        if c_country or c_state or c_city or c_fmt:
                            updates.append((c_country, c_state, c_city, c_fmt, int(row[0])))
                    if updates:
                        cur.executemany(
                            """
                            UPDATE media
                            SET location_country = ?,
                                location_state = ?,
                                location_city = ?,
                                location_name = COALESCE(NULLIF(TRIM(location_name), ''), ?)
                            WHERE id = ?;
                            """,
                            updates,
                        )
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('places_location_migration_v1');"
                )
        except Exception as exc:
            logger.warning("Error in places_location_migration_v1: %s", exc)

        # 9b. One-time cleanup of raw administrative codes (ENG -> England, numeric state codes -> NULL)
        try:
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            mig2_done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'places_location_cleanup_v2';"
            ).fetchone()
            if not mig2_done and media_cols:
                # 1. Normalize UK subdivision codes in media
                cur.execute(
                    """
                    UPDATE media
                    SET location_state = 'England'
                    WHERE (location_state = 'ENG' OR location_state = 'eng')
                      AND (location_country = 'United Kingdom' OR location_country IS NULL OR location_country = 'GB');
                    """
                )
                cur.execute(
                    """
                    UPDATE media
                    SET location_state = 'Wales'
                    WHERE (location_state = 'WLS' OR location_state = 'wls')
                      AND (location_country = 'United Kingdom' OR location_country IS NULL OR location_country = 'GB');
                    """
                )
                cur.execute(
                    """
                    UPDATE media
                    SET location_state = 'Scotland'
                    WHERE (location_state = 'SCT' OR location_state = 'sct')
                      AND (location_country = 'United Kingdom' OR location_country IS NULL OR location_country = 'GB');
                    """
                )
                cur.execute(
                    """
                    UPDATE media
                    SET location_state = 'Northern Ireland'
                    WHERE (location_state = 'NIR' OR location_state = 'nir')
                      AND (location_country = 'United Kingdom' OR location_country IS NULL OR location_country = 'GB');
                    """
                )
                # 2. Normalize location_name if it contains ", ENG,"
                cur.execute(
                    """
                    UPDATE media
                    SET location_name = REPLACE(location_name, ', ENG,', ', England,')
                    WHERE location_name LIKE '%, ENG,%';
                    """
                )
                # 3. Clean up numeric-only administrative codes (e.g. '01', '07', '39')
                cur.execute(
                    """
                    UPDATE media
                    SET location_state = NULL
                    WHERE location_state GLOB '[0-9]*' AND location_state NOT GLOB '*[^0-9]*';
                    """
                )
                # Clean up numeric codes in location_name (e.g. "Wuppertal, 07, Germany" -> "Wuppertal, Germany")
                num_loc_rows = cur.execute(
                    "SELECT id, location_name FROM media WHERE location_name GLOB '*, [0-9]*,*';"
                ).fetchall()
                for r_id, r_name in num_loc_rows:
                    if r_name:
                        cleaned = re.sub(r',\s*\d+\s*,', ',', str(r_name))
                        cur.execute("UPDATE media SET location_name = ? WHERE id = ?;", (cleaned, r_id))
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('places_location_cleanup_v2');"
                )
        except Exception as exc:
            logger.warning("Error in places_location_cleanup_v2: %s", exc)

        # 10. One-time cleanup of boxless face crops (16x16 corner crops) and unscanned face versions:
        try:
            has_people = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='people';"
            ).fetchone()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'heal_boxless_and_unscanned_faces_v1';"
            ).fetchone()
            if has_people and not done:
                if str(self.thumbnails_path) != ":memory:":
                    attached = False
                    try:
                        thumb_path = str(self.thumbnails_path.resolve())
                        cur.execute("ATTACH DATABASE ? AS thumb_db;", (thumb_path,))
                        attached = True
                        cur.execute(
                            """
                            DELETE FROM thumb_db.face_thumbnails
                            WHERE face_id IN (
                                SELECT id FROM media_people WHERE rect_w <= 0.005 OR rect_h <= 0.005
                            );
                            """
                        )
                    except Exception:
                        pass
                    finally:
                        if attached:
                            try:
                                conn.commit()
                                cur.execute("DETACH DATABASE thumb_db;")
                            except Exception:
                                pass

                # Clear people avatars that came from boxless or unverified rows
                cur.execute(
                    """
                    UPDATE people
                    SET thumbnail_blob = NULL
                    WHERE id IN (
                        SELECT DISTINCT person_id FROM media_people
                        WHERE person_id IS NOT NULL AND (rect_w <= 0.005 OR rect_h <= 0.005)
                    )
                    AND id NOT IN (
                        SELECT DISTINCT person_id FROM media_people
                        WHERE person_id IS NOT NULL AND rect_w > 0.005 AND rect_h > 0.005 AND embedding IS NOT NULL
                    );
                    """
                )

                # If photos were marked scanned while FaceEngine was unavailable (0 embeddings), reset scan version
                emb_cnt_row = cur.execute(
                    "SELECT COUNT(*) FROM media_people WHERE embedding IS NOT NULL;"
                ).fetchone()
                emb_cnt = int(emb_cnt_row[0]) if emb_cnt_row else 0
                if emb_cnt == 0:
                    cur.execute("UPDATE media SET face_scan_version = 0 WHERE face_scan_version > 0;")
                else:
                    cur.execute(
                        """
                        UPDATE media
                        SET face_scan_version = 0
                        WHERE id IN (
                            SELECT DISTINCT media_id FROM media_people
                            WHERE state = 1 AND (rect_w <= 0.005 OR rect_h <= 0.005)
                        );
                        """
                    )

                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('heal_boxless_and_unscanned_faces_v1');"
                )
        except Exception as exc:
            logger.warning("Error in heal_boxless_and_unscanned_faces_v1 migration: %s", exc)

        # 11. One-time healing of EXIF SubIFD DateTimeOriginal (aligns with camera capture date):
        try:
            has_media = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media';"
            ).fetchone()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'heal_exif_subifd_datetime_original_v1';"
            ).fetchone()
            if has_media and not done:
                from PIL import Image, ExifTags
                from src.utils.paths import is_cloud_only_file
                from src.utils.xmp_parser import _parse_iso_or_exif_datetime

                media_rows = cur.execute("""
                    SELECT m.id, f.path, m.filename, m.date_taken
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0;
                """).fetchall()

                for mid, fpath, fname, db_dt in media_rows:
                    full_p = Path(fpath) / fname
                    if not full_p.exists() or is_cloud_only_file(full_p):
                        continue
                    try:
                        with Image.open(full_p) as img:
                            ex = img.getexif()
                            if not ex:
                                continue
                            ifd = ex.get_ifd(ExifTags.IFD.Exif)
                            if not ifd:
                                continue
                            dto = ifd.get(36867) or ifd.get(36868)
                            if dto:
                                exif_ts = _parse_iso_or_exif_datetime(str(dto))
                                if exif_ts and (db_dt is None or abs(exif_ts - db_dt) > 60):
                                    cur.execute("UPDATE media SET date_taken = ? WHERE id = ?;", (exif_ts, mid))
                    except Exception:
                        pass

                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('heal_exif_subifd_datetime_original_v1');"
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Error in heal_exif_subifd_datetime_original_v1 migration: %s", exc)

        # 12. One-time healing of bogus filename/QuickTime/Exiv2 dates (e.g. 1055 Facebook IDs,
        #     1904 QuickTime epoch zero, 1946-1948 Exiv2 66-year shift, 1969-12-31 Unix epoch zero):
        try:
            has_media = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media';"
            ).fetchone()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'heal_bogus_video_and_filename_dates_v1';"
            ).fetchone()
            if has_media and not done:
                from src.utils.media_metadata import (
                    _MAC_EPOCH_OFFSET,
                    _MAX_VALID_CAMERA_EPOCH,
                    _MIN_VALID_CAMERA_EPOCH,
                    _extract_mp4_creation_time,
                    _timestamp_from_filename,
                    extract_media_metadata,
                )

                bad_rows = cur.execute(
                    """
                    SELECT m.id, f.path, m.filename, m.is_video, m.date_taken
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.date_taken IS NOT NULL
                      AND (m.date_taken < -2000000000 OR (m.is_video = 1 AND m.date_taken < 315532800));
                    """
                ).fetchall()

                from src.utils.paths import is_cloud_only_file

                for mid, fpath, fname, is_vid, old_dt in bad_rows:
                    full_p = Path(fpath) / fname
                    new_dt: int | None = None
                    if is_vid:
                        mvhd_dt = (
                            _extract_mp4_creation_time(full_p)
                            if (full_p.exists() and not is_cloud_only_file(full_p))
                            else None
                        )
                        fn_dt = _timestamp_from_filename(Path(fname).stem)
                        recovered: int | None = None
                        if old_dt is not None and abs(int(old_dt) - (-2082844800)) > 172800 and abs(int(old_dt)) > 86400:
                            shifted = int(old_dt) + _MAC_EPOCH_OFFSET
                            if _MIN_VALID_CAMERA_EPOCH <= shifted <= _MAX_VALID_CAMERA_EPOCH:
                                recovered = shifted
                        if mvhd_dt is not None and fn_dt is not None:
                            if abs(mvhd_dt - fn_dt) <= 90000 or (mvhd_dt % 3600 == 0 and fn_dt % 60 != 0):
                                new_dt = fn_dt
                            else:
                                new_dt = mvhd_dt
                        else:
                            new_dt = mvhd_dt or fn_dt or recovered
                    else:
                        if full_p.exists() and not is_cloud_only_file(full_p):
                            try:
                                new_dt = extract_media_metadata(full_p, False).get("date_taken")
                            except Exception:
                                new_dt = None
                    cur.execute("UPDATE media SET date_taken = ? WHERE id = ?;", (new_dt, int(mid)))

                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('heal_bogus_video_and_filename_dates_v1');"
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Error in heal_bogus_video_and_filename_dates_v1 migration: %s", exc)

        # 13. Healing incomplete face scan caused by silent inference errors or XMP partial tags
        try:
            has_media = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media';"
            ).fetchone()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'heal_incomplete_face_scans_v2';"
            ).fetchone()
            if has_media and not done:
                # Reset face_scan_version to 0 for photos with no embedded faces so they get properly scanned
                cur.execute(
                    """
                    UPDATE media
                    SET face_scan_version = 0
                    WHERE is_video = 0
                      AND face_scan_version > 0
                      AND NOT EXISTS (
                          SELECT 1 FROM media_people mp
                          WHERE mp.media_id = media.id AND mp.embedding IS NOT NULL
                      );
                    """
                )
                # Ensure videos have face_scan_version = 0 or 2 without interfering with face scans
                cur.execute(
                    """
                    UPDATE media
                    SET face_scan_version = 2
                    WHERE is_video = 1 AND face_scan_version < 2;
                    """
                )
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('heal_incomplete_face_scans_v2');"
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Error in heal_incomplete_face_scans_v2 migration: %s", exc)

        # 14. Heal face scans poisoned by frozen InsightFace meanshape_68 lookup or Stage 1 error fallthrough
        try:
            has_media = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media';"
            ).fetchone()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'heal_frozen_meanshape_face_scans_v3';"
            ).fetchone()
            if has_media and not done:
                cur.execute(
                    """
                    UPDATE media
                    SET face_scan_version = 0
                    WHERE is_video = 0
                      AND (
                          face_scan_version = -1
                          OR (
                              face_scan_version > 0
                              AND EXISTS (
                                  SELECT 1 FROM media_people mp
                                  WHERE mp.media_id = media.id
                                    AND mp.state = 1
                                    AND mp.embedding IS NULL
                              )
                          )
                      );
                    """
                )
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('heal_frozen_meanshape_face_scans_v3');"
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Error in heal_frozen_meanshape_face_scans_v3 migration: %s", exc)

        # 15. Camera EXIF Make/Model columns + Static & Smart Albums schema
        try:
            media_cols = {r[1] for r in cur.execute("PRAGMA table_info(media);").fetchall()}
            if media_cols:
                if "camera_make" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN camera_make TEXT DEFAULT '';")
                if "camera_model" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN camera_model TEXT DEFAULT '';")
                if "lens_model" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN lens_model TEXT DEFAULT '';")
                if "focal_length_35mm" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN focal_length_35mm REAL;")
                if "added_at" not in media_cols:
                    cur.execute("ALTER TABLE media ADD COLUMN added_at INTEGER;")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_added_at ON media(added_at DESC);"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_camera ON media(camera_model, camera_make);"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_focal35 ON media(focal_length_35mm);"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_media_exif_filter ON media(iso, focal_length, f_number);"
                )
                cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
                if cur.execute("SELECT 1 FROM schema_flags WHERE name = 'recheck_focal35_sub10mm_v1';").fetchone() is None:
                    cur.execute(
                        "UPDATE media SET focal_length_35mm = NULL WHERE is_video = 0 AND focal_length IS NOT NULL AND focal_length > 0 AND focal_length_35mm IS NOT NULL AND focal_length_35mm < 10.0;"
                    )
                    cur.execute("INSERT OR IGNORE INTO schema_flags(name) VALUES ('recheck_focal35_sub10mm_v1');")
                if cur.execute("SELECT 1 FROM schema_flags WHERE name = 'backfill_media_added_at_v1';").fetchone() is None:
                    has_ih = cur.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_history';"
                    ).fetchone() is not None
                    if has_ih:
                        cur.execute(
                            """
                            UPDATE media
                            SET added_at = COALESCE(
                                (SELECT MAX(ih.imported_at) FROM import_history ih WHERE ih.dest_media_id = media.id),
                                mtime,
                                date_taken,
                                0
                            )
                            WHERE added_at IS NULL;
                            """
                        )
                    else:
                        cur.execute(
                            "UPDATE media SET added_at = COALESCE(mtime, date_taken, 0) WHERE added_at IS NULL;"
                        )
                    cur.execute("INSERT OR IGNORE INTO schema_flags(name) VALUES ('backfill_media_added_at_v1');")

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS albums (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    description TEXT DEFAULT '',
                    cover_media_id INTEGER,
                    created_at INTEGER NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS album_items (
                    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
                    media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (album_id, media_id)
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_album_items_media ON album_items(media_id);"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS import_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_key TEXT NOT NULL,
                    orig_filename TEXT NOT NULL,
                    orig_size INTEGER NOT NULL,
                    orig_date_epoch INTEGER,
                    dest_path TEXT,
                    dest_media_id INTEGER,
                    imported_at INTEGER NOT NULL,
                    batch_id TEXT
                );
                """
            )
            ih_cols = {r[1] for r in cur.execute("PRAGMA table_info(import_history);").fetchall()}
            if "batch_id" not in ih_cols:
                cur.execute("ALTER TABLE import_history ADD COLUMN batch_id TEXT;")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_import_history_name_size ON import_history(orig_filename, orig_size);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_import_history_size_date ON import_history(orig_size, orig_date_epoch);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_import_history_batch_id ON import_history(batch_id);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_import_history_imported_at ON import_history(imported_at DESC);"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS smart_albums (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    rules_json TEXT NOT NULL,
                    cover_media_id INTEGER,
                    created_at INTEGER NOT NULL
                );
                """
            )
            smart_cols = {r[1] for r in cur.execute("PRAGMA table_info(smart_albums);").fetchall()}
            if "cover_media_id" not in smart_cols:
                cur.execute("ALTER TABLE smart_albums ADD COLUMN cover_media_id INTEGER;")

            smart_count_row = cur.execute("SELECT COUNT(*) FROM smart_albums;").fetchone()
            if smart_count_row and int(smart_count_row[0]) == 0:
                now_ts = int(time.time())
                builtin_smart_albums = [
                    (
                        "On This Day",
                        json.dumps({
                            "match_mode": "all",
                            "rules": [{"field": "on_this_day", "op": "is", "value": ""}],
                        }),
                    ),
                ]
                for s_name, s_json in builtin_smart_albums:
                    cur.execute(
                        "INSERT OR IGNORE INTO smart_albums (name, rules_json, created_at) VALUES (?, ?, ?);",
                        (s_name, s_json, now_ts),
                    )
            # One-time conservative cleanup of untouched legacy default smart albums
            prune_flag = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'prune_legacy_default_smart_albums_v1';"
            ).fetchone()
            if prune_flag is None:
                legacy_defaults = {
                    "4+ Star & Flagged Favorites": json.dumps(
                        {
                            "match_mode": "all",
                            "rules": [
                                {"field": "rating", "op": "gte", "value": 4},
                                {"field": "flag", "op": "is_flagged", "value": ""},
                            ],
                        },
                        sort_keys=True,
                    ),
                    "All Videos": json.dumps(
                        {
                            "match_mode": "all",
                            "rules": [{"field": "media_type", "op": "is", "value": "video"}],
                        },
                        sort_keys=True,
                    ),
                }
                rows = cur.execute(
                    "SELECT id, name, rules_json FROM smart_albums WHERE name IN (?, ?);",
                    tuple(legacy_defaults.keys()),
                ).fetchall()
                for row_id, row_name, row_rules in rows:
                    try:
                        norm_rules = json.dumps(json.loads(row_rules), sort_keys=True)
                    except (TypeError, ValueError):
                        continue
                    if norm_rules == legacy_defaults.get(row_name):
                        cur.execute("DELETE FROM smart_albums WHERE id = ?;", (row_id,))
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags (name) VALUES ('prune_legacy_default_smart_albums_v1');"
                )
        except Exception as exc:
            logger.warning("Error in albums/smart_albums migration: %s", exc)

        # Folder Manager policies (monitor_mode, scan_faces, scan_ocr, is_private) & OCR FTS5
        try:
            folder_cols = {r[1] for r in cur.execute("PRAGMA table_info(folders);").fetchall()}
            if "is_favourite" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN is_favourite INTEGER NOT NULL DEFAULT 0;")
            if "monitor_mode" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN monitor_mode TEXT NOT NULL DEFAULT 'always';")
            if "scan_faces" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN scan_faces INTEGER NOT NULL DEFAULT 1;")
            if "scan_ocr" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN scan_ocr INTEGER NOT NULL DEFAULT 0;")
            if "scan_semantic" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN scan_semantic INTEGER NOT NULL DEFAULT 1;")
            if "is_private" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0;")
            if "ocr_scanned_count" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN ocr_scanned_count INTEGER NOT NULL DEFAULT 0;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_folders_monitor_mode ON folders(monitor_mode);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_folders_is_private ON folders(is_private);")
            folder_cols = {r[1] for r in cur.execute("PRAGMA table_info(folders);").fetchall()}
            if "volume_offline" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN volume_offline INTEGER NOT NULL DEFAULT 0;")
            if "volume_guid" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN volume_guid TEXT;")
            if "volume_serial" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN volume_serial TEXT;")
            if "volume_label" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN volume_label TEXT;")
            if "picasa_imported_mtime" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN picasa_imported_mtime INTEGER;")
            if "picasa_dismissed_mtime" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN picasa_dismissed_mtime INTEGER;")
            if "picasa_unresolved_faces" not in folder_cols:
                cur.execute("ALTER TABLE folders ADD COLUMN picasa_unresolved_faces INTEGER DEFAULT 0;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_folders_volume_offline ON folders(volume_offline);")

            media_cols = {r[1] for r in cur.execute("PRAGMA table_info(media);").fetchall()}
            if "ocr_scanned" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN ocr_scanned INTEGER NOT NULL DEFAULT 0;")
            if "ocr_text" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN ocr_text TEXT DEFAULT '';")
            if "is_live_photo" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN is_live_photo INTEGER NOT NULL DEFAULT 0;")
            if "is_hdr" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN is_hdr INTEGER NOT NULL DEFAULT 0;")
            if "motion_offset" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN motion_offset INTEGER NOT NULL DEFAULT 0;")
            if "live_video_path" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN live_video_path TEXT DEFAULT '';")
            if "live_companion_for_id" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN live_companion_for_id INTEGER REFERENCES media(id) ON DELETE SET NULL;")
            if "stack_parent_id" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN stack_parent_id INTEGER REFERENCES media(id) ON DELETE SET NULL;")
            if "stack_source" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN stack_source TEXT DEFAULT NULL;")
            if "is_favourite" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN is_favourite INTEGER NOT NULL DEFAULT 0;")
            if "is_rejected" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN is_rejected INTEGER NOT NULL DEFAULT 0;")
            if "doc_override" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN doc_override INTEGER DEFAULT NULL;")
            if "film_mode" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN film_mode TEXT;")
            if "shutter_count" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN shutter_count INTEGER;")
            if "exiftool_enriched" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN exiftool_enriched INTEGER DEFAULT 0;")
            if "recipe_json" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN recipe_json TEXT;")
            if "recipe_file_sig" not in media_cols:
                cur.execute("ALTER TABLE media ADD COLUMN recipe_file_sig TEXT;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_ocr_pending ON media(is_video, ocr_scanned);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_stack_parent ON media(stack_parent_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_live_companion ON media(live_companion_for_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_favourite ON media(is_favourite);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_media_rejected ON media(is_rejected);")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_doc_override "
                "ON media(doc_override) WHERE doc_override IS NOT NULL;"
            )
            # v0.18 covering partial indexes for fast nav tree counts & Batch People Tagging
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_rating_active "
                "ON media(rating) WHERE is_missing = 0;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_date_active "
                "ON media(date_taken) WHERE is_missing = 0 AND date_taken IS NOT NULL AND date_taken != 0;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_places_active "
                "ON media(location_country, location_state, location_city) "
                "WHERE is_missing = 0 AND (location_country IS NOT NULL OR location_state IS NOT NULL OR location_city IS NOT NULL);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_people_pending_named "
                "ON media_people(state, similarity_score DESC) "
                "WHERE state = 0 AND suggested_person_id IS NOT NULL;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_people_pending_unnamed "
                "ON media_people(state, id) "
                "WHERE state = 0 AND suggested_person_id IS NULL;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_people_pending_person "
                "ON media_people(state, suggested_person_id, similarity_score DESC) "
                "WHERE state = 0 AND suggested_person_id IS NOT NULL;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_people_confirmed_person "
                "ON media_people(person_id, media_id) "
                "WHERE state = 1 AND person_id IS NOT NULL;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_people_person_state_media "
                "ON media_people(person_id, state, media_id);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_tags_tag_media "
                "ON media_tags(tag_id, media_id);"
            )

            try:
                cur.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS media_ocr_fts
                    USING fts5(media_id UNINDEXED, ocr_text, tokenize = 'unicode61 remove_diacritics 2');
                    """
                )
            except sqlite3.OperationalError as fts_exc:
                logger.info("SQLite FTS5 unavailable for media_ocr_fts, falling back to LIKE: %s", fts_exc)
        except Exception as exc:
            logger.warning("Error in folder policy / OCR migration: %s", exc)

        conn.commit()

    def _migrate_thumbnails_schema(self, conn: sqlite3.Connection) -> None:
        """Ensures face_thumbnails table exists and invalidates old video thumbnails for re-orientation."""
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS face_thumbnails (
                    face_id INTEGER PRIMARY KEY,
                    crop_webp BLOB NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS media_signatures (
                    media_id INTEGER PRIMARY KEY,
                    mtime INTEGER NOT NULL,
                    phash64 INTEGER NOT NULL,
                    dhash64 INTEGER NOT NULL,
                    sharpness REAL NOT NULL DEFAULT 0.0,
                    lab_haar BLOB,
                    color_mask INTEGER NOT NULL DEFAULT 0,
                    doc_screen_score REAL NOT NULL DEFAULT -1.0,
                    face_sharpness REAL
                );
                """
            )
            sig_cols = {r[1] for r in conn.execute("PRAGMA table_info(media_signatures);").fetchall()}
            if sig_cols and "color_mask" not in sig_cols:
                conn.execute("ALTER TABLE media_signatures ADD COLUMN color_mask INTEGER NOT NULL DEFAULT 0;")
            if sig_cols and "doc_screen_score" not in sig_cols:
                conn.execute("ALTER TABLE media_signatures ADD COLUMN doc_screen_score REAL NOT NULL DEFAULT -1.0;")
            if sig_cols and "face_sharpness" not in sig_cols:
                conn.execute("ALTER TABLE media_signatures ADD COLUMN face_sharpness REAL;")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_signatures_color ON media_signatures(color_mask);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_signatures_doc_score ON media_signatures(doc_screen_score);"
            )
            conn.commit()
        except Exception:
            pass

        try:
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'video_thumbnails_reorient_v2';"
            ).fetchone()
            if not done:
                if str(self.catalog_path) != ":memory:":
                    cat_path = str(self.catalog_path.resolve())
                    attached = False
                    try:
                        conn.execute("ATTACH DATABASE ? AS cat_db;", (cat_path,))
                        attached = True
                        conn.execute(
                            "DELETE FROM thumbnails WHERE media_id IN (SELECT id FROM cat_db.media WHERE is_video = 1);"
                        )
                    except Exception:
                        pass
                    finally:
                        if attached:
                            try:
                                conn.commit()
                                conn.execute("DETACH DATABASE cat_db;")
                            except Exception:
                                pass
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('video_thumbnails_reorient_v2');"
                )
                conn.commit()
        except Exception:
            pass

        try:
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS schema_flags (name TEXT PRIMARY KEY);")
            done = cur.execute(
                "SELECT 1 FROM schema_flags WHERE name = 'evict_ultrawide_thumbs_v1';"
            ).fetchone()
            if not done:
                ultrawide_ids: list[int] = []
                try:
                    cat_rows = self.catalog_conn().execute(
                        """
                        SELECT id FROM media
                        WHERE COALESCE(is_video, 0) = 0
                          AND width > 0 AND height > 0
                          AND MAX(width, height) > 384
                          AND (CAST(MAX(width, height) AS REAL) / MIN(width, height)) > 3.0;
                        """
                    ).fetchall()
                    ultrawide_ids = [int(r[0]) for r in cat_rows]
                except Exception:
                    ultrawide_ids = []
                for i in range(0, len(ultrawide_ids), 900):
                    chunk = ultrawide_ids[i : i + 900]
                    ph = ",".join("?" for _ in chunk)
                    conn.execute(f"DELETE FROM thumbnails WHERE media_id IN ({ph});", chunk)
                cur.execute(
                    "INSERT OR IGNORE INTO schema_flags(name) VALUES ('evict_ultrawide_thumbs_v1');"
                )
                conn.commit()
        except Exception:
            pass

    def analyze_catalog(self) -> None:
        """Runs ANALYZE on catalog.db to update sqlite_stat1 query planner statistics."""
        with self.write_lock:
            conn = self.catalog_conn()
            conn.execute("ANALYZE;")
            conn.commit()

    def compact_face_storage(self) -> dict[str, int]:
        """
        1. Converts legacy 2,048-byte float32 `media_people.embedding` blobs to 1,024-byte float16.
        2. Removes leftover embeddings and `face_thumbnails` crops on ignored/dismissed faces (`state IN (-1, -2)`).
        """
        from src.core.face_matcher import deserialize_embedding, serialize_face_embedding

        stats = {"embeddings_compacted": 0, "ignored_cleaned": 0, "crops_deleted": 0}
        with self.write_lock:
            c_conn = self.catalog_conn()
            cur = c_conn.execute(
                "UPDATE media_people SET embedding = NULL WHERE state IN (-1, -2) AND embedding IS NOT NULL;"
            )
            stats["ignored_cleaned"] = max(0, int(cur.rowcount or 0))
            ignored_ids = [
                int(r[0])
                for r in c_conn.execute(
                    "SELECT id FROM media_people WHERE state IN (-1, -2);"
                ).fetchall()
            ]
            while True:
                rows = c_conn.execute(
                    """
                    SELECT id, embedding
                    FROM media_people
                    WHERE embedding IS NOT NULL AND LENGTH(embedding) = 2048
                    LIMIT 5000;
                    """
                ).fetchall()
                if not rows:
                    break
                updates: list[tuple[bytes, int]] = []
                for r in rows:
                    vec = deserialize_embedding(bytes(r[1]))
                    updates.append((serialize_face_embedding(vec), int(r[0])))
                c_conn.executemany(
                    "UPDATE media_people SET embedding = ? WHERE id = ?;",
                    updates,
                )
                c_conn.commit()
                stats["embeddings_compacted"] += len(updates)
            c_conn.commit()

        if ignored_ids:
            with self.thumb_write_lock:
                t_conn = self.thumbnails_conn()
                for start in range(0, len(ignored_ids), 900):
                    chunk = ignored_ids[start : start + 900]
                    ph = ",".join("?" for _ in chunk)
                    t_cur = t_conn.execute(
                        f"DELETE FROM face_thumbnails WHERE face_id IN ({ph});",
                        chunk,
                    )
                    stats["crops_deleted"] += max(0, int(t_cur.rowcount or 0))
                t_conn.commit()
        return stats

    def compact_catalog(self) -> dict[str, int]:
        """Compacts face storage, then vacuums, analyzes, and truncates WAL for catalog.db."""
        stats = self.compact_face_storage()
        with self.write_lock:
            conn = self.catalog_conn()
            conn.commit()
            conn.execute("VACUUM;")
            conn.execute("ANALYZE;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.commit()
        return stats

    def compact_thumbnails(self) -> None:
        """Vacuums, analyzes, and truncates the WAL journal for thumbnails.db."""
        with self.thumb_write_lock:
            conn = self.thumbnails_conn()
            conn.commit()
            conn.execute("VACUUM;")
            conn.execute("ANALYZE;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.commit()

    def backup_catalog(
        self,
        destination_path: Path | str,
        pages: int = 250,
        progress_callback: Any = None,
    ) -> None:
        """
        Creates a consistent, online snapshot of catalog.db using SQLite's backup API.
        Safe to run concurrently with active WAL readers and writers.
        """
        dest_p = Path(destination_path)
        dest_p.parent.mkdir(parents=True, exist_ok=True)
        dest_conn = sqlite3.connect(str(dest_p), timeout=15.0)
        try:
            with self.write_lock:
                src_conn = self.catalog_conn()
                src_conn.backup(dest_conn, pages=pages, progress=progress_callback)
        finally:
            dest_conn.close()

    def close_thread_connections(self) -> None:
        """Closes SQLite connections owned by the calling thread, running PRAGMA optimize."""
        for attr in ("catalog_conn", "thumbnails_conn"):
            conn: sqlite3.Connection | None = getattr(self._local, attr, None)
            if conn is not None:
                setattr(self._local, attr, None)
                with self._lock:
                    if conn in self._all_connections:
                        self._all_connections.remove(conn)
                try:
                    conn.execute("PRAGMA optimize;")
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass

    def close_all(self) -> None:
        """Closes all tracked SQLite connections across all threads, running PRAGMA optimize."""
        with self._lock:
            conns = list(self._all_connections)
            self._all_connections.clear()
            self._local = threading.local()
        for conn in conns:
            try:
                conn.execute("PRAGMA optimize;")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass

    def quick_check_catalog(self) -> tuple[bool, str]:
        """Runs PRAGMA quick_check(1) on catalog.db via the shared read/write engine."""
        if str(self.catalog_path) == ":memory:":
            return (True, "ok")
        return quick_check_db(self.catalog_path)

    def quick_check_thumbnails(self) -> tuple[bool, str]:
        """Runs PRAGMA quick_check(1) on thumbnails.db."""
        if str(self.thumbnails_path) == ":memory:":
            return (True, "ok")
        return quick_check_db(self.thumbnails_path)

    def checkpoint_and_close_all(self) -> None:
        """Flushes SQLite WAL journals (TRUNCATE) across both databases and closes all tracked connections."""
        with self.write_lock, self.thumb_write_lock:
            for label, getter in (("catalog", self.catalog_conn), ("thumbnails", self.thumbnails_conn)):
                try:
                    c = getter()
                    c.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                    c.commit()
                except Exception:
                    pass
            self.close_all()

    def reset_all_databases(self) -> None:
        """Closes all connections, deletes catalog, thumbnails, semantic, and stray DB files, and recreates fresh schemas.
        Intentionally preserves the ``Original Images/`` backup vault so Fresh Start never deletes untouched photo originals."""
        with self.write_lock, self.thumb_write_lock:
            self.close_all()
            targets: list[Path] = []
            for db_p in (self.catalog_path, self.thumbnails_path):
                if str(db_p) == ":memory:":
                    continue
                targets.append(db_p)
            if str(self.catalog_path) != ":memory:":
                db_dir = Path(self.catalog_path).parent
                for extra in ("semantic_vectors.db", "thumbs.db"):
                    ep = db_dir / extra
                    if ep not in targets:
                        targets.append(ep)
            for db_p in targets:
                for suffix in ("", "-wal", "-shm"):
                    p = db_p if not suffix else db_p.with_name(db_p.name + suffix)
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
            self.initialize_schemas()


def quick_check_db(db_path: Path | str) -> tuple[bool, str]:
    """
    Runs ``PRAGMA quick_check(1);`` on a SQLite database file and returns
    ``(True, "ok")`` if healthy, or ``(False, reason)`` if corrupted/unreadable.
    """
    p = Path(db_path)
    if not p.is_file():
        return (False, f"Database file not found: {p}")
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(p), timeout=10.0)
        row = conn.execute("PRAGMA quick_check(1);").fetchone()
        res = str(row[0]).strip() if row else ""
        if res.lower() == "ok":
            return (True, "ok")
        return (False, res or "quick_check returned empty result")
    except sqlite3.DatabaseError as exc:
        return (False, str(exc))
    except Exception as exc:
        return (False, str(exc))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def migrate_database_directory(
    src_dir: Path | str,
    dest_dir: Path | str,
    *,
    progress_cb: Any = None,
    cancel_cb: Any = None,
) -> list[str]:
    """
    Safely copies ``catalog.db``, ``thumbnails.db``, and optional ``semantic_vectors.db``
    from ``src_dir`` to ``dest_dir`` in 1 MB chunks, verifies >= 1.25x free space and exact
    byte sizes, commits atomically via ``os.replace``, and removes source files (+ ``-wal`` /
    ``-shm``) only after all files succeed. Returns list of migrated filenames.
    """
    import os
    import shutil

    src = Path(src_dir).resolve()
    dst = Path(dest_dir).resolve()
    if src == dst:
        return []
    if dst.is_relative_to(src / "Original Images"):
        raise ValueError(
            f"Cannot relocate database directory into its own 'Original Images' subfolder: '{dst}'."
        )
    dst.mkdir(parents=True, exist_ok=True)

    # Checkpoint semantic_vectors.db WAL before copying so no uncheckpointed frames are lost.
    sem_path = src / "semantic_vectors.db"
    if sem_path.is_file() and (src / "semantic_vectors.db-wal").exists():
        sem_conn: sqlite3.Connection | None = None
        try:
            sem_conn = sqlite3.connect(str(sem_path), timeout=10.0)
            sem_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            sem_conn.commit()
        except Exception as exc:
            logger.warning("Could not checkpoint semantic_vectors.db WAL before migration: %s", exc)
        finally:
            if sem_conn is not None:
                try:
                    sem_conn.close()
                except Exception:
                    pass

    db_names = ("catalog.db", "thumbnails.db", "semantic_vectors.db")
    to_move: list[tuple[Path, Path, int, str]] = []
    total_bytes = 0
    for name in db_names:
        sp = src / name
        if sp.is_file():
            sz = sp.stat().st_size
            to_move.append((sp, dst / name, sz, name))
            total_bytes += sz

    src_vault = src / "Original Images"
    dst_vault = dst / "Original Images"
    if src_vault.is_dir():
        for sp in sorted(src_vault.rglob("*")):
            if sp.is_file():
                rel = sp.relative_to(src_vault)
                sz = sp.stat().st_size
                to_move.append((sp, dst_vault / rel, sz, f"Original Images/{rel.as_posix()}"))
                total_bytes += sz

    if not to_move:
        if src_vault.is_dir():
            dst_vault.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(src_vault, ignore_errors=True)
            return ["Original Images"]
        return []

    usage = shutil.disk_usage(dst)
    required = int(total_bytes * 1.25)
    if usage.free < required:
        need_mb = required / (1024 * 1024)
        free_mb = usage.free / (1024 * 1024)
        raise OSError(
            f"Not enough free disk space in '{dst}' (need {need_mb:.1f} MB with safety margin, only {free_mb:.1f} MB available)."
        )

    staged: list[tuple[Path, Path, Path, int, str]] = []
    bytes_done = 0
    chunk_size = 1024 * 1024  # 1 MB
    try:
        for sp, dp, expected_sz, label in to_move:
            dp.parent.mkdir(parents=True, exist_ok=True)
            part = dp.with_name(f"{dp.name}.migrating")
            with open(sp, "rb") as rf, open(part, "wb") as wf:
                while True:
                    if cancel_cb is not None and cancel_cb():
                        raise InterruptedError("Database relocation cancelled")
                    buf = rf.read(chunk_size)
                    if not buf:
                        break
                    wf.write(buf)
                    bytes_done += len(buf)
                    if progress_cb is not None:
                        progress_cb(bytes_done, total_bytes, label)
            actual_sz = part.stat().st_size
            if actual_sz != expected_sz:
                raise IOError(f"Size mismatch copying {label}: expected {expected_sz}, got {actual_sz}")
            staged.append((sp, part, dp, expected_sz, label))

        # Commit all staged files atomically
        migrated_names: list[str] = []
        for sp, part, dp, _sz, label in staged:
            os.replace(part, dp)
            if "/" not in label:
                migrated_names.append(sp.name)
        if src_vault.is_dir():
            migrated_names.append("Original Images")

        # Delete source files and stale WAL/SHM only after every destination file is committed
        for sp, _part, _dp, _sz, label in staged:
            suffixes = ("", "-wal", "-shm") if "/" not in label else ("",)
            for suffix in suffixes:
                cand = sp if not suffix else sp.with_name(sp.name + suffix)
                try:
                    if cand.exists():
                        cand.unlink()
                except OSError:
                    pass
        if src_vault.is_dir():
            shutil.rmtree(src_vault, ignore_errors=True)
        return migrated_names
    except Exception:
        for _sp, part, _dp, _sz, _label in staged:
            try:
                if part.exists():
                    part.unlink()
            except OSError:
                pass
        # Also clean up the active file being copied if it failed mid-copy
        for _sp, dp, _sz, _label in to_move:
            p_rem = dp.with_name(f"{dp.name}.migrating")
            try:
                if p_rem.exists():
                    p_rem.unlink()
            except OSError:
                pass
        raise
