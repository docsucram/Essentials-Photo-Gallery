"""Extracted menu builders for RibbonToolbar (Theme + Icon Style & Find Subjects)."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QPushButton, QToolButton, QWidget, QWidgetAction

from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon, menu_stylesheet


PHOTO_SUBTYPE_DEFS: tuple[tuple[str, str, str, str], ...] = (
    ("raw", "RAW", "camera", "Camera RAW files (RAF, CR3, NEF, ARW, DNG, etc.)"),
    ("motion", "Live & Motion photos", "motion_photo", "Photos with an embedded short video clip"),
    ("hdr", "Ultra HDR", "hdr_badge", "Ultra HDR photos with brightness gain maps"),
)

MEDIA_TYPE_SHORT_LABELS: dict[str, str] = {
    "all": "All",
    "image": "Photos",
    "video": "Videos",
    "raw": "RAW",
    "motion": "Motion",
    "hdr": "Ultra HDR",
    "docs_screenshots": "Docs && Screenshots",
    "documents": "Documents",
    "screenshots": "Screenshots",
    "hide_screenshots": "All (no docs)",
}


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


def _make_checked_menu_icon(icon_name: str, theme_name: str, size: int = 16) -> QIcon:
    """Composite a subtle accent pill + corner checkmark badge onto a 16x16 menu icon for active items."""
    tok = get_theme_tokens(theme_name)
    dpr = 2
    px = size * dpr
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(float(dpr))
    pm.fill(Qt.GlobalColor.transparent)
    base = make_wlpg_icon(icon_name, size).pixmap(size, size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    if not base.isNull():
        p.drawPixmap(0, 0, size, size, base)
    # Crisp bottom-right accent check badge so active state stays unmistakable even with an icon
    r = 4.6
    cx, cy = float(size) - r, float(size) - r
    p.setPen(QPen(QColor(tok.bg_elevated), 1.3))
    p.setBrush(QColor(tok.accent))
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(QPen(QColor("#FFFFFF"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(cx - 2.0, cy + 0.1), QPointF(cx - 0.5, cy + 1.6))
    p.drawLine(QPointF(cx - 0.5, cy + 1.6), QPointF(cx + 2.2, cy - 1.4))
    p.end()
    return QIcon(pm)


def apply_filter_action_state(
    act: QAction,
    is_active: bool,
    theme_name: str,
    *,
    icon_name: str | None = None,
    is_checkbox: bool = False,
) -> None:
    """Keep checkable state accurate while rendering unmistakable active visuals across all 4 themes."""
    act.setCheckable(True)
    act.setChecked(bool(is_active))
    f = QFont(act.font())
    f.setBold(bool(is_active) and not is_checkbox)
    act.setFont(f)
    if is_checkbox:
        act.setIcon(QIcon())
    elif icon_name:
        if is_active:
            act.setIcon(_make_checked_menu_icon(icon_name, theme_name, 16))
        else:
            act.setIcon(make_wlpg_icon(icon_name, 16))


class _SplitPhotosMenuAction(QWidgetAction):
    """Single-row split menu item: [ Photos | > ] with a themed subtype child QMenu."""

    def __init__(
        self,
        parent_menu: QMenu,
        *,
        on_select: Callable[[str], None],
        active_media_type: str,
        visible_subtypes: Sequence[tuple[str, str, str, str]],
        theme_name: str,
    ) -> None:
        super().__init__(parent_menu)
        self._parent_menu = parent_menu
        self._on_select = on_select
        self._active_media_type = str(active_media_type or "all").lower()
        self._visible_subtypes = list(visible_subtypes)
        self._theme_name = theme_name or "wlpg_aero"
        self.setText("Photos")
        self.setCheckable(True)
        self.setChecked(self._active_media_type == "image")

        tok = get_theme_tokens(self._theme_name)
        self._submenu = QMenu(parent_menu)
        self._submenu.setObjectName("SplitPhotosSubmenu")
        self._submenu.setFont(QFont("Segoe UI", 9))
        self._submenu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))
        self._submenu.setToolTipsVisible(True)
        self._populate_submenu()

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(150)
        self._hover_timer.timeout.connect(self._open_submenu)

        self._row = QFrame(parent_menu)
        self._row.setObjectName("SplitPhotosMenuRow")
        self._row.setFixedHeight(28)
        lay = QHBoxLayout(self._row)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(0)

        is_photos_active = self._active_media_type == "image"
        is_subtype_active = self._active_media_type in {k for k, *_ in self._visible_subtypes}

        main_fg = tok.accent if is_subtype_active else tok.text_primary
        self._main_btn = QPushButton(self._row)
        self._main_btn.setObjectName("SplitPhotosMainBtn")
        self._main_btn.setFlat(True)
        self._main_btn.setFixedHeight(26)
        self._main_btn.setIconSize(QSize(16, 16))
        if is_photos_active:
            self._main_btn.setIcon(_make_checked_menu_icon("pictures_library", self._theme_name, 16))
        else:
            self._main_btn.setIcon(make_wlpg_icon("pictures_library", 16))
        self._main_btn.setText("   Photos")
        bf = QFont("Segoe UI", 9)
        if is_photos_active or is_subtype_active:
            bf.setBold(True)
        self._main_btn.setFont(bf)
        self._main_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._main_btn.setToolTip("Show all photos (excluding RAW & videos)" if not is_subtype_active else "Show all photos")
        self._main_btn.clicked.connect(self._on_main_clicked)
        self._main_btn.installEventFilter(self)

        self._divider = QFrame(self._row)
        self._divider.setObjectName("SplitPhotosDivider")
        self._divider.setFixedWidth(1)
        self._divider.setFixedHeight(16)

        self._expand_btn = QToolButton(self._row)
        self._expand_btn.setObjectName("SplitPhotosExpandBtn")
        self._expand_btn.setFixedSize(26, 26)
        self._expand_btn.setIcon(make_chevron_icon(color=tok.accent if is_subtype_active else tok.text_secondary, size=10, direction="right"))
        self._expand_btn.setIconSize(QSize(10, 10))
        self._expand_btn.setAutoRaise(True)
        self._expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._expand_btn.setToolTip("Photo types (RAW, Motion, Ultra HDR)")
        self._expand_btn.clicked.connect(self._open_submenu)
        self._expand_btn.installEventFilter(self)

        lay.addWidget(self._main_btn, 1)
        lay.addWidget(self._divider, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._expand_btn, 0)

        self._row.setStyleSheet(
            f"QFrame#SplitPhotosMenuRow {{ background: transparent; border: none; }}"
            f"QPushButton#SplitPhotosMainBtn {{ "
            f"  background: transparent; color: {main_fg}; border: none; "
            f"  border-radius: {tok.radius_sm}px; padding: 0px 10px 0px 4px; text-align: left; }}"
            f"QPushButton#SplitPhotosMainBtn:hover {{ background-color: {tok.selection_bg}; color: {tok.selection_text}; }}"
            f"QFrame#SplitPhotosDivider {{ background-color: {tok.border_subtle}; border: none; margin: 0px 2px; }}"
            f"QToolButton#SplitPhotosExpandBtn {{ "
            f"  background: transparent; border: none; border-radius: {tok.radius_sm}px; padding: 0px; }}"
            f"QToolButton#SplitPhotosExpandBtn:hover {{ background-color: {tok.selection_bg}; }}"
        )
        self.setDefaultWidget(self._row)

        parent_menu.aboutToHide.connect(self._close_submenu)
        parent_menu.hovered.connect(self._on_parent_hovered)

    @property
    def submenu(self) -> QMenu:
        return self._submenu

    def _populate_submenu(self) -> None:
        self._submenu.clear()
        for key, label, icon_name, tooltip in self._visible_subtypes:
            act = self._submenu.addAction(label)
            act.setToolTip(tooltip)
            act.setData(key)
            apply_filter_action_state(
                act,
                self._active_media_type == key,
                self._theme_name,
                icon_name=icon_name,
            )
            act.triggered.connect(lambda _c=False, k=key: self._on_subtype_clicked(k))

    def _on_main_clicked(self) -> None:
        self._close_submenu()
        self._parent_menu.close()
        self._on_select("image")

    def _on_subtype_clicked(self, key: str) -> None:
        self._close_submenu()
        self._parent_menu.close()
        self._on_select(key)

    def _on_parent_hovered(self, act: QAction) -> None:
        if act is not self:
            self._hover_timer.stop()
            if self._submenu.isVisible():
                self._submenu.hide()

    def _close_submenu(self) -> None:
        self._hover_timer.stop()
        if self._submenu.isVisible():
            self._submenu.hide()

    def _open_submenu(self) -> None:
        if not self._parent_menu.isVisible():
            return
        self._submenu.adjustSize()
        row_tl = self._row.mapToGlobal(QPoint(0, 0))
        row_tr = self._row.mapToGlobal(QPoint(self._row.width(), 0))
        pos = QPoint(row_tr.x() + 2, row_tl.y())
        screen = QGuiApplication.screenAt(row_tr) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            sub_w = self._submenu.sizeHint().width()
            if pos.x() + sub_w > avail.right():
                pos.setX(max(avail.left(), row_tl.x() - sub_w - 2))
        self._submenu.popup(pos)

    def eventFilter(self, obj: Any, ev: Any) -> bool:
        etype = ev.type()
        if obj is self._expand_btn:
            if etype == QEvent.Type.Enter:
                self._hover_timer.start()
            elif etype == QEvent.Type.Leave:
                self._hover_timer.stop()
        elif obj is self._main_btn and etype == QEvent.Type.Enter:
            self._hover_timer.stop()
            if self._submenu.isVisible():
                self._submenu.hide()
        return super().eventFilter(obj, ev)


def populate_media_type_section(
    menu: QMenu,
    on_select: Callable[[str], None],
    *,
    active_media_type: str = "all",
    subtype_presence: dict[str, bool] | None = None,
    on_toggle_hide: Callable[[bool], None] | None = None,
    hide_checked: bool = False,
    theme_name: str = "wlpg_aero",
    action_group: QActionGroup | None = None,
    include_all: bool = True,
) -> list[QMenu]:
    """Populate the unified Photos (split row when subtypes exist), Videos, Docs & Screenshots, and Hide Docs items."""
    mt = str(active_media_type or "all").lower()
    pres = subtype_presence or {}
    submenus: list[QMenu] = []

    if include_all:
        act_all = menu.addAction("All")
        apply_filter_action_state(act_all, mt in ("", "all"), theme_name, icon_name="layout_grid")
        if action_group is not None:
            action_group.addAction(act_all)
        act_all.triggered.connect(lambda _c=False: on_select("all"))
        menu.addSeparator()

    # Determine which photo subtypes to show: present in library OR currently active
    visible_subtypes = [
        item for item in PHOTO_SUBTYPE_DEFS if bool(pres.get(item[0], False)) or mt == item[0]
    ]
    if visible_subtypes:
        split_act = _SplitPhotosMenuAction(
            menu,
            on_select=on_select,
            active_media_type=mt,
            visible_subtypes=visible_subtypes,
            theme_name=theme_name,
        )
        menu.addAction(split_act)
        submenus.append(split_act.submenu)
    else:
        act_photos = menu.addAction("Photos")
        apply_filter_action_state(act_photos, mt == "image", theme_name, icon_name="pictures_library")
        if action_group is not None:
            action_group.addAction(act_photos)
        act_photos.triggered.connect(lambda _c=False: on_select("image"))

    act_videos = menu.addAction("Videos")
    apply_filter_action_state(act_videos, mt == "video", theme_name, icon_name="videos_library")
    if action_group is not None:
        action_group.addAction(act_videos)
    act_videos.triggered.connect(lambda _c=False: on_select("video"))

    menu.addSeparator()
    docs_sub = menu.addMenu(make_wlpg_icon("docs_all", 16), "Docs && Screenshots")
    docs_sub.setFont(QFont("Segoe UI", 9))
    docs_sub.setStyleSheet(menu_stylesheet(theme_name=theme_name))
    for lbl, key, ico_name in (
        ("All Docs && Screenshots", "docs_screenshots", "docs_all"),
        ("Documents && Receipts", "documents", "document"),
        ("Screenshots", "screenshots", "screenshot"),
    ):
        act_d = docs_sub.addAction(lbl)
        apply_filter_action_state(act_d, mt == key, theme_name, icon_name=ico_name)
        if action_group is not None:
            action_group.addAction(act_d)
        act_d.triggered.connect(lambda _c=False, k=key: on_select(k))
    submenus.append(docs_sub)

    menu.addSeparator()
    act_hide = menu.addAction("Hide Docs && Screenshots")
    apply_filter_action_state(act_hide, bool(hide_checked), theme_name, is_checkbox=True)
    if on_toggle_hide is not None:
        act_hide.toggled.connect(on_toggle_hide)
    else:
        act_hide.triggered.connect(lambda _c=False: on_select("hide_screenshots"))

    return submenus


def build_media_type_menu(
    btn: QToolButton,
    on_select: Callable[[str], None],
    *,
    on_toggle_hide: Callable[[bool], None] | None = None,
    hide_checked: bool = False,
    active_media_type: str = "all",
    subtype_presence: dict[str, bool] | None = None,
    theme_name: str = "wlpg_aero",
    state_provider: Callable[[], dict[str, Any]] | None = None,
) -> QMenu:
    """Build the Find -> Media type menu, refreshing lazily on aboutToShow when state_provider is supplied."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))
    menu.setStyleSheet(menu_stylesheet(theme_name=theme_name))
    menu.setToolTipsVisible(True)

    def _populate(*, use_provider: bool = False) -> None:
        if use_provider and callable(state_provider):
            st = state_provider() or {}
            cur_mt = str(st.get("media_type") or "all").lower()
            cur_pres = st.get("subtype_presence") or {}
            cur_hide = bool(st.get("hide_docs", hide_checked))
            cur_theme = str(st.get("theme_name") or theme_name or "wlpg_aero")
        else:
            cur_mt = str(active_media_type or "all").lower()
            cur_pres = subtype_presence or {}
            cur_hide = bool(hide_checked)
            cur_theme = str(theme_name or "wlpg_aero")
        menu.clear()
        menu.setStyleSheet(menu_stylesheet(theme_name=cur_theme))
        menu._submenus = populate_media_type_section(
            menu,
            on_select,
            active_media_type=cur_mt,
            subtype_presence=cur_pres,
            on_toggle_hide=on_toggle_hide,
            hide_checked=cur_hide,
            theme_name=cur_theme,
            include_all=True,
        )

    _populate(use_provider=False)
    if callable(state_provider):
        menu.aboutToShow.connect(lambda: _populate(use_provider=True))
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


