"""Helpers for Quick Access Toolbar (QAT) action maps, Albums View button, and context menu."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QMenu, QToolButton

from src.ui.icon_provider import make_wlpg_icon


def build_qat_action_map(ribbon: Any) -> dict[str, Any]:
    """Returns the canonical mapping of QAT setting keys to QAction objects."""
    return {
        "print": getattr(ribbon, "act_qat_print", None),
        "back": getattr(ribbon, "act_qat_back", None),
        "forward": getattr(ribbon, "act_qat_forward", None),
        "undo": getattr(ribbon, "act_qat_undo", None),
        "redo": getattr(ribbon, "act_qat_redo", None),
        "thumbnails": getattr(ribbon, "act_qat_thumbnails", None),
        "map": getattr(ribbon, "act_qat_map", None),
        "albums": getattr(ribbon, "act_qat_albums", None),
        "people": getattr(ribbon, "act_qat_people", None),
        "rotate_left": getattr(ribbon, "act_qat_rot_left", None),
        "rotate_right": getattr(ribbon, "act_qat_rot_right", None),
        "delete": getattr(ribbon, "act_qat_delete", None),
        "slideshow": getattr(ribbon, "act_qat_slideshow", None),
    }


def create_qat_albums_button(ribbon: Any) -> QToolButton:
    """Creates and attaches the QAT Albums View tool button."""
    btn = QToolButton(ribbon.qat_container)
    btn.setObjectName("QATBtn")
    btn.setIcon(make_wlpg_icon("pictures_library", 18))
    btn.setIconSize(QSize(18, 18))
    btn.setFixedSize(24, 24)
    btn.setToolTip("Albums View")
    btn.setCursor(Qt.PointingHandCursor)
    btn.setVisible(False)
    btn.clicked.connect(ribbon.qat_albums_clicked.emit)
    ribbon.qat_layout.addWidget(btn)
    return btn


def create_qat_albums_action(ribbon: Any, qat_menu: QMenu) -> Any:
    """Adds the checkable 'Albums View' action to the Customize QAT menu."""
    act = qat_menu.addAction("Albums View")
    act.setCheckable(True)
    act.setChecked(False)
    act.toggled.connect(ribbon.btn_qat_albums.setVisible)
    act.toggled.connect(ribbon._save_qat_settings)
    return act


def add_qat_view_actions_to_context_menu(ribbon: Any, menu: QMenu) -> None:
    """Adds checkable Albums View and People View toggles to the QAT right-click menu."""
    act_albums = getattr(ribbon, "act_qat_albums", None)
    act_people = getattr(ribbon, "act_qat_people", None)
    if act_albums is not None or act_people is not None:
        menu.addSeparator()
        if act_albums is not None:
            menu.addAction(act_albums)
        if act_people is not None:
            menu.addAction(act_people)
