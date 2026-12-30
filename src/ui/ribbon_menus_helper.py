"""Extracted menu builders for RibbonToolbar (Theme + Icon Style & Find Subjects)."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from PySide6.QtGui import QAction, QActionGroup, QFont
from PySide6.QtWidgets import QMenu, QToolButton

from src.ui.icon_provider import make_wlpg_icon


BADGE_MENU_ITEMS: tuple[tuple[str, str, bool] | None, ...] = (
    ("flags", "Flags (Pick / Reject)", True),
    ("favourites", "Favourites (Heart)", True),
    ("groups", "Photo stacks", True),
    ("motion", "Motion photos", True),
    ("hdr", "HDR", False),
    None,
    ("geotagged", "Geotagged", False),
    ("desc_tags", "Descriptive tagged", False),
    ("people_tags", "People tagged", False),
)


def populate_badges_menu(
    menu: QMenu,
    on_toggle: Callable[[str, bool], None],
    *,
    checked_map: dict[str, bool] | None = None,
) -> dict[str, QAction]:
    """Populate a Badges menu with checkable overlay toggles (shared by Ribbon and Gallery menu)."""
    actions: dict[str, QAction] = {}
    for item in BADGE_MENU_ITEMS:
        if item is None:
            menu.addSeparator()
            continue
        key, label, default_val = item
        act = menu.addAction(label)
        act.setCheckable(True)
        val = checked_map.get(key, default_val) if checked_map is not None else default_val
        act.setChecked(bool(val))
        act.toggled.connect(lambda chk, k=key: on_toggle(k, bool(chk)))
        actions[key] = act
    return actions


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


def build_media_type_menu(
    btn: QToolButton,
    on_select: Callable[[str], None],
    *,
    on_toggle_hide: Callable[[bool], None] | None = None,
    hide_checked: bool = False,
) -> QMenu:
    """Build the Find -> Media type ▾ dropdown mirroring SearchScopeBar's 3-way Docs/Screenshots split."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))
    menu.addAction(make_wlpg_icon("media_type", 16), "All", lambda _c=False: on_select("all"))
    menu.addSeparator()
    for ico, lbl, key in (
        ("pictures_library", "Photos", "image"),
        ("camera", "RAW", "raw"),
        ("media_type", "Motion photos", "motion"),
        ("media_type", "HDR", "hdr"),
        ("videos_library", "Video", "video"),
    ):
        menu.addAction(make_wlpg_icon(ico, 16), lbl, lambda _c=False, k=key: on_select(k))
    menu.addSeparator()
    docs_sub = menu.addMenu(make_wlpg_icon("text_search", 16), "Docs && Screenshots")
    docs_sub.setFont(QFont("Segoe UI", 9))
    for lbl, key in (
        ("All Docs && Screenshots", "docs_screenshots"),
        ("Documents && Receipts", "documents"),
        ("Screenshots", "screenshots"),
    ):
        docs_sub.addAction(lbl, lambda _c=False, k=key: on_select(k))
    act_hide = menu.addAction(make_wlpg_icon("pictures_library", 16), "Hide Docs && Screenshots")
    if on_toggle_hide is not None:
        act_hide.setCheckable(True)
        act_hide.setChecked(bool(hide_checked))
        act_hide.toggled.connect(on_toggle_hide)
    else:
        act_hide.triggered.connect(lambda: on_select("hide_screenshots"))
    menu._submenus = [docs_sub]
    btn.setMenu(menu)
    return menu


def populate_doc_override_context_menu(
    menu: QMenu,
    scan_menu: QMenu | None,
    *,
    in_docs_view: bool,
    is_classified_doc: bool,
    current_override: int | None,
    on_set_override: Callable[[int | None], None],
) -> None:
    """
    Expose one-click Document / Screenshot reclassification directly when relevant,
    or neatly inside Scan ▸ on normal photos to keep right-click menus uncluttered.
    """
    target_parent = menu if (in_docs_view or is_classified_doc or scan_menu is None) else scan_menu
    if in_docs_view or is_classified_doc:
        act_not_doc = menu.addAction(make_wlpg_icon("pictures_library", 16), "Not a Document / Screenshot")
        act_not_doc.triggered.connect(lambda _c=False: on_set_override(0))

    sub = target_parent.addMenu(make_wlpg_icon("text_search", 16), "Document / Screenshot")
    sub.setFont(QFont("Segoe UI", 9))
    for lbl, ov_val in (
        ("Not a Document / Screenshot", 0),
        ("Mark as Document", 1),
        ("Mark as Screenshot", 2),
    ):
        act = sub.addAction(lbl)
        act.setCheckable(True)
        act.setChecked(current_override is not None and current_override == ov_val)
        act.triggered.connect(lambda _c=False, v=ov_val: on_set_override(v))
    sub.addSeparator()
    act_auto = sub.addAction("Reset to Automatic")
    act_auto.setCheckable(True)
    act_auto.setChecked(current_override is None)
    act_auto.triggered.connect(lambda _c=False: on_set_override(None))
    kept = list(getattr(menu, "_submenus", []) or [])
    kept.append(sub)
    menu._submenus = kept


