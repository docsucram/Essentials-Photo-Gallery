"""Helper functions for syncing MainWindow zoom controls with BatchPeopleView."""

from __future__ import annotations

import math
from typing import Any


VIEWER_ZOOM_MAX = 4.0


def slider_value_to_viewer_zoom(
    size_px: int,
    fit_scale: float,
    slider_min: int = 72,
    slider_max: int = 420,
    max_zoom: float = VIEWER_ZOOM_MAX,
) -> float:
    """Map status-bar slider position onto [fit_scale, max_zoom] using a smooth sqrt curve."""
    s_min = int(slider_min)
    s_max = int(slider_max)
    eff_fit = max(0.01, min(float(fit_scale), float(max_zoom)))
    t = (float(size_px) - float(s_min)) / float(max(1, s_max - s_min))
    t = max(0.0, min(1.0, t))
    min_sqrt = math.sqrt(eff_fit)
    max_sqrt = math.sqrt(float(max_zoom))
    return (min_sqrt + t * (max_sqrt - min_sqrt)) ** 2.0


def viewer_zoom_to_slider_value(
    zoom_level: float,
    fit_scale: float,
    slider_min: int = 72,
    slider_max: int = 420,
    max_zoom: float = VIEWER_ZOOM_MAX,
) -> int:
    """Inverse-map a viewer zoom scale onto the status-bar slider integer range."""
    s_min = int(slider_min)
    s_max = int(slider_max)
    eff_fit = max(0.01, min(float(fit_scale), float(max_zoom)))
    z = float(zoom_level)
    if z <= eff_fit * 1.005:
        return s_min
    min_sqrt = math.sqrt(eff_fit)
    max_sqrt = math.sqrt(float(max_zoom))
    span = max_sqrt - min_sqrt
    if span <= 1e-6:
        return s_min
    t = (math.sqrt(max(eff_fit, min(float(max_zoom), z))) - min_sqrt) / span
    return max(s_min, min(s_max, int(round(s_min + t * float(s_max - s_min)))))


