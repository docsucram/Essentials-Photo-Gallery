"""
SearchScopeBar (QWidget) — Search Scope Bar for Essentials Photo Gallery.
Located directly above the ThumbnailGridView in the central area.
Provides:
- Header row with 'Search by:' title, Pushpin toggle (keeps bar pinned open), and Close ('✕') button.
- Query row with Scope description, 'Search all' hyperlink, Search text input (with Boolean search syntax),
  and interactive removable filter chips for People tags, Descriptive tags, Ratings, Flags, and Dates.
"""

from __future__ import annotations

import calendar
import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.db.repository import CatalogRepository

from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import GROUP_BY_CRITERIA, SORT_BY_CRITERIA
from src.ui.theme_tokens import resolve_chevron_svg_url
from src.ui.icon_provider import make_wlpg_icon

_GROUP_ICON_KIND: dict[str, str] = {
    "auto": "calendar",
    "trips": "map_light",
    "date": "calendar",
    "month": "calendar",
    "year": "calendar",
    "time": "calendar",
    "size": "detail_filesize",
    "image_size": "detail_dimensions",
    "orientation": "orientation",
    "file_type": "media_type",
    "media_type": "media_type",
    "rating": "star",
    "flag": "flag",
    "favourites": "favourite",
    "folder": "folder",
    "tag": "tag",
    "people": "person",
    "published": "published",
    "geotag": "geotag",
    "camera": "camera",
    "film_mode": "camera",
    "iso": "camera",
    "aperture": "camera",
    "focal_length": "camera",
    "colour": "color_adjust",
    "none": "layout_grid",
}

_SORT_ICON_KIND: dict[str, str] = {
    "date": "calendar",
    "name": "name",
    "rating": "star",
    "size": "detail_filesize",
    "media_type": "media_type",
}


def make_scope_pill_icon(kind: str, is_dark: bool, size: int = 14) -> QIcon:
    """Draws crisp monochrome outline icons (filter, date, sort, group) for scope pills."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    col = QColor("#CBD5E1") if is_dark else QColor("#475569")
    pen = QPen(col, 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == "filter":
        poly = QPolygonF([
            QPointF(2.0, 2.5), QPointF(12.0, 2.5),
            QPointF(8.2, 6.8), QPointF(8.2, 11.2),
            QPointF(5.8, 12.2), QPointF(5.8, 6.8),
        ])
        p.drawPolygon(poly)
    elif kind == "date":
        p.drawRoundedRect(QRectF(2.0, 3.2, 10.0, 8.8), 1.5, 1.5)
        p.drawLine(QPointF(2.0, 6.0), QPointF(12.0, 6.0))
        p.drawLine(QPointF(4.6, 1.8), QPointF(4.6, 4.0))
        p.drawLine(QPointF(9.4, 1.8), QPointF(9.4, 4.0))
    elif kind == "sort":
        p.drawLine(QPointF(2.0, 3.5), QPointF(7.0, 3.5))
        p.drawLine(QPointF(2.0, 7.0), QPointF(6.0, 7.0))
        p.drawLine(QPointF(2.0, 10.5), QPointF(5.0, 10.5))
        p.drawLine(QPointF(10.0, 11.5), QPointF(10.0, 2.8))
        p.drawLine(QPointF(7.8, 5.0), QPointF(10.0, 2.8))
        p.drawLine(QPointF(12.2, 5.0), QPointF(10.0, 2.8))
    elif kind == "group":
        p.drawRoundedRect(QRectF(2.0, 4.5, 6.8, 6.8), 1.6, 1.6)
        p.drawRoundedRect(QRectF(5.2, 2.2, 6.8, 6.8), 1.6, 1.6)
    p.end()
    return QIcon(pix)


_make_scope_pill_icon = make_scope_pill_icon


def scope_bar_container_qss(theme_name: str, object_name: str = "SearchScopeBar") -> str:
    """Shared subtle top/bottom border and surface gradient QSS across all 4 themes."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_name)
    if tok.is_dark:
        return (
            f"QFrame#{object_name} {{"
            " background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #20242B, stop:1 #1A1D23);"
            " border: 1px solid #2E3440;"
            " border-radius: 2px;"
            "}"
        )
    return (
        f"QFrame#{object_name} {{"
        " background: qlineargradient(x1:0, y1:0, x2:0, y2:1,"
        " stop:0 #F4F8FD, stop:0.55 #EBF2FA, stop:1 #DDE8F5);"
        " border: 1px solid #B8CDE3;"
        " border-radius: 2px;"
        "}"
    )


def scope_search_input_qss(theme_name: str) -> str:
    """Shared SearchScopeBar search input QSS (26 px tall, matches all 4 themes)."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_name)
    if tok.is_dark:
        return (
            "QLineEdit {"
            " background: #14171B;"
            " border: 1px solid #3E4756;"
            " border-radius: 2px;"
            " padding: 2px 6px;"
            " font-family: 'Segoe UI';"
            " font-size: 9pt;"
            " color: #F1F5F9;"
            "}"
            "QLineEdit:focus { border: 1px solid #3B82F6; }"
        )
    return (
        "QLineEdit {"
        " background: #FFFFFF;"
        " border: 1px solid #7F9DB9;"
        " border-radius: 2px;"
        " padding: 2px 6px;"
        " font-family: 'Segoe UI';"
        " font-size: 9pt;"
        " color: #000000;"
        "}"
        "QLineEdit:focus { border: 1px solid #3380CC; }"
    )


def scope_pill_qss(theme_name: str) -> str:
    """Shared SearchScopeBar dropdown pill QSS (24 px height, 6 px radius, SVG chevron)."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_name)
    chev = resolve_chevron_svg_url(tok.is_dark)
    if tok.is_dark:
        return f"""
            QToolButton {{
                background: #1B2028;
                color: #E2E8F0;
                border: 1px solid #3B4252;
                border-radius: 6px;
                padding: 1px 19px 1px 7px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }}
            QToolButton:hover {{
                background: #252C37;
                border-color: #60A5FA;
            }}
            QToolButton::menu-indicator {{
                image: url({chev});
                subcontrol-origin: padding;
                subcontrol-position: center right;
                right: 6px;
                width: 9px;
                height: 9px;
            }}
        """
    return f"""
        QToolButton {{
            background: #FFFFFF;
            color: #1E395B;
            border: 1px solid #B8CDE3;
            border-radius: 6px;
            padding: 1px 19px 1px 7px;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
        }}
        QToolButton:hover {{
            background: #EDF4FC;
            border-color: #7AAAD4;
        }}
        QToolButton::menu-indicator {{
            image: url({chev});
            subcontrol-origin: padding;
            subcontrol-position: center right;
            right: 6px;
            width: 9px;
            height: 9px;
        }}
    """


