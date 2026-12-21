"""
Consolidated Find -> Date taken Visual Calendar Density Heatmap Popover (v0.33.0 Part 3).

Provides a two-column Qt.Popup widget with:
- Left column: one-click relative date presets (Today, Yesterday, This week, Last 30 days,
  This month, Last month, This year, Last year, On This Day, and Clear date filter).
- Right panel: 3-mode segmented switch (Days | Months | Years) powered by
  src.db.timeline_queries, with 0..4 log-scaled heatmap shading, Shift+Click custom
  date ranges, "Any year" month pills, and WLPG-style year-grouped 4x3 month grids.
"""

from __future__ import annotations

import calendar
import datetime
import time
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.db.timeline_queries import (
    compute_heatmap_level,
    get_timeline_any_year_month_counts,
    get_timeline_daily_counts,
    get_timeline_month_counts,
    get_timeline_year_counts,
)
from src.ui.theme_tokens import (
    ThemeTokens,
    build_combobox_qss,
    contrast_ratio,
    get_theme_tokens,
    scrollbar_qss,
)


_PRESET_ITEMS: tuple[tuple[str, str], ...] = (
    ("Today", "today"),
    ("Yesterday", "yesterday"),
    ("This week", "this_week"),
    ("Last 30 days", "last_30_days"),
    ("This month", "this_month"),
    ("Last month", "last_month"),
    ("This year", "this_year"),
    ("Last year", "last_year"),
    ("On This Day", "on_this_day"),
)


def _blend_hex(base_hex: str, overlay_hex: str, alpha: float) -> str:
    """Blends overlay_hex onto base_hex with factor alpha in [0.0, 1.0]."""
    b = QColor(base_hex)
    o = QColor(overlay_hex)
    r = round(b.red() * (1.0 - alpha) + o.red() * alpha)
    g = round(b.green() * (1.0 - alpha) + o.green() * alpha)
    bl = round(b.blue() * (1.0 - alpha) + o.blue() * alpha)
    return f"#{r:02X}{g:02X}{bl:02X}"


def _pick_wcag_text(bg_hex: str, tok: ThemeTokens) -> str:
    """Chooses text_primary or text_on_accent (or fallback) for >= 4.5:1 contrast."""
    c1 = contrast_ratio(tok.text_primary, bg_hex)
    c2 = contrast_ratio(tok.text_on_accent, bg_hex)
    if c1 >= c2 and c1 >= 4.5:
        return tok.text_primary
    if c2 >= 4.5:
        return tok.text_on_accent
    # Fallback to pure white / dark slate if theme accent is mid-tone
    cw = contrast_ratio("#FFFFFF", bg_hex)
    cd = contrast_ratio("#0F172A", bg_hex)
    return "#FFFFFF" if cw >= cd else "#0F172A"


def format_date_range_label(start_iso: str, end_iso: str) -> str:
    """Formats a single day or inclusive ISO date range for scope bar chips."""
    y1, m1, d1 = (int(p) for p in start_iso.split("-"))
    y2, m2, d2 = (int(p) for p in end_iso.split("-"))
    if start_iso == end_iso:
        return f"{d1} {calendar.month_abbr[m1]} {y1}"
    if y1 == y2 and m1 == m2:
        return f"{d1}–{d2} {calendar.month_abbr[m1]} {y1}"
    if y1 == y2:
        return f"{d1} {calendar.month_abbr[m1]} – {d2} {calendar.month_abbr[m2]} {y1}"
    return f"{d1} {calendar.month_abbr[m1]} {y1} – {d2} {calendar.month_abbr[m2]} {y2}"