def enter_batch_people_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for BatchPeopleView card sizes."""
    bpv = getattr(win, "_batch_people_view", None)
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


def enter_albums_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for AlbumsView card sizes."""
    av = getattr(win, "_albums_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if av is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(av.MIN_CARD_SIZE, av.MAX_CARD_SIZE)
    slider.setValue(av.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_av_zoom_connected", False):
        win._av_zoom_connected = True
        av.card_size_changed.connect(lambda sz: sync_albums_zoom_slider(win, sz))


def sync_albums_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when AlbumsView card size changes."""
    av = getattr(win, "_albums_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if av is None or slider is None or win.central_stack.currentWidget() != av:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def enter_people_directory_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for PeopleDirectoryView card sizes."""
    pdv = getattr(win, "_people_directory_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if pdv is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(pdv.MIN_CARD_SIZE, pdv.MAX_CARD_SIZE)
    slider.setValue(pdv.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_pdv_zoom_connected", False):
        win._pdv_zoom_connected = True
        pdv.card_size_changed.connect(lambda sz: sync_people_directory_zoom_slider(win, sz))


def sync_people_directory_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when PeopleDirectoryView card size changes."""
    pdv = getattr(win, "_people_directory_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if pdv is None or slider is None or win.central_stack.currentWidget() != pdv:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def enter_timeline_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for TimelineView card sizes."""
    tv = getattr(win, "_timeline_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if tv is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(tv.MIN_CARD_SIZE, tv.MAX_CARD_SIZE)
    slider.setValue(tv.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_tv_zoom_connected", False):
        win._tv_zoom_connected = True
        tv.card_size_changed.connect(lambda sz: sync_timeline_zoom_slider(win, sz))


def sync_timeline_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when TimelineView card size changes."""
    tv = getattr(win, "_timeline_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if tv is None or slider is None or win.central_stack.currentWidget() != tv:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def enter_category_grid_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for CategoryGridView card sizes."""
    cgv = getattr(win, "_category_grid_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if cgv is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(cgv.MIN_CARD_SIZE, cgv.MAX_CARD_SIZE)
    slider.setValue(cgv.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_cgv_zoom_connected", False):
        win._cgv_zoom_connected = True
        cgv.card_size_changed.connect(lambda sz: sync_category_grid_zoom_slider(win, sz))


def sync_category_grid_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when CategoryGridView card size changes."""
    cgv = getattr(win, "_category_grid_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if cgv is None or slider is None or win.central_stack.currentWidget() != cgv:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def enter_duplicates_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for DuplicateFinderView card sizes."""
    dfv = getattr(win, "_duplicate_finder_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if dfv is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(dfv.MIN_CARD_SIZE, dfv.MAX_CARD_SIZE)
    slider.setValue(dfv.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_dfv_zoom_connected", False):
        win._dfv_zoom_connected = True
        dfv.card_size_changed.connect(lambda sz: sync_duplicates_zoom_slider(win, sz))


def sync_duplicates_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when DuplicateFinderView card size changes."""
    dfv = getattr(win, "_duplicate_finder_view", None)
    slider = getattr(win, "slider_status_zoom", None)
    if dfv is None or slider is None or win.central_stack.currentWidget() != dfv:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def enter_import_zoom(win: Any) -> None:
    """Backs up gallery zoom slider and configures it for ImportWorkspaceView card sizes."""
    iw = getattr(win, "_import_workspace", None)
    slider = getattr(win, "slider_status_zoom", None)
    if iw is None or slider is None:
        return
    if getattr(win, "_gallery_zoom_val_backup", None) is None:
        win._gallery_zoom_val_backup = int(slider.value())
    slider.blockSignals(True)
    slider.setRange(iw.MIN_CARD_SIZE, iw.MAX_CARD_SIZE)
    slider.setValue(iw.card_size())
    slider.blockSignals(False)
    if not getattr(win, "_iw_zoom_connected", False):
        win._iw_zoom_connected = True
        iw.card_size_changed.connect(lambda sz: sync_import_zoom_slider(win, sz))


def sync_import_zoom_slider(win: Any, size_px: int) -> None:
    """Syncs status-bar zoom slider when ImportWorkspaceView card size changes."""
    iw = getattr(win, "_import_workspace", None)
    slider = getattr(win, "slider_status_zoom", None)
    if iw is None or slider is None or win.central_stack.currentWidget() != iw:
        return
    slider.blockSignals(True)
    slider.setValue(int(size_px))
    slider.blockSignals(False)


def restore_gallery_zoom_slider(win: Any) -> None:
    """Restores gallery zoom slider range and value after leaving secondary views."""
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
    """Steps BatchPeopleView, AlbumsView, or PeopleDirectoryView card size if active; returns True if handled."""
    cur = win.central_stack.currentWidget()
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and cur == bpv:
        new_sz = max(bpv.MIN_CARD_SIZE, min(bpv.MAX_CARD_SIZE, bpv.card_size() + delta))
        bpv.set_card_size(new_sz)
        sync_batch_people_zoom_slider(win, new_sz)
        return True
    av = getattr(win, "_albums_view", None)
    if av is not None and cur == av:
        new_sz = max(av.MIN_CARD_SIZE, min(av.MAX_CARD_SIZE, av.card_size() + delta))
        av.set_card_size(new_sz)
        sync_albums_zoom_slider(win, new_sz)
        return True
    pdv = getattr(win, "_people_directory_view", None)
    if pdv is not None and cur == pdv:
        new_sz = max(pdv.MIN_CARD_SIZE, min(pdv.MAX_CARD_SIZE, pdv.card_size() + delta))
        pdv.set_card_size(new_sz)
        sync_people_directory_zoom_slider(win, new_sz)
        return True
    tv = getattr(win, "_timeline_view", None)
    if tv is not None and cur == tv:
        new_sz = max(tv.MIN_CARD_SIZE, min(tv.MAX_CARD_SIZE, tv.card_size() + delta))
        tv.set_card_size(new_sz)
        sync_timeline_zoom_slider(win, new_sz)
        return True
    cgv = getattr(win, "_category_grid_view", None)
    if cgv is not None and cur == cgv:
        new_sz = max(cgv.MIN_CARD_SIZE, min(cgv.MAX_CARD_SIZE, cgv.card_size() + delta))
        cgv.set_card_size(new_sz)
        sync_category_grid_zoom_slider(win, new_sz)
        return True
    dfv = getattr(win, "_duplicate_finder_view", None)
    if dfv is not None and cur == dfv:
        new_sz = max(dfv.MIN_CARD_SIZE, min(dfv.MAX_CARD_SIZE, dfv.card_size() + delta))
        dfv.set_card_size(new_sz)
        sync_duplicates_zoom_slider(win, new_sz)
        return True
    iw = getattr(win, "_import_workspace", None)
    if iw is not None and cur == iw:
        new_sz = max(iw.MIN_CARD_SIZE, min(iw.MAX_CARD_SIZE, iw.card_size() + delta))
        iw.set_card_size(new_sz)
        sync_import_zoom_slider(win, new_sz)
        return True
    return False


def handle_ribbon_zoom_changed(win: Any, size_px: int) -> bool:
    cur = win.central_stack.currentWidget()
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and cur == bpv:
        bpv.set_card_size(size_px)
        sync_batch_people_zoom_slider(win, bpv.card_size())
        return True
    av = getattr(win, "_albums_view", None)
    if av is not None and cur == av:
        av.set_card_size(size_px)
        sync_albums_zoom_slider(win, av.card_size())
        return True
    pdv = getattr(win, "_people_directory_view", None)
    if pdv is not None and cur == pdv:
        pdv.set_card_size(size_px)
        sync_people_directory_zoom_slider(win, pdv.card_size())
        return True
    tv = getattr(win, "_timeline_view", None)
    if tv is not None and cur == tv:
        tv.set_card_size(size_px)
        sync_timeline_zoom_slider(win, tv.card_size())
        return True
    cgv = getattr(win, "_category_grid_view", None)
    if cgv is not None and cur == cgv:
        cgv.set_card_size(size_px)
        sync_category_grid_zoom_slider(win, cgv.card_size())
        return True
    dfv = getattr(win, "_duplicate_finder_view", None)
    if dfv is not None and cur == dfv:
        dfv.set_card_size(size_px)
        sync_duplicates_zoom_slider(win, dfv.card_size())
        return True
    iw = getattr(win, "_import_workspace", None)
    if iw is not None and cur == iw:
        iw.set_card_size(size_px)
        sync_import_zoom_slider(win, iw.card_size())
        return True
    return False


def handle_status_zoom_changed(win: Any, size_px: int) -> bool:
    cur = win.central_stack.currentWidget()
    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and cur == bpv:
        bpv.set_card_size(size_px)
        return True
    av = getattr(win, "_albums_view", None)
    if av is not None and cur == av:
        av.set_card_size(size_px)
        return True
    pdv = getattr(win, "_people_directory_view", None)
    if pdv is not None and cur == pdv:
        pdv.set_card_size(size_px)
        return True
    tv = getattr(win, "_timeline_view", None)
    if tv is not None and cur == tv:
        tv.set_card_size(size_px)
        return True
    cgv = getattr(win, "_category_grid_view", None)
    if cgv is not None and cur == cgv:
        cgv.set_card_size(size_px)
        return True
    dfv = getattr(win, "_duplicate_finder_view", None)
    if dfv is not None and cur == dfv:
        dfv.set_card_size(size_px)
        return True
    iw = getattr(win, "_import_workspace", None)
    if iw is not None and cur == iw:
        iw.set_card_size(size_px)
        return True
    return False

