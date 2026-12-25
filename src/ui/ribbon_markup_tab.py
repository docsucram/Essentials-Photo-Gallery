"""
Extracted Markup contextual ribbon tab builder, theme updater, and state-sync helpers.
Zero imports from src.ui.ribbon_toolbar (prevents circular imports).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QPainter, QPen, QPolygonF, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from src.ui.icon_provider import (
    ARROW_DROPDOWN_PATH,
    make_rainbow_color_wheel_icon,
    make_wlpg_icon,
)
from src.ui.ribbon_widgets import (
    _AdaptiveStackedWidget,
    _HoverableToolButton,
    _RibbonGroupBox,
    _RibbonLargeToolButton,
    _RibbonPage,
    _RibbonSplitToolButton,
    _make_mk_dash_style_icon,
    _make_mk_shape_style_icon,
    _make_mk_text_style_icon,
)
from src.ui.theme_tokens import get_theme_tokens
from src.utils.paths import get_icons_dir


def _build_markup_tab(rb: Any) -> QWidget:
    """Contextual 'Markup' Ribbon tab with large WLPG tool icons and dynamic per-tool option cards."""
    from src.ui.markup_overlay import (
        ALL_LINE_KINDS,
        ALL_SHAPE_KINDS,
        _PhotoshopColorPickerWidget,
        _SwatchButton,
        get_markup_font_families,
    )

    page = _RibbonPage()
    hbox = QHBoxLayout(page)
    hbox.setContentsMargins(4, 2, 4, 2)
    hbox.setSpacing(4)

    rb._mk_active_tool: str = "pen"
    rb._mk_active_shape: str = "rect"
    rb._mk_active_sticker: str = "smiley"
    rb._mk_active_stamp_kind: str = "watermark"
    rb._mk_line_style: str = "arrow"
    rb._mk_obscure_kind: str = "blur"
    rb._mk_obscure_mode: str = "brush"
    rb._mk_obscure_strength: int = 55
    rb._mk_magnifier_zoom: float = 2.5
    rb._mk_text_align: str = "left"
    rb._mk_opacity: float = 1.0
    rb._mk_bg_opacity: float = 0.85
    rb._mk_stroke_width: int = 16
    rb._mk_shape_filled: bool = False
    rb._mk_rotation_deg: float = 0.0
    rb._mk_primary_color: QColor = QColor(17, 17, 17)
    rb._mk_secondary_color: QColor = QColor(255, 255, 255)

    # Group 1: Tools (Large WLPG buttons + Consistent Split Dropdowns for every tool with variants)
    rb.grp_mk_tools = _RibbonGroupBox("Tools", page)
    rb.mk_tool_group = QButtonGroup(rb)
    rb.mk_tool_group.setExclusive(True)
    rb.mk_tool_buttons: dict[str, QToolButton] = {}
    rb.mk_category_buttons: dict[str, QToolButton] = {}

    def _make_large_cat(label: str, icon_kind: str, cat_id: str, tip: str, fix_w: int = 48) -> QToolButton:
        b = rb._make_btn(label, icon_kind, rb.grp_mk_tools, large=True, checkable=True)
        b.setMinimumWidth(fix_w)
        b.setFixedWidth(fix_w)
        b._orig_min_w = fix_w
        b.setToolTip(tip)
        b.clicked.connect(lambda _chk=False, cid=cat_id: rb._on_ribbon_mk_category_clicked(cid))
        rb.mk_tool_group.addButton(b)
        rb.mk_category_buttons[cat_id] = b
        rb.grp_mk_tools.content_layout.addWidget(b)
        return b

    rb.btn_mk_select = _make_large_cat(
        "Select",
        "select_cursor",
        "select",
        "Select, move, resize, rotate, or double-click items\n• Hold Alt: temporary Select from any tool\n• V: switch to Select tool",
        40,
    )
    rb.btn_mk_pen = _make_large_cat("Pen", "pen", "pen", "Freehand pen & semi-transparent highlighter", 38)
    rb.btn_mk_pen.setChecked(True)
    rb.btn_mk_text = _make_large_cat("Text", "text", "text", "Text callouts & social captions", 38)

    # Shapes Split Button (Visual 4x2 MS Paint-style popup gallery + Solid Fill toggle)
    rb._mk_shape_menu = QMenu(rb)
    rb._mk_shape_menu_actions: dict[str, QAction] = {}
    rb.mk_shape_group = QButtonGroup(rb)
    rb.mk_shape_group.setExclusive(True)
    rb.mk_shape_buttons: dict[str, QToolButton] = {}
    from src.ui.markup_assets import RIBBON_SHAPE_SPECS, RIBBON_STICKER_SPECS

    shape_specs = RIBBON_SHAPE_SPECS
    rb._mk_shape_icon_map = {sid: sico for sid, sico, _ in shape_specs}
    shp_popup_w = QWidget(rb._mk_shape_menu)
    shp_popup_grid = QGridLayout(shp_popup_w)
    shp_popup_grid.setContentsMargins(6, 6, 6, 6)
    shp_popup_grid.setSpacing(4)
    for idx, (s_id, s_ico, s_tip) in enumerate(shape_specs):
        sb = QToolButton(shp_popup_w)
        sb.setIcon(make_wlpg_icon(s_ico, 20))
        sb.setIconSize(QSize(20, 20))
        sb.setFixedSize(32, 30)
        sb.setCheckable(True)
        sb.setChecked(s_id == "rect")
        sb.setCursor(Qt.PointingHandCursor)
        sb.setToolTip(s_tip)
        sb.clicked.connect(
            lambda _c=False, sid=s_id: (rb._mk_shape_menu.close(), rb._on_ribbon_mk_shape_chosen(sid))
        )
        rb.mk_shape_group.addButton(sb)
        rb.mk_shape_buttons[s_id] = sb
        shp_popup_grid.addWidget(sb, idx // 4, idx % 4)
    shp_wa = QWidgetAction(rb._mk_shape_menu)
    shp_wa.setDefaultWidget(shp_popup_w)
    rb._mk_shape_menu.addAction(shp_wa)
    split_shp, rb.btn_mk_shape, rb.btn_mk_shape_drop = rb._make_mk_split_tool_button(
        "Shapes",
        "rect",
        "shapes",
        "Geometric & callout shapes (hold Shift for 1:1 square/circle)",
        rb._mk_shape_menu,
        fix_w=44,
    )
    rb.mk_tool_group.addButton(rb.btn_mk_shape)
    rb.mk_category_buttons["shapes"] = rb.btn_mk_shape
    rb.grp_mk_tools.content_layout.addWidget(split_shp)

    # Line Split Button
    rb._mk_line_menu = QMenu(rb)
    rb._mk_line_menu_actions: dict[str, QAction] = {}
    rb.mk_line_buttons: dict[str, Any] = {}
    line_specs = [
        ("line", "line_plain", "Straight Line (Shift: 45° snap)"),
        ("arrow", "arrow", "Directional Arrow"),
        ("double_arrow", "line_double_arrow", "Double-Ended Arrow"),
    ]
    rb._mk_line_icon_map = {lid: lico for lid, lico, _ in line_specs}
    for l_id, l_ico, l_lbl in line_specs:
        act = rb._mk_line_menu.addAction(make_wlpg_icon(l_ico, 16), l_lbl)
        act.setCheckable(True)
        act.setChecked(l_id == "arrow")
        act.triggered.connect(lambda _c=False, lid=l_id: rb._on_ribbon_mk_line_chosen(lid))
        rb._mk_line_menu_actions[l_id] = act
    split_line, rb.btn_mk_line, rb.btn_mk_line_drop = rb._make_mk_split_tool_button(
        "Line",
        "arrow",
        "line",
        "Straight line, directional arrow, or double-ended arrow",
        rb._mk_line_menu,
        fix_w=40,
    )
    rb.mk_tool_group.addButton(rb.btn_mk_line)
    rb.mk_category_buttons["line"] = rb.btn_mk_line
    rb.grp_mk_tools.content_layout.addWidget(split_line)

    # Obscure Split Button (Blur Brush / Blur Box / Mosaic Brush / Mosaic Box)
    rb._mk_obscure_menu = QMenu(rb)
    rb._mk_obscure_menu_actions: dict[tuple[str, str], QAction] = {}
    for okind, omode, oico, olbl in [
        ("blur", "brush", "blur", "Blur Brush (Circular)"),
        ("blur", "box", "rect", "Blur Box (Rectangle)"),
        ("pixelate", "brush", "pixelate", "Mosaic Brush (Circular)"),
        ("pixelate", "box", "pixelate", "Mosaic Box (Rectangle)"),
    ]:
        act = rb._mk_obscure_menu.addAction(make_wlpg_icon(oico, 16), olbl)
        act.setCheckable(True)
        act.setChecked(okind == "blur" and omode == "brush")
        act.triggered.connect(
            lambda _c=False, k=okind, m=omode: rb._on_ribbon_mk_obscure_variant(k, m)
        )
        rb._mk_obscure_menu_actions[(okind, omode)] = act
    split_obs, rb.btn_mk_obscure, rb.btn_mk_obscure_drop = rb._make_mk_split_tool_button(
        "Obscure",
        "obscure",
        "obscure",
        "Privacy Blur & Mosaic (Circular brush or box region)",
        rb._mk_obscure_menu,
        fix_w=48,
    )
    rb.mk_tool_group.addButton(rb.btn_mk_obscure)
    rb.mk_category_buttons["obscure"] = rb.btn_mk_obscure
    rb.grp_mk_tools.content_layout.addWidget(split_obs)

    # Stickers Split Button (Visual 4x4 popup gallery — works like Shapes, drag to draw)
    rb._mk_sticker_menu = QMenu(rb)
    rb.mk_sticker_group = QButtonGroup(rb)
    rb.mk_sticker_group.setExclusive(True)
    rb.mk_sticker_buttons: dict[str, QToolButton] = {}
    sticker_specs = RIBBON_STICKER_SPECS
    rb._mk_sticker_icon_map = {sid: sico for sid, _lbl, sico in sticker_specs}
    stk_popup_w = QWidget(rb._mk_sticker_menu)
    stk_popup_grid = QGridLayout(stk_popup_w)
    stk_popup_grid.setContentsMargins(6, 6, 6, 6)
    stk_popup_grid.setSpacing(4)
    for idx, (st_id, st_lbl, st_ico) in enumerate(sticker_specs):
        stb = QToolButton(stk_popup_w)
        stb.setIcon(make_wlpg_icon(st_ico, 24))
        stb.setIconSize(QSize(24, 24))
        stb.setFixedSize(34, 34)
        stb.setCheckable(True)
        stb.setChecked(st_id == rb._mk_active_sticker)
        stb.setCursor(Qt.PointingHandCursor)
        stb.setToolTip(f"{st_lbl} sticker — click & drag on photo to draw")
        stb.clicked.connect(
            lambda _c=False, sid=st_id: (
                rb._mk_sticker_menu.close(),
                rb._on_ribbon_mk_sticker_chosen(sid),
            )
        )
        rb.mk_sticker_group.addButton(stb)
        rb.mk_sticker_buttons[st_id] = stb
        stk_popup_grid.addWidget(stb, idx // 4, idx % 4)
    stk_wa = QWidgetAction(rb._mk_sticker_menu)
    stk_wa.setDefaultWidget(stk_popup_w)
    rb._mk_sticker_menu.addAction(stk_wa)
    split_stk, rb.btn_mk_stickers, rb.btn_mk_stickers_drop = rb._make_mk_split_tool_button(
        "Stickers",
        rb._mk_sticker_icon_map.get(rb._mk_active_sticker, "sticker_smiley"),
        "stickers",
        "Vector stickers — select a sticker and drag on photo to draw",
        rb._mk_sticker_menu,
        fix_w=48,
    )
    rb.mk_tool_group.addButton(rb.btn_mk_stickers)
    rb.mk_category_buttons["stickers"] = rb.btn_mk_stickers
    rb.grp_mk_tools.content_layout.addWidget(split_stk)

    rb.btn_mk_magnify = _make_large_cat("Magnify", "magnify", "magnify", "2-point circular zoom loupe callout", 46)

    # Stamp Split Button (Place / Date / Camera / Watermark — updates Ribbon icon + editable preview box)
    rb._mk_stamp_menu = QMenu(rb)
    rb._mk_stamp_action_group = QActionGroup(rb)
    rb._mk_stamp_action_group.setExclusive(True)
    rb._mk_stamp_menu_actions: dict[str, QAction] = {}
    rb._mk_stamp_icon_map: dict[str, str] = {
        "location": "geotag",
        "date": "calendar",
        "camera": "camera",
        "step_number": "stamp_step",
        "watermark": "stamp",
    }
    rb._mk_stamp_placeholders: dict[str, str] = {
        "location": "Place (GPS)",
        "date": "Date taken",
        "camera": "Camera EXIF",
        "step_number": "1, 2, 3… (auto)",
        "watermark": "Copyright",
    }
    rb.act_mk_stamp_place = rb._mk_stamp_menu.addAction(
        make_wlpg_icon("geotag", 16), "Place (Auto GPS Location)"
    )
    rb.act_mk_stamp_date = rb._mk_stamp_menu.addAction(
        make_wlpg_icon("calendar", 16), "Date Taken"
    )
    rb.act_mk_stamp_cam = rb._mk_stamp_menu.addAction(
        make_wlpg_icon("camera", 16), "Camera & Lens EXIF"
    )
    rb.act_mk_stamp_step = rb._mk_stamp_menu.addAction(
        make_wlpg_icon("stamp_step", 16), "Step Number (1, 2, 3…)"
    )
    rb._mk_stamp_menu.addSeparator()
    rb.act_mk_stamp_wm = rb._mk_stamp_menu.addAction(
        make_wlpg_icon("stamp", 16), "Watermark / Copyright"
    )
    for skind, sact in (
        ("location", rb.act_mk_stamp_place),
        ("date", rb.act_mk_stamp_date),
        ("camera", rb.act_mk_stamp_cam),
        ("step_number", rb.act_mk_stamp_step),
        ("watermark", rb.act_mk_stamp_wm),
    ):
        sact.setCheckable(True)
        sact.setChecked(skind == rb._mk_active_stamp_kind)
        rb._mk_stamp_action_group.addAction(sact)
        rb._mk_stamp_menu_actions[skind] = sact
        sact.triggered.connect(lambda _c=False, k=skind: rb._on_ribbon_mk_stamp_kind_chosen(k))
    split_smp, rb.btn_mk_stamp, rb.btn_mk_stamp_drop = rb._make_mk_split_tool_button(
        "Stamp",
        "stamp",
        "stamp",
        "Auto Place / Date / Camera stamps & custom Watermark (edit text, then click Insert)",
        rb._mk_stamp_menu,
        fix_w=44,
    )
    rb.mk_tool_group.addButton(rb.btn_mk_stamp)
    rb.mk_category_buttons["stamp"] = rb.btn_mk_stamp
    rb.grp_mk_tools.content_layout.addWidget(split_smp)

    # Aliases so existing tool_id queries find the owning large button
    rb.mk_tool_buttons["select"] = rb.btn_mk_select
    rb.mk_tool_buttons["pen"] = rb.btn_mk_pen
    rb.mk_tool_buttons["highlighter"] = rb.btn_mk_pen
    rb.mk_tool_buttons["text"] = rb.btn_mk_text
    for sk in ALL_SHAPE_KINDS:
        rb.mk_tool_buttons[sk] = rb.btn_mk_shape
    for lk in ALL_LINE_KINDS:
        rb.mk_tool_buttons[lk] = rb.btn_mk_line
    rb.mk_tool_buttons["blur"] = rb.btn_mk_obscure
    rb.mk_tool_buttons["pixelate"] = rb.btn_mk_obscure
    rb.mk_tool_buttons["sticker"] = rb.btn_mk_stickers
    rb.mk_tool_buttons["magnify"] = rb.btn_mk_magnify
    rb.mk_tool_buttons["magnifier"] = rb.btn_mk_magnify

    rb.grp_mk_tools.adjust_to_content()
    hbox.addWidget(rb.grp_mk_tools)

    # Group 2: Dynamic Adaptive Contextual Tool Options Card (Clean, spacious sliders — no duplicate grids!)
    rb.grp_mk_options = _RibbonGroupBox("Pen Options", page)
    rb.mk_options_stack = _AdaptiveStackedWidget(rb.grp_mk_options)
    rb.mk_options_stack.setFixedHeight(70)
    rb._mk_option_page_indices: dict[str, int] = {}

    def _make_opt_page() -> tuple[QWidget, QVBoxLayout, QHBoxLayout, QHBoxLayout]:
        pw = QWidget(rb.mk_options_stack)
        pv = QVBoxLayout(pw)
        pv.setContentsMargins(6, 4, 6, 3)
        pv.setSpacing(6)
        r0 = QHBoxLayout()
        r0.setContentsMargins(0, 0, 0, 0)
        r0.setSpacing(5)
        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(5)
        pv.addLayout(r0)
        pv.addLayout(r1)
        return pw, pv, r0, r1

    rb._mk_width_sliders: list[tuple[QSlider, QLabel]] = []
    rb._mk_opacity_sliders: list[tuple[QSlider, QLabel]] = []
    rb._mk_rotation_sliders: list[tuple[QSlider, QLabel, QToolButton]] = []
    rb._mk_option_separators: list[QFrame] = []

    def _make_width_pair(parent_w: QWidget, w_px: int = 104, max_w: int = 150) -> tuple[QSlider, QLabel]:
        sl = QSlider(Qt.Horizontal, parent_w)
        sl.setRange(2, max_w)
        sl.setValue(min(max_w, rb._mk_stroke_width))
        sl.setFixedWidth(w_px)
        sl.setCursor(Qt.SizeHorCursor)
        sl.setToolTip("Adjust size or thickness ([ and ] keys)")
        sl.valueChanged.connect(rb._on_ribbon_mk_width_changed)
        lbl = QLabel(f"{rb._mk_stroke_width}px", parent_w)
        lbl.setFixedWidth(34)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        rb._mk_width_sliders.append((sl, lbl))
        return sl, lbl

    def _make_opacity_pair(parent_w: QWidget, w_px: int = 104) -> tuple[QSlider, QLabel]:
        sl = QSlider(Qt.Horizontal, parent_w)
        sl.setRange(15, 100)
        sl.setValue(int(round(rb._mk_opacity * 100)))
        sl.setFixedWidth(w_px)
        sl.setCursor(Qt.SizeHorCursor)
        sl.setToolTip("Adjust opacity (15%–100%)")
        sl.valueChanged.connect(rb._on_ribbon_mk_opacity_changed)
        lbl = QLabel(f"{int(round(rb._mk_opacity * 100))}%", parent_w)
        lbl.setFixedWidth(34)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        rb._mk_opacity_sliders.append((sl, lbl))
        return sl, lbl

    def _make_rotation_pair(
        parent_w: QWidget,
        w_px: int = 92,
        tip: str = "Adjust rotation angle (-180° to 180°)",
    ) -> tuple[QSlider, QLabel, QToolButton]:
        sl = QSlider(Qt.Horizontal, parent_w)
        sl.setRange(-180, 180)
        sl.setValue(int(round(rb._mk_rotation_deg)))
        sl.setFixedWidth(w_px)
        sl.setCursor(Qt.SizeHorCursor)
        sl.setToolTip(tip)
        sl.valueChanged.connect(lambda v, s=sl: rb._on_ribbon_mk_rotation_slider_value(v, s))
        sl.sliderReleased.connect(lambda s=sl: rb._on_ribbon_mk_rotation_slider_released(s))
        lbl = QLabel("0°", parent_w)
        lbl.setFixedWidth(30)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        rb = QToolButton(parent_w)
        rb.setIcon(make_wlpg_icon("restore", 14))
        rb.setIconSize(QSize(14, 14))
        rb.setFixedSize(22, 22)
        rb.setCursor(Qt.PointingHandCursor)
        rb.setToolTip("Reset rotation angle to 0°")
        rb.clicked.connect(rb.markup_rotation_reset_requested.emit)
        rb._mk_rotation_sliders.append((sl, lbl, rb))
        return sl, lbl, rb

    # --- Card 0: Pen Options (Size 2..150px + Opacity 15..100%) ---
    pg_pen, _, pen_r0, pen_r1 = _make_opt_page()
    sl_pw, lbl_pw = _make_width_pair(pg_pen, 108, 150)
    sl_po, lbl_po = _make_opacity_pair(pg_pen, 108)
    rb.slider_mk_width = sl_pw
    rb.lbl_mk_width_val = lbl_pw
    rb.slider_mk_opacity = sl_po
    rb.lbl_mk_opacity_val = lbl_po
    rb.lbl_mk_size = QLabel("Size:", pg_pen)
    rb.lbl_mk_opacity = QLabel("Opacity:", pg_pen)
    rb.lbl_mk_size.setFixedWidth(50)
    rb.lbl_mk_opacity.setFixedWidth(50)
    pen_r0.addWidget(rb.lbl_mk_size)
    pen_r0.addWidget(sl_pw)
    pen_r0.addWidget(lbl_pw)
    pen_r1.addWidget(rb.lbl_mk_opacity)
    pen_r1.addWidget(sl_po)
    pen_r1.addWidget(lbl_po)
    rb._mk_option_page_indices["pen"] = rb.mk_options_stack.addWidget(pg_pen)

    # --- Card 1: Text Options (Spacious Typography + Size + Rotate; Background lives in its own Ribbon Group!) ---
    pg_txt, txt_v, txt_r0, txt_r1 = _make_opt_page()
    txt_v.setContentsMargins(4, 4, 4, 3)
    txt_r0.setSpacing(3)
    txt_r1.setSpacing(3)
    rb.cmb_mk_font = QComboBox(pg_txt)
    rb.cmb_mk_font.setFixedWidth(116)
    rb.cmb_mk_font.setFixedHeight(23)
    rb.cmb_mk_font.setToolTip("Font family for text callouts")
    font_families = get_markup_font_families()
    rb.cmb_mk_font.addItems(font_families)
    if "Segoe UI" in font_families:
        rb.cmb_mk_font.setCurrentText("Segoe UI")
    rb.cmb_mk_font.currentTextChanged.connect(rb.markup_font_family_changed.emit)

    rb.btn_mk_bold = QToolButton(pg_txt)
    rb.btn_mk_bold.setText("B")
    rb.btn_mk_bold.setCheckable(True)
    rb.btn_mk_bold.setChecked(True)
    rb.btn_mk_bold.setFixedSize(22, 23)
    rb.btn_mk_bold.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_bold.setToolTip("Bold text label")
    rb.btn_mk_bold.toggled.connect(lambda _c: rb._emit_ribbon_mk_text_format())

    rb.btn_mk_italic = QToolButton(pg_txt)
    rb.btn_mk_italic.setText("I")
    rb.btn_mk_italic.setCheckable(True)
    rb.btn_mk_italic.setChecked(False)
    rb.btn_mk_italic.setFixedSize(22, 23)
    rb.btn_mk_italic.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_italic.setToolTip("Italic text label")
    rb.btn_mk_italic.toggled.connect(lambda _c: rb._emit_ribbon_mk_text_format())

    rb.mk_align_group = QButtonGroup(rb)
    rb.mk_align_group.setExclusive(True)
    rb.btn_mk_align_left = QToolButton(pg_txt)
    rb.btn_mk_align_center = QToolButton(pg_txt)
    rb.btn_mk_align_right = QToolButton(pg_txt)
    for al_btn, al_id, al_ico, al_tip in [
        (rb.btn_mk_align_left, "left", "align_left", "Align left inside box"),
        (rb.btn_mk_align_center, "center", "align_center", "Align center inside box"),
        (rb.btn_mk_align_right, "right", "align_right", "Align right inside box"),
    ]:
        al_btn.setIcon(make_wlpg_icon(al_ico, 15))
        al_btn.setIconSize(QSize(15, 15))
        al_btn.setCheckable(True)
        al_btn.setChecked(al_id == "left")
        al_btn.setFixedSize(22, 23)
        al_btn.setCursor(Qt.PointingHandCursor)
        al_btn.setToolTip(al_tip)
        al_btn.clicked.connect(lambda _c=False, aid=al_id: rb._set_ribbon_mk_text_align(aid))
        rb.mk_align_group.addButton(al_btn)

    txt_r0.addWidget(rb.cmb_mk_font)
    txt_r0.addWidget(rb.btn_mk_bold)
    txt_r0.addWidget(rb.btn_mk_italic)
    txt_r0.addSpacing(2)
    txt_r0.addWidget(rb.btn_mk_align_left)
    txt_r0.addWidget(rb.btn_mk_align_center)
    txt_r0.addWidget(rb.btn_mk_align_right)
    txt_r0.addStretch(1)

    rb._mk_text_size_presets: list[int] = [
        12, 14, 16, 18, 21, 24, 28, 32, 36, 42, 48, 56, 64, 72, 80, 88, 96, 104, 120, 144, 168, 192, 240, 288, 360
    ]
    rb.lbl_mk_txt_font = QLabel("Size:", pg_txt)
    rb.lbl_mk_txt_font.setFixedWidth(30)

    size_pill = QFrame(pg_txt)
    size_pill.setObjectName("MarkupTextSizePill")
    size_pill.setFixedHeight(24)
    rb._mk_text_size_pill = size_pill
    size_pill.setStyleSheet(
        "QFrame#MarkupTextSizePill { background: #FFFFFF; border: 1px solid #B8C4D4; border-radius: 6px; }"
        "QFrame#MarkupTextSizePill:hover { border-color: #60A5FA; }"
    )
    sp_h = QHBoxLayout(size_pill)
    sp_h.setContentsMargins(1, 0, 1, 0)
    sp_h.setSpacing(0)

    rb.btn_mk_txt_size_dec = QToolButton(size_pill)
    rb.btn_mk_txt_size_dec.setText("−")
    rb.btn_mk_txt_size_dec.setFixedSize(19, 22)
    rb.btn_mk_txt_size_dec.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_txt_size_dec.setToolTip("Decrease text size")
    rb.btn_mk_txt_size_dec.setStyleSheet(
        "QToolButton { border: none; background: transparent; font-size: 11pt; font-weight: 600; color: #334155; }"
        "QToolButton:hover { background: #E2E8F0; border-radius: 4px; }"
    )
    rb.btn_mk_txt_size_dec.clicked.connect(lambda: rb._step_ribbon_mk_text_size(-1))

    rb.cmb_mk_txt_size = QComboBox(size_pill)
    rb.cmb_mk_txt_size.setEditable(True)
    rb.cmb_mk_txt_size.setInsertPolicy(QComboBox.NoInsert)
    rb.cmb_mk_txt_size.setFixedSize(44, 22)
    rb.cmb_mk_txt_size.setMaxVisibleItems(14)
    rb.cmb_mk_txt_size.setToolTip("Text font size (pt) — click for presets or type any size up to 440")
    for pt in rb._mk_text_size_presets:
        rb.cmb_mk_txt_size.addItem(str(pt), pt)
    init_pt = max(10, int(round(rb._mk_stroke_width * 2.2)))
    rb.cmb_mk_txt_size.setCurrentText(str(init_pt))
    if rb.cmb_mk_txt_size.lineEdit() is not None:
        rb.cmb_mk_txt_size.lineEdit().setAlignment(Qt.AlignCenter)
        rb.cmb_mk_txt_size.lineEdit().editingFinished.connect(rb._on_ribbon_mk_text_size_edited)
    rb.cmb_mk_txt_size.setStyleSheet(
        "QComboBox { border: none; background: transparent; color: #0F172A; "
        "font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; padding: 0 2px 0 2px; }"
        "QComboBox::drop-down { border: none; width: 0px; background: transparent; }"
        "QComboBox::down-arrow { image: none; width: 0px; height: 0px; }"
    )
    rb.cmb_mk_txt_size.activated.connect(rb._on_ribbon_mk_text_size_activated)

    rb.btn_mk_txt_size_inc = QToolButton(size_pill)
    rb.btn_mk_txt_size_inc.setText("+")
    rb.btn_mk_txt_size_inc.setFixedSize(19, 22)
    rb.btn_mk_txt_size_inc.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_txt_size_inc.setToolTip("Increase text size")
    rb.btn_mk_txt_size_inc.setStyleSheet(
        "QToolButton { border: none; background: transparent; font-size: 11pt; font-weight: 600; color: #334155; }"
        "QToolButton:hover { background: #E2E8F0; border-radius: 4px; }"
    )
    rb.btn_mk_txt_size_inc.clicked.connect(lambda: rb._step_ribbon_mk_text_size(+1))

    sp_h.addWidget(rb.btn_mk_txt_size_dec)
    sp_h.addWidget(rb.cmb_mk_txt_size)
    sp_h.addWidget(rb.btn_mk_txt_size_inc)

    rb.cmb_mk_text_style = QComboBox(pg_txt)
    rb.cmb_mk_text_style.setFixedWidth(124)
    rb.cmb_mk_text_style.setFixedHeight(23)
    rb.cmb_mk_text_style.setToolTip("Text style: Pill, Outline, Drop Shadow, or Plain")
    rb.cmb_mk_text_style.addItem(_make_mk_text_style_icon("pill"), "Pill", "pill")
    rb.cmb_mk_text_style.addItem(_make_mk_text_style_icon("outline"), "Outline", "outline")
    rb.cmb_mk_text_style.addItem(_make_mk_text_style_icon("shadow"), "Shadow", "shadow")
    rb.cmb_mk_text_style.addItem(_make_mk_text_style_icon("plain"), "Plain", "plain")
    rb.cmb_mk_text_style.currentIndexChanged.connect(rb._on_ribbon_mk_text_style_changed)
    txt_r1.addWidget(rb.lbl_mk_txt_font)
    txt_r1.addWidget(size_pill)
    txt_r1.addSpacing(6)
    txt_r1.addWidget(rb.cmb_mk_text_style)
    txt_r1.addStretch(1)
    rb._mk_option_page_indices["text"] = rb.mk_options_stack.addWidget(pg_txt)

    # --- Card 2: Shape Options (Balanced 2-column Office layout: Outline+Opacity | Style+Rotate) ---
    pg_shp = QWidget(rb.mk_options_stack)
    shp_outer = QHBoxLayout(pg_shp)
    shp_outer.setContentsMargins(6, 4, 6, 3)
    shp_outer.setSpacing(8)

    shp_left = QVBoxLayout()
    shp_left.setContentsMargins(0, 0, 0, 0)
    shp_left.setSpacing(6)
    shp_lr0 = QHBoxLayout()
    shp_lr0.setContentsMargins(0, 0, 0, 0)
    shp_lr0.setSpacing(4)
    shp_lr1 = QHBoxLayout()
    shp_lr1.setContentsMargins(0, 0, 0, 0)
    shp_lr1.setSpacing(4)
    sl_sw, lbl_sw = _make_width_pair(pg_shp, 72, 64)
    sl_so, lbl_so = _make_opacity_pair(pg_shp, 72)
    rb.lbl_mk_shp_w = QLabel("Outline:", pg_shp)
    rb.lbl_mk_shp_w.setFixedWidth(46)
    rb.lbl_mk_shp_o = QLabel("Opacity:", pg_shp)
    rb.lbl_mk_shp_o.setFixedWidth(46)
    shp_lr0.addWidget(rb.lbl_mk_shp_w)
    shp_lr0.addWidget(sl_sw)
    shp_lr0.addWidget(lbl_sw)
    shp_lr1.addWidget(rb.lbl_mk_shp_o)
    shp_lr1.addWidget(sl_so)
    shp_lr1.addWidget(lbl_so)
    shp_left.addLayout(shp_lr0)
    shp_left.addLayout(shp_lr1)

    shp_sep = QFrame(pg_shp)
    shp_sep.setFixedWidth(1)
    shp_sep.setFixedHeight(50)
    rb._mk_option_separators.append(shp_sep)

    shp_right = QVBoxLayout()
    shp_right.setContentsMargins(0, 0, 0, 0)
    shp_right.setSpacing(6)
    shp_rr0 = QHBoxLayout()
    shp_rr0.setContentsMargins(0, 0, 0, 0)
    shp_rr0.setSpacing(4)
    shp_rr1 = QHBoxLayout()
    shp_rr1.setContentsMargins(0, 0, 0, 0)
    shp_rr1.setSpacing(4)

    rb.lbl_mk_shp_fill = QLabel("Style:", pg_shp)
    rb.lbl_mk_shp_fill.setFixedWidth(40)
    rb.cmb_mk_shape_style = QComboBox(pg_shp)
    rb.cmb_mk_shape_style.setFixedWidth(114)
    rb.cmb_mk_shape_style.setFixedHeight(23)
    rb.cmb_mk_shape_style.setToolTip("Shape style — Fill uses Background colour")
    rb.cmb_mk_shape_style.addItem(_make_mk_shape_style_icon("outline"), "Outline", "outline")
    rb.cmb_mk_shape_style.addItem(_make_mk_shape_style_icon("solid"), "Solid", "solid")
    rb.cmb_mk_shape_style.addItem(_make_mk_shape_style_icon("both"), "Both", "both")
    rb.cmb_mk_shape_style.currentIndexChanged.connect(rb._on_ribbon_mk_shape_style_changed)

    # Hidden compatibility toggle kept synced with cmb_mk_shape_style for tests/menu
    rb.btn_mk_shape_fill = QToolButton(pg_shp)
    rb.btn_mk_shape_fill.setText("Fill")
    rb.btn_mk_shape_fill.setIcon(make_wlpg_icon("fill_bucket", 14))
    rb.btn_mk_shape_fill.setCheckable(True)
    rb.btn_mk_shape_fill.setChecked(False)
    rb.btn_mk_shape_fill.hide()
    rb.btn_mk_shape_fill.toggled.connect(rb._on_ribbon_mk_shape_filled_toggled)

    rb.lbl_mk_shp_dash = QLabel("Line:", pg_shp)
    rb.lbl_mk_shp_dash.setFixedWidth(40)
    rb.cmb_mk_shape_dash = QComboBox(pg_shp)
    rb.cmb_mk_shape_dash.setFixedWidth(114)
    rb.cmb_mk_shape_dash.setFixedHeight(23)
    rb.cmb_mk_shape_dash.setToolTip("Shape border line style (Solid, Outlined, Dashed, Dotted)")
    rb.cmb_mk_shape_dash.addItem(_make_mk_dash_style_icon("solid"), "Solid", "solid")
    rb.cmb_mk_shape_dash.addItem(_make_mk_dash_style_icon("outlined"), "Outlined", "outlined")
    rb.cmb_mk_shape_dash.addItem(_make_mk_dash_style_icon("dashed"), "Dashed", "dashed")
    rb.cmb_mk_shape_dash.addItem(_make_mk_dash_style_icon("dotted"), "Dotted", "dotted")
    rb.cmb_mk_shape_dash.currentIndexChanged.connect(
        lambda _i: rb._on_ribbon_mk_dash_style_changed(str(rb.cmb_mk_shape_dash.currentData() or "solid"))
    )

    shp_rr0.addWidget(rb.lbl_mk_shp_fill)
    shp_rr0.addWidget(rb.cmb_mk_shape_style)
    shp_rr0.addStretch(1)
    shp_rr1.addWidget(rb.lbl_mk_shp_dash)
    shp_rr1.addWidget(rb.cmb_mk_shape_dash)
    shp_rr1.addStretch(1)
    shp_right.addLayout(shp_rr0)
    shp_right.addLayout(shp_rr1)

    shp_outer.addLayout(shp_left)
    shp_outer.addWidget(shp_sep, 0, Qt.AlignVCenter)
    shp_outer.addLayout(shp_right)
    rb._mk_option_page_indices["shapes"] = rb.mk_options_stack.addWidget(pg_shp)

    # --- Card 3: Line Options (Width + Opacity | Line Dash Style) ---
    pg_line = QWidget(rb.mk_options_stack)
    ln_outer = QHBoxLayout(pg_line)
    ln_outer.setContentsMargins(6, 4, 6, 3)
    ln_outer.setSpacing(8)
    ln_left = QVBoxLayout()
    ln_left.setContentsMargins(0, 0, 0, 0)
    ln_left.setSpacing(6)
    ln_r0 = QHBoxLayout()
    ln_r0.setContentsMargins(0, 0, 0, 0)
    ln_r0.setSpacing(4)
    ln_r1 = QHBoxLayout()
    ln_r1.setContentsMargins(0, 0, 0, 0)
    ln_r1.setSpacing(4)
    sl_lw, lbl_lw = _make_width_pair(pg_line, 86, 64)
    sl_lo, lbl_lo = _make_opacity_pair(pg_line, 86)
    rb.lbl_mk_ln_w = QLabel("Width:", pg_line)
    rb.lbl_mk_ln_o = QLabel("Opacity:", pg_line)
    rb.lbl_mk_ln_w.setFixedWidth(48)
    rb.lbl_mk_ln_o.setFixedWidth(48)
    ln_r0.addWidget(rb.lbl_mk_ln_w)
    ln_r0.addWidget(sl_lw)
    ln_r0.addWidget(lbl_lw)
    ln_r1.addWidget(rb.lbl_mk_ln_o)
    ln_r1.addWidget(sl_lo)
    ln_r1.addWidget(lbl_lo)
    ln_left.addLayout(ln_r0)
    ln_left.addLayout(ln_r1)

    ln_sep = QFrame(pg_line)
    ln_sep.setFixedWidth(1)
    ln_sep.setFixedHeight(50)
    rb._mk_option_separators.append(ln_sep)

    ln_right = QVBoxLayout()
    ln_right.setContentsMargins(0, 0, 0, 0)
    ln_right.setSpacing(4)
    rb.lbl_mk_ln_dash = QLabel("Line Style:", pg_line)
    rb.cmb_mk_line_dash = QComboBox(pg_line)
    rb.cmb_mk_line_dash.setFixedWidth(106)
    rb.cmb_mk_line_dash.setFixedHeight(23)
    rb.cmb_mk_line_dash.setToolTip("Line stroke style (Solid, Outlined, Dashed, Dotted)")
    rb.cmb_mk_line_dash.addItem(_make_mk_dash_style_icon("solid"), "Solid", "solid")
    rb.cmb_mk_line_dash.addItem(_make_mk_dash_style_icon("outlined"), "Outlined", "outlined")
    rb.cmb_mk_line_dash.addItem(_make_mk_dash_style_icon("dashed"), "Dashed", "dashed")
    rb.cmb_mk_line_dash.addItem(_make_mk_dash_style_icon("dotted"), "Dotted", "dotted")
    rb.cmb_mk_line_dash.currentIndexChanged.connect(
        lambda _i: rb._on_ribbon_mk_dash_style_changed(str(rb.cmb_mk_line_dash.currentData() or "solid"))
    )
    ln_right.addWidget(rb.lbl_mk_ln_dash)
    ln_right.addWidget(rb.cmb_mk_line_dash)
    ln_right.addStretch(1)

    ln_outer.addLayout(ln_left)
    ln_outer.addWidget(ln_sep, 0, Qt.AlignVCenter)
    ln_outer.addLayout(ln_right)
    rb._mk_option_page_indices["line"] = rb.mk_options_stack.addWidget(pg_line)

    # --- Card 4: Obscure Options (Size hidden in Box mode; Strength always shown) ---
    pg_obs, _, obs_r0, obs_r1 = _make_opt_page()
    sl_ow, lbl_ow = _make_width_pair(pg_obs, 108, 150)
    rb.slider_mk_obs_size = sl_ow
    rb.lbl_mk_obs_sz_val = lbl_ow
    rb.slider_mk_obs_strength = QSlider(Qt.Horizontal, pg_obs)
    rb.slider_mk_obs_strength.setRange(15, 100)
    rb.slider_mk_obs_strength.setValue(rb._mk_obscure_strength)
    rb.slider_mk_obs_strength.setFixedWidth(108)
    rb.slider_mk_obs_strength.setCursor(Qt.SizeHorCursor)
    rb.slider_mk_obs_strength.setToolTip("Adjust blur or mosaic pixelation strength (15%–100%)")
    rb.slider_mk_obs_strength.valueChanged.connect(rb._on_ribbon_mk_obscure_strength_changed)
    rb.lbl_mk_obs_strength_val = QLabel(f"{rb._mk_obscure_strength}%", pg_obs)
    rb.lbl_mk_obs_strength_val.setFixedWidth(34)
    rb.lbl_mk_obs_strength_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    rb.lbl_mk_obs_sz = QLabel("Size:", pg_obs)
    rb.lbl_mk_obs_str = QLabel("Strength:", pg_obs)
    rb.lbl_mk_obs_sz.setFixedWidth(54)
    rb.lbl_mk_obs_str.setFixedWidth(54)
    obs_r0.addWidget(rb.lbl_mk_obs_sz)
    obs_r0.addWidget(sl_ow)
    obs_r0.addWidget(lbl_ow)
    obs_r1.addWidget(rb.lbl_mk_obs_str)
    obs_r1.addWidget(rb.slider_mk_obs_strength)
    obs_r1.addWidget(rb.lbl_mk_obs_strength_val)
    rb._mk_option_page_indices["obscure"] = rb.mk_options_stack.addWidget(pg_obs)

    # --- Card 5: Sticker Options (Opacity; rotation & resizing live on-canvas) ---
    pg_stk, _, stk_r0, stk_r1 = _make_opt_page()
    sl_sto, lbl_sto = _make_opacity_pair(pg_stk, 112)
    rb.lbl_mk_stk_o = QLabel("Opacity:", pg_stk)
    rb.lbl_mk_stk_o.setFixedWidth(50)
    stk_r0.addWidget(rb.lbl_mk_stk_o)
    stk_r0.addWidget(sl_sto)
    stk_r0.addWidget(lbl_sto)
    stk_r0.addStretch(1)
    rb._mk_option_page_indices["stickers"] = rb.mk_options_stack.addWidget(pg_stk)

    # --- Card 6: Magnify Options (Zoom Slider 1.2x..5.0x + Circle Size Slider) ---
    pg_mag, _, mag_r0, mag_r1 = _make_opt_page()
    rb.lbl_mk_mag_zoom = QLabel("Zoom:", pg_mag)
    rb.lbl_mk_mag_zoom.setFixedWidth(46)
    rb.slider_mk_mag_zoom = QSlider(Qt.Horizontal, pg_mag)
    rb.slider_mk_mag_zoom.setRange(12, 50)
    rb.slider_mk_mag_zoom.setValue(int(round(rb._mk_magnifier_zoom * 10)))
    rb.slider_mk_mag_zoom.setFixedWidth(108)
    rb.slider_mk_mag_zoom.setCursor(Qt.SizeHorCursor)
    rb.slider_mk_mag_zoom.setToolTip("Adjust magnifier zoom factor (1.2x – 5.0x, or scroll mouse wheel)")
    rb.slider_mk_mag_zoom.valueChanged.connect(
        lambda v: rb._on_ribbon_mk_magnify_zoom_chosen(round(v / 10.0, 1))
    )
    rb.lbl_mk_mag_zoom_val = QLabel(f"{rb._mk_magnifier_zoom:.1f}x", pg_mag)
    rb.lbl_mk_mag_zoom_val.setFixedWidth(34)
    rb.lbl_mk_mag_zoom_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    mag_r0.addWidget(rb.lbl_mk_mag_zoom)
    mag_r0.addWidget(rb.slider_mk_mag_zoom)
    mag_r0.addWidget(rb.lbl_mk_mag_zoom_val)

    sl_mw, lbl_mw = _make_width_pair(pg_mag, 108, 48)
    sl_mw.setToolTip("Adjust initial magnifier circle & loupe size ([ and ] keys)")
    lbl_mw.setText(f"{int((45 + (min(48, rb._mk_stroke_width) - 2) * 5) * 2)}px")
    rb.slider_mk_mag_size = sl_mw
    rb.lbl_mk_mag_sz_val = lbl_mw
    rb.lbl_mk_mag_sz = QLabel("Size:", pg_mag)
    rb.lbl_mk_mag_sz.setFixedWidth(46)
    rb.lbl_mk_mag_sz.setToolTip("Adjust initial magnifier circle & loupe size")
    mag_r1.addWidget(rb.lbl_mk_mag_sz)
    mag_r1.addWidget(sl_mw)
    mag_r1.addWidget(lbl_mw)
    rb._mk_option_page_indices["magnify"] = rb.mk_options_stack.addWidget(pg_mag)

    # --- Card 7: Watermark & Stamp Options (Place/Date/Camera/Watermark live in Stamp ▾ split menu) ---
    pg_smp, _, smp_r0, smp_r1 = _make_opt_page()
    rb.txt_mk_watermark = QLineEdit(pg_smp)
    rb.txt_mk_watermark.setPlaceholderText("Copyright")
    rb.txt_mk_watermark.setFixedWidth(134)
    rb.txt_mk_watermark.setFixedHeight(23)
    rb.txt_mk_watermark.setToolTip("Edit stamp text before inserting (press Enter or click Insert)")
    saved_wm = str(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("markup/watermark_text", "") or "")
    if saved_wm:
        rb.txt_mk_watermark.setText(saved_wm)

    def _on_stamp_text_edited(txt: str) -> None:
        if getattr(rb, "_mk_active_stamp_kind", "watermark") == "watermark":
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("markup/watermark_text", txt.strip())

    rb.txt_mk_watermark.textChanged.connect(_on_stamp_text_edited)

    def _on_insert_stamp_clicked() -> None:
        kind = getattr(rb, "_mk_active_stamp_kind", "watermark") or "watermark"
        txt_val = rb.txt_mk_watermark.text().strip()
        if kind == "watermark":
            qs = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
            qs.setValue("markup/watermark_text", txt_val)
            qs.sync()
        rb.markup_stamp_requested.emit(kind, txt_val)

    rb._on_insert_mk_stamp = _on_insert_stamp_clicked
    rb.txt_mk_watermark.returnPressed.connect(_on_insert_stamp_clicked)
    rb.btn_mk_stamp_wm = QToolButton(pg_smp)
    rb.btn_mk_stamp_wm.setText("Insert")
    rb.btn_mk_stamp_wm.setIcon(make_wlpg_icon("stamp", 14))
    rb.btn_mk_stamp_wm.setIconSize(QSize(14, 14))
    rb.btn_mk_stamp_wm.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    rb.btn_mk_stamp_wm.setFixedSize(68, 23)
    rb.btn_mk_stamp_wm.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_stamp_wm.setToolTip("Insert the stamp text onto the photo (Enter)")
    rb.btn_mk_stamp_wm.clicked.connect(_on_insert_stamp_clicked)

    rb.cmb_mk_stamp_style = QComboBox(pg_smp)
    rb.cmb_mk_stamp_style.setFixedWidth(120)
    rb.cmb_mk_stamp_style.setFixedHeight(23)
    rb.cmb_mk_stamp_style.setToolTip("Stamp badge style (Pill, Outline, Shadow, Plain)")
    rb.cmb_mk_stamp_style.addItem(_make_mk_text_style_icon("pill"), "Pill", "pill")
    rb.cmb_mk_stamp_style.addItem(_make_mk_text_style_icon("outline"), "Outline", "outline")
    rb.cmb_mk_stamp_style.addItem(_make_mk_text_style_icon("shadow"), "Shadow", "shadow")
    rb.cmb_mk_stamp_style.addItem(_make_mk_text_style_icon("plain"), "Plain", "plain")
    rb.cmb_mk_stamp_style.currentIndexChanged.connect(
        lambda idx: rb.cmb_mk_text_style.setCurrentIndex(idx) if hasattr(rb, "cmb_mk_text_style") else None
    )
    smp_r0.addWidget(rb.txt_mk_watermark)
    smp_r0.addWidget(rb.cmb_mk_stamp_style)
    smp_r0.addWidget(rb.btn_mk_stamp_wm)

    sl_smo, lbl_smo = _make_opacity_pair(pg_smp, 120)
    rb.lbl_mk_smp_op = QLabel("Opacity:", pg_smp)
    rb.lbl_mk_smp_op.setFixedWidth(52)
    smp_r1.addWidget(rb.lbl_mk_smp_op)
    smp_r1.addWidget(sl_smo)
    smp_r1.addWidget(lbl_smo)
    smp_r1.addStretch(1)
    rb._mk_option_page_indices["stamp"] = rb.mk_options_stack.addWidget(pg_smp)

    # --- Card 8: Select Options (Edit Text / Duplicate / Delete; Ctrl+C/V works from any tool) ---
    pg_sel, _, sel_r0, sel_r1 = _make_opt_page()
    rb.btn_mk_sel_edit_text = QToolButton(pg_sel)
    rb.btn_mk_sel_edit_text.setText("Edit Text")
    rb.btn_mk_sel_edit_text.setIcon(make_wlpg_icon("text", 14))
    rb.btn_mk_sel_edit_text.setIconSize(QSize(14, 14))
    rb.btn_mk_sel_edit_text.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    rb.btn_mk_sel_edit_text.setFixedSize(82, 23)
    rb.btn_mk_sel_edit_text.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_sel_edit_text.setToolTip("Edit text of selected Text or Stamp item (or double-click it)")
    rb.btn_mk_sel_edit_text.setEnabled(False)
    rb.btn_mk_sel_edit_text.clicked.connect(rb.markup_edit_text_requested.emit)

    rb.btn_mk_sel_dup = QToolButton(pg_sel)
    rb.btn_mk_sel_dup.setText("Duplicate")
    rb.btn_mk_sel_dup.setIcon(make_wlpg_icon("duplicate", 14))
    rb.btn_mk_sel_dup.setIconSize(QSize(14, 14))
    rb.btn_mk_sel_dup.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    rb.btn_mk_sel_dup.setFixedSize(90, 23)
    rb.btn_mk_sel_dup.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_sel_dup.setToolTip("Duplicate selected markup item (Ctrl+D, or Ctrl+C / Ctrl+V from any tool)")
    rb.btn_mk_sel_dup.setEnabled(False)
    rb.btn_mk_sel_dup.clicked.connect(rb.markup_duplicate_selected_requested.emit)

    rb.btn_mk_sel_delete = QToolButton(pg_sel)
    rb.btn_mk_sel_delete.setText("Delete")
    rb.btn_mk_sel_delete.setIcon(make_wlpg_icon("delete", 14))
    rb.btn_mk_sel_delete.setIconSize(QSize(14, 14))
    rb.btn_mk_sel_delete.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    rb.btn_mk_sel_delete.setFixedSize(74, 23)
    rb.btn_mk_sel_delete.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_sel_delete.setToolTip("Delete selected markup item (Del)")
    rb.btn_mk_sel_delete.setEnabled(False)
    rb.btn_mk_sel_delete.clicked.connect(rb.markup_delete_selected_requested.emit)

    sel_r0.addWidget(rb.btn_mk_sel_edit_text)
    sel_r0.addWidget(rb.btn_mk_sel_dup)
    sel_r0.addStretch(1)

    sel_r1.addWidget(rb.btn_mk_sel_delete)
    sel_r1.addStretch(1)
    rb._mk_option_page_indices["select"] = rb.mk_options_stack.addWidget(pg_sel)

    rb.grp_mk_options.content_layout.addWidget(rb.mk_options_stack)
    hbox.addWidget(rb.grp_mk_options)

    rb._switch_mk_option_card("pen")

    # Group 3: Colours (Dual Picker + 3x6 Larger 18px Swatches + Paint-style Rainbow Colour Wheel)
    rb.grp_mk_colors = _RibbonGroupBox("Colours", page)
    colors_w = QWidget(rb.grp_mk_colors)
    colors_h = QHBoxLayout(colors_w)
    colors_h.setContentsMargins(3, 2, 3, 2)
    colors_h.setSpacing(4)

    rb.mk_color_picker = _PhotoshopColorPickerWidget(colors_w, large=True)
    rb.mk_color_picker.set_primary_color(rb._mk_primary_color)
    rb.mk_color_picker.set_secondary_color(rb._mk_secondary_color)
    rb.mk_color_picker.primary_color_changed.connect(rb._on_ribbon_mk_primary_color)
    rb.mk_color_picker.secondary_color_changed.connect(rb._on_ribbon_mk_secondary_color)
    rb.mk_color_picker.swap_requested.connect(rb._on_ribbon_mk_colors_swapped)
    colors_h.addWidget(rb.mk_color_picker, 0, Qt.AlignVCenter)

    swatches_w = QWidget(colors_w)
    swatches_grid = QGridLayout(swatches_w)
    swatches_grid.setContentsMargins(0, 1, 0, 1)
    swatches_grid.setSpacing(3)
    social_palette = [
        ("#111111", "Black"),
        ("#64748B", "Slate Grey"),
        ("#FFFFFF", "White"),
        ("#E53935", "Red"),
        ("#FB8C00", "Orange"),
        ("#FFB300", "Amber"),
        ("#FFEB3B", "Yellow"),
        ("#8BC34A", "Lime"),
        ("#4CAF50", "Green"),
        ("#009688", "Teal"),
        ("#00BCD4", "Cyan"),
        ("#2196F3", "Sky Blue"),
        ("#3F51B5", "Indigo"),
        ("#8E24AA", "Purple"),
        ("#E91E63", "Pink"),
        ("#F48FB1", "Soft Pink"),
        ("#795548", "Brown"),
        ("TRANSPARENT", "Transparent / None"),
    ]
    rb.mk_swatch_buttons: dict[str, Any] = {}
    for idx, (hex_col, name) in enumerate(social_palette):
        col = QColor(0, 0, 0, 0) if hex_col == "TRANSPARENT" else QColor(hex_col)
        btn_sw = _SwatchButton(col, name, swatches_w, size=18)
        btn_sw.left_clicked.connect(rb._on_ribbon_mk_primary_color)
        btn_sw.right_clicked.connect(rb._on_ribbon_mk_secondary_color)
        swatches_grid.addWidget(btn_sw, idx // 6, idx % 6)
        rb.mk_swatch_buttons[hex_col.upper()] = btn_sw

    colors_h.addWidget(swatches_w, 0, Qt.AlignVCenter)

    # Standalone MS Paint-style Rainbow Colour Wheel with '+' badge
    rb.btn_mk_custom_color = QToolButton(colors_w)
    rb.btn_mk_custom_color.setFixedSize(36, 36)
    rb.btn_mk_custom_color.setIconSize(QSize(32, 32))
    rb.btn_mk_custom_color.setCursor(Qt.PointingHandCursor)
    rb.btn_mk_custom_color.setToolTip(
        "Edit colours (Custom colour picker)\n• Left-click: Primary colour\n• Right-click: Secondary colour"
    )
    rb.btn_mk_custom_color.clicked.connect(rb._pick_ribbon_mk_primary_color)
    rb.btn_mk_custom_color.setContextMenuPolicy(Qt.CustomContextMenu)
    rb.btn_mk_custom_color.customContextMenuRequested.connect(lambda _p: rb._pick_ribbon_mk_secondary_color())
    colors_h.addWidget(rb.btn_mk_custom_color, 0, Qt.AlignVCenter)

    rb.grp_mk_colors.content_layout.addWidget(colors_w)
    rb.grp_mk_colors.adjust_to_content()
    hbox.addWidget(rb.grp_mk_colors)
    rb._update_ribbon_mk_color_indicators()

    # Group 4: Edit (Undo & Clear)
    rb.grp_mk_edit = _RibbonGroupBox("Edit", page)
    rb.btn_mk_undo = rb._make_btn("Undo", "undo", rb.grp_mk_edit, large=True)
    rb.btn_mk_undo.setFixedWidth(42)
    rb.btn_mk_undo.setMinimumWidth(42)
    rb.btn_mk_undo.setToolTip("Undo last markup element (Ctrl+Z)")
    rb.btn_mk_undo.setEnabled(False)
    rb.btn_mk_undo.clicked.connect(rb.markup_undo_requested.emit)

    rb.btn_mk_clear = rb._make_btn("Clear", "eraser", rb.grp_mk_edit, large=True)
    rb.btn_mk_clear.setFixedWidth(42)
    rb.btn_mk_clear.setMinimumWidth(42)
    rb.btn_mk_clear.setToolTip("Clear all annotations from photo")
    rb.btn_mk_clear.clicked.connect(rb.markup_clear_requested.emit)

    rb.grp_mk_edit.content_layout.addWidget(rb.btn_mk_undo)
    rb.grp_mk_edit.content_layout.addWidget(rb.btn_mk_clear)
    rb.grp_mk_edit.adjust_to_content()
    hbox.addWidget(rb.grp_mk_edit)

    # Group 5: Save & Close (Save + Split Save as Copy + Close Markup)
    rb.grp_mk_close = _RibbonGroupBox("Save & Close", page)
    rb.btn_mk_save = rb._make_btn("Save", "save", rb.grp_mk_close, large=True)
    rb.btn_mk_save.setFixedWidth(42)
    rb.btn_mk_save.setMinimumWidth(42)
    rb.btn_mk_save.setToolTip("Save changes to original photo (Ctrl+S)")
    rb.btn_mk_save.clicked.connect(rb.markup_save_requested.emit)

    split_mk_copy, rb.btn_mk_save_copy = rb._make_split_save_copy_button(rb.grp_mk_close)

    rb.btn_mk_close = rb._make_btn("Close\nMarkup", "close_file", rb.grp_mk_close, large=True)
    rb.btn_mk_close.setFixedWidth(48)
    rb.btn_mk_close.setMinimumWidth(48)
    rb.btn_mk_close.setToolTip("Finish markup session (Esc)")
    rb.btn_mk_close.clicked.connect(rb.markup_close_requested.emit)

    rb.grp_mk_close.content_layout.addWidget(rb.btn_mk_save)
    rb.grp_mk_close.content_layout.addWidget(split_mk_copy)
    rb.grp_mk_close.content_layout.addWidget(rb.btn_mk_close)
    rb.grp_mk_close.adjust_to_content()
    hbox.addWidget(rb.grp_mk_close)

    hbox.addStretch(1)
    if not getattr(rb, "_defer_stylesheet", False):
        rb._apply_markup_tab_theme(getattr(rb, "_dark_mode", False))
    return page


def _switch_mk_option_card(rb: Any, cat_id: str) -> None:
    titles = {
        "select": "Select Options",
        "pen": "Pen Options",
        "text": "Text",
        "shapes": "Shape Options",
        "line": "Line Options",
        "obscure": "Obscure Options",
        "stickers": "Sticker Options",
        "magnify": "Magnify Options",
        "stamp": "Watermark & Stamp",
    }
    idx = getattr(rb, "_mk_option_page_indices", {}).get(cat_id, 0)
    if hasattr(rb, "mk_options_stack"):
        rb.mk_options_stack.setCurrentIndex(idx)
        cur_wgt = rb.mk_options_stack.currentWidget()
        if cur_wgt is not None:
            lay = cur_wgt.layout()
            if lay is not None:
                lay.invalidate()
                lay.activate()
            target_w = max(120, cur_wgt.sizeHint().width())
            rb.mk_options_stack.setFixedWidth(target_w)
        rb.mk_options_stack.updateGeometry()
    if hasattr(rb, "grp_mk_options"):
        rb.grp_mk_options.setTitle(titles.get(cat_id, "Tool Options"))
        rb.grp_mk_options.adjust_to_content()
    if hasattr(rb, "grp_mk_text_bg"):
        rb.grp_mk_text_bg.setVisible(cat_id == "text")
        if cat_id == "text":
            rb.grp_mk_text_bg.adjust_to_content()
    btn = getattr(rb, "mk_category_buttons", {}).get(cat_id)
    if btn is not None and not btn.isChecked():
        btn.blockSignals(True)
        btn.setChecked(True)
        btn.blockSignals(False)


def _on_ribbon_mk_category_clicked(rb: Any, cat_id: str) -> None:
    rb._switch_mk_option_card(cat_id)
    if cat_id == "select":
        rb._mk_active_tool = "select"
        rb.markup_tool_changed.emit("select")
    elif cat_id == "pen":
        rb._mk_active_tool = "pen"
        rb.markup_tool_changed.emit("pen")
    elif cat_id == "text":
        rb._mk_active_tool = "text"
        rb.markup_tool_changed.emit("text")
    elif cat_id == "shapes":
        rb._mk_active_tool = rb._mk_active_shape
        rb.markup_tool_changed.emit(rb._mk_active_shape)
    elif cat_id == "line":
        rb._mk_active_tool = rb._mk_line_style
        rb.markup_tool_changed.emit(rb._mk_line_style)
    elif cat_id == "obscure":
        rb._mk_active_tool = rb._mk_obscure_kind
        rb.markup_tool_changed.emit(rb._mk_obscure_kind)
        rb.markup_obscure_mode_changed.emit(rb._mk_obscure_mode)
    elif cat_id == "stickers":
        rb._mk_active_tool = "sticker"
        rb.markup_sticker_requested.emit(rb._mk_active_sticker)
        rb.markup_tool_changed.emit("sticker")
    elif cat_id == "magnify":
        rb._mk_active_tool = "magnify"
        rb.markup_tool_changed.emit("magnify")
    elif cat_id == "stamp":
        rb._mk_active_tool = "text"
        rb.markup_stamp_kind_selected.emit(getattr(rb, "_mk_active_stamp_kind", "watermark"))


def _on_ribbon_mk_stamp_kind_chosen(rb: Any, stamp_kind: str) -> None:
    kind = (stamp_kind or "watermark").strip().lower()
    if kind not in ("location", "date", "camera", "step_number", "watermark"):
        kind = "watermark"
    rb._mk_active_stamp_kind = kind
    act = getattr(rb, "_mk_stamp_menu_actions", {}).get(kind)
    if act is not None and not act.isChecked():
        act.blockSignals(True)
        act.setChecked(True)
        act.blockSignals(False)
    ico_kind = getattr(rb, "_mk_stamp_icon_map", {}).get(kind, "stamp")
    if hasattr(rb, "btn_mk_stamp"):
        rb.btn_mk_stamp._icon_kind = ico_kind
        rb.btn_mk_stamp.setIcon(make_wlpg_icon(ico_kind, 28))
    if hasattr(rb, "btn_mk_stamp_wm"):
        rb.btn_mk_stamp_wm.setIcon(make_wlpg_icon(ico_kind, 14))
    if hasattr(rb, "txt_mk_watermark"):
        rb.txt_mk_watermark.setPlaceholderText(
            getattr(rb, "_mk_stamp_placeholders", {}).get(kind, "Copyright")
        )
    rb._switch_mk_option_card("stamp")
    rb.markup_stamp_kind_selected.emit(kind)


def set_markup_stamp_preview_text(rb: Any, text: str) -> None:
    """Populates the editable Stamp text box without overwriting saved watermark QSettings."""
    val = str(text or "")
    rb._pending_markup_stamp_text = val
    if getattr(rb, "tab_markup", None) is None:
        return
    if hasattr(rb, "txt_mk_watermark"):
        rb.txt_mk_watermark.blockSignals(True)
        rb.txt_mk_watermark.setText(val)
        rb.txt_mk_watermark.blockSignals(False)


def _apply_ribbon_mk_pen_preset(rb: Any, opacity: float, width: int) -> None:
    rb._mk_active_tool = "pen"
    rb.markup_tool_changed.emit("pen")
    rb._on_ribbon_mk_width_changed(width)
    rb._on_ribbon_mk_opacity_changed(int(round(opacity * 100)))


def _on_ribbon_mk_sticker_chosen(rb: Any, sticker_id: str) -> None:
    from src.ui.markup_overlay import ALL_STICKER_IDS

    sid = (sticker_id or "smiley").strip().lower()
    if sid not in ALL_STICKER_IDS:
        return
    rb._mk_active_sticker = sid
    rb._mk_active_tool = "sticker"
    stb = getattr(rb, "mk_sticker_buttons", {}).get(sid)
    if stb is not None:
        stb.blockSignals(True)
        stb.setChecked(True)
        stb.blockSignals(False)
    ico_kind = getattr(rb, "_mk_sticker_icon_map", {}).get(sid, f"sticker_{sid}")
    if hasattr(rb, "btn_mk_stickers"):
        rb.btn_mk_stickers._icon_kind = ico_kind
        rb.btn_mk_stickers.setIcon(make_wlpg_icon(ico_kind, 28))
    rb._switch_mk_option_card("stickers")
    rb.markup_sticker_requested.emit(sid)


def _on_ribbon_mk_shape_chosen(rb: Any, shape_id: str) -> None:
    from src.ui.markup_overlay import ALL_SHAPE_KINDS

    if shape_id in ALL_SHAPE_KINDS:
        rb._mk_active_shape = shape_id
        rb._mk_active_tool = shape_id
        sb = getattr(rb, "mk_shape_buttons", {}).get(shape_id)
        if sb is not None:
            sb.blockSignals(True)
            sb.setChecked(True)
            sb.blockSignals(False)
        for s_id, act in getattr(rb, "_mk_shape_menu_actions", {}).items():
            act.setChecked(s_id == shape_id)
        ico_kind = getattr(rb, "_mk_shape_icon_map", {}).get(shape_id, "rect")
        if hasattr(rb, "btn_mk_shape"):
            rb.btn_mk_shape._icon_kind = ico_kind
            rb.btn_mk_shape.setIcon(make_wlpg_icon(ico_kind, 28))
        rb._switch_mk_option_card("shapes")
        rb.markup_shape_changed.emit(shape_id)


def _on_ribbon_mk_shape_style_changed(rb: Any, _idx: int) -> None:
    if not hasattr(rb, "cmb_mk_shape_style"):
        return
    mode = str(rb.cmb_mk_shape_style.currentData() or "outline")
    if mode == "outline":
        if rb._mk_stroke_width <= 0:
            rb._on_ribbon_mk_width_changed(4)
        rb._on_ribbon_mk_shape_filled_toggled(False)
    elif mode == "both":
        if rb._mk_stroke_width <= 0:
            rb._on_ribbon_mk_width_changed(4)
        rb._on_ribbon_mk_shape_filled_toggled(True)
    elif mode == "solid":
        rb._on_ribbon_mk_shape_filled_toggled(True)
        rb.markup_stroke_width_changed.emit(0)


def _on_ribbon_mk_shape_filled_toggled(rb: Any, checked: bool) -> None:
    rb._mk_shape_filled = bool(checked)
    if hasattr(rb, "btn_mk_shape_fill") and rb.btn_mk_shape_fill.isChecked() != rb._mk_shape_filled:
        rb.btn_mk_shape_fill.blockSignals(True)
        rb.btn_mk_shape_fill.setChecked(rb._mk_shape_filled)
        rb.btn_mk_shape_fill.blockSignals(False)
    if hasattr(rb, "_act_mk_shape_fill_menu") and rb._act_mk_shape_fill_menu.isChecked() != rb._mk_shape_filled:
        rb._act_mk_shape_fill_menu.blockSignals(True)
        rb._act_mk_shape_fill_menu.setChecked(rb._mk_shape_filled)
        rb._act_mk_shape_fill_menu.blockSignals(False)
    if hasattr(rb, "cmb_mk_shape_style"):
        cur_mode = str(rb.cmb_mk_shape_style.currentData() or "outline")
        if rb._mk_shape_filled and cur_mode == "outline":
            rb.cmb_mk_shape_style.blockSignals(True)
            idx_both = rb.cmb_mk_shape_style.findData("both")
            rb.cmb_mk_shape_style.setCurrentIndex(idx_both if idx_both >= 0 else 2)
            rb.cmb_mk_shape_style.blockSignals(False)
        elif not rb._mk_shape_filled and cur_mode != "outline":
            rb.cmb_mk_shape_style.blockSignals(True)
            rb.cmb_mk_shape_style.setCurrentIndex(0)
            rb.cmb_mk_shape_style.blockSignals(False)
    rb.markup_shape_filled_changed.emit(rb._mk_shape_filled)


def _on_ribbon_mk_dash_style_changed(rb: Any, dash_style: str) -> None:
    norm = (dash_style or "solid").strip().lower()
    if norm not in ("solid", "outlined", "dashed", "dotted"):
        norm = "solid"
    rb._mk_dash_style = norm
    for attr in ("cmb_mk_shape_dash", "cmb_mk_line_dash"):
        cmb = getattr(rb, attr, None)
        if cmb is not None:
            idx = cmb.findData(norm)
            if idx >= 0 and cmb.currentIndex() != idx:
                cmb.blockSignals(True)
                cmb.setCurrentIndex(idx)
                cmb.blockSignals(False)
    rb.markup_dash_style_changed.emit(norm)


def _on_ribbon_mk_line_chosen(rb: Any, line_id: str) -> None:
    from src.ui.markup_overlay import ALL_LINE_KINDS

    if line_id in ALL_LINE_KINDS:
        rb._mk_line_style = line_id
        rb._mk_active_tool = line_id
        for l_id, act in getattr(rb, "_mk_line_menu_actions", {}).items():
            act.setChecked(l_id == line_id)
        ico_kind = getattr(rb, "_mk_line_icon_map", {}).get(line_id, "arrow")
        if hasattr(rb, "btn_mk_line"):
            rb.btn_mk_line._icon_kind = ico_kind
            rb.btn_mk_line.setIcon(make_wlpg_icon(ico_kind, 28))
        rb._switch_mk_option_card("line")
        rb.markup_line_style_changed.emit(line_id)
        rb.markup_tool_changed.emit(line_id)


def _sync_mk_obscure_size_visibility(rb: Any) -> None:
    is_brush = getattr(rb, "_mk_obscure_mode", "brush") == "brush"
    for attr in ("lbl_mk_obs_sz", "slider_mk_obs_size", "lbl_mk_obs_sz_val"):
        w = getattr(rb, attr, None)
        if w is not None:
            w.setVisible(is_brush)


def _on_ribbon_mk_obscure_variant(rb: Any, kind: str, mode: str) -> None:
    if kind in ("blur", "pixelate") and mode in ("brush", "box"):
        rb._mk_obscure_kind = kind
        rb._mk_obscure_mode = mode
        rb._mk_active_tool = kind
        for (k, m), act in getattr(rb, "_mk_obscure_menu_actions", {}).items():
            act.setChecked(k == kind and m == mode)
        if hasattr(rb, "btn_mk_obscure"):
            ico_k = "blur" if kind == "blur" else "pixelate"
            rb.btn_mk_obscure._icon_kind = ico_k
            rb.btn_mk_obscure.setIcon(make_wlpg_icon(ico_k, 28))
        rb._sync_mk_obscure_size_visibility()
        rb._switch_mk_option_card("obscure")
        rb.markup_obscure_mode_changed.emit(mode)
        rb.markup_tool_changed.emit(kind)


def _on_ribbon_mk_obscure_kind(rb: Any, kind: str) -> None:
    rb._on_ribbon_mk_obscure_variant(kind, rb._mk_obscure_mode)


def _on_ribbon_mk_obscure_mode(rb: Any, mode: str) -> None:
    rb._on_ribbon_mk_obscure_variant(rb._mk_obscure_kind, mode)


def _on_ribbon_mk_obscure_strength_changed(rb: Any, val: int) -> None:
    clamped = max(15, min(100, int(val)))
    rb._mk_obscure_strength = clamped
    if hasattr(rb, "lbl_mk_obs_strength_val"):
        rb.lbl_mk_obs_strength_val.setText(f"{clamped}%")
    rb.markup_obscure_strength_changed.emit(clamped)


def _on_ribbon_mk_magnify_zoom_chosen(rb: Any, zoom_val: float) -> None:
    clamped = max(1.2, min(5.0, round(float(zoom_val), 1)))
    rb._mk_magnifier_zoom = clamped
    if hasattr(rb, "lbl_mk_mag_zoom_val"):
        rb.lbl_mk_mag_zoom_val.setText(f"{clamped:.1f}x")
    if hasattr(rb, "slider_mk_mag_zoom"):
        sv = int(round(clamped * 10))
        if rb.slider_mk_mag_zoom.value() != sv:
            rb.slider_mk_mag_zoom.blockSignals(True)
            rb.slider_mk_mag_zoom.setValue(sv)
            rb.slider_mk_mag_zoom.blockSignals(False)
    rb.markup_magnifier_zoom_changed.emit(rb._mk_magnifier_zoom)


def _on_ribbon_mk_rotation_slider_value(rb: Any, deg_val: int, src_slider: QSlider | None = None) -> None:
    clamped = max(-180, min(180, int(round(float(deg_val)))))
    rb._mk_rotation_deg = float(clamped)
    txt = f"{clamped}°" if clamped != 0 else "0°"
    for sl, lbl, _rst in getattr(rb, "_mk_rotation_sliders", []):
        if sl is not src_slider and sl.value() != clamped:
            sl.blockSignals(True)
            sl.setValue(clamped)
            sl.blockSignals(False)
        lbl.setText(txt)
    if src_slider is not None and src_slider.isSliderDown():
        rb.markup_rotation_preview_changed.emit(rb._mk_rotation_deg)
    else:
        rb.markup_rotation_changed.emit(rb._mk_rotation_deg)


def _on_ribbon_mk_rotation_slider_released(rb: Any, src_slider: QSlider) -> None:
    clamped = max(-180, min(180, int(src_slider.value())))
    rb._mk_rotation_deg = float(clamped)
    rb.markup_rotation_changed.emit(rb._mk_rotation_deg)


def _on_ribbon_mk_rotation_changed(rb: Any, deg_val: int) -> None:
    rb._on_ribbon_mk_rotation_slider_value(deg_val, None)


def _apply_ribbon_mk_text_pt(rb: Any, pt: int) -> None:
    clamped_pt = max(10, min(440, int(pt)))
    sw = max(2, min(200, int(round(clamped_pt / 2.2))))
    if hasattr(rb, "cmb_mk_txt_size"):
        rb.cmb_mk_txt_size.blockSignals(True)
        rb.cmb_mk_txt_size.setCurrentText(str(clamped_pt))
        rb.cmb_mk_txt_size.blockSignals(False)
    rb._on_ribbon_mk_width_changed(sw, keep_txt_pt=clamped_pt)


def _step_ribbon_mk_text_size(rb: Any, delta: int) -> None:
    presets = getattr(rb, "_mk_text_size_presets", [12, 16, 24, 36, 48, 72, 96, 144, 240])
    try:
        cur = int(round(float(rb.cmb_mk_txt_size.currentText().strip())))
    except Exception:
        cur = max(10, int(round(rb._mk_stroke_width * 2.2)))
    if delta > 0:
        nxt = next((p for p in presets if p > cur), min(440, cur + 16))
    else:
        nxt = next((p for p in reversed(presets) if p < cur), max(10, cur - 4))
    rb._apply_ribbon_mk_text_pt(nxt)


def _on_ribbon_mk_text_size_activated(rb: Any, idx: int) -> None:
    if not hasattr(rb, "cmb_mk_txt_size"):
        return
    pt = rb.cmb_mk_txt_size.itemData(idx)
    if pt is not None:
        rb._apply_ribbon_mk_text_pt(int(pt))


def _on_ribbon_mk_text_size_edited(rb: Any) -> None:
    if not hasattr(rb, "cmb_mk_txt_size"):
        return
    txt = rb.cmb_mk_txt_size.currentText().strip()
    try:
        pt = int(round(float(txt)))
    except ValueError:
        pt = max(10, int(round(rb._mk_stroke_width * 2.2)))
    rb._apply_ribbon_mk_text_pt(pt)


def _on_ribbon_mk_width_changed(rb: Any, val: int, *, keep_txt_pt: int | None = None) -> None:
    clamped = max(2, min(200, int(val)))
    rb._mk_stroke_width = clamped
    mag_lbl = getattr(rb, "lbl_mk_mag_sz_val", None)
    for sl, lbl in getattr(rb, "_mk_width_sliders", []):
        sl_val = min(sl.maximum(), clamped)
        if sl.value() != sl_val:
            sl.blockSignals(True)
            sl.setValue(sl_val)
            sl.blockSignals(False)
        if lbl is mag_lbl:
            lbl.setText(f"{int((45 + (sl_val - 2) * 5) * 2)}px")
        else:
            lbl.setText(f"{sl_val}px")
    if hasattr(rb, "cmb_mk_txt_size"):
        pt_val = keep_txt_pt if keep_txt_pt is not None else max(10, int(round(clamped * 2.2)))
        rb.cmb_mk_txt_size.blockSignals(True)
        rb.cmb_mk_txt_size.setCurrentText(str(pt_val))
        rb.cmb_mk_txt_size.blockSignals(False)
    rb.markup_stroke_width_changed.emit(clamped)


def _on_ribbon_mk_opacity_changed(rb: Any, val: int) -> None:
    clamped = max(15, min(100, int(val)))
    rb._mk_opacity = round(clamped / 100.0, 2)
    for sl, lbl in getattr(rb, "_mk_opacity_sliders", []):
        if sl.value() != clamped:
            sl.blockSignals(True)
            sl.setValue(clamped)
            sl.blockSignals(False)
        lbl.setText(f"{clamped}%")
    rb.markup_opacity_changed.emit(rb._mk_opacity)


def _on_ribbon_mk_bg_opacity_changed(rb: Any, val: int) -> None:
    clamped = max(0, min(100, int(val)))
    rb._mk_bg_opacity = round(clamped / 100.0, 2)
    if hasattr(rb, "lbl_mk_bg_opacity_val"):
        rb.lbl_mk_bg_opacity_val.setText(f"{clamped}%")
    rb.markup_bg_opacity_changed.emit(rb._mk_bg_opacity)


def _on_ribbon_mk_text_style_changed(rb: Any, _idx: int) -> None:
    if hasattr(rb, "cmb_mk_text_style"):
        style = str(rb.cmb_mk_text_style.currentData() or "pill")
        rb.markup_text_style_changed.emit(style)


def _set_ribbon_mk_text_align(rb: Any, align_id: str) -> None:
    norm = (align_id or "left").strip().lower()
    if norm not in ("left", "center", "right"):
        norm = "left"
    rb._mk_text_align = norm
    for a_name, attr in (("left", "btn_mk_align_left"), ("center", "btn_mk_align_center"), ("right", "btn_mk_align_right")):
        ab = getattr(rb, attr, None)
        if ab is not None:
            ab.blockSignals(True)
            ab.setChecked(a_name == norm)
            ab.blockSignals(False)
    rb.markup_text_align_changed.emit(norm)


def _emit_ribbon_mk_text_format(rb: Any) -> None:
    is_b = bool(rb.btn_mk_bold.isChecked()) if hasattr(rb, "btn_mk_bold") else True
    is_i = bool(rb.btn_mk_italic.isChecked()) if hasattr(rb, "btn_mk_italic") else False
    rb.markup_text_format_changed.emit(is_b, is_i)


def _on_ribbon_mk_primary_color(rb: Any, col: QColor) -> None:
    if not col.isValid():
        return
    rb._mk_primary_color = QColor(col)
    if hasattr(rb, "mk_color_picker"):
        rb.mk_color_picker.blockSignals(True)
        rb.mk_color_picker.set_primary_color(col)
        rb.mk_color_picker.blockSignals(False)
    rb._update_ribbon_mk_color_indicators()
    rb.markup_primary_color_changed.emit(QColor(col))


def _on_ribbon_mk_secondary_color(rb: Any, col: QColor) -> None:
    if not col.isValid():
        return
    rb._mk_secondary_color = QColor(col)
    if hasattr(rb, "mk_color_picker"):
        rb.mk_color_picker.blockSignals(True)
        rb.mk_color_picker.set_secondary_color(col)
        rb.mk_color_picker.blockSignals(False)
    if hasattr(rb, "btn_mk_pill_bg"):
        rb.btn_mk_pill_bg.blockSignals(True)
        rb.btn_mk_pill_bg.setChecked(col.alpha() > 0)
        rb.btn_mk_pill_bg.blockSignals(False)
    rb._update_ribbon_mk_color_indicators()
    rb.markup_secondary_color_changed.emit(QColor(col))


def _on_ribbon_mk_colors_swapped(rb: Any) -> None:
    if hasattr(rb, "mk_color_picker"):
        rb._mk_primary_color = QColor(rb.mk_color_picker.primary_color)
        rb._mk_secondary_color = QColor(rb.mk_color_picker.secondary_color)
    if hasattr(rb, "btn_mk_pill_bg"):
        rb.btn_mk_pill_bg.blockSignals(True)
        rb.btn_mk_pill_bg.setChecked(rb._mk_secondary_color.alpha() > 0)
        rb.btn_mk_pill_bg.blockSignals(False)
    rb._update_ribbon_mk_color_indicators()
    rb.markup_colors_swapped.emit(QColor(rb._mk_primary_color), QColor(rb._mk_secondary_color))


def _pick_ribbon_mk_primary_color(rb: Any) -> None:
    col = QColorDialog.getColor(rb._mk_primary_color, rb, "Select Primary (Foreground) Color")
    if col.isValid():
        rb._on_ribbon_mk_primary_color(col)


def _pick_ribbon_mk_secondary_color(rb: Any) -> None:
    col = QColorDialog.getColor(rb._mk_secondary_color, rb, "Select Secondary (Background) Color")
    if col.isValid():
        rb._on_ribbon_mk_secondary_color(col)


def _update_ribbon_mk_color_indicators(rb: Any) -> None:
    if not hasattr(rb, "mk_swatch_buttons"):
        return
    p_hex = rb._mk_primary_color.name().upper()
    s_hex = rb._mk_secondary_color.name().upper()
    for hex_col, btn in rb.mk_swatch_buttons.items():
        if getattr(btn, "is_transparent", False):
            is_p = rb._mk_primary_color.alpha() == 0
            is_s = rb._mk_secondary_color.alpha() == 0
            btn.setText("•" if is_p else ("◦" if is_s else ""))
            btn.update()
            continue
        is_p = hex_col == p_hex and rb._mk_primary_color.alpha() != 0
        is_s = hex_col == s_hex and rb._mk_secondary_color.alpha() != 0
        if is_p and is_s:
            btn.setText("•")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; color: #00FFCC; font-weight: 900; "
                f"font-size: 13px; border: 2px solid #005FB8; border-radius: 9px; padding-bottom: 2px; }}"
            )
        elif is_p:
            dot_color = "#FFFFFF" if QColor(hex_col).lightness() < 140 else "#000000"
            btn.setText("•")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; color: {dot_color}; font-weight: 900; "
                f"font-size: 13px; border: 2px solid #005FB8; border-radius: 9px; padding-bottom: 2px; }}"
            )
        elif is_s:
            dot_color = "#FFFFFF" if QColor(hex_col).lightness() < 140 else "#000000"
            btn.setText("○")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; color: {dot_color}; font-weight: bold; "
                f"font-size: 10px; border: 2px dashed #334155; border-radius: 9px; padding-bottom: 1px; }}"
            )
        else:
            if hex_col == "#FFFFFF":
                border_col = "#999999"
            elif getattr(rb, "_dark_mode", False):
                border_col = "#64748B"
            else:
                border_col = hex_col
            btn.setText("")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; border: 1px solid {border_col}; border-radius: 9px; }}"
                f"QPushButton:hover {{ border: 2px solid #005FB8; }}"
            )


def _apply_markup_tab_theme(rb: Any, is_dark: bool) -> None:
    if getattr(rb, "tab_markup", None) is None:
        return
    icons_posix = get_icons_dir().as_posix()
    arrow_svg = (
        f"{icons_posix}/arrow_dropdown_mini_dark.svg"
        if is_dark
        else f"{icons_posix}/arrow_dropdown_mini.svg"
    )
    from src.ui.theme_tokens import build_combobox_qss

    cmb_qss = build_combobox_qss(is_dark, compact=True)
    if is_dark:
        view_qss = (
            "QAbstractItemView { background-color: #1B1E24; color: #E2E8F0; "
            "selection-background-color: #2563EB; selection-color: #FFFFFF; outline: none; }"
        )
        edit_qss = (
            "QLineEdit { background: #252B36; color: #F1F5F9; border: 1px solid #475569; "
            "border-radius: 4px; padding: 1px 7px; font-family: 'Segoe UI'; font-size: 8.5pt; }"
            "QLineEdit:focus { border-color: #3B82F6; }"
        )
        btn_qss = (
            "QToolButton { background: #262C36; color: #E2E8F0; border: 1px solid #3E4756; "
            "border-radius: 4px; padding: 1px 6px; font-family: 'Segoe UI'; font-size: 8.5pt; }"
            "QToolButton:hover { background: #313946; border-color: #60A5FA; }"
            "QToolButton:checked { background: #1E3A5F; border-color: #3B82F6; color: #FFFFFF; }"
            "QToolButton:disabled { color: #64748B; background: #1E222A; border-color: #2E3440; }"
        )
        lbl_qss = "QLabel { color: #D8E0EA; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent; }"
    else:
        view_qss = (
            "QAbstractItemView { background-color: #FFFFFF; color: #1E293B; "
            "selection-background-color: #E4F0FC; selection-color: #0F172A; outline: none; }"
        )
        edit_qss = (
            "QLineEdit { background: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 1px 7px; font-family: 'Segoe UI'; font-size: 8.5pt; }"
            "QLineEdit:focus { border-color: #2563EB; }"
        )
        btn_qss = (
            "QToolButton { background: #F8FAFC; color: #1E395B; border: 1px solid #CBD5E1; "
            "border-radius: 4px; padding: 1px 6px; font-family: 'Segoe UI'; font-size: 8.5pt; }"
            "QToolButton:hover { background: #E4F0FC; border-color: #7BA7C9; }"
            "QToolButton:checked { background: #CBE2F8; border-color: #3388E8; color: #0E294B; }"
            "QToolButton:disabled { color: #94A3B8; background: #F1F5F9; border-color: #CBD5E1; }"
        )
        lbl_qss = "QLabel { color: #1E395B; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent; }"
    for cmb_attr, min_popup_w in (
        ("cmb_mk_font", 148),
        ("cmb_mk_text_style", 124),
        ("cmb_mk_stamp_style", 118),
        ("cmb_mk_shape_style", 132),
        ("cmb_mk_shape_dash", 118),
        ("cmb_mk_line_dash", 114),
    ):
        cmb = getattr(rb, cmb_attr, None)
        if cmb is not None:
            cmb.setStyleSheet(cmb_qss)
            if cmb.view() is not None:
                cmb.view().setStyleSheet(view_qss)
                cmb.view().setMinimumWidth(max(min_popup_w, cmb.width()))
    for cmb_attr in ("cmb_mk_text_style", "cmb_mk_stamp_style"):
        cmb = getattr(rb, cmb_attr, None)
        if cmb is not None:
            for idx, sk in enumerate(("pill", "outline", "shadow", "plain")):
                if idx < cmb.count():
                    cmb.setItemIcon(idx, _make_mk_text_style_icon(sk, is_dark))
    if hasattr(rb, "cmb_mk_shape_style"):
        for idx, sk in enumerate(("outline", "solid", "both")):
            if idx < rb.cmb_mk_shape_style.count():
                rb.cmb_mk_shape_style.setItemIcon(idx, _make_mk_shape_style_icon(sk, is_dark))
    for cmb_attr in ("cmb_mk_shape_dash", "cmb_mk_line_dash"):
        cmb = getattr(rb, cmb_attr, None)
        if cmb is not None:
            for idx, dk in enumerate(("solid", "outlined", "dashed", "dotted")):
                if idx < cmb.count():
                    cmb.setItemIcon(idx, _make_mk_dash_style_icon(dk, is_dark))
    if hasattr(rb, "txt_mk_watermark"):
        rb.txt_mk_watermark.setStyleSheet(edit_qss)
    for lbl_attr in (
        "lbl_mk_size", "lbl_mk_width_val", "lbl_mk_opacity", "lbl_mk_opacity_val",
        "lbl_mk_txt_font", "lbl_mk_txt_rot", "lbl_mk_txt_bg_op", "lbl_mk_bg_opacity_val",
        "lbl_mk_shp_w", "lbl_mk_shp_o", "lbl_mk_shp_fill", "lbl_mk_shp_dash",
        "lbl_mk_ln_w", "lbl_mk_ln_o", "lbl_mk_ln_dash", "lbl_mk_obs_sz", "lbl_mk_obs_str",
        "lbl_mk_obs_strength_val", "lbl_mk_stk_o", "lbl_mk_stk_r",
        "lbl_mk_mag_zoom", "lbl_mk_mag_zoom_val", "lbl_mk_mag_sz", "lbl_mk_smp_op", "lbl_mk_sel_r",
    ):
        lbl = getattr(rb, lbl_attr, None)
        if lbl is not None:
            lbl.setStyleSheet(lbl_qss)
    for sep in getattr(rb, "_mk_option_separators", []):
        sep.setStyleSheet(f"background: {'#2E3440' if is_dark else '#C5D5E6'}; border: none;")
    for _sl, wlbl in getattr(rb, "_mk_width_sliders", []):
        wlbl.setStyleSheet(lbl_qss)
    for _sl, olbl in getattr(rb, "_mk_opacity_sliders", []):
        olbl.setStyleSheet(lbl_qss)
    for _sl, rlbl, _rb in getattr(rb, "_mk_rotation_sliders", []):
        rlbl.setStyleSheet(lbl_qss)
    if hasattr(rb, "mk_color_picker") and hasattr(rb.mk_color_picker, "set_dark_mode"):
        rb.mk_color_picker.set_dark_mode(is_dark)
    rb._update_ribbon_mk_color_indicators()

    icon_only_btn_qss = btn_qss.replace("padding: 1px 6px;", "padding: 0px;")
    for b in (
        list(getattr(rb, "mk_shape_buttons", {}).values())
        + list(getattr(rb, "mk_sticker_buttons", {}).values())
    ):
        if b is not None:
            b.setStyleSheet(icon_only_btn_qss)

    small_btns = [
        "btn_mk_bold", "btn_mk_italic",
        "btn_mk_align_left", "btn_mk_align_center", "btn_mk_align_right",
        "btn_mk_txt_rot0", "btn_mk_shape_fill", "btn_mk_shp_rot0",
        "btn_mk_stk_rot0", "btn_mk_stamp_wm", "btn_mk_custom_color",
        "btn_mk_sel_edit_text", "btn_mk_sel_dup", "btn_mk_sel_copy", "btn_mk_sel_paste", "btn_mk_sel_delete",
    ]
    for attr in small_btns:
        b = getattr(rb, attr, None)
        if b is not None:
            if attr == "btn_mk_bold":
                b.setStyleSheet(icon_only_btn_qss.replace("font-size: 8.5pt;", "font-size: 9pt; font-weight: 900;"))
            elif attr == "btn_mk_italic":
                b.setStyleSheet(icon_only_btn_qss.replace("font-size: 8.5pt;", "font-size: 9pt; font-style: italic; font-weight: bold;"))
            elif attr in (
                "btn_mk_align_left", "btn_mk_align_center", "btn_mk_align_right",
                "btn_mk_txt_rot0", "btn_mk_shp_rot0", "btn_mk_stk_rot0", "btn_mk_custom_color",
            ):
                b.setStyleSheet(icon_only_btn_qss)
            else:
                b.setStyleSheet(btn_qss)

    # Render crisp theme-aware alignment bars & reset-angle arrows so dark mode has high contrast
    bar_col = QColor("#E2E8F0") if is_dark else QColor("#1E395B")
    for attr, al_mode in (
        ("btn_mk_align_left", "left"),
        ("btn_mk_align_center", "center"),
        ("btn_mk_align_right", "right"),
    ):
        ab = getattr(rb, attr, None)
        if ab is not None:
            pm = QPixmap(30, 30)
            pm.setDevicePixelRatio(2.0)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(bar_col, 1.5, Qt.SolidLine, Qt.RoundCap))
            for y_pos, frac in ((3.2, 0.80), (6.1, 0.52), (9.0, 0.78), (11.9, 0.46)):
                lw = 15.0 * frac
                if al_mode == "left":
                    x0 = 1.6
                elif al_mode == "center":
                    x0 = (15.0 - lw) * 0.5
                else:
                    x0 = 13.4 - lw
                p.drawLine(QPointF(x0, y_pos), QPointF(x0 + lw, y_pos))
            p.end()
            ab.setIcon(QIcon(pm))

    rst_col = QColor("#60A5FA") if is_dark else QColor("#1D6FD8")
    rst_pm = QPixmap(28, 28)
    rst_pm.setDevicePixelRatio(2.0)
    rst_pm.fill(Qt.transparent)
    rp = QPainter(rst_pm)
    rp.setRenderHint(QPainter.Antialiasing, True)
    rp.setPen(QPen(rst_col, 1.65, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    rp.drawArc(QRectF(2.5, 2.5, 9.0, 9.0), 40 * 16, 280 * 16)
    rp.setBrush(rst_col)
    rp.setPen(Qt.NoPen)
    rp.drawPolygon(QPolygonF([QPointF(10.6, 1.6), QPointF(11.6, 5.1), QPointF(8.0, 4.3)]))
    rp.end()
    rst_ico = QIcon(rst_pm)
    rst_btn_qss = (
        "QToolButton { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0px; }"
        + (
            "QToolButton:hover { background: #313946; border-color: #60A5FA; }"
            "QToolButton:pressed { background: #1E3A5F; border-color: #3B82F6; }"
            if is_dark
            else "QToolButton:hover { background: #E4F0FC; border-color: #7BA7C9; }"
            "QToolButton:pressed { background: #CBE2F8; border-color: #3388E8; }"
        )
    )
    for _sl, _rlbl, rb in getattr(rb, "_mk_rotation_sliders", []):
        rb.setIcon(rst_ico)
        rb.setStyleSheet(rst_btn_qss)

    # Paint-style circular rainbow colour wheel with top-right '+' badge
    if hasattr(rb, "btn_mk_custom_color"):
        rb.btn_mk_custom_color.setIcon(make_rainbow_color_wheel_icon(is_dark, 32))
        rb.btn_mk_custom_color.setStyleSheet(
            "QToolButton { background: transparent; border: 1px solid transparent; border-radius: 18px; padding: 0px; }"
            + (
                "QToolButton:hover { background: #313946; border-color: #60A5FA; }"
                if is_dark
                else "QToolButton:hover { background: #E4F0FC; border-color: #7BA7C9; }"
            )
        )


def set_markup_selection_state(rb: Any, has_selection: bool, is_text: bool = False) -> None:
    """Enables/disables contextual Select Options actions based on active markup selection."""
    has_sel = bool(has_selection)
    is_txt = bool(is_text)
    rb._pending_markup_selection = (has_sel, is_txt)
    if getattr(rb, "tab_markup", None) is None:
        return
    for attr in ("btn_mk_sel_delete", "btn_mk_sel_dup", "btn_mk_sel_copy"):
        b = getattr(rb, attr, None)
        if b is not None:
            b.setEnabled(has_sel)
    if hasattr(rb, "btn_mk_sel_edit_text"):
        rb.btn_mk_sel_edit_text.setEnabled(has_sel and is_txt)


def flash_markup_saved(rb: Any) -> None:
    if getattr(rb, "tab_markup", None) is None:
        return
    if hasattr(rb, "btn_mk_save"):
        rb.btn_mk_save.setText("Saved!")
        QTimer.singleShot(
            1500,
            lambda: rb.btn_mk_save.setText("Save") if hasattr(rb, "btn_mk_save") else None,
        )


def sync_markup_state(
    rb: Any,
    *,
    active_tool: str | None = None,
    active_shape: str | None = None,
    active_sticker: str | None = None,
    stroke_width: int | None = None,
    primary_color: QColor | None = None,
    secondary_color: QColor | None = None,
    font_family: str | None = None,
    is_bold: bool | None = None,
    is_italic: bool | None = None,
    text_style: str | None = None,
    text_align: str | None = None,
    opacity: float | None = None,
    bg_opacity: float | None = None,
    shape_filled: bool | None = None,
    line_style: str | None = None,
    obscure_mode: str | None = None,
    obscure_strength: int | None = None,
    magnifier_zoom: float | None = None,
    can_undo: bool | None = None,
    rotation_deg: float | None = None,
) -> None:
    """Syncs contextual Markup Ribbon widgets and active option card from viewer/toolbar state."""
    if getattr(rb, "tab_markup", None) is None:
        stashed = dict(getattr(rb, "_pending_markup_sync", None) or {})
        incoming = {
            "active_tool": active_tool,
            "active_shape": active_shape,
            "active_sticker": active_sticker,
            "stroke_width": stroke_width,
            "primary_color": primary_color,
            "secondary_color": secondary_color,
            "font_family": font_family,
            "is_bold": is_bold,
            "is_italic": is_italic,
            "text_style": text_style,
            "text_align": text_align,
            "opacity": opacity,
            "bg_opacity": bg_opacity,
            "shape_filled": shape_filled,
            "line_style": line_style,
            "obscure_mode": obscure_mode,
            "obscure_strength": obscure_strength,
            "magnifier_zoom": magnifier_zoom,
            "can_undo": can_undo,
            "rotation_deg": rotation_deg,
        }
        for k, v in incoming.items():
            if v is not None:
                stashed[k] = v
        rb._pending_markup_sync = stashed
        return
    from src.ui.markup_overlay import ALL_LINE_KINDS, ALL_SHAPE_KINDS, ALL_STICKER_IDS

    if active_sticker in ALL_STICKER_IDS:
        rb._mk_active_sticker = active_sticker
        stb = getattr(rb, "mk_sticker_buttons", {}).get(active_sticker)
        if stb is not None:
            stb.blockSignals(True)
            stb.setChecked(True)
            stb.blockSignals(False)
        ico_kind = getattr(rb, "_mk_sticker_icon_map", {}).get(active_sticker, f"sticker_{active_sticker}")
        if hasattr(rb, "btn_mk_stickers"):
            rb.btn_mk_stickers._icon_kind = ico_kind
            rb.btn_mk_stickers.setIcon(make_wlpg_icon(ico_kind, 28))

    if active_shape in ALL_SHAPE_KINDS:
        rb._mk_active_shape = active_shape
        sb = getattr(rb, "mk_shape_buttons", {}).get(active_shape)
        if sb is not None:
            sb.blockSignals(True)
            sb.setChecked(True)
            sb.blockSignals(False)
        for s_id, act in getattr(rb, "_mk_shape_menu_actions", {}).items():
            act.setChecked(s_id == active_shape)
        ico_kind = getattr(rb, "_mk_shape_icon_map", {}).get(active_shape, "rect")
        if hasattr(rb, "btn_mk_shape"):
            rb.btn_mk_shape._icon_kind = ico_kind
            rb.btn_mk_shape.setIcon(make_wlpg_icon(ico_kind, 28))

    if line_style in ALL_LINE_KINDS:
        rb._mk_line_style = line_style
        lb = getattr(rb, "mk_line_buttons", {}).get(line_style)
        if lb is not None:
            lb.blockSignals(True)
            lb.setChecked(True)
            lb.blockSignals(False)
        for l_id, act in getattr(rb, "_mk_line_menu_actions", {}).items():
            act.setChecked(l_id == line_style)
        ico_kind = getattr(rb, "_mk_line_icon_map", {}).get(line_style, "arrow")
        if hasattr(rb, "btn_mk_line"):
            rb.btn_mk_line._icon_kind = ico_kind
            rb.btn_mk_line.setIcon(make_wlpg_icon(ico_kind, 28))

    if shape_filled is not None and hasattr(rb, "btn_mk_shape_fill"):
        rb._mk_shape_filled = bool(shape_filled)
        rb.btn_mk_shape_fill.blockSignals(True)
        rb.btn_mk_shape_fill.setChecked(bool(shape_filled))
        rb.btn_mk_shape_fill.blockSignals(False)
        if hasattr(rb, "_act_mk_shape_fill_menu"):
            rb._act_mk_shape_fill_menu.blockSignals(True)
            rb._act_mk_shape_fill_menu.setChecked(bool(shape_filled))
            rb._act_mk_shape_fill_menu.blockSignals(False)

    if obscure_mode in ("brush", "box"):
        rb._mk_obscure_mode = obscure_mode
        for (k, m), act in getattr(rb, "_mk_obscure_menu_actions", {}).items():
            act.setChecked(k == rb._mk_obscure_kind and m == obscure_mode)
        rb._sync_mk_obscure_size_visibility()

    if obscure_strength is not None and hasattr(rb, "slider_mk_obs_strength"):
        clamped_s = max(15, min(100, int(obscure_strength)))
        rb._mk_obscure_strength = clamped_s
        rb.slider_mk_obs_strength.blockSignals(True)
        rb.slider_mk_obs_strength.setValue(clamped_s)
        rb.slider_mk_obs_strength.blockSignals(False)
        if hasattr(rb, "lbl_mk_obs_strength_val"):
            rb.lbl_mk_obs_strength_val.setText(f"{clamped_s}%")

    if active_tool is not None:
        norm = "magnify" if active_tool in ("magnify", "magnifier") else active_tool
        rb._mk_active_tool = norm
        if norm == "select":
            cat = "select"
        elif norm in ("pen", "highlighter"):
            cat = "pen"
        elif norm == "text":
            cat = "text"
        elif norm in ALL_SHAPE_KINDS:
            cat = "shapes"
        elif norm in ALL_LINE_KINDS:
            cat = "line"
        elif norm in ("blur", "pixelate"):
            cat = "obscure"
            rb._mk_obscure_kind = norm
            for (k, m), act in getattr(rb, "_mk_obscure_menu_actions", {}).items():
                act.setChecked(k == norm and m == rb._mk_obscure_mode)
            if hasattr(rb, "btn_mk_obscure"):
                ico_k = "blur" if norm == "blur" else "pixelate"
                rb.btn_mk_obscure._icon_kind = ico_k
                rb.btn_mk_obscure.setIcon(make_wlpg_icon(ico_k, 28))
        elif norm == "sticker":
            cat = "stickers"
        elif norm == "magnify":
            cat = "magnify"
        else:
            cat = "pen"
        rb._switch_mk_option_card(cat)

    if stroke_width is not None:
        clamped = max(2, min(200, int(stroke_width)))
        rb._mk_stroke_width = clamped
        mag_lbl = getattr(rb, "lbl_mk_mag_sz_val", None)
        for sl, lbl in getattr(rb, "_mk_width_sliders", []):
            sl_val = min(sl.maximum(), clamped)
            sl.blockSignals(True)
            sl.setValue(sl_val)
            sl.blockSignals(False)
            if lbl is mag_lbl:
                lbl.setText(f"{int((45 + (sl_val - 2) * 5) * 2)}px")
            else:
                lbl.setText(f"{clamped}px")
        if hasattr(rb, "cmb_mk_txt_size"):
            rb.cmb_mk_txt_size.blockSignals(True)
            rb.cmb_mk_txt_size.setCurrentText(str(max(10, int(round(clamped * 2.2)))))
            rb.cmb_mk_txt_size.blockSignals(False)

    if primary_color is not None and primary_color.isValid():
        rb._mk_primary_color = QColor(primary_color)
        if hasattr(rb, "mk_color_picker"):
            rb.mk_color_picker.blockSignals(True)
            rb.mk_color_picker.set_primary_color(primary_color)
            rb.mk_color_picker.blockSignals(False)

    if secondary_color is not None and secondary_color.isValid():
        rb._mk_secondary_color = QColor(secondary_color)
        if hasattr(rb, "mk_color_picker"):
            rb.mk_color_picker.blockSignals(True)
            rb.mk_color_picker.set_secondary_color(secondary_color)
            rb.mk_color_picker.blockSignals(False)

    rb._update_ribbon_mk_color_indicators()

    if font_family is not None and hasattr(rb, "cmb_mk_font"):
        rb.cmb_mk_font.blockSignals(True)
        idx = rb.cmb_mk_font.findText(font_family)
        if idx >= 0:
            rb.cmb_mk_font.setCurrentIndex(idx)
        rb.cmb_mk_font.blockSignals(False)

    if is_bold is not None and hasattr(rb, "btn_mk_bold"):
        rb.btn_mk_bold.blockSignals(True)
        rb.btn_mk_bold.setChecked(bool(is_bold))
        rb.btn_mk_bold.blockSignals(False)

    if is_italic is not None and hasattr(rb, "btn_mk_italic"):
        rb.btn_mk_italic.blockSignals(True)
        rb.btn_mk_italic.setChecked(bool(is_italic))
        rb.btn_mk_italic.blockSignals(False)

    if text_style is not None and hasattr(rb, "cmb_mk_text_style"):
        rb.cmb_mk_text_style.blockSignals(True)
        idx_st = rb.cmb_mk_text_style.findData(str(text_style).lower())
        if idx_st >= 0:
            rb.cmb_mk_text_style.setCurrentIndex(idx_st)
        rb.cmb_mk_text_style.blockSignals(False)
        if hasattr(rb, "cmb_mk_stamp_style"):
            rb.cmb_mk_stamp_style.blockSignals(True)
            if idx_st >= 0:
                rb.cmb_mk_stamp_style.setCurrentIndex(idx_st)
            rb.cmb_mk_stamp_style.blockSignals(False)

    if text_align is not None:
        norm_al = str(text_align).lower()
        if norm_al in ("left", "center", "right"):
            rb._mk_text_align = norm_al
            for a_name, attr in (("left", "btn_mk_align_left"), ("center", "btn_mk_align_center"), ("right", "btn_mk_align_right")):
                ab = getattr(rb, attr, None)
                if ab is not None:
                    ab.blockSignals(True)
                    ab.setChecked(a_name == norm_al)
                    ab.blockSignals(False)

    if opacity is not None:
        pct = max(15, min(100, int(round(float(opacity) * 100))))
        rb._mk_opacity = round(pct / 100.0, 2)
        for sl, lbl in getattr(rb, "_mk_opacity_sliders", []):
            sl.blockSignals(True)
            sl.setValue(pct)
            sl.blockSignals(False)
            lbl.setText(f"{pct}%")

    if bg_opacity is not None and hasattr(rb, "slider_mk_bg_opacity"):
        bg_pct = max(0, min(100, int(round(float(bg_opacity) * 100))))
        rb._mk_bg_opacity = round(bg_pct / 100.0, 2)
        rb.slider_mk_bg_opacity.blockSignals(True)
        rb.slider_mk_bg_opacity.setValue(bg_pct)
        rb.slider_mk_bg_opacity.blockSignals(False)
        if hasattr(rb, "lbl_mk_bg_opacity_val"):
            rb.lbl_mk_bg_opacity_val.setText(f"{bg_pct}%")

    if magnifier_zoom is not None:
        clamped_z = max(1.2, min(5.0, round(float(magnifier_zoom), 1)))
        rb._mk_magnifier_zoom = clamped_z
        if hasattr(rb, "slider_mk_mag_zoom"):
            rb.slider_mk_mag_zoom.blockSignals(True)
            rb.slider_mk_mag_zoom.setValue(int(round(clamped_z * 10)))
            rb.slider_mk_mag_zoom.blockSignals(False)
        if hasattr(rb, "lbl_mk_mag_zoom_val"):
            rb.lbl_mk_mag_zoom_val.setText(f"{clamped_z:.1f}x")

    if can_undo is not None and hasattr(rb, "btn_mk_undo"):
        rb.btn_mk_undo.setEnabled(bool(can_undo))

    if rotation_deg is not None:
        deg_val = float(rotation_deg)
        clamped_r = max(-180, min(180, int(round(deg_val))))
        rb._mk_rotation_deg = float(clamped_r)
        lbl_rot = f"{clamped_r}°" if abs(clamped_r) >= 1 else "0°"
        for sl, rlbl, _rst in getattr(rb, "_mk_rotation_sliders", []):
            sl.blockSignals(True)
            sl.setValue(clamped_r)
            sl.blockSignals(False)
            rlbl.setText(lbl_rot)
