"""
Upgraded Change Time Taken dialog with Smart Auto-Fill, Live Before -> After Preview,
and Opt-In Direct File Write (extracted from dialogs.py for v0.36.0).
"""

from __future__ import annotations

import datetime
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QObject, QRunnable, QSettings, QThreadPool, QTime, Qt, Signal
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from src.core.date_repair import compute_batch_date_plan, parse_folder_date_parts
from src.db.repository import _EPOCH_UTC, _epoch_to_datetime_utc
from src.ui.theme_tokens import (
    build_combobox_qss,
    button_qss,
    dialog_base_qss,
    get_theme_tokens,
    resolve_chevron_svg_url,
    scrollbar_qss,
)
from src.ui.win32_frame import apply_windows_dark_titlebar

_MODE_ITEMS: list[tuple[str, str]] = [
    ("Shift all by the same amount", "shift"),
    ("Set exact date and time", "exact"),
    ("Auto-fill from filename", "filename"),
    ("Auto-fill from folder name", "folder"),
    ("Lock in file modified date", "lock_mtime"),
    ("Lock in file created date", "lock_ctime"),
]
_AUTO_FILL_MODES = frozenset({"filename", "folder", "lock_mtime", "lock_ctime"})
_MAX_PREVIEW_ROWS = 500


def _resolve_dialog_is_dark(parent: QWidget | None) -> bool | None:
    if parent is None:
        return None
    val = getattr(parent, "is_dark_theme", None)
    if val is not None:
        return bool(val)
    theme_name = getattr(parent, "current_theme", None)
    if isinstance(theme_name, str) and theme_name:
        return theme_name in ("dark", "dark_modern")
    return None