def build_exif_filter_menu(ribbon: Any, btn: QToolButton) -> None:
    """Build the Find → Camera & EXIF dropdown menu on `btn`."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))
    ribbon._exif_iso_actions = {}
    ribbon._exif_aperture_actions = {}
    ribbon._exif_focal_actions = {}
    ribbon._exif_camera_menu = menu.addMenu("Camera")
    ribbon._exif_lens_menu = menu.addMenu("Lens")
    ribbon._exif_film_menu = menu.addMenu("Film / Profile")
    ribbon._active_find_camera = ribbon._active_find_lens = ribbon._active_find_film = ""

    def _populate_cameras() -> None:
        ribbon._exif_camera_menu.clear()
        provider = getattr(ribbon, "_find_camera_models_provider", None)
        cams: list[str] = []
        if callable(provider):
            try:
                cams = list(provider() or [])
            except Exception:
                cams = []
        if not cams:
            empty_act = QAction("No cameras recorded yet", ribbon._exif_camera_menu)
            empty_act.setEnabled(False)
            ribbon._exif_camera_menu.addAction(empty_act)
            return
        for cam_name in cams[:40]:
            act = QAction(cam_name, ribbon._exif_camera_menu)
            act.setCheckable(True)
            act.setChecked(cam_name == getattr(ribbon, "_active_find_camera", ""))
            act.triggered.connect(
                lambda _c=False, cm=cam_name: ribbon.find_exif_filter_changed.emit("camera", cm)
            )
            ribbon._exif_camera_menu.addAction(act)

    ribbon._exif_camera_menu.aboutToShow.connect(_populate_cameras)

    def _populate_facets() -> None:
        populate_exif_facet_submenu(
            ribbon._exif_lens_menu,
            getattr(ribbon, "_find_lens_counts_provider", None),
            getattr(ribbon, "_active_find_lens", ""),
            lambda v: ribbon.find_exif_filter_changed.emit("lens", v),
        )
        populate_exif_facet_submenu(
            ribbon._exif_film_menu,
            getattr(ribbon, "_find_film_counts_provider", None),
            getattr(ribbon, "_active_find_film", ""),
            lambda v: ribbon.find_exif_filter_changed.emit("film_mode", v),
        )

    menu.aboutToShow.connect(_populate_facets)

    iso_sub = menu.addMenu("ISO")
    for key, label in (
        ("low", "Low (≤400)"),
        ("medium", "Medium (400–1600)"),
        ("high", "High (>1600)"),
    ):
        act = QAction(label, iso_sub)
        act.setCheckable(True)
        act.triggered.connect(lambda _c=False, k=key: ribbon.find_exif_filter_changed.emit("iso", k))
        iso_sub.addAction(act)
        ribbon._exif_iso_actions[key] = act

    ap_sub = menu.addMenu("Aperture")
    for key, label in (
        ("wide", "Wide (≤f/2.8)"),
        ("mid", "Mid (f/2.8–f/8)"),
        ("narrow", "Narrow (>f/8)"),
    ):
        act = QAction(label, ap_sub)
        act.setCheckable(True)
        act.triggered.connect(lambda _c=False, k=key: ribbon.find_exif_filter_changed.emit("aperture", k))
        ap_sub.addAction(act)
        ribbon._exif_aperture_actions[key] = act

    focal_sub = menu.addMenu("Focal length")
    for key, label in (
        ("ultrawide", "Ultra-wide (<24mm)"),
        ("wide", "Wide (24–35mm)"),
        ("standard", "Standard (35–70mm)"),
        ("telephoto", "Telephoto (>70mm)"),
    ):
        act = QAction(label, focal_sub)
        act.setCheckable(True)
        act.triggered.connect(lambda _c=False, k=key: ribbon.find_exif_filter_changed.emit("focal", k))
        focal_sub.addAction(act)
        ribbon._exif_focal_actions[key] = act

    menu.addSeparator()
    act_clear = QAction("Clear Camera & EXIF filters", menu)
    act_clear.triggered.connect(lambda: ribbon.find_exif_filter_changed.emit("clear", None))
    menu.addAction(act_clear)
    btn.setMenu(menu)


def build_colour_filter_menu(ribbon: Any, btn: QToolButton) -> None:
    """Build the Find → Colour dominant swatch filter menu on `btn`."""
    from src.utils.runtime_helpers import DOMINANT_COLOR_SWATCHES

    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))
    ribbon._find_color_actions = {}
    for cid, clabel, chex, _cbit in DOMINANT_COLOR_SWATCHES:
        pm = QPixmap(14, 14)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(15, 23, 42, 90), 1.0))
        p.setBrush(QColor(chex))
        p.drawEllipse(1, 1, 12, 12)
        p.end()
        act = QAction(QIcon(pm), clabel, menu)
        act.setCheckable(True)
        act.triggered.connect(lambda _c=False, c=cid: ribbon.find_color_filter_toggled.emit(c))
        menu.addAction(act)
        ribbon._find_color_actions[cid] = act
    menu.addSeparator()
    act_clear = QAction("Clear colour filter", menu)
    act_clear.triggered.connect(lambda: ribbon.find_color_filter_toggled.emit("__clear__"))
    menu.addAction(act_clear)
    btn.setMenu(menu)


def build_orientation_menu(ribbon: Any, btn: QToolButton) -> None:
    """Build the Find → Orientation filter menu on `btn`."""
    menu = QMenu(btn)
    menu.setFont(QFont("Segoe UI", 9))
    grp = QActionGroup(menu)
    grp.setExclusive(True)

    act_all = menu.addAction("All orientations")
    act_all.setCheckable(True)
    act_all.setChecked(True)
    grp.addAction(act_all)

    act_landscape = menu.addAction("Landscape")
    act_landscape.setCheckable(True)
    grp.addAction(act_landscape)

    act_portrait = menu.addAction("Portrait")
    act_portrait.setCheckable(True)
    grp.addAction(act_portrait)

    ribbon._orientation_menu_actions = {
        "all": act_all,
        "landscape": act_landscape,
        "portrait": act_portrait,
    }

    act_all.triggered.connect(lambda: ribbon._on_orientation_filter_selected("all", "All orientations"))
    act_landscape.triggered.connect(lambda: ribbon._on_orientation_filter_selected("landscape", "Landscape"))
    act_portrait.triggered.connect(lambda: ribbon._on_orientation_filter_selected("portrait", "Portrait"))
    btn.setMenu(menu)
