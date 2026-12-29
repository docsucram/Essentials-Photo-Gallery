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

from src.core.originals_vault import (
    ORIGINALS_STORAGE_MODE_KEY,
    STORAGE_MODE_CENTRAL,
    delete_original_backup,
    normalize_storage_mode,
    resolve_db_dir_from_repo,
    resolve_original_backup_path,
    stash_original_before_edit,
)
from src.imaging.image_loader import (
    ALPHA_SAVE_DOT_EXT_SET,
    RAW_DOT_EXT_SET,
    build_save_pil_image,
    decode_pil_to_srgb_and_alpha,
    transform_alpha_for_recipe,
)
from src.imaging.opencv_engine import (
    PhotoAdjustmentRecipe,
    render_adjusted_image,
)
from src.imaging.recipe_persistence import (
    compute_file_sig,
    deserialize_recipe_envelope,
    file_sig_matches,
    is_recipe_default,
    serialize_recipe_envelope,
)
from src.utils.export_metadata import (
    EXPORT_META_FILE_ONLY,
    _read_existing_xmp_bytes,
    build_sanitized_export_exif,
    embed_export_xmp,
    update_xmp_regions_only,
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
        stored_backup_path: str | None = None,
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
        self.stored_backup_path = stored_backup_path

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
                v.pixel_edit_saved.emit(
                    int(v.current_media_id),
                    self.stored_backup_path or str(self.backup_path),
                )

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
    baseline = getattr(viewer, "_hydrated_recipe_baseline", None)
    if getattr(viewer, "_recipe_hydrated", False) and baseline is not None:
        recipe_dirty = viewer.current_recipe is not None and viewer.current_recipe != baseline
    else:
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


def _get_viewer_storage_mode() -> str:
    try:
        raw = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
            ORIGINALS_STORAGE_MODE_KEY, STORAGE_MODE_CENTRAL
        )
        return normalize_storage_mode(str(raw) if raw is not None else STORAGE_MODE_CENTRAL)
    except Exception:
        return STORAGE_MODE_CENTRAL


def _get_viewer_stored_backup_ref(viewer: Any) -> str | None:
    repo = getattr(viewer, "catalog_repo", None)
    mid = getattr(viewer, "current_media_id", None)
    if repo is not None and mid is not None:
        try:
            detail = repo.get_media_detail(int(mid))
            if detail and detail.get("original_backup_path"):
                return str(detail["original_backup_path"])
        except Exception:
            pass
    return None


def _resolve_viewer_backup(
    viewer: Any, explicit_backup_path: str | Path | None = None
) -> tuple[Path | None, str | None]:
    repo = getattr(viewer, "catalog_repo", None)
    db_dir = resolve_db_dir_from_repo(repo)
    media_str = str(viewer.current_file_path) if viewer.current_file_path is not None else None
    if explicit_backup_path is not None:
        raw = str(explicit_backup_path)
        resolved = resolve_original_backup_path(raw, media_path=media_str, db_dir=db_dir)
        return (resolved if resolved is not None else Path(raw)), raw
    stored_ref = _get_viewer_stored_backup_ref(viewer)
    resolved = resolve_original_backup_path(stored_ref, media_path=media_str, db_dir=db_dir)
    return resolved, stored_ref


def _snapshot_orig_face_rects(repo: Any, media_id: int) -> list[dict[str, Any]]:
    """Snapshot current normalized face rects for `media_id` prior to crop projection."""
    try:
        rows = repo.engine.catalog_conn().execute(
            "SELECT id, rect_x, rect_y, rect_w, rect_h FROM media_people WHERE media_id = ?;",
            (int(media_id),),
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "rect_x": float(r["rect_x"]),
                "rect_y": float(r["rect_y"]),
                "rect_w": float(r["rect_w"]),
                "rect_h": float(r["rect_h"]),
            }
            for r in rows
            if r["rect_x"] is not None
        ]
    except Exception:
        return []


def _restore_orig_face_rects(repo: Any, media_id: int, orig_rects: list[dict[str, Any]]) -> None:
    """Restore original pre-crop face rects before re-projecting a new crop_rect."""
    if not orig_rects:
        return
    try:
        with repo.engine.write_lock:
            conn = repo.engine.catalog_conn()
            for r in orig_rects:
                conn.execute(
                    "UPDATE media_people SET rect_x = ?, rect_y = ?, rect_w = ?, rect_h = ? "
                    "WHERE id = ? AND media_id = ?;",
                    (
                        float(r["rect_x"]),
                        float(r["rect_y"]),
                        float(r["rect_w"]),
                        float(r["rect_h"]),
                        int(r["id"]),
                        int(media_id),
                    ),
                )
            conn.commit()
    except Exception:
        pass


