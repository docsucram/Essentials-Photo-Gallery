"""
Persistent import_history ledger, latest-batch queries, and 3-tier duplicate index helpers for CatalogRepository.

Strictly Qt-free and cv2-free.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

LEGACY_BATCH_GAP_SECONDS = 600


def _norm_path(raw: str | None) -> str:
    if not raw:
        return ""
    return os.path.normpath(str(raw)).replace("/", "\\").lower()


def record_import_history_entry(
    engine: Any,
    source_key: str,
    orig_filename: str,
    orig_size: int,
    orig_date_epoch: int | None,
    dest_path: str,
    dest_media_id: int | None = None,
    batch_id: str | None = None,
) -> None:
    """Records a verified imported file in the persistent import_history ledger."""
    eff_batch = str(batch_id).strip() if batch_id else None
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
                imported_at,
                batch_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                str(source_key or ""),
                str(orig_filename or ""),
                int(orig_size),
                int(orig_date_epoch) if orig_date_epoch is not None else None,
                str(dest_path) if dest_path is not None else None,
                int(dest_media_id) if dest_media_id is not None else None,
                int(time.time()),
                eff_batch,
            ),
        )
        conn.commit()


def _visible_media_where(include_private: bool) -> str:
    priv_sql = "" if include_private else "AND COALESCE(f.is_private, 0) = 0 "
    return (
        "COALESCE(m.is_missing, 0) = 0 "
        "AND (m.stack_parent_id IS NULL OR m.stack_parent_id = m.id) "
        "AND m.live_companion_for_id IS NULL "
        "AND COALESCE(f.monitor_mode, 'always') != 'excluded' "
        f"{priv_sql}"
    )


def _resolve_visible_media_for_history_rows(
    conn: Any,
    rows: list[tuple[Any, ...]],
    *,
    include_private: bool,
) -> list[tuple[int, str, str, int, int, int]]:
    """
    Resolves import_history rows (id, batch_id, source_key, imported_at, dest_media_id, dest_path)
    to active, visible media rows using dest_media_id PK lookups first and normalized dest_path
    fallback only when a row lacks dest_media_id.
    Returns list of (media_id, batch_id, source_key, imported_at, added_sort, ih_id).
    """
    if not rows:
        return []

    vis_where = _visible_media_where(include_private)
    by_id: dict[int, int] = {}
    by_path: dict[str, tuple[int, int]] = {}

    candidate_ids = sorted({int(r[4]) for r in rows if r[4] is not None})
    needs_path_lookup = any(r[4] is None and r[5] for r in rows)

    if candidate_ids:
        for i in range(0, len(candidate_ids), 500):
            chunk = candidate_ids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            for m_id, added_sort in conn.execute(
                f"""
                SELECT m.id, COALESCE(m.added_at, m.mtime, 0)
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.id IN ({ph}) AND {vis_where};
                """,
                chunk,
            ).fetchall():
                by_id[int(m_id)] = int(added_sort or 0)

    if needs_path_lookup:
        # Resolve legacy dest_media_id IS NULL rows using indexed folders(path) + idx_media_folder_id
        # lookups instead of scanning the entire media table.
        legacy_dir_to_files: dict[str, set[str]] = {}
        path_candidates: set[str] = set()
        for _ih_id, _batch_id, _src, _ts, dest_media_id, dest_path in rows:
            if dest_media_id is None and dest_path:
                norm_full = os.path.normpath(str(dest_path))
                d_raw = os.path.dirname(norm_full)
                fname = os.path.basename(norm_full)
                if d_raw and fname:
                    legacy_dir_to_files.setdefault(d_raw, set()).add(fname)
                    path_candidates.add(d_raw)
                    path_candidates.add(d_raw.replace("/", "\\"))
                    path_candidates.add(d_raw.replace("\\", "/"))

        if path_candidates:
            cand_dirs = sorted(path_candidates)
            matched_folders: list[tuple[int, str]] = []
            for i in range(0, len(cand_dirs), 500):
                chunk = cand_dirs[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                for f_id, f_path in conn.execute(
                    f"SELECT id, path FROM folders WHERE path IN ({ph});",
                    chunk,
                ).fetchall():
                    matched_folders.append((int(f_id), str(f_path or "")))

            if matched_folders:
                fids = sorted({fid for fid, _ in matched_folders})
                for i in range(0, len(fids), 500):
                    chunk = fids[i : i + 500]
                    ph = ",".join("?" for _ in chunk)
                    for m_id, f_path, fname, added_sort in conn.execute(
                        f"""
                        SELECT m.id, f.path, m.filename, COALESCE(m.added_at, m.mtime, 0)
                        FROM media m
                        JOIN folders f ON f.id = m.folder_id
                        WHERE m.folder_id IN ({ph}) AND {vis_where};
                        """,
                        chunk,
                    ).fetchall():
                        mid = int(m_id)
                        asort = int(added_sort or 0)
                        by_id[mid] = asort
                        full = os.path.join(str(f_path or ""), str(fname or ""))
                        by_path[_norm_path(full)] = (mid, asort)

    resolved: list[tuple[int, str, str, int, int, int]] = []
    for ih_id, batch_id, source_key, imported_at, dest_media_id, dest_path in rows:
        mid: int | None = None
        asort = 0
        if dest_media_id is not None:
            cand = int(dest_media_id)
            if cand in by_id:
                mid = cand
                asort = by_id[cand]
        elif dest_path:
            hit = by_path.get(_norm_path(str(dest_path)))
            if hit is not None:
                mid, asort = hit
        if mid is not None:
            bval = str(batch_id).strip() if batch_id is not None else ""
            resolved.append((mid, bval, str(source_key or ""), int(imported_at or 0), asort, int(ih_id)))
    return resolved


def get_latest_import_batch_summary(
    engine: Any,
    include_private: bool = False,
) -> dict[str, Any]:
    """
    Returns metadata and visible media IDs for the most recent import batch:
    {"batch_id": str | None, "count": int, "imported_at": int | None, "media_ids": list[int]}.
    """
    empty: dict[str, Any] = {"batch_id": None, "count": 0, "imported_at": None, "media_ids": []}
    conn = engine.catalog_conn()
    try:
        # Fast covering-index short-circuit (< 1 ms) when import_history is empty.
        if conn.execute("SELECT 1 FROM import_history LIMIT 1;").fetchone() is None:
            return empty
        rows = conn.execute(
            """
            SELECT id, batch_id, source_key, imported_at, dest_media_id, dest_path
            FROM import_history
            ORDER BY imported_at DESC, id DESC;
            """
        ).fetchall()
    except Exception:
        return empty

    if not rows:
        return empty

    resolved = _resolve_visible_media_for_history_rows(conn, rows, include_private=include_private)
    if not resolved:
        return empty

    newest_mid, newest_batch, newest_src, newest_ts, newest_asort, _newest_ih_id = resolved[0]
    chosen: dict[int, int] = {}

    if newest_batch:
        for mid, bval, _src, _ts, asort, _ih_id in resolved:
            if bval == newest_batch:
                if mid not in chosen or asort > chosen[mid]:
                    chosen[mid] = asort
        out_batch_id: str | None = newest_batch
    else:
        prev_ts = newest_ts
        chosen[newest_mid] = newest_asort
        for mid, bval, src, ts, asort, _ih_id in resolved[1:]:
            if bval:
                continue
            if src != newest_src:
                continue
            if prev_ts - ts > LEGACY_BATCH_GAP_SECONDS:
                break
            prev_ts = ts
            if mid not in chosen or asort > chosen[mid]:
                chosen[mid] = asort
        out_batch_id = None

    ordered_ids = [mid for mid, _asort in sorted(chosen.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)]
    return {
        "batch_id": out_batch_id,
        "count": len(ordered_ids),
        "imported_at": newest_ts,
        "media_ids": ordered_ids,
    }


def get_latest_import_batch_media_ids(
    engine: Any,
    include_private: bool = False,
) -> list[int]:
    """Returns active, visible media IDs belonging to the most recent import batch."""
    return list(get_latest_import_batch_summary(engine, include_private=include_private)["media_ids"])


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
    """Mixin adding import_history ledger and latest-batch helpers to CatalogRepository."""

    def record_import_history_entry(
        self,
        source_key: str,
        orig_filename: str,
        orig_size: int,
        orig_date_epoch: int | None,
        dest_path: str,
        dest_media_id: int | None = None,
        batch_id: str | None = None,
    ) -> None:
        record_import_history_entry(
            self.engine,  # type: ignore[attr-defined]
            source_key=source_key,
            orig_filename=orig_filename,
            orig_size=orig_size,
            orig_date_epoch=orig_date_epoch,
            dest_path=dest_path,
            dest_media_id=dest_media_id,
            batch_id=batch_id,
        )

    def get_latest_import_batch_summary(self, include_private: bool | None = None) -> dict[str, Any]:
        inc = bool(getattr(self, "include_private", False)) if include_private is None else bool(include_private)
        return get_latest_import_batch_summary(self.engine, include_private=inc)  # type: ignore[attr-defined]

    def get_latest_import_batch_media_ids(self, include_private: bool | None = None) -> list[int]:
        inc = bool(getattr(self, "include_private", False)) if include_private is None else bool(include_private)
        return get_latest_import_batch_media_ids(self.engine, include_private=inc)  # type: ignore[attr-defined]

    def load_import_dedup_index(self) -> dict[str, Any]:
        return load_import_dedup_index(self.engine)  # type: ignore[attr-defined]
