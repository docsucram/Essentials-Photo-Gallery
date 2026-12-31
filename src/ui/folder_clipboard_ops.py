"""Folder drop & clipboard paste helpers extracted from PhotoGalleryMainWindow."""
from __future__ import annotations

import os
import shutil
import struct
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QMimeData, QUrl
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit

from src.ui.video_playback_helper import (
    release_window_media_handles,
    safe_filesystem_op_with_retry,
)
from src.utils.media_metadata import _timestamp_from_filename

DROPEFFECT_COPY = 1
DROPEFFECT_MOVE = 2
WIN_DROP_EFFECT_MIME = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
PLAIN_DROP_EFFECT_MIME = "Preferred DropEffect"
PG_MEDIA_IDS_MIME = "application/x-photogallery-media-ids"


def is_text_input_focused(widget: Any = None) -> bool:
    """Returns True when a text-editing widget (including editable QComboBox) has focus."""
    w = widget if widget is not None else QApplication.focusWidget()
    if w is None:
        return False
    if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return True
    if isinstance(w, QComboBox) and w.isEditable():
        return True
    return False


def _focused_text_editor(widget: Any = None) -> Any:
    w = widget if widget is not None else QApplication.focusWidget()
    if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return w
    if isinstance(w, QComboBox) and w.isEditable():
        return w.lineEdit()
    return None


def build_file_clipboard_mime(
    file_paths: Sequence[str],
    *,
    media_ids: Sequence[int] = (),
    is_cut: bool = False,
) -> QMimeData:
    """Builds Windows Explorer & cross-platform QMimeData with Preferred DropEffect."""
    norm_paths = [os.path.normpath(str(p)) for p in file_paths if p]
    urls = [QUrl.fromLocalFile(p) for p in norm_paths]
    effect_bytes = QByteArray(struct.pack("<I", DROPEFFECT_MOVE if is_cut else DROPEFFECT_COPY))
    mime = QMimeData()
    # Omit setText() so Windows paste targets receive CF_HDROP files instead of plain-text paths.
    mime.setUrls(urls)
    mime.setData(PLAIN_DROP_EFFECT_MIME, effect_bytes)
    mime.setData(WIN_DROP_EFFECT_MIME, effect_bytes)
    if media_ids:
        id_payload = ",".join(str(int(m)) for m in media_ids).encode("ascii")
        mime.setData(PG_MEDIA_IDS_MIME, QByteArray(id_payload))
    return mime


def _read_drop_effect(mime: QMimeData | None) -> int | None:
    if mime is None:
        return None
    for fmt in (WIN_DROP_EFFECT_MIME, PLAIN_DROP_EFFECT_MIME):
        raw = bytes(mime.data(fmt))
        if len(raw) >= 4:
            return int(struct.unpack("<I", raw[:4])[0])
        if len(raw) >= 1:
            return int(raw[0])
    return None


def parse_clipboard_file_payload(
    mime: QMimeData | None,
    *,
    fallback_mimes: Sequence[QMimeData | None] = (),
) -> tuple[list[str], list[int], bool]:
    """Parses local file/folder paths, internal media IDs, and is_cut from QMimeData."""
    active = mime if (mime is not None and mime.hasUrls()) else None
    if active is None:
        for fb in fallback_mimes:
            if fb is not None and fb.hasUrls():
                active = fb
                break
    if active is None:
        return [], [], False

    file_paths: list[str] = []
    for u in active.urls():
        if u.isLocalFile():
            p = os.path.normpath(u.toLocalFile())
            if os.path.exists(p):
                file_paths.append(p)
    if not file_paths:
        return [], [], False

    media_ids: list[int] = []
    raw_ids = bytes(active.data(PG_MEDIA_IDS_MIME))
    if raw_ids:
        for tok in raw_ids.decode("ascii", errors="ignore").split(","):
            tok = tok.strip()
            if tok.isdigit():
                media_ids.append(int(tok))

    effect = _read_drop_effect(active)
    if effect is None:
        norm_urls = {os.path.normcase(p) for p in file_paths}
        for fb in fallback_mimes:
            if fb is not None and fb.hasUrls():
                fb_urls = {
                    os.path.normcase(os.path.normpath(u.toLocalFile()))
                    for u in fb.urls()
                    if u.isLocalFile()
                }
                if fb_urls == norm_urls:
                    effect = _read_drop_effect(fb)
                    if not media_ids:
                        fb_ids = bytes(fb.data(PG_MEDIA_IDS_MIME))
                        if fb_ids:
                            for tok in fb_ids.decode("ascii", errors="ignore").split(","):
                                tok = tok.strip()
                                if tok.isdigit():
                                    media_ids.append(int(tok))
                    break

    is_cut = bool(effect is not None and (effect & DROPEFFECT_MOVE) and not (effect & DROPEFFECT_COPY))
    return file_paths, media_ids, is_cut