def hydrate_saved_recipe_if_needed(viewer: Any) -> bool:
    """
    Lazily loads the untouched vault original and restores the saved PhotoAdjustmentRecipe
    when entering an edit or compare mode. Keeps normal browsing (load_media) fast.
    """
    if (
        getattr(viewer, "_recipe_hydrated", False)
        or not getattr(viewer, "_saved_recipe_available", False)
        or getattr(viewer, "current_is_video", False)
        or viewer.current_file_path is None
        or viewer.current_media_id is None
        or getattr(viewer, "catalog_repo", None) is None
    ):
        return False

    repo = viewer.catalog_repo
    mid = int(viewer.current_media_id)
    try:
        raw_json, saved_sig = repo.get_media_recipe(mid)
    except Exception:
        return False
    if not raw_json:
        viewer._saved_recipe_available = False
        return False

    bpath, _stored_ref = _resolve_viewer_backup(viewer)
    if bpath is None or not bpath.is_file():
        return False
    try:
        from src.utils.paths import is_cloud_only_file

        if is_cloud_only_file(bpath):
            return False
    except Exception:
        pass

    if not file_sig_matches(viewer.current_file_path, saved_sig):
        return False

    recipe, meta = deserialize_recipe_envelope(raw_json)
    if recipe is None:
        return False

    try:
        with Image.open(bpath) as orig_im:
            orig_rgb, orig_alpha = decode_pil_to_srgb_and_alpha(orig_im)
    except Exception:
        return False

    viewer.master_np_rgb = orig_rgb
    viewer.master_alpha = orig_alpha
    viewer.master_pil_image = Image.fromarray(orig_rgb)
    try:
        from PySide6.QtGui import QImage, QPixmap

        h, w = orig_rgb.shape[:2]
        qimg = QImage(orig_rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        viewer._original_pixmap = QPixmap.fromImage(qimg)
    except Exception:
        viewer._original_pixmap = None

    viewer._update_display_proxy()
    viewer.current_recipe = recipe
    viewer._hydrated_recipe_baseline = recipe.copy()
    viewer._recipe_hydrated = True
    viewer._is_dirty = False
    viewer._saved_recipe_orig_face_rects = meta.get("orig_face_rects")
    viewer._render_current_recipe()
    viewer.recipe_changed.emit(viewer.current_recipe)
    viewer.update_revert_state()
    if hasattr(viewer, "_show_status"):
        hint = (
            "Saved LUT file missing; reset Look to None"
            if meta.get("missing_lut")
            else "Restored saved sliders from original"
        )
        viewer._show_status(hint, 3500)
    return True


def load_saved_recipe_for_copy(
    repo: Any, media_id: int | None, file_path: str | Path | None
) -> PhotoAdjustmentRecipe | None:
    """Load a persisted PhotoAdjustmentRecipe for Copy Edits if its file signature still matches."""
    if repo is None or media_id is None or file_path is None:
        return None
    try:
        raw_json, saved_sig = repo.get_media_recipe(int(media_id))
    except Exception:
        return None
    if not raw_json or not file_sig_matches(file_path, saved_sig):
        return None
    recipe, _meta = deserialize_recipe_envelope(raw_json)
    return recipe


def resolve_copy_edit_recipe(main_win: Any) -> PhotoAdjustmentRecipe | None:
    """Resolve the active or persisted PhotoAdjustmentRecipe for Copy Edits (Ctrl+Shift+C)."""
    if main_win.central_stack.currentWidget() == main_win.media_viewer:
        rec = getattr(main_win.media_viewer, "current_recipe", None)
        if rec is None or rec.is_default():
            return (
                load_saved_recipe_for_copy(
                    main_win.catalog_repo,
                    getattr(main_win.media_viewer, "current_media_id", None),
                    getattr(main_win.media_viewer, "current_file_path", None),
                )
                or rec
            )
        return rec
    sel = main_win.grid_view.selected_media_ids() or list(main_win._selected_ids)
    if len(sel) == 1:
        det = main_win.catalog_repo.get_media_detail(sel[0])
        fpath = Path(det["folder_path"]) / det["filename"] if det else None
        return load_saved_recipe_for_copy(main_win.catalog_repo, sel[0], fpath)
    return None


WARN_HDR_FLATTEN_KEY = "ui/warn_hdr_flatten"


def confirm_ultra_hdr_flatten(
    parent: Any,
    count: int = 1,
    *,
    theme_name: str | None = None,
) -> bool:
    """Confirm before saving pixel edits that flatten Ultra HDR gain-map JPEGs to SDR.

    Returns True immediately if `ui/warn_hdr_flatten` is False in QSettings.
    """
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    if not settings.value(WARN_HDR_FLATTEN_KEY, True, type=bool):
        return True

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
    )
    from src.ui.theme_tokens import get_theme_tokens

    is_dark = bool(getattr(parent, "_is_dark", False)) if parent is not None else False
    t_name = theme_name or (getattr(parent, "_theme_name", None) if parent is not None else None)
    tok = get_theme_tokens(t_name, is_dark=is_dark)

    dlg = QDialog(parent)
    dlg.setObjectName("UltraHdrFlattenDialog")
    dlg.setWindowTitle("Ultra HDR — Save as SDR")
    dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
    dlg.setMinimumWidth(440)
    dlg.setMaximumWidth(520)
    dlg.setStyleSheet(
        f"QDialog#UltraHdrFlattenDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
    )

    vbox = QVBoxLayout(dlg)
    vbox.setContentsMargins(20, 18, 20, 16)
    vbox.setSpacing(12)

    title = QLabel(
        "Flatten Ultra HDR photo to SDR?" if count <= 1 else f"Flatten {count} Ultra HDR photos to SDR?",
        dlg,
    )
    title.setWordWrap(True)
    title.setStyleSheet(
        f"font-size: 11pt; font-weight: 600; color: {tok.text_primary}; background: transparent;"
    )
    vbox.addWidget(title)

    msg = (
        "This photo contains an Ultra HDR gain map. Saving pixel edits will flatten the edited "
        "file to standard SDR (your untouched Ultra HDR original remains safely backed up in "
        "Original Images)."
        if count <= 1
        else f"{count} selected photos contain an Ultra HDR gain map. Saving pixel edits will flatten "
        "the edited files to standard SDR (your untouched Ultra HDR originals remain safely backed "
        "up in Original Images)."
    )
    lbl_msg = QLabel(msg, dlg)
    lbl_msg.setWordWrap(True)
    lbl_msg.setStyleSheet(
        f"font-size: 9pt; color: {tok.text_secondary}; background: transparent;"
    )
    vbox.addWidget(lbl_msg)

    chk = QCheckBox("Don't warn me again", dlg)
    chk.setStyleSheet(f"font-size: 8.5pt; color: {tok.text_secondary}; background: transparent;")
    vbox.addWidget(chk)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    btn_row.addStretch(1)

    btn_cancel = QPushButton("Cancel", dlg)
    btn_cancel.setObjectName("btnHdrCancel")
    btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_cancel.setStyleSheet(
        f"QPushButton {{ background-color: {tok.bg_card}; color: {tok.text_primary}; "
        f"border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 6px 14px; font-size: 9pt; }}"
    )
    btn_cancel.clicked.connect(dlg.reject)
    btn_row.addWidget(btn_cancel)

    btn_ok = QPushButton("Save as SDR", dlg)
    btn_ok.setObjectName("btnHdrSaveSdr")
    btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_ok.setDefault(True)
    btn_ok.setAutoDefault(True)
    btn_ok.setStyleSheet(
        f"QPushButton {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
        f"border: 1px solid {tok.accent}; border-radius: 4px; padding: 6px 16px; "
        f"font-size: 9pt; font-weight: 600; }}"
    )
    btn_ok.clicked.connect(dlg.accept)
    btn_row.addWidget(btn_ok)
    vbox.addLayout(btn_row)

    try:
        from src.ui.win32_frame import apply_windows_dark_titlebar
        apply_windows_dark_titlebar(dlg, bool(tok.is_dark))
    except Exception:
        pass

    accepted = dlg.exec() == QDialog.DialogCode.Accepted
    if accepted and chk.isChecked():
        settings.setValue(WARN_HDR_FLATTEN_KEY, False)
    return accepted


