"""
Contextual `Import` Ribbon Tab builder & state sync helper (`src/ui/import_workspace/import_ribbon.py`).

Extracted outside `src/ui/ribbon_toolbar.py` to keep hub-file LOC well within
`tests/test_architecture_boundaries.py` ceilings.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget


def build_import_tab(ribbon: Any, page_cls: type[QWidget], group_cls: type[QWidget]) -> QWidget:
    """Builds the contextual `Import` Ribbon tab and attaches control refs on `ribbon`."""
    page = page_cls()
    h = QHBoxLayout(page)
    h.setContentsMargins(2, 2, 2, 2)
    h.setSpacing(2)

    def _add_large_btn(
        grp: Any,
        text: str,
        icon_name: str,
        action_id: str,
        tooltip: str,
        *,
        checkable: bool = False,
        checked: bool = False,
    ) -> QToolButton:
        btn = ribbon._make_btn(text, icon_name, grp, large=True)
        btn.setToolTip(tooltip)
        if checkable:
            btn.setCheckable(True)
            btn.setChecked(checked)
        btn.clicked.connect(lambda _c=False, aid=action_id: ribbon.action_triggered.emit(aid))
        grp.content_layout.addWidget(btn)
        return btn

    # Source group
    grp_src = group_cls("Source", page)
    ribbon.btn_imp_refresh = _add_large_btn(
        grp_src, "Refresh", "refresh", "imp_refresh", "Refresh cameras, drives, and folders"
    )
    ribbon.btn_imp_browse = _add_large_btn(
        grp_src, "Browse\nFolder…", "folder_open", "imp_browse_source", "Browse for a folder to import"
    )
    ribbon.btn_imp_sources = _add_large_btn(
        grp_src, "Sources\nPane", "pane_left", "imp_toggle_sources", "Show or hide Sources sidebar", checkable=True, checked=True
    )
    h.addWidget(grp_src)

    # Select & Filter group
    grp_sel = group_cls("Select & Filter", page)
    ribbon.btn_imp_select_new = _add_large_btn(
        grp_sel, "Select All\nNew", "select_all", "imp_select_new", "Select all new items"
    )
    ribbon.btn_imp_select_none = _add_large_btn(
        grp_sel, "Select\nNone", "deselect_all", "imp_select_none", "Deselect all items"
    )
    ribbon.btn_imp_hide_imported = _add_large_btn(
        grp_sel,
        "New\nOnly",
        "hide_imported",
        "imp_toggle_hide_imported",
        "Show only new items (hide items already in your library or import history)",
        checkable=True,
        checked=False,
    )

    ribbon.btn_imp_raw_mode = ribbon._make_btn("RAW+JPEG", "photo_grouping", grp_sel, large=True)
    ribbon.btn_imp_raw_mode.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(ribbon.btn_imp_raw_mode)
    for mode_key, label in (
        ("both", "Import Both (RAW + JPEG)"),
        ("raw_only", "RAW Only"),
        ("jpg_only", "JPEG Only"),
    ):
        act = QAction(label, menu)
        act.triggered.connect(lambda _c=False, mk=mode_key: ribbon.action_triggered.emit(f"imp_raw_mode:{mk}"))
        menu.addAction(act)
    ribbon.btn_imp_raw_mode.setMenu(menu)
    grp_sel.content_layout.addWidget(ribbon.btn_imp_raw_mode)
    h.addWidget(grp_sel)

    # Review group
    grp_rev = group_cls("Review", page)
    ribbon.btn_imp_quick_preview = _add_large_btn(
        grp_rev, "Quick\nPreview", "view_file", "imp_quick_preview", "Open quick preview (Space)"
    )
    ribbon.btn_imp_rotate_left = _add_large_btn(
        grp_rev, "Rotate\nLeft", "rotate_ccw", "imp_rotate_left", "Rotate focused/selected left 90° (Ctrl+,)"
    )
    ribbon.btn_imp_rotate_right = _add_large_btn(
        grp_rev, "Rotate\nRight", "rotate_cw", "imp_rotate_right", "Rotate focused/selected right 90° (Ctrl+.)"
    )
    h.addWidget(grp_rev)

    # Import group
    grp_go = group_cls("Import", page)
    ribbon.btn_imp_start = _add_large_btn(
        grp_go, "Import\nSelected", "import", "imp_start_import", "Start importing selected items"
    )
    h.addWidget(grp_go)

    # Close group
    grp_close = group_cls("Close", page)
    ribbon.btn_imp_close = _add_large_btn(
        grp_close, "Close\nImport", "close_file", "imp_close", "Close Import workspace (Esc)"
    )
    h.addWidget(grp_close)

    h.addStretch(1)
    return page


def update_import_ribbon_state(
    ribbon: Any,
    *,
    selected_count: int = 0,
    scanning: bool = False,
    transferring: bool = False,
    hide_imported: bool | None = None,
    sources_visible: bool | None = None,
    raw_mode: str | None = None,
) -> None:
    """Keeps contextual Import Ribbon button enabled/checked states synced with ImportWorkspaceView."""
    if hasattr(ribbon, "btn_imp_start"):
        ribbon.btn_imp_start.setEnabled(selected_count > 0 and not scanning and not transferring)
    if hasattr(ribbon, "btn_imp_refresh"):
        ribbon.btn_imp_refresh.setEnabled(not transferring)
    if hasattr(ribbon, "btn_imp_browse"):
        ribbon.btn_imp_browse.setEnabled(not transferring)
    if hide_imported is not None and hasattr(ribbon, "btn_imp_hide_imported"):
        ribbon.btn_imp_hide_imported.blockSignals(True)
        ribbon.btn_imp_hide_imported.setChecked(bool(hide_imported))
        ribbon.btn_imp_hide_imported.blockSignals(False)
    if sources_visible is not None and hasattr(ribbon, "btn_imp_sources"):
        ribbon.btn_imp_sources.blockSignals(True)
        ribbon.btn_imp_sources.setChecked(bool(sources_visible))
        ribbon.btn_imp_sources.blockSignals(False)
    if raw_mode is not None and hasattr(ribbon, "btn_imp_raw_mode"):
        short = {"both": "RAW+JPEG", "raw_only": "RAW Only", "jpg_only": "JPEG Only"}.get(raw_mode, "RAW+JPEG")
        ribbon.btn_imp_raw_mode.setText(short)
