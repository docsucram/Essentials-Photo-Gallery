"""File mutation, rename, rotate, recycle-bin delete, copy, resize/export, and print controller for Essentials Photo Gallery."""

from __future__ import annotations

import logging
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QTransform
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox
from src.core.originals_vault import resolve_db_dir_from_repo, sync_backup_after_move_or_rename
from src.ui.main_window_commands import _RotateUndoCommand
from src.ui.video_playback_helper import release_window_media_handles, release_window_media_handles_for_ids, safe_filesystem_op_with_retry

logger = logging.getLogger(__name__)


def delete_all_rejected(self) -> int:
    rejected = self.catalog_repo.get_rejected_media_ids()
    if not rejected:
        self.show_status_message("No rejected items to delete.", 2500)
        return 0
    reply = QMessageBox.question(
        self,
        "Delete Rejected Photos",
        f"Move {len(rejected)} rejected item(s) to the Recycle Bin?",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    if reply != QMessageBox.Yes:
        return 0
    self.grid_view.set_selected_media_ids(rejected)
    return self.delete_selection_to_recycle_bin()


def _rename_single_media_with_companions(self, mid: int, new_fname: str) -> tuple[bool, str]:
    """Rename a single cataloged photo along with its .xmp/.OriginalFiles companions,
    and keep collapsed RAW+JPEG pair stems synchronized.
    Returns ``(ok, status_or_error_message)``.
    """
    detail = self.catalog_repo.get_media_detail(mid)
    if not detail:
        return False, "Item not found in catalog."
    old_fname = str(detail["filename"])
    if old_fname == new_fname:
        return False, ""
    folder_p = Path(detail["folder_path"])
    old_path = folder_p / old_fname
    new_path = folder_p / new_fname
    if new_path.exists():
        return False, f"A file named '{new_fname}' already exists."

    # Check if this is a collapsed RAW+JPEG stack head so we keep the paired companion in sync
    paired_companions: list[tuple[int, Path, Path, str]] = []
    conn = self.engine.catalog_conn()
    st_row = conn.execute(
        "SELECT COALESCE(stack_source, '') FROM media WHERE id = ?;", (mid,)
    ).fetchone()
    is_collapsed_raw_pair = (
        st_row is not None
        and str(st_row[0] or "").lower() == "raw_jpeg"
        and mid not in self._expanded_stack_ids
    )
    if is_collapsed_raw_pair:
        members = self.catalog_repo.get_stack_member_ids(mid)
        if len(members) > 1 and members[0] == mid:
            new_stem = Path(new_fname).stem
            for comp_id in members[1:]:
                c_det = self.catalog_repo.get_media_detail(comp_id)
                if not c_det:
                    continue
                c_folder = Path(c_det["folder_path"])
                c_old_fname = str(c_det["filename"])
                c_ext = Path(c_old_fname).suffix
                c_new_fname = f"{new_stem}{c_ext}"
                c_old_path = c_folder / c_old_fname
                c_new_path = c_folder / c_new_fname
                if c_new_path.exists() and c_new_path != c_old_path:
                    return False, f"Cannot rename paired file: '{c_new_fname}' already exists."
                paired_companions.append((comp_id, c_old_path, c_new_path, c_new_fname))

    def _rename_sidecars(src_p: Path, dst_p: Path) -> None:
        from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

        for s_old, kind in find_sidecar_companions(src_p):
            s_new = sidecar_target_path(dst_p, kind)
            if s_old != src_p and not s_new.exists():
                try:
                    s_old.rename(s_new)
                except OSError:
                    pass

    release_window_media_handles(self, [old_path] + [c[1] for c in paired_companions])
    if old_path.exists():
        safe_filesystem_op_with_retry(lambda: old_path.rename(new_path))
        _rename_sidecars(old_path, new_path)
        sync_backup_after_move_or_rename(
            detail.get("original_backup_path"),
            old_path,
            new_path,
            db_dir=resolve_db_dir_from_repo(self.catalog_repo),
        )
    self.catalog_repo.rename_media(mid, new_fname)
    self._media_meta_lookup.pop(mid, None)

    renamed_exts = [Path(new_fname).suffix]
    for comp_id, c_old_p, c_new_p, c_new_fname in paired_companions:
        if c_old_p.exists():
            safe_filesystem_op_with_retry(lambda p1=c_old_p, p2=c_new_p: p1.rename(p2))
            _rename_sidecars(c_old_p, c_new_p)
        self.catalog_repo.rename_media(comp_id, c_new_fname)
        self._media_meta_lookup.pop(comp_id, None)
        renamed_exts.append(Path(c_new_fname).suffix)

    mv = getattr(self, "_media_viewer", None)
    if mv is not None and getattr(mv, "current_media_id", None) == mid:
        mv.current_file_path = new_path
        if self._is_active_lazy_view("_media_viewer"):
            self.setWindowTitle(f"{new_fname} - Essentials Photo Gallery")

    if paired_companions:
        ext_txt = " + ".join(renamed_exts)
        return True, f"✓ Renamed pair to '{Path(new_fname).stem}' ({ext_txt})"
    return True, f"✓ Renamed file to '{new_fname}'"


def on_selection_filename_committed(self, new_fname: str) -> None:
    target_ids = (
        [self.media_viewer.current_media_id]
        if self._is_active_lazy_view("_media_viewer")
        and self.media_viewer.current_media_id is not None
        else list(self._selected_ids)
    )
    if len(target_ids) != 1:
        return
    mid = target_ids[0]
    new_fname = new_fname.strip()
    if not new_fname:
        return
    try:
        ok, msg = self._rename_single_media_with_companions(mid, new_fname)
        if not ok:
            if msg:
                QMessageBox.warning(self, "Rename Error", msg)
                summary = self.catalog_repo.get_selection_summary(target_ids)
                self.right_tag_dock.bind_selection(target_ids, summary)
            return
        self.rebuild_and_run_query()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self.show_status_message(msg, 3500)
    except Exception as e:
        QMessageBox.warning(self, "Rename Error", f"Could not rename file: {e}")


def rotate_selection(self, clockwise: bool = True) -> None:
    target_ids = (
        [self.media_viewer.current_media_id]
        if self._is_active_lazy_view("_media_viewer")
        and self.media_viewer.current_media_id is not None
        else (self.grid_view.selected_media_ids() or list(self._selected_ids))
    )
    if not target_ids:
        return
    cmd = _RotateUndoCommand(self, target_ids, clockwise)
    self.undo_stack.push(cmd)


def _rotate_internal(self, target_ids: list[int], clockwise: bool) -> None:
    if not target_ids:
        return
    rot_map = self.catalog_repo.rotate_lossless(target_ids, clockwise=clockwise)
    rot_angle = 90 if clockwise else -90
    rot_transform = QTransform().rotate(rot_angle)

    for mid in target_ids:
        # 1. Update in-memory thumbnail cache immediately
        old_pm = self.pixmap_cache.get(mid)
        if old_pm is not None and not old_pm.isNull():
            self.pixmap_cache.put(mid, old_pm.transformed(rot_transform, Qt.SmoothTransformation))

        if (
            self.grid_view.catalog_model
            and self.grid_view.catalog_model.pixmap_cache is not self.pixmap_cache
        ):
            m_old_pm = self.grid_view.catalog_model.pixmap_cache.get(mid)
            if m_old_pm is not None and not m_old_pm.isNull():
                self.grid_view.catalog_model.pixmap_cache.put(
                    mid, m_old_pm.transformed(rot_transform, Qt.SmoothTransformation)
                )

        # 2. Rotate WebP thumbnail in thumbnails.db directly
        old_blob = self.thumb_repo.get_webp_blob(mid)
        if old_blob:
            qimg = QImage.fromData(old_blob, "WEBP")
            if not qimg.isNull():
                rot_qimg = qimg.transformed(rot_transform, Qt.SmoothTransformation)
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.WriteOnly)
                rot_qimg.save(buf, "WEBP", 80)
                buf.close()
                m_detail = self.catalog_repo.get_media_detail(mid)
                mtime = int(m_detail.get("mtime") or 0)
                self.thumb_repo.put_webp_blob(
                    mid, bytes(ba.data()), mtime, width=rot_qimg.width(), height=rot_qimg.height()
                )
        else:
            self.thumb_repo.invalidate([mid])

        # 2b. Rotate face crop thumbnails and person display pictures on rotated photo
        try:
            face_rows = self.catalog_repo.engine.catalog_conn().execute(
                "SELECT id, person_id FROM media_people WHERE media_id = ?;", (mid,)
            ).fetchall()
            for fr in face_rows:
                fid = int(fr["id"])
                f_blob = self.thumb_repo.get_face_thumbnail(fid)
                if f_blob:
                    fqimg = QImage.fromData(f_blob)
                    if not fqimg.isNull():
                        rot_fqimg = fqimg.transformed(rot_transform, Qt.SmoothTransformation)
                        fba = QByteArray()
                        fbuf = QBuffer(fba)
                        fbuf.open(QIODevice.WriteOnly)
                        rot_fqimg.save(fbuf, "WEBP", 88)
                        fbuf.close()
                        new_face_bytes = bytes(fba.data())
                        self.thumb_repo.put_face_thumbnail(fid, new_face_bytes)
                        pid = int(fr["person_id"]) if fr["person_id"] is not None else None
                        if pid:
                            p_row = self.catalog_repo.engine.catalog_conn().execute(
                                "SELECT avatar_media_people_id FROM people WHERE id = ?;", (pid,)
                            ).fetchone()
                            if p_row and p_row["avatar_media_people_id"] == fid:
                                with self.catalog_repo.engine.write_lock:
                                    self.catalog_repo.engine.catalog_conn().execute(
                                        "UPDATE people SET thumbnail_blob = ? WHERE id = ?;",
                                        (new_face_bytes, pid),
                                    )
                                    self.catalog_repo.engine.catalog_conn().commit()
        except Exception:
            pass

        self._media_meta_lookup.pop(mid, None)

    # 3. Update catalog model records immediately with new orientation & swapped dimensions
    if self.grid_view.catalog_model:
        for mid, new_orient in rot_map.items():
            self.grid_view.catalog_model.update_items_metadata([mid], orientation=new_orient)

    # 4. If single viewer is currently viewing one of the rotated photos, rotate in memory directly!
    if (
        self._is_active_lazy_view("_media_viewer")
        and self.media_viewer.current_media_id in target_ids
    ):
        self.media_viewer.apply_in_memory_rotation(clockwise=clockwise)
        if self.media_viewer.current_media_id in rot_map:
            self.media_viewer.current_orientation = int(rot_map[self.media_viewer.current_media_id])
        self.media_viewer.setFocus()
        self.media_viewer.graphics_view.setFocus()

    self.rebuild_and_run_query()
    self.grid_view.viewport().update()
    rot_dir = "clockwise" if clockwise else "counter-clockwise"
    self.show_status_message(f"✓ Rotated {len(target_ids)} item(s) {rot_dir}", 3000)