def has_pasteable_clipboard_files(win: Any) -> bool:
    """Returns True if clipboard (or in-process fallback) holds valid local file/folder paths."""
    clipboard = QApplication.clipboard()
    mime = clipboard.mimeData() if clipboard is not None else None
    fallbacks = (
        getattr(win, "_clipboard_mime", None),
        getattr(win.left_nav_dock, "_clipboard_mime", None) if hasattr(win, "left_nav_dock") else None,
    )
    paths, _, _ = parse_clipboard_file_payload(mime, fallback_mimes=fallbacks)
    return bool(paths)


def resolve_paste_target_folder(win: Any) -> tuple[int, str] | None:
    """
    Returns (folder_id, folder_path) ONLY when a single online, non-excluded folder
    is active in the Navigation Pane and no virtual/filtered scope is active.
    """
    nav = getattr(win, "left_nav_dock", None)
    if nav is None:
        return None
    state = nav.current_filter_state() if hasattr(nav, "current_filter_state") else {}

    folder_id = state.get("folder_id", getattr(nav, "_folder_id", None))
    folder_ids = tuple(state.get("folder_ids") or ())
    if folder_id is None or len(folder_ids) > 1:
        return None
    if len(folder_ids) == 1 and int(folder_ids[0]) != int(folder_id):
        return None

    # Reject virtual scopes (Albums, Smart Albums, People, Dates, Places, Tags, Subjects, Search)
    if (
        state.get("album_id") is not None
        or state.get("album_ids")
        or state.get("smart_album_id") is not None
        or state.get("smart_album_ids")
        or state.get("person_ids")
        or state.get("date_year") is not None
        or state.get("date_month") is not None
        or state.get("date_day") is not None
        or state.get("dates")
        or state.get("location_country")
        or state.get("location_state")
        or state.get("location_city")
        or state.get("locations")
        or state.get("include_tag_ids")
        or state.get("exclude_tag_ids")
        or state.get("untagged_only")
    ):
        return None

    if (
        getattr(win, "_active_subject_ids", None)
        or getattr(win, "_favourites_only", False)
        or getattr(win, "_active_map_media_ids", None) is not None
        or getattr(win, "_active_similar_order", None) is not None
        or getattr(win, "_active_special_people_filter", None)
    ):
        return None

    search_txt = str(getattr(win, "_active_search_text", "") or "").strip()
    if not search_txt and hasattr(win, "search_input") and win.search_input is not None:
        try:
            search_txt = str(win.search_input.text() or "").strip()
        except Exception:
            search_txt = ""
    if search_txt:
        return None

    frow = win.catalog_repo.get_folder_by_id(int(folder_id))
    if not frow:
        return None
    if str(frow.get("monitor_mode") or "always").lower() == "excluded":
        return None
    fpath = os.path.normpath(str(frow.get("path") or ""))
    if not fpath or not os.path.isdir(fpath):
        return None
    return int(frow["id"]), fpath


def clear_cut_state(win: Any) -> None:
    """Clears dimmed cut indicators and in-process cut tracking on *win*."""
    win._cut_clipboard_paths = set()
    win._cut_media_ids = set()
    if hasattr(win, "grid_view") and win.grid_view is not None:
        win.grid_view.set_cut_media_ids(set())


