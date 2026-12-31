"""
Undo commands, background backfill workers, and frameless resize filter
extracted from src/ui/main_window.py.
"""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QRunnable, Qt, Signal, Slot
from PySide6.QtGui import QCursor, QUndoCommand
from PySide6.QtWidgets import QMainWindow

from src.core.originals_vault import resolve_db_dir_from_repo, sync_backup_after_move_or_rename
from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.ui.video_playback_helper import release_window_media_handles, safe_filesystem_op_with_retry
from src.utils.runtime_helpers import CancellationFlag

PhotoGalleryMainWindow = Any


class _RatingUndoCommand(QUndoCommand):
    """Reversible rating modification command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        new_rating: int,
    ) -> None:
        super().__init__(f"Set rating to {new_rating} star{'s' if new_rating != 1 else ''}")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.new_rating = new_rating
        field_map = self.main_win.catalog_repo.get_field_map_for_ids(self.target_ids, "rating")
        self.old_ratings = {mid: int(field_map.get(mid) or 0) for mid in self.target_ids}

    def redo(self) -> None:
        self.main_win.catalog_repo.set_rating(self.target_ids, self.new_rating)
        self.main_win.catalog_model.update_items_metadata(self.target_ids, rating=self.new_rating)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_field_map(self.old_ratings, "rating")
        val_to_mids: dict[int, list[int]] = {}
        for mid, old_r in self.old_ratings.items():
            val_to_mids.setdefault(old_r, []).append(mid)
        for old_r, mids in val_to_mids.items():
            self.main_win.catalog_model.update_items_metadata(mids, rating=old_r)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)


class _StackMutationUndoCommand(QUndoCommand):
    """Reversible stack grouping command (auto-stack bursts / RAW+JPEG pairs) for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        before_map: dict[int, int | None],
        after_map: dict[int, int | None],
        description: str,
    ) -> None:
        super().__init__(description)
        self.main_win = main_win
        self.before_map = dict(before_map)
        self.after_map = dict(after_map)
        self._first_redo = True

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        self.main_win.catalog_repo.restore_stack_parent_map(self.after_map)
        self.main_win._expanded_stack_ids.clear()
        self.main_win.rebuild_and_run_query()

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_stack_parent_map(self.before_map)
        self.main_win._expanded_stack_ids.clear()
        self.main_win.rebuild_and_run_query()


class _FlagUndoCommand(QUndoCommand):
    """Reversible flag modification command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        new_flag: int,
    ) -> None:
        super().__init__("Flag" if new_flag else "Unflag")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.new_flag = new_flag
        field_map = self.main_win.catalog_repo.get_field_map_for_ids(self.target_ids, "flag")
        self.old_flags = {mid: int(field_map.get(mid) or 0) for mid in self.target_ids}

    def redo(self) -> None:
        self.main_win.catalog_repo.set_flag(self.target_ids, self.new_flag)
        self.main_win.catalog_model.update_items_metadata(self.target_ids, flag=self.new_flag)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)
            if hasattr(self.main_win.ribbon, "set_flag_state"):
                self.main_win.ribbon.set_flag_state(bool(self.new_flag))

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_field_map(self.old_flags, "flag")
        val_to_mids: dict[int, list[int]] = {}
        for mid, old_f in self.old_flags.items():
            val_to_mids.setdefault(old_f, []).append(mid)
        for old_f, mids in val_to_mids.items():
            self.main_win.catalog_model.update_items_metadata(mids, flag=old_f)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)
            if hasattr(self.main_win.ribbon, "set_flag_state"):
                self.main_win.ribbon.set_flag_state(bool(summary.get("flag", 0)))


class _FavouriteUndoCommand(QUndoCommand):
    """Reversible favourite (is_favourite) modification command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        new_fav: int,
    ) -> None:
        super().__init__("Favourite" if new_fav else "Unfavourite")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.new_fav = 1 if new_fav else 0
        field_map = self.main_win.catalog_repo.get_field_map_for_ids(self.target_ids, "is_favourite")
        self.old_favs = {mid: int(field_map.get(mid) or 0) for mid in self.target_ids}

    def _apply_lookup_and_refresh(self, fav_map: dict[int, int]) -> None:
        if hasattr(self.main_win, "catalog_model"):
            self.main_win.catalog_model.update_items_metadata(list(fav_map.keys()), is_favourite=self.new_fav)
        if hasattr(self.main_win, "grid_view") and self.main_win.grid_view.viewport():
            self.main_win.grid_view.viewport().update()
        mv = getattr(self.main_win, "_media_viewer", None)
        if mv is not None and getattr(mv, "_update_cull_hud", None):
            mv._update_cull_hud()
        if hasattr(self.main_win, "left_nav_dock") and hasattr(self.main_win, "catalog_repo"):
            try:
                self.main_win.left_nav_dock.refresh_albums_only(self.main_win.catalog_repo)
            except Exception:
                pass

    def redo(self) -> None:
        self.main_win.catalog_repo.batch_update_favourite(self.target_ids, bool(self.new_fav))
        self._apply_lookup_and_refresh({mid: self.new_fav for mid in self.target_ids})

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_field_map(self.old_favs, "is_favourite")
        for old_v, mids in ((0, [m for m, v in self.old_favs.items() if not v]), (1, [m for m, v in self.old_favs.items() if v])):
            if mids:
                self.main_win.catalog_model.update_items_metadata(mids, is_favourite=old_v)
        if hasattr(self.main_win, "grid_view") and self.main_win.grid_view.viewport():
            self.main_win.grid_view.viewport().update()
        mv = getattr(self.main_win, "_media_viewer", None)
        if mv is not None and getattr(mv, "_update_cull_hud", None):
            mv._update_cull_hud()
        if hasattr(self.main_win, "left_nav_dock") and hasattr(self.main_win, "catalog_repo"):
            try:
                self.main_win.left_nav_dock.refresh_albums_only(self.main_win.catalog_repo)
            except Exception:
                pass