def save_current_image_with_backup(viewer: Any) -> str | None:
    """
    Stashes the pristine original file into the centralized Original Images vault
    (or per-folder '.OriginalFiles' if opted in) before saving the rendered recipe image.
    Returns the stored backup reference ('vault:...' or path).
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

    # Never overwrite proprietary Camera RAW or read-only JPEG XR files in-place; route safely to Save as Copy (.jpg)
    from src.imaging.image_loader import JXR_DOT_EXT_SET

    if viewer.current_file_path.suffix.lower() in (RAW_DOT_EXT_SET | JXR_DOT_EXT_SET):
        return viewer.save_as_copy()

    was_ultra_hdr = bool(getattr(viewer, "is_ultra_hdr", False))
    if not was_ultra_hdr and viewer.current_file_path.suffix.lower() in (".jpg", ".jpeg", ".jfif"):
        try:
            from src.imaging.hdr_detector import is_ultra_hdr_jpeg
            was_ultra_hdr = is_ultra_hdr_jpeg(viewer.current_file_path)
        except Exception:
            was_ultra_hdr = False
    already_confirmed = bool(getattr(viewer, "_hdr_flatten_already_confirmed", False))
    if was_ultra_hdr and not already_confirmed:
        if not confirm_ultra_hdr_flatten(
            viewer, count=1, theme_name=getattr(viewer, "_theme_name", None)
        ):
            return None

    viewer.ensure_master_rendered()
    viewer._stop_animated_image()
    db_dir = resolve_db_dir_from_repo(getattr(viewer, "catalog_repo", None))
    existing_ref = _get_viewer_stored_backup_ref(viewer)
    stored_ref = stash_original_before_edit(
        viewer.current_file_path,
        media_id=int(viewer.current_media_id),
        existing_backup_path=existing_ref,
        storage_mode=_get_viewer_storage_mode(),
        db_dir=db_dir,
    )
    backup_path = (
        resolve_original_backup_path(
            stored_ref, media_path=str(viewer.current_file_path), db_dir=db_dir
        )
        or viewer.current_file_path
    )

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
    if target_sfx in (".jpg", ".jpeg", ".jfif"):
        save_kwargs["quality"] = 95
    elif target_sfx in (".webp", ".jxl", ".avif", ".heic", ".heif"):
        save_kwargs["quality"] = 90
    exif_src_path = backup_path if backup_path.exists() else viewer.current_file_path
    orig_detail_for_save: dict[str, Any] = {}
    if hasattr(viewer, "catalog_repo") and viewer.catalog_repo and viewer.current_media_id is not None:
        try:
            orig_detail_for_save = viewer.catalog_repo.get_media_detail(int(viewer.current_media_id)) or {}
        except Exception:
            orig_detail_for_save = {}
    if target_sfx not in (".png", ".tif", ".tiff"):
        sanitized_exif = build_sanitized_export_exif(
            exif_src_path,
            save_img.size,
            EXPORT_META_FILE_ONLY,
            catalog_detail=orig_detail_for_save,
        )
        if sanitized_exif:
            save_kwargs["exif"] = sanitized_exif
    save_img.save(viewer.current_file_path, **save_kwargs)
    viewer.current_orientation = 1

    if norm_crop is not None and viewer.current_media_id is not None:
        if hasattr(viewer, "catalog_repo") and viewer.catalog_repo:
            try:
                existing_orig = getattr(viewer, "_saved_recipe_orig_face_rects", None)
                if existing_orig is not None:
                    _restore_orig_face_rects(
                        viewer.catalog_repo, int(viewer.current_media_id), existing_orig
                    )
                else:
                    viewer._saved_recipe_orig_face_rects = _snapshot_orig_face_rects(
                        viewer.catalog_repo, int(viewer.current_media_id)
                    )
                viewer.catalog_repo.transform_face_regions_for_crop(
                    int(viewer.current_media_id), *norm_crop
                )
            except Exception:
                pass

    # Preserve existing XMP losslessly on JPEG/PNG/WebP (updating/stripping only regions if cropped)
    if target_sfx in (".jpg", ".jpeg", ".jfif", ".png", ".webp"):
        try:
            existing_xmp = _read_existing_xmp_bytes(exif_src_path)
            if existing_xmp:
                if was_ultra_hdr:
                    from src.imaging.hdr_detector import strip_hdr_gain_map_xmp_bytes
                    existing_xmp = strip_hdr_gain_map_xmp_bytes(existing_xmp)
                if norm_crop is not None:
                    updated_people: list[dict[str, Any]] | None = None
                    if hasattr(viewer, "catalog_repo") and viewer.catalog_repo and viewer.current_media_id is not None:
                        updated_detail = viewer.catalog_repo.get_media_detail(int(viewer.current_media_id)) or {}
                        updated_people = updated_detail.get("people") or []
                    patched_xmp = update_xmp_regions_only(existing_xmp, updated_people, save_img.size)
                    embed_export_xmp(
                        viewer.current_file_path,
                        out_size=save_img.size,
                        metadata_mode=EXPORT_META_FILE_ONLY,
                        existing_xmp_override=patched_xmp,
                    )
                else:
                    embed_export_xmp(
                        viewer.current_file_path,
                        out_size=save_img.size,
                        metadata_mode=EXPORT_META_FILE_ONLY,
                        existing_xmp_override=existing_xmp,
                    )
        except Exception:
            pass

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

    is_destructive = bool(getattr(viewer, "_has_destructive_pixel_edits", False)) or bool(
        getattr(viewer.current_recipe, "straighten_ai_fill", False)
    )
    saved_recipe_copy = viewer.current_recipe.copy()
    is_parametric = (
        (not is_destructive)
        and (not is_recipe_default(saved_recipe_copy))
        and (backup_path is not None and backup_path.exists())
    )

    viewer.undo_stack.clear()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(int(viewer.current_media_id), stored_ref)
    viewer._prefetch_cache.invalidate(viewer.current_file_path)

    if is_parametric:
        if viewer.current_media_id is not None and hasattr(viewer, "catalog_repo") and viewer.catalog_repo:
            try:
                mid = int(viewer.current_media_id)
                orig_rects = getattr(viewer, "_saved_recipe_orig_face_rects", None)
                if orig_rects is None:
                    orig_rects = _snapshot_orig_face_rects(viewer.catalog_repo, mid)
                r_json = serialize_recipe_envelope(
                    saved_recipe_copy, orig_face_rects=orig_rects or None
                )
                r_sig = compute_file_sig(viewer.current_file_path)
                viewer.catalog_repo.set_media_recipe(mid, r_json, r_sig)
                viewer._saved_recipe_available = True
                viewer._saved_recipe_orig_face_rects = orig_rects or None
            except Exception:
                pass
        viewer.current_recipe = saved_recipe_copy
        viewer._hydrated_recipe_baseline = saved_recipe_copy.copy()
        viewer._recipe_hydrated = True
        viewer._is_dirty = False
        viewer._has_destructive_pixel_edits = False
        viewer._render_current_recipe()
        viewer.recipe_changed.emit(viewer.current_recipe)
    else:
        if viewer.current_media_id is not None and hasattr(viewer, "catalog_repo") and viewer.catalog_repo:
            try:
                viewer.catalog_repo.set_media_recipe(int(viewer.current_media_id), None, None)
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
        viewer._recipe_hydrated = False
        viewer._hydrated_recipe_baseline = None
        viewer._saved_recipe_available = False
        viewer._saved_recipe_orig_face_rects = None
        viewer._is_dirty = False
        viewer._has_destructive_pixel_edits = False
        viewer._render_current_recipe()
        viewer.recipe_changed.emit(viewer.current_recipe)

    if was_ultra_hdr:
        viewer.is_ultra_hdr = False
        if getattr(viewer, "catalog_repo", None) is not None and viewer.current_media_id is not None:
            try:
                viewer.catalog_repo.set_media_hdr_flag(int(viewer.current_media_id), False)
            except Exception:
                pass
        try:
            from src.ui.media_viewer_theme import position_hdr_badge
            position_hdr_badge(viewer)
        except Exception:
            pass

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

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    loc_mode = str(settings.value("save_copy_location", "original"))
    custom_folder = str(settings.value("save_copy_custom_folder", "") or "").strip()
    naming_pattern = str(settings.value("save_copy_naming_pattern", "{stem}_edited"))
    switch_view = settings.value("save_copy_switch_view", True, type=bool)

    from src.imaging.image_loader import JXR_DOT_EXT_SET

    stem = viewer.current_file_path.stem
    orig_suffix = viewer.current_file_path.suffix
    is_raw_source = orig_suffix.lower() in RAW_DOT_EXT_SET
    is_readonly_source = is_raw_source or (orig_suffix.lower() in JXR_DOT_EXT_SET)
    if viewer.master_alpha is not None and orig_suffix.lower() not in ALPHA_SAVE_DOT_EXT_SET:
        suffix = ".png"
    elif is_readonly_source:
        suffix = ".jpg"
    else:
        suffix = orig_suffix

    if "{stem}" in naming_pattern:
        base_pattern = naming_pattern.replace("{stem}", stem)
    else:
        base_pattern = f"{stem}_edited"

    if forced_target == "choose" or (forced_target is None and loc_mode in ("ask", "prompt")):
        initial_path = str(viewer.current_file_path.parent / f"{base_pattern}{suffix}")
        if is_readonly_source:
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
        if not candidate.suffix or candidate.suffix.lower() in (RAW_DOT_EXT_SET | JXR_DOT_EXT_SET):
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
    mid = int(viewer.current_media_id)
    orig_detail: dict[str, Any] = {}
    if getattr(viewer, "catalog_repo", None) is not None and mid:
        try:
            orig_detail = viewer.catalog_repo.get_media_detail(mid) or {}
        except Exception:
            orig_detail = {}

    cand_sfx = candidate.suffix.lower()
    save_img = build_save_pil_image(final_rendered, final_alpha, cand_sfx)
    save_kwargs: dict[str, Any] = {}
    if cand_sfx in (".jpg", ".jpeg", ".jfif"):
        save_kwargs["quality"] = 95
    elif cand_sfx in (".webp", ".jxl", ".avif", ".heic", ".heif"):
        save_kwargs["quality"] = 90
    if cand_sfx not in (".png", ".tif", ".tiff"):
        sanitized_exif = build_sanitized_export_exif(
            viewer.current_file_path,
            save_img.size,
            EXPORT_META_FILE_ONLY,
            catalog_detail=orig_detail,
        )
        if sanitized_exif:
            save_kwargs["exif"] = sanitized_exif
    save_img.save(candidate, **save_kwargs)

    # Preserve existing XMP (from original file or .xmp sidecar) into saved JPEG/PNG/WebP copy
    if cand_sfx in (".jpg", ".jpeg", ".jfif", ".png", ".webp"):
        try:
            embed_export_xmp(
                candidate,
                source_path=viewer.current_file_path,
                out_size=save_img.size,
                metadata_mode=EXPORT_META_FILE_ONLY,
            )
        except Exception:
            pass

    # Synchronously register folder & media in database so new_mid is valid immediately (0ms)
    new_mid: int | None = None
    if getattr(viewer, "catalog_repo", None) is not None:
        try:
            p_dir = candidate.parent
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
            upsert_row: dict[str, Any] = {
                "folder_id": folder_id,
                "filename": candidate.name,
                "file_size": candidate.stat().st_size,
                "mtime": int(candidate.stat().st_mtime),
                "width": final_rendered.shape[1],
                "height": final_rendered.shape[0],
                "is_video": False,
                "orientation": orientation,
                "date_taken": date_taken,
                "is_hdr": 0,
            }
            for field in (
                "camera_make",
                "camera_model",
                "lens_model",
                "exposure_time",
                "f_number",
                "focal_length",
                "focal_length_35mm",
                "iso",
                "lat",
                "lon",
                "location_name",
                "location_country",
                "location_state",
                "location_city",
                "author",
            ):
                if orig_detail.get(field) is not None:
                    upsert_row[field] = orig_detail[field]
            m_rows = viewer.catalog_repo.bulk_upsert_media([upsert_row])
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
        viewer._show_status(
            f"Saved copy and switched to {candidate.name}"
            + (" (SDR copy — original Ultra HDR untouched)" if getattr(viewer, "is_ultra_hdr", False) else ""),
            3500,
        )
    else:
        # User chose not to switch: leave viewer and recipe on original image
        viewer._show_status(
            f"Saved copy as {candidate.name}"
            + (" (SDR copy — original Ultra HDR untouched)" if getattr(viewer, "is_ultra_hdr", False) else ""),
            3500,
        )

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

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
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
    is_hdr = bool(getattr(viewer, "is_ultra_hdr", False))
    dlg = UnsavedChangesDialog(
        filename=filename,
        action_name=action_name,
        is_dark=is_dark,
        parent=viewer,
        is_ultra_hdr=is_hdr,
    )
    dlg.exec()

    choice = dlg.choice
    remember = dlg.remember_choice

    if choice == "save":
        if remember:
            settings.setValue("unsaved_edits_action", "overwrite")
        viewer._hdr_flatten_already_confirmed = True
        try:
            res = viewer.save_current_image_with_backup()
        finally:
            viewer._hdr_flatten_already_confirmed = False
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
    bpath, _stored_ref = _resolve_viewer_backup(viewer)
    has_backup = bpath is not None and bpath.exists()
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
    viewer.can_revert = bool(can_revert)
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
            delete_original_backup(
                str(bpath),
                media_path=str(viewer.current_file_path),
                db_dir=resolve_db_dir_from_repo(getattr(viewer, "catalog_repo", None)),
            )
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
                if hasattr(viewer.catalog_repo, "set_media_hdr_flag"):
                    from src.imaging.hdr_detector import is_ultra_hdr_jpeg
                    viewer.catalog_repo.set_media_hdr_flag(
                        int(viewer.current_media_id), is_ultra_hdr_jpeg(viewer.current_file_path)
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
                if hasattr(viewer.catalog_repo, "set_media_hdr_flag"):
                    from src.imaging.hdr_detector import is_ultra_hdr_jpeg
                    viewer.catalog_repo.set_media_hdr_flag(
                        int(viewer.current_media_id), is_ultra_hdr_jpeg(viewer.current_file_path)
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

    viewer._has_destructive_pixel_edits = False
    viewer._recipe_hydrated = False
    viewer._hydrated_recipe_baseline = None
    viewer._saved_recipe_available = False
    viewer._saved_recipe_orig_face_rects = None
    viewer._is_dirty = False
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

    bpath, stored_ref = _resolve_viewer_backup(viewer, backup_path)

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
        stored_backup_path=stored_ref if has_backup else None,
    )
    viewer.undo_stack.push(cmd)
    viewer._prefetch_cache.invalidate(viewer.current_file_path)
    return True


class RecipeUndoCommand(QUndoCommand):
    """A lightweight command storing before and after PhotoAdjustmentRecipe states."""

    def __init__(
        self,
        viewer: SingleMediaViewer,
        before_recipe: PhotoAdjustmentRecipe,
        after_recipe: PhotoAdjustmentRecipe,
        description: str,
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        self.before_recipe = before_recipe.copy()
        self.after_recipe = after_recipe.copy()
        self._first_redo = True

    def undo(self) -> None:
        was_crop = (self.after_recipe.crop_rect != self.before_recipe.crop_rect)
        self.viewer.current_recipe = self.before_recipe.copy()
        self.viewer._render_current_recipe()
        if was_crop:
            self.viewer.set_zoom_mode("fit")
        self.viewer.recipe_changed.emit(self.viewer.current_recipe)

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        was_crop = (self.after_recipe.crop_rect != self.before_recipe.crop_rect)
        self.viewer.current_recipe = self.after_recipe.copy()
        self.viewer._render_current_recipe()
        if was_crop:
            self.viewer.set_zoom_mode("fit")
        self.viewer.recipe_changed.emit(self.viewer.current_recipe)


class _AlphaCutoutUndoCommand(QUndoCommand):
    """Undo/Redo command for 1-click Background Removal (updates both master_np_rgb and master_alpha)."""

    def __init__(
        self,
        viewer: SingleMediaViewer,
        before_rgb: np.ndarray,
        before_alpha: np.ndarray | None,
        after_rgb: np.ndarray,
        after_alpha: np.ndarray | None,
        description: str = "Remove Background",
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        self.before_rgb = before_rgb.copy()
        self.before_alpha = before_alpha.copy() if before_alpha is not None else None
        self.after_rgb = after_rgb.copy()
        self.after_alpha = after_alpha.copy() if after_alpha is not None else None
        self._first_redo = True

    def undo(self) -> None:
        self._first_redo = False
        self.viewer.master_np_rgb = self.before_rgb.copy()
        self.viewer.master_alpha = self.before_alpha.copy() if self.before_alpha is not None else None
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        self.viewer.master_np_rgb = self.after_rgb.copy()
        self.viewer.master_alpha = self.after_alpha.copy() if self.after_alpha is not None else None
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()
