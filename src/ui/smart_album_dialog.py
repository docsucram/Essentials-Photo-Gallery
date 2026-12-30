from __future__ import annotations

import calendar
import re
from typing import Any

from PySide6.QtCore import QDate, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QStandardItemModel
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import CatalogRepository
from src.ui.theme_tokens import (
    ThemeTokens,
    build_combobox_qss,
    dialog_base_qss,
    get_theme_tokens,
    scrollbar_qss,
)
from src.ui.win32_frame import apply_windows_dark_titlebar


_RELATIVE_DATE_CHOICES: list[tuple[str, str]] = [
    ("today", "Today"),
    ("yesterday", "Yesterday"),
    ("this_week", "This week"),
    ("last_7_days", "Last 7 days"),
    ("last_30_days", "Last 30 days"),
    ("last_90_days", "Last 90 days"),
    ("this_month", "This month"),
    ("last_month", "Last month"),
    ("this_year", "This year"),
    ("last_year", "Last year"),
]
_RELATIVE_DATE_KEYS: set[str] = {k for k, _ in _RELATIVE_DATE_CHOICES}

_DATE_OPS: list[tuple[str, str]] = [
    ("in_relative", "is in"),
    ("eq", "is on"),
    ("gte", "on or after"),
    ("lte", "on or before"),
    ("between", "is between"),
    ("neq", "is not on"),
]

_UNARY_OPS = {
    "is_empty",
    "is_not_empty",
    "has_gps",
    "no_gps",
    "is_flagged",
    "is_unflagged",
    "is_rejected",
    "is_not_rejected",
    "is_favourite",
    "is_not_favourite",
}


# Declarative field registry driving SmartRuleRowWidget uniformly.
# Each entry: (field_key, label, [(op_key, op_label), ...], editor_kind, choices_or_placeholder)
SMART_FIELD_SPECS: list[tuple[str, str, list[tuple[str, str]], str, Any]] = [
    (
        "people",
        "People",
        [
            ("includes", "includes"),
            ("excludes", "does not include"),
            ("is_empty", "has no people"),
            ("is_not_empty", "has any person"),
        ],
        "autocomplete",
        "Person name...",
    ),
    (
        "face_count",
        "Detected faces",
        [
            ("gte", "is at least (>=)"),
            ("lte", "is at most (<=)"),
            ("eq", "is exactly (=)"),
            ("between", "is between (min-max)"),
        ],
        "text",
        "e.g. 2 or 1-5",
    ),
    (
        "tag",
        "Descriptive tag",
        [
            ("includes", "includes"),
            ("excludes", "does not include"),
            ("is_empty", "has no tags"),
            ("is_not_empty", "has any tag"),
        ],
        "autocomplete",
        "Tag name or path...",
    ),
    (
        "place",
        "Geotag / Place",
        [
            ("contains", "contains"),
            ("not_contains", "does not contain"),
            ("has_gps", "has GPS coordinates"),
            ("no_gps", "has no GPS coordinates"),
        ],
        "autocomplete",
        "Country, state, or city...",
    ),
    (
        "time_of_day",
        "Time of day",
        [
            ("is_preset", "is"),
            ("between_hours", "between hours"),
        ],
        "time_of_day",
        [
            ("morning", "Morning (05:00 - 11:59)"),
            ("afternoon", "Afternoon (12:00 - 16:59)"),
            ("evening", "Evening (17:00 - 20:59)"),
            ("night", "Night (21:00 - 04:59)"),
        ],
    ),
    (
        "on_this_day",
        "On This Day",
        [
            ("is", "matches today's month & day"),
            ("is_not", "does not match today"),
        ],
        "unary",
        "",
    ),
    (
        "album",
        "Album",
        [
            ("in_album", "is in album"),
            ("not_in_album", "is not in album"),
            ("is_not_empty", "is in any album"),
            ("is_empty", "is not in any album"),
        ],
        "autocomplete",
        "Album name...",
    ),
    (
        "date_taken",
        "Date taken",
        _DATE_OPS,
        "date",
        "YYYY-MM-DD",
    ),
    (
        "date_added",
        "Date added",
        _DATE_OPS,
        "date",
        "YYYY-MM-DD",
    ),
    (
        "date_modified",
        "Date modified",
        _DATE_OPS,
        "date",
        "YYYY-MM-DD",
    ),
    (
        "year",
        "Year",
        [
            ("eq", "equals"),
            ("neq", "does not equal"),
            ("gte", "is at least (>=)"),
            ("lte", "is at most (<=)"),
            ("between", "between"),
        ],
        "text",
        "e.g. 2024 or 2020-2024",
    ),
    (
        "month",
        "Month",
        [
            ("eq", "is"),
            ("neq", "is not"),
        ],
        "choices",
        [(str(m), calendar.month_name[m]) for m in range(1, 13)],
    ),
    (
        "camera",
        "Camera",
        [
            ("contains", "contains"),
            ("equals", "equals"),
            ("not_contains", "does not contain"),
            ("is_empty", "is unknown"),
            ("is_not_empty", "is known"),
        ],
        "autocomplete",
        "e.g. X-S20 or Canon...",
    ),
    (
        "camera_make",
        "Camera Manufacturer",
        [
            ("contains", "contains"),
            ("equals", "equals"),
            ("not_contains", "does not contain"),
            ("is_empty", "is unknown"),
            ("is_not_empty", "is known"),
        ],
        "autocomplete",
        "e.g. Fujifilm, Canon, Sony, Apple...",
    ),
    (
        "lens_model",
        "Lens",
        [
            ("contains", "contains"),
            ("equals", "equals"),
            ("not_contains", "does not contain"),
            ("is_empty", "is unknown"),
            ("is_not_empty", "is known"),
        ],
        "autocomplete",
        "e.g. XF 23mm f/2 or 50mm...",
    ),
    (
        "film_mode",
        "Film / Profile",
        [
            ("contains", "contains"),
            ("equals", "equals"),
            ("not_contains", "does not contain"),
            ("is_empty", "is unknown"),
            ("is_not_empty", "is known"),
        ],
        "autocomplete",
        "e.g. Classic Chrome, Acros, Provia...",
    ),
    (
        "iso",
        "ISO",
        [
            ("between", "is between"),
            ("lte", "is at most (<=)"),
            ("gte", "is at least (>=)"),
            ("eq", "is exactly (=)"),
        ],
        "text",
        "e.g. 400 or 400-1600",
    ),
    (
        "focal_length",
        "Focal Length (35mm eq.)",
        [
            ("between", "is between"),
            ("lte", "is at most (<=)"),
            ("gte", "is at least (>=)"),
            ("eq", "is exactly (=)"),
        ],
        "text",
        "e.g. 35 or 24-70",
    ),
    (
        "aperture",
        "Aperture (f/)",
        [
            ("between", "is between"),
            ("lte", "is wider than or equal (<=)"),
            ("gte", "is narrower than or equal (>=)"),
            ("eq", "is exactly (=)"),
        ],
        "text",
        "e.g. 2.8 or 2.8-8",
    ),
    (
        "rating",
        "Rating",
        [
            ("eq", "equals"),
            ("gte", "at least (>=)"),
            ("lte", "at most (<=)"),
            ("neq", "does not equal"),
        ],
        "choices",
        [
            (0, "Unrated (0)"),
            (1, "1 Star"),
            (2, "2 Stars"),
            (3, "3 Stars"),
            (4, "4 Stars"),
            (5, "5 Stars"),
        ],
    ),
    (
        "flag",
        "Flag",
        [
            ("is_flagged", "is picked / flagged"),
            ("is_rejected", "is rejected"),
            ("is_unflagged", "is unflagged"),
        ],
        "unary",
        "",
    ),
    (
        "favourite",
        "Favourite (♥)",
        [
            ("is_favourite", "is favourite"),
            ("is_not_favourite", "is not favourite"),
        ],
        "unary",
        "",
    ),
    (
        "rejected",
        "Rejected",
        [
            ("is_rejected", "is rejected"),
            ("is_not_rejected", "is not rejected"),
        ],
        "unary",
        "",
    ),
    (
        "media_type",
        "Media type",
        [
            ("is", "is"),
            ("is_not", "is not"),
        ],
        "choices",
        [
            ("photo", "Photo"),
            ("video", "Video"),
            ("raw", "RAW Photo"),
            ("hdr", "HDR Photo"),
            ("docs_screenshots", "All Docs & Screenshots"),
            ("documents", "Documents & Receipts"),
            ("screenshots", "Screenshots"),
        ],
    ),
    (
        "screenshot_doc",
        "Screenshot / Document",
        [
            ("is", "is"),
            ("is_not", "is not"),
        ],
        "choices",
        [
            ("any", "Any Document or Screenshot"),
            ("document", "Documents & Receipts"),
            ("screenshot", "Screenshots"),
        ],
    ),
    (
        "file_ext",
        "File type",
        [
            ("is", "is"),
            ("is_not", "is not"),
        ],
        "autocomplete",
        "e.g. jpg, heic, jxl, mp4, raw",
    ),
    (
        "orientation",
        "Orientation",
        [
            ("is", "is"),
            ("is_not", "is not"),
        ],
        "choices",
        [
            ("landscape", "Landscape"),
            ("portrait", "Portrait"),
            ("square", "Square"),
        ],
    ),
    (
        "file_size_mb",
        "File size (MB)",
        [
            ("gte", "at least (>= MB)"),
            ("lte", "at most (<= MB)"),
            ("between", "between (min-max MB)"),
        ],
        "text",
        "e.g. 10 or 5-25",
    ),
    (
        "megapixels",
        "Megapixels",
        [
            ("gte", "at least (>= MP)"),
            ("lte", "at most (<= MP)"),
            ("between", "between (min-max MP)"),
        ],
        "text",
        "e.g. 20 or 12-45",
    ),
    (
        "folder",
        "Folder",
        [
            ("in_folder", "is in folder (recursive)"),
            ("not_in_folder", "is not in folder"),
        ],
        "autocomplete",
        "Folder name or path...",
    ),
    (
        "caption_filename",
        "Caption / Filename",
        [
            ("contains", "contains"),
            ("not_contains", "does not contain"),
            ("is_empty", "is empty"),
            ("is_not_empty", "is not empty"),
        ],
        "text",
        "Search text...",
    ),
    (
        "ocr_text",
        "OCR Text (Text in Photo)",
        [
            ("contains", "contains"),
            ("not_contains", "does not contain"),
            ("is_empty", "is empty"),
            ("is_not_empty", "is not empty"),
        ],
        "text",
        "Text inside photo (e.g. Claygate Station)...",
    ),
    (
        "semantic_subject",
        "Subject / Semantic Search (AI)",
        [
            ("matches", "matches"),
            ("not_matches", "does not match"),
        ],
        "autocomplete",
        "Subject (e.g. Night, Beach & Coast) or phrase...",
    ),
]