class _CaptionUndoCommand(QUndoCommand):
    """Reversible caption modification command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        new_caption: str,
    ) -> None:
        super().__init__("Edit caption")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.new_caption = new_caption
        field_map = self.main_win.catalog_repo.get_field_map_for_ids(self.target_ids, "caption")
        self.old_captions = {mid: str(field_map.get(mid) or "") for mid in self.target_ids}

    def redo(self) -> None:
        self.main_win.catalog_repo.set_caption(self.target_ids, self.new_caption)
        self.main_win.catalog_model.update_items_metadata(self.target_ids, caption=self.new_caption)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_field_map(self.old_captions, "caption")
        val_to_mids: dict[str, list[int]] = {}
        for mid, old_c in self.old_captions.items():
            val_to_mids.setdefault(old_c, []).append(mid)
        for old_c, mids in val_to_mids.items():
            self.main_win.catalog_model.update_items_metadata(mids, caption=old_c)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)


class _GeotagUndoCommand(QUndoCommand):
    """Reversible geotag modification command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        new_lat: float | None,
        new_lon: float | None,
        new_location_name: str | None,
    ) -> None:
        super().__init__("Edit geotag")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.new_lat = new_lat
        self.new_lon = new_lon
        self.new_location_name = new_location_name
        self.old_geotags = self.main_win.catalog_repo.get_geotag_map(self.target_ids)

    def redo(self) -> None:
        self.main_win.catalog_repo.set_geotag(
            self.target_ids, self.new_lat, self.new_lon, self.new_location_name
        )
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)
        if self.main_win.map_view is not None and self.main_win.central_stack.currentWidget() == self.main_win.map_view:
            self.main_win.map_view.set_viewport_bbox(
                self.main_win.map_view._min_lat,
                self.main_win.map_view._max_lat,
                self.main_win.map_view._min_lon,
                self.main_win.map_view._max_lon,
                self.main_win.catalog_repo,
            )
        if hasattr(self.main_win, "refresh_navigation_and_autocomplete"):
            self.main_win.refresh_navigation_and_autocomplete({"places", "albums"})


    def undo(self) -> None:
        self.main_win.catalog_repo.restore_geotag_map(self.old_geotags)
        active_ids = self.main_win.get_active_target_ids() if hasattr(self.main_win, "get_active_target_ids") else getattr(self.main_win, "_selected_ids", [])
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)
        if self.main_win.map_view is not None and self.main_win.central_stack.currentWidget() == self.main_win.map_view:
            self.main_win.map_view.set_viewport_bbox(
                self.main_win.map_view._min_lat,
                self.main_win.map_view._max_lat,
                self.main_win.map_view._min_lon,
                self.main_win.map_view._max_lon,
                self.main_win.catalog_repo,
            )
        if hasattr(self.main_win, "refresh_navigation_and_autocomplete"):
            self.main_win.refresh_navigation_and_autocomplete({"places", "albums"})


