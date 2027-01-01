"""Helpers for Quick Access Toolbar (QAT) action maps, lookup, indexing, and context menu."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QLineEdit,
    QMenu,
    QTabBar,
    QToolButton,
    QWidget,
)

from src.ui.icon_provider import make_wlpg_icon
from src.ui.ribbon_widgets import (
    _FaceCarouselWidget,
    _RibbonDropdownBottomButton,
    _RibbonEffectsGallery,
)

SPLIT_BUTTON_PRIMARY_ATTRS: tuple[str, ...] = (
    "btn_home_slideshow",
    "btn_view_slideshow",
    "btn_people_tag",
    "btn_tag_desc",
    "btn_photo_grouping",
    "btn_detail_badges",
    "btn_layout_mosaic",
    "btn_edit_auto",
    "btn_edit_depth_light",
    "btn_edit_save_copy",
)

BUILTIN_QAT_WIDGET_ATTRS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rotate_left", ("btn_rot_ccw", "btn_edit_rot_l", "btn_qat_rot_left")),
    ("rotate_right", ("btn_rot_cw", "btn_edit_rot_r", "btn_qat_rot_right")),
    ("delete", ("btn_delete", "btn_edit_del", "btn_qat_delete")),
    ("slideshow", ("btn_home_slideshow", "btn_view_slideshow", "btn_qat_slideshow")),
    ("print", ("btn_print",)),
    ("back", ("btn_back",)),
    ("forward", ("btn_forward",)),
    ("undo", ("btn_undo",)),
    ("redo", ("btn_redo",)),
    ("thumbnails", ("btn_qat_thumbnails", "btn_view_thumbnails")),
    ("map", ("btn_qat_map", "btn_view_map")),
    ("albums", ("btn_qat_albums", "btn_view_albums")),
    ("people", ("btn_qat_people", "btn_people_tag", "btn_view_people")),
)

CUSTOM_QAT_EXCLUDED_ATTRS: frozenset[str] = frozenset(
    {
        "btn_file",
        "btn_qat_menu",
        "btn_ribbon_toggle",
        "btn_help",
        "btn_print",
        "btn_back",
        "btn_forward",
        "btn_undo",
        "btn_redo",
        "btn_close_scope",
        "btn_collapse_ribbon",
        "btn_ribbon_update_badge",
        "btn_ribbon_theme_toggle",
        "btn_ribbon_help",
        "btn_ribbon_settings",
    }
)


def resolve_ribbon_context_target(
    ribbon: QWidget, global_pos: QPoint, fallback: QWidget | None = None
) -> QWidget | None:
    """Resolve the deepest ribbon widget at global_pos, falling back to childAt then fallback."""
    hit = QApplication.widgetAt(global_pos)
    if hit is None or (hit is not ribbon and not ribbon.isAncestorOf(hit)):
        hit = ribbon.childAt(ribbon.mapFromGlobal(global_pos))
    return hit if hit is not None else fallback


def build_split_part_map(ribbon: Any) -> dict[int, QAbstractButton]:
    """Map split-button bottom buttons and containers back to their primary top button."""
    part_map: dict[int, QAbstractButton] = {}
    candidates: list[Any] = [getattr(ribbon, attr, None) for attr in SPLIT_BUTTON_PRIMARY_ATTRS]
    for obj in ribbon.__dict__.values():
        if isinstance(obj, QAbstractButton) and (
            hasattr(obj, "btn_bottom") or hasattr(obj, "container_widget")
        ):
            candidates.append(obj)
    for btn_top in candidates:
        if not isinstance(btn_top, QAbstractButton):
            continue
        btn_bot = getattr(btn_top, "btn_bottom", None)
        if btn_bot is not None:
            part_map[id(btn_bot)] = btn_top
        container = getattr(btn_top, "container_widget", None)
        if container is not None:
            part_map[id(container)] = btn_top
    return part_map


def normalize_qat_widget(ribbon: Any, w: QWidget | None) -> QWidget | None:
    """Normalize a split-button bottom half or container to its primary top button."""
    if w is None:
        return None
    part_map = getattr(ribbon, "_qat_split_part_map", None)
    if part_map is None:
        part_map = build_split_part_map(ribbon)
        ribbon._qat_split_part_map = part_map
    return part_map.get(id(w), w)


def _in_excluded_container(btn: QWidget, tab_widget: QWidget) -> bool:
    p = btn.parentWidget()
    while p and p != tab_widget:
        if isinstance(p, (QTabBar, QLineEdit, QMenu, _FaceCarouselWidget, _RibbonEffectsGallery)):
            return True
        p = p.parentWidget()
    return False


def get_qat_key_for_widget(ribbon: Any, w: QWidget | None) -> str | None:
    """Return the built-in QAT action key corresponding to w (or its enclosing command button)."""
    key_map = getattr(ribbon, "_qat_widget_key_map", None)
    if key_map is None:
        key_map = {}
        for key, attrs in BUILTIN_QAT_WIDGET_ATTRS:
            for attr in attrs:
                btn = getattr(ribbon, attr, None)
                if btn is not None:
                    key_map[id(btn)] = key
        ribbon._qat_widget_key_map = key_map
    target = w
    while target and target != ribbon:
        norm = normalize_qat_widget(ribbon, target)
        key = key_map.get(id(norm))
        if key is None and norm is not target:
            key = key_map.get(id(target))
        if key is not None:
            return key
        target = target.parentWidget()
    return None


def index_custom_qat_sources(ribbon: Any) -> None:
    """Index pinnable ribbon command buttons while excluding chrome, split bottoms, and carousels."""
    ribbon._custom_qat_sources.clear()
    ribbon._source_to_custom_key.clear()
    ribbon._qat_split_part_map = build_split_part_map(ribbon)

    excluded_ids = {
        id(obj)
        for attr in CUSTOM_QAT_EXCLUDED_ATTRS
        if (obj := getattr(ribbon, attr, None)) is not None
    }
    tab_widget = ribbon.tab_widget

    for attr_name, obj in list(ribbon.__dict__.items()):
        if (
            not attr_name.startswith("btn_")
            or attr_name in CUSTOM_QAT_EXCLUDED_ATTRS
            or attr_name.startswith("btn_qat_")
            or attr_name.startswith("btn_win_")
        ):
            continue
        if not isinstance(obj, QAbstractButton) or isinstance(obj, _RibbonDropdownBottomButton):
            continue
        if id(obj) in excluded_ids or obj in ribbon._source_to_custom_key:
            continue
        if not tab_widget.isAncestorOf(obj) or _in_excluded_container(obj, tab_widget):
            continue
        if ribbon._get_qat_key_for_widget(obj) is None:
            key = f"attr:{attr_name}"
            ribbon._custom_qat_sources[key] = obj
            ribbon._source_to_custom_key[obj] = key

    for btn in tab_widget.findChildren(QAbstractButton):
        if (
            btn in ribbon._source_to_custom_key
            or id(btn) in excluded_ids
            or isinstance(btn, _RibbonDropdownBottomButton)
        ):
            continue
        if ribbon._get_qat_key_for_widget(btn) is not None:
            continue
        if btn.icon().isNull() and not btn.text().strip():
            continue
        if _in_excluded_container(btn, tab_widget):
            continue
        label = (btn.toolTip() or btn.text() or btn.objectName() or "action").replace("\n", " ").strip()
        safe = "".join(ch if ch.isalnum() else "_" for ch in label.lower()).strip("_") or "action"
        key = f"btn:{safe}"
        idx = 2
        while key in ribbon._custom_qat_sources:
            key = f"btn:{safe}_{idx}"
            idx += 1
        ribbon._custom_qat_sources[key] = btn
        ribbon._source_to_custom_key[btn] = key


def find_custom_qat_for_widget(
    ribbon: Any, w: QWidget | None
) -> tuple[str, QAbstractButton] | None:
    """Resolve a ribbon or QAT widget to its (custom_key, source_button) pair, if pinnable."""
    target = w
    while target and target != ribbon:
        for c_key, qat_btn in ribbon._custom_qat_buttons.items():
            if target is qat_btn:
                src = ribbon._custom_qat_sources.get(c_key)
                if src is not None:
                    return (c_key, src)
        norm = normalize_qat_widget(ribbon, target)
        if isinstance(norm, QAbstractButton) and norm in ribbon._source_to_custom_key:
            c_key = ribbon._source_to_custom_key[norm]
            return (c_key, norm)
        target = target.parentWidget()
    return None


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