def _make_pin_icon(
    pinned: bool,
    size: int = 16,
    *,
    outline_color: str = "#475569",
    accent_color: str = "#2563EB",
) -> QIcon:
    """Draws a crisp two-state pushpin vector icon (upright filled when pinned, 45°-tilted outline when unpinned)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = float(size)

    if pinned:
        # Upright filled pushpin (active / latched)
        fill = QColor(accent_color)
        edge = fill.darker(125)
        p.setPen(QPen(edge, 1.1))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(s * 0.31, s * 0.14, s * 0.38, s * 0.22), 1.5, 1.5)
        p.drawRect(QRectF(s * 0.39, s * 0.36, s * 0.22, s * 0.26))
        p.setPen(QPen(edge, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.50, s * 0.62), QPointF(s * 0.50, s * 0.90))
    else:
        # 45°-tilted outline pushpin (unpinned / inactive)
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-45)
        p.setPen(QPen(QColor(outline_color), 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(-s * 0.18, -s * 0.34, s * 0.36, s * 0.20), 1.5, 1.5)
        p.drawRect(QRectF(-s * 0.10, -s * 0.14, s * 0.20, s * 0.24))
        p.drawLine(QPointF(0, s * 0.10), QPointF(0, s * 0.38))
        p.restore()

    p.end()
    return QIcon(pix)


_AERO_TOOLTIP_STYLE = ""


class FilterChip(QFrame):
    """
    Chip displaying an active search filter facet.
    - Default unhovered state: clean plain Segoe UI text with no background, border, or visible '✕'.
    - Hovered state: aero outline box and subtle highlight with an interactive '✕' remove button.
    """

    remove_clicked = Signal()

    def __init__(self, text: str, parent: QWidget | None = None, dark_mode: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("FilterChip")
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self._dark_mode = bool(dark_mode)
        self._hovered = False

        self._hbox = QHBoxLayout(self)
        self._hbox.setContentsMargins(4, 1, 3, 1)
        self._hbox.setSpacing(3)

        self.lbl = QLabel(text, self)
        self.lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._hbox.addWidget(self.lbl)

        self.btn_close = QPushButton("✕", self)
        self.btn_close.setFixedSize(13, 13)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip(f"Remove '{text}' filter")
        self.btn_close.clicked.connect(self.remove_clicked.emit)
        self._hbox.addWidget(self.btn_close)
        self.btn_close.setVisible(False)

        self.set_dark_mode(self._dark_mode)

    def text(self) -> str:
        return self.lbl.text()

    def set_dark_mode(self, is_dark: bool) -> None:
        self._dark_mode = bool(is_dark)
        if self._dark_mode:
            self.lbl.setStyleSheet(
                "color: #93C5FD; font-family: 'Segoe UI'; font-size: 8.5pt; border: none; background: transparent;"
            )
            self.btn_close.setStyleSheet(
                """
                QPushButton {
                    border: none;
                    background: transparent;
                    color: #CBD5E1;
                    font-family: 'Segoe UI';
                    font-size: 7.5pt;
                    font-weight: bold;
                    padding: 0;
                }
                QPushButton:hover {
                    color: #FCA5A5;
                    background: #4C1D24;
                    border-radius: 2px;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
        else:
            self.lbl.setStyleSheet(
                "color: #1E395B; font-family: 'Segoe UI'; font-size: 8.5pt; border: none; background: transparent;"
            )
            self.btn_close.setStyleSheet(
                """
                QPushButton {
                    border: none;
                    background: transparent;
                    color: #55708C;
                    font-family: 'Segoe UI';
                    font-size: 7.5pt;
                    font-weight: bold;
                    padding: 0;
                }
                QPushButton:hover {
                    color: #C50F1F;
                    background: #F8D7DA;
                    border-radius: 2px;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
        self._set_hover_state(self._hovered)

    def _set_hover_state(self, hovered: bool) -> None:
        self._hovered = bool(hovered)
        if self._hovered:
            if self._dark_mode:
                self.setStyleSheet(
                    """
                    QFrame#FilterChip {
                        background: #253244;
                        border: 1px solid #3B82F6;
                        border-radius: 2px;
                    }
                    """
                )
            else:
                self.setStyleSheet(
                    """
                    QFrame#FilterChip {
                        background: #E5F1FB;
                        border: 1px solid #7EB4EA;
                        border-radius: 2px;
                    }
                    """
                )
            self.btn_close.setVisible(True)
        else:
            self.setStyleSheet(
                """
                QFrame#FilterChip {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 2px;
                }
                """
            )
            self.btn_close.setVisible(False)

    def enterEvent(self, event: Any) -> None:
        self._set_hover_state(True)
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._set_hover_state(False)
        super().leaveEvent(event)


class SearchScopeBar(QFrame):
    """
    Windows Live Photo Gallery Search Scope Bar.
    Renders directly above the ThumbnailGridView in the central pane.
    """

    search_typing = Signal(str)                 # Immediate keystroke signal before 250 ms debounce
    search_text_changed = Signal(str)           # Debounced search query
    search_return_pressed = Signal(str)         # Immediate Return/Enter visual trigger
    smart_search_toggled = Signal(bool)         # Row 1 '✨ Smart' hybrid toggle
    search_all_requested = Signal()             # Resets scope to All Photos
    pin_toggled = Signal(bool)                  # Pinned state changed
    close_requested = Signal()                  # Close button clicked
    person_remove_requested = Signal(int)       # person_id
    tag_remove_requested = Signal(int)          # tag_id
    rating_clear_requested = Signal()
    flagged_clear_requested = Signal()
    favourites_clear_requested = Signal()
    last_import_clear_requested = Signal()
    best_shots_clear_requested = Signal()
    best_shots_density_changed = Signal(str)
    best_shots_save_album_requested = Signal()
    stacks_clear_requested = Signal()
    date_clear_requested = Signal()
    location_clear_requested = Signal()
    subject_clear_requested = Signal()
    special_people_clear_requested = Signal()
    media_type_clear_requested = Signal()
    orientation_clear_requested = Signal()
    edited_clear_requested = Signal()
    maintenance_clear_requested = Signal()
    untagged_clear_requested = Signal()
    exclude_tag_remove_requested = Signal(int)
    camera_clear_requested = Signal()
    exif_iso_clear_requested = Signal()
    exif_focal_clear_requested = Signal()
    exif_aperture_clear_requested = Signal()
    exif_lens_clear_requested = Signal()
    exif_film_mode_clear_requested = Signal()
    color_clear_requested = Signal(str)
    similarity_threshold_changed = Signal(int)  # 70..98 %
    similar_scan_stop_requested = Signal()
    quick_filter_selected = Signal(str)         # "all", "favourites", "flag_picked", "flag_rejected", "image", "video", "raw", "hdr", "docs_screenshots", "documents", "screenshots"
    hide_docs_toggled = Signal(bool)            # orthogonal sticky Hide Docs & Screenshots toggle
    quick_sort_selected = Signal(str, bool)     # (sort_by, reverse)
    quick_group_selected = Signal(str, bool)    # (group_by, reverse)
    quick_subject_selected = Signal(str, str)   # (subject_key, label)
    customize_subjects_requested = Signal()
    person_boolean_toggled = Signal(str)        # "AND" or "OR"
    tag_boolean_toggled = Signal(str)           # "AND" or "OR"
    save_smart_album_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SearchScopeBar")
        self._is_pinned = False
        self._dark_mode = False
        self._is_dark = False
        self._theme_name = "wlpg_aero"
        self._quick_subjects: list[tuple[str, str]] = []
        self._quick_subject_counts: dict[str, int] = {}

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(250)
        self._debounce_timer.timeout.connect(self._emit_search_text)

        self._sim_debounce_timer = QTimer(self)
        self._sim_debounce_timer.setSingleShot(True)
        self._sim_debounce_timer.setInterval(120)
        self._sim_debounce_timer.timeout.connect(self._emit_similarity_threshold)

        self._has_scope_label: bool = False
        self._has_chips: bool = False
        self._has_sim_controls: bool = False
        self._has_best_shots_controls: bool = False
        self._interp_bar: Any = None
        self._interp_divider: QFrame | None = None

        self._apply_style()

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(12, 4, 10, 4)
        vbox.setSpacing(4)
        self._main_vbox = vbox

        # ---------------------------------------------------------------------
        # Row 1: Header ("Search by:" + Search QLineEdit + ✨ Smart + Quick Pills + Pin/Close)
        # ---------------------------------------------------------------------
        r1_layout = QHBoxLayout()
        r1_layout.setContentsMargins(0, 0, 0, 0)
        r1_layout.setSpacing(5)

        self.lbl_title = QLabel("Search:", self)
        self.lbl_title.setStyleSheet(
            "color: #1F497D; font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: bold; border: none; background: transparent;"
        )
        r1_layout.addWidget(self.lbl_title)

        self.txt_search = QLineEdit(self)
        self.txt_search.setObjectName("ScopeBarSearchInput")
        self.txt_search.addAction(
            make_wlpg_icon("text_search", 14), QLineEdit.ActionPosition.LeadingPosition
        )
        self.txt_search.setPlaceholderText(
            'Search… e.g. "sunset beach", "Alex NOT London", "4-5 stars 2020-2023"'
        )
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setMinimumWidth(120)
        self.txt_search.setMaximumWidth(380)
        self.txt_search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.txt_search.setFixedHeight(26)
        self.txt_search.setToolTip(
            "Search by filename, tag, caption, OCR, or natural phrase (e.g. 'John in Dover 5 stars')"
        )
        self.txt_search.setStyleSheet(scope_search_input_qss(self._theme_name))
        self.txt_search.textChanged.connect(self._on_search_text_edited)
        self.txt_search.returnPressed.connect(self._on_search_return_pressed)
        r1_layout.addWidget(self.txt_search, 2)

        smart_default = True
        if "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                smart_default = bool(
                    QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
                        "ui/smart_search_enabled", True, type=bool
                    )
                )
            except Exception:
                smart_default = True

        self.btn_smart_search = QPushButton("✨ Smart", self)
        self.btn_smart_search.setObjectName("ScopeBarSmartToggle")
        self.btn_smart_search.setCheckable(True)
        self.btn_smart_search.setChecked(smart_default)
        self.btn_smart_search.setFixedHeight(26)
        self.btn_smart_search.setCursor(Qt.PointingHandCursor)
        self.btn_smart_search.setToolTip(
            "Smart Search: interpret people, places, dates & ratings + AI visual phrases (uncheck for literal text only)"
        )
        self.btn_smart_search.toggled.connect(self._on_smart_search_toggled)
        r1_layout.addWidget(self.btn_smart_search)

        r1_layout.addStretch(1)

        # Quick Filter / Sort / Group dropdown pills (to the left of Pin)
        self._quick_filter_key: str = "all"
        self._hide_docs_screenshots: bool = False
        self._quick_sort_by: str = "date"
        self._quick_sort_rev: bool = False
        self._quick_group_by: str = "month"
        self._quick_group_rev: bool = False
        self._ai_relevance_available: bool = False

        self.btn_quick_filter = self._make_scope_pill("All", "filter", "Quick filter")
        self.btn_quick_sort = self._make_scope_pill("Date taken", "sort", "Sort photos by")
        self.btn_quick_group = self._make_scope_pill("Month taken", "group", "Group photos by")
        self._rebuild_quick_filter_menu()
        self._rebuild_quick_sort_menu()
        self._rebuild_quick_group_menu()

        r1_layout.addWidget(self.btn_quick_filter)
        r1_layout.addWidget(self.btn_quick_sort)
        r1_layout.addWidget(self.btn_quick_group)

        self._chrome_vsep = QFrame(self)
        self._chrome_vsep.setFrameShape(QFrame.NoFrame)
        self._chrome_vsep.setFixedSize(1, 16)
        r1_layout.addSpacing(3)
        r1_layout.addWidget(self._chrome_vsep, 0, Qt.AlignVCenter)
        r1_layout.addSpacing(3)

        # Pin button (latches open)
        self.btn_pin = QToolButton(self)
        self.btn_pin.setObjectName("ScopeBarPinBtn")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setFixedSize(22, 22)
        self.btn_pin.setIcon(_make_pin_icon(False, 16))
        self.btn_pin.setIconSize(QSize(16, 16))
        self.btn_pin.setCursor(Qt.PointingHandCursor)
        self.btn_pin.setToolTip("Pin search bar (keep visible)")
        self.btn_pin.toggled.connect(self._on_pin_toggled)
        r1_layout.addWidget(self.btn_pin)

        # Close button ('✕')
        self.btn_close = QPushButton("✕", self)
        self.btn_close.setFixedSize(18, 18)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip("Close search (Esc)")
        self.btn_close.setStyleSheet(
            """
            QPushButton {
                border: 1px solid transparent;
                background: transparent;
                color: #55708C;
                font-family: 'Segoe UI', sans-serif;
                font-size: 8.5pt;
                font-weight: bold;
                padding: 0px;
                border-radius: 2px;
            }
            QPushButton:hover {
                color: #C50F1F;
                background: #F8D7DA;
                border: 1px solid #E8B4B8;
            }
            """ + _AERO_TOOLTIP_STYLE
        )
        self.btn_close.clicked.connect(self._on_close_clicked)
        r1_layout.addWidget(self.btn_close)

        vbox.addLayout(r1_layout)

        # ---------------------------------------------------------------------
        # Row 2: Single Unified Context Row (Persistent filters | Query pills ... AI Slider)
        # Collapses completely when neither persistent filters nor query interpretation exist.
        # ---------------------------------------------------------------------
        div = QFrame(self)
        div.setFrameShape(QFrame.HLine)
        div.setFixedHeight(1)
        div.setStyleSheet("background-color: #C9D8EA; border: none;")
        div.setVisible(False)
        self._interp_divider = div
        vbox.addWidget(div)

        self._row2_host = QWidget(self)
        self._row2_host.setObjectName(self._row2_host.objectName() or 'SearchScopeBar_row2_host')
        self._row2_host.setStyleSheet("QWidget#" + self._row2_host.objectName() + " { " + ("background: transparent;") + " }")
        self._row2_host_layout = QHBoxLayout(self._row2_host)
        self._row2_host_layout.setContentsMargins(0, 0, 0, 0)
        self._row2_host_layout.setSpacing(6)

        self.r2_scroll = QScrollArea(self._row2_host)
        self.r2_scroll.setWidgetResizable(True)
        self.r2_scroll.setFrameShape(QFrame.NoFrame)
        self.r2_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.r2_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.r2_scroll.setFixedHeight(26)
        self.r2_scroll.setObjectName(self.r2_scroll.objectName() or 'SearchScopeBar_r2_scroll')
        self.r2_scroll.setStyleSheet("QWidget#" + self.r2_scroll.objectName() + " { " + ("background: transparent; border: none;") + " }")

        r2_container = QWidget(self.r2_scroll)
        r2_container.setObjectName(r2_container.objectName() or 'SearchScopeBar_r2_container')
        r2_container.setStyleSheet("QWidget#" + r2_container.objectName() + " { " + ("background: transparent;") + " }")
        self.r2_layout = QHBoxLayout(r2_container)
        self.r2_layout.setContentsMargins(0, 0, 0, 0)
        self.r2_layout.setSpacing(6)

        # Scope text: e.g. "Folder: 2022" (hidden when not filtering a specific folder)
        self.lbl_scope_label = QLabel("Folder:", r2_container)
        self.lbl_scope_label.setStyleSheet("color: #55687C; font-family: 'Segoe UI'; font-size: 8.5pt;")
        self.r2_layout.addWidget(self.lbl_scope_label)

        self.lbl_scope_value = QLabel("", r2_container)
        self.lbl_scope_value.setStyleSheet(
            "color: #1E395B; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt;"
        )
        self.r2_layout.addWidget(self.lbl_scope_value)

        self.btn_search_all = QPushButton("Search all", r2_container)
        self.btn_search_all.setFlat(True)
        self.btn_search_all.setCursor(Qt.PointingHandCursor)
        self.btn_search_all.setToolTip("Search across all gallery photos and videos")
        self.btn_search_all.setStyleSheet(
            """
            QPushButton {
                color: #0066CC;
                text-decoration: underline;
                border: none;
                background: transparent;
                padding: 0 4px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }
            QPushButton:hover {
                color: #004499;
            }
            """ + _AERO_TOOLTIP_STYLE
        )
        self.btn_search_all.clicked.connect(self.search_all_requested.emit)
        self.r2_layout.addWidget(self.btn_search_all)

        # Spacer between folder scope and search box
        self.sep_folder = QLabel(" ", r2_container)
        self.sep_folder.setFixedWidth(6)
        self.r2_layout.addWidget(self.sep_folder)

        # By default start with folder scope hidden until a specific folder is active
        self.lbl_scope_label.setVisible(False)
        self.lbl_scope_value.setVisible(False)
        self.btn_search_all.setVisible(False)
        self.sep_folder.setVisible(False)

        # Dynamic Chips Layout for Active Filter Facets (starts flush left on Row 2)
        self.chips_widget = QWidget(r2_container)
        self.chips_widget.setObjectName(self.chips_widget.objectName() or 'SearchScopeBar_chips_widget')
        self.chips_widget.setStyleSheet("QWidget#" + self.chips_widget.objectName() + " { " + ("background: transparent;") + " }")
        self.chips_layout = QHBoxLayout(self.chips_widget)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(4)
        self.r2_layout.addWidget(self.chips_widget)

        # Contextual Similarity Threshold Slider (visible only when Find Similar is active)
        self.similar_controls_widget = QWidget(r2_container)
        self.similar_controls_widget.setObjectName(self.similar_controls_widget.objectName() or 'SearchScopeBar_similar_controls_widget')
        self.similar_controls_widget.setStyleSheet("QWidget#" + self.similar_controls_widget.objectName() + " { " + ("background: transparent;") + " }")
        sim_hbox = QHBoxLayout(self.similar_controls_widget)
        sim_hbox.setContentsMargins(6, 0, 4, 0)
        sim_hbox.setSpacing(5)

        self.lbl_sim = QLabel("Match ≥", self.similar_controls_widget)
        self.lbl_sim.setStyleSheet("color: #55687C; font-family: 'Segoe UI'; font-size: 8.5pt;")
        sim_hbox.addWidget(self.lbl_sim)

        self.slider_similarity = QSlider(Qt.Horizontal, self.similar_controls_widget)
        self.slider_similarity.setRange(70, 98)
        self.slider_similarity.setValue(81)
        self.slider_similarity.setFixedWidth(98)
        self.slider_similarity.setFixedHeight(16)
        self.slider_similarity.setCursor(Qt.PointingHandCursor)
        self.slider_similarity.setToolTip("Adjust minimum visual similarity threshold (70%–98%)")
        self.slider_similarity.valueChanged.connect(self._on_similarity_slider_changed)
        self.slider_similarity.sliderReleased.connect(self._emit_similarity_threshold)
        sim_hbox.addWidget(self.slider_similarity)

        self.lbl_similarity_val = QLabel("81%", self.similar_controls_widget)
        self.lbl_similarity_val.setStyleSheet(
            "color: #1E395B; font-weight: 600; font-family: 'Segoe UI'; font-size: 8.5pt; min-width: 28px;"
        )
        sim_hbox.addWidget(self.lbl_similarity_val)

        # Inline non-blocking background indexing strip (visible only while indexing uncached photos)
        self.similar_progress_widget = QWidget(self.similar_controls_widget)
        self.similar_progress_widget.setObjectName(self.similar_progress_widget.objectName() or 'SearchScopeBar_similar_progress_widget')
        self.similar_progress_widget.setStyleSheet("QWidget#" + self.similar_progress_widget.objectName() + " { " + ("background: transparent;") + " }")
        prog_hbox = QHBoxLayout(self.similar_progress_widget)
        prog_hbox.setContentsMargins(6, 0, 0, 0)
        prog_hbox.setSpacing(6)

        self.prog_sep = QFrame(self.similar_progress_widget)
        self.prog_sep.setFrameShape(QFrame.VLine)
        self.prog_sep.setFixedHeight(14)
        prog_hbox.addWidget(self.prog_sep)

        self.prg_similar = QProgressBar(self.similar_progress_widget)
        self.prg_similar.setFixedSize(96, 6)
        self.prg_similar.setTextVisible(False)
        prog_hbox.addWidget(self.prg_similar, 0, Qt.AlignVCenter)

        self.lbl_similar_progress = QLabel("", self.similar_progress_widget)
        prog_hbox.addWidget(self.lbl_similar_progress, 0, Qt.AlignVCenter)

        self.btn_stop_similar = QToolButton(self.similar_progress_widget)
        self.btn_stop_similar.setText("Stop")
        self.btn_stop_similar.setFixedHeight(19)
        self.btn_stop_similar.setCursor(Qt.PointingHandCursor)
        self.btn_stop_similar.setToolTip("Stop background indexing (keeps matches already found)")
        self.btn_stop_similar.clicked.connect(self.similar_scan_stop_requested.emit)
        prog_hbox.addWidget(self.btn_stop_similar, 0, Qt.AlignVCenter)

        self.similar_progress_widget.setVisible(False)
        sim_hbox.addWidget(self.similar_progress_widget)

        self.similar_controls_widget.setVisible(False)
        self.r2_layout.addWidget(self.similar_controls_widget)

        from src.ui.best_shots_helper import BestShotsScopeControls

        self.best_shots_controls_widget = BestShotsScopeControls(r2_container)
        self.best_shots_controls_widget.density_changed.connect(self.best_shots_density_changed.emit)
        self.best_shots_controls_widget.save_album_requested.connect(self.best_shots_save_album_requested.emit)
        self.best_shots_controls_widget.setVisible(False)
        self.r2_layout.addWidget(self.best_shots_controls_widget)

        self._row2_vsep = QFrame(r2_container)
        self._row2_vsep.setFrameShape(QFrame.VLine)
        self._row2_vsep.setFixedHeight(16)
        self._row2_vsep.setObjectName(self._row2_vsep.objectName() or 'SearchScopeBar_row2_vsep')
        self._row2_vsep.setStyleSheet("QWidget#" + self._row2_vsep.objectName() + " { " + ("background-color: #C9D8EA; border: none; max-width: 1px;") + " }")
        self._row2_vsep.setVisible(False)
        self.r2_layout.addWidget(self._row2_vsep)

        self.r2_layout.addStretch(1)
        self.r2_scroll.setWidget(r2_container)
        self._row2_host_layout.addWidget(self.r2_scroll, 1)
        self._row2_host.setVisible(False)
        vbox.addWidget(self._row2_host)
        self._apply_smart_toggle_style(self._dark_mode)
        self._apply_similar_controls_theme(self._dark_mode)
        self._sync_row2_and_height()

    def _apply_style(self) -> None:
        self.setStyleSheet(scope_bar_container_qss(self._theme_name, object_name="SearchScopeBar"))

    def apply_theme_mode(self, theme_name: str) -> None:
        """Apply any of the 4 ThemeTokens themes ('wlpg_aero', 'modern', 'dark', 'dark_modern')."""
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self.set_dark_mode(tok.is_dark, _theme_name=tok.name)

    def _refresh_pin_appearance(self) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(getattr(self, "_theme_name", "dark" if self._dark_mode else "wlpg_aero"))
        self.btn_pin.setIcon(
            _make_pin_icon(
                self._is_pinned,
                16,
                outline_color=tok.text_secondary,
                accent_color=tok.accent,
            )
        )
        self.btn_pin.setStyleSheet(
            f"QToolButton#ScopeBarPinBtn {{"
            f" border: 1px solid transparent; background: transparent; border-radius: {tok.radius_sm}px;"
            f"}}"
            f"QToolButton#ScopeBarPinBtn:hover {{"
            f" background: {tok.bg_hover}; border-color: {tok.border_subtle};"
            f"}}"
            f"QToolButton#ScopeBarPinBtn:checked {{"
            f" background: {tok.selection_bg}; border-color: {tok.accent};"
            f"}}"
            + _AERO_TOOLTIP_STYLE
        )
        if hasattr(self, "_chrome_vsep"):
            self._chrome_vsep.setStyleSheet(f"background: {tok.border_subtle}; border: none;")

    def set_dark_mode(self, is_dark: bool, _theme_name: str | None = None) -> None:
        self._dark_mode = bool(is_dark)
        self._is_dark = self._dark_mode
        self._theme_name = _theme_name if _theme_name is not None else ("dark" if self._dark_mode else "wlpg_aero")
        self._apply_quick_pills_theme(self._dark_mode)
        if hasattr(self, "best_shots_controls_widget"):
            from src.ui.theme_tokens import get_theme_tokens

            self.best_shots_controls_widget.apply_theme_tokens(
                get_theme_tokens(self._theme_name)
            )
        self._refresh_pin_appearance()
        if not self._dark_mode:
            self._apply_style()
            self.lbl_title.setStyleSheet(
                "color: #1F497D; font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: bold; border: none; background: transparent;"
            )
            self.lbl_scope_label.setStyleSheet("color: #55687C; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_scope_value.setStyleSheet("color: #1E395B; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_sim.setStyleSheet("color: #55687C; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_similarity_val.setStyleSheet(
                "color: #1E395B; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; min-width: 28px; background: transparent;"
            )
            self.btn_search_all.setStyleSheet(
                """
                QPushButton {
                    color: #0066CC;
                    text-decoration: underline;
                    border: none;
                    background: transparent;
                    padding: 0 4px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                }
                QPushButton:hover {
                    color: #004499;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
            self.btn_close.setStyleSheet(
                """
                QPushButton {
                    border: 1px solid transparent;
                    background: transparent;
                    color: #55708C;
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 8.5pt;
                    font-weight: bold;
                    padding: 0px;
                    border-radius: 2px;
                }
                QPushButton:hover {
                    color: #C50F1F;
                    background: #F8D7DA;
                    border: 1px solid #E8B4B8;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
            self.txt_search.setStyleSheet(scope_search_input_qss(self._theme_name))
        else:
            self.setStyleSheet(scope_bar_container_qss(self._theme_name, object_name="SearchScopeBar"))
            self.lbl_title.setStyleSheet(
                "color: #60A5FA; font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: bold; border: none; background: transparent;"
            )
            self.lbl_scope_label.setStyleSheet("color: #94A3B8; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_scope_value.setStyleSheet("color: #E2E8F0; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_sim.setStyleSheet("color: #94A3B8; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;")
            self.lbl_similarity_val.setStyleSheet(
                "color: #E2E8F0; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; min-width: 28px; background: transparent;"
            )
            self.btn_search_all.setStyleSheet(
                """
                QPushButton {
                    color: #60A5FA;
                    text-decoration: underline;
                    border: none;
                    background: transparent;
                    padding: 0 4px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                }
                QPushButton:hover {
                    color: #93C5FD;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
            self.btn_close.setStyleSheet(
                """
                QPushButton {
                    border: 1px solid transparent;
                    background: transparent;
                    color: #CBD5E1;
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 8.5pt;
                    font-weight: bold;
                    padding: 0px;
                    border-radius: 2px;
                }
                QPushButton:hover {
                    color: #FCA5A5;
                    background: #4C1D24;
                    border: 1px solid #7F1D1D;
                }
                """ + _AERO_TOOLTIP_STYLE
            )
            self.txt_search.setStyleSheet(scope_search_input_qss(self._theme_name))
        self._apply_smart_toggle_style(self._dark_mode)
        self._apply_similar_controls_theme(self._dark_mode)
        div_col = "#2E3542" if self._dark_mode else "#C9D8EA"
        if self._interp_divider is not None:
            self._interp_divider.setStyleSheet(f"background-color: {div_col}; border: none;")
        if hasattr(self, "_row2_vsep"):
            self._row2_vsep.setObjectName(self._row2_vsep.objectName() or 'SearchScopeBar_row2_vsep')
            self._row2_vsep.setStyleSheet("QWidget#" + self._row2_vsep.objectName() + " { " + (f"background-color: {div_col}; border: none; max-width: 1px;") + " }")
        self._apply_chip_theme_styles()

    def _apply_similar_controls_theme(self, is_dark: bool) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(getattr(self, "_theme_name", "dark" if is_dark else "wlpg_aero"))
        if hasattr(self, "r2_scroll"):
            self.r2_scroll.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollBar:horizontal { height: 3px; background: transparent; margin: 0px; }"
                f"QScrollBar::handle:horizontal {{ background: {tok.scrollbar_handle}; border-radius: 1px; min-width: 24px; }}"
                f"QScrollBar::handle:horizontal:hover {{ background: {tok.scrollbar_handle_hover}; }}"
                "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; height: 0px; }"
                "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }"
            )
        if hasattr(self, "slider_similarity"):
            groove_bg = tok.border_subtle if tok.is_dark else "#D2DFEE"
            handle_bg = tok.bg_elevated if tok.is_dark else "#FFFFFF"
            handle_hover = tok.bg_hover if tok.is_dark else "#EFF6FF"
            self.slider_similarity.setStyleSheet(
                f"QSlider::groove:horizontal {{ height: 4px; background: {groove_bg}; border-radius: 2px; }}"
                f"QSlider::sub-page:horizontal {{ background: {tok.accent}; border-radius: 2px; }}"
                f"QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -4px 0; "
                f"border-radius: 6px; background: {handle_bg}; border: 2px solid {tok.accent}; }}"
                f"QSlider::handle:horizontal:hover {{ background: {handle_hover}; border-color: {tok.accent_hover}; }}"
            )
        if hasattr(self, "prog_sep"):
            sep_col = tok.border_subtle if tok.is_dark else "#C7D7E8"
            self.prog_sep.setStyleSheet(f"color: {sep_col}; background: {sep_col}; max-width: 1px;")
        if hasattr(self, "prg_similar"):
            track_bg = tok.border_subtle if tok.is_dark else "#D8E4F0"
            self.prg_similar.setStyleSheet(
                f"QProgressBar {{ border: none; border-radius: 3px; background: {track_bg}; min-height: 6px; max-height: 6px; }}"
                f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
            )
        if hasattr(self, "lbl_similar_progress"):
            self.lbl_similar_progress.setStyleSheet(
                f"color: {tok.text_secondary}; font-family: 'Segoe UI'; font-size: 8pt; background: transparent;"
            )
        if hasattr(self, "btn_stop_similar"):
            stop_bg = tok.bg_elevated if tok.is_dark else "#EBF2FA"
            stop_fg = tok.text_primary if tok.is_dark else "#334E68"
            stop_border = tok.border_strong if tok.is_dark else "#C2D5E8"
            stop_hover_bg = tok.bg_hover if tok.is_dark else "#DCEAF8"
            stop_hover_border = tok.accent if tok.is_dark else "#6B9ED4"
            stop_pressed_bg = tok.selection_bg if tok.is_dark else "#C9DFF5"
            self.btn_stop_similar.setStyleSheet(
                f"QToolButton {{ color: {stop_fg}; background: {stop_bg}; border: 1px solid {stop_border}; "
                "border-radius: 9px; padding: 0px 8px; font-family: 'Segoe UI'; font-size: 7.5pt; font-weight: 600; }"
                f"QToolButton:hover {{ background: {stop_hover_bg}; border-color: {stop_hover_border}; color: {tok.text_primary}; }}"
                f"QToolButton:pressed {{ background: {stop_pressed_bg}; }}"
            )

    def _apply_smart_toggle_style(self, is_dark: bool) -> None:
        if not hasattr(self, "btn_smart_search"):
            return
        if is_dark:
            self.btn_smart_search.setStyleSheet(
                "QPushButton#ScopeBarSmartToggle {"
                " background: #1B2028; color: #CBD5E1; border: 1px solid #3B4252;"
                " border-radius: 6px; padding: 1px 8px; font-family: 'Segoe UI'; font-size: 8pt;"
                "}"
                "QPushButton#ScopeBarSmartToggle:hover { background: #252C37; border-color: #60A5FA; }"
                "QPushButton#ScopeBarSmartToggle:checked {"
                " background: #1E3A5F; color: #DBEAFE; border-color: #3B82F6; font-weight: 600;"
                "}"
            )
        else:
            self.btn_smart_search.setStyleSheet(
                "QPushButton#ScopeBarSmartToggle {"
                " background: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;"
                " border-radius: 6px; padding: 1px 8px; font-family: 'Segoe UI'; font-size: 8pt;"
                "}"
                "QPushButton#ScopeBarSmartToggle:hover { background: #F1F5F9; border-color: #7DA2CE; }"
                "QPushButton#ScopeBarSmartToggle:checked {"
                " background: #DBEAFE; color: #1E3A8A; border-color: #60A5FA; font-weight: 600;"
                "}"
            )

    def _on_smart_search_toggled(self, checked: bool) -> None:
        if "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/smart_search_enabled", bool(checked))
            except Exception:
                pass
        self.smart_search_toggled.emit(bool(checked))

    def is_smart_search_enabled(self) -> bool:
        return bool(hasattr(self, "btn_smart_search") and self.btn_smart_search.isChecked())

    def embed_query_interpretation_bar(self, bar: Any) -> None:
        """Merge QueryInterpretationBar pills + right AI slider onto Row 2 (max 2 rows total)."""
        self._interp_bar = bar
        bar.setParent(self.r2_scroll.widget())
        if hasattr(bar, "mark_embedded_in_scope_bar"):
            bar.mark_embedded_in_scope_bar()
        # Insert pills directly after vertical separator (before trailing stretch)
        insert_idx = max(0, self.r2_layout.count() - 1)
        self.r2_layout.insertWidget(insert_idx, bar)
        # Reparent right-side AI sensitivity slider + Save as Smart Album cluster onto Row 2
        if hasattr(bar, "right_controls_host"):
            bar.right_controls_host.setParent(self._row2_host)
            self._row2_host_layout.addWidget(bar.right_controls_host, 0)
        elif hasattr(bar, "visual_slider_host"):
            bar.visual_slider_host.setParent(self._row2_host)
            self._row2_host_layout.addWidget(bar.visual_slider_host, 0)
        if hasattr(bar, "save_as_smart_album_requested"):
            bar.save_as_smart_album_requested.connect(self.save_smart_album_requested.emit)
        if hasattr(bar, "visibility_changed"):
            bar.visibility_changed.connect(self._sync_row2_and_height)
        self._sync_row2_and_height()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self._interp_bar is not None and hasattr(self._interp_bar, "set_compact_slider_labels"):
            self._interp_bar.set_compact_slider_labels(self.width() < 540)

    def _sync_row2_and_height(self) -> None:
        has_persistent = bool(
            self._has_scope_label
            or self._has_chips
            or self._has_sim_controls
            or self._has_best_shots_controls
        )
        has_interp = bool(self._interp_bar is not None and not self._interp_bar.isHidden())
        row2_vis = bool(has_persistent or has_interp)
        if hasattr(self, "_row2_vsep"):
            self._row2_vsep.setVisible(bool(has_persistent and has_interp))
        if hasattr(self, "_row2_host"):
            self._row2_host.setVisible(row2_vis)
        if self._interp_divider is not None:
            self._interp_divider.setVisible(row2_vis)
        h = 38 + (33 if row2_vis else 0)
        self.setFixedHeight(h)
        self.updateGeometry()

    def _prefix_label_style(self) -> str:
        color = "#94A3B8" if self._dark_mode else "#55687C"
        return f"color: {color}; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;"

    def _sep_label_style(self) -> str:
        color = "#E2E8F0" if self._dark_mode else "#1E395B"
        return f"color: {color}; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; background: transparent;"

    def _bool_toggle_style(self) -> str:
        if self._dark_mode:
            return (
                "QToolButton { color: #E2E8F0; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; "
                "background: rgba(148, 163, 184, 0.14); border: 1px solid rgba(148, 163, 184, 0.30); "
                "border-radius: 3px; padding: 0px 5px; margin: 0px 1px; }"
                "QToolButton:hover { background: #334155; border-color: #60A5FA; color: #FFFFFF; }"
            )
        return (
            "QToolButton { color: #1E395B; font-weight: bold; font-family: 'Segoe UI'; font-size: 8.5pt; "
            "background: rgba(30, 57, 91, 0.08); border: 1px solid rgba(30, 57, 91, 0.22); "
            "border-radius: 3px; padding: 0px 5px; margin: 0px 1px; }"
            "QToolButton:hover { background: #DCE8F6; border-color: #3399FF; color: #0F2540; }"
        )

    def _make_prefix_label(self, text: str) -> QLabel:
        lbl = QLabel(text, self.chips_widget)
        lbl.setProperty("chip_role", "prefix")
        lbl.setStyleSheet(self._prefix_label_style())
        return lbl

    def _make_sep_label(self, text: str) -> QLabel:
        lbl = QLabel(text, self.chips_widget)
        lbl.setProperty("chip_role", "sep")
        lbl.setStyleSheet(self._sep_label_style())
        return lbl

    def _make_boolean_toggle_btn(self, facet: str, current_mode: str) -> QToolButton:
        is_or = str(current_mode or "OR").upper() == "OR"
        next_mode = "AND" if is_or else "OR"
        btn = QToolButton(self.chips_widget)
        btn.setText("/" if is_or else "+")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setAutoRaise(True)
        btn.setProperty("chip_role", "bool_toggle")
        btn.setProperty("bool_facet", facet)
        btn.setProperty("bool_mode", "OR" if is_or else "AND")
        btn.setToolTip(
            "Showing items matching ANY (OR) - click to switch to ALL (AND)"
            if is_or
            else "Showing items matching ALL (AND) - click to switch to ANY (OR)"
        )
        btn.setStyleSheet(self._bool_toggle_style())
        if facet == "person":
            btn.clicked.connect(lambda _c=False, m=next_mode: self.person_boolean_toggled.emit(m))
        else:
            btn.clicked.connect(lambda _c=False, m=next_mode: self.tag_boolean_toggled.emit(m))
        return btn

    def _apply_chip_theme_styles(self) -> None:
        if not hasattr(self, "chips_layout"):
            return
        for idx in range(self.chips_layout.count()):
            item = self.chips_layout.itemAt(idx)
            w = item.widget() if item is not None else None
            if w is None:
                continue
            if isinstance(w, FilterChip):
                w.set_dark_mode(self._dark_mode)
            else:
                role = w.property("chip_role")
                if role == "prefix":
                    w.setStyleSheet(self._prefix_label_style())
                elif role == "sep":
                    w.setStyleSheet(self._sep_label_style())
                elif role == "bool_toggle":
                    w.setStyleSheet(self._bool_toggle_style())

    # -------------------------------------------------------------------------
    # Public Control & Query API
    # -------------------------------------------------------------------------
    def set_scope_label(self, desc: str | None) -> None:
        """Updates the 'Folder: Pictures' label, or hides folder scope if no folder is active."""
        if not desc:
            self._has_scope_label = False
            self.lbl_scope_label.setVisible(False)
            self.lbl_scope_value.setVisible(False)
            self.btn_search_all.setVisible(False)
            self.sep_folder.setVisible(False)
            self._sync_row2_and_height()
            return

        desc_str = str(desc).strip()
        if desc_str.lower().startswith("folder:"):
            _, val = desc_str.split(":", 1)
            folder_name = val.strip()
            self._has_scope_label = True
            self.lbl_scope_label.setText("Folder:")
            self.lbl_scope_value.setText(folder_name)
            self.lbl_scope_label.setVisible(True)
            self.lbl_scope_value.setVisible(True)
            self.btn_search_all.setVisible(True)
            self.sep_folder.setVisible(True)
        else:
            self._has_scope_label = False
            self.lbl_scope_label.setVisible(False)
            self.lbl_scope_value.setVisible(False)
            self.btn_search_all.setVisible(False)
            self.sep_folder.setVisible(False)
        self._sync_row2_and_height()

    def update_active_filter_chips(
        self,
        filter_state: dict[str, Any],
        catalog_repo: CatalogRepository,
        location_label: str | None = None,
        special_people_label: str | None = None,
        date_label: str | None = None,
        subject_label: str | None = None,
    ) -> None:
        """Re-renders active People, Tag, Rating, Flag, Date, Location, Media type, and Orientation facet chips."""
        while self.chips_layout.count():
            item = self.chips_layout.takeAt(0)
            if item.widget() is not None:
                w = item.widget()
                w.setParent(None)
                w.deleteLater()

        # 1. Active People Chips: "People: Alice / Bob" (OR) or "People: Alice + Bob" (AND)
        person_ids = filter_state.get("person_ids", ())
        if person_ids:
            self.chips_layout.addWidget(self._make_prefix_label("People:"))

            person_mode = filter_state.get("person_boolean_mode", "OR")

            for idx, pid in enumerate(person_ids):
                if idx > 0:
                    self.chips_layout.addWidget(self._make_boolean_toggle_btn("person", str(person_mode)))

                p_name = self._resolve_person_name(int(pid), catalog_repo)
                chip = FilterChip(p_name, self.chips_widget, dark_mode=self._dark_mode)
                chip.remove_clicked.connect(lambda p_id=int(pid): self.person_remove_requested.emit(p_id))
                self.chips_layout.addWidget(chip)
        elif special_people_label:
            self.chips_layout.addWidget(self._make_prefix_label("People:"))

            chip = FilterChip(special_people_label, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.special_people_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 2. Active Descriptive Tag Chips: "Tagged: Burma / Nansumay" (OR) or "Tagged: Burma + Nansumay" (AND)
        include_tag_ids = filter_state.get("include_tag_ids", ())
        if include_tag_ids:
            self.chips_layout.addWidget(self._make_prefix_label("Tagged:"))

            tag_mode = filter_state.get("tag_boolean_mode", "OR")

            for idx, tid in enumerate(include_tag_ids):
                if idx > 0:
                    self.chips_layout.addWidget(self._make_boolean_toggle_btn("tag", str(tag_mode)))

                t_name = self._resolve_tag_name(int(tid), catalog_repo)
                chip = FilterChip(t_name, self.chips_widget, dark_mode=self._dark_mode)
                chip.remove_clicked.connect(lambda t_id=int(tid): self.tag_remove_requested.emit(t_id))
                self.chips_layout.addWidget(chip)

        exclude_tag_ids = filter_state.get("exclude_tag_ids", ())
        if exclude_tag_ids:
            self.chips_layout.addWidget(self._make_prefix_label("Not tagged:"))
            for idx, tid in enumerate(exclude_tag_ids):
                if idx > 0:
                    self.chips_layout.addWidget(self._make_sep_label(", "))
                t_name = self._resolve_tag_name(int(tid), catalog_repo)
                chip = FilterChip(t_name, self.chips_widget, dark_mode=self._dark_mode)
                chip.remove_clicked.connect(lambda t_id=int(tid): self.exclude_tag_remove_requested.emit(t_id))
                self.chips_layout.addWidget(chip)

        if filter_state.get("untagged_only"):
            chip = FilterChip("Not tagged", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.untagged_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 3. Active Rating Chip: "Rating: ★ 4 or higher"
        ratings = filter_state.get("ratings", ())
        if ratings:
            self.chips_layout.addWidget(self._make_prefix_label("Rating:"))

            if tuple(ratings) == (0,):
                r_text = "Unrated"
            else:
                min_r = min(ratings)
                r_text = f"★ {min_r} or higher" if len(ratings) > 1 else f"★ {min_r} only"
            chip = FilterChip(r_text, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.rating_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 4. Active Favourites, Best Shots & Flagged Chips
        if filter_state.get("favourites_only"):
            chip = FilterChip("♥ Favourites", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.favourites_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        if filter_state.get("last_import_only"):
            chip = FilterChip("Last Import", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.last_import_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        if filter_state.get("best_shots_only"):
            chip = FilterChip("✨ Best shots", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.best_shots_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        if filter_state.get("stacks_only"):
            chip = FilterChip("Photo stacks", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.stacks_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        flag_flt = filter_state.get("flag_filter")
        if flag_flt == 1 or (flag_flt is None and filter_state.get("flagged_only")):
            chip = FilterChip("Picked", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.flagged_clear_requested.emit)
            self.chips_layout.addWidget(chip)
        elif flag_flt == -1:
            chip = FilterChip("Rejected", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.flagged_clear_requested.emit)
            self.chips_layout.addWidget(chip)
        elif flag_flt == 0:
            chip = FilterChip("Unflagged", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.flagged_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        edited_flt = filter_state.get("edited_filter")
        if edited_flt == 1 or (edited_flt is None and filter_state.get("edited_only")):
            chip = FilterChip("Edited", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.edited_clear_requested.emit)
            self.chips_layout.addWidget(chip)
        elif edited_flt == 0:
            chip = FilterChip("Not edited", self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.edited_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        maint_key = filter_state.get("maintenance_filter")
        if maint_key:
            from src.db.library_maintenance_ops import get_maintenance_album_spec
            m_spec = get_maintenance_album_spec(str(maint_key))
            m_label = f"Maintenance: {m_spec['name']}" if m_spec else f"Maintenance: {maint_key}"
            chip = FilterChip(m_label, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.maintenance_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 5. Active Month / Date Chip: "Date: Today", "Date: 15 November 2026", "Date: October 2022"
        dates_list = list(filter_state.get("dates") or ())
        d_year = filter_state.get("date_year")
        d_month = filter_state.get("date_month")
        d_day = filter_state.get("date_day")
        if date_label or len(dates_list) > 1 or d_year is not None or d_month is not None or d_day is not None:
            self.chips_layout.addWidget(self._make_prefix_label("Date:"))

            def _fmt_date_tuple(dy: Any, dm: Any, dd: Any) -> str:
                parts: list[str] = []
                if dd is not None:
                    parts.append(str(dd))
                if dm is not None and 1 <= int(dm) <= 12:
                    parts.append(calendar.month_name[int(dm)])
                if dy is not None:
                    parts.append(str(dy))
                elif dm is not None and dd is None:
                    parts.append("(any year)")
                return " ".join(parts) or "Date"

            if date_label:
                d_text = date_label
            elif len(dates_list) > 1:
                d_text = " + ".join(_fmt_date_tuple(y, m, d) for y, m, d in dates_list)
            else:
                d_text = _fmt_date_tuple(d_year, d_month, d_day)
            chip = FilterChip(d_text, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.date_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 6. Active Location or Find Similar Chip
        if location_label:
            if not str(location_label).startswith("Similar to "):
                self.chips_layout.addWidget(self._make_prefix_label("Location:"))

            chip = FilterChip(location_label, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.location_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 6a. Active Subject Chip
        subj_text = str(subject_label or "").strip()
        if not subj_text:
            subj_keys = list(filter_state.get("active_subject_keys") or ())
            if subj_keys:
                subj_text = ", ".join(str(k).replace("_", " ").strip().title() for k in subj_keys if str(k).strip())
        if subj_text:
            self.chips_layout.addWidget(self._make_prefix_label("Subject:"))
            chip = FilterChip(subj_text, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.subject_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 6b. Active Camera Chip(s)
        cams_list = list(filter_state.get("camera_models") or ())
        if not cams_list and filter_state.get("camera_model"):
            cams_list = [str(filter_state.get("camera_model"))]
        if cams_list:
            self.chips_layout.addWidget(self._make_prefix_label("Camera:"))
            cam_text = " + ".join(
                "No camera info" if c == "__NO_CAMERA__" else str(c) for c in cams_list
            )
            chip = FilterChip(cam_text, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.camera_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 7. Active Media Type Chip: "Media type: Video" (or "Photos", "RAW", "Motion photos") - ignore "all"
        media_type = filter_state.get("media_type")
        m_val = str(media_type or "").lower().strip()
        if m_val and m_val not in ("all", "none"):
            self.chips_layout.addWidget(self._make_prefix_label("Media type:"))

            if m_val in ("video", "videos"):
                m_label = "Video"
            elif m_val in ("image", "images", "photo", "photos", "picture", "pictures"):
                m_label = "Photos"
            elif m_val in ("raw", "raws"):
                m_label = "RAW"
            elif m_val in ("motion", "live"):
                m_label = "Motion photos"
            elif m_val == "hdr":
                m_label = "HDR"
            elif m_val == "docs_screenshots":
                m_label = "Docs & Screenshots"
            elif m_val == "documents":
                m_label = "Documents & Receipts"
            elif m_val == "screenshots":
                m_label = "Screenshots"
            elif m_val == "hide_screenshots":
                m_label = "Hide Docs & Screenshots"
            else:
                m_label = str(media_type).capitalize()

            chip = FilterChip(m_label, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.media_type_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 8. Active Orientation Chip: "Orientation: Landscape" / "Orientation: Portrait" - ignore "all"
        orient_val = str(filter_state.get("orientation_filter") or "").lower().strip()
        if orient_val and orient_val not in ("all", "none"):
            self.chips_layout.addWidget(self._make_prefix_label("Orientation:"))

            o_label = "Landscape" if orient_val == "landscape" else (
                "Portrait" if orient_val == "portrait" else orient_val.capitalize()
            )
            chip = FilterChip(o_label, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.orientation_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 8b. Active EXIF ISO / Aperture / Focal Length Chips
        iso_labels = {"low": "Low (≤400)", "medium": "Medium (400–1600)", "high": "High (>1600)"}
        iso_val = str(filter_state.get("iso_bucket") or "").strip().lower()
        if iso_val in iso_labels:
            self.chips_layout.addWidget(self._make_prefix_label("ISO:"))
            chip = FilterChip(iso_labels[iso_val], self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.exif_iso_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        ap_labels = {"wide": "Wide (≤f/2.8)", "mid": "Mid (f/2.8–f/8)", "narrow": "Narrow (>f/8)"}
        ap_val = str(filter_state.get("aperture_bucket") or "").strip().lower()
        if ap_val in ap_labels:
            self.chips_layout.addWidget(self._make_prefix_label("Aperture:"))
            chip = FilterChip(ap_labels[ap_val], self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.exif_aperture_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        focal_labels = {
            "ultrawide": "Ultra-wide (<24mm)",
            "wide": "Wide (24–35mm)",
            "standard": "Standard (35–70mm)",
            "telephoto": "Telephoto (>70mm)",
        }
        focal_val = str(filter_state.get("focal_bucket") or "").strip().lower()
        if focal_val in focal_labels:
            self.chips_layout.addWidget(self._make_prefix_label("Focal:"))
            chip = FilterChip(focal_labels[focal_val], self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.exif_focal_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        lens_val = str(filter_state.get("lens_filter") or "").strip()
        if lens_val:
            self.chips_layout.addWidget(self._make_prefix_label("Lens:"))
            disp_lens = lens_val if len(lens_val) <= 28 else lens_val[:25] + "…"
            chip = FilterChip(disp_lens, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.exif_lens_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        film_val = str(filter_state.get("film_mode_filter") or "").strip()
        if film_val:
            self.chips_layout.addWidget(self._make_prefix_label("Film:"))
            chip = FilterChip(film_val, self.chips_widget, dark_mode=self._dark_mode)
            chip.remove_clicked.connect(self.exif_film_mode_clear_requested.emit)
            self.chips_layout.addWidget(chip)

        # 8c. Active Dominant Colour Swatch Chips
        color_ids = list(filter_state.get("color_ids") or ())
        if color_ids:
            from src.core.duplicate_finder import DOMINANT_COLOR_BY_ID

            self.chips_layout.addWidget(self._make_prefix_label("Colour:"))
            for cid in color_ids:
                entry = DOMINANT_COLOR_BY_ID.get(str(cid).lower())
                c_label = entry[1] if entry else str(cid).capitalize()
                chip = FilterChip(c_label, self.chips_widget, dark_mode=self._dark_mode)
                chip.remove_clicked.connect(lambda c=str(cid): self.color_clear_requested.emit(c))
                self.chips_layout.addWidget(chip)

        self._has_chips = self.chips_layout.count() > 0
        self._sync_row2_and_height()

    def _resolve_person_name(self, person_id: int, catalog_repo: CatalogRepository) -> str:
        conn = catalog_repo.engine.catalog_conn()
        row = conn.execute("SELECT name FROM people WHERE id = ?;", (person_id,)).fetchone()
        if row:
            return str(row[0])
        return f"Person #{person_id}"

    def _resolve_tag_name(self, tag_id: int, catalog_repo: CatalogRepository) -> str:
        conn = catalog_repo.engine.catalog_conn()
        row = conn.execute("SELECT name FROM tags WHERE id = ?;", (tag_id,)).fetchone()
        if row:
            return str(row[0])
        return f"Tag #{tag_id}"

    # -------------------------------------------------------------------------
    # Pinning & Visibility
    # -------------------------------------------------------------------------
    def is_pinned(self) -> bool:
        return self._is_pinned

    def set_pinned(self, pinned: bool) -> None:
        self._is_pinned = bool(pinned)
        self.btn_pin.blockSignals(True)
        self.btn_pin.setChecked(self._is_pinned)
        self.btn_pin.setToolTip(
            "Unpin search bar (auto-hide when cleared)" if self._is_pinned else "Pin search bar (keep visible)"
        )
        self._refresh_pin_appearance()
        self.btn_pin.blockSignals(False)

    def _on_pin_toggled(self, checked: bool) -> None:
        self._is_pinned = checked
        self.btn_pin.setToolTip(
            "Unpin search bar (auto-hide when cleared)" if checked else "Pin search bar (keep visible)"
        )
        self._refresh_pin_appearance()
        self.pin_toggled.emit(checked)

    def _on_close_clicked(self) -> None:
        self.set_pinned(False)
        self.txt_search.clear()
        self.close_requested.emit()

    def focus_search_input(self) -> None:
        self.txt_search.setFocus()
        self.txt_search.selectAll()

    def clear_search_input(self) -> None:
        self.txt_search.clear()

    def set_search_text(self, text: str, *, force: bool = False) -> None:
        """Set search box text safely without swallowing trailing spaces while focused."""
        incoming = str(text or "")
        if not force:
            if self.txt_search.hasFocus():
                return
            if self.txt_search.text().strip() == incoming.strip():
                return
        if self.txt_search.text() == incoming:
            return
        self.txt_search.blockSignals(True)
        self.txt_search.setText(incoming)
        self.txt_search.blockSignals(False)

    def search_text(self) -> str:
        return self.txt_search.text()

    def _on_search_text_edited(self, text: str) -> None:
        self.search_typing.emit(str(text or ""))
        self._debounce_timer.start()

    def _emit_search_text(self) -> None:
        self.search_text_changed.emit(self.txt_search.text().strip())

    def _on_search_return_pressed(self) -> None:
        if self._debounce_timer.isActive():
            self._debounce_timer.stop()
        txt = self.txt_search.text().strip()
        self.search_text_changed.emit(txt)
        self.search_return_pressed.emit(txt)

    def set_best_shots_controls(self, visible: bool, *, limit_mode: str = "top_15") -> None:
        self._has_best_shots_controls = bool(visible)
        if hasattr(self, "best_shots_controls_widget"):
            self.best_shots_controls_widget.setVisible(bool(visible))
            self.best_shots_controls_widget.set_limit_mode(limit_mode)
        self._sync_row2_and_height()

    def set_similarity_controls(self, visible: bool, threshold_pct: int = 81) -> None:
        self._has_sim_controls = bool(visible)
        if hasattr(self, "similar_controls_widget"):
            self.similar_controls_widget.setVisible(bool(visible))
        if not visible and hasattr(self, "similar_progress_widget"):
            self.similar_progress_widget.setVisible(False)
        if hasattr(self, "slider_similarity"):
            pct = max(70, min(98, int(threshold_pct)))
            self.slider_similarity.blockSignals(True)
            self.slider_similarity.setValue(pct)
            self.slider_similarity.blockSignals(False)
            if hasattr(self, "lbl_similarity_val"):
                self.lbl_similarity_val.setText(f"{pct}%")
        self._sync_row2_and_height()

    def set_similar_scan_progress(
        self,
        active: bool,
        current: int = 0,
        total: int = 0,
        text: str = "",
    ) -> None:
        if not hasattr(self, "similar_progress_widget"):
            return
        self.similar_progress_widget.setVisible(bool(active))
        if not active:
            return
        if total > 0:
            self.prg_similar.setRange(0, int(total))
            self.prg_similar.setValue(min(int(current), int(total)))
        else:
            self.prg_similar.setRange(0, 0)
        if text:
            self.lbl_similar_progress.setText(text)
        elif total > 0:
            pct = int(round((min(int(current), int(total)) / float(total)) * 100.0))
            self.lbl_similar_progress.setText(f"{pct}% · {int(current):,}/{int(total):,}")
        else:
            self.lbl_similar_progress.setText("Searching…")

    def _on_similarity_slider_changed(self, val: int) -> None:
        if hasattr(self, "lbl_similarity_val"):
            self.lbl_similarity_val.setText(f"{int(val)}%")
        self._sim_debounce_timer.start()

    def _emit_similarity_threshold(self) -> None:
        if self._sim_debounce_timer.isActive():
            self._sim_debounce_timer.stop()
        if hasattr(self, "slider_similarity"):
            self.similarity_threshold_changed.emit(int(self.slider_similarity.value()))

    # -------------------------------------------------------------------------
    # Quick Filter / Sort / Group Dropdown Pills (Row 1, left of Pin button)
    # -------------------------------------------------------------------------
    def _make_scope_pill(self, label: str, icon_kind: str, tooltip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("ScopeBarQuickPill")
        btn.setProperty("_pill_icon_kind", icon_kind)
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn.setPopupMode(QToolButton.InstantPopup)
        btn.setText(label)
        btn.setIcon(_make_scope_pill_icon(icon_kind, self._dark_mode, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedHeight(24)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip(tooltip)
        self._apply_single_pill_style(btn, self._dark_mode)
        return btn

    def _apply_single_pill_style(self, btn: QToolButton, is_dark: bool) -> None:
        theme = getattr(self, "_theme_name", "dark" if is_dark else "wlpg_aero")
        if is_dark != (theme in ("dark", "dark_modern")):
            theme = "dark" if is_dark else "wlpg_aero"
        btn.setStyleSheet(scope_pill_qss(theme) + _AERO_TOOLTIP_STYLE)

    def _apply_quick_pills_theme(self, is_dark: bool) -> None:
        for btn in (
            getattr(self, "btn_quick_filter", None),
            getattr(self, "btn_quick_sort", None),
            getattr(self, "btn_quick_group", None),
        ):
            if btn is not None:
                kind = str(btn.property("_pill_icon_kind") or "")
                if kind:
                    btn.setIcon(_make_scope_pill_icon(kind, is_dark, 14))
                self._apply_single_pill_style(btn, is_dark)

    def set_quick_subjects(
        self, presets: Sequence[Any], counts: dict[str, int] | None = None
    ) -> None:
        """Supply pinned Subjects for the Quick Filter -> Subjects submenu (empty hides submenu)."""
        self._quick_subjects = [
            (str(getattr(p, "key", p[0] if isinstance(p, tuple) else "")), str(getattr(p, "label", p[1] if isinstance(p, tuple) else "")))
            for p in (presets or ())
        ]
        self._quick_subject_counts = dict(counts or {})
        if hasattr(self, "btn_quick_filter"):
            self._rebuild_quick_filter_menu()

    def set_media_subtype_presence_provider(self, cb: Any) -> None:
        self._media_subtype_presence_provider = cb

    def _rebuild_quick_filter_menu(self) -> None:
        if not hasattr(self, "_quick_filter_menu"):
            self._quick_filter_menu = QMenu(self.btn_quick_filter)
            self._quick_filter_menu.setFont(QFont("Segoe UI", 9))
            self._quick_filter_menu.setToolTipsVisible(True)
            self._quick_filter_menu.aboutToShow.connect(lambda: self._populate_quick_filter_menu(use_provider=True))
            self.btn_quick_filter.setMenu(self._quick_filter_menu)
        self._populate_quick_filter_menu(use_provider=False)

    def _populate_quick_filter_menu(self, *, use_provider: bool = False) -> None:
        from src.ui.ribbon_menus_helper import apply_filter_action_state, populate_media_type_section
        from src.ui.theme_tokens import menu_stylesheet

        theme = getattr(self, "_theme_name", "dark" if self._dark_mode else "wlpg_aero")
        menu = self._quick_filter_menu
        menu.clear()
        menu.setStyleSheet(menu_stylesheet(theme_name=theme))
        hdr = menu.addAction("Filter")
        hdr.setEnabled(False)
        grp = QActionGroup(menu)
        grp.setExclusive(True)

        def _add(target_menu: QMenu, label: str, key: str, icon_name: str | None = None) -> None:
            act = target_menu.addAction(label)
            apply_filter_action_state(act, self._quick_filter_key == key, theme, icon_name=icon_name)
            grp.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.quick_filter_selected.emit(k))

        _add(menu, "All", "all", "layout_grid")
        _add(menu, "Favourites", "favourites", "favourite")
        _add(menu, "Best shots (Highlights)", "best_shots", "best_shots")
        flagged_sub = menu.addMenu(make_wlpg_icon("flag", 16), "Flagged")
        flagged_sub.setFont(QFont("Segoe UI", 9))
        flagged_sub.setStyleSheet(menu_stylesheet(theme_name=theme))
        _add(flagged_sub, "Picked", "flag_picked", "flag")
        _add(flagged_sub, "Rejected", "flag_rejected", "flag")
        menu.addSeparator()

        prov = getattr(self, "_media_subtype_presence_provider", None)
        pres = (prov() or {}) if (use_provider and callable(prov)) else (getattr(self, "_cached_subtype_presence", None) or {})
        if use_provider and callable(prov):
            self._cached_subtype_presence = dict(pres)

        mt_submenus = populate_media_type_section(
            menu,
            self.quick_filter_selected.emit,
            active_media_type=self._quick_filter_key,
            subtype_presence=pres,
            on_toggle_hide=self.hide_docs_toggled.emit,
            hide_checked=bool(getattr(self, "_hide_docs_screenshots", False)),
            theme_name=theme,
            action_group=grp,
            include_all=False,
        )

        submenus = [flagged_sub, *mt_submenus]
        if getattr(self, "_quick_subjects", None):
            menu.addSeparator()
            subj_sub = menu.addMenu(make_wlpg_icon("subjects", 16), "Subjects")
            subj_sub.setFont(QFont("Segoe UI", 9))
            subj_sub.setStyleSheet(menu_stylesheet(theme_name=theme))
            s_ico = make_wlpg_icon("subjects", 16)
            for skey, slabel in self._quick_subjects:
                cnt = self._quick_subject_counts.get(skey)
                txt = f"{slabel} ({cnt:,})" if cnt is not None else slabel
                act_s = subj_sub.addAction(s_ico, txt)
                act_s.triggered.connect(
                    lambda _c=False, k=skey, lbl=slabel: self.quick_subject_selected.emit(k, lbl)
                )
            subj_sub.addSeparator()
            act_cust = subj_sub.addAction(make_wlpg_icon("options", 16), "Customize Subjects...")
            act_cust.triggered.connect(self.customize_subjects_requested.emit)
            submenus.append(subj_sub)
        menu._submenus = submenus

    def set_ai_relevance_available(self, available: bool) -> None:
        val = bool(available)
        if val != self._ai_relevance_available:
            self._ai_relevance_available = val
            self._rebuild_quick_sort_menu()

    def _rebuild_quick_sort_menu(self) -> None:
        menu = QMenu(self.btn_quick_sort)
        menu.setFont(QFont("Segoe UI", 9))
        hdr = menu.addAction("Sort by")
        hdr.setEnabled(False)
        grp = QActionGroup(menu)
        grp.setExclusive(True)
        if getattr(self, "_ai_relevance_available", False):
            act_rel = menu.addAction(make_wlpg_icon("subjects", 16), "Relevance (AI)")
            act_rel.setCheckable(True)
            act_rel.setChecked(self._quick_sort_by == "relevance")
            grp.addAction(act_rel)
            act_rel.triggered.connect(lambda _c=False: self.quick_sort_selected.emit("relevance", False))
            menu.addSeparator()
        for label, key in SORT_BY_CRITERIA:
            act = menu.addAction(make_wlpg_icon(_SORT_ICON_KIND.get(key, "calendar"), 16), label)
            act.setCheckable(True)
            act.setChecked(self._quick_sort_by == key)
            grp.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.quick_sort_selected.emit(k, self._quick_sort_rev))
        menu.addSeparator()
        dir_grp = QActionGroup(menu)
        dir_grp.setExclusive(True)
        for lbl, rev in (("Ascending", False), ("Descending", True)):
            a = menu.addAction(lbl)
            a.setCheckable(True)
            a.setChecked(self._quick_sort_rev is rev)
            dir_grp.addAction(a)
            a.triggered.connect(lambda _c=False, r=rev: self.quick_sort_selected.emit(self._quick_sort_by, r))
        self.btn_quick_sort.setMenu(menu)

    def set_has_film_modes_provider(self, cb: Any) -> None:
        self._has_film_modes_provider = cb

    def _rebuild_quick_group_menu(self) -> None:
        if not hasattr(self, "_quick_group_menu"):
            self._quick_group_menu = QMenu(self.btn_quick_group)
            self._quick_group_menu.setFont(QFont("Segoe UI", 9))
            self._quick_group_menu.aboutToShow.connect(self._populate_quick_group_menu)
            self.btn_quick_group.setMenu(self._quick_group_menu)

    def _populate_quick_group_menu(self) -> None:
        from src.ui.ribbon_menus_helper import filter_group_by_criteria

        menu = self._quick_group_menu
        menu.clear()
        hdr = menu.addAction("Group by")
        hdr.setEnabled(False)
        grp = QActionGroup(menu)
        grp.setExclusive(True)
        prov = getattr(self, "_has_film_modes_provider", None)
        has_films = bool(prov()) if callable(prov) else True
        for label, key in filter_group_by_criteria(GROUP_BY_CRITERIA, has_films, self._quick_group_by):
            act = menu.addAction(make_wlpg_icon(_GROUP_ICON_KIND.get(key, "calendar"), 16), label)
            act.setCheckable(True)
            act.setChecked(self._quick_group_by == key)
            grp.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.quick_group_selected.emit(k, self._quick_group_rev))
        menu.addSeparator()
        dir_grp = QActionGroup(menu)
        dir_grp.setExclusive(True)
        for lbl, rev in (("Ascending", False), ("Descending", True)):
            a = menu.addAction(lbl)
            a.setCheckable(True)
            a.setChecked(self._quick_group_rev is rev)
            dir_grp.addAction(a)
            a.triggered.connect(lambda _c=False, r=rev: self.quick_group_selected.emit(self._quick_group_by, r))

    def set_hide_docs_screenshots(self, enabled: bool) -> None:
        self._hide_docs_screenshots = bool(enabled)
        self.sync_quick_filter_state(self._quick_filter_key, hide_docs=self._hide_docs_screenshots)

    def sync_quick_filter_state(self, filter_key: str, *, hide_docs: bool | None = None) -> None:
        key = str(filter_key or "all").lower()
        if hide_docs is not None:
            self._hide_docs_screenshots = bool(hide_docs)
        labels = {
            "all": "All",
            "favourites": "Favourites",
            "best_shots": "Best shots",
            "flag_picked": "Picked",
            "flag_rejected": "Rejected",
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
        self._quick_filter_key = key if key in labels else "all"
        if hasattr(self, "btn_quick_filter"):
            base_lbl = labels[self._quick_filter_key]
            hide_active = bool(getattr(self, "_hide_docs_screenshots", False)) and self._quick_filter_key not in (
                "docs_screenshots",
                "documents",
                "screenshots",
                "hide_screenshots",
            )
            if hide_active:
                disp = "All (no docs)" if self._quick_filter_key == "all" else f"{base_lbl} · no docs"
                self.btn_quick_filter.setText(disp)
                self.btn_quick_filter.setToolTip(
                    "Hiding Documents & Screenshots — uncheck in Filter menu to show all"
                )
            else:
                self.btn_quick_filter.setText(base_lbl)
                self.btn_quick_filter.setToolTip("Quick filter")
            self._rebuild_quick_filter_menu()

    def sync_quick_sort_state(self, sort_by: str, reverse: bool = False) -> None:
        self._quick_sort_by = str(sort_by or "date").lower()
        self._quick_sort_rev = bool(reverse)
        label_map = {k: lbl for lbl, k in SORT_BY_CRITERIA}
        label_map["relevance"] = "Relevance"
        if hasattr(self, "btn_quick_sort"):
            self.btn_quick_sort.setText(label_map.get(self._quick_sort_by, "Date taken"))
            self._rebuild_quick_sort_menu()

    def sync_quick_group_state(self, group_by: str, reverse: bool = False) -> None:
        self._quick_group_by = str(group_by or "month").lower()
        self._quick_group_rev = bool(reverse)
        label_map = {k: lbl for lbl, k in GROUP_BY_CRITERIA}
        label_map["none"] = "None"
        if hasattr(self, "btn_quick_group"):
            self.btn_quick_group.setText(label_map.get(self._quick_group_by, "Month taken"))