def compute_preset_date_range(code: str) -> tuple[int, int, str] | None:
    """Computes (start_ts, end_ts, chip_label) for relative date preset codes."""
    now = datetime.datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if code == "today":
        s, e, lbl = today_start, today_start + datetime.timedelta(days=1) - datetime.timedelta(seconds=1), "Today"
    elif code == "yesterday":
        s, e, lbl = today_start - datetime.timedelta(days=1), today_start - datetime.timedelta(seconds=1), "Yesterday"
    elif code == "this_week":
        s = today_start - datetime.timedelta(days=today_start.weekday())
        e, lbl = s + datetime.timedelta(days=7) - datetime.timedelta(seconds=1), "This week"
    elif code == "last_week":
        s = today_start - datetime.timedelta(days=today_start.weekday() + 7)
        e, lbl = s + datetime.timedelta(days=7) - datetime.timedelta(seconds=1), "Last week"
    elif code == "last_30_days":
        s = today_start - datetime.timedelta(days=29)
        e, lbl = today_start + datetime.timedelta(days=1) - datetime.timedelta(seconds=1), "Last 30 days"
    elif code == "this_month":
        last_day = calendar.monthrange(now.year, now.month)[1]
        s, e, lbl = today_start.replace(day=1), today_start.replace(day=last_day, hour=23, minute=59, second=59), "This month"
    elif code == "last_month":
        mo = now.month - 1 if now.month > 1 else 12
        yr = now.year if now.month > 1 else now.year - 1
        last_day = calendar.monthrange(yr, mo)[1]
        s, e, lbl = datetime.datetime(yr, mo, 1, 0, 0, 0), datetime.datetime(yr, mo, last_day, 23, 59, 59), "Last month"
    elif code == "this_year":
        s, e, lbl = datetime.datetime(now.year, 1, 1, 0, 0, 0), datetime.datetime(now.year, 12, 31, 23, 59, 59), "This year"
    elif code == "last_year":
        s, e, lbl = datetime.datetime(now.year - 1, 1, 1, 0, 0, 0), datetime.datetime(now.year - 1, 12, 31, 23, 59, 59), "Last year"
    else:
        return None
    return int(s.timestamp()), int(e.timestamp()), lbl


def _fmt_items_tooltip(prefix: str, count: int) -> str:
    if count <= 0:
        return f"{prefix} — No items"
    noun = "item" if count == 1 else "items"
    return f"{prefix} — {count:,} {noun}"


class _HeatmapTileButton(QPushButton):
    """Clickable heatmap tile that preserves Shift modifier state on press/click."""

    clicked_with_shift = Signal(bool)

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._shift_held = False
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event: Any) -> None:
        self._shift_held = bool(event.modifiers() & Qt.ShiftModifier)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            shift = self._shift_held or bool(event.modifiers() & Qt.ShiftModifier)
            self._shift_held = False
            self.setDown(False)
            self.clicked_with_shift.emit(shift)
            event.accept()
            return
        self._shift_held = False
        super().mouseReleaseEvent(event)