_FIELD_SPEC_MAP: dict[str, tuple[str, str, list[tuple[str, str]], str, Any]] = {
    spec[0]: spec for spec in SMART_FIELD_SPECS
}

_FIELD_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("People & Organization", ("people", "face_count", "tag", "album", "folder")),
    ("Dates & Places", ("date_taken", "date_added", "date_modified", "year", "month", "time_of_day", "on_this_day", "place")),
    ("Ratings & Culling", ("rating", "flag", "favourite", "rejected")),
    ("Camera & EXIF", ("camera", "camera_make", "lens_model", "film_mode", "iso", "focal_length", "aperture")),
    ("File & Format", ("media_type", "screenshot_doc", "file_ext", "orientation", "file_size_mb", "megapixels")),
    ("AI & Text", ("caption_filename", "ocr_text", "semantic_subject")),
]

_FIELD_ALIASES: dict[str, str] = {
    "person": "people",
    "tags": "tag",
    "descriptive_tag": "tag",
    "albums": "album",
    "geotag": "place",
    "location": "place",
    "time_taken": "time_of_day",
    "date": "date_taken",
    "added_at": "date_added",
    "mtime": "date_modified",
    "modified": "date_modified",
    "flagged": "flag",
    "ext": "file_ext",
    "file_type": "file_ext",
    "file_size": "file_size_mb",
    "size_mb": "file_size_mb",
    "caption": "caption_filename",
    "filename": "caption_filename",
    "camera_manufacturer": "camera_make",
    "make": "camera_make",
    "detected_faces": "face_count",
}


_EXIF_RANGE_PRESETS: dict[str, dict[str, Any]] = {
    "iso": {
        "stops": [50, 100, 200, 400, 800, 1600, 3200, 6400, 12800, 25600],
        "prefix": "ISO ",
        "suffix": "",
        "default_pair": (1, 5),  # 100 - 1600
    },
    "aperture": {
        "stops": [1.2, 1.4, 1.8, 2.0, 2.8, 4.0, 5.6, 8.0, 11.0, 16.0, 22.0],
        "prefix": "f/",
        "suffix": "",
        "default_pair": (2, 6),  # f/1.8 - f/5.6
    },
    "focal_length": {
        "stops": [10, 14, 18, 24, 28, 35, 50, 70, 85, 105, 135, 200, 300, 400, 600],
        "prefix": "",
        "suffix": "mm",
        "default_pair": (3, 8),  # 24mm - 85mm
    },
}