class _BatchGpsMatchUndoCommand(QUndoCommand):
    """Single-step undoable command for Companion Phone GPS Matching."""

    def __init__(
        self,
        main_win: Any,
        matches: list[Any],
        *,
        clock_shift_sec: int = 0,
    ) -> None:
        super().__init__(f"Match Locations ({len(matches)} photos)")
        self.main_win = main_win
        self.matches = list(matches)
        self.clock_shift_sec = int(clock_shift_sec)
        self.target_ids = [int(m.media_id) for m in self.matches]
        self.old_geotags = self.main_win.catalog_repo.get_geotag_map(self.target_ids)

    def _refresh_views(self) -> None:
        active_ids = (
            self.main_win.get_active_target_ids()
            if hasattr(self.main_win, "get_active_target_ids")
            else getattr(self.main_win, "_selected_ids", [])
        )
        if any(mid in active_ids for mid in self.target_ids):
            summary = self.main_win.catalog_repo.get_selection_summary(active_ids)
            self.main_win.right_tag_dock.bind_selection(active_ids, summary)
        if (
            self.main_win._map_view is not None
            and self.main_win.central_stack.currentWidget() == self.main_win._map_view
        ):
            self.main_win._map_view.set_viewport_bbox(
                self.main_win._map_view._min_lat,
                self.main_win._map_view._max_lat,
                self.main_win._map_view._min_lon,
                self.main_win._map_view._max_lon,
                self.main_win.catalog_repo,
            )
        if hasattr(self.main_win, "refresh_navigation_and_autocomplete"):
            self.main_win.refresh_navigation_and_autocomplete({"places", "albums"})

    def redo(self) -> None:
        for m in self.matches:
            self.main_win.catalog_repo.set_geotag(
                [int(m.media_id)],
                float(m.lat),
                float(m.lon),
                m.location_name or None,
            )
        if self.clock_shift_sec != 0 and hasattr(
            self.main_win.catalog_repo, "apply_relative_time_shift"
        ):
            try:
                self.main_win.catalog_repo.apply_relative_time_shift(
                    self.target_ids, self.clock_shift_sec
                )
            except Exception:
                pass
        self._refresh_views()

    def undo(self) -> None:
        self.main_win.catalog_repo.restore_geotag_map(self.old_geotags)
        if self.clock_shift_sec != 0 and hasattr(
            self.main_win.catalog_repo, "apply_relative_time_shift"
        ):
            try:
                self.main_win.catalog_repo.apply_relative_time_shift(
                    self.target_ids, -self.clock_shift_sec
                )
            except Exception:
                pass
        self._refresh_views()



