"""
Save, Save as Copy, Backup, Revert, and Unsaved-Edits helpers for SingleMediaViewer.

Extracted from ``src/ui/media_viewer.py`` to keep viewer persistence and spatial
face-box healing modular without introducing circular imports.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QFileDialog

from src.imaging.image_loader import (
    ALPHA_SAVE_DOT_EXT_SET,
    RAW_DOT_EXT_SET,
    build_save_pil_image,
    transform_alpha_for_recipe,
)
from src.imaging.opencv_engine import (
    PhotoAdjustmentRecipe,
    render_adjusted_image,
)

logger = logging.getLogger(__name__)


class RevertToOriginalUndoCommand(QUndoCommand):
    """Undoable/Redoable command for Reverting a photo to its original state."""

    def __init__(
        self,
        viewer: Any,
        before_rgb: np.ndarray | None,
        before_alpha: np.ndarray | None,
        before_recipe: PhotoAdjustmentRecipe,
        before_orientation: int,
        before_crop_committed: bool,
        backup_path: Path | None = None,
        edited_file_bytes: bytes | None = None,
        original_file_bytes: bytes | None = None,
        description: str = "Revert to Original",
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        self.before_rgb = before_rgb.copy() if before_rgb is not None else None
        self.before_alpha = before_alpha.copy() if before_alpha is not None else None
        self.before_recipe = before_recipe.copy()
        self.before_orientation = int(before_orientation or 1)
        self.before_crop_committed = bool(before_crop_committed)
        self.backup_path = backup_path
        self.edited_file_bytes = edited_file_bytes
        self.original_file_bytes = original_file_bytes

    def undo(self) -> None:
        v = self.viewer
        if (
            self.edited_file_bytes is not None
            and self.original_file_bytes is not None
            and self.backup_path is not None
            and v.current_file_path is not None
        ):
            try:
                self.backup_path.parent.mkdir(parents=True, exist_ok=True)
                self.backup_path.write_bytes(self.original_file_bytes)
                v.current_file_path.write_bytes(self.edited_file_bytes)
            except OSError:
                pass
            if hasattr(v, "catalog_repo") and v.catalog_repo and v.current_media_id is not None:
                try:
                    st = v.current_file_path.stat()
                    dims = (
                        (int(self.before_rgb.shape[1]), int(self.before_rgb.shape[0]))
                        if self.before_rgb is not None
                        else (None, None)
                    )
                    v.catalog_repo.update_media_metadata(
                        int(v.current_media_id),
                        orientation=self.before_orientation,
                        width=dims[0],
                        height=dims[1],
                        mtime=int(st.st_mtime),
                        size=int(st.st_size),
                    )
                except Exception:
                    pass
            if v.current_media_id is not None:
                v.pixel_edit_saved.emit(int(v.current_media_id), str(self.backup_path))

        if self.before_rgb is not None:
            v.master_np_rgb = self.before_rgb.copy()
            v.master_alpha = self.before_alpha.copy() if self.before_alpha is not None else None
            v.master_pil_image = Image.fromarray(v.master_np_rgb)
        v.current_orientation = self.before_orientation
        v._crop_committed = self.before_crop_committed
        v.current_recipe = self.before_recipe.copy()
        v._original_pixmap = None
        v._update_display_proxy()
        v._render_current_recipe()
        v.set_zoom_mode("fit")
        v.recipe_changed.emit(v.current_recipe)
        v.update_revert_state()

    def redo(self) -> None:
        self.viewer._execute_revert_to_original(
            backup_path=self.backup_path,
            original_file_bytes=self.original_file_bytes,
        )


def has_unsaved_adjustments(viewer: Any) -> bool:
    """Returns True if the current photo has uncommitted recipe adjustments or undoable edits."""
    recipe_dirty = viewer.current_recipe is not None and not viewer.current_recipe.is_default()
    try:
        idx = viewer.undo_stack.index() if hasattr(viewer, "undo_stack") and viewer.undo_stack is not None else 0
        top_is_revert = idx > 0 and isinstance(
            viewer.undo_stack.command(idx - 1), RevertToOriginalUndoCommand
        )
        undo_dirty = idx > 0 and not top_is_revert
    except RuntimeError:
        undo_dirty = False
    return recipe_dirty or undo_dirty


def save_current_image_with_backup(viewer: Any) -> str | None:
    """
    Stashes the pristine original file into '<folder>/.OriginalFiles/<filename>'
    (if not already backed up) before saving the rendered recipe image to disk.
    Returns the backup file path.
    """
    if (
        viewer.master_np_rgb is None
        or viewer.current_file_path is None
        or viewer.current_media_id is None
        or viewer.current_is_video
    ):
        return None

    # Flush any active inline text or movable markup element before rendering the copy
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    if (
        getattr(viewer, "_active_movable_element", None) is not None
        or getattr(viewer, "_pending_markup_element", None) is not None
    ):
        viewer._finalize_movable_markup()

    viewer.ensure_master_rendered()

    # Never overwrite proprietary Camera RAW sensor files in-place; route safely to Save as Copy (.jpg)
    if viewer.current_file_path.suffix.lower() in RAW_DOT_EXT_SET:
        return viewer.save_as_copy()

    viewer.ensure_master_rendered()
    viewer._stop_animated_image()
    backup_dir = viewer.current_file_path.parent / ".OriginalFiles"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / viewer.current_file_path.name

    if not backup_path.exists() and viewer.current_file_path.exists():
        shutil.copy2(viewer.current_file_path, backup_path)

    crop_box = viewer.current_recipe.crop_rect
    norm_crop = None
    if crop_box is not None and viewer.master_np_rgb is not None:
        l, t, r, b = crop_box
        master_h, master_w = viewer.master_np_rgb.shape[:2]
        if master_w > 0 and master_h > 0:
            norm_crop = (
                float(l) / master_w,
                float(t) / master_h,
                float(r - l) / master_w,
                float(b - t) / master_h,
            )

    final_rendered = render_adjusted_image(
        viewer.master_np_rgb, viewer.current_recipe, media_id=viewer.current_media_id
    )
    final_alpha = (
        transform_alpha_for_recipe(
            viewer.master_alpha, viewer.current_recipe, target_hw=final_rendered.shape[:2]
        )
        if viewer.master_alpha is not None
        else None
    )
    target_sfx = viewer.current_file_path.suffix.lower()
    save_img = build_save_pil_image(final_rendered, final_alpha, target_sfx)

    save_kwargs: dict[str, Any] = {}
    if target_sfx in (".jpg", ".jpeg"):
        save_kwargs["quality"] = 95
    elif target_sfx in (".webp", ".jxl", ".avif", ".heic", ".heif"):
        save_kwargs["quality"] = 90
    try:
        with Image.open(backup_path if backup_path.exists() else viewer.current_file_path) as orig_pil:
            orig_exif = orig_pil.getexif()
            if orig_exif:
                orig_exif[0x0112] = 1
                if target_sfx == ".jxl":
                    save_kwargs["exif"] = orig_exif.tobytes()
                elif target_sfx not in (".png", ".tif", ".tiff"):
                    save_kwargs["exif"] = orig_exif
    except Exception:
        pass
    save_img.save(viewer.current_file_path, **save_kwargs)
    viewer.current_orientation = 1
    if hasattr(viewer, "catalog_repo") and viewer.catalog_repo and viewer.current_media_id is not None:
        try:
            st = viewer.current_file_path.stat()
            viewer.catalog_repo.update_media_metadata(
                int(viewer.current_media_id),
                orientation=1,
                width=int(save_img.width),
                height=int(save_img.height),
                mtime=int(st.st_mtime),
                size=int(st.st_size),
            )
        except Exception:
            pass

    if norm_crop is not None and viewer.current_media_id is not None:
        if hasattr(viewer, "catalog_repo") and viewer.catalog_repo:
            try:
                viewer.catalog_repo.transform_face_regions_for_crop(
                    int(viewer.current_media_id), *norm_crop
                )
            except Exception:
                pass

    viewer.master_alpha = final_alpha if target_sfx in ALPHA_SAVE_DOT_EXT_SET else None
    viewer.master_np_rgb = (
        final_rendered
        if viewer.master_alpha is not None
        else np.ascontiguousarray(np.array(save_img.convert("RGB"), dtype=np.uint8))
    )
    viewer.master_pil_image = Image.fromarray(viewer.master_np_rgb)
    viewer._update_display_proxy()
    viewer.current_recipe = PhotoAdjustmentRecipe()
    viewer.undo_stack.clear()
    viewer._render_current_recipe()

    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(int(viewer.current_media_id), str(backup_path))
    viewer._prefetch_cache.invalidate(viewer.current_file_path)
    viewer._purge_all_transient_scene_items()
    viewer.update_revert_state()
    return str(backup_path)


def save_as_resized_copy(viewer: Any) -> list[Path]:
    """Bakes active non-destructive edits/crop and opens ResizePhotoDialog for a single photo."""
    if (
        viewer.master_np_rgb is None
        or viewer.current_file_path is None
        or viewer.current_is_video
    ):
        return []

    viewer.ensure_master_rendered()
    final_rendered = render_adjusted_image(
        viewer.master_np_rgb, viewer.current_recipe, media_id=viewer.current_media_id
    )
    final_alpha = (
        transform_alpha_for_recipe(
            viewer.master_alpha, viewer.current_recipe, target_hw=final_rendered.shape[:2]
        )
        if viewer.master_alpha is not None
        else None
    )
    target_sfx = viewer.current_file_path.suffix.lower()
    baked_img = build_save_pil_image(final_rendered, final_alpha, target_sfx)

    from src.ui.dialogs import ResizePhotoDialog

    dlg = ResizePhotoDialog([viewer.current_file_path], parent=viewer, in_memory_image=baked_img)
    if dlg.exec() == ResizePhotoDialog.Accepted:
        return list(dlg.generated_files)
    return []


def save_as_copy(viewer: Any, forced_target: str | None = None) -> str | None:
    """
    Saves the edited version as a separate new file without touching the original:
    - forced_target: None (reads settings), "original" (forces original folder), or "choose" (prompts save dialog).
    - If loc_mode == "ask" or forced_target == "choose": prompts standard system save dialog.
    - Synchronously registers new file in catalog_repo so new media_id is valid immediately.
    - Automatically switches viewer to display the newly saved copy if enabled in Options.
    - Emits pixel_edit_saved_as_copy(original_media_id, new_path)
    """
    if (
        viewer.master_np_rgb is None
        or viewer.current_file_path is None
        or viewer.current_media_id is None
        or viewer.current_is_video
    ):
        return None

    # Flush any active inline text or movable markup element before rendering the copy
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    if (
        getattr(viewer, "_active_movable_element", None) is not None
        or getattr(viewer, "_pending_markup_element", None) is not None
    ):
        viewer._finalize_movable_markup()

    viewer.ensure_master_rendered()

    settings = QSettings("PhotoGallery64", "PhotoGallery64")
    loc_mode = str(settings.value("save_copy_location", "original"))
    custom_folder = str(settings.value("save_copy_custom_folder", "") or "").strip()
    naming_pattern = str(settings.value("save_copy_naming_pattern", "{stem}_edited"))
    switch_view = settings.value("save_copy_switch_view", True, type=bool)

    stem = viewer.current_file_path.stem
    orig_suffix = viewer.current_file_path.suffix
    is_raw_source = orig_suffix.lower() in RAW_DOT_EXT_SET
    if viewer.master_alpha is not None and orig_suffix.lower() not in ALPHA_SAVE_DOT_EXT_SET:
        suffix = ".png"
    elif is_raw_source:
        suffix = ".jpg"
    else:
        suffix = orig_suffix

    if "{stem}" in naming_pattern:
        base_pattern = naming_pattern.replace("{stem}", stem)
    else:
        base_pattern = f"{stem}_edited"

    if forced_target == "choose" or (forced_target is None and loc_mode in ("ask", "prompt")):
        initial_path = str(viewer.current_file_path.parent / f"{base_pattern}{suffix}")
        if is_raw_source:
            filter_str = (
                "JPEG (*.jpg *.jpeg);;PNG (*.png);;WebP (*.webp);;JPEG XL (*.jxl);;"
                "AVIF (*.avif);;HEIF (*.heic *.heif);;TIFF (*.tif *.tiff);;All Files (*.*)"
            )
        else:
            filter_str = (
                f"Images (*{suffix});;JPEG (*.jpg *.jpeg);;PNG (*.png);;"
                "WebP (*.webp);;JPEG XL (*.jxl);;AVIF (*.avif);;HEIF (*.heic *.heif);;"
                "TIFF (*.tif *.tiff);;All Files (*.*)"
            )
        chosen, _ = QFileDialog.getSaveFileName(
            viewer,
            "Save as Copy",
            initial_path,
            filter_str,
        )
        if not chosen:
            return None
        candidate = Path(chosen)
        if not candidate.suffix or candidate.suffix.lower() in RAW_DOT_EXT_SET:
            candidate = candidate.with_suffix(".jpg")
    else:
        if forced_target == "original" or loc_mode == "original":
            parent_dir = viewer.current_file_path.parent
        elif loc_mode == "custom" and custom_folder and Path(custom_folder).is_dir():
            parent_dir = Path(custom_folder)
        else:
            parent_dir = viewer.current_file_path.parent

        candidate = parent_dir / f"{base_pattern}{suffix}"
        if candidate.exists():
            counter = 2
            while True:
                candidate = parent_dir / f"{base_pattern}_{counter}{suffix}"
                if not candidate.exists():
                    break
                counter += 1

    final_rendered = render_adjusted_image(
        viewer.master_np_rgb, viewer.current_recipe, media_id=viewer.current_media_id
    )
    final_alpha = (
        transform_alpha_for_recipe(
            viewer.master_alpha, viewer.current_recipe, target_hw=final_rendered.shape[:2]
        )
        if viewer.master_alpha is not None
        else None
    )
    cand_sfx = candidate.suffix.lower()
    save_img = build_save_pil_image(final_rendered, final_alpha, cand_sfx)
    save_kwargs: dict[str, Any] = {}
    if cand_sfx in (".jpg", ".jpeg"):
        save_kwargs["quality"] = 95
    elif cand_sfx in (".webp", ".jxl", ".avif", ".heic", ".heif"):
        save_kwargs["quality"] = 90
    if not is_raw_source:
        try:
            with Image.open(viewer.current_file_path) as orig_pil:
                orig_exif = orig_pil.getexif()
                if orig_exif:
                    orig_exif[0x0112] = 1
                    if cand_sfx == ".jxl":
                        save_kwargs["exif"] = orig_exif.tobytes()
                    elif cand_sfx not in (".png", ".tif", ".tiff"):
                        save_kwargs["exif"] = orig_exif
        except Exception:
            pass
    save_img.save(candidate, **save_kwargs)

    mid = int(viewer.current_media_id)

    # Synchronously register folder & media in database so new_mid is valid immediately (0ms)
    new_mid: int | None = None
    if getattr(viewer, "catalog_repo", None) is not None:
        try:
            p_dir = candidate.parent
            orig_detail = viewer.catalog_repo.get_media_detail(mid) if mid else {}
            same_folder = False
            try:
                same_folder = (
                    viewer.current_file_path is not None
                    and p_dir.resolve() == viewer.current_file_path.parent.resolve()
                )
            except OSError:
                same_folder = str(p_dir).lower() == str(viewer.current_file_path.parent).lower()
            if same_folder and orig_detail.get("folder_id") is not None:
                folder_id = int(orig_detail["folder_id"])
            else:
                folder_id = viewer.catalog_repo.upsert_folder(
                    path=os.path.normpath(str(p_dir)),
                    name=p_dir.name or str(p_dir),
                    parent_id=None,
                    mtime=int(p_dir.stat().st_mtime) if p_dir.exists() else 0,
                )
            date_taken = orig_detail.get("date_taken")
            # New file has rendered raster pixels upright and normalized EXIF orientation=1
            orientation = 1
            m_rows = viewer.catalog_repo.bulk_upsert_media([{
                "folder_id": folder_id,
                "filename": candidate.name,
                "file_size": candidate.stat().st_size,
                "mtime": int(candidate.stat().st_mtime),
                "width": final_rendered.shape[1],
                "height": final_rendered.shape[0],
                "is_video": False,
                "orientation": orientation,
                "date_taken": date_taken,
            }])
            new_mid = m_rows[0] if m_rows else None

            if new_mid is not None and getattr(viewer, "_current_people_regions", None):
                # Remap and copy surviving face regions to new copy
                mw = float(viewer.master_np_rgb.shape[1])
                mh = float(viewer.master_np_rgb.shape[0])
                crop_box = viewer.current_recipe.crop_rect
                cl, ct = (float(crop_box[0]), float(crop_box[1])) if crop_box else (0.0, 0.0)
                cw = float(final_rendered.shape[1])
                ch = float(final_rendered.shape[0])
                surviving_copy_faces = []
                for reg in viewer._current_people_regions:
                    rx = float(reg.get("rect_x") or 0.0)
                    ry = float(reg.get("rect_y") or 0.0)
                    rw = float(reg.get("rect_w") or 0.0)
                    rh = float(reg.get("rect_h") or 0.0)
                    pid = reg.get("person_id")
                    if rw <= 0.0 or rh <= 0.0 or pid is None:
                        continue
                    fx, fy = rx * mw, ry * mh
                    fw, fh = rw * mw, rh * mh
                    orig_area = fw * fh
                    sx, sy = fx - cl, fy - ct
                    ix1, iy1 = max(0.0, sx), max(0.0, sy)
                    ix2, iy2 = min(cw, sx + fw), min(ch, sy + fh)
                    if ix2 <= ix1 or iy2 <= iy1:
                        continue
                    vis_area = (ix2 - ix1) * (iy2 - iy1)
                    if orig_area > 0 and (vis_area / orig_area) >= 0.25:
                        new_rx = max(0.0, min(1.0, ix1 / cw))
                        new_ry = max(0.0, min(1.0, iy1 / ch))
                        new_rw = max(0.0, min(1.0 - new_rx, (ix2 - ix1) / cw))
                        new_rh = max(0.0, min(1.0 - new_ry, (iy2 - iy1) / ch))
                        try:
                            viewer.catalog_repo.assign_person(new_mid, pid, rect=(new_rx, new_ry, new_rw, new_rh))
                            copy_reg = dict(reg)
                            copy_reg["rect_x"] = new_rx
                            copy_reg["rect_y"] = new_ry
                            copy_reg["rect_w"] = new_rw
                            copy_reg["rect_h"] = new_rh
                            surviving_copy_faces.append(copy_reg)
                        except Exception:
                            pass
                if switch_view:
                    viewer._current_people_regions = surviving_copy_faces
        except Exception as e:
            logger.debug("Synchronous upsert for copy failed: %s", e)

    # Insert new copy into navigation sequence immediately
    if new_mid is not None:
        if hasattr(viewer, "media_ids") and viewer.media_ids:
            if mid in viewer.media_ids:
                idx = viewer.media_ids.index(mid)
                if new_mid not in viewer.media_ids:
                    viewer.media_ids.insert(idx + 1, new_mid)
            else:
                if new_mid not in viewer.media_ids:
                    viewer.media_ids.append(new_mid)

    if switch_view:
        # Switch viewer to immediately display the newly saved copy
        viewer._stop_animated_image()
        viewer.current_file_path = candidate
        viewer.current_orientation = 1
        if new_mid is not None:
            viewer.current_media_id = new_mid
            if hasattr(viewer, "media_ids") and new_mid in viewer.media_ids:
                viewer.current_index = viewer.media_ids.index(new_mid)
        viewer.master_alpha = final_alpha if cand_sfx in ALPHA_SAVE_DOT_EXT_SET else None
        viewer.master_np_rgb = (
            final_rendered
            if viewer.master_alpha is not None
            else np.ascontiguousarray(np.array(save_img.convert("RGB"), dtype=np.uint8))
        )
        viewer.master_pil_image = Image.fromarray(viewer.master_np_rgb)
        viewer.current_recipe = PhotoAdjustmentRecipe()
        viewer.undo_stack.clear()
        viewer._markup_elements = []
        viewer._active_movable_element = None
        viewer._pending_markup_element = None
        viewer._session_markup_command_count = 0
        viewer._markup_session_base_master = viewer.master_np_rgb.copy()
        if getattr(viewer, "is_markup_mode", False):
            viewer.set_markup_mode(False)
        viewer._update_display_proxy()
        viewer._original_pixmap = None
        viewer._render_current_recipe()
        viewer._purge_all_transient_scene_items()
        viewer.update_revert_state()
        viewer._show_status(f"Saved copy and switched to {candidate.name}", 3500)
    else:
        # User chose not to switch: leave viewer and recipe on original image
        viewer._show_status(f"Saved copy as {candidate.name}", 3500)

    viewer.pixel_edit_saved_as_copy.emit(mid, str(candidate))
    return str(candidate)


def discard_unsaved_edits(viewer: Any) -> None:
    """Clears uncommitted recipe, markup, and undo state and restores pre-session pixels."""
    viewer.undo_stack.clear()
    viewer.current_recipe = PhotoAdjustmentRecipe()
    viewer._markup_elements = []
    viewer._active_movable_element = None
    viewer._session_markup_command_count = 0
    start_master = getattr(viewer, "_markup_session_start_master", None)
    if start_master is not None and viewer.master_np_rgb is not None:
        viewer.master_np_rgb = start_master.copy()
        viewer._update_display_proxy()
    viewer._cleanup_markup_temp_items()
    viewer._purge_all_transient_scene_items()
    viewer._render_current_recipe()
    viewer.update_revert_state()


def prompt_save_changes_if_needed(viewer: Any, action_name: str = "navigate") -> bool:
    """
    Smart Unsaved-Edits Guard:
    If there are uncommitted recipe/markup adjustments, checks user preference in Options or prompts:
    - [Save (Enter)]
    - [Save as Copy]
    - [Don't Save] (discards edits and proceeds)
    - [Keep Editing (Esc)] (cancels closing/navigation and preserves edits)
    Includes 'Remember my choice' checkbox linked to Options > Edit preferences.
    Returns True if okay to proceed with navigation/closing, False if cancelled.
    """
    if not viewer.has_unsaved_adjustments():
        return True

    from src.ui.dialogs import UnsavedChangesDialog

    settings = QSettings("PhotoGallery64", "PhotoGallery64")
    action_pref = str(settings.value("unsaved_edits_action", "prompt")).lower()

    if action_pref == "overwrite":
        res = viewer.save_current_image_with_backup()
        return res is not None
    elif action_pref == "copy":
        res = viewer.save_as_copy()
        return res is not None
    elif action_pref == "discard":
        viewer._discard_unsaved_edits()
        return True

    filename = viewer.current_file_path.name if viewer.current_file_path else "this photo"
    is_dark = bool(getattr(viewer, "_is_dark", False))
    dlg = UnsavedChangesDialog(
        filename=filename,
        action_name=action_name,
        is_dark=is_dark,
        parent=viewer,
    )
    dlg.exec()

    choice = dlg.choice
    remember = dlg.remember_choice

    if choice == "save":
        if remember:
            settings.setValue("unsaved_edits_action", "overwrite")
        res = viewer.save_current_image_with_backup()
        return res is not None
    elif choice == "copy":
        if remember:
            settings.setValue("unsaved_edits_action", "copy")
        res = viewer.save_as_copy()
        return res is not None
    elif choice == "discard":
        viewer._discard_unsaved_edits()
        return True
    else:
        return False


def update_revert_state(viewer: Any) -> None:
    """Updates enabled state of the Revert button based on disk backup or in-memory changes."""
    has_backup = False
    if viewer.current_file_path is not None:
        bpath = viewer.current_file_path.parent / ".OriginalFiles" / viewer.current_file_path.name
        if bpath.exists():
            has_backup = True
    try:
        idx = viewer.undo_stack.index() if hasattr(viewer, "undo_stack") and viewer.undo_stack is not None else 0
        can_undo = idx > 0
        top_is_revert = can_undo and isinstance(
            viewer.undo_stack.command(idx - 1), RevertToOriginalUndoCommand
        )
    except RuntimeError:
        can_undo = False
        top_is_revert = False
    has_recipe_edits = (
        viewer.current_recipe is not None and not viewer.current_recipe.is_default()
    ) or (can_undo and not top_is_revert)
    can_revert = has_backup or has_recipe_edits
    if hasattr(viewer, "btn_revert"):
        viewer.btn_revert.setEnabled(can_revert)
    try:
        mw = getattr(viewer, "main_window", None) or viewer.window()
        if hasattr(mw, "_update_revert_button_state"):
            mw._update_revert_button_state()
    except RuntimeError:
        pass


def execute_revert_to_original(
    viewer: SingleMediaViewer,
    backup_path: Path | None = None,
    original_file_bytes: bytes | None = None,
) -> bool:
    """Performs the actual revert to original (called by RevertToOriginalUndoCommand.redo())."""
    bpath = backup_path
    has_backup = bpath is not None and (bpath.exists() or original_file_bytes is not None)
    target_fpath = bpath if (bpath is not None and bpath.exists()) else viewer.current_file_path
    fallback_orient = 1 if has_backup else int(getattr(viewer, "current_orientation", 1) or 1)
    disk_orient = fallback_orient
    restored_dims: tuple[int, int] | None = None
    if target_fpath is not None and target_fpath.exists():
        try:
            with Image.open(target_fpath) as f_img:
                exif_val = f_img.getexif().get(0x0112)
                disk_orient = int(exif_val) if exif_val is not None else fallback_orient
                restored_dims = (int(f_img.width), int(f_img.height))
        except Exception:
            pass

    if has_backup and viewer.current_file_path is not None:
        if original_file_bytes is not None:
            viewer.current_file_path.write_bytes(original_file_bytes)
        elif bpath is not None and bpath.exists():
            shutil.copy2(bpath, viewer.current_file_path)
        if bpath is not None and bpath.exists():
            try:
                bpath.unlink()
            except OSError:
                pass
        try:
            with Image.open(viewer.current_file_path) as f_img:
                exif_val = f_img.getexif().get(0x0112)
                disk_orient = int(exif_val) if exif_val is not None else fallback_orient
                restored_dims = (int(f_img.width), int(f_img.height))
        except Exception:
            pass
        if hasattr(viewer, "catalog_repo") and viewer.catalog_repo and viewer.current_media_id is not None:
            try:
                st = viewer.current_file_path.stat()
                viewer.catalog_repo.update_media_metadata(
                    int(viewer.current_media_id),
                    orientation=disk_orient,
                    width=restored_dims[0] if restored_dims else None,
                    height=restored_dims[1] if restored_dims else None,
                    mtime=int(st.st_mtime),
                    size=int(st.st_size),
                )
            except Exception:
                pass
        viewer._preserve_undo_on_load = True
        try:
            viewer.load_media(
                viewer.current_media_id, viewer.current_file_path, is_video=False, orientation=disk_orient
            )
        finally:
            viewer._preserve_undo_on_load = False
    elif viewer.current_file_path is not None and viewer.current_file_path.exists():
        if hasattr(viewer, "catalog_repo") and viewer.catalog_repo and viewer.current_media_id is not None:
            try:
                st = viewer.current_file_path.stat()
                viewer.catalog_repo.update_media_metadata(
                    int(viewer.current_media_id),
                    orientation=disk_orient,
                    width=restored_dims[0] if restored_dims else None,
                    height=restored_dims[1] if restored_dims else None,
                    mtime=int(st.st_mtime),
                    size=int(st.st_size),
                )
            except Exception:
                pass
        viewer._preserve_undo_on_load = True
        try:
            viewer.load_media(
                viewer.current_media_id, viewer.current_file_path, is_video=False, orientation=disk_orient
            )
        finally:
            viewer._preserve_undo_on_load = False
    else:
        start_master = getattr(viewer, "_markup_session_start_master", None)
        if start_master is not None:
            viewer.master_np_rgb = start_master.copy()
            viewer._update_display_proxy()
        viewer.current_recipe = PhotoAdjustmentRecipe()
        viewer._render_current_recipe()
        viewer.recipe_changed.emit(viewer.current_recipe)

    viewer._purge_all_transient_scene_items()
    viewer.set_zoom_mode("fit")
    viewer.update_revert_state()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_reverted.emit(int(viewer.current_media_id))
    return True


def revert_to_original(viewer: Any, backup_path: str | Path | None = None) -> bool:
    """
    Restores the unedited photo and pushes the operation onto the Undo/Redo stack:
    1. If a disk backup in '.OriginalFiles' exists, restores the original file (undoable via Ctrl+Z).
    2. If uncommitted in-memory pixel edits or adjustments exist, reloads the pristine photo from disk.
    """
    if viewer.current_file_path is None and not hasattr(viewer, "_markup_session_start_master"):
        return False

    if getattr(viewer, "is_markup_mode", False):
        viewer._cancel_inline_text()
        viewer.set_markup_mode(False)

    if backup_path is None and viewer.current_file_path is not None:
        bpath = viewer.current_file_path.parent / ".OriginalFiles" / viewer.current_file_path.name
    elif backup_path is not None:
        bpath = Path(backup_path)
    else:
        bpath = None

    has_backup = bpath is not None and bpath.exists()
    idx = viewer.undo_stack.index() if hasattr(viewer, "undo_stack") and viewer.undo_stack is not None else 0
    top_is_revert = idx > 0 and isinstance(
        viewer.undo_stack.command(idx - 1), RevertToOriginalUndoCommand
    )
    has_recipe = viewer.current_recipe is not None and not viewer.current_recipe.is_default()
    if top_is_revert and not has_backup and not has_recipe:
        return False

    before_rgb = viewer.master_np_rgb.copy() if viewer.master_np_rgb is not None else None
    before_alpha = viewer.master_alpha.copy() if viewer.master_alpha is not None else None
    before_recipe = (
        viewer.current_recipe.copy() if viewer.current_recipe is not None else PhotoAdjustmentRecipe()
    )
    before_orient = int(getattr(viewer, "current_orientation", 1) or 1)
    before_crop_committed = bool(getattr(viewer, "_crop_committed", False))

    edited_bytes: bytes | None = None
    original_bytes: bytes | None = None
    if has_backup and viewer.current_file_path is not None and viewer.current_file_path.exists():
        try:
            edited_bytes = viewer.current_file_path.read_bytes()
            original_bytes = bpath.read_bytes()
        except OSError:
            edited_bytes = None
            original_bytes = None

    cmd = RevertToOriginalUndoCommand(
        viewer,
        before_rgb=before_rgb,
        before_alpha=before_alpha,
        before_recipe=before_recipe,
        before_orientation=before_orient,
        before_crop_committed=before_crop_committed,
        backup_path=bpath if has_backup else None,
        edited_file_bytes=edited_bytes,
        original_file_bytes=original_bytes,
    )
    viewer.undo_stack.push(cmd)
    viewer._prefetch_cache.invalidate(viewer.current_file_path)
    return True