class _DualHandleTrack(QWidget):
    """Painted dual-thumb stepped track for EXIF range selection."""

    indices_changed = Signal(int, int)

    def __init__(self, count: int, low_idx: int, high_idx: int, is_dark: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = max(2, int(count))
        self._low = max(0, min(self._count - 1, int(low_idx)))
        self._high = max(self._low, min(self._count - 1, int(high_idx)))
        self._is_dark = bool(is_dark)
        self._dragging: str | None = None
        self.setMinimumSize(130, 26)
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _track_span(self) -> tuple[float, float]:
        pad = 9.0
        return pad, max(pad + 1.0, float(self.width()) - pad)

    def _idx_to_x(self, idx: int) -> float:
        x0, x1 = self._track_span()
        return x0 + (float(idx) / float(self._count - 1)) * (x1 - x0)

    def _x_to_idx(self, x: float) -> int:
        x0, x1 = self._track_span()
        frac = max(0.0, min(1.0, (x - x0) / max(1.0, x1 - x0)))
        return int(round(frac * (self._count - 1)))

    def set_indices(self, low_idx: int, high_idx: int) -> None:
        lo = max(0, min(self._count - 1, int(low_idx)))
        hi = max(lo, min(self._count - 1, int(high_idx)))
        if lo != self._low or hi != self._high:
            self._low, self._high = lo, hi
            self.update()
            self.indices_changed.emit(self._low, self._high)

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        x0, x1 = self._track_span()
        cy = self.height() * 0.5
        xl = self._idx_to_x(self._low)
        xh = self._idx_to_x(self._high)

        # Base track
        track_bg = QColor("#334155") if self._is_dark else QColor("#CBD5E1")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_bg)
        p.drawRoundedRect(QRectF(x0, cy - 2.0, x1 - x0, 4.0), 2.0, 2.0)

        # Active range highlight
        p.setBrush(QColor("#2563EB"))
        p.drawRoundedRect(QRectF(xl, cy - 2.5, max(2.0, xh - xl), 5.0), 2.5, 2.5)

        # Thumbs
        thumb_fill = QColor("#F8FAFC") if self._is_dark else QColor("#FFFFFF")
        thumb_border = QColor("#3B82F6") if self._is_dark else QColor("#1D4ED8")
        p.setPen(QPen(thumb_border, 1.8))
        p.setBrush(thumb_fill)
        for tx in (xl, xh):
            p.drawEllipse(QRectF(tx - 6.0, cy - 6.0, 12.0, 12.0))
        p.end()

    def mousePressEvent(self, event: Any) -> None:
        x = float(event.position().x())
        xl = self._idx_to_x(self._low)
        xh = self._idx_to_x(self._high)
        if abs(x - xl) <= abs(x - xh):
            self._dragging = "low"
        else:
            self._dragging = "high"
        self._apply_drag_x(x)
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._dragging:
            self._apply_drag_x(float(event.position().x()))
            event.accept()

    def mouseReleaseEvent(self, event: Any) -> None:
        self._dragging = None
        event.accept()

    def _apply_drag_x(self, x: float) -> None:
        idx = self._x_to_idx(x)
        if self._dragging == "low":
            self.set_indices(min(idx, self._high), self._high)
        elif self._dragging == "high":
            self.set_indices(self._low, max(idx, self._low))