class _RotateUndoCommand(QUndoCommand):
    """Reversible lossless rotation command for QUndoStack."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        target_ids: Sequence[int],
        clockwise: bool,
    ) -> None:
        super().__init__("Rotate clockwise" if clockwise else "Rotate counter-clockwise")
        self.main_win = main_win
        self.target_ids = list(target_ids)
        self.clockwise = clockwise

    def redo(self) -> None:
        self.main_win._rotate_internal(self.target_ids, clockwise=self.clockwise)

    def undo(self) -> None:
        self.main_win._rotate_internal(self.target_ids, clockwise=not self.clockwise)


class _MoveFilesUndoCommand(QUndoCommand):
    """Reversible file move command for QUndoStack (moves on disk and updates catalog.db)."""

    def __init__(
        self,
        main_win: PhotoGalleryMainWindow,
        moves: list[dict[str, Any]],
        target_folder_name: str,
    ) -> None:
        count = len(moves)
        s = "s" if count != 1 else ""
        super().__init__(f"Move {count} item{s} to {target_folder_name}")
        self.main_win = main_win
        self.moves = moves

    def _safe_move(self, src: str, dst: str) -> None:
        release_window_media_handles(self.main_win, [src])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        safe_filesystem_op_with_retry(lambda: shutil.move(src, dst))

    def redo(self) -> None:
        if not self.moves:
            return
        media_ids = [int(m["media_id"]) for m in self.moves]
        backup_map: dict[int, str | None] = {}
        try:
            conn = self.main_win.engine.catalog_conn()
            q_marks = ",".join("?" for _ in media_ids)
            rows = conn.execute(
                f"SELECT id, original_backup_path FROM media WHERE id IN ({q_marks});",
                media_ids,
            ).fetchall()
            for r in rows:
                backup_map[int(r["id"])] = r["original_backup_path"]
        except Exception:
            pass

        db_batch_moves: list[tuple[int, int, str | None, str | None]] = []
        touched_dirs: set[str] = set()

        for m in self.moves:
            mid = int(m["media_id"])
            flag = self.main_win._active_thumb_flags.pop(mid, None)
            if flag is not None:
                flag.set()
            src = m["src_path"]
            dst = m["dst_path"]
            touched_dirs.add(os.path.dirname(src))
            touched_dirs.add(os.path.dirname(dst))
            if os.path.exists(src):
                self._safe_move(src, dst)

            backup_path = backup_map.get(mid)
            db_dir = resolve_db_dir_from_repo(self.main_win.catalog_repo)
            new_backup_str = sync_backup_after_move_or_rename(
                backup_path, src, dst, db_dir=db_dir
            )
            if new_backup_str and new_backup_str != backup_path:
                m["prev_backup_path"] = backup_path
                m["curr_backup_path"] = new_backup_str

            # Move external developer sidecars (.xmp, .dop, .pp3, .arp, .gcd) if present
            from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

            src_p = Path(src)
            dst_p = Path(dst)
            moved_sidecars: list[tuple[str, str]] = []
            for sc_src, kind in find_sidecar_companions(src_p):
                sc_dst = sidecar_target_path(dst_p, kind)
                if sc_dst.exists():
                    continue
                try:
                    self._safe_move(str(sc_src), str(sc_dst))
                    moved_sidecars.append((str(sc_src), str(sc_dst)))
                except OSError:
                    pass
            if moved_sidecars:
                m["moved_sidecars"] = moved_sidecars

            db_batch_moves.append((mid, int(m["dst_folder_id"]), str(m["dst_filename"]), new_backup_str))
            self.main_win._media_meta_lookup.pop(mid, None)
            self.main_win.catalog_model.update_items_metadata(
                [mid], filename=m["dst_filename"]
            )

        self.main_win.catalog_repo.move_media_folder_batch(db_batch_moves)
        self._sync_moved_folder_mtimes(touched_dirs)
        self.main_win._folder_path_cache.clear()
        self.main_win.rebuild_and_run_query()

    def undo(self) -> None:
        if not self.moves:
            return
        db_batch_moves: list[tuple[int, int, str | None, str | None]] = []
        touched_dirs: set[str] = set()

        for m in self.moves:
            mid = int(m["media_id"])
            flag = self.main_win._active_thumb_flags.pop(mid, None)
            if flag is not None:
                flag.set()
            src = m["dst_path"]
            dst = m["src_path"]
            touched_dirs.add(os.path.dirname(src))
            touched_dirs.add(os.path.dirname(dst))
            if os.path.exists(src):
                self._safe_move(src, dst)

            curr_b = m.get("curr_backup_path")
            prev_b = m.get("prev_backup_path")
            restored_backup_str: str | None = None
            if curr_b and prev_b and os.path.exists(curr_b):
                try:
                    self._safe_move(curr_b, prev_b)
                    restored_backup_str = prev_b
                except OSError:
                    pass

            for prev_sc, curr_sc in reversed(m.get("moved_sidecars") or ()):
                if os.path.exists(curr_sc) and not os.path.exists(prev_sc):
                    try:
                        self._safe_move(curr_sc, prev_sc)
                    except OSError:
                        pass

            db_batch_moves.append((mid, int(m["src_folder_id"]), str(m["src_filename"]), restored_backup_str))
            self.main_win._media_meta_lookup.pop(mid, None)
            self.main_win.catalog_model.update_items_metadata(
                [mid], filename=m["src_filename"]
            )

        self.main_win.catalog_repo.move_media_folder_batch(db_batch_moves)
        self._sync_moved_folder_mtimes(touched_dirs)
        self.main_win._folder_path_cache.clear()
        self.main_win.rebuild_and_run_query()

    def _sync_moved_folder_mtimes(self, touched_dirs: set[str]) -> None:
        """Updates folder mtimes in catalog.db and clears pending FolderWatcher triggers so internal moves don't trigger redundant disk rescans."""
        try:
            watcher = getattr(self.main_win, "folder_watcher", None)
            with self.main_win.engine.write_lock:
                conn = self.main_win.engine.catalog_conn()
                for dpath in touched_dirs:
                    if not dpath:
                        continue
                    try:
                        p = Path(dpath).resolve()
                        if p.exists():
                            st = p.stat()
                            posix_p = p.as_posix().rstrip("/")
                            conn.execute(
                                "UPDATE folders SET mtime = ? WHERE RTRIM(REPLACE(LOWER(path), '\\', '/'), '/') = LOWER(?);",
                                (float(st.st_mtime), posix_p),
                            )
                        if watcher is not None and hasattr(watcher, "_pending_changed_paths"):
                            watcher._pending_changed_paths.discard(str(p))
                            watcher._pending_changed_paths.discard(dpath)
                    except OSError:
                        pass
                conn.commit()
        except Exception:
            pass


class _AvatarBackfillSignals(QObject):
    finished = Signal(int)


class _MotionPhotoBackfillSignals(QObject):
    finished = Signal(int)


