"""Folder drop & clipboard paste helpers extracted from PhotoGalleryMainWindow."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QMimeData, QUrl
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit

from src.ui.video_playback_helper import (
    release_window_media_handles,
    safe_filesystem_op_with_retry,
)


def handle_folder_dropped_on_folder(
    win: Any,
    source_folder_id: int,
    source_folder_path: str,
    target_folder_id: int,
    target_folder_path: str,
    is_copy: bool = False,
) -> bool:
    if not source_folder_path and source_folder_id:
        frow = win.catalog_repo.get_folder_by_id(source_folder_id)
        if frow:
            source_folder_path = str(frow["path"])
    if not target_folder_path and target_folder_id:
        trow = win.catalog_repo.get_folder_by_id(target_folder_id)
        if trow:
            target_folder_path = str(trow["path"])
    if not source_folder_path or not target_folder_path:
        return False

    src_dir = os.path.normpath(source_folder_path)
    dst_parent = os.path.normpath(target_folder_path)
    if not os.path.isdir(src_dir):
        return False
    if not os.path.exists(dst_parent):
        try:
            os.makedirs(dst_parent, exist_ok=True)
        except Exception:
            return False

    norm_src = os.path.normcase(src_dir)
    norm_dst_parent = os.path.normcase(dst_parent)
    if norm_dst_parent == norm_src or norm_dst_parent.startswith(norm_src + os.sep):
        return False

    base_name = os.path.basename(src_dir) or "folder"
    target_name = os.path.basename(dst_parent) or "folder"

    if not is_copy and os.path.normcase(os.path.dirname(src_dir)) == norm_dst_parent:
        return False

    dst_dir = os.path.join(dst_parent, base_name)
    counter = 1
    while os.path.exists(dst_dir):
        dst_dir = os.path.join(dst_parent, f"{base_name} ({counter})")
        counter += 1

    if is_copy:
        try:
            shutil.copytree(src_dir, dst_dir)
            st = os.stat(dst_dir)
            win.catalog_repo.upsert_folder(
                dst_dir,
                os.path.basename(dst_dir),
                target_folder_id if target_folder_id else None,
                int(st.st_mtime),
            )
        except Exception:
            return False
        win._media_meta_lookup.clear()
        if hasattr(win, "folder_watcher") and win.folder_watcher is not None:
            win.folder_watcher.update_watched_paths()
        win.refresh_navigation_and_autocomplete()
        win.rebuild_and_run_query()
        win.scan_folder(dst_dir, include_subfolders=True)
        win.statusBar().showMessage(f"Copied folder '{base_name}' to '{target_name}'.", 4000)
        return True

    if hasattr(win, "folder_watcher") and win.folder_watcher is not None:
        win.folder_watcher.release_watched_subtree(src_dir)
    release_window_media_handles(win, None)
    try:
        safe_filesystem_op_with_retry(lambda: shutil.move(src_dir, dst_dir))
    except Exception:
        if hasattr(win, "folder_watcher") and win.folder_watcher is not None:
            win.folder_watcher.update_watched_paths()
        return False

    if source_folder_id:
        win.catalog_repo.move_folder_tree(
            source_folder_id,
            target_folder_id if target_folder_id else None,
            dst_dir,
        )
    else:
        win.scan_folder(dst_dir, include_subfolders=True)

    win._media_meta_lookup.clear()
    if hasattr(win, "folder_watcher") and win.folder_watcher is not None:
        win.folder_watcher.update_watched_paths()
    win.refresh_navigation_and_autocomplete()
    win.rebuild_and_run_query()
    win.statusBar().showMessage(f"Moved folder '{base_name}' to '{target_name}'.", 4000)
    return True


def handle_files_dropped_on_folder(
    win: Any,
    target_folder_id: int,
    target_folder_path: str,
    file_paths: list[str],
    is_copy: bool = False,
    *,
    move_cmd_cls: Any = None,
) -> None:
    if not file_paths:
        return

    if not target_folder_path and target_folder_id:
        frow = win.catalog_repo.get_folder_by_id(target_folder_id)
        if frow:
            target_folder_path = str(frow["path"])
    if not target_folder_path:
        return

    dir_paths = [p for p in file_paths if os.path.isdir(p)]
    reg_file_paths = [p for p in file_paths if not os.path.isdir(p)]
    if dir_paths:
        folder_id_by_path = {
            os.path.normcase(os.path.normpath(str(f["path"]))): int(f["id"])
            for f in win.catalog_repo.get_folders()
        }
        for dpath in dir_paths:
            src_fid = folder_id_by_path.get(os.path.normcase(os.path.normpath(dpath)), 0)
            win._on_folder_dropped_on_folder(
                src_fid,
                dpath,
                target_folder_id,
                target_folder_path,
                is_copy=is_copy,
            )
    if not reg_file_paths:
        return
    file_paths = reg_file_paths

    target_dir = os.path.normpath(target_folder_path)
    if not os.path.exists(target_dir):
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception:
            pass

    target_folder_name = os.path.basename(target_dir) or "folder"

    if is_copy:
        copied_count = 0
        upsert_batch: list[dict[str, Any]] = []
        for fpath in file_paths:
            norm_fpath = os.path.normpath(fpath)
            if not os.path.exists(norm_fpath):
                continue
            src_fname = os.path.basename(norm_fpath)
            dst_fname = src_fname
            dst_path = os.path.join(target_dir, dst_fname)
            counter = 1
            stem, ext = os.path.splitext(src_fname)
            while os.path.exists(dst_path):
                dst_fname = f"{stem} ({counter}){ext}"
                dst_path = os.path.join(target_dir, dst_fname)
                counter += 1
            try:
                shutil.copy2(norm_fpath, dst_path)
                st = os.stat(dst_path)
                upsert_batch.append(
                    {
                        "folder_id": target_folder_id,
                        "filename": dst_fname,
                        "ext": ext.lower().lstrip("."),
                        "size": int(st.st_size),
                        "mtime": int(st.st_mtime),
                        "date_taken": None,
                    }
                )
                copied_count += 1
            except Exception:
                pass
        if copied_count > 0:
            if upsert_batch:
                try:
                    win.catalog_repo.bulk_upsert_media(upsert_batch)
                except Exception:
                    pass
            win._media_meta_lookup.clear()
            win.refresh_navigation_and_autocomplete()
            win.rebuild_and_run_query()
            win.scan_folder(target_dir, include_subfolders=False)
            item_word = "item" if copied_count == 1 else "items"
            win.statusBar().showMessage(
                f"Copied {copied_count} {item_word} to {target_folder_name}", 4000
            )
        return

    moves: list[dict[str, Any]] = []
    external_count = 0

    folder_lookup: dict[str, tuple[int, str]] = {}
    for f in win.catalog_repo.get_folders():
        fid = int(f["id"])
        f_raw = str(f["path"])
        norm_key = f_raw.replace("\\", "/").rstrip("/").lower()
        folder_lookup[norm_key] = (fid, f_raw)

    conn = win.catalog_repo.engine.catalog_conn()

    initial_mids: list[int] = []
    seen_initial_paths: set[str] = set()
    for fpath in file_paths:
        p = Path(fpath)
        seen_initial_paths.add(os.path.normcase(str(p)))
        parent_posix = p.parent.as_posix().rstrip("/").lower()
        folder_match = folder_lookup.get(parent_posix)
        if folder_match is not None:
            row_m = conn.execute(
                "SELECT id FROM media WHERE folder_id = ? AND filename = ? COLLATE NOCASE;",
                (folder_match[0], p.name),
            ).fetchone()
            if row_m is not None:
                initial_mids.append(int(row_m["id"]))
    if initial_mids:
        expanded_move_ids = win.expand_stack_targets_if_collapsed(initial_mids, action_label="move")
        if expanded_move_ids is None:
            return
        extra_ids = [m for m in expanded_move_ids if m not in set(initial_mids)]
        if extra_ids:
            file_paths = list(file_paths)
            for ex_mid in extra_ids:
                det = win.catalog_repo.get_media_detail(ex_mid)
                if det and det.get("folder_path") and det.get("filename"):
                    ex_p = os.path.normpath(os.path.join(str(det["folder_path"]), str(det["filename"])))
                    if os.path.normcase(ex_p) not in seen_initial_paths:
                        seen_initial_paths.add(os.path.normcase(ex_p))
                        file_paths.append(ex_p)

    for fpath in file_paths:
        p = Path(fpath)
        if not p.exists():
            continue
        parent_posix = p.parent.as_posix().rstrip("/").lower()
        fname = p.name

        row = None
        folder_match = folder_lookup.get(parent_posix)
        if folder_match is not None:
            matched_fid, matched_fpath = folder_match
            row_m = conn.execute(
                """
                SELECT id, folder_id, filename
                FROM media
                WHERE folder_id = ? AND filename = ? COLLATE NOCASE;
                """,
                (matched_fid, fname),
            ).fetchone()
            if row_m is not None:
                row = {
                    "id": row_m["id"],
                    "folder_id": row_m["folder_id"],
                    "filename": row_m["filename"],
                    "folder_path": matched_fpath,
                }
        else:
            row = conn.execute(
                """
                SELECT m.id, m.folder_id, m.filename, f.path AS folder_path
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE RTRIM(REPLACE(LOWER(f.path), '\\', '/'), '/') = ? AND LOWER(m.filename) = LOWER(?);
                """,
                (parent_posix, fname),
            ).fetchone()

        if row is None:
            dst_path = os.path.join(target_dir, fname)
            counter = 1
            stem, ext = os.path.splitext(fname)
            while os.path.exists(dst_path) and dst_path.lower() != str(p).lower():
                dst_path = os.path.join(target_dir, f"{stem} ({counter}){ext}")
                counter += 1
            try:
                release_window_media_handles(win, [p])
                safe_filesystem_op_with_retry(lambda src_p=str(p), dst_p=dst_path: shutil.move(src_p, dst_p))
                external_count += 1
            except Exception:
                pass
            continue

        mid = int(row["id"])
        src_fid = int(row["folder_id"])
        src_fname = str(row["filename"])
        src_path = os.path.normpath(os.path.join(str(row["folder_path"]), src_fname))

        if src_fid == target_folder_id or os.path.dirname(src_path).lower() == target_dir.lower():
            continue

        dst_fname = src_fname
        dst_path = os.path.join(target_dir, dst_fname)
        counter = 1
        stem, ext = os.path.splitext(src_fname)
        while os.path.exists(dst_path) and dst_path.lower() != src_path.lower():
            dst_fname = f"{stem} ({counter}){ext}"
            dst_path = os.path.join(target_dir, dst_fname)
            counter += 1

        moves.append({
            "media_id": mid,
            "src_path": src_path,
            "dst_path": dst_path,
            "src_folder_id": src_fid,
            "dst_folder_id": target_folder_id,
            "src_filename": src_fname,
            "dst_filename": dst_fname,
        })

    if moves and move_cmd_cls is not None:
        cmd = move_cmd_cls(win, moves, target_folder_name)
        win.undo_stack.push(cmd)
        count = len(moves)
        item_word = "item" if count == 1 else "items"
        win.statusBar().showMessage(
            f"Moved {count} {item_word} to {target_folder_name}", 4000
        )

    if external_count > 0:
        win._media_meta_lookup.clear()
        win.scan_folder(target_dir, include_subfolders=False)
        item_word = "item" if external_count == 1 else "items"
        win.statusBar().showMessage(
            f"Moved {external_count} external {item_word} to {target_folder_name}", 4000
        )


def handle_paste_from_clipboard(
    win: Any,
    target_folder_id: int | None = None,
    target_folder_path: str | None = None,
) -> None:
    """Pastes markup item in Markup mode, or files/folders from clipboard into the active or target folder."""
    if target_folder_id is None and target_folder_path is None:
        focus_w = QApplication.focusWidget()
        if isinstance(focus_w, (QLineEdit, QTextEdit, QPlainTextEdit)):
            focus_w.paste()
            return
        if getattr(win.media_viewer, "is_markup_mode", False):
            if win.media_viewer.paste_markup_element() is not None:
                return
    clipboard = QApplication.clipboard()
    mime = clipboard.mimeData()
    if not mime or not mime.hasUrls():
        mime = getattr(win, "_clipboard_mime", None)
    if (not mime or not mime.hasUrls()) and hasattr(win, "left_nav_dock"):
        mime = getattr(win.left_nav_dock, "_clipboard_mime", None)
    if not mime or not mime.hasUrls():
        win.statusBar().showMessage("Clipboard is empty or does not contain files.", 3000)
        return

    file_paths: list[str] = []
    for u in mime.urls():
        if u.isLocalFile():
            p = u.toLocalFile()
            if os.path.exists(p):
                file_paths.append(p)
    if not file_paths:
        win.statusBar().showMessage("No valid local files in clipboard.", 3000)
        return

    if target_folder_id is not None or target_folder_path:
        if target_folder_id is not None and not target_folder_path:
            folder_row = win.catalog_repo.get_folder_by_id(target_folder_id)
            if folder_row:
                target_folder_path = folder_row["path"]
        elif target_folder_path and target_folder_id is None:
            norm_t = os.path.normcase(os.path.normpath(target_folder_path))
            for f in win.catalog_repo.get_folders():
                if os.path.normcase(os.path.normpath(str(f["path"]))) == norm_t:
                    target_folder_id = int(f["id"])
                    break
    else:
        target_folder_id = getattr(win.left_nav_dock, "_folder_id", None)
        if target_folder_id is not None:
            folder_row = win.catalog_repo.get_folder_by_id(target_folder_id)
            if folder_row:
                target_folder_path = folder_row["path"]

        if not target_folder_path:
            sel = win.grid_view.selected_media_ids() or list(win._selected_ids)
            if sel:
                detail = win.catalog_repo.get_media_detail(sel[0])
                target_folder_id = detail.get("folder_id")
                target_folder_path = detail.get("folder_path")

        if not target_folder_path:
            all_f = win.catalog_repo.get_folders()
            if all_f:
                target_folder_id = all_f[0]["id"]
                target_folder_path = all_f[0]["path"]

    if not target_folder_path or target_folder_id is None:
        win.statusBar().showMessage("Please select a target folder to paste into.", 3000)
        return

    effect = bytes(mime.data("Preferred DropEffect"))
    if not effect:
        effect = bytes(mime.data('application/x-qt-windows-mime;value="Preferred DropEffect"'))
    if not effect:
        norm_urls = {os.path.normcase(os.path.normpath(p)) for p in file_paths}
        for fallback_mime in (
            getattr(win, "_clipboard_mime", None),
            getattr(win.left_nav_dock, "_clipboard_mime", None) if hasattr(win, "left_nav_dock") else None,
        ):
            if fallback_mime is not None and fallback_mime.hasUrls():
                fb_urls = {
                    os.path.normcase(os.path.normpath(u.toLocalFile()))
                    for u in fallback_mime.urls()
                    if u.isLocalFile()
                }
                if fb_urls == norm_urls:
                    effect = bytes(fallback_mime.data("Preferred DropEffect"))
                    if not effect:
                        effect = bytes(
                            fallback_mime.data('application/x-qt-windows-mime;value="Preferred DropEffect"')
                        )
                    break
    is_copy = True
    if effect.startswith(b"\x02"):
        is_copy = False

    win._on_files_dropped_on_folder(
        target_folder_id=target_folder_id,
        target_folder_path=target_folder_path,
        file_paths=file_paths,
        is_copy=is_copy,
    )

    if not is_copy:
        win.grid_view.set_cut_media_ids(set())
        if hasattr(win, "left_nav_dock") and hasattr(win.left_nav_dock, "_clipboard_mime"):
            win.left_nav_dock._clipboard_mime = None
        remaining_paths = [p for p in file_paths if os.path.exists(p)]

        def _make_copy_mime() -> QMimeData:
            nm = QMimeData()
            nm.setUrls([QUrl.fromLocalFile(p) for p in remaining_paths])
            nm.setData("Preferred DropEffect", QByteArray(b"\x05\x00\x00\x00"))
            nm.setData(
                'application/x-qt-windows-mime;value="Preferred DropEffect"',
                QByteArray(b"\x05\x00\x00\x00"),
            )
            return nm

        win._clipboard_mime = _make_copy_mime() if remaining_paths else None
        win._updating_cut_clipboard = True
        try:
            if remaining_paths:
                clipboard.setMimeData(_make_copy_mime())
            else:
                clipboard.clear()
        except Exception:
            pass
        finally:
            win._updating_cut_clipboard = False