def delete_selection_to_recycle_bin(self) -> int:
    in_viewer = (
        self._is_active_lazy_view("_media_viewer")
        and self.media_viewer.current_media_id is not None
    )
    if in_viewer and getattr(self.media_viewer, "is_markup_mode", False):
        return 0
    current_viewer_idx = None
    if in_viewer:
        current_viewer_idx = self.catalog_model.record_index_for_id(self.media_viewer.current_media_id)

    target_ids = (
        [self.media_viewer.current_media_id]
        if in_viewer
        else (self.grid_view.selected_media_ids() or list(self._selected_ids))
    )
    if not target_ids:
        return 0
    if not in_viewer:
        expanded = self.expand_stack_targets_if_collapsed(target_ids, action_label="delete")
        if expanded is None:
            return 0
        target_ids = expanded
        if not target_ids:
            return 0
    from src.ui.trash_helpers import (
        load_send2trash,
        show_trash_failures_warning,
        trash_file_safe,
        trash_sidecars_and_backup,
    )

    send2trash = load_send2trash()
    deleted_count = 0
    last_deleted_name = ""
    deleted_ids: list[int] = []
    trash_failures: list[tuple[Path, str]] = []
    stack_ids_to_reconcile: list[int] = []
    release_window_media_handles_for_ids(self, target_ids, include_viewer=in_viewer)
    conn = self.engine.catalog_conn()
    db_dir = resolve_db_dir_from_repo(self.catalog_repo)
    for mid in list(target_ids):
        try:
            detail = self.catalog_repo.get_media_detail(mid)
            fpath = Path(detail["folder_path"]) / str(detail["filename"])
            ok, err = trash_file_safe(
                fpath,
                send2trash_fn=send2trash,
                retry_fn=safe_filesystem_op_with_retry,
            )
            if not ok:
                trash_failures.append((fpath, err or "Failed to move file to Recycle Bin."))
                continue
            trash_sidecars_and_backup(
                fpath,
                original_backup_path=detail.get("original_backup_path"),
                db_dir=db_dir,
                send2trash_fn=send2trash,
            )
            deleted_ids.append(int(mid))
            if detail.get("stack_parent_id") is not None:
                stack_ids_to_reconcile.append(int(mid))
            deleted_count += 1
            last_deleted_name = str(detail["filename"])
        except Exception as exc:
            trash_failures.append((Path(str(mid)), str(exc) or type(exc).__name__))

    if deleted_ids:
        with self.engine.write_lock:
            for i in range(0, len(deleted_ids), 500):
                chunk = deleted_ids[i : i + 500]
                placeholders = ",".join("?" for _ in chunk)
                conn.execute(f"DELETE FROM media WHERE id IN ({placeholders});", chunk)
            conn.commit()
        for smid in stack_ids_to_reconcile:
            self.catalog_repo.reconcile_stack_after_delete(smid)
        if getattr(self, "semantic_repo", None) is not None:
            try:
                self.semantic_repo.delete_vectors(deleted_ids)
            except Exception:
                pass
        self.thumb_repo.invalidate(deleted_ids)
        if getattr(self, "_image_basket_ctrl", None) is not None:
            self._image_basket_ctrl.remove_media_ids(deleted_ids)
        del_set = set(deleted_ids)
        self._selected_ids = [m for m in self._selected_ids if m not in del_set]
        if self._lead_selected_id in del_set:
            self._lead_selected_id = self._selected_ids[0] if self._selected_ids else None
    if trash_failures:
        show_trash_failures_warning(self, trash_failures)
    if in_viewer:
        self._deferred_nav_refresh_pending = True
    elif "PYTEST_CURRENT_TEST" not in os.environ:
        self._schedule_deferred_nav_refresh(350)
    else:
        self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query()
    if in_viewer:
        records = self.catalog_model._records
        if records:
            target_idx = current_viewer_idx if current_viewer_idx is not None else 0
            if target_idx >= len(records):
                target_idx = len(records) - 1
            next_id = records[target_idx].id
            self._selected_ids = [next_id]
            self._lead_selected_id = next_id
            summary = self.catalog_repo.get_selection_summary([next_id])
            self.right_tag_dock.bind_selection([next_id], summary)
            self.open_single_viewer(next_id)
        else:
            self.media_viewer.current_media_id = None
            self.media_viewer.current_file_path = None
            self.show_grid_view()
    if deleted_count == 1 and last_deleted_name:
        self.show_status_message(f"✓ Moved '{last_deleted_name}' to Recycle Bin", 4000)
    elif deleted_count > 1:
        self.show_status_message(f"✓ Moved {deleted_count:,} items to Recycle Bin", 4000)
    elif target_ids:
        self.show_status_message("⚠ Could not delete selected item(s)", 4000)
    return deleted_count


