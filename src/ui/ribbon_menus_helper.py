"""Extracted menu builders for RibbonToolbar (Theme + Icon Style & Find Subjects)."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from PySide6.QtGui import QAction, QActionGroup, QFont
from PySide6.QtWidgets import QMenu, QToolButton

from src.ui.icon_provider import make_wlpg_icon


def build_view_theme_menu(
    btn: QToolButton,
    on_theme: Callable[[str], None],
    on_icon_theme: Callable[[str], None],
) -> tuple[QMenu, dict[str, QAction], dict[str, QAction]]:
    """Build the View -> Theme ▾ menu with both Window Theme and Icon Style sections."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))

    hdr_theme = menu.addAction("Theme")
    hdr_theme.setEnabled(False)
    theme_grp = QActionGroup(menu)
    theme_grp.setExclusive(True)
    theme_actions: dict[str, QAction] = {}
    for label, key in (
        ("Light Aero (Classic)", "wlpg_aero"),
        ("Light Modern", "modern"),
        ("Dark Studio", "dark"),
        ("Dark Modern", "dark_modern"),
    ):
        act = menu.addAction(label)
        act.setCheckable(True)
        theme_grp.addAction(act)
        act.triggered.connect(lambda _c=False, k=key: on_theme(k))
        theme_actions[key] = act

    menu.addSeparator()
    hdr_icons = menu.addAction("Icons")
    hdr_icons.setEnabled(False)
    icon_grp = QActionGroup(menu)
    icon_grp.setExclusive(True)
    icon_actions: dict[str, QAction] = {}
    for label, key in (
        ("Classic Aero (Colourful)", "wlpg_aero"),
        ("Fluent (Modern)", "fluent"),
        ("Minimalist (Monochrome)", "minimal"),
    ):
        act = menu.addAction(label)
        act.setCheckable(True)
        icon_grp.addAction(act)
        act.triggered.connect(lambda _c=False, k=key: on_icon_theme(k))
        icon_actions[key] = act

    return menu, theme_actions, icon_actions


def rebuild_find_subjects_menu(
    btn: QToolButton,
    presets: Sequence[Any],
    counts: dict[str, int] | None,
    active_key: str | None,
    *,
    is_installed: bool,
    on_select: Callable[[str, str], None],
    on_clear: Callable[[], None],
    on_customize: Callable[[], None],
    on_install: Callable[[], None],
) -> QMenu:
    """Populate the Find -> Subjects ▾ dropdown menu cleanly."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))

    if not is_installed:
        act_hint = menu.addAction("AI Subjects requires MobileCLIP2-S2 add-on")
        act_hint.setEnabled(False)
        act_setup = menu.addAction(make_wlpg_icon("subjects", 16), "Download & Enable AI Subject Search...")
        act_setup.triggered.connect(on_install)
        menu.addSeparator()
        act_cust = menu.addAction(make_wlpg_icon("options", 16), "Customize Subjects...")
        act_cust.triggered.connect(on_customize)
        btn.setMenu(menu)
        return menu

    act_all = menu.addAction("All Subjects (Clear filter)")
    act_all.setCheckable(True)
    act_all.setChecked(not active_key)
    act_all.triggered.connect(on_clear)
    menu.addSeparator()

    count_map = counts or {}
    sub_ico = make_wlpg_icon("subjects", 16)
    for preset in presets:
        key = str(getattr(preset, "key", "") or "")
        label = str(getattr(preset, "label", key) or key)
        cnt = count_map.get(key)
        disp = f"{label} ({cnt:,})" if cnt is not None else label
        act = menu.addAction(sub_ico, disp)
        act.setCheckable(True)
        act.setChecked(bool(active_key and active_key == key))
        act.triggered.connect(lambda _c=False, k=key, lbl=label: on_select(k, lbl))

    menu.addSeparator()
    act_cust = menu.addAction(make_wlpg_icon("options", 16), "Customize Subjects...")
    act_cust.triggered.connect(on_customize)
    btn.setMenu(menu)
    return menu
