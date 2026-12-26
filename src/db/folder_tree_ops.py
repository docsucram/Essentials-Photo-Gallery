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


def relocate_folder_tree_paths(
    engine: Any,
    folder_id: int,
    new_root_path: str,
    *,
    require_exists: bool = True,
) -> int:
    """
    Updates a root folder and all its descendant subfolders to a new disk path,
    preserving all media IDs, tags, faces, albums, and thumbnails, and clearing
    ``volume_offline = 0`` across the relocated subtree.
    Returns the number of folder rows updated.
    """
    from pathlib import Path
    from src.db.hybrid_sql_filters import _escape_like_term

    raw_new = str(new_root_path or "").strip()
    if not raw_new:
        raise ValueError("Target folder path cannot be empty.")
    norm_new = os.path.normpath(raw_new)
    if require_exists and not os.path.isdir(norm_new):
        raise ValueError(f"Target folder does not exist or is not a directory: {norm_new}")

    new_norm_cmp = normalize_folder_path(norm_new)
    new_name = Path(norm_new).name or norm_new

    with engine.write_lock:
        conn = engine.catalog_conn()
        row = conn.execute("SELECT id, path FROM folders WHERE id = ?;", (int(folder_id),)).fetchone()
        if row is None:
            return 0
        old_root = os.path.normpath(str(row["path"]))
        old_norm_cmp = normalize_folder_path(old_root)

        if new_norm_cmp == old_norm_cmp:
            raise ValueError("The selected folder is already at that location.")

        old_prefix_cmp = old_norm_cmp if old_norm_cmp.endswith("/") else f"{old_norm_cmp}/"
        if new_norm_cmp.startswith(old_prefix_cmp):
            raise ValueError("Cannot relink a folder into one of its own subfolders.")

        # Match descendants strictly with escaped SQL LIKE wildcards (%, _, \)
        escaped_prefix = _escape_like_term(old_prefix_cmp) + "%"
        desc_rows = conn.execute(
            """
            SELECT id, path FROM folders
            WHERE id != ?
              AND LOWER(REPLACE(path, '\\', '/')) LIKE ? ESCAPE '\\';
            """,
            (int(folder_id), escaped_prefix),
        ).fetchall()

        # Check for collision with any unrelated existing folder row
        all_rows = conn.execute("SELECT id, path FROM folders;").fetchall()
        for f in all_rows:
            fid = int(f["id"])
            if fid == int(folder_id):
                continue
            if normalize_folder_path(f["path"]) == new_norm_cmp:
                raise ValueError(
                    f"Another cataloged folder already uses that path: {f['path']}"
                )

        old_root_trimmed = old_root.rstrip("/\\")
        updates: list[tuple[str, str, int]] = [(norm_new, new_name, int(folder_id))]
        seen_ids: set[int] = {int(folder_id)}
        for f in desc_rows:
            fid = int(f["id"])
            if fid in seen_ids:
                continue
            f_path = os.path.normpath(str(f["path"]))
            f_norm_cmp = normalize_folder_path(f_path)
            if not f_norm_cmp.startswith(old_prefix_cmp):
                continue
            rel = f_path[len(old_root_trimmed) + 1 :]
            updated_path = os.path.normpath(os.path.join(norm_new, rel))
            updates.append((updated_path, Path(updated_path).name or updated_path, fid))
            seen_ids.add(fid)

        if updates:
            conn.executemany(
                "UPDATE folders SET path = ?, name = ?, volume_offline = 0 WHERE id = ?;",
                updates,
            )
            conn.commit()
        return len(updates)