class _MotionPhotoBackfillWorker(QRunnable):
    """Lightweight background backfill detecting Motion/Live photos for older catalog rows."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        signals: _MotionPhotoBackfillSignals,
        *,
        folder_ids: Sequence[int] | None = None,
        batch_limit: int = 1500,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.signals = signals
        self.folder_ids = tuple(int(f) for f in folder_ids) if folder_ids else None
        self.batch_limit = max(50, int(batch_limit))

    def run(self) -> None:
        found = 0
        try:
            from src.imaging.live_photo import detect_motion_photo_offset, find_paired_live_video

            repo = CatalogRepository(self.engine)
            conn = self.engine.catalog_conn()
            if self.folder_ids:
                placeholders = ",".join("?" for _ in self.folder_ids)
                rows = conn.execute(
                    f"""
                    SELECT m.id, f.path AS folder_path, m.filename
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0
                      AND COALESCE(m.is_missing, 0) = 0
                      AND COALESCE(m.is_live_photo, 0) = 0
                      AND COALESCE(m.motion_offset, 0) = 0
                      AND LOWER(COALESCE(m.ext, '')) IN ('jpg', 'jpeg', 'heic', 'heif')
                      AND m.folder_id IN ({placeholders})
                    ORDER BY m.date_taken DESC, m.id DESC
                    LIMIT ?;
                    """,
                    (*self.folder_ids, self.batch_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT m.id, f.path AS folder_path, m.filename
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0
                      AND COALESCE(m.is_missing, 0) = 0
                      AND COALESCE(m.is_live_photo, 0) = 0
                      AND COALESCE(m.motion_offset, 0) = 0
                      AND LOWER(COALESCE(m.ext, '')) IN ('jpg', 'jpeg', 'heic', 'heif')
                    ORDER BY m.date_taken DESC, m.id DESC
                    LIMIT ?;
                    """,
                    (self.batch_limit,),
                ).fetchall()

            live_updates: list[tuple[int, int, str, int]] = []
            mov_pairs: list[tuple[int, int]] = []
            checked_still_ids: list[int] = []
            for r in rows:
                mid = int(r["id"])
                fpath = Path(str(r["folder_path"])) / str(r["filename"])
                paired = find_paired_live_video(fpath)
                if paired is not None:
                    live_updates.append((1, 0, str(paired), mid))
                    mov_mid = repo.get_media_id_by_file_path(paired)
                    if mov_mid is not None:
                        mov_pairs.append((int(mov_mid), mid))
                    continue
                off = detect_motion_photo_offset(fpath)
                if off is not None:
                    live_updates.append((1, int(off), "", mid))
                else:
                    checked_still_ids.append(mid)

            if live_updates:
                repo.update_live_photo_metadata(live_updates)
                found = len(live_updates)
            if mov_pairs:
                repo.mark_live_companion_videos(mov_pairs)
            if checked_still_ids:
                with self.engine.write_lock:
                    wconn = self.engine.catalog_conn()
                    for i in range(0, len(checked_still_ids), 900):
                        chunk = checked_still_ids[i : i + 900]
                        ph = ",".join("?" for _ in chunk)
                        wconn.execute(
                            f"UPDATE media SET motion_offset = -1 WHERE id IN ({ph}) AND COALESCE(is_live_photo, 0) = 0;",
                            chunk,
                        )
                    wconn.commit()
        except Exception:
            found = 0
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(found)
            except RuntimeError:
                pass


class _AvatarBackfillWorker(QRunnable):
    """Background worker that generates missing avatar crops in people table."""

    def __init__(self, engine: DualDatabaseEngine, signals: _AvatarBackfillSignals) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.signals = signals

    def run(self) -> None:
        updated = 0
        try:
            repo = CatalogRepository(self.engine)
            updated = repo.backfill_missing_people_thumbnails()
        except Exception:
            updated = 0
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(updated)
            except RuntimeError:
                pass


class _FaceCropPreloadSignals(QObject):
    crop_ready = Signal(int, int, bytes)  # media_id, person_id, webp_blob
    progress = Signal(int, int)          # current, total
    finished = Signal()