def add_doc_override_to_context_menu(
    menu: QMenu,
    scan_menu: QMenu | None,
    *,
    main_window: Any,
    repo: Any,
    media_id: int | None,
    target_ids: Sequence[int],
    record: Any = None,
    on_set_override: Callable[[int | None], None],
) -> None:
    """Resolve view/record doc state and populate the context-sensitive override menu."""
    if not target_ids:
        return
    from src.core.screenshot_detector import (
        DOC_SCREENSHOT_MODES,
        get_media_doc_override_db,
        is_screenshot_or_document,
    )

    in_docs_view = False
    if main_window is not None and hasattr(main_window, "left_nav_dock"):
        try:
            mt = str(main_window.left_nav_dock.current_filter_state().get("media_type") or "").lower()
            if mt in DOC_SCREENSHOT_MODES and mt != "hide_screenshots":
                in_docs_view = True
        except Exception:
            pass

    cur_override: int | None = None
    is_doc = False
    engine = getattr(repo, "engine", None) if repo is not None else getattr(main_window, "engine", None)
    if len(target_ids) == 1 and media_id is not None and engine is not None:
        try:
            cur_override = get_media_doc_override_db(engine, int(media_id))
        except Exception:
            cur_override = None

    rec_obj = record
    if rec_obj is None and repo is not None and media_id is not None and hasattr(repo, "get_media_detail"):
        try:
            rec_obj = repo.get_media_detail(int(media_id))
        except Exception:
            rec_obj = None
    if rec_obj is not None:
        if isinstance(rec_obj, dict):
            rec_dict = rec_obj
        else:
            from dataclasses import asdict, is_dataclass

            rec_dict = asdict(rec_obj) if is_dataclass(rec_obj) else dict(rec_obj)
        if cur_override is not None and "doc_override" not in rec_dict:
            rec_dict["doc_override"] = cur_override
        is_doc = bool(is_screenshot_or_document(rec_dict))
    elif cur_override in (1, 2):
        is_doc = True

    populate_doc_override_context_menu(
        menu,
        scan_menu,
        in_docs_view=in_docs_view,
        is_classified_doc=is_doc,
        current_override=cur_override,
        on_set_override=on_set_override,
    )


def filter_group_by_criteria(
    criteria: Sequence[tuple[str, str]],
    has_film_modes: bool,
    current_group: str = "",
) -> list[tuple[str, str]]:
    """Hide 'Film / Profile' Group by option when catalog has 0 film_mode rows (unless active)."""
    if has_film_modes or str(current_group or "").lower() == "film_mode":
        return list(criteria)
    return [(lbl, key) for lbl, key in criteria if key != "film_mode"]


def populate_exif_facet_submenu(
    sub_menu: QMenu,
    provider: Callable[[], Sequence[tuple[str, int]]] | None,
    active_value: str,
    on_select: Callable[[str], None],
) -> None:
    """Populate Lens or Film / Profile submenu with counts and hide it when empty."""
    sub_menu.clear()
    items: list[tuple[str, int]] = []
    if callable(provider):
        try:
            items = [(str(v), int(c)) for v, c in (provider() or ()) if str(v).strip()]
        except Exception:
            items = []
    sub_menu.menuAction().setVisible(bool(items))
    if not items:
        return
    act_low = active_value.strip().lower()
    for name, cnt in items[:50]:
        act = QAction(f"{name} ({cnt:,})", sub_menu)
        act.setCheckable(True)
        act.setChecked(bool(act_low and name.strip().lower() == act_low))
        act.triggered.connect(lambda _c=False, v=name: on_select(v))
        sub_menu.addAction(act)