def rename_selection(self, media_ids: Sequence[int] | None = None) -> None:
    """Selects the filename field in the right Information panel (or prompts) for renaming."""
    target_ids = list(media_ids) if media_ids is not None else list(self.get_active_target_ids())
    if not target_ids:
        return
    if len(target_ids) == 1:
        if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None and self.right_tag_dock.isVisible():
            self.right_tag_dock.raise_()
            self.right_tag_dock.focus_filename_rename()
            return
        mid = target_ids[0]
        try:
            detail = self.catalog_repo.get_media_detail(mid)
            old_fname = str(detail["filename"])
            folder_p = Path(detail["folder_path"])
            old_path = folder_p / old_fname
            stem = Path(old_fname).stem
            ext = Path(old_fname).suffix
            new_stem, ok = QInputDialog.getText(
                self, "Rename", "Enter a new name for the file:", text=stem
            )
            if not ok or not new_stem.strip() or new_stem.strip() == stem:
                return
            new_fname = f"{new_stem.strip()}{ext}"
            ok, msg = self._rename_single_media_with_companions(mid, new_fname)
            if not ok:
                if msg:
                    QMessageBox.warning(self, "Rename Error", msg)
                return
            if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
                summary = self.catalog_repo.get_selection_summary([mid])
                self.right_tag_dock.bind_selection([mid], summary)
            self.rebuild_and_run_query()
            self.show_status_message(msg, 4000)
        except Exception as e:
            QMessageBox.warning(self, "Rename Error", f"Could not rename file: {e}")
    else:
        from src.ui.batch_rename_dialog import (
            BatchRenameDialog,
            execute_batch_rename_plan,
        )

        items: list[dict] = []
        for mid in target_ids:
            try:
                detail = self.catalog_repo.get_media_detail(mid)
            except Exception:
                detail = None
            if not detail:
                continue
            items.append(
                {
                    "id": int(mid),
                    "folder_path": str(detail.get("folder_path") or ""),
                    "folder_name": str(detail.get("folder_name") or ""),
                    "filename": str(detail.get("filename") or ""),
                    "date_taken": detail.get("date_taken"),
                    "mtime": detail.get("mtime"),
                    "camera_make": detail.get("camera_make") or detail.get("make") or "",
                    "camera_model": detail.get("camera_model") or detail.get("model") or "",
                    "lens_model": detail.get("lens_model") or "",
                    "iso": detail.get("iso"),
                    "focal_length": detail.get("focal_length"),
                    "focal_length_35mm": detail.get("focal_length_35mm"),
                    "f_number": detail.get("f_number"),
                    "exposure_time": detail.get("exposure_time"),
                    "film_mode": detail.get("film_mode") or "",
                    "rating": detail.get("rating"),
                    "location_city": detail.get("location_city") or "",
                    "location_state": detail.get("location_state") or "",
                    "location_country": detail.get("location_country") or "",
                    "location_name": detail.get("location_name") or "",
                    "author": detail.get("author") or "",
                    "width": detail.get("width"),
                    "height": detail.get("height"),
                    "original_backup_path": detail.get("original_backup_path"),
                }
            )
        if not items:
            return
        dlg = BatchRenameDialog(items, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        plan = dlg.rename_plan()
        if not plan:
            return
        release_window_media_handles(self, [row["old_path"] for row in plan])
        renamed, errors = execute_batch_rename_plan(
            plan,
            self.catalog_repo,
            media_meta_lookup=self._media_meta_lookup,
        )
        if getattr(self.media_viewer, "current_media_id", None) is not None:
            cur_id = int(self.media_viewer.current_media_id)
            for row in plan:
                if int(row["media_id"]) == cur_id and row["new_path"].exists():
                    self.media_viewer.current_file_path = row["new_path"]
                    if self._is_active_lazy_view("_media_viewer"):
                        self.setWindowTitle(f"{row['new_name']} - Essentials Photo Gallery")
                    break
        self.rebuild_and_run_query()
        if errors:
            QMessageBox.warning(
                self,
                "Batch Rename Warning",
                f"Renamed {renamed} file(s), but encountered errors:\n" + "\n".join(errors[:8]),
            )
        else:
            self.show_status_message(f"✓ Renamed {renamed} file(s)", 4000)


def open_resize_dialog(self, media_ids: Sequence[int] | None = None, *, zip_output: bool = False) -> ResizePhotoDialog | None:
    """Opens the Export dialog for selected image photos."""
    target_ids = list(media_ids) if media_ids is not None else (self.grid_view.selected_media_ids() or list(self._selected_ids))
    if not target_ids:
        return None
    file_paths: list[Path] = []
    for mid in target_ids:
        try:
            detail = self.catalog_repo.get_media_detail(mid)
            fpath = Path(detail["folder_path"]) / str(detail["filename"])
            if fpath.exists() and not bool(detail.get("is_video")):
                file_paths.append(fpath)
        except Exception:
            pass
    if not file_paths:
        return None
    from src.ui.export_dialog import ResizePhotoDialog
    dlg = ResizePhotoDialog(file_paths, parent=self, zip_output=zip_output)
    if dlg.exec() == ResizePhotoDialog.Accepted:
        zips = [p for p in dlg.generated_files if p.suffix.lower() == ".zip"]
        if zips:
            self.show_status_message(f"✓ Exported {len(file_paths)} photo(s) to {zips[0].name}", 4500)
        else:
            for d in {p.parent for p in dlg.generated_files}:
                self.scan_folder(d, include_subfolders=False)
            self.show_status_message(f"✓ Exported {len(dlg.generated_files)} photo(s)", 4000)
    return dlg


def run_export_preset(self, preset: Any, file_paths: list[Path] | None = None, *, media_ids: Sequence[int] | None = None) -> None:
    """Runs a 1-click export preset in the background for the current selection."""
    if file_paths is not None:
        paths = [Path(p) for p in file_paths if Path(p).exists()]
    else:
        target_ids = list(media_ids) if media_ids is not None else (self.grid_view.selected_media_ids() or list(self._selected_ids))
        paths = [Path(d["folder_path"]) / str(d["filename"]) for mid in target_ids for d in [self.catalog_repo.get_media_detail(mid)] if d and not d.get("is_video")]
        paths = [p for p in paths if p.exists()]
    if not paths:
        return
    from src.ui.export_dialog import run_quick_export_preset

    def _on_done(generated: list[Path], p: Any) -> None:
        for d in {out.parent for out in generated}:
            self.scan_folder(d, include_subfolders=False)
        self.show_status_message(f"✓ Exported {len(generated)} photo(s) using '{p.name}'", 5000)

    run_quick_export_preset(self, paths, preset, on_done=_on_done)


def make_copy_of_selection(self, prompt_dialog: bool = True) -> list[Path]:
    """Creates a duplicate copy of selected media (or current image in viewer)."""
    target_ids = (
        [self.media_viewer.current_media_id]
        if self._is_active_lazy_view("_media_viewer")
        and self.media_viewer.current_media_id is not None
        else (self.grid_view.selected_media_ids() or list(self._selected_ids))
    )
    if not target_ids:
        return []

    mid = target_ids[0]
    try:
        detail = self.catalog_repo.get_media_detail(mid)
        folder_p = Path(detail["folder_path"])
        old_fname = str(detail["filename"])
        src_file = folder_p / old_fname
        if not src_file.exists():
            return []

        stem = src_file.stem
        ext = src_file.suffix.lower()

        # Generate default candidate: e.g. "DSC06914 (2).jpg"
        import re
        m = re.match(r"^(.*?)\s*\((\d+)\)$", stem)
        if m:
            base_stem = m.group(1).rstrip()
            start_n = int(m.group(2)) + 1
        else:
            base_stem = stem
            start_n = 2

        n = start_n
        while True:
            candidate_name = f"{base_stem} ({n}){src_file.suffix}"
            if not (folder_p / candidate_name).exists():
                break
            n += 1

        default_save_path = folder_p / candidate_name

        # Construct file dialog filter string
        if ext in (".jpg", ".jpeg", ".jpe", ".jfif"):
            filter_str = (
                "JPG (*.jpg;*.jpe;*.exif;*.jfif;*.jpeg);;"
                "PNG (*.png);;"
                "TIFF (*.tif;*.tiff);;"
                "BMP (*.bmp);;"
                "All Files (*.*)"
            )
            selected_filter = "JPG (*.jpg;*.jpe;*.exif;*.jfif;*.jpeg)"
        elif ext == ".png":
            filter_str = (
                "PNG (*.png);;"
                "JPG (*.jpg;*.jpe;*.exif;*.jfif;*.jpeg);;"
                "All Files (*.*)"
            )
            selected_filter = "PNG (*.png)"
        elif ext in (".tif", ".tiff"):
            filter_str = (
                "TIFF (*.tif;*.tiff);;"
                "JPG (*.jpg;*.jpe;*.exif;*.jfif;*.jpeg);;"
                "All Files (*.*)"
            )
            selected_filter = "TIFF (*.tif;*.tiff)"
        elif ext == ".bmp":
            filter_str = (
                "BMP (*.bmp);;"
                "JPG (*.jpg;*.jpe;*.exif;*.jfif;*.jpeg);;"
                "All Files (*.*)"
            )
            selected_filter = "BMP (*.bmp)"
        else:
            filter_str = f"{ext.upper().lstrip('.')} (*{ext});;All Files (*.*)"
            selected_filter = f"{ext.upper().lstrip('.')} (*{ext})"

        is_test_env = "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if prompt_dialog and not is_test_env:
            dest_path_str, _ = QFileDialog.getSaveFileName(
                self,
                "Make a copy",
                str(default_save_path),
                filter_str,
                selected_filter,
            )
            if not dest_path_str:
                return []
            new_file = Path(dest_path_str)
        else:
            new_file = default_save_path

        # If in single media viewer and active edits exist, save current edited pixels
        in_viewer = (
            self._is_active_lazy_view("_media_viewer")
            and self.media_viewer.current_media_id == mid
        )
        if in_viewer and self.media_viewer.current_pil_image is not None:
            self.media_viewer.ensure_master_rendered()
            save_fmt = "JPEG" if new_file.suffix.lower() in (".jpg", ".jpeg") else "PNG"
            self.media_viewer.current_pil_image.save(new_file, format=save_fmt, quality=95)
        else:
            from src.utils.paths import is_cloud_only_file

            if is_cloud_only_file(src_file):
                self.show_status_message("Cannot copy cloud-only file — download locally first.", 4000)
                return
            shutil.copy2(src_file, new_file)

        # Rescan destination directory so the copy shows in gallery
        self.scan_folder(new_file.parent, include_subfolders=False)
        self.rebuild_and_run_query()

        # Find the new media ID in database and clone tags / star rating / caption / flag
        new_mid = None
        try:
            conn = self.engine.catalog_conn()
            f_row = conn.execute("SELECT id FROM folders WHERE path = ?;", (str(new_file.parent),)).fetchone()
            if f_row:
                m_row = conn.execute(
                    "SELECT id FROM media WHERE folder_id = ? AND filename = ?;",
                    (f_row[0], new_file.name),
                ).fetchone()
                if m_row:
                    new_mid = int(m_row[0])
                    conn.execute(
                        "UPDATE media SET rating = (SELECT rating FROM media WHERE id = ?), "
                        "caption = (SELECT caption FROM media WHERE id = ?), "
                        "flagged = (SELECT flagged FROM media WHERE id = ?) "
                        "WHERE id = ?;",
                        (mid, mid, mid, new_mid),
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO media_tags (media_id, tag_id) "
                        "SELECT ?, tag_id FROM media_tags WHERE media_id = ?;",
                        (new_mid, mid),
                    )
                    conn.commit()
        except Exception:
            pass

        if in_viewer and new_mid:
            # Switch viewer to the newly created copy so user seamlessly continues editing it
            self.open_single_viewer(new_mid)
        else:
            self._select_file_in_grid(new_file)

        self.show_status_message(f"✓ Created copy: {new_file.name}", 4000)
        return [new_file]

    except Exception as e:
        self.show_status_message(f"⚠ Copy error: {e}", 4000)
        return []


def open_print_dialog(self) -> None:
    """Opens the fully-featured Print Pictures dialog for active/selected photos."""
    from src.ui.print_dialog import PrintPicturesDialog

    items_to_print: list[Any] = []

    if self._is_active_lazy_view("_media_viewer"):
        if getattr(self.media_viewer, "current_is_video", False):
            QMessageBox.information(self, "Print", "Videos cannot be printed. Please select a photo to print.")
            return
        if self.media_viewer.master_np_rgb is not None:
            # If adjustments exist, render adjusted image
            try:
                if hasattr(self.media_viewer, "get_current_display_pixmap"):
                    pm = self.media_viewer.get_current_display_pixmap()
                    qimg = pm.toImage()
                else:
                    rendered_np = self.media_viewer.display_proxy_rgb or self.media_viewer.master_np_rgb
                    h, w = rendered_np.shape[:2]
                    qimg = QImage(rendered_np.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
            except Exception:
                rendered_np = self.media_viewer.master_np_rgb
                h, w = rendered_np.shape[:2]
                qimg = QImage(rendered_np.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()

            fname = "Photo"
            if self.media_viewer.current_file_path:
                fname = self.media_viewer.current_file_path.name
            items_to_print.append((fname, qimg))
    else:
        # Grid view selection
        target_ids = list(self._selected_ids)
        if not target_ids:
            cur_id = getattr(self.grid_view, "_last_selected_id", None)
            if cur_id:
                target_ids = [cur_id]

        for mid in target_ids:
            try:
                detail = self.catalog_repo.get_media_detail(mid)
                if detail.get("is_video"):
                    continue
                full_path = Path(detail["folder_path"]) / str(detail["filename"])
                if full_path.is_file():
                    items_to_print.append(full_path)
            except Exception:
                continue

    if not items_to_print:
        QMessageBox.information(self, "Print", "No pictures are selected to print.")
        return

    dlg = PrintPicturesDialog(items_to_print, self)
    dlg.exec()


def _get_selected_photo_paths_and_details(self, media_ids: Sequence[int] | None = None) -> tuple[list[Path], list[dict[str, Any]]]:
    """Retrieves file paths and catalog metadata records for the active or selected photos."""
    paths: list[Path] = []
    details: list[dict[str, Any]] = []

    if media_ids is None and self._is_active_lazy_view("_media_viewer"):
        if getattr(self.media_viewer, "current_is_video", False):
            return [], []
        p = Path(self.media_viewer.current_file_path) if self.media_viewer.current_file_path else None
        if p is None and self.media_viewer.current_media_id is not None:
            try:
                det = self.catalog_repo.get_media_detail(self.media_viewer.current_media_id)
                p = Path(det["folder_path"]) / str(det["filename"])
            except Exception:
                p = None

        bgr = None
        if getattr(self.media_viewer, "master_np_rgb", None) is not None:
            import cv2
            bgr = cv2.cvtColor(self.media_viewer.master_np_rgb, cv2.COLOR_RGB2BGR)
        elif getattr(self.media_viewer, "current_pil_image", None) is not None:
            import cv2, numpy as np
            rgb = np.array(self.media_viewer.current_pil_image.convert("RGB"))
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        elif p and p.is_file():
            import cv2
            bgr = cv2.imread(str(p))

        if p is not None:
            paths.append(p)
        elif bgr is not None:
            paths.append(Path("photo.jpg"))

        d: dict[str, Any] = {
            "file_path": str(p) if p else "",
            "filename": p.name if p else "photo.jpg",
            "folder_path": str(p.parent) if p else "",
        }
        if self.media_viewer.current_media_id is not None:
            try:
                det = self.catalog_repo.get_media_detail(self.media_viewer.current_media_id)
                for k in ("caption", "date_taken", "mtime", "confirmed_people", "people", "face_regions"):
                    if k in det:
                        d[k] = det[k]
            except Exception:
                pass
        if bgr is not None:
            d["image_bgr"] = bgr
        details.append(d)
    else:
        target_ids = list(media_ids) if media_ids is not None else list(self._selected_ids)
        if not target_ids:
            cur_id = getattr(self.grid_view, "_last_selected_id", None)
            if cur_id:
                target_ids = [cur_id]

        for mid in target_ids:
            try:
                det = self.catalog_repo.get_media_detail(mid)
                if det.get("is_video"):
                    continue
                folder_p = det.get("folder_path")
                fname = det.get("filename")
                full_p = Path(det.get("file_path") or (Path(folder_p) / str(fname)))
                if full_p.is_file():
                    paths.append(full_p)
                    det["file_path"] = str(full_p)
                    details.append(det)
            except Exception:
                continue

    return paths, details