class _FaceCropPreloadWorker(QRunnable):
    """
    Fast background worker that extracts and persists missing face thumbnails for a person.
    Uses lightweight Pillow region cropping (~2ms per image) without running heavy ONNX models.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        person_id: int,
        signals: _FaceCropPreloadSignals,
        cancel_flag: CancellationFlag,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.person_id = person_id
        self.signals = signals
        self.cancel_flag = cancel_flag

    def run(self) -> None:
        try:
            cat_conn = self.engine.catalog_conn()
            rows = cat_conn.execute(
                """
                SELECT mp.id AS face_id, mp.media_id, mp.is_manual,
                       mp.rect_x, mp.rect_y, mp.rect_w, mp.rect_h,
                       m.filename, f.path AS folder_path
                FROM media_people mp
                JOIN media m ON m.id = mp.media_id
                JOIN folders f ON f.id = m.folder_id
                WHERE mp.person_id = ? AND mp.state = 1
                ORDER BY m.date_taken DESC, mp.id ASC;
                """,
                (self.person_id,),
            ).fetchall()
            if not rows or self.cancel_flag.is_set():
                self.signals.finished.emit()
                return

            thumb_repo = ThumbnailRepository(self.engine)
            existing_face_ids: set[int] = set()
            try:
                t_conn = self.engine.thumb_conn()
                f_rows = t_conn.execute("SELECT face_id FROM face_thumbnails;").fetchall()
                existing_face_ids = {int(r[0]) for r in f_rows}
            except Exception:
                pass

            missing = [
                r for r in rows
                if int(r["face_id"]) not in existing_face_ids or bool(r["is_manual"])
            ]
            total = len(missing)
            if total == 0:
                self.signals.finished.emit()
                return

            for idx, r in enumerate(missing, start=1):
                if self.cancel_flag.is_set():
                    break
                fid = int(r["face_id"])
                mid = int(r["media_id"])
                rect = (
                    float(r["rect_x"] or 0.0),
                    float(r["rect_y"] or 0.0),
                    float(r["rect_w"] or 0.0),
                    float(r["rect_h"] or 0.0),
                )
                full_path = os.path.join(str(r["folder_path"]), str(r["filename"]))
                blob = CatalogRepository.extract_face_crop_blob(full_path, rect, target_size=128)
                if blob:
                    thumb_repo.put_face_thumbnail(fid, blob)
                    self.signals.crop_ready.emit(mid, self.person_id, blob)
                self.signals.progress.emit(idx, total)
        except Exception:
            pass
        finally:
            self.signals.finished.emit()
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()


class _SubjectsCountSignals(QObject):
    counts_ready = Signal(object)
    finished = Signal()


class _SubjectsCountWorker(QRunnable):
    """Computes semantic Subject preset counts off the GUI thread."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        semantic_repo: Any,
        semantic_engine: Any,
        subj_vecs: Any,
        *,
        include_private: bool = False,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.semantic_repo = semantic_repo
        self.semantic_engine = semantic_engine
        self.subj_vecs = subj_vecs
        self.include_private = include_private
        self.signals = _SubjectsCountSignals()

    @Slot()
    def run(self) -> None:
        counts: dict[str, int] | None = None
        try:
            scope_ids: set[int] | None = None
            if not self.include_private:
                has_priv = self.engine.catalog_conn().execute(
                    "SELECT 1 FROM folders WHERE is_private = 1 LIMIT 1;"
                ).fetchone()
                if has_priv is not None:
                    rows = self.engine.catalog_conn().execute(
                        """
                        SELECT m.id
                        FROM media m
                        JOIN folders f ON f.id = m.folder_id
                        WHERE m.is_missing = 0 AND f.is_private = 0;
                        """
                    ).fetchall()
                    scope_ids = {int(r[0]) for r in rows}
            if not self.subj_vecs and hasattr(self.semantic_engine, "ensure_subject_vectors"):
                if self.semantic_engine.is_available():
                    self.subj_vecs = self.semantic_engine.ensure_subject_vectors(self.semantic_repo)
            if not self.subj_vecs:
                counts = {}
            else:
                counts = self.semantic_engine.compute_subject_counts(
                    self.semantic_repo, self.subj_vecs, scope_ids=scope_ids
                )
        except Exception:
            counts = None
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                if counts is not None:
                    self.signals.counts_ready.emit(counts)
                self.signals.finished.emit()
            except RuntimeError:
                pass


class _FramelessResizeFilter(QObject):
    """
    Handles native edge margin resizing on Windows / desktop OS for frameless window.
    """

    def __init__(self, window: QMainWindow, margin: int = 6) -> None:
        super().__init__(window)
        self.window = window
        self.margin = margin
        self._cursor_set: bool = False

    def _get_edge(self, pos: QPoint) -> Qt.Edge | None:
        if self.window.isMaximized():
            return None
        rect = self.window.rect()
        x, y = pos.x(), pos.y()
        w, h = rect.width(), rect.height()
        m = self.margin

        if x < 0 or y < 0 or x > w or y > h:
            return None

        on_left = x <= m
        on_right = x >= w - m
        on_top = y <= m
        on_bottom = y >= h - m

        edges = Qt.Edge(0)
        if on_top:
            edges |= Qt.Edge.TopEdge
        elif on_bottom:
            edges |= Qt.Edge.BottomEdge
        if on_left:
            edges |= Qt.Edge.LeftEdge
        elif on_right:
            edges |= Qt.Edge.RightEdge

        return edges if edges else None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        t = event.type()
        if t in (QEvent.MouseMove, QEvent.MouseButtonPress):
            global_pos = getattr(event, "globalPosition", None)
            if global_pos is not None:
                g_pt = global_pos().toPoint()
            else:
                g_pt = QCursor.pos()

            local_pos = self.window.mapFromGlobal(g_pt)
            edge = self._get_edge(local_pos)

            if t == QEvent.MouseMove:
                if edge is not None:
                    if edge in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge):
                        self.window.setCursor(Qt.SizeFDiagCursor)
                    elif edge in (Qt.TopEdge | Qt.RightEdge, Qt.BottomEdge | Qt.LeftEdge):
                        self.window.setCursor(Qt.SizeBDiagCursor)
                    elif edge in (Qt.LeftEdge, Qt.RightEdge):
                        self.window.setCursor(Qt.SizeHorCursor)
                    elif edge in (Qt.TopEdge, Qt.BottomEdge):
                        self.window.setCursor(Qt.SizeVerCursor)
                    self._cursor_set = True
                elif self._cursor_set:
                    self.window.unsetCursor()
                    self._cursor_set = False

            elif t == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                if edge is not None:
                    handle = self.window.windowHandle()
                    if handle is not None:
                        handle.startSystemResize(edge)
                        return True

        return super().eventFilter(obj, event)


