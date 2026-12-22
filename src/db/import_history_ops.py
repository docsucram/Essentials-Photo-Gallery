"""
Persistent import_history ledger and 3-tier duplicate index helpers for CatalogRepository.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any


def record_import_history_entry(
    engine: Any,
    source_key: str,
    orig_filename: str,
    orig_size: int,
    orig_date_epoch: int | None,
    dest_path: str,
    dest_media_id: int | None = None,
) -> None:
    """Records a verified imported file in the persistent import_history ledger."""
    with engine.write_lock:
        conn = engine.catalog_conn()
        conn.execute(
            """
            INSERT INTO import_history (
                source_key,
                orig_filename,
                orig_size,
                orig_date_epoch,
                dest_path,
                dest_media_id,
                imported_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                str(source_key or ""),
                str(orig_filename or ""),
                int(orig_size),
                int(orig_date_epoch) if orig_date_epoch is not None else None,
                str(dest_path) if dest_path is not None else None,
                int(dest_media_id) if dest_media_id is not None else None,
                int(time.time()),
            ),
        )
        conn.commit()


def load_import_dedup_index(engine: Any) -> dict[str, Any]:
    """
    Loads fast lookup sets/maps for 3-tier import duplicate detection:
    - history_name_size / history_size_date from import_history
    - catalog_name_size / catalog_size_date / catalog_stem_dates from active media rows
    """
    history_name_size: set[tuple[str, int]] = set()
    history_size_date: set[tuple[int, int]] = set()
    catalog_name_size: set[tuple[str, int]] = set()
    catalog_size_date: set[tuple[int, int]] = set()
    catalog_stem_dates: dict[str, list[int]] = {}

    conn = engine.catalog_conn()
    try:
        for orig_name, orig_size, orig_dt in conn.execute(
            "SELECT orig_filename, orig_size, orig_date_epoch FROM import_history;"
        ).fetchall():
            sz = int(orig_size or 0)
            if orig_name:
                history_name_size.add((str(orig_name).lower(), sz))
            if orig_dt is not None and sz > 0:
                history_size_date.add((sz, int(orig_dt)))
    except Exception:
        pass

    for fname, size, dt_taken in conn.execute(
        "SELECT filename, size, date_taken FROM media WHERE COALESCE(is_missing, 0) = 0;"
    ).fetchall():
        sz = int(size or 0)
        name_str = str(fname or "")
        if name_str:
            catalog_name_size.add((name_str.lower(), sz))
            if dt_taken is not None and int(dt_taken) != 0:
                stem_low = Path(name_str).stem.lower()
                if stem_low:
                    catalog_stem_dates.setdefault(stem_low, []).append(int(dt_taken))
        if dt_taken is not None and int(dt_taken) != 0 and sz > 0:
            catalog_size_date.add((sz, int(dt_taken)))

    for epochs in catalog_stem_dates.values():
        epochs.sort()

    return {
        "history_name_size": history_name_size,
        "history_size_date": history_size_date,
        "catalog_name_size": catalog_name_size,
        "catalog_size_date": catalog_size_date,
        "catalog_stem_dates": catalog_stem_dates,
    }


class ImportHistoryRepoMixin:
    """Mixin adding import_history ledger helpers to CatalogRepository."""

    def record_import_history_entry(
        self,
        source_key: str,
        orig_filename: str,
        orig_size: int,
        orig_date_epoch: int | None,
        dest_path: str,
        dest_media_id: int | None = None,
    ) -> None:
        record_import_history_entry(
            self.engine,  # type: ignore[attr-defined]
            source_key=source_key,
            orig_filename=orig_filename,
            orig_size=orig_size,
            orig_date_epoch=orig_date_epoch,
            dest_path=dest_path,
            dest_media_id=dest_media_id,
        )

    def load_import_dedup_index(self) -> dict[str, Any]:
        return load_import_dedup_index(self.engine)  # type: ignore[attr-defined]
