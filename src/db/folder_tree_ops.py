"""Pure-DB folder tree relocation & move helpers extracted from CatalogRepository."""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def normalize_folder_path(path: str | None) -> str:
    """Normalize a folder path for slash- and case-insensitive prefix comparisons."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    norm = os.path.normpath(raw).replace("\\", "/")
    stripped = norm.rstrip("/")
    return (stripped if stripped else norm).lower()


def collect_descendant_folder_ids(
    folders: Mapping[int, Mapping[str, Any]] | Iterable[Mapping[str, Any]],
    base_ids: Sequence[int],
    *,
    include_base: bool = True,
) -> list[int]:
    """Return descendant folder IDs matching either ``parent_id`` links or disk path prefixes.

    Using both prevents cascading policy changes from skipping subfolders whose
    ``parent_id`` is NULL/stale or whose intermediate parent row is absent from ``folders``.
    """
    if isinstance(folders, Mapping):
        folder_map: dict[int, Mapping[str, Any]] = {int(k): v for k, v in folders.items()}
    else:
        folder_map = {int(row["id"]): row for row in folders if row.get("id") is not None}

    base_clean: list[int] = []
    base_seen: set[int] = set()
    for fid in base_ids:
        fid_i = int(fid)
        if fid_i not in base_seen:
            base_seen.add(fid_i)
            base_clean.append(fid_i)
    if not base_clean:
        return []

    children_by_parent: dict[int, list[int]] = {}
    norm_paths: dict[int, str] = {}
    for cid, row in folder_map.items():
        pid = row.get("parent_id")
        if pid is not None:
            children_by_parent.setdefault(int(pid), []).append(cid)
        norm_p = normalize_folder_path(row.get("path"))
        if norm_p:
            norm_paths[cid] = norm_p

    # Seed BFS with base_ids and track all discovered descendant IDs
    visited: set[int] = set(base_clean)
    desc_ordered: list[int] = []
    queue: list[int] = list(base_clean)

    while queue:
        cur = queue.pop(0)
        for child_id in children_by_parent.get(cur, []):
            if child_id not in visited:
                visited.add(child_id)
                desc_ordered.append(child_id)
                queue.append(child_id)

    # Also match any folder whose normalized path is strictly under a base/visited folder prefix
    prefixes: list[str] = []
    seen_prefixes: set[str] = set()
    for fid in visited:
        np = norm_paths.get(fid)
        if not np:
            continue
        pref = np if np.endswith("/") else f"{np}/"
        if pref not in seen_prefixes:
            seen_prefixes.add(pref)
            prefixes.append(pref)

    if prefixes:
        # Sort shortest-first to prune redundant child prefixes cheaply
        prefixes.sort(key=len)
        minimal_prefixes: list[str] = []
        for pref in prefixes:
            if not any(pref.startswith(mp) for mp in minimal_prefixes):
                minimal_prefixes.append(pref)

        extra_queue: list[int] = []
        for cid, cpath in norm_paths.items():
            if cid in visited:
                continue
            if any(cpath.startswith(mp) for mp in minimal_prefixes):
                visited.add(cid)
                desc_ordered.append(cid)
                extra_queue.append(cid)

        # Follow parent_id links below any newly discovered path-matched folder
        while extra_queue:
            cur = extra_queue.pop(0)
            for child_id in children_by_parent.get(cur, []):
                if child_id not in visited:
                    visited.add(child_id)
                    desc_ordered.append(child_id)
                    extra_queue.append(child_id)

    if include_base:
        return base_clean + desc_ordered
    return desc_ordered


def lookup_inherited_folder_policy(
    conn: Any,
    path: str,
    parent_id: int | None,
) -> tuple[str, int, int, int, int]:
    """Return ``(monitor_mode, scan_faces, scan_ocr, scan_semantic, is_private)`` for a new folder.

    Inherits from ``parent_id`` if present, otherwise from the nearest existing ancestor folder
    matching the normalized disk path. Excluded parent mode falls back to ``'always'`` so an
    explicitly inserted subfolder isn't silently excluded unless marked excluded itself.
    """
    defaults = ("always", 1, 0, 1, 0)
    row = None
    if parent_id is not None:
        row = conn.execute(
            """
            SELECT COALESCE(monitor_mode, 'always'),
                   COALESCE(scan_faces, 1),
                   COALESCE(scan_ocr, 0),
                   COALESCE(scan_semantic, 1),
                   COALESCE(is_private, 0)
            FROM folders WHERE id = ? LIMIT 1;
            """,
            (int(parent_id),),
        ).fetchone()
    else:
        norm_p = normalize_folder_path(path)
        if norm_p:
            all_rows = conn.execute(
                """
                SELECT path,
                       COALESCE(monitor_mode, 'always'),
                       COALESCE(scan_faces, 1),
                       COALESCE(scan_ocr, 0),
                       COALESCE(scan_semantic, 1),
                       COALESCE(is_private, 0)
                FROM folders;
                """
            ).fetchall()
            best_len = -1
            for r in all_rows:
                cand_norm = normalize_folder_path(r[0])
                if not cand_norm:
                    continue
                pref = cand_norm if cand_norm.endswith("/") else f"{cand_norm}/"
                if norm_p.startswith(pref) and len(cand_norm) > best_len:
                    best_len = len(cand_norm)
                    row = r[1:]
    if row is None:
        return defaults
    mode = str(row[0] or "always").strip().lower()
    if mode not in ("always", "once"):
        mode = "always"
    return (mode, int(row[1]), int(row[2]), int(row[3]), int(row[4]))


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
        all_rows = conn.execute("SELECT id, parent_id, path FROM folders;").fetchall()
        if target_parent_id is not None:
            tp_id = int(target_parent_id)
            if tp_id == int(folder_id):
                raise ValueError(f"Cannot move folder {folder_id} into itself.")
            folders_map = [
                {"id": int(r["id"]), "parent_id": r["parent_id"], "path": str(r["path"])}
                for r in all_rows
            ]
            desc_ids = set(collect_descendant_folder_ids(folders_map, [int(folder_id)], include_base=True))
            if tp_id in desc_ids:
                raise ValueError(f"Cannot move folder {folder_id} into its own descendant folder {tp_id}.")
        old_root = os.path.normpath(str(row["path"]))
        old_prefix_slash = (old_root.rstrip("/\\") + "/").lower()
        old_prefix_bslash = (old_root.rstrip("/\\") + "\\").lower()

        conn.execute(
            "UPDATE folders SET path = ?, name = ?, parent_id = ? WHERE id = ?;",
            (norm_new, new_name, target_parent_id, folder_id),
        )
        updated_count = 1

        all_folders = [r for r in all_rows if int(r["id"]) != int(folder_id)]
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
