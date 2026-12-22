"""
Qt-free metadata reload helper for refreshing file-backed catalog metadata from disk.

Re-reads EXIF, IPTC, embedded XMP, XMP sidecars (`<stem>.xmp` / `<filename>.xmp`),
and optional ExifTool Tier-2/video/MakerNotes fields while preserving catalog-only
state (`added_at`, `is_favourite`, Pick `flag == 1`, album memberships,
`recipe_json` / `recipe_file_sig`, `original_backup_path`, OCR text, semantic
vectors, and `stack_parent_id`).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from src.utils.paths import is_cloud_only_stat

logger = logging.getLogger(__name__)


def _clear_conflict_skipped_for_id(media_id: int) -> None:
    """Removes a single media_id entry from xmp_sync_worker._CONFLICT_SKIPPED."""
    try:
        from src.workers import xmp_sync_worker

        with xmp_sync_worker._CONFLICT_SKIPPED_LOCK:
            xmp_sync_worker._CONFLICT_SKIPPED.pop(int(media_id), None)
    except Exception:
        pass


def _is_null_island(lat: Any, lon: Any) -> bool:
    """Returns True when coordinates are effectively (0.0, 0.0)."""
    if lat is None or lon is None:
        return False
    try:
        return abs(float(lat)) < 1e-5 and abs(float(lon)) < 1e-5
    except (TypeError, ValueError):
        return False


def _merge_xmp_and_exif(
    meta: dict[str, Any],
    xmp: dict[str, Any],
    is_video: bool,
) -> dict[str, Any]:
    """Merges standalone read_xmp_from_file() output into extract_media_metadata() output."""
    merged = dict(meta)
    if not xmp:
        return merged

    if xmp.get("rating") is not None:
        try:
            xr = int(xmp["rating"])
            if xr == -1:
                merged["rating"] = 0
                merged["is_rejected"] = 1
            elif 0 <= xr <= 5:
                merged["rating"] = xr
                merged["is_rejected"] = 0
        except (TypeError, ValueError):
            pass

    if xmp.get("caption"):
        merged["caption"] = str(xmp["caption"])
    if xmp.get("author"):
        merged["author"] = str(xmp["author"])
    if xmp.get("location_name"):
        merged["location_name"] = str(xmp["location_name"])

    x_lat = xmp.get("lat")
    x_lon = xmp.get("lon")
    if x_lat is not None and x_lon is not None and not _is_null_island(x_lat, x_lon):
        merged["lat"] = float(x_lat)
        merged["lon"] = float(x_lon)

    if merged.get("date_taken") is None and xmp.get("date_taken") is not None:
        merged["date_taken"] = xmp["date_taken"]

    if not is_video and xmp.get("orientation") is not None:
        try:
            orient = int(xmp["orientation"])
            if 1 <= orient <= 8:
                merged["orientation"] = orient
        except (TypeError, ValueError):
            pass

    h_tags: list[str] = list(merged.get("hierarchical_tags") or [])
    for t in xmp.get("hierarchical_tags") or []:
        t_str = str(t).strip()
        if t_str and t_str not in h_tags:
            h_tags.append(t_str)
    merged["hierarchical_tags"] = h_tags

    if xmp.get("people"):
        merged["people"] = list(xmp["people"])

    return merged


def _apply_optional_exiftool(
    merged: dict[str, Any],
    fpath: Path,
    is_video: bool,
    exiftool_svc: Any,
) -> None:
    """Fills Tier-2 / video / MakerNotes fields when ExifTool is installed and available."""
    if exiftool_svc is None:
        return
    try:
        if is_video:
            info = exiftool_svc.read_video_metadata(fpath)
            if isinstance(info, dict):
                for key in ("camera_make", "camera_model", "lens_model"):
                    if not merged.get(key) and info.get(key):
                        merged[key] = info[key]
                for key in ("duration_ms", "date_taken", "lat", "lon"):
                    if merged.get(key) is None and info.get(key) is not None:
                        merged[key] = info[key]
        else:
            info = exiftool_svc.read_enthusiast_summary(fpath)
            if isinstance(info, dict):
                if info.get("lens_model") and not merged.get("lens_model"):
                    merged["lens_model"] = str(info["lens_model"]).strip()
                if info.get("focal_length_35mm") is not None and merged.get("focal_length_35mm") is None:
                    merged["focal_length_35mm"] = info["focal_length_35mm"]
                if info.get("film_mode"):
                    merged["film_mode"] = str(info["film_mode"]).strip()
                if info.get("shutter_count") is not None:
                    merged["shutter_count"] = info["shutter_count"]
    except Exception as exc:
        logger.debug("Optional ExifTool reload skipped for %s: %s", fpath, exc)


def _replace_descriptive_tags_for_media(
    catalog_repo: Any,
    media_id: int,
    h_tags: Sequence[str],
    people_list: Sequence[dict[str, Any]],
) -> None:
    """
    Replaces descriptive tags for `media_id` with tags read from disk (reusing existing
    tags by case-insensitive/leaf lookup or creating missing ones), and syncs confirmed
    XMP face regions without deleting unrelated manual/detected boxes.
    """
    conn = catalog_repo.engine.catalog_conn()
    with catalog_repo.engine.write_lock:
        conn.execute("DELETE FROM media_tags WHERE media_id = ?;", (int(media_id),))
        conn.commit()

    assigned_people_names: set[str] = set()
    for p_entry in people_list:
        p_name = str(p_entry.get("name") or "").strip()
        if p_name:
            catalog_repo.assign_person(
                media_id,
                p_name,
                rect=p_entry.get("rect", (0.0, 0.0, 0.0, 0.0)),
                mark_dirty=False,
                extract_crop=False,
            )
            assigned_people_names.add(p_name.lower())

    valid_tag_paths: list[str] = []
    for raw_tag in h_tags:
        norm_path = str(raw_tag).replace("|", "/").strip().strip("/")
        if not norm_path:
            continue
        if norm_path.lower().startswith("face/"):
            parts = [p.strip() for p in norm_path.split("/") if p.strip()]
            person_name = parts[-1] if len(parts) > 1 else ""
            if person_name and person_name.lower() not in assigned_people_names:
                catalog_repo.assign_person(
                    media_id,
                    person_name,
                    rect=(0.0, 0.0, 0.0, 0.0),
                    mark_dirty=False,
                    extract_crop=False,
                )
                assigned_people_names.add(person_name.lower())
            continue
        valid_tag_paths.append(norm_path)

    hier_leaves = {p.split("/")[-1].strip().lower() for p in valid_tag_paths if "/" in p}
    for norm_path in valid_tag_paths:
        if "/" not in norm_path and norm_path.lower() in hier_leaves:
            continue
        if "/" not in norm_path and hasattr(catalog_repo, "find_tag_by_leaf_name"):
            existing = catalog_repo.find_tag_by_leaf_name(norm_path)
            if existing is not None:
                catalog_repo.assign_tag([media_id], int(existing["id"]), mark_dirty=False)
                continue
        tid = catalog_repo.create_tag(norm_path)
        catalog_repo.assign_tag([media_id], tid, mark_dirty=False)


def reload_metadata_from_disk(
    catalog_repo: Any,
    media_ids: Sequence[int],
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, int]:
    """
    Re-reads file-backed metadata from disk for each ID in `media_ids` and updates
    `catalog.db` while preserving catalog-only state (`added_at`, `is_favourite`,
    Pick `flag == 1`, album memberships, edit recipes, backups, OCR, embeddings, stacks).
    """
    from src.core.geotag_resolver import resolve_location_hierarchy
    from src.utils.media_metadata import extract_media_metadata
    from src.utils.xmp_parser import read_xmp_from_file

    summary = {"reloaded": 0, "skipped_cloud": 0, "skipped_missing": 0, "errors": 0}
    unique_ids = list(dict.fromkeys(int(mid) for mid in media_ids if mid is not None))
    total = len(unique_ids)
    if total == 0:
        return summary

    exiftool_svc: Any = None
    try:
        from src.core.exiftool_service import get_exiftool_service, resolve_exiftool_path

        if resolve_exiftool_path() is not None:
            exiftool_svc = get_exiftool_service()
    except Exception:
        exiftool_svc = None

    coord_cache: dict[tuple[float, float], tuple[str | None, str | None, str | None, str | None]] = {}
    conn = catalog_repo.engine.catalog_conn()

    for idx, mid in enumerate(unique_ids):
        if cancel_check is not None and cancel_check():
            break

        try:
            row = conn.execute(
                """
                SELECT m.id, m.filename, m.is_video, m.width, m.height,
                       m.lat, m.lon, m.location_name, m.location_country,
                       m.location_state, m.location_city, m.is_rejected,
                       f.path AS folder_path
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.id = ?;
                """,
                (mid,),
            ).fetchone()
            if row is None:
                summary["skipped_missing"] += 1
                continue

            fname = str(row["filename"])
            fpath = Path(str(row["folder_path"])) / fname
            if progress_cb is not None:
                progress_cb(idx + 1, total, fname)

            try:
                st = os.stat(fpath)
            except OSError:
                summary["skipped_missing"] += 1
                continue

            if is_cloud_only_stat(st):
                summary["skipped_cloud"] += 1
                continue

            is_video = bool(row["is_video"])
            meta = extract_media_metadata(fpath, is_video=is_video)
            xmp = read_xmp_from_file(
                fpath,
                image_width=meta.get("width") or row["width"],
                image_height=meta.get("height") or row["height"],
            )
            merged = _merge_xmp_and_exif(meta, xmp, is_video=is_video)
            _apply_optional_exiftool(merged, fpath, is_video=is_video, exiftool_svc=exiftool_svc)

            # Null Island filtering
            lat = merged.get("lat")
            lon = merged.get("lon")
            if _is_null_island(lat, lon):
                lat = None
                lon = None

            prev_lat = row["lat"]
            prev_lon = row["lon"]
            loc_name = merged.get("location_name")
            loc_country = row["location_country"]
            loc_state = row["location_state"]
            loc_city = row["location_city"]

            gps_changed = (lat != prev_lat) or (lon != prev_lon)
            if lat is not None and lon is not None:
                if gps_changed or not (loc_country or loc_state or loc_city) or loc_name:
                    loc_country, loc_state, loc_city, resolved_fmt = resolve_location_hierarchy(
                        lat, lon, loc_name, cache=coord_cache
                    )
                    if not loc_name and resolved_fmt:
                        loc_name = resolved_fmt
            elif gps_changed and not loc_name:
                loc_name = None
                loc_country = None
                loc_state = None
                loc_city = None
            elif not loc_name:
                loc_name = row["location_name"]

            rating_val = max(0, min(5, int(merged.get("rating") or 0)))
            is_rejected_val = 1 if int(merged.get("is_rejected") or 0) == 1 else 0
            if rating_val > 0:
                is_rejected_val = 0

            with catalog_repo.engine.write_lock:
                conn.execute(
                    """
                    UPDATE media SET
                        date_taken = ?,
                        width = ?,
                        height = ?,
                        camera_make = ?,
                        camera_model = ?,
                        lens_model = ?,
                        film_mode = ?,
                        iso = ?,
                        f_number = ?,
                        exposure_time = ?,
                        focal_length = ?,
                        focal_length_35mm = ?,
                        shutter_count = ?,
                        lat = ?,
                        lon = ?,
                        location_name = ?,
                        location_country = ?,
                        location_state = ?,
                        location_city = ?,
                        rating = ?,
                        is_rejected = ?,
                        caption = ?,
                        author = ?,
                        mtime = ?,
                        size = ?,
                        metadata_dirty = 0
                    WHERE id = ?;
                    """,
                    (
                        merged.get("date_taken"),
                        merged.get("width") if merged.get("width") is not None else row["width"],
                        merged.get("height") if merged.get("height") is not None else row["height"],
                        merged.get("camera_make"),
                        merged.get("camera_model"),
                        merged.get("lens_model") or "",
                        merged.get("film_mode"),
                        merged.get("iso"),
                        merged.get("f_number"),
                        merged.get("exposure_time"),
                        merged.get("focal_length"),
                        merged.get("focal_length_35mm"),
                        merged.get("shutter_count"),
                        lat,
                        lon,
                        loc_name,
                        loc_country,
                        loc_state,
                        loc_city,
                        rating_val,
                        is_rejected_val,
                        str(merged.get("caption") or ""),
                        merged.get("author"),
                        int(st.st_mtime),
                        int(st.st_size),
                        mid,
                    ),
                )
                conn.commit()

            _replace_descriptive_tags_for_media(
                catalog_repo,
                mid,
                merged.get("hierarchical_tags") or [],
                merged.get("people") or [],
            )
            # Re-clear metadata_dirty after tag/people triggers run so reloading from disk
            # leaves the row strictly clean.
            with catalog_repo.engine.write_lock:
                conn.execute("UPDATE media SET metadata_dirty = 0 WHERE id = ?;", (mid,))
                conn.commit()
            _clear_conflict_skipped_for_id(mid)
            summary["reloaded"] += 1
        except Exception as exc:
            logger.warning("Failed to reload metadata for media_id=%s: %s", mid, exc)
            summary["errors"] += 1

    return summary