class SteppedRangeSlider(QWidget):
    """Dual-handle photographer-stop range slider for ISO, Aperture, and Focal Length Smart Album rules."""

    range_changed = Signal(str)

    def __init__(self, field_key: str, is_dark: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        preset = _EXIF_RANGE_PRESETS.get(field_key, _EXIF_RANGE_PRESETS["iso"])
        self._stops: list[float] = list(preset["stops"])
        self._prefix: str = str(preset["prefix"])
        self._suffix: str = str(preset["suffix"])
        lo_def, hi_def = preset["default_pair"]

        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(8)

        self.track = _DualHandleTrack(len(self._stops), lo_def, hi_def, is_dark=is_dark, parent=self)
        self.track.indices_changed.connect(self._on_indices_changed)
        lay.addWidget(self.track, 1)

        self.lbl_readout = QLabel(self)
        self.lbl_readout.setMinimumWidth(114)
        self.lbl_readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tok = get_theme_tokens(is_dark=is_dark)
        self.lbl_readout.setStyleSheet(
            f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600; background: transparent;"
        )
        lay.addWidget(self.lbl_readout)
        self._refresh_readout()

    def _fmt_stop(self, val: float) -> str:
        return f"{int(val)}" if float(val).is_integer() else f"{val:g}"

    def _refresh_readout(self) -> None:
        lo_i, hi_i = self.track._low, self.track._high
        lo_v, hi_v = self._stops[lo_i], self._stops[hi_i]
        at_min = lo_i == 0
        at_max = hi_i == len(self._stops) - 1
        lo_s = f"{'≤' if at_min else ''}{self._prefix}{self._fmt_stop(lo_v)}{self._suffix}"
        hi_s = f"{self._prefix}{self._fmt_stop(hi_v)}{self._suffix}{'+' if at_max else ''}"
        if lo_i == hi_i:
            txt = lo_s if at_min else (hi_s if at_max else f"{self._prefix}{self._fmt_stop(lo_v)}{self._suffix}")
        else:
            txt = f"{lo_s} – {hi_s}"
        self.lbl_readout.setText(txt)

    def _on_indices_changed(self, _lo: int, _hi: int) -> None:
        self._refresh_readout()
        self.range_changed.emit(self.range_text())

    def range_text(self) -> str:
        lo_i, hi_i = self.track._low, self.track._high
        prefix = "<=" if lo_i == 0 else ""
        suffix = "+" if hi_i == len(self._stops) - 1 else ""
        return f"{prefix}{self._fmt_stop(self._stops[lo_i])}-{self._fmt_stop(self._stops[hi_i])}{suffix}"

    def set_range_from_value(self, raw_val: Any) -> None:
        if raw_val is None:
            return
        s = str(raw_val).strip().removeprefix("<=").rstrip("+").strip()
        parts = s.split("..") if ".." in s else (s.split("-") if "-" in s else [])
        if len(parts) < 2:
            return
        try:
            lo_f = float(parts[0].strip())
            hi_f = float(parts[1].strip())
        except ValueError:
            return
        lo_idx = min(range(len(self._stops)), key=lambda i: abs(self._stops[i] - lo_f))
        hi_idx = min(range(len(self._stops)), key=lambda i: abs(self._stops[i] - hi_f))
        if lo_idx > hi_idx:
            lo_idx, hi_idx = hi_idx, lo_idx
        self.track.blockSignals(True)
        self.track._low = lo_idx
        self.track._high = hi_idx
        self.track.blockSignals(False)
        self.track.update()
        self._refresh_readout()


def _populate_categorized_field_combo(combo: QComboBox, tok: ThemeTokens) -> None:
    """Populate *combo* with categorized SMART_FIELD_SPECS and non-selectable headers."""
    model = combo.model()
    header_font = QFont(combo.font())
    header_font.setBold(True)
    header_font.setPointSizeF(max(7.5, header_font.pointSizeF() - 1.0))
    header_color = QColor(tok.text_secondary)

    placed: set[str] = set()
    for cat_label, keys in _FIELD_CATEGORIES:
        cat_specs = [_FIELD_SPEC_MAP[k] for k in keys if k in _FIELD_SPEC_MAP]
        if not cat_specs:
            continue
        combo.addItem(cat_label, None)
        h_idx = combo.count() - 1
        if isinstance(model, QStandardItemModel):
            item = model.item(h_idx)
            if item is not None:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setFont(header_font)
                item.setForeground(header_color)
        for fkey, flabel, _, _, _ in cat_specs:
            combo.addItem(flabel, fkey)
            placed.add(fkey)

    for fkey, flabel, _, _, _ in SMART_FIELD_SPECS:
        if fkey not in placed:
            combo.addItem(flabel, fkey)


class _RuleConnectorWidget(QWidget):
    """Centered hairline + muted AND/OR pill rendered between consecutive rule rows."""

    def __init__(self, mode: str = "all", tok: ThemeTokens | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        t = tok or get_theme_tokens()
        self.setFixedHeight(18)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(8)

        line_l = QFrame(self)
        line_l.setFrameShape(QFrame.Shape.HLine)
        line_l.setStyleSheet(f"background: {t.border_subtle}; max-height: 1px; border: none;")
        lay.addWidget(line_l, 1)

        self.pill = QLabel(self)
        self.pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pill.setStyleSheet(
            f"color: {t.text_secondary}; background: {t.bg_elevated}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 7px; "
            f"padding: 0px 8px; font-size: 7.5pt; font-weight: 700; letter-spacing: 0.5px;"
        )
        lay.addWidget(self.pill)

        line_r = QFrame(self)
        line_r.setFrameShape(QFrame.Shape.HLine)
        line_r.setStyleSheet(f"background: {t.border_subtle}; max-height: 1px; border: none;")
        lay.addWidget(line_r, 1)

        self.set_mode(mode)

    def set_mode(self, mode: str) -> None:
        self.pill.setText("OR" if str(mode).strip().lower() == "any" else "AND")


class SmartRuleRowWidget(QWidget):
    """Single dynamic boolean condition row inside :class:`SmartAlbumDialog`."""

    changed = Signal()
    remove_requested = Signal(object)

    def __init__(
        self,
        suggestions: dict[str, list[str]],
        initial_rule: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._suggestions = suggestions
        self._building = False

        self._is_dark = bool(
            getattr(parent, "_is_dark", False)
            or (self.palette().window().color().lightness() < 128)
        )
        tok = getattr(parent, "_tok", None) or get_theme_tokens(is_dark=self._is_dark)
        self._tok = tok

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6)

        self.field_combo = QComboBox(self)
        self.field_combo.setMinimumWidth(150)
        _populate_categorized_field_combo(self.field_combo, tok)
        first_idx = self.field_combo.findData("people")
        if first_idx >= 0:
            self.field_combo.setCurrentIndex(first_idx)
        layout.addWidget(self.field_combo)

        self.op_combo = QComboBox(self)
        self.op_combo.setMinimumWidth(150)
        layout.addWidget(self.op_combo)

        self._value_container = QWidget(self)
        self._value_layout = QHBoxLayout(self._value_container)
        self._value_layout.setContentsMargins(0, 0, 0, 0)
        self._value_layout.setSpacing(0)
        layout.addWidget(self._value_container, 1)

        self._value_widget: QWidget | None = None

        self.remove_btn = QPushButton("✕", self)
        self.remove_btn.setFixedSize(26, 26)
        self.remove_btn.setToolTip("Remove condition")
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hover_bg = "#451A1A" if tok.is_dark else "#FEE2E2"
        hover_fg = "#FCA5A5" if tok.is_dark else "#B91C1C"
        dis_fg = "#475569" if tok.is_dark else "#CBD5E1"
        self.remove_btn.setStyleSheet(
            f"QPushButton {{ font-weight: 600; font-size: 10pt; color: {tok.text_secondary}; "
            f"border: 1px solid transparent; border-radius: 4px; background: transparent; padding: 0px; }} "
            f"QPushButton:hover {{ background: {hover_bg}; border-color: #EF4444; color: {hover_fg}; }} "
            f"QPushButton:disabled {{ color: {dis_fg}; border-color: transparent; background: transparent; }}"
        )
        layout.addWidget(self.remove_btn)

        self.field_combo.currentIndexChanged.connect(self._on_field_changed)
        self.op_combo.currentIndexChanged.connect(self._on_op_changed)
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self))

        if initial_rule:
            self.set_rule(initial_rule)
        else:
            self._rebuild_operators_and_editor()

    def _clear_value_widget(self) -> None:
        while self._value_layout.count():
            item = self._value_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._value_widget = None

    def _current_field_key(self) -> str:
        return str(self.field_combo.currentData() or "people")

    def _current_op_key(self) -> str:
        return str(self.op_combo.currentData() or "")

    def _on_field_changed(self) -> None:
        if self._building:
            return
        self._rebuild_operators_and_editor()
        self.changed.emit()

    def _on_op_changed(self) -> None:
        if self._building:
            return
        fkey = self._current_field_key()
        op = self._current_op_key()
        raw = self._read_raw_value()
        if fkey in {"focal_length", "iso", "aperture", "face_count", "year", "file_size_mb", "megapixels"} and op != "between":
            if isinstance(raw, (list, tuple)) and len(raw) >= 2:
                raw = str(raw[1] if op == "lte" else raw[0])
            elif isinstance(raw, str):
                s = raw.strip().removeprefix("<=").rstrip("+").strip()
                m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:-|to|\.\.|,)\s*(-?\d+(?:\.\d+)?)\s*$", s, re.I)
                if m:
                    raw = m.group(2) if op == "lte" else m.group(1)
        self._rebuild_value_editor(preserve_value=raw)
        self.changed.emit()

    def _rebuild_operators_and_editor(
        self, op_key: str | None = None, value: Any = None
    ) -> None:
        fkey = self._current_field_key()
        spec = _FIELD_SPEC_MAP.get(fkey, SMART_FIELD_SPECS[0])
        _, _, ops, _, _ = spec

        self._building = True
        try:
            self.op_combo.clear()
            for ok, olabel in ops:
                self.op_combo.addItem(olabel, ok)
            if op_key:
                idx = self.op_combo.findData(op_key)
                if idx >= 0:
                    self.op_combo.setCurrentIndex(idx)
            self._rebuild_value_editor(preserve_value=value)
        finally:
            self._building = False

    def _rebuild_value_editor(self, preserve_value: Any = None) -> None:
        fkey = self._current_field_key()
        op = self._current_op_key()
        spec = _FIELD_SPEC_MAP.get(fkey, SMART_FIELD_SPECS[0])
        _, _, _, kind, extra = spec

        self._clear_value_widget()

        if kind == "unary" or op in _UNARY_OPS:
            lbl = QLabel("(no value needed)", self._value_container)
            tok = get_theme_tokens(is_dark=self._is_dark)
            lbl.setStyleSheet(
                f"color: {tok.text_secondary}; background: transparent; font-style: italic; padding-left: 4px;"
            )
            self._value_layout.addWidget(lbl)
            self._value_widget = lbl
            return

        if kind == "date":
            def _parse_qdate(raw_v: Any, fallback: QDate) -> QDate:
                if raw_v is None:
                    return fallback
                s = str(raw_v).strip()
                if re.fullmatch(r"\d{4}", s):
                    return QDate(int(s), 1, 1)
                qd = QDate.fromString(s, "yyyy-MM-dd")
                return qd if qd.isValid() else fallback

            if op == "in_relative":
                combo = QComboBox(self._value_container)
                for pkey, plabel in _RELATIVE_DATE_CHOICES:
                    combo.addItem(plabel, pkey)
                pv = str(preserve_value or "").strip().lower()
                idx = combo.findData(pv if pv in _RELATIVE_DATE_KEYS else "last_30_days")
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                combo.currentIndexChanged.connect(self.changed)
                self._value_layout.addWidget(combo)
                self._value_widget = combo
                return

            if op == "between":
                today_qd = QDate.currentDate()
                d1_def, d2_def = today_qd.addDays(-30), today_qd
                if isinstance(preserve_value, (list, tuple)) and len(preserve_value) >= 2:
                    d1_def = _parse_qdate(preserve_value[0], d1_def)
                    d2_def = _parse_qdate(preserve_value[1], d2_def)
                elif preserve_value is not None:
                    parts = [p.strip() for p in re.split(r"\s*(?:to|\.\.|,)\s*", str(preserve_value)) if p.strip()]
                    if len(parts) >= 2:
                        d1_def = _parse_qdate(parts[0], d1_def)
                        d2_def = _parse_qdate(parts[1], d2_def)

                box = QWidget(self._value_container)
                bl = QHBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(6)
                de1 = QDateEdit(d1_def, box)
                de1.setCalendarPopup(True)
                de1.setDisplayFormat("yyyy-MM-dd")
                de2 = QDateEdit(d2_def, box)
                de2.setCalendarPopup(True)
                de2.setDisplayFormat("yyyy-MM-dd")
                sep = QLabel("–", box)
                sep.setStyleSheet(f"color: {self._tok.text_secondary}; background: transparent;")
                bl.addWidget(de1, 1)
                bl.addWidget(sep)
                bl.addWidget(de2, 1)
                de1.dateChanged.connect(lambda _d: self.changed.emit())
                de2.dateChanged.connect(lambda _d: self.changed.emit())
                box._date_range_pair = (de1, de2)  # type: ignore[attr-defined]
                self._value_layout.addWidget(box)
                self._value_widget = box
                return

            qd_val = _parse_qdate(preserve_value, QDate.currentDate())
            de = QDateEdit(qd_val, self._value_container)
            de.setCalendarPopup(True)
            de.setDisplayFormat("yyyy-MM-dd")
            de.dateChanged.connect(lambda _d: self.changed.emit())
            self._value_layout.addWidget(de)
            self._value_widget = de
            return

        if kind == "time_of_day":
            if op == "between_hours":
                edit = QLineEdit(self._value_container)
                edit.setPlaceholderText("Hours e.g. 17-20")
                if preserve_value is not None and "-" in str(preserve_value):
                    edit.setText(str(preserve_value))
                edit.textChanged.connect(self.changed)
                self._value_layout.addWidget(edit)
                self._value_widget = edit
                return
            combo = QComboBox(self._value_container)
            for vkey, vlabel in extra:
                combo.addItem(vlabel, vkey)
            if preserve_value is not None:
                idx = combo.findData(str(preserve_value).lower())
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            combo.currentIndexChanged.connect(self.changed)
            self._value_layout.addWidget(combo)
            self._value_widget = combo
            return

        if kind == "choices":
            combo = QComboBox(self._value_container)
            for vkey, vlabel in extra:
                combo.addItem(vlabel, vkey)
            if preserve_value is not None:
                pv = str(preserve_value).lower()
                if fkey == "screenshot_doc" and pv in ("", "true", "1", "yes"):
                    pv = "any"
                for i in range(combo.count()):
                    if str(combo.itemData(i)).lower() == pv:
                        combo.setCurrentIndex(i)
                        break
            combo.currentIndexChanged.connect(self.changed)
            self._value_layout.addWidget(combo)
            self._value_widget = combo
            return

        if kind == "autocomplete":
            combo = QComboBox(self._value_container)
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            items = self._suggestions.get(fkey, [])
            combo.addItems(items)
            combo.setCurrentText("" if preserve_value is None else str(preserve_value))
            le = combo.lineEdit()
            if le is not None:
                le.setPlaceholderText(str(extra))
                comp = QCompleter(items, combo)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                le.setCompleter(comp)
            combo.currentTextChanged.connect(self.changed)
            self._value_layout.addWidget(combo)
            self._value_widget = combo
            return

        if fkey in _EXIF_RANGE_PRESETS and op == "between":
            slider = SteppedRangeSlider(fkey, is_dark=self._is_dark, parent=self._value_container)
            if preserve_value is not None:
                slider.set_range_from_value(preserve_value)
            slider.range_changed.connect(lambda _txt: self.changed.emit())
            self._value_layout.addWidget(slider)
            self._value_widget = slider
            return

        edit = QLineEdit(self._value_container)
        edit.setPlaceholderText(str(extra))
        if preserve_value is not None:
            if isinstance(preserve_value, (list, tuple)) and len(preserve_value) >= 2:
                edit.setText(f"{preserve_value[0]}..{preserve_value[1]}")
            else:
                edit.setText(str(preserve_value))
        edit.textChanged.connect(self.changed)
        self._value_layout.addWidget(edit)
        self._value_widget = edit

    def _read_raw_value(self) -> Any:
        w = self._value_widget
        if isinstance(w, SteppedRangeSlider):
            return w.range_text()
        if isinstance(w, QDateEdit):
            return w.date().toString("yyyy-MM-dd")
        pair = getattr(w, "_date_range_pair", None)
        if pair is not None:
            return f"{pair[0].date().toString('yyyy-MM-dd')}..{pair[1].date().toString('yyyy-MM-dd')}"
        if isinstance(w, QComboBox):
            if w.isEditable():
                return w.currentText().strip()
            return w.currentData()
        if isinstance(w, QLineEdit):
            return w.text().strip()
        return ""

    def set_rule(self, rule: dict[str, Any]) -> None:
        """Populate row widgets from a serialized rule dict."""
        raw_field = str(rule.get("field") or "people").strip().lower()
        fkey = _FIELD_ALIASES.get(raw_field, raw_field)
        self._building = True
        try:
            idx = self.field_combo.findData(fkey)
            if idx >= 0:
                self.field_combo.setCurrentIndex(idx)
        finally:
            self._building = False
        self._rebuild_operators_and_editor(
            op_key=str(rule.get("op") or "").strip().lower(),
            value=rule.get("value"),
        )

    def get_rule(self) -> dict[str, Any]:
        """Return ``{'field': ..., 'op': ..., 'value': ...}`` for the compiler."""
        fkey = self._current_field_key()
        op = self._current_op_key()
        val: Any = "" if op in _UNARY_OPS or fkey == "on_this_day" else self._read_raw_value()
        if fkey == "rating" and isinstance(val, str) and val.isdigit():
            val = int(val)
        return {"field": fkey, "op": op, "value": val}

    def validate_rule(self) -> tuple[bool, str]:
        """Return (is_valid, error_message) for this condition row."""
        from src.db.repository import _compile_single_smart_rule

        fkey = self._current_field_key()
        op = self._current_op_key()
        label = str(_FIELD_SPEC_MAP.get(fkey, (fkey, fkey))[1])
        if op in _UNARY_OPS or fkey == "on_this_day":
            return True, ""

        raw = self._read_raw_value()
        val_str = "" if raw is None else str(raw).strip()
        if not val_str:
            return False, f"'{label}' cannot be blank."

        if _compile_single_smart_rule(self.get_rule()) is None:
            return False, f"'{label}' has an invalid value ('{val_str}')."
        return True, ""

    def set_invalid_highlight(self, invalid: bool, message: str = "") -> None:
        w = self._value_widget
        if w is not None:
            w.setStyleSheet("border: 1.5px solid #DC2626;" if invalid else "")
            w.setToolTip(message if invalid else "")

    def focus_value_input(self) -> None:
        w = self._value_widget
        if w is not None:
            w.setFocus()


