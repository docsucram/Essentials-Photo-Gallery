"""
Multi-album and Smart Album deletion helpers extracted from PhotoGalleryMainWindow (v0.27.0).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QMessageBox


def confirm_and_delete_albums(win: Any, albums: list[tuple[int, str]]) -> None:
    """Confirm and delete one or more Static Albums without removing underlying media."""
    aids = [int(a[0]) for a in albums]
    if not aids:
        return
    if len(aids) == 1:
        name = str(albums[0][1])
        title = "Delete Album"
        prompt = f"Delete album '{name}'?\n\nPhotos inside will remain in your gallery."
    else:
        title = "Delete Albums"
        prompt = f"Delete {len(aids)} selected albums?\n\nPhotos inside will remain in your gallery."
    resp = QMessageBox.question(
        win,
        title,
        prompt,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if resp != QMessageBox.StandardButton.Yes:
        return
    st = win.left_nav_dock.current_filter_state()
    active_ids = {int(x) for x in (st.get("album_ids") or ())}
    if st.get("album_id") is not None:
        active_ids.add(int(st["album_id"]))
    for aid in aids:
        win.catalog_repo.delete_album(aid)
    if active_ids & set(aids):
        win.left_nav_dock.clear_all_filters()
    win._refresh_albums_ui()


def confirm_and_delete_smart_albums(win: Any, smart_albums: list[tuple[int, str]]) -> None:
    """Confirm and delete one or more Smart Albums."""
    sids = [int(s[0]) for s in smart_albums]
    if not sids:
        return
    if len(sids) == 1:
        name = str(smart_albums[0][1])
        title = "Delete Smart Album"
        prompt = f"Delete Smart Album '{name}'?"
    else:
        title = "Delete Smart Albums"
        prompt = f"Delete {len(sids)} selected Smart Albums?"
    resp = QMessageBox.question(
        win,
        title,
        prompt,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if resp != QMessageBox.StandardButton.Yes:
        return
    st = win.left_nav_dock.current_filter_state()
    active_ids = {int(x) for x in (st.get("smart_album_ids") or ())}
    if st.get("smart_album_id") is not None:
        active_ids.add(int(st["smart_album_id"]))
    for sid in sids:
        win.catalog_repo.delete_smart_album(sid)
    if active_ids & set(sids):
        win.left_nav_dock.clear_all_filters()
    win._refresh_albums_ui()
