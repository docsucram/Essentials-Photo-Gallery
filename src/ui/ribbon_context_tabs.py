"""
Contextual ribbon tab builders for Batch People Tagging, Compare, Duplicates,
World Map, Create Studio, and Crop & Perspective.

Extracted from ``src.ui.ribbon_toolbar`` so contextual tabs are built lazily on
first entry to each mode without importing heavy view modules during cold boot.
Zero imports from ``src.ui.ribbon_toolbar`` (prevents circular imports).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPolygonF, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.ui.icon_provider import make_wlpg_icon
from src.ui.ribbon_widgets import _RibbonGroupBox, _RibbonPage
from src.ui.theme_tokens import get_theme_tokens


def make_compare_icon(kind: str, size: int = 32) -> QIcon:
    """Render vector icons used by Compare mode and the View tab Compare button."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor("#1E3A5F"), 1.6)
    fill = QColor("#DCEBFA")
    p.setPen(pen)
    p.setBrush(fill)
    m = max(2, round(size * 4 / 32))
    w = size - 2 * m
    h = size - 2 * m
    if kind == "compare_ab":
        half = (w - 3) // 2
        p.drawRoundedRect(m, m, half, h, 2, 2)
        p.drawRoundedRect(m + half + 3, m, w - half - 3, h, 2, 2)
        p.setPen(QPen(QColor("#0F6CBD"), 1.6))
        p.drawLine(m + half + 1, m - 1, m + half + 1, m + h + 1)
        f = QFont("Segoe UI", max(6, round(size * 8 / 32)), QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(QColor("#1E3A5F"))
        p.drawText(QRectF(m, m, half, h), Qt.AlignmentFlag.AlignCenter, "A")
        p.drawText(QRectF(m + half + 3, m, w - half - 3, h), Qt.AlignmentFlag.AlignCenter, "B")
    elif kind == "side_by_side":
        half = (w - 2) // 2
        p.drawRoundedRect(m, m, half, h, 2, 2)
        p.drawRoundedRect(m + half + 2, m, w - half - 2, h, 2, 2)
    elif kind == "top_bottom":
        half = (h - 2) // 2
        p.drawRoundedRect(m, m, w, half, 2, 2)
        p.drawRoundedRect(m, m + half + 2, w, h - half - 2, 2, 2)
    elif kind == "three_up":
        col = (w - 4) // 3
        p.drawRoundedRect(m, m, col, h, 2, 2)
        p.drawRoundedRect(m + col + 2, m, col, h, 2, 2)
        p.drawRoundedRect(m + 2 * (col + 2), m, w - 2 * (col + 2), h, 2, 2)
    elif kind == "quad":
        cw = (w - 2) // 2
        ch = (h - 2) // 2
        p.drawRoundedRect(m, m, cw, ch, 2, 2)
        p.drawRoundedRect(m + cw + 2, m, w - cw - 2, ch, 2, 2)
        p.drawRoundedRect(m, m + ch + 2, cw, h - ch - 2, 2, 2)
        p.drawRoundedRect(m + cw + 2, m + ch + 2, w - cw - 2, h - ch - 2, 2, 2)
    elif kind == "wipe":
        p.drawRoundedRect(m, m, w, h, 2, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#93C5FD"))
        p.drawRect(m + 1, m + 1, w // 2 - 1, h - 2)
        cx = m + w // 2
        p.setPen(QPen(QColor("#0F6CBD"), 2.0))
        p.drawLine(cx, m - 1, cx, m + h + 1)
        p.setBrush(QColor("#0F6CBD"))
        p.drawEllipse(QPointF(cx, m + h * 0.5), 3.5, 3.5)
    elif kind == "lock_sync":
        p.drawRoundedRect(4, 9, 11, 14, 2, 2)
        p.drawRoundedRect(17, 9, 11, 14, 2, 2)
        p.setPen(QPen(QColor("#0F6CBD"), 2.2))
        p.drawLine(11, 16, 21, 16)
    elif kind == "clipping":
        p.drawRoundedRect(m, m, w, h, 3, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(m + 3, m + 4, 8, 8)
        p.setBrush(QColor("#2563EB"))
        p.drawEllipse(m + w - 11, m + h - 12, 8, 8)
    elif kind == "dark_backdrop":
        r = QRectF(m + 1, m + 1, w - 2, h - 2)
        p.setPen(QPen(QColor("#334155"), 1.6))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(r)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#111827"))
        p.drawPie(r, 90 * 16, 180 * 16)
        p.setPen(QPen(QColor("#334155"), 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r)
    elif kind == "auto_advance":
        p.drawRoundedRect(m, m + 3, w - 7, h - 6, 2, 2)
        p.setPen(QPen(QColor("#0F6CBD"), 2.0))
        p.drawLine(m + 4, size // 2, m + w - 2, size // 2)
        p.drawLine(m + w - 7, size // 2 - 4, m + w - 2, size // 2)
        p.drawLine(m + w - 7, size // 2 + 4, m + w - 2, size // 2)
        p.drawLine(m + w - 1, m + 5, m + w - 1, m + h - 5)
    elif kind == "swap_panes":
        p.setPen(QPen(QColor("#0F6CBD"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        y1 = m + h * 0.34
        p.drawLine(QPointF(m + 2, y1), QPointF(m + w - 2, y1))
        p.drawLine(QPointF(m + w - 7, y1 - 4), QPointF(m + w - 2, y1))
        p.drawLine(QPointF(m + w - 7, y1 + 4), QPointF(m + w - 2, y1))
        y2 = m + h * 0.68
        p.drawLine(QPointF(m + 2, y2), QPointF(m + w - 2, y2))
        p.drawLine(QPointF(m + 7, y2 - 4), QPointF(m + 2, y2))
        p.drawLine(QPointF(m + 7, y2 + 4), QPointF(m + 2, y2))
    elif kind == "open_editor":
        p.drawRoundedRect(m, m + 2, w, h - 4, 2, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#60A5FA"))
        p.drawEllipse(QPointF(m + w * 0.3, m + h * 0.42), 2.5, 2.5)
        p.setBrush(QColor("#0F6CBD"))
        p.drawPolygon(QPolygonF([
            QPointF(m + 2, m + h - 3),
            QPointF(m + w * 0.42, m + h * 0.52),
            QPointF(m + w * 0.65, m + h * 0.70),
            QPointF(m + w * 0.80, m + h * 0.48),
            QPointF(m + w - 2, m + h - 3),
        ]))
    elif kind == "histogram":
        p.drawRoundedRect(m, m + 2, w, h - 4, 2, 2)
        base_y = m + h - 4
        bars = [0.25, 0.55, 0.85, 0.70, 0.90, 0.45, 0.25]
        bw = max(2.0, (w - 6.0) / len(bars))
        cols = ("#EF4444", "#EF4444", "#22C55E", "#22C55E", "#3B82F6", "#3B82F6", "#94A3B8")
        p.setPen(Qt.NoPen)
        for idx_b, (bh_ratio, col_hex) in enumerate(zip(bars, cols)):
            bh = max(2.0, (h - 9.0) * bh_ratio)
            p.setBrush(QColor(col_hex))
            p.drawRect(QRectF(m + 3 + idx_b * bw, base_y - bh, max(1.5, bw - 0.8), bh))
    p.end()
    return QIcon(pm)


def build_batch_people_tab(rb: Any) -> QWidget:
    """Build the contextual 'Batch people tagging' Ribbon tab."""
    page = _RibbonPage()
    hbox = QHBoxLayout(page)
    hbox.setContentsMargins(4, 2, 4, 2)
    hbox.setSpacing(4)

    # Group 1: Selection
    grp_sel = _RibbonGroupBox("Selection", page)
    rb.btn_batch_select_all = rb._make_btn("Select all", "select_all", grp_sel, large=True)
    rb.btn_batch_select_all.setToolTip("Select all face suggestions (Ctrl+A)")
    rb.btn_batch_select_all.clicked.connect(lambda: rb.action_triggered.emit("batch_select_all"))
    grp_sel.content_layout.addWidget(rb.btn_batch_select_all)
    hbox.addWidget(grp_sel)

    # Group 2: Actions
    grp_act = _RibbonGroupBox("Actions", page)
    rb.btn_batch_confirm = rb._make_btn("Confirm", "check", grp_act, large=True)
    rb.btn_batch_confirm.setToolTip("Confirm selected face tags (Enter)")
    rb.btn_batch_confirm.clicked.connect(lambda: rb.action_triggered.emit("batch_confirm"))

    rb.btn_batch_reject = rb._make_btn("Not this\nperson", "delete", grp_act, large=True)
    rb.btn_batch_reject.setToolTip("Reject suggestion / not this person (Del)")
    rb.btn_batch_reject.clicked.connect(lambda: rb.action_triggered.emit("batch_reject"))

    rb.btn_batch_tag_as = rb._make_btn("Tag as", "tag_as", grp_act, large=True)
    rb.btn_batch_tag_as.setToolTip("Tag selected face(s) as another person...")
    rb.btn_batch_tag_as.clicked.connect(lambda: rb.action_triggered.emit("batch_tag_as"))

    rb.btn_batch_ignore = rb._make_btn("Don't show\nagain", "person_none", grp_act, large=True)
    rb.btn_batch_ignore.setToolTip("Ignore / don't suggest this face again (I)")
    rb.btn_batch_ignore.clicked.connect(lambda: rb.action_triggered.emit("batch_ignore"))

    grp_act.content_layout.addWidget(rb.btn_batch_confirm)
    grp_act.content_layout.addWidget(rb.btn_batch_reject)
    grp_act.content_layout.addWidget(rb.btn_batch_tag_as)
    grp_act.content_layout.addWidget(rb.btn_batch_ignore)
    hbox.addWidget(grp_act)

    # Group 3: Health & Mode
    grp_health = _RibbonGroupBox("Health & Mode", page)
    v_modes = QVBoxLayout()
    v_modes.setContentsMargins(0, 0, 0, 0)
    v_modes.setSpacing(1)

    rb.btn_batch_mode_sugg = rb._make_btn("Suggestions", "batch_people", grp_health, large=False, checkable=True)
    rb.btn_batch_mode_sugg.setChecked(True)
    rb.btn_batch_mode_sugg.setToolTip("View pending face recognition suggestions")
    rb.btn_batch_mode_sugg.clicked.connect(lambda: rb._on_batch_mode_clicked("suggestions"))

    rb.btn_batch_mode_outliers = rb._make_btn("Review Outliers", "warning", grp_health, large=False, checkable=True)
    rb.btn_batch_mode_outliers.setToolTip("Review potential mis-tagged faces or visual outliers")
    rb.btn_batch_mode_outliers.clicked.connect(lambda: rb._on_batch_mode_clicked("outliers"))

    rb.btn_batch_mode_boxless = rb._make_btn("Missing Face Boxes", "tag", grp_health, large=False, checkable=True)
    rb.btn_batch_mode_boxless.setToolTip("Review photos with person tags missing face bounding boxes")
    rb.btn_batch_mode_boxless.clicked.connect(lambda: rb._on_batch_mode_clicked("boxless"))

    v_modes.addWidget(rb.btn_batch_mode_sugg)
    v_modes.addWidget(rb.btn_batch_mode_outliers)
    v_modes.addWidget(rb.btn_batch_mode_boxless)
    grp_health.content_layout.addLayout(v_modes)

    rb.btn_batch_options = rb._make_btn("Face\nOptions...", "options", grp_health, large=True)
    rb.btn_batch_options.setToolTip("Configure face recognition models and rescan settings...")
    rb.btn_batch_options.clicked.connect(lambda: rb.action_triggered.emit("batch_face_options"))
    grp_health.content_layout.addWidget(rb.btn_batch_options)
    hbox.addWidget(grp_health)

    # Group 4: Close
    grp_close = _RibbonGroupBox("Close", page)
    rb.btn_batch_close = rb._make_btn("Close", "cross", grp_close, large=True)
    rb.btn_batch_close.setToolTip("Return to Gallery view (Esc)")
    rb.btn_batch_close.clicked.connect(lambda: rb.action_triggered.emit("batch_close"))
    grp_close.content_layout.addWidget(rb.btn_batch_close)
    hbox.addWidget(grp_close)

    hbox.addStretch(1)
    return page


def build_compare_tab(rb: Any) -> QWidget:
    """Build the contextual 'Compare' Ribbon tab for Multi-Photo Light Table View."""
    page = _RibbonPage()
    hbox = QHBoxLayout(page)
    hbox.setContentsMargins(4, 2, 4, 2)
    hbox.setSpacing(4)

    # Group 1: Layout
    rb.grp_cmp_layout = _RibbonGroupBox("Layout", page)
    rb.btn_cmp_side = rb._make_btn("Side-by-Side", "layout_grid", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_side.setProperty("_compare_icon_kind", "side_by_side")
    rb.btn_cmp_side.setIcon(make_compare_icon("side_by_side"))
    rb.btn_cmp_side.setToolTip("Side-by-Side (2-Up)\nDisplay two photos next to each other in vertical split panes.")
    rb.btn_cmp_side.clicked.connect(lambda: rb.action_triggered.emit("compare_layout_side"))

    rb.btn_cmp_top_bot = rb._make_btn("Top / Bottom", "layout_grid", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_top_bot.setProperty("_compare_icon_kind", "top_bottom")
    rb.btn_cmp_top_bot.setIcon(make_compare_icon("top_bottom"))
    rb.btn_cmp_top_bot.setToolTip("Top / Bottom (2-Up)\nStack two photos vertically—ideal for wide panoramas or landscape shots.")
    rb.btn_cmp_top_bot.clicked.connect(lambda: rb.action_triggered.emit("compare_layout_top_bottom"))

    rb.btn_cmp_3up = rb._make_btn("3-Up", "layout_grid", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_3up.setProperty("_compare_icon_kind", "three_up")
    rb.btn_cmp_3up.setIcon(make_compare_icon("three_up"))
    rb.btn_cmp_3up.setToolTip("3-Up\nDisplay three photos side-by-side simultaneously.")
    rb.btn_cmp_3up.clicked.connect(lambda: rb.action_triggered.emit("compare_layout_3up"))

    rb.btn_cmp_quad = rb._make_btn("2x2 Quad", "layout_grid", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_quad.setProperty("_compare_icon_kind", "quad")
    rb.btn_cmp_quad.setIcon(make_compare_icon("quad"))
    rb.btn_cmp_quad.setToolTip("2×2 Quad (4-Up)\nDisplay up to four photos in a 2×2 light-table grid.")
    rb.btn_cmp_quad.clicked.connect(lambda: rb.action_triggered.emit("compare_layout_quad"))

    rb.btn_cmp_wipe = rb._make_btn("Wipe\nSlider", "layout_grid", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_wipe.setProperty("_compare_icon_kind", "wipe")
    rb.btn_cmp_wipe.setIcon(make_compare_icon("wipe"))
    rb.btn_cmp_wipe.setToolTip(
        "Before / After Wipe Slider\nOverlay Slot A and Slot B with a draggable curtain divider (double-click to reset to 50%)."
    )
    rb.btn_cmp_wipe.clicked.connect(lambda: rb.action_triggered.emit("compare_layout_wipe"))

    rb.btn_cmp_swap = rb._make_btn("Swap\nPanes", "rotate_cw", rb.grp_cmp_layout, large=True)
    rb.btn_cmp_swap.setProperty("_compare_icon_kind", "swap_panes")
    rb.btn_cmp_swap.setIcon(make_compare_icon("swap_panes"))
    rb.btn_cmp_swap.setToolTip("Swap Panes\nSwap the photos in the active panes (A ↔ B, or focused ↔ next in 3-Up/Quad).")
    rb.btn_cmp_swap.clicked.connect(lambda: rb.action_triggered.emit("compare_swap_panes"))

    for b in (
        rb.btn_cmp_side,
        rb.btn_cmp_top_bot,
        rb.btn_cmp_3up,
        rb.btn_cmp_quad,
        rb.btn_cmp_wipe,
        rb.btn_cmp_swap,
    ):
        rb.grp_cmp_layout.content_layout.addWidget(b)
    rb.grp_cmp_layout.adjust_to_content()
    hbox.addWidget(rb.grp_cmp_layout)

    # Group 2: Inspect & Sync
    rb.grp_cmp_inspect = _RibbonGroupBox("Inspect & Sync", page)
    rb.btn_cmp_lock_sync = rb._make_btn("Lock Pan\n& Zoom", "fit_window", rb.grp_cmp_inspect, large=True, checkable=True)
    rb.btn_cmp_lock_sync.setProperty("_compare_icon_kind", "lock_sync")
    rb.btn_cmp_lock_sync.setIcon(make_compare_icon("lock_sync"))
    rb.btn_cmp_lock_sync.setChecked(True)
    rb.btn_cmp_lock_sync.setToolTip(
        "Lock Pan & Zoom\nWhen enabled, zooming and panning one pane moves all panes together using normalized coordinates.\n"
        "Tip: Hold Shift while dragging or scrolling to nudge a single pane independently."
    )
    rb.btn_cmp_lock_sync.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_lock_sync:{1 if checked else 0}")
    )

    rb.btn_cmp_zoom_face = rb._make_btn("Zoom to\nFace (Shift+F)", "people_tag", rb.grp_cmp_inspect, large=True)
    rb.btn_cmp_zoom_face.setToolTip(
        "Zoom to Face (Shift+F)\nZoom all panes onto the primary detected face (~45% viewport height).\n"
        "Press Shift+F again to cycle through multiple detected faces."
    )
    rb.btn_cmp_zoom_face.clicked.connect(lambda: rb.action_triggered.emit("compare_zoom_face"))

    rb.btn_cmp_1to1 = rb._make_btn("1:1\n(100%)", "actual_size", rb.grp_cmp_inspect, large=True)
    rb.btn_cmp_1to1.setToolTip("1:1 Actual Pixels (100%)\nZoom all panes to 100% pixel resolution to check critical focus and noise.")
    rb.btn_cmp_1to1.clicked.connect(lambda: rb.action_triggered.emit("compare_zoom_1to1"))

    rb.btn_cmp_fit = rb._make_btn("Fit to\nPane", "fit_window", rb.grp_cmp_inspect, large=True)
    rb.btn_cmp_fit.setToolTip("Fit to Pane\nReset zoom so the entire photo fits inside each pane.")
    rb.btn_cmp_fit.clicked.connect(lambda: rb.action_triggered.emit("compare_zoom_fit"))

    rb.btn_cmp_peaking = rb._make_btn("Focus\nPeaking", "auto_adjust", rb.grp_cmp_inspect, large=True, checkable=True)
    rb.btn_cmp_peaking.setToolTip(
        "Focus Peaking\nOverlay bright green edge-contrast highlights on sharp, in-focus details across all panes."
    )
    rb.btn_cmp_peaking.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_focus_peaking:{1 if checked else 0}")
    )

    rb.btn_cmp_af_points = rb._make_btn("AF Focus\nPoints", "camera", rb.grp_cmp_inspect, large=True, checkable=True)
    rb.btn_cmp_af_points.setToolTip(
        "Show Camera AF Focus Points\nOverlay DSLR / mirrorless MakerNote autofocus boxes on photos that contain camera AF metadata."
    )
    rb.btn_cmp_af_points.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_af_points:{1 if checked else 0}")
    )

    rb.btn_cmp_clipping = rb._make_btn("Clipping\nWarnings", "auto_adjust", rb.grp_cmp_inspect, large=True, checkable=True)
    rb.btn_cmp_clipping.setProperty("_compare_icon_kind", "clipping")
    rb.btn_cmp_clipping.setIcon(make_compare_icon("clipping"))
    rb.btn_cmp_clipping.setToolTip(
        "Highlight & Shadow Clipping Warnings\nHighlight blown-out highlights in red and crushed black shadows in blue."
    )
    rb.btn_cmp_clipping.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_clipping_warnings:{1 if checked else 0}")
    )

    rb.btn_cmp_histogram = rb._make_btn("Histogram", "auto_adjust", rb.grp_cmp_inspect, large=True, checkable=True)
    rb.btn_cmp_histogram.setProperty("_compare_icon_kind", "histogram")
    rb.btn_cmp_histogram.setIcon(make_compare_icon("histogram"))
    rb.btn_cmp_histogram.setToolTip(
        "Mini RGB Histogram\nShow a compact translucent RGB histogram in the bottom-left corner of each pane."
    )
    rb.btn_cmp_histogram.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_histogram:{1 if checked else 0}")
    )

    for b in (
        rb.btn_cmp_lock_sync,
        rb.btn_cmp_zoom_face,
        rb.btn_cmp_1to1,
        rb.btn_cmp_fit,
        rb.btn_cmp_peaking,
        rb.btn_cmp_af_points,
        rb.btn_cmp_clipping,
        rb.btn_cmp_histogram,
    ):
        rb.grp_cmp_inspect.content_layout.addWidget(b)
    rb.grp_cmp_inspect.adjust_to_content()
    hbox.addWidget(rb.grp_cmp_inspect)

    # Group 3: Select & Cull
    rb.grp_cmp_cull = _RibbonGroupBox("Select & Cull", page)
    rb.btn_cmp_auto_advance = rb._make_btn("Auto-\nAdvance", "next", rb.grp_cmp_cull, large=True, checkable=True)
    rb.btn_cmp_auto_advance.setProperty("_compare_icon_kind", "auto_advance")
    rb.btn_cmp_auto_advance.setIcon(make_compare_icon("auto_advance"))
    rb.btn_cmp_auto_advance.setToolTip(
        "Auto-Advance Challenger\nWhen a pane is Pinned, rating (1-5) or flagging (Z/X) the other pane automatically advances it to the next candidate."
    )
    rb.btn_cmp_auto_advance.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_auto_advance:{1 if checked else 0}")
    )

    rb.btn_cmp_edit = rb._make_btn("Open Selected\nin Editor", "fine_tune", rb.grp_cmp_cull, large=True)
    rb.btn_cmp_edit.setProperty("_compare_icon_kind", "open_editor")
    rb.btn_cmp_edit.setIcon(make_compare_icon("open_editor"))
    rb.btn_cmp_edit.setToolTip("Open Selected in Editor\nOpen the focused (or pinned) photo directly in the Photo Editor.")
    rb.btn_cmp_edit.clicked.connect(lambda: rb.action_triggered.emit("compare_open_editor"))

    rb.btn_cmp_tag_pane = rb._make_btn("Tag &\nCaption", "tag_caption_pane", rb.grp_cmp_cull, large=True, checkable=True)
    rb.btn_cmp_tag_pane.setChecked(False)
    rb.btn_cmp_tag_pane.setToolTip("Show Tag & Caption Pane\nInspect and edit tags, people, ratings, and captions for the highlighted photo.")
    rb.btn_cmp_tag_pane.toggled.connect(
        lambda checked: rb.action_triggered.emit(f"compare_toggle_tag_pane:{1 if checked else 0}")
    )

    rb.btn_cmp_dark_bg = rb._make_btn("Dark\nBackdrop", "fit_window", rb.grp_cmp_cull, large=True, checkable=True)
    rb.btn_cmp_dark_bg.setProperty("_compare_icon_kind", "dark_backdrop")
    rb.btn_cmp_dark_bg.setIcon(make_compare_icon("dark_backdrop"))
    rb.btn_cmp_dark_bg.setToolTip(
        "Dark Backdrop (Compare Only)\nToggle a neutral dark studio backdrop for Compare mode without changing the rest of the app's theme."
    )
    rb.btn_cmp_dark_bg.clicked.connect(
        lambda checked: rb.action_triggered.emit(f"compare_dark_backdrop:{1 if checked else 0}")
    )

    for b in (rb.btn_cmp_auto_advance, rb.btn_cmp_edit, rb.btn_cmp_tag_pane, rb.btn_cmp_dark_bg):
        rb.grp_cmp_cull.content_layout.addWidget(b)
    rb.grp_cmp_cull.adjust_to_content()
    hbox.addWidget(rb.grp_cmp_cull)

    # Group 4: Close
    rb.grp_cmp_close = _RibbonGroupBox("Close", page)
    rb.btn_cmp_close = rb._make_btn("Close\nCompare (Esc)", "close_file", rb.grp_cmp_close, large=True)
    rb.btn_cmp_close.setToolTip("Close Compare (Esc)\nExit Compare mode and return to the gallery.")
    rb.btn_cmp_close.clicked.connect(lambda: rb.action_triggered.emit("compare_close"))
    rb.grp_cmp_close.content_layout.addWidget(rb.btn_cmp_close)
    rb.grp_cmp_close.adjust_to_content()
    hbox.addWidget(rb.grp_cmp_close)

    hbox.addStretch(1)
    return page


def build_duplicates_tab(rb: Any) -> QWidget:
    """Build the contextual 'Duplicates' Ribbon tab for Find Duplicates & Similar Photos."""
    tok = get_theme_tokens(getattr(rb, "_current_theme_mode", "wlpg_aero"))
    page = _RibbonPage()
    hbox = QHBoxLayout(page)
    hbox.setContentsMargins(2, 2, 2, 2)
    hbox.setSpacing(2)

    # Group 1: Scan
    rb.grp_dup_scan = _RibbonGroupBox("Scan", page)
    rb._dup_scanning = bool(getattr(rb, "_dup_scanning", False))

    rb.btn_dup_scope = rb._make_btn("Scope:\nAll Photos ▾", "folder", rb.grp_dup_scan, large=True)
    rb.btn_dup_scope._orig_min_w = 96
    rb.btn_dup_scope.setFixedWidth(96)
    rb.btn_dup_scope.setToolTip("Scan Scope\nChoose which photos, folders, or albums to scan.")
    rb.btn_dup_scope.clicked.connect(lambda: rb.action_triggered.emit("dup_open_scope_menu"))
    rb.grp_dup_scan.content_layout.addWidget(rb.btn_dup_scope)

    checks_col = QWidget(rb.grp_dup_scan)
    checks_v = QVBoxLayout(checks_col)
    checks_v.setContentsMargins(4, 2, 4, 2)
    checks_v.setSpacing(2)

    rb.btn_dup_exact = QCheckBox("Exact", checks_col)
    rb.btn_dup_exact.setChecked(True)
    rb.btn_dup_exact.setToolTip("Include Exact Copies in Scan\nDetect bit-identical files using size and SHA-256 hash.")
    rb.btn_dup_exact.toggled.connect(lambda c: rb.action_triggered.emit(f"dup_toggle_exact:{1 if c else 0}"))

    rb.btn_dup_visual = QCheckBox("Similar", checks_col)
    rb.btn_dup_visual.setChecked(True)
    rb.btn_dup_visual.setToolTip(
        "Include Visually Similar Pairs in Scan\n"
        "Detect resized, re-compressed, or slightly cropped versions of the same photo."
    )
    rb.btn_dup_visual.toggled.connect(lambda c: rb.action_triggered.emit(f"dup_toggle_visual:{1 if c else 0}"))

    rb.btn_dup_bursts = QCheckBox("Bursts", checks_col)
    rb.btn_dup_bursts.setChecked(False)
    rb.btn_dup_bursts.setToolTip("Include Burst Sequences in Scan\nGroup rapid-fire burst shots captured within 2–3 seconds.")
    rb.btn_dup_bursts.toggled.connect(lambda c: rb.action_triggered.emit(f"dup_toggle_bursts:{1 if c else 0}"))
    rb.btn_dup_ignore_meta = QCheckBox("Ignore JPEG meta", checks_col)
    rb.btn_dup_ignore_meta.setToolTip("Ignore JPEG EXIF/XMP/IPTC/comment metadata when matching exact copies.")
    rb.btn_dup_ignore_meta.toggled.connect(lambda c: rb.action_triggered.emit(f"dup_toggle_ignore_jpeg_meta:{1 if c else 0}"))
    rb.btn_dup_exact.toggled.connect(rb.btn_dup_ignore_meta.setEnabled)

    checks_v.addStretch(1)
    checks_v.addWidget(rb.btn_dup_exact)
    checks_v.addWidget(rb.btn_dup_ignore_meta)
    checks_v.addWidget(rb.btn_dup_visual)
    checks_v.addWidget(rb.btn_dup_bursts)
    checks_v.addStretch(1)
    rb.grp_dup_scan.content_layout.addWidget(checks_col)

    sim_col = QWidget(rb.grp_dup_scan)
    sim_v = QVBoxLayout(sim_col)
    sim_v.setContentsMargins(6, 2, 6, 2)
    sim_v.setSpacing(2)
    sim_v.addStretch(1)
    rb.lbl_dup_sim = QLabel("Similarity: 96%", sim_col)
    rb.lbl_dup_sim.setAlignment(Qt.AlignmentFlag.AlignCenter)
    rb.lbl_dup_sim.setStyleSheet("font-size: 11px; font-weight: 600;")
    rb.slider_dup_sim = QSlider(Qt.Orientation.Horizontal, sim_col)
    rb.slider_dup_sim.setCursor(Qt.SizeHorCursor)
    rb.slider_dup_sim.setRange(65, 98)
    rb.slider_dup_sim.setValue(96)
    rb.slider_dup_sim.setFixedWidth(104)
    rb.slider_dup_sim.setToolTip("Visual Similarity Threshold (65%–98%)\nHigher values require closer visual matches.")
    rb.slider_dup_sim.valueChanged.connect(rb._on_dup_similarity_changed)
    sim_hints = QHBoxLayout()
    sim_hints.setContentsMargins(0, 0, 0, 0)
    lbl_loose = QLabel("65%", sim_col)
    lbl_strict = QLabel("98%", sim_col)
    sim_hints.addWidget(lbl_loose)
    sim_hints.addStretch(1)
    sim_hints.addWidget(lbl_strict)
    sim_v.addWidget(rb.lbl_dup_sim)
    sim_v.addWidget(rb.slider_dup_sim)
    sim_v.addLayout(sim_hints)
    sim_v.addStretch(1)
    rb.grp_dup_scan.content_layout.addWidget(sim_col)

    scan_col = QWidget(rb.grp_dup_scan)
    scan_v = QVBoxLayout(scan_col)
    scan_v.setContentsMargins(4, 2, 4, 2)
    scan_v.addStretch(1)
    rb.btn_dup_scan = rb._make_btn("Scan Now", "duplicates", scan_col, large=False)
    rb.btn_dup_scan.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    rb.btn_dup_scan.setFixedSize(112, 40)
    rb.btn_dup_scan.setIconSize(QSize(24, 24))
    rb.btn_dup_scan.setToolTip("Scan for Duplicates\nRun exact, visual similarity, and burst detection across the selected scope.")
    rb.btn_dup_scan.clicked.connect(rb._on_dup_scan_clicked)
    scan_v.addWidget(rb.btn_dup_scan)
    scan_v.addStretch(1)
    rb.grp_dup_scan.content_layout.addWidget(scan_col)

    rb.btn_dup_stop = rb._make_btn("Stop\nScan", "reject", rb.grp_dup_scan, large=True)
    rb.btn_dup_stop.setEnabled(False)
    rb.btn_dup_stop.setVisible(False)
    rb.btn_dup_stop.clicked.connect(lambda: rb.action_triggered.emit("dup_stop"))

    rb.grp_dup_scan.adjust_to_content()
    hbox.addWidget(rb.grp_dup_scan)

    # Group 2: View
    rb.grp_dup_view = _RibbonGroupBox("View", page)
    rb._dup_mode_group = QButtonGroup(rb.grp_dup_view)
    rb._dup_mode_group.setExclusive(True)

    rb.btn_dup_mode_focus = rb._make_btn("Side-by-\nSide", "compare", rb.grp_dup_view, large=True, checkable=True)
    rb.btn_dup_mode_focus.setToolTip("Side-by-Side Mode\nInspect one duplicate group at a time with synchronized zoom and pan.")
    rb.btn_dup_mode_focus.setChecked(True)
    rb.btn_dup_mode_focus.clicked.connect(lambda: rb.action_triggered.emit("dup_mode:focus"))
    rb._dup_mode_group.addButton(rb.btn_dup_mode_focus)

    rb.btn_dup_mode_all = rb._make_btn("Grid", "layout_grid", rb.grp_dup_view, large=True, checkable=True)
    rb.btn_dup_mode_all.setToolTip("Grid Mode\nBrowse all duplicate and burst groups together in a scrolling grid.")
    rb.btn_dup_mode_all.clicked.connect(lambda: rb.action_triggered.emit("dup_mode:all"))
    rb._dup_mode_group.addButton(rb.btn_dup_mode_all)

    rb.btn_dup_compare = rb._make_btn("Compare", "compare", rb.grp_dup_view, large=True)
    rb.btn_dup_compare.setVisible(False)
    rb.btn_dup_compare.clicked.connect(lambda: rb.action_triggered.emit("dup_compare_selected"))

    rb.btn_dup_tag_pane = rb._make_btn("Info\nPane", "tag_caption_pane", rb.grp_dup_view, large=True, checkable=True)
    rb.btn_dup_tag_pane.setChecked(False)
    rb.btn_dup_tag_pane.setToolTip("Show Info Pane\nInspect and edit tags, people, ratings, and captions for the selected duplicate.")
    rb.btn_dup_tag_pane.toggled.connect(
        lambda checked: rb.action_triggered.emit(f"dup_toggle_tag_pane:{1 if checked else 0}")
    )

    for b in (rb.btn_dup_mode_focus, rb.btn_dup_mode_all, rb.btn_dup_tag_pane):
        rb.grp_dup_view.content_layout.addWidget(b)
    rb.grp_dup_view.adjust_to_content()
    hbox.addWidget(rb.grp_dup_view)

    # Group 3: Organize
    rb.grp_dup_sort = _RibbonGroupBox("Organize", page)
    rb.btn_dup_sort_group = rb._make_btn("Sort &\nGroup ▾", "sort", rb.grp_dup_sort, large=True)
    rb.btn_dup_sort_group.setMinimumWidth(68)
    rb.btn_dup_sort_group.setToolTip("Sort & Group\nOrganize and sort duplicate groups (also available via right-click in the workspace).")
    sg_menu = QMenu(rb.btn_dup_sort_group)
    grp_sub = sg_menu.addMenu("Group by")
    rb._dup_group_actions = {}
    for g_lbl, g_key in (
        ("None (Flat Feed)", "none"),
        ("Match Type", "match_type"),
        ("Folder", "folder"),
        ("Month taken", "month"),
    ):
        act = grp_sub.addAction(g_lbl)
        act.setCheckable(True)
        act.setChecked(g_key == "none")
        act.triggered.connect(lambda _=False, k=g_key: rb._on_dup_group_selected(k))
        rb._dup_group_actions[g_key] = act

    sort_sub = sg_menu.addMenu("Sort by")
    rb._dup_sort_actions = {}
    for s_lbl, s_key in (
        ("Recoverable Space", "reclaimable"),
        ("Similarity %", "similarity"),
        ("Photo Count", "count"),
        ("Newest Date", "date_desc"),
        ("Oldest Date", "date_asc"),
        ("Folder (A–Z)", "folder"),
    ):
        act = sort_sub.addAction(s_lbl)
        act.setCheckable(True)
        act.setChecked(s_key == "reclaimable")
        act.triggered.connect(lambda _=False, k=s_key: rb._on_dup_sort_selected(k))
        rb._dup_sort_actions[s_key] = act

    sg_menu.addSeparator()
    act_refresh = sg_menu.addAction("Refresh Scan")
    act_refresh.triggered.connect(lambda: rb.action_triggered.emit("dup_scan"))
    rb.btn_dup_sort_group.clicked.connect(
        lambda: sg_menu.exec(rb.btn_dup_sort_group.mapToGlobal(QPoint(0, rb.btn_dup_sort_group.height())))
    )
    rb.grp_dup_sort.content_layout.addWidget(rb.btn_dup_sort_group)
    rb.grp_dup_sort.adjust_to_content()
    hbox.addWidget(rb.grp_dup_sort)

    # Group 4: Clean Up
    rb.grp_dup_clean = _RibbonGroupBox("Clean Up", page)
    rb._dup_rule_short_labels = {
        "Highest Resolution": "Highest Res",
        "Largest File": "Largest File",
        "Oldest Date": "Oldest Date",
        "Most Metadata": "Most Metadata",
        "Best Sharpness": "Best Sharpness",
        "Original Filename": "Original Name",
    }
    pick_col = QWidget(rb.grp_dup_clean)
    pick_grid = QGridLayout(pick_col)
    pick_grid.setContentsMargins(4, 2, 4, 2)
    pick_grid.setHorizontalSpacing(6)
    pick_grid.setVerticalSpacing(4)

    lbl_ap = QLabel("Auto-Select:", pick_col)
    rb.btn_dup_autopick = rb._make_btn("Select Duplicates", "star", pick_col, large=False)
    rb.btn_dup_autopick.setFixedWidth(142)
    rb.btn_dup_autopick.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    rb.btn_dup_autopick.setToolTip("Auto-Select Duplicates\nTick duplicate copies in the currently visible groups while keeping the best copy.")
    autopick_menu = QMenu(rb.btn_dup_autopick)
    for rule_label in ("Highest Resolution", "Largest File", "Oldest Date", "Most Metadata", "Best Sharpness", "Original Filename"):
        act = autopick_menu.addAction(f"Keep {rule_label}")
        act.triggered.connect(lambda _=False, r=rule_label: rb._on_dup_autopick_selected(r))
    autopick_menu.addSeparator()
    act_unmark = autopick_menu.addAction("Clear Selection")
    act_unmark.triggered.connect(lambda: rb.action_triggered.emit("dup_unmark_all"))
    rb.btn_dup_autopick.setMenu(autopick_menu)

    saved_meta_mode = str(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_metadata_mode", "ask") or "ask")
    rb._dup_meta_short_labels = {
        "ask": "Ask on Delete",
        "always": "Auto-Merge",
        "never": "Don't Merge",
    }
    lbl_mm = QLabel("Metadata:", pick_col)
    rb.btn_dup_meta_mode = rb._make_btn(
        rb._dup_meta_short_labels.get(saved_meta_mode, "Ask on Delete"),
        "tag",
        pick_col,
        large=False,
    )
    rb.btn_dup_meta_mode.setFixedWidth(142)
    rb.btn_dup_meta_mode.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    rb.btn_dup_meta_mode.setToolTip(
        "Metadata Merge Policy\n"
        "Choose whether unique tags, people, captions, and higher star ratings "
        "from deleted duplicates are copied onto kept photos."
    )
    meta_menu = QMenu(rb.btn_dup_meta_mode)
    for m_lbl, m_key in (
        ("Ask in Confirmation", "ask"),
        ("Always Auto-Merge", "always"),
        ("Do Not Merge", "never"),
    ):
        act = meta_menu.addAction(m_lbl)
        act.triggered.connect(lambda _=False, m=m_key: rb._on_dup_meta_mode_selected(m))
    rb.btn_dup_meta_mode.setMenu(meta_menu)

    pick_grid.addWidget(lbl_ap, 0, 0)
    pick_grid.addWidget(rb.btn_dup_autopick, 0, 1)
    pick_grid.addWidget(lbl_mm, 1, 0)
    pick_grid.addWidget(rb.btn_dup_meta_mode, 1, 1)

    rb.btn_dup_backup = rb._make_btn("Move\nSelected…", "folder_open", rb.grp_dup_clean, large=True)
    rb.btn_dup_backup.setEnabled(False)
    rb.btn_dup_backup.setToolTip(
        "Move Selected Photos to Folder\n"
        "Archive all selected duplicate photos to a folder outside your library and remove them from the catalog."
    )
    rb.btn_dup_backup.clicked.connect(lambda: rb.action_triggered.emit("dup_backup"))

    rb.btn_dup_recycle = rb._make_btn("Delete\nSelected", "recycle_bin", rb.grp_dup_clean, large=True)
    rb.btn_dup_recycle.setEnabled(False)
    rb.btn_dup_recycle.setToolTip(
        "Delete Selected Duplicates\n"
        "Move all selected duplicate photos to the Windows Recycle Bin while keeping your best originals."
    )
    rb.btn_dup_recycle.clicked.connect(lambda: rb.action_triggered.emit("dup_recycle"))

    for b in (pick_col, rb.btn_dup_backup, rb.btn_dup_recycle):
        rb.grp_dup_clean.content_layout.addWidget(b)
    rb.grp_dup_clean.adjust_to_content()
    hbox.addWidget(rb.grp_dup_clean)

    # Group 5: Close
    rb.grp_dup_close = _RibbonGroupBox("Close", page)
    rb.btn_dup_close = rb._make_btn("Close\nView", "close_file", rb.grp_dup_close, large=True)
    rb.btn_dup_close.setToolTip("Close Duplicate Finder (Esc)\nReturn to the photo gallery.")
    rb.btn_dup_close.clicked.connect(lambda: rb.action_triggered.emit("dup_close"))
    rb.grp_dup_close.content_layout.addWidget(rb.btn_dup_close)
    rb.grp_dup_close.adjust_to_content()
    hbox.addWidget(rb.grp_dup_close)

    rb._dup_hint_labels = (lbl_loose, lbl_strict)
    rb._dup_field_labels = (lbl_ap, lbl_mm)
    rb._apply_duplicates_tab_theme(tok)

    hbox.addStretch(1)
    return page


def build_map_tab(rb: Any) -> QWidget:
    """Build the contextual 'Map' Ribbon tab (imports map_view lazily)."""
    from src.ui.map_view import _MapLocationSearchBox

    page = _RibbonPage()
    hbox = QHBoxLayout(page)
    hbox.setContentsMargins(4, 2, 4, 2)
    hbox.setSpacing(4)

    # Group 1: Location Search
    rb.grp_map_location = _RibbonGroupBox("Location Search", page)
    loc_holder = QWidget(rb.grp_map_location)
    loc_layout = QHBoxLayout(loc_holder)
    loc_layout.setContentsMargins(4, 0, 4, 0)
    loc_layout.setSpacing(4)

    rb.map_search_box = _MapLocationSearchBox(loc_holder)
    rb.map_search_box.location_chosen.connect(rb.map_location_chosen.emit)
    loc_layout.addWidget(rb.map_search_box)

    rb.btn_map_search_go = QPushButton("Go", loc_holder)
    rb.btn_map_search_go.setFixedHeight(26)
    rb.btn_map_search_go.setCursor(Qt.PointingHandCursor)
    rb.btn_map_search_go.setToolTip("Search location and fly map there")
    rb.btn_map_search_go.setStyleSheet(
        "QPushButton { background-color: #0066CC; color: #FFFFFF; border: 1px solid #0055AA; "
        "border-radius: 3px; padding: 2px 10px; font-family: 'Segoe UI', sans-serif; font-size: 9pt; font-weight: 600; } "
        "QPushButton:hover { background-color: #004D99; }"
    )
    rb.btn_map_search_go.clicked.connect(rb._on_map_search_go_clicked)
    loc_layout.addWidget(rb.btn_map_search_go)

    rb.grp_map_location.content_layout.addWidget(loc_holder, 0, Qt.AlignVCenter)
    rb.grp_map_location.adjust_to_content()
    hbox.addWidget(rb.grp_map_location)

    # Group 2: Map Style
    rb.grp_map_style = _RibbonGroupBox("Map Style", page)
    rb.map_style_btn_group = QButtonGroup(rb)
    rb.map_style_btn_group.setExclusive(True)

    rb.btn_map_style_light = rb._make_btn("Clean\n(Light)", "map_light", rb.grp_map_style, large=True, checkable=True)
    rb.btn_map_style_light.setChecked(True)
    rb.btn_map_style_light.setToolTip("Clean light road map style")
    rb.btn_map_style_light.clicked.connect(lambda: rb.action_triggered.emit("map_style_light"))

    rb.btn_map_style_street = rb._make_btn("Street\n(OSM)", "map_street", rb.grp_map_style, large=True, checkable=True)
    rb.btn_map_style_street.setToolTip("OpenStreetMap street map layer")
    rb.btn_map_style_street.clicked.connect(lambda: rb.action_triggered.emit("map_style_street"))

    rb.btn_map_style_satellite = rb._make_btn("Satellite", "map_satellite", rb.grp_map_style, large=True, checkable=True)
    rb.btn_map_style_satellite.setToolTip("Satellite aerial imagery layer")
    rb.btn_map_style_satellite.clicked.connect(lambda: rb.action_triggered.emit("map_style_satellite"))

    rb.btn_map_style_dark = rb._make_btn("Dark", "map_dark", rb.grp_map_style, large=True, checkable=True)
    rb.btn_map_style_dark.setToolTip("Dark map style (Esri Dark Gray Canvas)")
    rb.btn_map_style_dark.clicked.connect(lambda: rb.action_triggered.emit("map_style_dark"))

    for btn in (
        rb.btn_map_style_light,
        rb.btn_map_style_street,
        rb.btn_map_style_satellite,
        rb.btn_map_style_dark,
    ):
        rb.map_style_btn_group.addButton(btn)
        rb.grp_map_style.content_layout.addWidget(btn)
    hbox.addWidget(rb.grp_map_style)

    # Group 3: Map Filter
    rb.grp_map_filter = _RibbonGroupBox("Map Filter", page)

    rb.btn_map_fit_photos = rb._make_btn("Fit to\nphotos", "fit_photos", rb.grp_map_filter, large=True)
    rb.btn_map_fit_photos.setToolTip("Zoom the map to fit plotted photos")
    rb.btn_map_fit_photos.clicked.connect(lambda: rb.action_triggered.emit("map_fit_photos"))
    rb.grp_map_filter.content_layout.addWidget(rb.btn_map_fit_photos)

    rb.btn_map_view_grid = rb._make_btn("View area\nin grid", "view_area_grid", rb.grp_map_filter, large=True)
    rb.btn_map_view_grid.setToolTip("Filter the gallery grid to the currently visible map area")
    rb.btn_map_view_grid.clicked.connect(lambda: rb.action_triggered.emit("map_view_area_in_grid"))
    rb.grp_map_filter.content_layout.addWidget(rb.btn_map_view_grid)

    rb._map_filter_year = getattr(rb, "_map_filter_year", None)
    rb._map_filter_person_id = getattr(rb, "_map_filter_person_id", None)
    rb._map_filter_min_rating = getattr(rb, "_map_filter_min_rating", None)
    rb._map_people_names = dict(getattr(rb, "_map_people_names", {}) or {})

    map_filter_col = QVBoxLayout()
    map_filter_col.setContentsMargins(2, 1, 2, 1)
    map_filter_col.setSpacing(2)

    rb.btn_map_filter_year = rb._make_tool_btn("Year: All", "years", rb.grp_map_filter, large=False)
    rb.btn_map_filter_year.setCheckable(True)
    rb.btn_map_filter_year.setFixedHeight(22)
    rb.btn_map_filter_year.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    rb.btn_map_filter_year.setMinimumWidth(115)
    rb.btn_map_filter_year.setToolTip("Filter map pins by photo year")
    rb.menu_map_filter_year = QMenu(rb.btn_map_filter_year)
    rb.btn_map_filter_year.setMenu(rb.menu_map_filter_year)
    map_filter_col.addWidget(rb.btn_map_filter_year)

    rb.btn_map_filter_person = rb._make_tool_btn("Person: All", "person", rb.grp_map_filter, large=False)
    rb.btn_map_filter_person.setCheckable(True)
    rb.btn_map_filter_person.setFixedHeight(22)
    rb.btn_map_filter_person.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    rb.btn_map_filter_person.setMinimumWidth(115)
    rb.btn_map_filter_person.setToolTip("Filter map pins by tagged person")
    rb.menu_map_filter_person = QMenu(rb.btn_map_filter_person)
    rb.btn_map_filter_person.setMenu(rb.menu_map_filter_person)
    map_filter_col.addWidget(rb.btn_map_filter_person)

    rb.btn_map_filter_rating = rb._make_tool_btn("Rating: Any", "rating", rb.grp_map_filter, large=False)
    rb.btn_map_filter_rating.setCheckable(True)
    rb.btn_map_filter_rating.setFixedHeight(22)
    rb.btn_map_filter_rating.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    rb.btn_map_filter_rating.setMinimumWidth(115)
    rb.btn_map_filter_rating.setToolTip("Filter map pins by star rating")
    rb.menu_map_filter_rating = QMenu(rb.btn_map_filter_rating)
    rb.btn_map_filter_rating.setMenu(rb.menu_map_filter_rating)
    map_filter_col.addWidget(rb.btn_map_filter_rating)

    rb.grp_map_filter.content_layout.addLayout(map_filter_col)

    rb.btn_map_scope = rb._make_btn("Entire\nlibrary", "world_map", rb.grp_map_filter, large=True, checkable=True)
    rb.btn_map_scope.setToolTip(
        "Toggle between mapping only the active Grid view (Folder / Album / Search) or the Entire Library"
    )
    rb.btn_map_scope.toggled.connect(rb._on_map_scope_toggled)
    rb.grp_map_filter.content_layout.addWidget(rb.btn_map_scope)

    rb.btn_map_clear_filters = rb._make_btn("Clear\nfilters", "clear_filters", rb.grp_map_filter, large=True)
    rb.btn_map_clear_filters.setToolTip(
        "Clear active Year, Person, Rating, and Current view filters on the map"
    )
    rb.btn_map_clear_filters.setEnabled(False)
    rb.btn_map_clear_filters.clicked.connect(rb.clear_map_filters)
    rb.grp_map_filter.content_layout.addWidget(rb.btn_map_clear_filters)

    rb.grp_map_filter.adjust_to_content()
    hbox.addWidget(rb.grp_map_filter)

    # Group 4: Panes
    rb.grp_map_panes = _RibbonGroupBox("Panes", page)

    rb.btn_map_nav_pane = rb._make_btn("Navigation\npane", "pane_left", rb.grp_map_panes, large=True, checkable=True)
    rb.btn_map_nav_pane.setToolTip("Show or hide the Navigation pane (Ctrl+N)")
    rb.btn_map_nav_pane.clicked.connect(lambda: rb.action_triggered.emit("toggle_nav_pane"))
    rb.grp_map_panes.content_layout.addWidget(rb.btn_map_nav_pane)

    rb.btn_map_tag_pane = rb._make_btn("Tag and\ncaption pane", "pane_right", rb.grp_map_panes, large=True, checkable=True)
    rb.btn_map_tag_pane.setToolTip("Show or hide the Tag and caption pane (Ctrl+I)")
    rb.btn_map_tag_pane.clicked.connect(lambda: rb.action_triggered.emit("toggle_tag_pane"))
    rb.grp_map_panes.content_layout.addWidget(rb.btn_map_tag_pane)
    rb.grp_map_panes.adjust_to_content()
    hbox.addWidget(rb.grp_map_panes)

    # Group 5: Close
    rb.grp_map_close = _RibbonGroupBox("Close", page)
    rb.btn_map_close = rb._make_btn("Close\nmap", "close_file", rb.grp_map_close, large=True)
    rb.btn_map_close.setToolTip("Close World Map and return to Gallery (Esc)")
    rb.btn_map_close.clicked.connect(lambda: rb.action_triggered.emit("close_map"))
    rb.grp_map_close.content_layout.addWidget(rb.btn_map_close)
    hbox.addWidget(rb.grp_map_close)

    hbox.addStretch(1)
    return page


def build_create_studio_tab(rb: Any) -> QWidget:
    """Build the contextual 'Create Studio' Ribbon tab populated dynamically per workspace."""
    page = _RibbonPage()
    rb._create_studio_hbox = QHBoxLayout(page)
    rb._create_studio_hbox.setContentsMargins(4, 2, 4, 2)
    rb._create_studio_hbox.setSpacing(4)
    rb._create_studio_buttons = []
    rb._create_studio_action_btns = {}
    rb._create_studio_groups = []
    return page


def build_crop_tab(rb: Any) -> QWidget:
    """Build the contextual 'Crop & Perspective' Ribbon tab (imports crop_tool lazily)."""
    from src.ui.crop_tool import CropRatioComboBox

    tab = _RibbonPage()
    h = QHBoxLayout(tab)
    h.setContentsMargins(4, 2, 4, 2)
    h.setSpacing(4)

    rb._crop_syncing = False
    rb._crop_small_themed_buttons = []

    def _mk_small_btn(label: str, icon_kind: str, tip: str, parent_w: QWidget, *, right_pad: int = 6) -> QToolButton:
        btn = QToolButton(parent_w)
        btn.setObjectName("RibbonSmallBtn")
        btn.setText(label)
        btn.setIcon(make_wlpg_icon(icon_kind, 16))
        btn.setIconSize(QSize(16, 16))
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn.setAutoRaise(True)
        btn.setFixedHeight(22)
        btn.setToolTip(tip)
        btn.setProperty("_icon_kind", icon_kind)
        btn.setProperty("_icon_size", 16)
        rb._all_themed_buttons.append(btn)
        rb._crop_small_themed_buttons.append((btn, right_pad))
        return btn

    # Group 1: Aspect Ratio
    grp_ratio = _RibbonGroupBox("Aspect Ratio", tab)
    ratio_w = QWidget(grp_ratio)
    ratio_v = QVBoxLayout(ratio_w)
    ratio_v.setContentsMargins(2, 3, 2, 2)
    ratio_v.setSpacing(6)

    row_r1 = QHBoxLayout()
    row_r1.setContentsMargins(0, 0, 0, 0)
    row_r1.setSpacing(4)
    rb.combo_ribbon_crop_ratio = CropRatioComboBox(ratio_w)
    rb.combo_ribbon_crop_ratio.setFixedHeight(24)
    rb.combo_ribbon_crop_ratio.setMinimumWidth(132)
    rb.combo_ribbon_crop_ratio.setMaximumWidth(148)
    rb.combo_ribbon_crop_ratio.setStyleSheet(
        "QComboBox { background: #FFFFFF; color: #1E293B; border: 1px solid #B8C4D4; "
        "border-radius: 4px; padding: 1px 22px 1px 7px; font-family: 'Segoe UI'; font-size: 8.5pt; }"
        "QComboBox:hover { border-color: #60A5FA; }"
        "QComboBox::drop-down { border: none; width: 18px; }"
    )
    rb.combo_ribbon_crop_ratio.setToolTip("Crop aspect ratio preset")
    rb.combo_ribbon_crop_ratio.currentTextChanged.connect(
        lambda txt: rb.crop_ratio_text_changed.emit(txt) if not rb._crop_syncing else None
    )
    row_r1.addWidget(rb.combo_ribbon_crop_ratio)

    rb.btn_ribbon_crop_del_ratio = QToolButton(ratio_w)
    rb.btn_ribbon_crop_del_ratio.setIcon(make_wlpg_icon("delete", 14))
    rb.btn_ribbon_crop_del_ratio.setIconSize(QSize(14, 14))
    rb.btn_ribbon_crop_del_ratio.setFixedSize(24, 24)
    rb.btn_ribbon_crop_del_ratio.setAutoRaise(True)
    rb.btn_ribbon_crop_del_ratio.setToolTip("Delete selected custom aspect ratio")
    rb.btn_ribbon_crop_del_ratio.setVisible(False)
    rb.btn_ribbon_crop_del_ratio.clicked.connect(rb.crop_delete_ratio_requested.emit)
    row_r1.addWidget(rb.btn_ribbon_crop_del_ratio)
    ratio_v.addLayout(row_r1)

    row_r2 = QHBoxLayout()
    row_r2.setContentsMargins(0, 0, 0, 0)
    row_r2.setSpacing(4)
    rb.btn_ribbon_crop_swap = _mk_small_btn(
        "Swap Aspect", "swap_ratio",
        "Swap crop box orientation between Portrait and Landscape (X)",
        ratio_w,
    )
    rb.btn_ribbon_crop_swap.setFixedHeight(24)
    rb.btn_ribbon_crop_swap.clicked.connect(rb.crop_swap_ratio_requested.emit)
    row_r2.addWidget(rb.btn_ribbon_crop_swap)

    rb.ribbon_crop_custom_wrap = QWidget(ratio_w)
    cw_h = QHBoxLayout(rb.ribbon_crop_custom_wrap)
    cw_h.setContentsMargins(0, 0, 0, 0)
    cw_h.setSpacing(3)
    rb.spin_ribbon_crop_w = QDoubleSpinBox(rb.ribbon_crop_custom_wrap)
    rb.spin_ribbon_crop_w.setRange(0.1, 999.0)
    rb.spin_ribbon_crop_w.setDecimals(1)
    rb.spin_ribbon_crop_w.setValue(4.0)
    rb.spin_ribbon_crop_w.setFixedSize(56, 22)
    rb.spin_ribbon_crop_h = QDoubleSpinBox(rb.ribbon_crop_custom_wrap)
    rb.spin_ribbon_crop_h.setRange(0.1, 999.0)
    rb.spin_ribbon_crop_h.setDecimals(1)
    rb.spin_ribbon_crop_h.setValue(3.0)
    rb.spin_ribbon_crop_h.setFixedSize(56, 22)
    cw_h.addWidget(QLabel("W:", rb.ribbon_crop_custom_wrap))
    cw_h.addWidget(rb.spin_ribbon_crop_w)
    cw_h.addWidget(QLabel("× H:", rb.ribbon_crop_custom_wrap))
    cw_h.addWidget(rb.spin_ribbon_crop_h)
    rb.spin_ribbon_crop_w.valueChanged.connect(
        lambda _v: rb.crop_custom_ratio_changed.emit(rb.spin_ribbon_crop_w.value(), rb.spin_ribbon_crop_h.value())
        if not rb._crop_syncing else None
    )
    rb.spin_ribbon_crop_h.valueChanged.connect(
        lambda _v: rb.crop_custom_ratio_changed.emit(rb.spin_ribbon_crop_w.value(), rb.spin_ribbon_crop_h.value())
        if not rb._crop_syncing else None
    )
    rb.ribbon_crop_custom_wrap.setVisible(False)
    row_r2.addWidget(rb.ribbon_crop_custom_wrap)
    row_r2.addStretch(1)
    ratio_v.addLayout(row_r2)

    grp_ratio.content_layout.addWidget(ratio_w)
    h.addWidget(grp_ratio)

    # Group 2: Orientation & Grid
    grp_orient = _RibbonGroupBox("Orientation", tab)
    ori_col = QWidget(grp_orient)
    ori_v = QVBoxLayout(ori_col)
    ori_v.setContentsMargins(2, 1, 2, 1)
    ori_v.setSpacing(2)

    rb.btn_ribbon_crop_flip_h = _mk_small_btn("Flip horizontal", "flip_h", "Mirror photo left-to-right", ori_col)
    rb.btn_ribbon_crop_flip_h.setCheckable(True)
    rb.btn_ribbon_crop_flip_h.toggled.connect(
        lambda c: rb.crop_flip_h_toggled.emit(c) if not rb._crop_syncing else None
    )
    rb.btn_ribbon_crop_flip_v = _mk_small_btn("Flip vertical", "flip_v", "Mirror photo top-to-bottom", ori_col)
    rb.btn_ribbon_crop_flip_v.setCheckable(True)
    rb.btn_ribbon_crop_flip_v.toggled.connect(
        lambda c: rb.crop_flip_v_toggled.emit(c) if not rb._crop_syncing else None
    )

    rb.btn_ribbon_crop_grid = _mk_small_btn(
        "Grid: 3×3", "crop_grid", "Choose composition & alignment grid (G)", ori_col, right_pad=18
    )
    rb.btn_ribbon_crop_grid.setPopupMode(QToolButton.InstantPopup)
    grid_menu = QMenu(rb.btn_ribbon_crop_grid)
    rb._ribbon_crop_grid_actions = {}
    for mode_id, label in (
        ("thirds", "Rule of Thirds (3×3)"),
        ("fine", "Fine Grid (9×9)"),
        ("golden", "Golden Ratio"),
        ("diagonals", "Diagonals"),
        ("crosshair", "Center Crosshair"),
        ("none", "No Grid"),
    ):
        act = grid_menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(mode_id == "thirds")
        act.triggered.connect(lambda _checked=False, m=mode_id: rb.crop_grid_mode_changed.emit(m))
        rb._ribbon_crop_grid_actions[mode_id] = act
    rb.btn_ribbon_crop_grid.setMenu(grid_menu)
    rb._apply_menu_polish(grid_menu)

    ori_v.addWidget(rb.btn_ribbon_crop_flip_h, 0, Qt.AlignLeft)
    ori_v.addWidget(rb.btn_ribbon_crop_flip_v, 0, Qt.AlignLeft)
    ori_v.addWidget(rb.btn_ribbon_crop_grid, 0, Qt.AlignLeft)
    grp_orient.content_layout.addWidget(ori_col)
    h.addWidget(grp_orient)

    # Group 3: Straighten & Perspective
    grp_geo = _RibbonGroupBox("Straighten & Perspective", tab)
    geo_w = QWidget(grp_geo)
    geo_grid = QGridLayout(geo_w)
    geo_grid.setContentsMargins(4, 0, 4, 0)
    geo_grid.setHorizontalSpacing(6)
    geo_grid.setVerticalSpacing(2)

    def _make_geo_slider(min_v: int, max_v: int, tip: str, on_val, on_start, on_end) -> tuple[QSlider, QLabel]:
        sl = QSlider(Qt.Horizontal, geo_w)
        sl.setRange(min_v, max_v)
        sl.setValue(0)
        sl.setFixedWidth(124)
        sl.setFixedHeight(20)
        sl.setCursor(Qt.SizeHorCursor)
        sl.setToolTip(tip)
        sl.valueChanged.connect(lambda v: on_val(v) if not rb._crop_syncing else None)
        sl.sliderPressed.connect(on_start)
        sl.sliderReleased.connect(on_end)
        lbl = QLabel("0", geo_w)
        lbl.setFixedWidth(38)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        return sl, lbl

    lbl_str = QLabel("Straighten:", geo_w)
    rb.sl_ribbon_straighten, rb.lbl_ribbon_straighten = _make_geo_slider(
        -150, 150,
        "Rotate photo (-15° to +15°). Double-click to reset to 0°.",
        lambda v: (rb.lbl_ribbon_straighten.setText(f"{v / 10.0:.1f}°"), rb.crop_straighten_changed.emit(v / 10.0)),
        rb.crop_straighten_drag_started.emit,
        rb.crop_straighten_drag_ended.emit,
    )
    rb.lbl_ribbon_straighten.setText("0.0°")
    rb.btn_ribbon_straighten_line = _mk_small_btn(
        "Line", "straighten_line", "Draw a line along a horizon or vertical edge to level", geo_w, right_pad=6
    )
    rb.btn_ribbon_straighten_line.setCheckable(True)
    rb.btn_ribbon_straighten_line.toggled.connect(
        lambda c: rb.crop_straighten_line_toggled.emit(c) if not rb._crop_syncing else None
    )
    geo_grid.addWidget(lbl_str, 0, 0)
    geo_grid.addWidget(rb.sl_ribbon_straighten, 0, 1)
    geo_grid.addWidget(rb.lbl_ribbon_straighten, 0, 2)
    geo_grid.addWidget(rb.btn_ribbon_straighten_line, 0, 3, Qt.AlignLeft)

    lbl_pv = QLabel("Vertical:", geo_w)
    rb.sl_ribbon_persp_v, rb.lbl_ribbon_persp_v = _make_geo_slider(
        -100, 100,
        "Vertical perspective / keystone correction (-100 to +100). Double-click to reset.",
        lambda v: (rb.lbl_ribbon_persp_v.setText(f"{v:+d}" if v != 0 else "0"), rb.crop_perspective_v_changed.emit(float(v))),
        rb.crop_perspective_drag_started.emit,
        rb.crop_perspective_drag_ended.emit,
    )
    rb.btn_ribbon_persp_auto = _mk_small_btn(
        "Auto", "perspective_auto", "Auto-level horizon & converging verticals (click arrow for modes)", geo_w, right_pad=18
    )
    rb.btn_ribbon_persp_auto.setPopupMode(QToolButton.MenuButtonPopup)
    rb.btn_ribbon_persp_auto.clicked.connect(lambda: rb.crop_auto_perspective_requested.emit("vertical"))
    auto_menu = QMenu(rb.btn_ribbon_persp_auto)
    auto_menu.addAction("Auto Vertical + Horizon", lambda: rb.crop_auto_perspective_requested.emit("vertical"))
    auto_menu.addAction("Auto Straighten Only", lambda: rb.crop_auto_perspective_requested.emit("straighten"))
    auto_menu.addAction("Auto Full Perspective", lambda: rb.crop_auto_perspective_requested.emit("full"))
    rb.btn_ribbon_persp_auto.setMenu(auto_menu)
    rb._apply_menu_polish(auto_menu)
    geo_grid.addWidget(lbl_pv, 1, 0)
    geo_grid.addWidget(rb.sl_ribbon_persp_v, 1, 1)
    geo_grid.addWidget(rb.lbl_ribbon_persp_v, 1, 2)
    geo_grid.addWidget(rb.btn_ribbon_persp_auto, 1, 3, Qt.AlignLeft)

    lbl_ph = QLabel("Horizontal:", geo_w)
    rb.sl_ribbon_persp_h, rb.lbl_ribbon_persp_h = _make_geo_slider(
        -100, 100,
        "Horizontal perspective correction (-100 to +100). Double-click to reset.",
        lambda v: (rb.lbl_ribbon_persp_h.setText(f"{v:+d}" if v != 0 else "0"), rb.crop_perspective_h_changed.emit(float(v))),
        rb.crop_perspective_drag_started.emit,
        rb.crop_perspective_drag_ended.emit,
    )
    rb.btn_ribbon_guided_upright = _mk_small_btn(
        "Guided", "straighten_line", "Guided Upright: drag 2-4 vertical or horizontal lines along edges", geo_w, right_pad=6
    )
    rb.btn_ribbon_guided_upright.setCheckable(True)
    rb.btn_ribbon_guided_upright.toggled.connect(
        lambda c: rb.crop_guided_upright_toggled.emit(c) if not rb._crop_syncing else None
    )
    rb.btn_ribbon_geo_reset = _mk_small_btn(
        "Reset", "crop_reset", "Reset Straighten, Perspective, and Flip to neutral", geo_w, right_pad=6
    )
    rb.btn_ribbon_geo_reset.clicked.connect(rb.crop_reset_geometry_requested.emit)
    row2_btns = QHBoxLayout()
    row2_btns.setContentsMargins(0, 0, 0, 0)
    row2_btns.setSpacing(3)
    row2_btns.addWidget(rb.btn_ribbon_guided_upright)
    row2_btns.addWidget(rb.btn_ribbon_geo_reset)
    geo_grid.addWidget(lbl_ph, 2, 0)
    geo_grid.addWidget(rb.sl_ribbon_persp_h, 2, 1)
    geo_grid.addWidget(rb.lbl_ribbon_persp_h, 2, 2)
    geo_grid.addLayout(row2_btns, 2, 3, Qt.AlignLeft)

    for w_dbl in (
        rb.sl_ribbon_straighten, rb.lbl_ribbon_straighten,
        rb.sl_ribbon_persp_v, rb.lbl_ribbon_persp_v,
        rb.sl_ribbon_persp_h, rb.lbl_ribbon_persp_h,
    ):
        w_dbl.installEventFilter(rb)

    grp_geo.content_layout.addWidget(geo_w)
    h.addWidget(grp_geo)

    # Group 4: Fill
    grp_fill = _RibbonGroupBox("Fill", tab)
    rb.btn_ribbon_crop_ai_expand = rb._make_btn("AI\nExpand", "ai_expand", grp_fill, large=True)
    rb.btn_ribbon_crop_ai_expand.setToolTip(
        "Fill empty rotated/perspective wedges or expanded margins using LaMa AI"
    )
    rb.btn_ribbon_crop_ai_expand.setCheckable(True)
    rb.btn_ribbon_crop_ai_expand.toggled.connect(
        lambda c: rb.crop_ai_expand_toggled.emit(c) if not rb._crop_syncing else None
    )
    grp_fill.content_layout.addWidget(rb.btn_ribbon_crop_ai_expand)
    h.addWidget(grp_fill)

    # Group 5: Close
    grp_close = _RibbonGroupBox("Close", tab)
    rb.btn_ribbon_crop_apply = rb._make_btn("Apply\ncrop", "crop_apply", grp_close, large=True)
    rb.btn_ribbon_crop_apply.setToolTip("Apply crop, straighten & perspective (Enter)")
    rb.btn_ribbon_crop_apply.clicked.connect(rb.crop_apply_requested.emit)
    rb.btn_ribbon_crop_cancel = rb._make_btn("Cancel\ncrop", "close_file", grp_close, large=True)
    rb.btn_ribbon_crop_cancel.setToolTip("Cancel crop & perspective changes (Esc)")
    rb.btn_ribbon_crop_cancel.clicked.connect(rb.crop_cancel_requested.emit)
    grp_close.content_layout.addWidget(rb.btn_ribbon_crop_apply)
    grp_close.content_layout.addWidget(rb.btn_ribbon_crop_cancel)
    h.addWidget(grp_close)

    h.addStretch(1)
    return tab