def _format_delta_human(delta_sec: int, selected_count: int) -> str:
    if delta_sec == 0:
        return "ⓘ  No time adjustment has been made."
    sign = "+" if delta_sec > 0 else "-"
    abs_sec = abs(int(delta_sec))
    days, rem = divmod(abs_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    file_word = "file" if selected_count == 1 else "files"
    if days > 0:
        day_word = "day" if days == 1 else "days"
        return (
            f"ⓘ  Adjustment: {sign}{days} {day_word}, "
            f"{hours:02d}:{minutes:02d}:{seconds:02d} applied to {selected_count} {file_word}."
        )
    return (
        f"ⓘ  Adjustment: {sign}{hours:02d}:{minutes:02d}:{seconds:02d} "
        f"applied to {selected_count} {file_word}."
    )


def _fmt_ts(ts: int | None) -> str:
    if ts is None:
        return "—"
    return _epoch_to_datetime_utc(int(ts)).strftime("%d/%m/%Y %H:%M:%S")


class ChangeTimeTakenDialog(QDialog):
    """
    WLPG-clean 'Change Time Taken' dialog with:
    - Single Mode combo box (Shift, Set exact, Auto-fill from filename/folder, Lock mtime/ctime)
    - Dynamic mode-dependent controls (+/-1 hr, +1s increment, one-click folder date fill)
    - Collapsible Before -> After preview table (auto-expands for auto-fill modes)
    - Opt-in direct file write & optional filesystem mtime update
    """

    def __init__(
        self,
        lead_filename: str,
        lead_date_taken: int,
        selected_count: int = 1,
        parent: QWidget | None = None,
        *,
        lead_has_date_taken: bool = True,
        folder_name: str = "",
        preview_items: Sequence[dict[str, Any]] | None = None,
        write_back_paused: bool = True,
        format_summary: dict[str, int] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change Time Taken")
        self.setFixedWidth(560)

        self.lead_filename = lead_filename
        self.lead_date_taken = int(lead_date_taken)
        self.selected_count = max(1, int(selected_count))
        self.lead_has_date_taken = bool(lead_has_date_taken)
        self.folder_name = str(folder_name or "")
        self._write_back_paused = bool(write_back_paused)

        if preview_items:
            self._preview_items: list[dict[str, Any]] = [dict(it) for it in preview_items]
        else:
            self._preview_items = [
                {
                    "id": 1,
                    "filename": self.lead_filename,
                    "date_taken": self.lead_date_taken if self.lead_has_date_taken else None,
                    "mtime": self.lead_date_taken,
                    "folder_name": self.folder_name,
                }
            ]

        theme_name = getattr(parent, "current_theme", None) if parent is not None else None
        tok = get_theme_tokens(theme_name, is_dark=_resolve_dialog_is_dark(parent))
        self._tokens = tok
        self._apply_theme_qss(tok)

        orig_dt = _epoch_to_datetime_utc(self.lead_date_taken)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 14, 16, 14)
        vbox.setSpacing(9)

        lbl_header = QLabel(
            "Change the time the selected photo(s) or video(s) were taken.",
            self,
        )
        lbl_header.setObjectName("HeaderLabel")
        lbl_header.setWordWrap(True)
        lbl_header.setFont(QFont("Segoe UI", 9.5))
        vbox.addWidget(lbl_header)

        # Single clean Mode: QComboBox
        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        lbl_mode = QLabel("Mode:", self)
        lbl_mode.setFixedWidth(42)
        mode_row.addWidget(lbl_mode)

        self.cmb_mode = QComboBox(self)
        for label, code in _MODE_ITEMS:
            self.cmb_mode.addItem(label, code)
        self.cmb_mode.currentIndexChanged.connect(lambda _: self._on_mode_changed())
        mode_row.addWidget(self.cmb_mode, 1)
        vbox.addLayout(mode_row)

        self.status_frame = QFrame(self)
        self.status_frame.setObjectName("StatusFrame")
        status_layout = QHBoxLayout(self.status_frame)
        status_layout.setContentsMargins(8, 6, 8, 6)
        self.lbl_status = QLabel(_format_delta_human(0, self.selected_count), self.status_frame)
        self.lbl_status.setWordWrap(True)
        status_layout.addWidget(self.lbl_status)
        vbox.addWidget(self.status_frame)

        # Manual Time / Date pickers container
        self.pickers_widget = QWidget(self)
        pickers_row = QHBoxLayout(self.pickers_widget)
        pickers_row.setContentsMargins(0, 0, 0, 0)
        pickers_row.setSpacing(6)

        self.time_edit = QTimeEdit(self.pickers_widget)
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setTime(QTime(orig_dt.hour, orig_dt.minute, orig_dt.second))
        self.time_edit.setFixedWidth(100)
        self.time_edit.timeChanged.connect(lambda _: self._on_picker_changed())
        pickers_row.addWidget(self.time_edit)

        self.btn_minus_1h = QPushButton("-1 hr", self.pickers_widget)
        self.btn_minus_1h.setFixedWidth(48)
        self.btn_minus_1h.setToolTip("Subtract 1 hour (timezone / DST adjustment)")
        self.btn_minus_1h.clicked.connect(lambda: self._adjust_hours(-1))
        pickers_row.addWidget(self.btn_minus_1h)

        self.btn_plus_1h = QPushButton("+1 hr", self.pickers_widget)
        self.btn_plus_1h.setFixedWidth(48)
        self.btn_plus_1h.setToolTip("Add 1 hour (timezone / DST adjustment)")
        self.btn_plus_1h.clicked.connect(lambda: self._adjust_hours(1))
        pickers_row.addWidget(self.btn_plus_1h)

        self.date_edit = QDateEdit(self.pickers_widget)
        self.date_edit.setDisplayFormat("d MMMM yyyy")
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setMinimumDate(QDate(1753, 1, 1))
        self.date_edit.setMaximumDate(QDate(2200, 12, 31))
        self.date_edit.setDate(QDate(orig_dt.year, orig_dt.month, orig_dt.day))
        self.date_edit.dateChanged.connect(lambda _: self._on_picker_changed())
        pickers_row.addWidget(self.date_edit, 1)
        vbox.addWidget(self.pickers_widget)

        self.btn_folder_date: QPushButton | None = None
        parsed_folder = parse_folder_date_parts(self.folder_name)
        if parsed_folder is not None:
            fy, fm, fd, flabel = parsed_folder
            self.btn_folder_date = QPushButton(f"Use folder date ({flabel})", self)
            self.btn_folder_date.setObjectName("FolderDateBtn")
            self.btn_folder_date.clicked.connect(lambda: self._apply_folder_date(fy, fm, fd))
            vbox.addWidget(self.btn_folder_date, 0, Qt.AlignLeft)

        self.chk_increment = QCheckBox("Increment by 1 second per file", self)
        self.chk_increment.setChecked(True)
        self.chk_increment.toggled.connect(lambda _: self._on_picker_changed())
        vbox.addWidget(self.chk_increment)

        # Collapsible Before -> After preview section
        file_word = "file" if self.selected_count == 1 else "files"
        self.btn_toggle_preview = QPushButton(f"▸ Preview changes ({self.selected_count} {file_word})", self)
        self.btn_toggle_preview.setObjectName("PreviewToggleBtn")
        self.btn_toggle_preview.setCheckable(True)
        self.btn_toggle_preview.setChecked(False)
        self.btn_toggle_preview.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_preview.toggled.connect(self._on_preview_toggled)
        vbox.addWidget(self.btn_toggle_preview, 0, Qt.AlignLeft)

        self.preview_container = QWidget(self)
        prev_lay = QVBoxLayout(self.preview_container)
        prev_lay.setContentsMargins(0, 0, 0, 0)
        prev_lay.setSpacing(4)

        self.preview_table = QTableWidget(0, 3, self.preview_container)
        self.preview_table.setHorizontalHeaderLabels(["Filename", "Current", "→ New Date"])
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.preview_table.setFocusPolicy(Qt.NoFocus)
        self.preview_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.preview_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preview_table.setTextElideMode(Qt.ElideMiddle)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(24)
        hdr = self.preview_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        prev_lay.addWidget(self.preview_table)

        self.lbl_preview_summary = QLabel("", self.preview_container)
        self.lbl_preview_summary.setObjectName("MutedNote")
        prev_lay.addWidget(self.lbl_preview_summary)
        self.preview_container.setVisible(False)
        vbox.addWidget(self.preview_container)

        orig_str = orig_dt.strftime("%d/%m/%Y %H:%M:%S")
        if self.lead_has_date_taken:
            cur_text = f"Current time:   {orig_str}  ({self.lead_filename})"
        else:
            cur_text = f"Current time:   No date taken (file modified {orig_str})  ({self.lead_filename})"
        self.lbl_current_time = QLabel(cur_text, self)
        self.lbl_current_time.setObjectName("CurrentTimeLabel")
        self.lbl_current_time.setWordWrap(True)
        if self.selected_count > 1:
            self.lbl_current_time.hide()
        vbox.addWidget(self.lbl_current_time)

        # Direct file write & mtime checkboxes
        self.chk_write_files = QCheckBox("Write new date directly to files now", self)
        if not self._write_back_paused:
            self.chk_write_files.setChecked(True)
        else:
            saved_val = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/change_time_write_files", False)
            self.chk_write_files.setChecked(str(saved_val).lower() in ("1", "true", "yes"))
        vbox.addWidget(self.chk_write_files)

        self.chk_update_mtime = QCheckBox("Also update file modified date (mtime)", self)
        self.chk_update_mtime.setChecked(False)
        vbox.addWidget(self.chk_update_mtime)

        self.lbl_format_note = QLabel("", self)
        self.lbl_format_note.setObjectName("MutedNote")
        self.lbl_format_note.setWordWrap(True)
        note_parts: list[str] = []
        if format_summary:
            cat_only = int(format_summary.get("catalog_only") or 0)
            t2_no_et = int(format_summary.get("tier2_no_exiftool") or 0)
            if cat_only > 0:
                note_parts.append(f"Note: {cat_only} BMP/GIF/video file(s) will update in catalog only")
            if t2_no_et > 0:
                note_parts.append("MP4/HEIC file writes require the ExifTool add-on")
        if note_parts:
            self.lbl_format_note.setText(" · ".join(note_parts))
        else:
            self.lbl_format_note.hide()
        vbox.addWidget(self.lbl_format_note)

        self.button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        ok_btn = self.button_box.button(QDialogButtonBox.Ok)
        if ok_btn is not None:
            ok_btn.setStyleSheet(button_qss("primary", theme_name=tok.name, is_dark=tok.is_dark))
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        vbox.addWidget(self.button_box)

        self._sync_mode_controls()
        self._refresh_preview()
        self.adjustSize()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_windows_dark_titlebar(self, self._tokens.is_dark)

    def _apply_theme_qss(self, tok: Any) -> None:
        chevron_url = resolve_chevron_svg_url(tok.is_dark)
        base_qss = dialog_base_qss(theme_name=tok.name, is_dark=tok.is_dark)
        combo_qss = build_combobox_qss(tok.is_dark, compact=False)
        scroll_qss = scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        self.setStyleSheet(
            base_qss
            + "\n"
            + combo_qss
            + "\n"
            + scroll_qss
            + "\n"
            + f"""
            QLabel#HeaderLabel {{ color: {tok.text_primary}; }}
            QLabel#CurrentTimeLabel, QLabel#MutedNote {{ color: {tok.text_secondary}; font-size: 8.5pt; }}
            QFrame#StatusFrame {{
                background-color: {tok.bg_card};
                border: 1px solid {tok.border_subtle};
                border-radius: {tok.radius_sm}px;
            }}
            QCheckBox {{
                color: {tok.text_primary};
                background: transparent;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }}
            QCheckBox:disabled {{ color: {tok.text_secondary}; }}
            QDateEdit, QTimeEdit {{
                background-color: {tok.bg_input};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: {tok.radius_sm}px;
                padding: 3px 6px;
            }}
            QDateEdit::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 20px;
                border-left: 1px solid {tok.border_subtle};
                background-color: {tok.bg_elevated};
                border-top-right-radius: {tok.radius_sm}px;
                border-bottom-right-radius: {tok.radius_sm}px;
            }}
            QDateEdit::drop-down:hover {{
                background-color: {tok.bg_hover};
            }}
            QDateEdit::down-arrow {{
                image: url({chevron_url});
                width: 10px;
                height: 10px;
            }}
            QTimeEdit::up-button, QTimeEdit::down-button {{
                background-color: {tok.bg_elevated};
                border-left: 1px solid {tok.border_subtle};
                width: 16px;
            }}
            QTimeEdit::up-button:hover, QTimeEdit::down-button:hover {{
                background-color: {tok.bg_hover};
            }}
            QCalendarWidget QWidget {{
                background-color: {tok.bg_surface};
                color: {tok.text_primary};
            }}
            QCalendarWidget QWidget#qt_calendar_navigationbar {{
                background-color: {tok.bg_elevated};
                border-bottom: 1px solid {tok.border_subtle};
            }}
            QCalendarWidget QToolButton {{
                color: {tok.text_primary};
                background: transparent;
                border-radius: {tok.radius_sm}px;
                padding: 3px 6px;
            }}
            QCalendarWidget QToolButton:hover {{
                background-color: {tok.bg_hover};
            }}
            QCalendarWidget QAbstractItemView {{
                background-color: {tok.bg_card};
                color: {tok.text_primary};
                selection-background-color: {tok.accent};
                selection-color: #FFFFFF;
                outline: 0;
            }}
            QTableWidget {{
                background-color: {tok.bg_card};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: {tok.radius_sm}px;
                gridline-color: {tok.border_subtle};
                font-size: 8.5pt;
            }}
            QTableWidget::item {{
                padding: 2px 10px;
            }}
            QHeaderView::section {{
                background-color: {tok.bg_elevated};
                color: {tok.text_secondary};
                border: none;
                border-bottom: 1px solid {tok.border_subtle};
                padding: 3px 10px;
                font-size: 8pt;
                font-weight: 600;
            }}
            QPushButton {{
                background-color: {tok.bg_elevated};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: {tok.radius_sm}px;
                padding: 3px 8px;
            }}
            QPushButton:hover {{
                background-color: {tok.bg_hover};
                border-color: {tok.accent};
            }}
            QPushButton#FolderDateBtn {{
                color: {tok.accent};
                background: transparent;
                border: 1px solid {tok.border_subtle};
                padding: 2px 8px;
                font-size: 8.5pt;
            }}
            QPushButton#FolderDateBtn:hover {{
                background-color: {tok.bg_hover};
                border-color: {tok.accent};
            }}
            QPushButton#PreviewToggleBtn {{
                color: {tok.accent};
                background: transparent;
                border: none;
                padding: 2px 2px;
                font-size: 8.5pt;
                font-weight: 600;
                text-align: left;
            }}
            QPushButton#PreviewToggleBtn:hover {{
                color: {tok.accent_hover};
            }}
            """
        )

    def _adjust_hours(self, hours: int) -> None:
        dt = _epoch_to_datetime_utc(self.new_lead_timestamp() + int(hours) * 3600)
        self.set_new_datetime(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)

    def _apply_folder_date(self, year: int, month: int, day: int) -> None:
        if self.lead_has_date_taken:
            qt = self.time_edit.time()
            self.set_new_datetime(year, month, day, qt.hour(), qt.minute(), qt.second())
        else:
            self.set_new_datetime(year, month, day, 12, 0, 0)

    def current_mode(self) -> str:
        return str(self.cmb_mode.currentData() or "shift")

    def set_mode(self, mode: str) -> None:
        for i in range(self.cmb_mode.count()):
            if self.cmb_mode.itemData(i) == mode:
                self.cmb_mode.setCurrentIndex(i)
                return

    def _sync_mode_controls(self) -> None:
        mode = self.current_mode()
        is_manual = mode in ("shift", "exact")
        self.pickers_widget.setVisible(is_manual)
        if self.btn_folder_date is not None:
            self.btn_folder_date.setVisible(mode == "exact")
        show_inc = self.selected_count > 1 and mode in ("exact", "folder")
        self.chk_increment.setVisible(show_inc)

    def _on_mode_changed(self) -> None:
        mode = self.current_mode()
        self._sync_mode_controls()
        self.btn_toggle_preview.setChecked(mode in _AUTO_FILL_MODES)
        self._on_picker_changed()
        self.adjustSize()

    def _on_preview_toggled(self, expanded: bool) -> None:
        file_word = "file" if self.selected_count == 1 else "files"
        arrow = "▾" if expanded else "▸"
        self.btn_toggle_preview.setText(f"{arrow} Preview changes ({self.selected_count} {file_word})")
        self.preview_container.setVisible(expanded)
        self.adjustSize()

    def is_exact_mode(self) -> bool:
        return bool(self.selected_count > 1 and self.current_mode() == "exact")

    def increment_seconds(self) -> int:
        if self.selected_count > 1 and self.current_mode() in ("exact", "folder") and self.chk_increment.isChecked():
            return 1
        return 0

    def should_write_to_files(self) -> bool:
        return bool(self.chk_write_files.isChecked())

    def should_update_mtime(self) -> bool:
        return bool(self.chk_update_mtime.isChecked())

    def get_batch_plan(self, items: Sequence[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        target_items = list(items) if items is not None else self._preview_items
        return compute_batch_date_plan(
            target_items,
            mode=self.current_mode(),
            delta_sec=self.delta_seconds(),
            exact_ts=self.new_lead_timestamp(),
            increment_sec=self.increment_seconds(),
        )

    def _refresh_preview(self) -> None:
        plan = self.get_batch_plan(self._preview_items)
        rows = plan[:_MAX_PREVIEW_ROWS]
        self.preview_table.setRowCount(len(rows))
        for row_idx, entry in enumerate(rows):
            fn_item = QTableWidgetItem(entry["filename"])
            if entry["old_ts"]:
                src_tag = "EXIF" if entry["old_source"] == "EXIF" else "File mtime"
                old_lbl = f"{_fmt_ts(entry['old_ts'])} ({src_tag})"
            else:
                old_lbl = "None"
            old_item = QTableWidgetItem(old_lbl)
            new_lbl = _fmt_ts(entry["new_ts"]) if entry["status"] == "update" else "Skipped (no date)"
            new_item = QTableWidgetItem(new_lbl)
            self.preview_table.setItem(row_idx, 0, fn_item)
            self.preview_table.setItem(row_idx, 1, old_item)
            self.preview_table.setItem(row_idx, 2, new_item)

        hdr_h = max(24, self.preview_table.horizontalHeader().height())
        visible_rows = min(max(1, len(rows)), 7)
        table_h = hdr_h + visible_rows * 24 + 4
        self.preview_table.setFixedHeight(table_h)

        upd_count = sum(1 for p in plan if p["status"] == "update")
        skip_count = len(plan) - upd_count
        summary_text = (
            f"Updating {upd_count} of {len(plan)} files ({skip_count} skipped)"
            if skip_count > 0
            else f"Updating {upd_count} of {len(plan)} files"
        )
        if len(plan) > len(rows):
            summary_text += f" (showing first {len(rows)})"
        self.lbl_preview_summary.setText(summary_text)

        mode = self.current_mode()
        ok_btn = self.button_box.button(QDialogButtonBox.Ok)
        if mode in _AUTO_FILL_MODES and upd_count == 0:
            if ok_btn is not None:
                ok_btn.setEnabled(False)
            if mode == "filename":
                self.lbl_status.setText("ⓘ  No parseable dates found in the selected filenames.")
            elif mode == "folder":
                self.lbl_status.setText("ⓘ  No parseable dates found in the selected folder names.")
            else:
                self.lbl_status.setText("ⓘ  No valid dates available for the selected files.")
        else:
            if ok_btn is not None:
                ok_btn.setEnabled(True)
            if mode in _AUTO_FILL_MODES:
                self.lbl_status.setText(f"ⓘ  {self.cmb_mode.currentText()}.")

    def _on_picker_changed(self) -> None:
        mode = self.current_mode()
        if mode in _AUTO_FILL_MODES:
            self.lbl_status.setText(f"ⓘ  {self.cmb_mode.currentText()}.")
        elif self.is_exact_mode():
            new_dt = _epoch_to_datetime_utc(self.new_lead_timestamp())
            inc_note = " (+1s per file)" if self.increment_seconds() else ""
            self.lbl_status.setText(
                f"ⓘ  All {self.selected_count} files will be set to "
                f"{new_dt.strftime('%d/%m/%Y %H:%M:%S')}{inc_note}."
            )
        else:
            self.lbl_status.setText(_format_delta_human(self.delta_seconds(), self.selected_count))
        self._refresh_preview()

    def set_new_datetime(
        self,
        year: int,
        month: int,
        day: int,
        hour: int,
        minute: int,
        second: int = 0,
    ) -> None:
        """Programmatically sets the date and time pickers and refreshes the live Δt preview."""
        self.date_edit.setDate(QDate(year, month, day))
        self.time_edit.setTime(QTime(hour, minute, second))
        self._on_picker_changed()

    def new_lead_timestamp(self) -> int:
        """Returns the newly chosen UTC Unix epoch timestamp (supports negative pre-1970 dates)."""
        qd = self.date_edit.date()
        qt = self.time_edit.time()
        dt = datetime.datetime(
            qd.year(),
            qd.month(),
            qd.day(),
            qt.hour(),
            qt.minute(),
            qt.second(),
            tzinfo=datetime.timezone.utc,
        )
        return int((dt - _EPOCH_UTC).total_seconds())

    def delta_seconds(self) -> int:
        """Returns Δt = T_lead_new - T_lead_original in seconds."""
        return self.new_lead_timestamp() - self.lead_date_taken


class _DirectWriteSignals(QObject):
    finished = Signal(int, int, int)  # total_updated, written, catalog_only


class _DirectWriteRunnable(QRunnable):
    def __init__(
        self,
        engine: Any,
        media_ids: list[int],
        write_metadata: bool,
        update_file_mtime: bool,
        signals: _DirectWriteSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.media_ids = media_ids
        self.write_metadata = bool(write_metadata)
        self.update_file_mtime = bool(update_file_mtime)
        self.signals = signals

    def run(self) -> None:
        from src.workers.xmp_sync_worker import write_date_taken_directly

        try:
            written, cat_only = write_date_taken_directly(
                self.engine,
                self.media_ids,
                write_metadata=self.write_metadata,
                update_file_mtime=self.update_file_mtime,
            )
            try:
                self.signals.finished.emit(len(self.media_ids), written, cat_only)
            except RuntimeError:
                pass
        finally:
            close_fn = getattr(self.engine, "close_thread_connections", None)
            if callable(close_fn):
                close_fn()


def _gather_items_and_format_summary(repo: Any, selected_ids: Sequence[int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    from src.core.exiftool_service import EXIFTOOL_WRITABLE_EXTS, ExifToolService
    from src.workers.xmp_sync_worker import EMBEDDED_EXT_SET, RAW_EXT_SET

    et_avail = ExifToolService.is_available()
    items: list[dict[str, Any]] = []
    cat_only = 0
    t2_no_et = 0
    for mid in selected_ids:
        try:
            d = repo.get_media_detail(int(mid))
        except KeyError:
            continue
        folder_path = str(d.get("folder_path") or "")
        filename = str(d.get("filename") or "")
        ext = Path(filename).suffix.lower()
        is_vid = bool(d.get("is_video"))
        if ext in EXIFTOOL_WRITABLE_EXTS and not et_avail:
            t2_no_et += 1
        elif not (ext in EMBEDDED_EXT_SET or ext in RAW_EXT_SET or (et_avail and ext in EXIFTOOL_WRITABLE_EXTS)) or (is_vid and not et_avail):
            cat_only += 1

        ctime_val: int | None = None
        if folder_path and filename:
            try:
                st = os.stat(Path(folder_path) / filename)
                btime = getattr(st, "st_birthtime", None)
                ctime_val = int(btime if btime is not None else st.st_ctime)
            except OSError:
                ctime_val = None

        items.append(
            {
                "id": int(d["id"]),
                "filename": filename,
                "folder_name": Path(folder_path).name if folder_path else "",
                "date_taken": d.get("date_taken"),
                "mtime": d.get("mtime"),
                "ctime": ctime_val,
            }
        )
    return items, {"catalog_only": cat_only, "tier2_no_exiftool": t2_no_et}


def execute_change_time_taken_dialog(
    main_window: Any,
    auto_accept_timestamp: int | None = None,
) -> ChangeTimeTakenDialog | None:
    """Orchestrates ChangeTimeTakenDialog, batch catalog update, and optional direct file write."""
    selected_ids = list(getattr(main_window, "_selected_ids", []) or [])
    if not selected_ids:
        return None
    repo = main_window.catalog_repo
    lead_id = getattr(main_window, "_lead_selected_id", None) or selected_ids[0]
    lead_detail = repo.get_media_detail(lead_id)
    lead_dt = int(lead_detail["date_taken"] if lead_detail["date_taken"] is not None else lead_detail["mtime"])
    lead_has_dt = lead_detail.get("date_taken") is not None and int(lead_detail.get("date_taken") or 0) != 0
    folder_name = Path(str(lead_detail.get("folder_path") or "")).name

    items, fmt_summary = _gather_items_and_format_summary(repo, selected_ids)
    wb_paused = bool(getattr(main_window, "write_back_paused", True))

    dlg = ChangeTimeTakenDialog(
        lead_filename=str(lead_detail["filename"]),
        lead_date_taken=lead_dt,
        selected_count=len(selected_ids),
        parent=main_window,
        lead_has_date_taken=lead_has_dt,
        folder_name=folder_name,
        preview_items=items,
        write_back_paused=wb_paused,
        format_summary=fmt_summary,
    )
    if auto_accept_timestamp is not None:
        repo.apply_relative_time_shift(selected_ids, lead_id, int(auto_accept_timestamp))
        main_window.refresh_navigation_and_autocomplete({"dates", "albums"})
        main_window.rebuild_and_run_query()
        summary = repo.get_selection_summary(selected_ids)
        main_window.right_tag_dock.bind_selection(selected_ids, summary)
        return dlg

    if dlg.exec() != ChangeTimeTakenDialog.Accepted:
        return dlg

    plan = dlg.get_batch_plan(items)
    id_to_ts = {int(p["media_id"]): int(p["new_ts"]) for p in plan if p["status"] == "update" and p["new_ts"] is not None}
    if id_to_ts:
        repo.set_date_taken_batch(id_to_ts)

    main_window.refresh_navigation_and_autocomplete({"dates", "albums"})
    main_window.rebuild_and_run_query()
    summary = repo.get_selection_summary(selected_ids)
    main_window.right_tag_dock.bind_selection(selected_ids, summary)

    if wb_paused:
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(
            "ui/change_time_write_files", dlg.should_write_to_files()
        )

    if id_to_ts and (dlg.should_write_to_files() or dlg.should_update_mtime()):
        target_ids = list(id_to_ts.keys())
        write_meta = dlg.should_write_to_files()
        upd_mtime = dlg.should_update_mtime()
        if len(target_ids) <= 15:
            from src.workers.xmp_sync_worker import write_date_taken_directly

            written, cat_only = write_date_taken_directly(
                main_window.db_engine,
                target_ids,
                write_metadata=write_meta,
                update_file_mtime=upd_mtime,
            )
            if hasattr(main_window, "statusBar") and main_window.statusBar() is not None:
                main_window.statusBar().showMessage(
                    f"✓ Updated dates on {len(target_ids)} file(s) ({written} written to disk, {cat_only} catalog-only)",
                    5000,
                )
        else:
            if hasattr(main_window, "statusBar") and main_window.statusBar() is not None:
                main_window.statusBar().showMessage(f"Writing updated dates to {len(target_ids)} files…", 0)
            sigs = _DirectWriteSignals(main_window)
            runnable = _DirectWriteRunnable(main_window.db_engine, target_ids, write_meta, upd_mtime, sigs)
            retain_fn = getattr(main_window, "_retain_pool_worker", None)
            release_fn = getattr(main_window, "_release_pool_worker", None)
            if callable(retain_fn):
                retain_fn(runnable, sigs)

            def _on_direct_write_done(total: int, w: int, c: int) -> None:
                if callable(release_fn):
                    release_fn(runnable)
                try:
                    sb = main_window.statusBar() if hasattr(main_window, "statusBar") else None
                    if sb is not None:
                        sb.showMessage(
                            f"✓ Updated dates on {total} file(s) ({w} written to disk, {c} catalog-only)", 5000
                        )
                except RuntimeError:
                    pass

            sigs.finished.connect(_on_direct_write_done, Qt.ConnectionType.QueuedConnection)
            QThreadPool.globalInstance().start(runnable)
    return dlg
