"""Helper functions for syncing MainWindow zoom controls with BatchPeopleView."""

from __future__ import annotations

from typing import Any


def enter_batch_people_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for BatchPeopleView card sizes."""
    bpv = getattr(win, "batch_people_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if bpv is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(bpv.MIN_CARD_SIZE, bpv.MAX_CARD_SIZE)
    slider.setValue(bpv.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_bpv_zoom_connected", False):
        win._bpv_zoom_connected = True
        bpv.card_size_changed.connect(lambda sz: sync_batch_people_zoom_slider(win, sz))


def sync_batch_people_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when BatchPeopleView card size changes."""
    bpv = getattr(win, "_batch_people_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if bpv is None or slider is None or win.central_stack.currentWidget() != bpv:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def restore_gallery_zoom_slider(win: Any) -> None:
    """Restores gallery zoom slider range and value after leaving BatchPeopleView."""
    slider = getattr(win, "slider_status_zoom", None)
    if slider is None:
        return
    val = getattr(win, "_gallery_zoom_val_backup", None)
    if val is None and hasattr(win, "grid_view"):
        val = int(getattr(win.grid_view, "_thumb_size", 150))
    win._gallery_zoom_val_backup = None
    slider.blockSignals(True)
    slider.setRange(72, 420)
    if val is not None:
        slider.setValue(max(72, min(420, int(val))))
    slider.blockSignals(False)


def step_batch_people_zoom(win: Any, delta: int) -> bool:
    """Steps BatchPeopleView card size if active; returns True if handled."""
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is None or win.central_stack.currentWidget() != bpv:
        return False
    new_sz = max(bpv.MIN_CARD_SIZE, min(bpv.MAX_CARD_SIZE, bpv.card_size() + delta))
    bpv.set_card_size(new_sz)
    sync_batch_people_zoom_slider(win, new_sz)
    return True


def handle_ribbon_zoom_changed(win: Any, size_px: int) -> bool:
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and win.central_stack.currentWidget() == bpv:
        bpv.set_card_size(size_px)
        sync_batch_people_zoom_slider(win, bpv.card_size())
        return True
    return False


def handle_status_zoom_changed(win: Any, size_px: int) -> bool:
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and win.central_stack.currentWidget() == bpv:
        bpv.set_card_size(size_px)
        return True
    return False