class SmartAlbumDialog(QDialog):
    """Interactive Boolean Smart Album rule builder with live match preview."""

    def __init__(
        self,
        catalog_repo: CatalogRepository,
        initial_name: str = "",
        initial_rules: dict[str, Any] | None = None,
        title: str = "New Smart Album",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo = catalog_repo
        self.setWindowTitle(title)
        self.setMinimumSize(680, 400)
        self.resize(720, 460)

        theme_name = getattr(parent, "current_theme", None)
        if not theme_name:
            try:
                v = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/theme", None)
                theme_name = str(v) if v else None
            except Exception:
                theme_name = None
        is_dark_hint = False if theme_name else bool(self.palette().window().color().lightness() < 128)
        tok = get_theme_tokens(theme_name, is_dark=is_dark_hint)
        self._tok = tok
        self._is_dark = tok.is_dark

        self._suggestions = self._load_suggestions()
        self._rows: list[SmartRuleRowWidget] = []
        self._connectors: list[_RuleConnectorWidget] = []

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self._update_live_preview)

        self._apply_dialog_theme(tok)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # 1. Name Row
        name_row = QHBoxLayout()
        name_row.setSpacing(10)
        lbl_name = QLabel("NAME", self)
        lbl_name.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 7.5pt; font-weight: 700; letter-spacing: 0.8px; background: transparent;"
        )
        name_row.addWidget(lbl_name)
        self.name_edit = QLineEdit(self)
        self.name_edit.setObjectName("SmartAlbumNameEdit")
        self.name_edit.setPlaceholderText("e.g. Evening Photos in England")
        self.name_edit.setText(initial_name)
        name_row.addWidget(self.name_edit, 1)
        root.addLayout(name_row)

        # 2. Display Defaults Card (Sort by, Order, Group by)
        defaults_card = QFrame(self)
        defaults_card.setObjectName("SmartAlbumDefaultsCard")
        def_lay = QHBoxLayout(defaults_card)
        def_lay.setContentsMargins(12, 8, 12, 8)
        def_lay.setSpacing(12)

        def _make_default_col(col_label: str) -> tuple[QVBoxLayout, QComboBox]:
            col = QVBoxLayout()
            col.setSpacing(3)
            lbl = QLabel(col_label, defaults_card)
            lbl.setStyleSheet(
                f"color: {tok.text_secondary}; font-size: 7.5pt; font-weight: 700; letter-spacing: 0.6px; background: transparent;"
            )
            cb = QComboBox(defaults_card)
            col.addWidget(lbl)
            col.addWidget(cb)
            return col, cb

        c_sort, self.sort_by_combo = _make_default_col("SORT BY")
        for label, val in (
            ("Default (keep current)", None),
            ("Date taken", "date"),
            ("Name", "name"),
            ("Rating", "rating"),
            ("File size", "size"),
            ("Media type", "media_type"),
        ):
            self.sort_by_combo.addItem(label, val)

        c_order, self.sort_order_combo = _make_default_col("ORDER")
        for label, val in (
            ("Default", None),
            ("Descending", "desc"),
            ("Ascending", "asc"),
        ):
            self.sort_order_combo.addItem(label, val)

        c_group, self.group_by_combo = _make_default_col("GROUP BY")
        for label, val in (
            ("Default (keep current)", None),
            ("Auto", "auto"),
            ("Events / Trips", "trips"),
            ("Month taken", "month"),
            ("Year taken", "year"),
            ("Date taken", "date"),
            ("Rating", "rating"),
            ("Folder", "folder"),
            ("None (flat)", "none"),
        ):
            self.group_by_combo.addItem(label, val)

        def_lay.addLayout(c_sort, 1)
        def_lay.addLayout(c_order, 1)
        def_lay.addLayout(c_group, 1)
        root.addWidget(defaults_card)

        # 3. Rules (MATCH) Container Card
        rules_card = QFrame(self)
        rules_card.setObjectName("SmartAlbumRulesCard")
        rules_lay = QVBoxLayout(rules_card)
        rules_lay.setContentsMargins(10, 10, 10, 8)
        rules_lay.setSpacing(6)

        # Header bar: MATCH + Segmented All/Any toggle
        match_hdr = QHBoxLayout()
        match_hdr.setContentsMargins(2, 0, 2, 2)
        lbl_match = QLabel("MATCH", rules_card)
        lbl_match.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 7.5pt; font-weight: 700; letter-spacing: 0.8px; background: transparent;"
        )
        match_hdr.addWidget(lbl_match)
        match_hdr.addStretch(1)

        seg_wrap = QFrame(rules_card)
        seg_wrap.setObjectName("SmartAlbumMatchSegment")
        seg_lay = QHBoxLayout(seg_wrap)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)

        self.match_all_btn = QPushButton("All rules (AND)", seg_wrap)
        self.match_any_btn = QPushButton("Any rule (OR)", seg_wrap)
        for btn in (self.match_all_btn, self.match_any_btn):
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setObjectName("SmartAlbumSegBtn")
            seg_lay.addWidget(btn)
        self.match_all_btn.setChecked(True)

        self._match_btn_group = QButtonGroup(self)
        self._match_btn_group.setExclusive(True)
        self._match_btn_group.addButton(self.match_all_btn)
        self._match_btn_group.addButton(self.match_any_btn)
        match_hdr.addWidget(seg_wrap)
        rules_lay.addLayout(match_hdr)

        # Hidden compatibility combo kept in sync with segmented toggle
        self.match_mode_combo = QComboBox(self)
        self.match_mode_combo.addItem("Match ALL of the following rules (AND)", "all")
        self.match_mode_combo.addItem("Match ANY of the following rules (OR)", "any")
        self.match_mode_combo.setVisible(False)

        # Scrollable dynamic condition rows
        self._scroll = QScrollArea(rules_card)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setObjectName("SmartAlbumRulesScroll")
        self._rows_host = QWidget(self._scroll)
        self._rows_host.setObjectName("SmartAlbumRowsHost")
        self._rows_host._is_dark = self._is_dark  # type: ignore[attr-defined]
        self._rows_host._tok = tok  # type: ignore[attr-defined]
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(2, 2, 2, 2)
        self._rows_layout.setSpacing(2)
        self._rows_layout.addStretch(1)
        self._scroll.setWidget(self._rows_host)
        rules_lay.addWidget(self._scroll, 1)

        # Bottom bar inside rules card: [+ Add rule] + muted rule counter
        card_foot = QHBoxLayout()
        card_foot.setContentsMargins(2, 2, 2, 0)
        self.add_condition_btn = QPushButton("+ Add rule", rules_card)
        self.add_condition_btn.setObjectName("SmartAlbumAddRuleBtn")
        self.add_condition_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        card_foot.addWidget(self.add_condition_btn)
        card_foot.addStretch(1)
        self.rule_count_label = QLabel("1 rule", rules_card)
        self.rule_count_label.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;"
        )
        card_foot.addWidget(self.rule_count_label)
        rules_lay.addLayout(card_foot)

        root.addWidget(rules_card, 1)

        # 4. Footer: Live Preview + Cancel / Save
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(2, 2, 2, 0)
        self.live_preview_label = QLabel("Live Preview: 0 matching items", self)
        preview_color = "#60A5FA" if tok.is_dark else "#1D4ED8"
        self.live_preview_label.setStyleSheet(f"font-weight: 600; color: {preview_color}; background: transparent;")
        footer_row.addWidget(self.live_preview_label, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Save" if str(initial_name or "").strip() else "Create")
            ok_btn.setProperty("uiRole", "primary")
        footer_row.addWidget(buttons)
        root.addLayout(footer_row)

        self.add_condition_btn.clicked.connect(lambda: self.add_rule_row())
        self.match_all_btn.clicked.connect(lambda: self._set_match_mode("all"))
        self.match_any_btn.clicked.connect(lambda: self._set_match_mode("any"))
        self.match_mode_combo.currentIndexChanged.connect(self._on_match_combo_changed)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        self.set_rules_dict(initial_rules or {"match_mode": "all", "rules": []})

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        apply_windows_dark_titlebar(self, self._tok.is_dark)

    def _apply_dialog_theme(self, tok: ThemeTokens) -> None:
        base_qss = dialog_base_qss(theme_name=tok.name) + scrollbar_qss(theme_name=tok.name) + build_combobox_qss(tok.is_dark)
        custom_qss = (
            f"QLineEdit#SmartAlbumNameEdit {{ padding: 6px 10px; font-size: 9.5pt; }}"
            f"QFrame#SmartAlbumDefaultsCard, QFrame#SmartAlbumRulesCard {{ "
            f"background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
            f"QScrollArea#SmartAlbumRulesScroll, QWidget#SmartAlbumRowsHost, "
            f"QScrollArea#SmartAlbumRulesScroll > QWidget > QWidget {{ background-color: {tok.bg_card}; border: none; }}"
            f"QFrame#SmartAlbumMatchSegment {{ background-color: {tok.bg_surface}; border: 1px solid {tok.border_subtle}; border-radius: 6px; }}"
            f"QPushButton#SmartAlbumSegBtn {{ background: transparent; color: {tok.text_secondary}; border: none; border-radius: 4px; padding: 3px 10px; font-size: 8.5pt; font-weight: 600; }}"
            f"QPushButton#SmartAlbumSegBtn:hover {{ color: {tok.text_primary}; }}"
            f"QPushButton#SmartAlbumSegBtn:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; }}"
            f"QPushButton#SmartAlbumAddRuleBtn {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; border-radius: 5px; padding: 4px 12px; font-weight: 600; font-size: 8.5pt; }}"
            f"QPushButton#SmartAlbumAddRuleBtn:hover {{ border-color: {tok.accent}; background-color: {tok.bg_hover}; }}"
            f"QDateEdit {{ background-color: {tok.bg_input}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; padding: 3px 6px; }}"
            f"QDateEdit:focus {{ border-color: {tok.accent}; }}"
        )
        self.setStyleSheet(base_qss + custom_qss)

    def _set_match_mode(self, mode: str) -> None:
        norm = "any" if str(mode).strip().lower() == "any" else "all"
        idx = self.match_mode_combo.findData(norm)
        if idx >= 0 and self.match_mode_combo.currentIndex() != idx:
            self.match_mode_combo.blockSignals(True)
            self.match_mode_combo.setCurrentIndex(idx)
            self.match_mode_combo.blockSignals(False)
        self.match_all_btn.setChecked(norm == "all")
        self.match_any_btn.setChecked(norm == "any")
        for conn in self._connectors:
            conn.set_mode(norm)
        self._update_live_preview()

    def _on_match_combo_changed(self) -> None:
        mode = str(self.match_mode_combo.currentData() or "all")
        self._set_match_mode(mode)

    def _schedule_live_preview(self) -> None:
        self._preview_timer.start()

    def _load_suggestions(self) -> dict[str, list[str]]:
        """Populate autocomplete values directly from catalog.db."""
        out: dict[str, list[str]] = {
            "people": [],
            "tag": [],
            "album": [],
            "place": [],
            "camera": [],
            "camera_make": [],
            "lens_model": [],
            "file_ext": [],
            "folder": [],
            "semantic_subject": [],
        }
        try:
            from src.core.semantic_engine import SUBJECT_PRESETS

            out["semantic_subject"] = [lbl for _k, lbl, _p, _t in SUBJECT_PRESETS]
        except Exception:
            pass
        try:
            if hasattr(self._repo, "get_person_names"):
                out["people"] = [str(n).strip() for n in self._repo.get_person_names() if str(n).strip()]
            else:
                people = self._repo.get_people_list()
                out["people"] = [
                    str(p.get("name") or "").strip()
                    for p in people
                    if str(p.get("name") or "").strip()
                ]
        except Exception:
            pass
        try:
            tags = self._repo.get_tag_tree()
            seen_tags: list[str] = []
            for t in tags:
                fp = str(t.get("full_path") or t.get("name") or "").strip()
                if fp and fp not in seen_tags:
                    seen_tags.append(fp)
            out["tag"] = seen_tags
        except Exception:
            pass
        try:
            albums = self._repo.get_albums_with_counts()
            out["album"] = [str(a.get("name") or "").strip() for a in albums if str(a.get("name") or "").strip()]
        except Exception:
            pass
        try:
            out["place"] = self._repo.get_distinct_places(limit=250)
        except Exception:
            pass
        try:
            out["camera"] = self._repo.get_camera_models()
        except Exception:
            pass
        try:
            out["camera_make"] = self._repo.get_camera_makes()
        except Exception:
            pass
        try:
            lenses = self._repo.query_lens_counts()
            out["lens_model"] = [str(lens).strip() for lens, _cnt in lenses if str(lens).strip()]
        except Exception:
            pass
        try:
            if hasattr(self._repo, "get_distinct_film_modes"):
                out["film_mode"] = self._repo.get_distinct_film_modes(limit=200)
        except Exception:
            pass
        try:
            exts = self._repo.get_distinct_extensions()
            if "raw" not in exts:
                exts = list(exts) + ["raw"]
            out["file_ext"] = exts
        except Exception:
            pass
        try:
            folders = self._repo.get_folders()
            seen_f: list[str] = []
            for f in folders:
                name = str(f.get("name") or "").strip()
                if name and name not in seen_f:
                    seen_f.append(name)
            out["folder"] = seen_f
        except Exception:
            pass
        return out

    def set_rules_dict(self, rules_dict: dict[str, Any]) -> None:
        """Reset dialog rule rows, match mode, and display defaults from a rule dictionary."""
        for r in list(self._rows):
            self._remove_row_widget(r, refresh=False)

        mode = str(rules_dict.get("match_mode") or "all").strip().lower()
        norm_mode = "any" if mode == "any" else "all"
        idx = self.match_mode_combo.findData(norm_mode)
        if idx >= 0:
            self.match_mode_combo.blockSignals(True)
            self.match_mode_combo.setCurrentIndex(idx)
            self.match_mode_combo.blockSignals(False)
        self.match_all_btn.setChecked(norm_mode == "all")
        self.match_any_btn.setChecked(norm_mode == "any")

        for combo, key in (
            (self.sort_by_combo, "sort_by"),
            (self.sort_order_combo, "sort_order"),
            (self.group_by_combo, "group_by"),
        ):
            val = rules_dict.get(key)
            c_idx = combo.findData(val if val is not None else None)
            combo.setCurrentIndex(c_idx if c_idx >= 0 else 0)

        rules = rules_dict.get("rules") or []
        if not rules:
            self.add_rule_row({"field": "people", "op": "includes", "value": ""}, refresh=False)
        else:
            for rule in rules:
                if isinstance(rule, dict):
                    self.add_rule_row(rule, refresh=False)
        self._sync_remove_buttons()
        self._update_live_preview()

    def add_rule_row(
        self, initial_rule: dict[str, Any] | None = None, refresh: bool = True
    ) -> SmartRuleRowWidget:
        """Append a new dynamic condition row."""
        mode = str(self.match_mode_combo.currentData() or "all")
        if self._rows:
            conn = _RuleConnectorWidget(mode=mode, tok=self._tok, parent=self._rows_host)
            insert_conn_pos = max(0, self._rows_layout.count() - 1)
            self._rows_layout.insertWidget(insert_conn_pos, conn)
            self._connectors.append(conn)

        row = SmartRuleRowWidget(self._suggestions, initial_rule=initial_rule, parent=self._rows_host)
        row.changed.connect(self._schedule_live_preview)
        row.remove_requested.connect(self._on_remove_row_requested)
        insert_pos = max(0, self._rows_layout.count() - 1)
        self._rows_layout.insertWidget(insert_pos, row)
        self._rows.append(row)
        self._sync_remove_buttons()
        if refresh:
            self._update_live_preview()
        return row

    def _on_remove_row_requested(self, row: SmartRuleRowWidget) -> None:
        if len(self._rows) <= 1:
            return
        self._remove_row_widget(row, refresh=True)

    def _remove_row_widget(self, row: SmartRuleRowWidget, refresh: bool = True) -> None:
        if row in self._rows:
            idx = self._rows.index(row)
            self._rows.remove(row)
            # Remove one adjacent connector so len(_connectors) == max(0, len(_rows) - 1)
            if self._connectors:
                conn_idx = idx if idx < len(self._connectors) else len(self._connectors) - 1
                conn = self._connectors.pop(conn_idx)
                self._rows_layout.removeWidget(conn)
                conn.deleteLater()
        self._rows_layout.removeWidget(row)
        row.deleteLater()
        self._sync_remove_buttons()
        if refresh:
            self._update_live_preview()

    def _sync_remove_buttons(self) -> None:
        n = len(self._rows)
        can_remove = n > 1
        for r in self._rows:
            r.remove_btn.setEnabled(can_remove)
        if hasattr(self, "rule_count_label"):
            self.rule_count_label.setText(f"{n} rule" if n == 1 else f"{n} rules")

    def get_name(self) -> str:
        """Return trimmed Smart Album name."""
        return self.name_edit.text().strip()

    def get_rules_dict(self) -> dict[str, Any]:
        """Serialize current match mode, rule rows, and optional view defaults."""
        mode = str(self.match_mode_combo.currentData() or "all")
        out: dict[str, Any] = {
            "match_mode": mode,
            "rules": [r.get_rule() for r in self._rows],
        }
        sort_by = self.sort_by_combo.currentData()
        sort_order = self.sort_order_combo.currentData()
        group_by = self.group_by_combo.currentData()
        if sort_by is not None:
            out["sort_by"] = str(sort_by)
        if sort_order is not None:
            out["sort_order"] = str(sort_order)
        if group_by is not None:
            out["group_by"] = str(group_by)
        return out

    def _update_live_preview(self) -> int:
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        invalid_count = 0
        for row in self._rows:
            ok, msg = row.validate_rule()
            if not ok:
                invalid_count += 1
            else:
                row.set_invalid_highlight(False)

        try:
            cnt = self._repo.count_smart_album_matches(self.get_rules_dict())
        except Exception:
            cnt = 0
        noun = "item" if cnt == 1 else "items"
        is_dark = bool(getattr(self, "_is_dark", False))
        if invalid_count > 0:
            self.live_preview_label.setText(
                f"Live Preview: {cnt:,} matching {noun} ({invalid_count} incomplete condition{'s' if invalid_count != 1 else ''})"
            )
            col = "#FBBF24" if is_dark else "#B45309"
            self.live_preview_label.setStyleSheet(f"font-weight: 600; color: {col}; background: transparent;")
        else:
            self.live_preview_label.setText(f"Live Preview: {cnt:,} matching {noun}")
            col = "#60A5FA" if is_dark else "#1D4ED8"
            self.live_preview_label.setStyleSheet(f"font-weight: 600; color: {col}; background: transparent;")
        return cnt

    def _on_accept(self) -> None:
        if not self.get_name():
            QMessageBox.warning(
                self,
                "Smart Album Name Required",
                "Please enter a name for this Smart Album.",
            )
            self.name_edit.setFocus()
            return

        first_bad_row: SmartRuleRowWidget | None = None
        errors: list[str] = []
        for idx, row in enumerate(self._rows, start=1):
            ok, msg = row.validate_rule()
            row.set_invalid_highlight(not ok, msg)
            if not ok:
                errors.append(f"Condition {idx}: {msg}")
                if first_bad_row is None:
                    first_bad_row = row

        if errors:
            QMessageBox.warning(
                self,
                "Incomplete Smart Album Condition",
                "Please complete or remove the blank/invalid condition(s) before saving:\n\n"
                + "\n".join(errors),
            )
            if first_bad_row is not None:
                first_bad_row.focus_value_input()
            return
        self.accept()