def handle_clipboard_data_changed(win: Any) -> None:
    """
    Clears dimmed cut thumbnails ONLY when the system clipboard actually changed
    away from our active cut payload (safe against async Win32 WM_CLIPBOARDUPDATE).
    """
    if getattr(win, "_updating_cut_clipboard", False):
        return
    pending_paths = getattr(win, "_cut_clipboard_paths", None)
    if not pending_paths:
        clear_cut_state(win)
        return
    clipboard = QApplication.clipboard()
    mime = clipboard.mimeData() if clipboard is not None else None
    paths, _, is_cut = parse_clipboard_file_payload(mime)
    cur_norm = {os.path.normcase(p) for p in paths}
    if is_cut and cur_norm == pending_paths:
        return
    clear_cut_state(win)


def copy_or_cut_selection_to_clipboard(win: Any, *, is_cut: bool = False) -> bool:
    """
    Cuts or copies the active selection to the clipboard with Explorer Preferred DropEffect.
    Respects focused text inputs and Single Media Viewer Markup mode.
    """
    editor = _focused_text_editor()
    if editor is not None:
        if is_cut and hasattr(editor, "cut"):
            editor.cut()
        elif not is_cut and hasattr(editor, "copy"):
            editor.copy()
        return False

    mv = getattr(win, "_media_viewer", None)
    if not is_cut and getattr(mv, "is_markup_mode", False):
        if mv.copy_active_markup_element():
            return True

    in_viewer = (
        hasattr(win, "central_stack")
        and mv is not None
        and win.central_stack.currentWidget() == mv
        and mv.current_media_id is not None
    )
    target_ids = (
        [int(mv.current_media_id)]
        if in_viewer
        else (win.grid_view.selected_media_ids() or list(getattr(win, "_selected_ids", ())))
    )
    if not target_ids:
        return False

    paths: list[str] = []
    valid_ids: list[int] = []
    for mid in target_ids:
        try:
            detail = win.catalog_repo.get_media_detail(int(mid))
            fpath = Path(detail["folder_path"]) / str(detail["filename"])
            if fpath.exists():
                paths.append(str(fpath.resolve()))
                valid_ids.append(int(mid))
        except Exception:
            pass
    if not paths:
        return False

    win._copied_urls = [QUrl.fromLocalFile(p) for p in paths]
    win._clipboard_mime = build_file_clipboard_mime(paths, media_ids=valid_ids, is_cut=is_cut)
    if is_cut:
        win._cut_clipboard_paths = {os.path.normcase(os.path.normpath(p)) for p in paths}
        win._cut_media_ids = set(valid_ids)
    else:
        win._cut_clipboard_paths = set()
        win._cut_media_ids = set()

    win._updating_cut_clipboard = True
    try:
        QApplication.clipboard().setMimeData(
            build_file_clipboard_mime(paths, media_ids=valid_ids, is_cut=is_cut)
        )
    except Exception:
        pass
    finally:
        win._updating_cut_clipboard = False

    if hasattr(win, "grid_view") and win.grid_view is not None:
        win.grid_view.set_cut_media_ids(valid_ids if is_cut else set())

    action_name = "Cut" if is_cut else "Copied"
    item_w = "file" if len(paths) == 1 else "files"
    if hasattr(win, "show_status_message"):
        win.show_status_message(f"✓ {action_name} {len(paths)} {item_w} to clipboard", 3500)
    elif hasattr(win, "statusBar"):
        win.statusBar().showMessage(f"✓ {action_name} {len(paths)} {item_w} to clipboard", 3500)
    return True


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
        from src.utils.paths import is_cloud_only_file

        copied_count = 0
        skipped_cloud_count = 0
        upsert_batch: list[dict[str, Any]] = []
        for fpath in file_paths:
            norm_fpath = os.path.normpath(fpath)
            if not os.path.exists(norm_fpath):
                continue
            if is_cloud_only_file(norm_fpath):
                skipped_cloud_count += 1
                continue
            src_fname = os.path.basename(norm_fpath)
            dst_fname = src_fname
            dst_path = os.path.join(target_dir, dst_fname)
            stem, ext = os.path.splitext(src_fname)
            if os.path.exists(dst_path):
                dst_fname = f"{stem} - Copy{ext}"
                dst_path = os.path.join(target_dir, dst_fname)
                counter = 2
                while os.path.exists(dst_path):
                    dst_fname = f"{stem} - Copy ({counter}){ext}"
                    dst_path = os.path.join(target_dir, dst_fname)
                    counter += 1
            try:
                shutil.copy2(norm_fpath, dst_path)
                # Copy external developer sidecars (.xmp, .dop, .pp3, .arp, .gcd) alongside copied file
                from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

                src_p = Path(norm_fpath)
                dst_p = Path(dst_path)
                for sc_src, kind in find_sidecar_companions(src_p):
                    sc_dst = sidecar_target_path(dst_p, kind)
                    try:
                        shutil.copy2(str(sc_src), str(sc_dst))
                    except OSError:
                        pass
                st = os.stat(dst_path)
                upsert_batch.append(
                    {
                        "folder_id": target_folder_id,
                        "filename": dst_fname,
                        "ext": ext.lower().lstrip("."),
                        "size": int(st.st_size),
                        "mtime": int(st.st_mtime),
                        "date_taken": _timestamp_from_filename(Path(dst_fname).stem),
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
            msg = f"Copied {copied_count} {item_word} to {target_folder_name}"
            if skipped_cloud_count:
                msg += f" (skipped {skipped_cloud_count} cloud-only)"
            win.statusBar().showMessage(msg, 4000)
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
                from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

                release_window_media_handles(win, [p])
                sc_list = find_sidecar_companions(p)
                safe_filesystem_op_with_retry(lambda src_p=str(p), dst_p=dst_path: shutil.move(src_p, dst_p))
                for sc_src, kind in sc_list:
                    sc_dst = sidecar_target_path(dst_path, kind)
                    if not sc_dst.exists():
                        try:
                            shutil.move(str(sc_src), str(sc_dst))
                        except OSError:
                            pass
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
        editor = _focused_text_editor()
        if editor is not None and hasattr(editor, "paste"):
            editor.paste()
            return
        mv = getattr(win, "_media_viewer", None)
        if getattr(mv, "is_markup_mode", False):
            if mv.paste_markup_element() is not None:
                return

    clipboard = QApplication.clipboard()
    mime = clipboard.mimeData() if clipboard is not None else None
    fallbacks = (
        getattr(win, "_clipboard_mime", None),
        getattr(win.left_nav_dock, "_clipboard_mime", None) if hasattr(win, "left_nav_dock") else None,
    )
    file_paths, _clip_mids, is_cut = parse_clipboard_file_payload(mime, fallback_mimes=fallbacks)
    if not file_paths:
        win.statusBar().showMessage("Clipboard is empty or does not contain files.", 3000)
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
        resolved = resolve_paste_target_folder(win)
        if resolved is not None:
            target_folder_id, target_folder_path = resolved

    if not target_folder_path or target_folder_id is None:
        win.statusBar().showMessage("Select a single folder to paste files", 3500)
        return

    target_dir = os.path.normpath(target_folder_path)
    is_copy = not is_cut

    # Cut + Paste into the exact same folder: safe no-op, clear cut state cleanly
    if is_cut and all(
        os.path.normcase(os.path.dirname(os.path.normpath(p))) == os.path.normcase(target_dir)
        for p in file_paths
    ):
        clear_cut_state(win)
        if hasattr(win, "left_nav_dock") and hasattr(win.left_nav_dock, "_clipboard_mime"):
            win.left_nav_dock._clipboard_mime = None
        win._clipboard_mime = None
        win._updating_cut_clipboard = True
        try:
            clipboard.clear()
        except Exception:
            pass
        finally:
            win._updating_cut_clipboard = False
        win.statusBar().showMessage("Files are already in this folder.", 3000)
        return

    win._on_files_dropped_on_folder(
        target_folder_id=target_folder_id,
        target_folder_path=target_dir,
        file_paths=file_paths,
        is_copy=is_copy,
    )

    if is_cut:
        clear_cut_state(win)
        if hasattr(win, "left_nav_dock") and hasattr(win.left_nav_dock, "_clipboard_mime"):
            win.left_nav_dock._clipboard_mime = None
        remaining_paths = [p for p in file_paths if os.path.exists(p)]
        win._clipboard_mime = (
            build_file_clipboard_mime(remaining_paths, is_cut=False) if remaining_paths else None
        )
        win._updating_cut_clipboard = True
        try:
            if remaining_paths:
                clipboard.setMimeData(build_file_clipboard_mime(remaining_paths, is_cut=False))
            else:
                clipboard.clear()
        except Exception:
            pass
        finally:
            win._updating_cut_clipboard = False
