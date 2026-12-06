"""Pure-DB folder tree relocation & move helpers extracted from CatalogRepository."""
from __future__ import annotations

import os
from typing import Any


def relocate_folder_tree_paths(engine: Any, folder_id: int, new_root_path: str) -> int:
    """
    Updates a root folder and all its descendant subfolders to a new disk path,
    preserving all media IDs, tags, faces, albums, and thumbnails.
    Returns the number of folder rows updated.
    """
    norm_new = os.path.normpath(str(new_root_path))
    new_name = os.path.basename(norm_new) or norm_new
    with engine.write_lock:
        conn = engine.catalog_conn()
        row = conn.execute("SELECT id, path FROM folders WHERE id = ?;", (folder_id,)).fetchone()
        if row is None:
            return 0
        old_root = os.path.normpath(str(row["path"]))
        old_prefix_slash = (old_root.rstrip("/\\") + "/").lower()
        old_prefix_bslash = (old_root.rstrip("/\\") + "\\").lower()

        all_folders = conn.execute("SELECT id, path FROM folders;").fetchall()
        updates: list[tuple[str, str, int]] = []
        for f in all_folders:
            fid = int(f["id"])
            f_path = str(f["path"])
            if fid == folder_id:
                updates.append((norm_new, new_name, fid))
                continue
            f_lower = os.path.normpath(f_path).lower()
            if f_lower.startswith(old_prefix_slash) or f_lower.startswith(old_prefix_bslash):
                rel = os.path.normpath(f_path)[len(old_root.rstrip("/\\")) + 1:]
                updated_path = os.path.normpath(os.path.join(norm_new, rel))
                updates.append((updated_path, os.path.basename(updated_path) or updated_path, fid))

        if updates:
            conn.executemany(
                "UPDATE folders SET path = ?, name = ? WHERE id = ?;",
                updates,
            )
            conn.commit()
        return len(updates)


def move_folder_tree_paths(
    engine: Any,
    folder_id: int,
    target_parent_id: int | None,
    new_root_path: str,
) -> int:
    """
    Moves a folder and all its descendant subfolders to a new parent folder and disk path,
    preserving all media IDs, tags, faces, albums, and thumbnails.
    Returns the number of folder rows updated.
    """
    norm_new = os.path.normpath(str(new_root_path))
    new_name = os.path.basename(norm_new) or norm_new
    with engine.write_lock:
        conn = engine.catalog_conn()
        row = conn.execute("SELECT id, path FROM folders WHERE id = ?;", (folder_id,)).fetchone()
        if row is None:
            return 0
        old_root = os.path.normpath(str(row["path"]))
        old_prefix_slash = (old_root.rstrip("/\\") + "/").lower()
        old_prefix_bslash = (old_root.rstrip("/\\") + "\\").lower()

        conn.execute(
            "UPDATE folders SET path = ?, name = ?, parent_id = ? WHERE id = ?;",
            (norm_new, new_name, target_parent_id, folder_id),
        )
        updated_count = 1

        all_folders = conn.execute("SELECT id, path FROM folders WHERE id != ?;", (folder_id,)).fetchall()
        updates: list[tuple[str, str, int]] = []
        for f in all_folders:
            fid = int(f["id"])
            f_path = str(f["path"])
            f_lower = os.path.normpath(f_path).lower()
            if f_lower.startswith(old_prefix_slash) or f_lower.startswith(old_prefix_bslash):
                rel = os.path.normpath(f_path)[len(old_root.rstrip("/\\")) + 1:]
                updated_path = os.path.normpath(os.path.join(norm_new, rel))
                updates.append((updated_path, os.path.basename(updated_path) or updated_path, fid))

        if updates:
            conn.executemany(
                "UPDATE folders SET path = ?, name = ? WHERE id = ?;",
                updates,
            )
            updated_count += len(updates)
        conn.commit()
        return updated_count