class DateHeatmapPopover(QFrame):
    """
    Two-column consolidated Date taken calendar density heatmap popover.
    """

    preset_selected = Signal(str)
    date_range_selected = Signal(str, str, str)  # (start_iso, end_iso, label)
    any_year_month_selected = Signal(int)        # month 1..12
    year_month_selected = Signal(int, int)       # (year, month)
    year_selected = Signal(int)                  # year
    clear_date_requested = Signal()
    open_timeline_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        repo: Any = None,
        theme_name: str = "wlpg_aero",
    ) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("DateHeatmapPopover")
        self.setFixedSize(536, 396)

        self._repo = repo
        self._theme_name = theme_name
        self._tokens: ThemeTokens = get_theme_tokens(theme_name)
        self._mode: str = "days"

        now = datetime.date.today()
        self._view_year: int = now.year
        self._view_month: int = now.month
        self._range_anchor_iso: str | None = None
        self._syncing_combos: bool = False
        self._anchor_widget: QWidget | None = None
        self._dismissed_by_anchor_ts: float = 0.0

        # Per-open cached counts
        self._year_counts: list[tuple[int, int]] | None = None
        self._month_counts: dict[tuple[int, int], int] | None = None
        self._any_year_month_counts: dict[int, int] | None = None
        self._daily_cache: dict[tuple[int, int], dict[str, int]] = {}

        self._day_buttons: list[_HeatmapTileButton] = []
        self._any_month_buttons: list[QPushButton] = []
        self._legend_swatches: list[QLabel] = []

        self._build_ui()
        self.apply_theme(theme_name)

    def set_repository(self, repo: Any) -> None:
        self._repo = repo
        self.invalidate_cache()

    def invalidate_cache(self) -> None:
        self._year_counts = None
        self._month_counts = None
        self._any_year_month_counts = None
        self._daily_cache.clear()

    def _include_private(self) -> bool:
        return bool(getattr(self._repo, "include_private", False)) if self._repo is not None else False

    def _ensure_summary_counts(self) -> None:
        if self._repo is None:
            if self._year_counts is None:
                self._year_counts = []
            if self._month_counts is None:
                self._month_counts = {}
            if self._any_year_month_counts is None:
                self._any_year_month_counts = {}
            return
        inc = self._include_private()
        if self._year_counts is None:
            self._year_counts = get_timeline_year_counts(self._repo, include_private=inc)
        if self._month_counts is None:
            self._month_counts = get_timeline_month_counts(self._repo, include_private=inc)
        if self._any_year_month_counts is None:
            self._any_year_month_counts = get_timeline_any_year_month_counts(self._repo, include_private=inc)

    def _get_daily_counts(self, year: int, month: int) -> dict[str, int]:
        key = (year, month)
        if key not in self._daily_cache:
            if self._repo is None:
                self._daily_cache[key] = {}
            else:
                self._daily_cache[key] = get_timeline_daily_counts(
                    self._repo, year, month, include_private=self._include_private()
                )
        return self._daily_cache[key]

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(6)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)

        # --- Left Quick-Presets Column ---
        self._left_panel = QWidget(self)
        self._left_panel.setFixedWidth(148)
        left_lay = QVBoxLayout(self._left_panel)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(2)

        self._presets_title = QLabel("Quick presets", self._left_panel)
        left_lay.addWidget(self._presets_title)

        self._preset_buttons: list[QPushButton] = []
        for label, code in _PRESET_ITEMS:
            btn = QPushButton(label, self._left_panel)
            btn.setObjectName("PresetBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, cd=code: self._on_preset_clicked(cd))
            left_lay.addWidget(btn)
            self._preset_buttons.append(btn)

        self._repair_sep = QFrame(self._left_panel)
        self._repair_sep.setFrameShape(QFrame.HLine)
        self._repair_sep.setFixedHeight(1)
        left_lay.addSpacing(3)
        left_lay.addWidget(self._repair_sep)
        left_lay.addSpacing(3)

        self._repair_title = QLabel("Date repair", self._left_panel)
        left_lay.addWidget(self._repair_title)

        self.btn_missing_date = QPushButton("Missing capture date", self._left_panel)
        self.btn_missing_date.setObjectName("PresetBtn")
        self.btn_missing_date.setCursor(Qt.PointingHandCursor)
        self.btn_missing_date.setToolTip("Show files whose EXIF/catalog capture date (Date taken) is missing")
        self.btn_missing_date.clicked.connect(lambda: self._on_preset_clicked("missing_date_taken"))
        left_lay.addWidget(self.btn_missing_date)

        self.btn_suspect_dates = QPushButton("Suspect dates", self._left_panel)
        self.btn_suspect_dates.setObjectName("PresetBtn")
        self.btn_suspect_dates.setCursor(Qt.PointingHandCursor)
        self.btn_suspect_dates.setToolTip(
            "Show files with future dates, pre-1980/zero dates, or capture years differing by 2+ years from a leading folder year (e.g. 2022 in a 2014 Trip folder)"
        )
        self.btn_suspect_dates.clicked.connect(lambda: self._on_preset_clicked("suspect_dates"))
        left_lay.addWidget(self.btn_suspect_dates)

        self._preset_sep = QFrame(self._left_panel)
        self._preset_sep.setFrameShape(QFrame.HLine)
        self._preset_sep.setFixedHeight(1)
        left_lay.addSpacing(3)
        left_lay.addWidget(self._preset_sep)
        left_lay.addSpacing(3)

        self.btn_clear_date = QPushButton("Clear date filter", self._left_panel)
        self.btn_clear_date.setObjectName("ClearPresetBtn")
        self.btn_clear_date.setCursor(Qt.PointingHandCursor)
        self.btn_clear_date.clicked.connect(self._on_clear_clicked)
        left_lay.addWidget(self.btn_clear_date)
        left_lay.addStretch(1)

        body.addWidget(self._left_panel)

        # Vertical divider
        self._v_div = QFrame(self)
        self._v_div.setFrameShape(QFrame.VLine)
        self._v_div.setFixedWidth(1)
        body.addWidget(self._v_div)

        # --- Right Interactive Heatmap Panel ---
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)

        # Segmented 3-mode switch
        self._mode_bar = QFrame(self)
        self._mode_bar.setObjectName("SegmentedSwitch")
        seg_lay = QHBoxLayout(self._mode_bar)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)

        self.btn_mode_days = QPushButton("Days", self._mode_bar)
        self.btn_mode_months = QPushButton("Months", self._mode_bar)
        self.btn_mode_years = QPushButton("Years", self._mode_bar)
        for idx, (btn, mode_key) in enumerate(
            ((self.btn_mode_days, "days"), (self.btn_mode_months, "months"), (self.btn_mode_years, "years"))
        ):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setObjectName("SegBtn")
            self._mode_group.addButton(btn, idx)
            btn.clicked.connect(lambda _c=False, mk=mode_key: self.set_mode(mk))
            seg_lay.addWidget(btn)
        self.btn_mode_days.setChecked(True)
        right.addWidget(self._mode_bar)

        # Mode containers (stacked manually via visibility to avoid QStackedWidget overhead)
        self._days_page = QWidget(self)
        self._build_days_page(self._days_page)
        right.addWidget(self._days_page, 1)

        self._months_page = QWidget(self)
        self._build_months_page(self._months_page)
        self._months_page.setVisible(False)
        right.addWidget(self._months_page, 1)

        self._years_page = QWidget(self)
        self._build_years_page(self._years_page)
        self._years_page.setVisible(False)
        right.addWidget(self._years_page, 1)

        body.addLayout(right, 1)
        root.addLayout(body, 1)

        # --- Footer Bar ---
        self._footer_sep = QFrame(self)
        self._footer_sep.setFrameShape(QFrame.HLine)
        self._footer_sep.setFixedHeight(1)
        root.addWidget(self._footer_sep)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 2, 2, 0)
        footer.setSpacing(6)

        self._lbl_less = QLabel("Less", self)
        footer.addWidget(self._lbl_less)
        for _ in range(5):
            sw = QLabel(self)
            sw.setFixedSize(11, 11)
            self._legend_swatches.append(sw)
            footer.addWidget(sw)
        self._lbl_more = QLabel("More", self)
        footer.addWidget(self._lbl_more)
        footer.addStretch(1)

        self.btn_open_timeline = QPushButton("Open Visual Timeline…", self)
        self.btn_open_timeline.setObjectName("TimelineLinkBtn")
        self.btn_open_timeline.setCursor(Qt.PointingHandCursor)
        self.btn_open_timeline.clicked.connect(self._on_open_timeline_clicked)
        footer.addWidget(self.btn_open_timeline)
        root.addLayout(footer)

    def _build_days_page(self, container: QWidget) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(4)

        self.btn_prev_month = QPushButton("◀", container)
        self.btn_prev_month.setFixedSize(26, 24)
        self.btn_prev_month.setCursor(Qt.PointingHandCursor)
        self.btn_prev_month.clicked.connect(lambda: self._step_month(-1))
        nav.addWidget(self.btn_prev_month)

        self.cmb_month = QComboBox(container)
        for m in range(1, 13):
            self.cmb_month.addItem(calendar.month_name[m], m)
        self.cmb_month.currentIndexChanged.connect(self._on_month_combo_changed)
        nav.addWidget(self.cmb_month, 1)

        self.cmb_year = QComboBox(container)
        self.cmb_year.currentIndexChanged.connect(self._on_year_combo_changed)
        nav.addWidget(self.cmb_year)

        self.btn_next_month = QPushButton("▶", container)
        self.btn_next_month.setFixedSize(26, 24)
        self.btn_next_month.setCursor(Qt.PointingHandCursor)
        self.btn_next_month.clicked.connect(lambda: self._step_month(1))
        nav.addWidget(self.btn_next_month)

        lay.addLayout(nav)

        self._days_hint = QLabel("Click a day · Shift+Click for range", container)
        lay.addWidget(self._days_hint)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(3)
        self._weekday_labels: list[QLabel] = []
        for col, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            lbl = QLabel(name, container)
            lbl.setAlignment(Qt.AlignCenter)
            self._weekday_labels.append(lbl)
            grid.addWidget(lbl, 0, col)

        for row in range(6):
            for col in range(7):
                btn = _HeatmapTileButton("", container)
                btn.setFixedHeight(32)
                btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                btn.clicked_with_shift.connect(lambda shift, b=btn: self._on_day_tile_clicked(b, shift))
                self._day_buttons.append(btn)
                grid.addWidget(btn, row + 1, col)

        lay.addLayout(grid)
        lay.addStretch(1)

    def _build_months_page(self, container: QWidget) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._lbl_any_year = QLabel("Any year", container)
        lay.addWidget(self._lbl_any_year)

        any_grid = QGridLayout()
        any_grid.setContentsMargins(0, 0, 0, 0)
        any_grid.setSpacing(3)
        for m in range(1, 13):
            btn = QPushButton(calendar.month_abbr[m], container)
            btn.setFixedHeight(24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, mn=m: self._on_any_year_month_clicked(mn))
            self._any_month_buttons.append(btn)
            any_grid.addWidget(btn, (m - 1) // 6, (m - 1) % 6)
        lay.addLayout(any_grid)

        self._months_scroll = QScrollArea(container)
        self._months_scroll.setWidgetResizable(True)
        self._months_scroll.setFrameShape(QFrame.NoFrame)
        self._months_scroll_content = QWidget(self._months_scroll)
        self._months_scroll_lay = QVBoxLayout(self._months_scroll_content)
        self._months_scroll_lay.setContentsMargins(0, 2, 4, 2)
        self._months_scroll_lay.setSpacing(8)
        self._months_scroll.setWidget(self._months_scroll_content)
        lay.addWidget(self._months_scroll, 1)

    def _build_years_page(self, container: QWidget) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self._years_scroll = QScrollArea(container)
        self._years_scroll.setWidgetResizable(True)
        self._years_scroll.setFrameShape(QFrame.NoFrame)
        self._years_scroll_content = QWidget(self._years_scroll)
        self._years_grid_lay = QGridLayout(self._years_scroll_content)
        self._years_grid_lay.setContentsMargins(0, 2, 4, 2)
        self._years_grid_lay.setSpacing(6)
        self._years_scroll.setWidget(self._years_scroll_content)
        lay.addWidget(self._years_scroll, 1)

    def current_mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        norm = mode.lower().strip()
        if norm not in ("days", "months", "years"):
            return
        self._mode = norm
        self.btn_mode_days.setChecked(norm == "days")
        self.btn_mode_months.setChecked(norm == "months")
        self.btn_mode_years.setChecked(norm == "years")
        self._days_page.setVisible(norm == "days")
        self._months_page.setVisible(norm == "months")
        self._years_page.setVisible(norm == "years")
        self._render_active_mode()

    def set_view_year_month(self, year: int, month: int) -> None:
        self._view_year = int(year)
        self._view_month = max(1, min(12, int(month)))
        if self._mode == "days":
            self._render_days_mode()

    def should_suppress_reopen(self, anchor_widget: QWidget | None = None, window_s: float = 0.4) -> bool:
        """Returns True once if the popup was just dismissed by clicking anchor_widget."""
        ts = self._dismissed_by_anchor_ts
        if ts <= 0.0:
            return False
        self._dismissed_by_anchor_ts = 0.0
        if (time.monotonic() - ts) > window_s:
            return False
        if anchor_widget is not None and self._anchor_widget is not None and anchor_widget is not self._anchor_widget:
            return False
        return True

    def hideEvent(self, event: Any) -> None:
        anchor = self._anchor_widget
        if anchor is not None:
            anchor_global = QRect(anchor.mapToGlobal(QPoint(0, 0)), anchor.size())
            if anchor_global.contains(QCursor.pos()):
                self._dismissed_by_anchor_ts = time.monotonic()
            if hasattr(anchor, "setDown"):
                anchor.setDown(False)
            anchor.setAttribute(Qt.WA_UnderMouse, False)
            anchor.update()
        super().hideEvent(event)

    def refresh_and_show(self, anchor_widget: QWidget | None = None, global_pos: QPoint | None = None) -> None:
        """Refreshes cached counts from catalog.db and toggles/shows the popup anchored to a widget."""
        if self.isVisible():
            self.hide()
            return
        if self.should_suppress_reopen(anchor_widget):
            return
        self._anchor_widget = anchor_widget
        self.invalidate_cache()
        self._range_anchor_iso = None
        self._ensure_summary_counts()
        # Default to most recent populated year/month if current month is empty and years exist
        if self._year_counts:
            cur_ym = (self._view_year, self._view_month)
            if self._month_counts and cur_ym not in self._month_counts:
                latest_yr = self._year_counts[0][0]
                yr_months = [m for (y, m) in self._month_counts if y == latest_yr]
                if yr_months:
                    self._view_year = latest_yr
                    self._view_month = max(yr_months)
        self._populate_year_combo()
        self._render_active_mode()

        if global_pos is None and anchor_widget is not None:
            below = anchor_widget.mapToGlobal(QPoint(0, anchor_widget.height() + 4))
            global_pos = below
        if global_pos is not None:
            screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                x = max(avail.left() + 4, min(global_pos.x(), avail.right() - self.width() - 4))
                y = max(avail.top() + 4, min(global_pos.y(), avail.bottom() - self.height() - 4))
                global_pos = QPoint(x, y)
            self.move(global_pos)
        self.show()
        self.raise_()

    def _populate_year_combo(self) -> None:
        self._ensure_summary_counts()
        years = sorted({y for y, _ in (self._year_counts or [])} | {self._view_year}, reverse=True)
        self._syncing_combos = True
        try:
            self.cmb_year.clear()
            for yr in years:
                self.cmb_year.addItem(str(yr), yr)
            idx = self.cmb_year.findData(self._view_year)
            if idx >= 0:
                self.cmb_year.setCurrentIndex(idx)
            self.cmb_month.setCurrentIndex(self._view_month - 1)
        finally:
            self._syncing_combos = False

    def _heatmap_colors(self, level: int) -> tuple[str, str, str]:
        """Returns (bg_hex, fg_hex, border_hex) for intensity level 0..4."""
        tok = self._tokens
        if level <= 0:
            return tok.bg_card, tok.text_secondary, tok.border_subtle
        if level >= 3:
            alpha = 0.84 if level == 3 else 1.0
            base_accent = tok.accent_hover or tok.accent
            bg = _blend_hex(tok.bg_card, base_accent, alpha)
            if contrast_ratio("#FFFFFF", bg) < 4.5:
                bg = _blend_hex(bg, "#0F172A", 0.25)
            return bg, "#FFFFFF", base_accent
        alphas = {1: 0.18, 2: 0.36}
        bg = _blend_hex(tok.bg_card, tok.accent, alphas.get(level, 0.25))
        fg = _pick_wcag_text(bg, tok)
        return bg, fg, tok.border_subtle

    def _tile_qss(self, level: int, *, radius: int = 4, is_anchor: bool = False) -> str:
        bg, fg, brd = self._heatmap_colors(level)
        tok = self._tokens
        if is_anchor:
            brd = tok.warning
        border_w = "2px" if is_anchor else "1px"
        return (
            f"QPushButton {{"
            f" background-color: {bg}; color: {fg};"
            f" border: {border_w} solid {brd}; border-radius: {radius}px;"
            f" font-size: 11px; font-weight: {'600' if level > 0 else '400'}; padding: 1px;"
            f"}}"
            f"QPushButton:hover {{ border: 1px solid {tok.accent}; background-color: {_blend_hex(bg, tok.accent, 0.20)}; }}"
        )

    def _render_active_mode(self) -> None:
        if self._mode == "days":
            self._render_days_mode()
        elif self._mode == "months":
            self._render_months_mode()
        else:
            self._render_years_mode()

    def _render_days_mode(self) -> None:
        self._populate_year_combo()
        daily = self._get_daily_counts(self._view_year, self._view_month)
        max_cnt = max(daily.values(), default=0)

        if self._range_anchor_iso:
            self._days_hint.setText(f"Shift+Click end day (start: {format_date_range_label(self._range_anchor_iso, self._range_anchor_iso)})")
        else:
            self._days_hint.setText("Click a day · Shift+Click for range")

        first_wd, num_days = calendar.monthrange(self._view_year, self._view_month)
        # calendar.monthrange returns Monday=0..Sunday=6
        for idx, btn in enumerate(self._day_buttons):
            day_num = idx - first_wd + 1
            if 1 <= day_num <= num_days:
                iso = f"{self._view_year:04d}-{self._view_month:02d}-{day_num:02d}"
                cnt = daily.get(iso, 0)
                lvl = compute_heatmap_level(cnt, max_cnt)
                btn.setProperty("day_iso", iso)
                btn.setText(str(day_num))
                btn.setEnabled(True)
                btn.setVisible(True)
                btn.setToolTip(_fmt_items_tooltip(f"{day_num} {calendar.month_abbr[self._view_month]} {self._view_year}", cnt))
                btn.setStyleSheet(self._tile_qss(lvl, radius=self._tokens.radius_sm, is_anchor=(iso == self._range_anchor_iso)))
            else:
                btn.setProperty("day_iso", "")
                btn.setText("")
                btn.setEnabled(False)
                btn.setVisible(False)

    def _render_months_mode(self) -> None:
        self._ensure_summary_counts()
        any_counts = self._any_year_month_counts or {}
        max_any = max(any_counts.values(), default=0)
        for m, btn in enumerate(self._any_month_buttons, start=1):
            cnt = any_counts.get(m, 0)
            lvl = compute_heatmap_level(cnt, max_any)
            btn.setToolTip(_fmt_items_tooltip(f"All {calendar.month_name[m]}s", cnt))
            btn.setStyleSheet(self._tile_qss(lvl, radius=self._tokens.radius_sm))

        # Clear existing year groups
        while self._months_scroll_lay.count():
            item = self._months_scroll_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        year_counts = self._year_counts or []
        month_counts = self._month_counts or {}
        max_mo = max(month_counts.values(), default=0)
        tok = self._tokens

        if not year_counts:
            empty = QLabel("No dated items in catalog", self._months_scroll_content)
            empty.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; padding: 12px;")
            self._months_scroll_lay.addWidget(empty)
            self._months_scroll_lay.addStretch(1)
            return

        for yr, yr_total in year_counts:
            grp = QWidget(self._months_scroll_content)
            grp_lay = QVBoxLayout(grp)
            grp_lay.setContentsMargins(0, 0, 0, 0)
            grp_lay.setSpacing(3)

            hdr = QLabel(f"{yr}  ({yr_total:,})", grp)
            hdr.setStyleSheet(f"color: {tok.text_primary}; font-size: 11px; font-weight: 600;")
            grp_lay.addWidget(hdr)

            m_grid = QGridLayout()
            m_grid.setContentsMargins(0, 0, 0, 0)
            m_grid.setSpacing(3)
            for m in range(1, 13):
                cnt = month_counts.get((yr, m), 0)
                lvl = compute_heatmap_level(cnt, max_mo)
                btn = QPushButton(calendar.month_abbr[m], grp)
                btn.setFixedHeight(24)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(_fmt_items_tooltip(f"{calendar.month_name[m]} {yr}", cnt))
                btn.setStyleSheet(self._tile_qss(lvl, radius=tok.radius_sm))
                btn.clicked.connect(lambda _c=False, y=yr, mn=m: self._on_year_month_clicked(y, mn))
                m_grid.addWidget(btn, (m - 1) // 4, (m - 1) % 4)
            grp_lay.addLayout(m_grid)
            self._months_scroll_lay.addWidget(grp)

        self._months_scroll_lay.addStretch(1)

    def _render_years_mode(self) -> None:
        self._ensure_summary_counts()
        while self._years_grid_lay.count():
            item = self._years_grid_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        year_counts = self._year_counts or []
        max_yr = max((c for _, c in year_counts), default=0)
        tok = self._tokens

        if not year_counts:
            empty = QLabel("No dated items in catalog", self._years_scroll_content)
            empty.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; padding: 12px;")
            self._years_grid_lay.addWidget(empty, 0, 0)
            return

        cols = 4
        for idx, (yr, cnt) in enumerate(year_counts):
            lvl = compute_heatmap_level(cnt, max_yr)
            btn = QPushButton(f"{yr}\n{cnt:,}", self._years_scroll_content)
            btn.setFixedHeight(44)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(_fmt_items_tooltip(str(yr), cnt))
            btn.setStyleSheet(self._tile_qss(lvl, radius=tok.radius_sm))
            btn.clicked.connect(lambda _c=False, y=yr: self._on_year_clicked(y))
            self._years_grid_lay.addWidget(btn, idx // cols, idx % cols)

        self._years_grid_lay.setRowStretch((len(year_counts) // cols) + 1, 1)

    def _step_month(self, delta: int) -> None:
        m = self._view_month + delta
        y = self._view_year
        if m < 1:
            m = 12
            y -= 1
        elif m > 12:
            m = 1
            y += 1
        self._view_year = max(1900, min(2100, y))
        self._view_month = m
        self._render_days_mode()

    def _on_month_combo_changed(self, idx: int) -> None:
        if self._syncing_combos or idx < 0:
            return
        self._view_month = int(self.cmb_month.itemData(idx) or (idx + 1))
        self._render_days_mode()

    def _on_year_combo_changed(self, idx: int) -> None:
        if self._syncing_combos or idx < 0:
            return
        yr = self.cmb_year.itemData(idx)
        if yr is not None:
            self._view_year = int(yr)
            self._render_days_mode()

    def _on_day_tile_clicked(self, btn: _HeatmapTileButton, shift_held: bool) -> None:
        iso = str(btn.property("day_iso") or "")
        if not iso:
            return
        if shift_held:
            if self._range_anchor_iso is None:
                self._range_anchor_iso = iso
                self._render_days_mode()
                return
            s_iso, e_iso = sorted((self._range_anchor_iso, iso))
            self._range_anchor_iso = None
            self.date_range_selected.emit(s_iso, e_iso, format_date_range_label(s_iso, e_iso))
            self.close()
            return
        self._range_anchor_iso = iso
        self.date_range_selected.emit(iso, iso, format_date_range_label(iso, iso))
        self.close()

    def _on_preset_clicked(self, code: str) -> None:
        self.preset_selected.emit(code)
        self.close()

    def _on_any_year_month_clicked(self, month: int) -> None:
        self.any_year_month_selected.emit(int(month))
        self.close()

    def _on_year_month_clicked(self, year: int, month: int) -> None:
        self.year_month_selected.emit(int(year), int(month))
        self.close()

    def _on_year_clicked(self, year: int) -> None:
        self.year_selected.emit(int(year))
        self.close()

    def _on_clear_clicked(self) -> None:
        self._range_anchor_iso = None
        self.clear_date_requested.emit()
        self.close()

    def _on_open_timeline_clicked(self) -> None:
        self.open_timeline_requested.emit()
        self.close()

    def apply_theme(self, theme_name: str | None = None, *, is_dark: bool | None = None) -> None:
        tok = get_theme_tokens(theme_name, is_dark=is_dark)
        self._theme_name = tok.name
        self._tokens = tok

        clear_fg = "#F87171" if tok.is_dark else "#B91C1C"
        clear_hover_fg = "#FCA5A5" if tok.is_dark else "#DC2626"
        clear_hover_bg = "rgba(248, 113, 113, 0.12)" if tok.is_dark else tok.bg_hover
        brd = tok.border_strong or tok.border_subtle
        self.setStyleSheet(
            f"QFrame#DateHeatmapPopover {{"
            f" background-color: {tok.bg_elevated};"
            f" border: 1px solid {brd};"
            f" border-radius: {tok.radius_md}px;"
            f"}}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
            f"QPushButton#PresetBtn {{"
            f" text-align: left; padding: 4px 8px; border: none; border-radius: {tok.radius_sm}px;"
            f" background-color: transparent; color: {tok.text_primary}; font-size: 12px;"
            f"}}"
            f"QPushButton#PresetBtn:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; }}"
            f"QPushButton#ClearPresetBtn {{"
            f" text-align: left; padding: 4px 8px; border: none; border-radius: {tok.radius_sm}px;"
            f" background-color: transparent; color: {clear_fg}; font-size: 12px;"
            f"}}"
            f"QPushButton#ClearPresetBtn:hover {{ background-color: {clear_hover_bg}; color: {clear_hover_fg}; }}"
            f"QFrame#SegmentedSwitch {{"
            f" background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px;"
            f"}}"
            f"QPushButton#SegBtn {{"
            f" border: none; border-radius: {tok.radius_sm}px; padding: 4px 10px;"
            f" background-color: transparent; color: {tok.text_secondary}; font-size: 11px; font-weight: 600;"
            f"}}"
            f"QPushButton#SegBtn:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; }}"
            f"QPushButton#TimelineLinkBtn {{"
            f" border: none; background: transparent; color: {tok.accent}; font-size: 11px; font-weight: 600; padding: 2px 4px;"
            f"}}"
            f"QPushButton#TimelineLinkBtn:hover {{ color: {tok.accent_hover}; text-decoration: underline; }}"
            f"QScrollArea {{ background: transparent; }}"
            f"QScrollArea > QWidget > QWidget {{ background: transparent; }}"
            + build_combobox_qss(tok.is_dark, compact=True)
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        )

        self._presets_title.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; font-weight: 600; padding: 2px 6px;")
        self._repair_title.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; font-weight: 600; padding: 2px 6px;")
        self._days_hint.setStyleSheet(f"color: {tok.text_secondary}; font-size: 10px;")
        self._lbl_any_year.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; font-weight: 600;")
        self._lbl_less.setStyleSheet(f"color: {tok.text_secondary}; font-size: 10px;")
        self._lbl_more.setStyleSheet(f"color: {tok.text_secondary}; font-size: 10px;")
        for lbl in self._weekday_labels:
            lbl.setStyleSheet(f"color: {tok.text_secondary}; font-size: 10px; font-weight: 600;")
        for sep in (self._repair_sep, self._preset_sep, self._v_div, self._footer_sep):
            sep.setStyleSheet(f"background-color: {tok.border_subtle}; border: none;")
        nav_qss = (
            f"QPushButton {{ background-color: {tok.bg_card}; color: {tok.text_primary};"
            f" border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; font-size: 10px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
        )
        self.btn_prev_month.setStyleSheet(nav_qss)
        self.btn_next_month.setStyleSheet(nav_qss)
        for lvl, sw in enumerate(self._legend_swatches):
            bg, _, brd = self._heatmap_colors(lvl)
            sw.setStyleSheet(f"background-color: {bg}; border: 1px solid {brd}; border-radius: 2px;")

        self._render_active_mode()

    def apply_theme_mode(self, theme_name: str | None = None) -> None:
        self.apply_theme(theme_name)