class _ReloadMetadataSignals(QObject):
    """Qt signals emitted by background metadata reload worker."""

    progress = Signal(int, int, str)
    finished = Signal(dict)


class _ReloadMetadataWorker(QRunnable):
    """Background worker for batch (> 10 items) metadata reloads from disk."""

    def __init__(self, repo: CatalogRepository, media_ids: Sequence[int]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.repo = repo
        self.media_ids = list(media_ids)
        self.signals = _ReloadMetadataSignals()

    @Slot()
    def run(self) -> None:
        from src.core.metadata_reload import reload_metadata_from_disk

        summary: dict[str, Any] = {}
        try:
            summary = reload_metadata_from_disk(
                self.repo,
                self.media_ids,
                progress_cb=lambda cur, total, name: self.signals.progress.emit(cur, total, name),
            )
        finally:
            if threading.current_thread() is not threading.main_thread():
                eng = getattr(self.repo, "engine", None)
                if eng is not None and hasattr(eng, "close_thread_connections"):
                    try:
                        eng.close_thread_connections()
                    except Exception:
                        pass
        try:
            self.signals.finished.emit(summary)
        except RuntimeError:
            pass


def _confirm_dirty_metadata_reload(main_win: PhotoGalleryMainWindow, dirty_count: int) -> bool:
    """Shows a ThemeTokens-styled confirmation dialog when selected items have unsaved catalog edits."""
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

    from src.ui.theme_tokens import apply_windows_dark_titlebar, get_theme_tokens

    theme_name = getattr(main_win, "current_theme", None) or getattr(main_win, "_theme_name", "wlpg_aero")
    tokens = get_theme_tokens(theme_name)
    is_dark = bool(getattr(tokens, "is_dark", False))

    dlg = QDialog(main_win)
    dlg.setWindowTitle("Reload Metadata from File")
    dlg.setModal(True)
    dlg.setMinimumWidth(420)
    dlg.setStyleSheet(
        f"""
        QDialog {{
            background-color: {tokens.bg_surface};
            color: {tokens.text_primary};
        }}
        QLabel {{
            color: {tokens.text_primary};
            background: transparent;
            font-size: 9.5pt;
        }}
        QPushButton {{
            background-color: {tokens.bg_card};
            color: {tokens.text_primary};
            border: 1px solid {tokens.border_subtle};
            border-radius: 3px;
            padding: 6px 16px;
            min-width: 80px;
        }}
        QPushButton:hover {{
            background-color: {tokens.bg_hover};
            border-color: {tokens.accent_primary};
        }}
        QPushButton#primaryBtn {{
            background-color: {tokens.accent_primary};
            color: #FFFFFF;
            border-color: {tokens.accent_primary};
        }}
        QPushButton#primaryBtn:hover {{
            background-color: {tokens.accent_hover};
        }}
        """
    )
    apply_windows_dark_titlebar(dlg, is_dark)

    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(20, 18, 20, 16)
    layout.setSpacing(14)

    msg = QLabel(
        f"{dirty_count} photo(s) have catalog metadata changes not yet written to disk. "
        "Reloading will replace them with the metadata stored in the file. Continue?"
    )
    msg.setWordWrap(True)
    layout.addWidget(msg)

    btn_row = QHBoxLayout()
    btn_row.addStretch(1)
    btn_cancel = QPushButton("Cancel")
    btn_cancel.clicked.connect(dlg.reject)
    btn_continue = QPushButton("Reload")
    btn_continue.setObjectName("primaryBtn")
    btn_continue.setDefault(True)
    btn_continue.clicked.connect(dlg.accept)
    btn_row.addWidget(btn_cancel)
    btn_row.addWidget(btn_continue)
    layout.addLayout(btn_row)

    return dlg.exec() == QDialog.DialogCode.Accepted


def _finish_metadata_reload_ui(main_win: PhotoGalleryMainWindow, summary: dict[str, int]) -> None:
    """Refreshes active view, inspector pane, and nav counts after metadata reload."""
    reloaded = int(summary.get("reloaded", 0))
    skipped_cloud = int(summary.get("skipped_cloud", 0))
    skipped_missing = int(summary.get("skipped_missing", 0))
    errors = int(summary.get("errors", 0))

    if hasattr(main_win, "reload_grid_data"):
        main_win.reload_grid_data()
    elif hasattr(main_win, "_refresh_current_view"):
        main_win._refresh_current_view()

    if hasattr(main_win, "refresh_nav_counts"):
        main_win.refresh_nav_counts()
    elif hasattr(main_win, "_refresh_nav_tree"):
        main_win._refresh_nav_tree()

    active_ids = (
        main_win.get_active_target_ids()
        if hasattr(main_win, "get_active_target_ids")
        else getattr(main_win, "_selected_ids", [])
    )
    if active_ids and hasattr(main_win, "right_tag_dock"):
        try:
            sel_summary = main_win.catalog_repo.get_selection_summary(active_ids)
            main_win.right_tag_dock.bind_selection(active_ids, sel_summary)
        except Exception:
            pass

    noun = "photo" if reloaded == 1 else "photos"
    parts = [f"Reloaded metadata for {reloaded} {noun}"]
    extras: list[str] = []
    if skipped_cloud:
        extras.append(f"{skipped_cloud} cloud-only skipped")
    if skipped_missing:
        extras.append(f"{skipped_missing} missing skipped")
    if errors:
        extras.append(f"{errors} failed")
    if extras:
        parts.append(f"({', '.join(extras)})")
    if hasattr(main_win, "show_status_message"):
        main_win.show_status_message(" ".join(parts), 5000)


def reload_metadata_for_selection(
    main_win: PhotoGalleryMainWindow,
    media_ids: Sequence[int] | None = None,
) -> None:
    """Reloads file-backed metadata from disk for the given or selected media items."""
    from PySide6.QtCore import QThreadPool

    from src.core.metadata_reload import reload_metadata_from_disk

    if media_ids is None:
        if (
            hasattr(main_win, "_is_active_lazy_view")
            and main_win._is_active_lazy_view("_media_viewer")
            and getattr(main_win.media_viewer, "current_media_id", None) is not None
        ):
            media_ids = [main_win.media_viewer.current_media_id]
        else:
            media_ids = main_win.grid_view.selected_media_ids() or list(getattr(main_win, "_selected_ids", []))

    mids = list(dict.fromkeys(int(m) for m in (media_ids or []) if m is not None))
    if not mids:
        return

    # Conflict guard: warn if any selected item has metadata_dirty = 1
    dirty_count = 0
    try:
        conn = main_win.catalog_repo.engine.catalog_conn()
        ph = ",".join("?" for _ in mids)
        row = conn.execute(
            f"SELECT COUNT(*) FROM media WHERE id IN ({ph}) AND COALESCE(metadata_dirty, 0) = 1;",
            mids,
        ).fetchone()
        dirty_count = int((row[0] if row else 0) or 0)
    except Exception:
        dirty_count = 0

    if dirty_count > 0 and not _confirm_dirty_metadata_reload(main_win, dirty_count):
        return

    if len(mids) <= 10:
        summary = reload_metadata_from_disk(main_win.catalog_repo, mids)
        _finish_metadata_reload_ui(main_win, summary)
        return

    if hasattr(main_win, "show_status_message"):
        main_win.show_status_message(f"Reloading metadata for {len(mids)} photos...", 0)

    worker = _ReloadMetadataWorker(main_win.catalog_repo, mids)
    retain = getattr(main_win, "_retain_pool_worker", None)
    release = getattr(main_win, "_release_pool_worker", None)
    if callable(retain):
        retain(worker)
    else:
        pool_set = getattr(main_win, "_active_reload_workers", None)
        if pool_set is None:
            pool_set = set()
            main_win._active_reload_workers = pool_set
        pool_set.add(worker)

    def _on_reload_finished(summary: dict[str, Any], _w: Any = worker) -> None:
        if callable(release):
            release(_w)
        else:
            pool_set = getattr(main_win, "_active_reload_workers", None)
            if pool_set is not None:
                pool_set.discard(_w)
        _finish_metadata_reload_ui(main_win, summary)

    worker.signals.progress.connect(
        lambda cur, total, name: main_win.show_status_message(
            f"Reloading metadata ({cur}/{total}): {name}", 0
        )
        if hasattr(main_win, "show_status_message")
        else None,
        Qt.ConnectionType.QueuedConnection,
    )
    worker.signals.finished.connect(
        _on_reload_finished,
        Qt.ConnectionType.QueuedConnection,
    )
    QThreadPool.globalInstance().start(worker)

