"""Database helpers for per-folder Google Picasa import, dismiss, and recovery state."""

from __future__ import annotations

import os
from typing import Any


def _norm_mtimes(folder_mtimes: dict[str, int]) -> dict[str, int]:
    norm_targets: dict[str, int] = {}
    for k, v in folder_mtimes.items():
        if not k:
            continue
        nk = os.path.normcase(os.path.normpath(str(k)))
        try:
            norm_targets[nk] = int(v)
        except (TypeError, ValueError):
            norm_targets[nk] = 0
    return norm_targets


def get_folders_with_picasa_state(repo: Any) -> list[dict[str, Any]]:
    """Returns folder id, path, and Picasa import/dismiss/recovery state for active catalog folders."""
    conn = repo.engine.catalog_conn()
    clause = repo._private_folder_clause("f")
    rows = conn.execute(
        f"""
        SELECT f.id, f.path, f.picasa_imported_mtime,
               f.picasa_dismissed_mtime,
               COALESCE(f.picasa_unresolved_faces, 0) AS picasa_unresolved_faces
        FROM folders f
        WHERE {clause}
        ORDER BY f.path COLLATE NOCASE ASC;
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_picasa_imported_mtimes(repo: Any) -> dict[str, int]:
    """Returns `{norm_folder_key(path): int(picasa_imported_mtime)}` for imported folders."""
    conn = repo.engine.catalog_conn()
    rows = conn.execute(
        "SELECT path, picasa_imported_mtime FROM folders WHERE picasa_imported_mtime IS NOT NULL;"
    ).fetchall()
    out: dict[str, int] = {}
    for r in rows:
        nk = os.path.normcase(os.path.normpath(str(r[0])))
        try:
            out[nk] = int(r[1])
        except (TypeError, ValueError):
            continue
    return out


def mark_picasa_folders_dismissed_db(repo: Any, folder_mtimes: dict[str, int]) -> int:
    """Persists `folders.picasa_dismissed_mtime` for matching normalized paths in one transaction."""
    norm_targets = _norm_mtimes(folder_mtimes) if folder_mtimes else {}
    if not norm_targets:
        return 0
    with repo.engine.write_lock:
        conn = repo.engine.catalog_conn()
        updates = [
            (norm_targets[nk], int(r[0]))
            for r in conn.execute("SELECT id, path FROM folders;").fetchall()
            if (nk := os.path.normcase(os.path.normpath(str(r[1])))) in norm_targets
        ]
        if updates:
            conn.executemany("UPDATE folders SET picasa_dismissed_mtime = ? WHERE id = ?;", updates)
            conn.commit()
        return len(updates)


def mark_picasa_folders_imported_db(
    repo: Any,
    folder_mtimes: dict[str, int],
    *,
    unresolved_faces_by_folder: dict[str, int] | None = None,
) -> int:
    """Updates `folders.picasa_imported_mtime`, clears `picasa_dismissed_mtime`, and stores `picasa_unresolved_faces`."""
    norm_targets = _norm_mtimes(folder_mtimes) if folder_mtimes else {}
    if not norm_targets:
        return 0
    norm_unresolved = _norm_mtimes(unresolved_faces_by_folder) if unresolved_faces_by_folder else {}
    with repo.engine.write_lock:
        conn = repo.engine.catalog_conn()
        updates = [
            (norm_targets[nk], max(0, norm_unresolved.get(nk, 0)), int(r[0]))
            for r in conn.execute("SELECT id, path FROM folders;").fetchall()
            if (nk := os.path.normcase(os.path.normpath(str(r[1])))) in norm_targets
        ]
        if updates:
            conn.executemany(
                "UPDATE folders SET picasa_imported_mtime = ?, picasa_dismissed_mtime = NULL, "
                "picasa_unresolved_faces = ? WHERE id = ?;",
                updates,
            )
            conn.commit()
        return len(updates)
