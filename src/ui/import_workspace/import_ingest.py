"""
Instant off-thread catalog ingest for imported files (`src/ui/import_workspace/import_ingest.py`).

Registers transferred files directly into `catalog.db` on the transfer worker thread
so finishing an import never freezes the GUI thread, preserving pre-import EXIF
rotation, star ratings, Pick flags, tags, static albums, author, and non-destructive
Look / User Edit Preset recipes.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.core.import_engine import ImportPlanEntry, SUPPORTED_VIDEO_EXTS, compose_exif_orientation
from src.imaging.recipe_constants import PhotoAdjustmentRecipe
from src.imaging.recipe_persistence import compute_file_sig, serialize_recipe_envelope
from src.utils.media_metadata import extract_media_metadata

logger = logging.getLogger(__name__)


def _build_recipe_json_for_preset(preset_spec: Any) -> str | None:
    """Builds a versioned non-destructive recipe_json string for a Look or User Edit Preset."""
    if not preset_spec:
        return None
    if isinstance(preset_spec, tuple) and len(preset_spec) == 2:
        kind, val = preset_spec
        if kind == "look" and val and val != "none":
            rec = PhotoAdjustmentRecipe(effect=str(val))
            return serialize_recipe_envelope(rec)
        if kind == "user" and val:
            try:
                from src.core.edit_presets import apply_preset_to_recipe, get_user_preset_recipe

                preset_rec = get_user_preset_recipe(str(val))
                if preset_rec is not None:
                    rec = apply_preset_to_recipe(PhotoAdjustmentRecipe(), preset_rec)
                    return serialize_recipe_envelope(rec)
            except Exception as exc:
                logger.debug("Failed resolving user preset %s: %s", val, exc)
                return None
    return None


def _ensure_tag_id(catalog_repo: Any, tag_name: str) -> int | None:
    clean = tag_name.strip()
    if not clean:
        return None
    if hasattr(catalog_repo, "find_tag_by_leaf_name"):
        existing = catalog_repo.find_tag_by_leaf_name(clean)
        if existing and existing.get("id") is not None:
            return int(existing["id"])
    if hasattr(catalog_repo, "create_tag"):
        try:
            return int(catalog_repo.create_tag(clean))
        except Exception as exc:
            logger.debug("Failed creating tag '%s': %s", clean, exc)
    return None


def _lookup_folder_id_by_path(conn: Any, folder_path: Path) -> int | None:
    norm = os.path.normpath(str(folder_path))
    row = conn.execute(
        "SELECT id FROM folders WHERE LOWER(REPLACE(path, '/', '\\')) = LOWER(REPLACE(?, '/', '\\')) LIMIT 1;",
        (norm,),
    ).fetchone()
    return int(row[0]) if row is not None else None


def _ensure_folder_chain(
    catalog_repo: Any,
    dest_dir: Path,
    *,
    allow_new_root: bool = True,
) -> int | None:
    """
    Returns the `folders.id` for `dest_dir`, nesting it under its nearest existing
    ancestor folder in `catalog.db` when present (so subfolders of existing gallery
    folders never appear as detached roots). When `dest_dir` is outside all existing
    gallery folders and `allow_new_root` is False, returns None without adding it.
    """
    engine = catalog_repo.engine
    with engine.write_lock:
        conn = engine.catalog_conn()
        existing_id = _lookup_folder_id_by_path(conn, dest_dir)
        if existing_id is not None:
            return existing_id

        # Walk ancestors to find the nearest already-included parent folder
        ancestors_to_create: list[Path] = [dest_dir]
        ancestor_id: int | None = None
        cur = dest_dir.parent
        while cur != cur.parent:
            found_id = _lookup_folder_id_by_path(conn, cur)
            if found_id is not None:
                ancestor_id = found_id
                break
            ancestors_to_create.append(cur)
            cur = cur.parent

    if ancestor_id is not None:
        parent_id: int | None = ancestor_id
        for seg_path in reversed(ancestors_to_create):
            seg_norm = os.path.normpath(str(seg_path))
            try:
                seg_mtime = int(seg_path.stat().st_mtime)
            except OSError:
                seg_mtime = 0
            parent_id = catalog_repo.upsert_folder(
                seg_norm, seg_path.name or seg_norm, parent_id, seg_mtime
            )
        return parent_id

    if not allow_new_root:
        return None

    dest_norm = os.path.normpath(str(dest_dir))
    try:
        d_mtime = int(dest_dir.stat().st_mtime)
    except OSError:
        d_mtime = 0
    return catalog_repo.upsert_folder(dest_norm, dest_dir.name or dest_norm, None, d_mtime)


def ingest_imported_entries(
    catalog_repo: Any,
    imported_entries: Sequence[tuple[Path, ImportPlanEntry]],
    apply_options: dict[str, Any] | None = None,
    *,
    batch_id: str | None = None,
) -> tuple[list[int], int | None]:
    """
    Upserts transferred files into `catalog.db`, applying pre-import rotation, rating,
    flag, author, tags, album membership, and non-destructive look/preset recipes.
    Returns `(ingested_media_ids, resolved_album_id)`.
    """
    if catalog_repo is None or not imported_entries:
        return [], None

    opts = apply_options or {}
    tags = [str(t).strip() for t in (opts.get("tags") or ()) if str(t).strip()]
    author_opt = str(opts.get("author") or "").strip()
    album_id_opt = opts.get("album_id")
    new_album_name = str(opts.get("new_album_name") or "").strip()
    add_to_gallery = bool(opts.get("add_to_gallery", True))
    preset_recipe_json = _build_recipe_json_for_preset(opts.get("preset"))

    engine = catalog_repo.engine
    folder_id_cache: dict[str, int | None] = {}
    ingested_ids: list[int] = []

    for dest_path, entry in imported_entries:
        dest_path = Path(dest_path)
        if not dest_path.is_file():
            continue
        try:
            st = dest_path.stat()
        except OSError:
            continue

        parent = dest_path.parent
        parent_norm = os.path.normpath(str(parent))
        folder_key = os.path.normcase(parent_norm)
        if folder_key not in folder_id_cache:
            folder_id_cache[folder_key] = _ensure_folder_chain(
                catalog_repo, parent, allow_new_root=add_to_gallery
            )
        folder_id = folder_id_cache[folder_key]
        if folder_id is None:
            continue

        ext = dest_path.suffix.lower()
        is_video = ext in SUPPORTED_VIDEO_EXTS
        try:
            meta = extract_media_metadata(dest_path, is_video=is_video)
        except Exception:
            meta = {}

        base_orient = int(meta.get("orientation") or 1)
        rot_deg = int(getattr(entry, "rotation_deg", 0) or 0) % 360
        final_orient = compose_exif_orientation(base_orient, rot_deg)
        metadata_dirty = 1 if (rot_deg != 0 and not is_video) else 0

        rating = int(getattr(entry, "rating", 0) or 0)
        if rating <= 0:
            rating = int(meta.get("rating") or 0)
        rating = max(0, min(5, rating))

        # media.flag has CHECK (flag IN (0, 1))
        raw_flag = int(getattr(entry, "flag", 0) or 0)
        db_flag = 1 if raw_flag == 1 else 0

        author_val = author_opt or meta.get("author")
        date_taken = meta.get("date_taken")
        if date_taken is None and entry.candidate.date_taken is not None:
            import calendar
            date_taken = int(calendar.timegm(entry.candidate.date_taken.timetuple()))

        recipe_json = preset_recipe_json if (preset_recipe_json and not is_video) else None
        recipe_sig = compute_file_sig(dest_path) if recipe_json else None

        with engine.write_lock:
            import time as _time
            conn = engine.catalog_conn()
            cur = conn.execute(
                """
                INSERT INTO media (
                    folder_id, filename, ext, size, mtime, date_taken, added_at,
                    rating, flag, width, height, orientation,
                    lat, lon, caption, camera_make, camera_model, author,
                    exposure_time, f_number, focal_length, iso,
                    is_video, duration_ms, metadata_dirty, is_missing, is_hdr,
                    recipe_json, recipe_file_sig
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(folder_id, filename) DO UPDATE SET
                    size = excluded.size,
                    mtime = excluded.mtime,
                    added_at = COALESCE(media.added_at, excluded.added_at),
                    date_taken = COALESCE(excluded.date_taken, media.date_taken),
                    rating = CASE WHEN excluded.rating > 0 THEN excluded.rating ELSE media.rating END,
                    flag = excluded.flag,
                    orientation = excluded.orientation,
                    author = COALESCE(excluded.author, media.author),
                    metadata_dirty = CASE WHEN excluded.metadata_dirty = 1 THEN 1 ELSE media.metadata_dirty END,
                    is_missing = 0,
                    is_hdr = excluded.is_hdr,
                    recipe_json = COALESCE(excluded.recipe_json, media.recipe_json),
                    recipe_file_sig = COALESCE(excluded.recipe_file_sig, media.recipe_file_sig)
                RETURNING id;
                """,
                (
                    folder_id,
                    dest_path.name,
                    ext.lstrip("."),
                    int(st.st_size),
                    int(st.st_mtime),
                    date_taken,
                    int(_time.time()),
                    rating,
                    db_flag,
                    meta.get("width"),
                    meta.get("height"),
                    final_orient,
                    meta.get("lat"),
                    meta.get("lon"),
                    str(meta.get("caption") or ""),
                    meta.get("camera_make"),
                    meta.get("camera_model"),
                    author_val,
                    meta.get("exposure_time"),
                    meta.get("f_number"),
                    meta.get("focal_length"),
                    meta.get("iso"),
                    1 if is_video else 0,
                    meta.get("duration_ms"),
                    metadata_dirty,
                    1 if meta.get("is_hdr") else 0,
                    recipe_json,
                    recipe_sig,
                ),
            )
            media_id = int(cur.fetchone()[0])
            norm_dest = os.path.normpath(str(dest_path))
            eff_batch = str(batch_id).strip() if batch_id else None
            updated = 0
            if eff_batch:
                ucur = conn.execute(
                    """
                    UPDATE import_history
                    SET dest_media_id = ?
                    WHERE batch_id = ?
                      AND LOWER(REPLACE(COALESCE(dest_path, ''), '/', '\\')) = LOWER(REPLACE(?, '/', '\\'));
                    """,
                    (media_id, eff_batch, norm_dest),
                )
                updated = int(ucur.rowcount or 0)
            if updated == 0:
                conn.execute(
                    """
                    UPDATE import_history
                    SET dest_media_id = ?
                    WHERE LOWER(REPLACE(COALESCE(dest_path, ''), '/', '\\')) = LOWER(REPLACE(?, '/', '\\'));
                    """,
                    (media_id, norm_dest),
                )
            conn.commit()

        # Ingest any existing XMP hierarchical tags and face/people regions read from sidecars/embedded XMP
        h_tags = meta.get("hierarchical_tags") or ()
        people_list = meta.get("people") or ()
        if h_tags or people_list:
            try:
                from src.workers.scanner_thumb_worker import _assign_tags_and_people_for_media

                _assign_tags_and_people_for_media(catalog_repo, media_id, h_tags, people_list)
            except Exception as exc:
                logger.debug("Failed ingesting XMP tags/people for %s: %s", dest_path, exc)

        ingested_ids.append(media_id)

    # Apply Tags
    if ingested_ids and tags:
        for tag_name in tags:
            tid = _ensure_tag_id(catalog_repo, tag_name)
            if tid is not None and hasattr(catalog_repo, "assign_tag"):
                try:
                    catalog_repo.assign_tag(ingested_ids, tid, mark_dirty=False)
                except Exception as exc:
                    logger.debug("Failed assigning tag '%s': %s", tag_name, exc)

    # Apply Album membership
    resolved_album_id: int | None = None
    if isinstance(album_id_opt, int):
        resolved_album_id = album_id_opt
    elif new_album_name and hasattr(catalog_repo, "create_album"):
        try:
            resolved_album_id = int(catalog_repo.create_album(new_album_name))
        except Exception as exc:
            logger.debug("Failed creating album '%s': %s", new_album_name, exc)

    if ingested_ids and resolved_album_id is not None and hasattr(catalog_repo, "add_media_to_album"):
        try:
            catalog_repo.add_media_to_album(resolved_album_id, ingested_ids)
        except Exception as exc:
            logger.debug("Failed adding imported media to album %s: %s", resolved_album_id, exc)

    return ingested_ids, resolved_album_id