def check_relocate_target_matches(
    engine: Any,
    folder_id: int,
    new_root_path: str,
    sample_limit: int = 50,
) -> tuple[int, int, int]:
    """Check how many cataloged non-missing media files exist under ``new_root_path``.

    Uses lightweight ``os.scandir`` / ``os.path.exists`` metadata checks only (never opens
    file contents or triggers OneDrive cloud placeholder hydration).
    Returns ``(matched_count, sampled_count, total_item_count)``.
    """
    raw_new = str(new_root_path or "").strip()
    if not raw_new:
        return (0, 0, 0)
    norm_new = os.path.normpath(raw_new)

    conn = engine.catalog_conn()
    root_row = conn.execute("SELECT id, path FROM folders WHERE id = ?;", (int(folder_id),)).fetchone()
    if root_row is None:
        return (0, 0, 0)

    old_root = os.path.normpath(str(root_row["path"]))
    old_root_trimmed = old_root.rstrip("/\\")
    old_norm_cmp = normalize_folder_path(old_root)
    old_prefix_cmp = old_norm_cmp if old_norm_cmp.endswith("/") else f"{old_norm_cmp}/"

    all_folders = [
        {"id": int(r["id"]), "parent_id": r["parent_id"], "path": str(r["path"])}
        for r in conn.execute("SELECT id, parent_id, path FROM folders;").fetchall()
    ]
    subtree_ids = collect_descendant_folder_ids(all_folders, [int(folder_id)], include_base=True)
    if not subtree_ids:
        return (0, 0, 0)

    total_items = 0
    for i in range(0, len(subtree_ids), 900):
        chunk = subtree_ids[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        cnt_row = conn.execute(
            f"SELECT COUNT(*) FROM media WHERE COALESCE(is_missing, 0) = 0 AND folder_id IN ({ph});",
            chunk,
        ).fetchone()
        total_items += int(cnt_row[0]) if cnt_row else 0

    if total_items == 0:
        return (0, 0, 0)

    limit = max(1, int(sample_limit))
    sample_rows: list[Any] = []
    for i in range(0, len(subtree_ids), 900):
        remaining = limit - len(sample_rows)
        if remaining <= 0:
            break
        chunk = subtree_ids[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        sample_rows.extend(
            conn.execute(
                f"""
                SELECT f.path AS folder_path, m.filename
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE COALESCE(m.is_missing, 0) = 0 AND m.folder_id IN ({ph})
                LIMIT ?;
                """,
                [*chunk, remaining],
            ).fetchall()
        )

    dir_cache: dict[str, set[str] | None] = {}
    matched = 0
    for r in sample_rows:
        fname = str(r["filename"] or "")
        if not fname:
            continue
        f_path = os.path.normpath(str(r["folder_path"] or ""))
        f_norm_cmp = normalize_folder_path(f_path)
        if f_norm_cmp == old_norm_cmp:
            rel_dir = ""
        elif f_norm_cmp.startswith(old_prefix_cmp):
            rel_dir = f_path[len(old_root_trimmed) + 1 :]
        else:
            rel_dir = ""
        target_dir = os.path.normpath(os.path.join(norm_new, rel_dir)) if rel_dir else norm_new
        entries = dir_cache.get(target_dir)
        if target_dir not in dir_cache:
            try:
                with os.scandir(target_dir) as it:
                    entries = {entry.name.lower() for entry in it}
            except OSError:
                entries = None
            dir_cache[target_dir] = entries
        if entries is not None:
            if fname.lower() in entries:
                matched += 1
        elif os.path.exists(os.path.join(target_dir, fname)):
            matched += 1

    return (matched, len(sample_rows), total_items)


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


def stamp_folder_volume_identity(
    conn: Any,
    folder_id: int,
    path: str,
    volume_info: Any = None,
) -> bool:
    """
    Stores volume_guid, volume_serial, and volume_label on a root folder row.
    Does not commit so callers can batch multiple updates inside one write_lock.
    """
    from src.utils.volume_identity import get_volume_info_for_path

    info = volume_info if volume_info is not None else get_volume_info_for_path(path)
    if info is None:
        return False
    conn.execute(
        """
        UPDATE folders
        SET volume_guid = ?, volume_serial = ?, volume_label = ?
        WHERE id = ?
          AND (COALESCE(volume_guid, '') != ?
               OR COALESCE(volume_serial, '') != ?
               OR COALESCE(volume_label, '') != ?);
        """,
        (
            info.volume_guid or None,
            info.volume_serial or None,
            info.volume_label or None,
            int(folder_id),
            info.volume_guid or "",
            info.volume_serial or "",
            info.volume_label or "",
        ),
    )
    return True


def auto_relink_offline_roots_by_volume(
    engine: Any,
    mounted_volumes: Sequence[Any] | None = None,
    *,
    path_exists_fn: Any = os.path.isdir,
) -> list[dict[str, Any]]:
    """
    Detects monitored root folders whose saved path is missing on disk (drive letter shifted)
    and auto-relinks them when volume_guid or volume_serial matches a currently mounted volume.
    Preserves all media IDs, tags, albums, faces, thumbnails, and pending metadata_dirty flags.
    """
    from src.utils.volume_identity import (
        list_mounted_volumes,
        resolve_relocated_volume_path,
        split_drive_and_relpath,
    )

    vols = list(mounted_volumes) if mounted_volumes is not None else list_mounted_volumes()
    if not vols:
        return []

    conn = engine.catalog_conn()
    roots = conn.execute(
        """
        SELECT id, path, name, volume_guid, volume_serial, volume_label
        FROM folders
        WHERE parent_id IS NULL
          AND COALESCE(monitor_mode, 'always') = 'always'
          AND (COALESCE(volume_guid, '') != '' OR COALESCE(volume_serial, '') != '');
        """
    ).fetchall()
    if not roots:
        return []

    relinked: list[dict[str, Any]] = []
    for r in roots:
        fid = int(r["id"])
        old_path = os.path.normpath(str(r["path"]))
        if path_exists_fn(old_path):
            continue
        resolved = resolve_relocated_volume_path(
            old_path,
            r["volume_guid"],
            r["volume_serial"],
            vols,
            path_exists_fn=path_exists_fn,
        )
        if resolved is None:
            continue
        new_path_obj, vol_info = resolved
        new_path = os.path.normpath(str(new_path_obj))
        if normalize_folder_path(new_path) == normalize_folder_path(old_path):
            continue

        # Skip if another unrelated folder row already occupies the target path
        collision = False
        for er in conn.execute("SELECT id, path FROM folders;").fetchall():
            if int(er["id"]) != fid and normalize_folder_path(er["path"]) == normalize_folder_path(new_path):
                collision = True
                break
        if collision:
            continue

        try:
            updated_count = relocate_folder_tree_paths(engine, fid, new_path, require_exists=False)
        except ValueError:
            continue

        # Stamp updated volume_label / identity and clear volume_offline across subtree
        all_rows = [
            {"id": int(fr["id"]), "parent_id": fr["parent_id"], "path": str(fr["path"])}
            for fr in conn.execute("SELECT id, parent_id, path FROM folders;").fetchall()
        ]
        subtree_ids = collect_descendant_folder_ids(all_rows, [fid], include_base=True)
        with engine.write_lock:
            conn.execute(
                "UPDATE folders SET volume_guid = ?, volume_serial = ?, volume_label = ? WHERE id = ?;",
                (vol_info.volume_guid or None, vol_info.volume_serial or None, vol_info.volume_label or None, fid),
            )
            for i in range(0, len(subtree_ids), 500):
                chunk = subtree_ids[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                conn.execute(
                    f"UPDATE folders SET volume_offline = 0 WHERE id IN ({ph}) AND COALESCE(volume_offline, 0) = 1;",
                    chunk,
                )
            conn.commit()

        old_parts = split_drive_and_relpath(old_path)
        new_parts = split_drive_and_relpath(new_path)
        relinked.append(
            {
                "id": fid,
                "old_path": old_path,
                "new_path": new_path,
                "old_drive": old_parts[0] if old_parts else "",
                "new_drive": new_parts[0] if new_parts else vol_info.drive_letter,
                "volume_label": vol_info.volume_label or str(r["volume_label"] or ""),
                "updated_folders": updated_count,
            }
        )
    return relinked

