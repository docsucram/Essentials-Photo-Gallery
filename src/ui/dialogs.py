"""
Modal Dialogs for PhotoGallery64:
1. ChangeTimeTakenDialog — Exact visual and mathematical clone of WLPG's 'Change Time Taken'
   dialog (docs/reference_ui/adjust_time.png) calculating relative Δt = T_lead_new - T_lead_original.
2. AppSettingsDialog — WLPG Options & Database Maintenance dialog (docs/reference_ui/database.png)
   with 30-day '.OriginalFiles' backup retention policy, theme selector, and SQLite compaction.
"""

from __future__ import annotations

import datetime
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageOps
from PySide6.QtCore import QDate, QObject, QRect, QSettings, QSize, QThread, QTime, QTimer, Qt, QUrl, Signal, qVersion
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIntValidator,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import _EPOCH_UTC, _epoch_to_datetime_utc
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import get_theme_tokens, is_dark_theme, get_theme_tokens


def _resolve_dialog_is_dark(parent: QWidget | None = None, is_dark: bool | None = None) -> bool:
    if is_dark is not None:
        return bool(is_dark)
    for cand in (parent, parent.window() if parent is not None else None):
        if cand is not None:
            if hasattr(cand, "_is_dark"):
                return bool(cand._is_dark)
            if getattr(cand, "current_theme", None) is not None:
                return is_dark_theme(cand.current_theme)
    settings = QSettings("PhotoGallery64", "PhotoGallery64")
    return is_dark_theme(str(settings.value("theme", "wlpg_aero") or ""))


def style_progress_dialog(
    prog: QProgressDialog,
    parent: QWidget | None = None,
    *,
    is_dark: bool | None = None,
    min_width: int = 380,
) -> None:
    """Apply consistent Dark Studio / Light Aero styling and dark Windows titlebar to a QProgressDialog."""
    dark_mode = _resolve_dialog_is_dark(parent, is_dark)
    tok = get_theme_tokens("dark" if dark_mode else "wlpg_aero")
    prog.setMinimumWidth(max(360, int(min_width)))

    bar_track = "#14171C" if tok.is_dark else "#E2E8F0"
    bar_text = "#F8FAFC" if tok.is_dark else "#0F172A"
    btn_bg = "#262B35" if tok.is_dark else "#FFFFFF"
    btn_border = "#3E4756" if tok.is_dark else tok.border_subtle

    prog.setStyleSheet(
        f"""
        QProgressDialog {{
            background-color: {tok.bg_surface};
            color: {tok.text_primary};
        }}
        QProgressDialog QLabel {{
            color: {tok.text_primary};
            background: transparent;
            font-family: 'Segoe UI';
            font-size: 9pt;
        }}
        QProgressDialog QProgressBar {{
            border: 1px solid {tok.border_subtle};
            border-radius: 5px;
            background-color: {bar_track};
            color: {bar_text};
            text-align: center;
            min-height: 20px;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            font-weight: 600;
        }}
        QProgressDialog QProgressBar::chunk {{
            background-color: {tok.accent};
            border-radius: 4px;
        }}
        QProgressDialog QPushButton {{
            background-color: {btn_bg};
            color: {tok.text_primary};
            border: 1px solid {btn_border};
            border-radius: 4px;
            padding: 4px 14px;
            font-family: 'Segoe UI';
            font-size: 9pt;
        }}
        QProgressDialog QPushButton:hover {{
            background-color: {tok.bg_hover};
            border-color: {tok.accent};
        }}
        """
    )

    from src.ui.win32_frame import apply_windows_dark_titlebar

    apply_windows_dark_titlebar(prog, bool(tok.is_dark))
    QTimer.singleShot(
        0,
        lambda p=prog, d=bool(tok.is_dark): apply_windows_dark_titlebar(p, d),
    )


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


class ChangeTimeTakenDialog(QDialog):
    """
    Implements Windows Live Photo Gallery's 'Change Time Taken' dialog (`docs/reference_ui/adjust_time.png`).
    Computes Δt = T_lead_new - T_lead_original and applies that exact relative shift across all selected items.
    Supports pre-1970 timestamps on Windows.
    """

    def __init__(
        self,
        lead_filename: str,
        lead_date_taken: int,
        selected_count: int = 1,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change Time Taken")
        self.setFixedWidth(430)

        self.lead_filename = lead_filename
        self.lead_date_taken = int(lead_date_taken)
        self.selected_count = max(1, int(selected_count))

        orig_dt = _epoch_to_datetime_utc(self.lead_date_taken)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 16, 16, 14)
        vbox.setSpacing(12)

        # 1. Instructional Header (Blue Segoe UI Title + Explanation)
        lbl_header = QLabel(
            "Change the time the photo or video was taken. If multiple files "
            "are selected, the time for all of the files will be adjusted by "
            "the same amount.",
            self,
        )
        lbl_header.setWordWrap(True)
        lbl_header.setFont(QFont("Segoe UI", 10))
        lbl_header.setStyleSheet("color: #1E395B;")
        vbox.addWidget(lbl_header)

        # 2. Live Status Box ("ⓘ No time adjustment has been made.")
        self.status_frame = QFrame(self)
        self.status_frame.setStyleSheet(
            """
            QFrame {
                background-color: #F4F8FC;
                border: 1px solid #C6DDF0;
                border-radius: 3px;
            }
            QLabel {
                border: none;
                background: transparent;
                color: #333333;
            }
            """
        )
        status_layout = QHBoxLayout(self.status_frame)
        status_layout.setContentsMargins(8, 6, 8, 6)
        self.lbl_status = QLabel(
            _format_delta_human(0, self.selected_count), self.status_frame
        )
        status_layout.addWidget(self.lbl_status)
        vbox.addWidget(self.status_frame)

        # 3. Side-by-side QTimeEdit (HH:mm:ss) and QDateEdit (d MMMM yyyy)
        pickers_row = QHBoxLayout()
        pickers_row.setSpacing(8)

        self.time_edit = QTimeEdit(self)
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setTime(QTime(orig_dt.hour, orig_dt.minute, orig_dt.second))
        self.time_edit.setFixedWidth(115)
        self.time_edit.timeChanged.connect(lambda _: self._on_picker_changed())
        pickers_row.addWidget(self.time_edit)

        self.date_edit = QDateEdit(self)
        self.date_edit.setDisplayFormat("d MMMM yyyy")
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setMinimumDate(QDate(1753, 1, 1))
        self.date_edit.setMaximumDate(QDate(2200, 12, 31))
        self.date_edit.setDate(QDate(orig_dt.year, orig_dt.month, orig_dt.day))
        self.date_edit.dateChanged.connect(lambda _: self._on_picker_changed())
        pickers_row.addWidget(self.date_edit, 1)

        vbox.addLayout(pickers_row)

        # 4. Current (original) time of the lead photo
        orig_str = orig_dt.strftime("%d/%m/%Y %H:%M:%S")
        self.lbl_current_time = QLabel(
            f"Current time:   {orig_str}  ({self.lead_filename})", self
        )
        self.lbl_current_time.setStyleSheet("color: #444444;")
        vbox.addWidget(self.lbl_current_time)

        vbox.addSpacing(4)

        # 5. OK / Cancel Dialog Button Box
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        vbox.addWidget(self.button_box)

    def _on_picker_changed(self) -> None:
        delta = self.delta_seconds()
        self.lbl_status.setText(_format_delta_human(delta, self.selected_count))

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


class TagMergeConfirmDialog(QDialog):
    """
    WLPG-style confirmation dialog when moving a tag into a parent where a tag
    with the same name already exists (media_1793525510394_ecf2beb5.png).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Photo Gallery")
        self.setFixedSize(410, 160)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #FFFFFF;
            }
            QPushButton {
                min-width: 75px;
                height: 23px;
                font-family: 'Segoe UI';
                font-size: 9pt;
                border: 1px solid #707070;
                border-radius: 2px;
                background-color: #E1E1E1;
            }
            QPushButton:hover {
                background-color: #E5F1FB;
                border: 1px solid #0078D7;
            }
            QPushButton:pressed {
                background-color: #CCE4F7;
                border: 1px solid #005499;
            }
            QPushButton:focus {
                border: 1px solid #0078D7;
            }
            QCheckBox {
                font-family: 'Segoe UI';
                font-size: 9pt;
                color: #000000;
            }
            """
        )

        main_vbox = QVBoxLayout(self)
        main_vbox.setContentsMargins(18, 16, 18, 14)
        main_vbox.setSpacing(14)

        # Top area: Icon + text
        top_hbox = QHBoxLayout()
        top_hbox.setSpacing(14)
        top_hbox.setAlignment(Qt.AlignTop)

        lbl_icon = QLabel(self)
        lbl_icon.setFixedSize(36, 36)
        lbl_icon.setPixmap(self._make_question_pixmap(36))
        top_hbox.addWidget(lbl_icon, 0, Qt.AlignTop)

        text_vbox = QVBoxLayout()
        text_vbox.setSpacing(6)

        self.lbl_title = QLabel("A tag with the same name already exists here", self)
        self.lbl_title.setStyleSheet("color: #003399; font-family: 'Segoe UI'; font-size: 11pt; font-weight: normal;")
        self.lbl_title.setWordWrap(True)
        text_vbox.addWidget(self.lbl_title)

        self.lbl_msg = QLabel("These tags are about to be merged. Do you want to continue?", self)
        self.lbl_msg.setStyleSheet("color: #000000; font-family: 'Segoe UI'; font-size: 9pt;")
        self.lbl_msg.setWordWrap(True)
        text_vbox.addWidget(self.lbl_msg)

        top_hbox.addLayout(text_vbox, 1)
        main_vbox.addLayout(top_hbox)

        main_vbox.addStretch(1)

        # Bottom row: Checkbox on left, Yes/No buttons on right
        bottom_hbox = QHBoxLayout()
        self.chk_dont_show = QCheckBox("Don't show this message again", self)
        bottom_hbox.addWidget(self.chk_dont_show, 0, Qt.AlignVCenter)

        bottom_hbox.addStretch(1)

        self.btn_yes = QPushButton("Yes", self)
        self.btn_yes.setDefault(True)
        self.btn_yes.clicked.connect(self.accept)
        bottom_hbox.addWidget(self.btn_yes)

        self.btn_no = QPushButton("No", self)
        self.btn_no.clicked.connect(self.reject)
        bottom_hbox.addWidget(self.btn_no)

        main_vbox.addLayout(bottom_hbox)

    @staticmethod
    def _make_question_pixmap(size: int = 36) -> QPixmap:
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        grad = QLinearGradient(0, 0, 0, size)
        grad.setColorAt(0, QColor("#3C88E8"))
        grad.setColorAt(1, QColor("#1452B5"))
        p.setBrush(grad)
        p.setPen(QPen(QColor("#0F3D87"), 1.2))
        p.drawEllipse(1, 1, size - 2, size - 2)
        p.setPen(QColor("#FFFFFF"))
        font = QFont("Segoe UI", int(size * 0.58), QFont.Bold)
        p.setFont(font)
        p.drawText(QRect(0, 0, size, size - 2), Qt.AlignCenter, "?")
        p.end()
        return pix

    @property
    def dont_show_again(self) -> bool:
        return self.chk_dont_show.isChecked()


class AppSettingsDialog(QDialog):
    """
    Windows Live Photo Gallery Options Dialog with multi-tab interface:
    - General: Tooltips, Face Detection & Recognition, Navigation Pane visibility, Visual theme
    - Import: Device settings, destination folders, naming rules, and auto-rotation
    - Originals: Original photos backup retention and Recycle Bin threshold, directory link
    - Edit: Auto-adjust options (Straighten, Noise, Color, Exposure) and JPEG quality slider
    - Database: Database & Backup Maintenance (compaction, expired original cleanup)
    """

    settings_applied = Signal()
    picasa_import_requested = Signal()
    picasa_folders_requested = Signal()
    semantic_addon_downloaded = Signal()

    def __init__(
        self,
        retention_days: int = 180,
        current_theme: Literal["wlpg_aero", "modern", "dark"] = "wlpg_aero",
        show_dates: bool = True,
        show_tags: bool = True,
        show_people: bool = True,
        show_ratings: bool = True,
        show_places: bool = True,
        show_albums: bool = True,
        show_cameras: bool = False,
        show_subjects: bool = False,
        find_people_enabled: bool = False,
        tooltip_previews: bool = True,
        jpeg_quality: int = 90,
        save_copy_location: str | None = None,
        save_copy_custom_folder: str | None = None,
        save_copy_naming: str | None = None,
        save_copy_switch_view: bool | None = None,
        originals_dir: str | None = None,
        pause_write_back: bool = True,
        icon_theme: str = "wlpg_aero",
        engine: Any | None = None,
        initial_tab: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Photo Gallery Options")
        self.engine = engine
        self._is_dark: bool = is_dark_theme(current_theme)
        self.resize(600, 550)
        self.setMinimumSize(560, 500)

        self.compact_requested: bool = False
        self.rebuild_thumbs_requested: bool = False
        self.prune_backups_requested: bool = False
        self.backup_requested: bool = False
        self.fresh_start_requested: bool = False
        self.heal_faces_requested: bool = False
        self.purge_rescan_requested: bool = False
        self.fast_rematch_requested: bool = False
        self.rescan_ocr_requested: bool = False
        self.originals_dir: str = originals_dir or str(Path.home() / "Pictures" / ".OriginalFiles")

        # Load Save as copy settings from QSettings if not explicitly passed
        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        self._init_save_copy_location = save_copy_location if save_copy_location is not None else str(settings.value("save_copy_location", "original"))
        self._init_save_copy_custom_folder = save_copy_custom_folder if save_copy_custom_folder is not None else str(settings.value("save_copy_custom_folder", "") or "")
        self._init_save_copy_naming = save_copy_naming if save_copy_naming is not None else str(settings.value("save_copy_naming_pattern", "{stem}_edited"))
        self._init_save_copy_switch_view = save_copy_switch_view if save_copy_switch_view is not None else settings.value("save_copy_switch_view", True, type=bool)
        self._init_unsaved_edits_action = str(settings.value("unsaved_edits_action", "prompt"))

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(10)

        # Tab Widget
        self.tab_widget = QTabWidget(self)
        self.tabs = self.tab_widget  # Compatibility alias
        self.tab_widget.setFont(QFont("Segoe UI", 9))

        # -------------------------------------------------------------
        # Tab 1: General
        # -------------------------------------------------------------
        tab_general = QWidget()
        v_gen = QVBoxLayout(tab_general)
        v_gen.setContentsMargins(12, 12, 12, 12)
        v_gen.setSpacing(8)

        # Card 1: Navigation Pane
        grp_nav = QGroupBox("Navigation Pane", tab_general)
        v_nav_card = QVBoxLayout(grp_nav)
        v_nav_card.setContentsMargins(12, 8, 12, 8)
        v_nav_card.setSpacing(6)

        nav_grid = QGridLayout()
        nav_grid.setHorizontalSpacing(24)
        nav_grid.setVerticalSpacing(6)

        self.chk_show_dates = QCheckBox("Show Date taken", grp_nav)
        self.chk_show_dates.setChecked(show_dates)
        self.chk_show_dates.setToolTip(
            "Shows or hides the Date taken tree in the left sidebar so you can browse photos by year and month."
        )
        nav_grid.addWidget(self.chk_show_dates, 0, 0)

        self.chk_show_tags = QCheckBox("Show Descriptive tags", grp_nav)
        self.chk_show_tags.setChecked(show_tags)
        self.chk_show_tags.setToolTip(
            "Shows or hides Descriptive tags in the left sidebar so you can filter photos by keyword."
        )
        nav_grid.addWidget(self.chk_show_tags, 0, 1)

        self.chk_show_people = QCheckBox("Show People", grp_nav)
        self.chk_show_people.setChecked(show_people)
        self.chk_show_people.setToolTip(
            "Shows or hides the People list in the left sidebar so you can view photos of each tagged person."
        )
        nav_grid.addWidget(self.chk_show_people, 1, 0)

        self.chk_show_ratings = QCheckBox("Show Ratings", grp_nav)
        self.chk_show_ratings.setChecked(show_ratings)
        self.chk_show_ratings.setToolTip(
            "Shows or hides star Ratings in the left sidebar so you can quickly find your favorite photos."
        )
        nav_grid.addWidget(self.chk_show_ratings, 1, 1)

        self.chk_show_places = QCheckBox("Show Places", grp_nav)
        self.chk_show_places.setChecked(show_places)
        self.chk_show_places.setToolTip(
            "Shows or hides Places in the left sidebar so you can browse photos grouped by GPS location."
        )
        nav_grid.addWidget(self.chk_show_places, 2, 0)

        self.chk_show_albums = QCheckBox("Show Albums", grp_nav)
        self.chk_show_albums.setChecked(show_albums)
        self.chk_show_albums.setToolTip(
            "Shows or hides virtual Albums in the left sidebar for quick access to custom photo collections."
        )
        nav_grid.addWidget(self.chk_show_albums, 2, 1)

        self.chk_show_cameras = QCheckBox("Show Cameras", grp_nav)
        self.chk_show_cameras.setChecked(show_cameras)
        self.chk_show_cameras.setToolTip(
            "Shows or hides Cameras in the left sidebar so you can filter photos by camera or phone model (uses EXIF metadata)."
        )
        nav_grid.addWidget(self.chk_show_cameras, 3, 0)

        self.chk_show_subjects = QCheckBox("Show Subjects", grp_nav)
        self.chk_show_subjects.setChecked(show_subjects)
        self.chk_show_subjects.setToolTip(
            "Adds a Subjects section to the sidebar to browse photos by scene or topic, like pets, food, or landscapes (requires the optional MobileCLIP-S1 add-on)."
        )
        self._semantic_prompted_in_dialog: bool = False
        self.chk_show_subjects.clicked.connect(self._on_show_subjects_clicked)
        nav_grid.addWidget(self.chk_show_subjects, 3, 1)

        v_nav_card.addLayout(nav_grid)
        v_gen.addWidget(grp_nav)

        # Card 2: Appearance
        grp_appear = QGroupBox("Appearance", tab_general)
        v_appear = QVBoxLayout(grp_appear)
        v_appear.setContentsMargins(12, 8, 12, 8)
        v_appear.setSpacing(6)

        h_theme = QHBoxLayout()
        lbl_theme = QLabel("Visual theme:", grp_appear)
        lbl_theme.setFixedWidth(85)
        self.cmb_theme = QComboBox(grp_appear)
        self.cmb_theme.addItem("Classic Aero", "wlpg_aero")
        self.cmb_theme.addItem("Modern Fluent", "modern")
        self.cmb_theme.addItem("Dark Studio", "dark")
        self.cmb_theme.addItem("Dark Modern", "dark_modern")
        self.cmb_theme.setToolTip(
            "Changes the overall look and color scheme of Photo Gallery (Light Aero, Light Modern, Dark Studio, or Dark Modern)."
        )
        t_idx = self.cmb_theme.findData(current_theme)
        if t_idx >= 0:
            self.cmb_theme.setCurrentIndex(t_idx)
        h_theme.addWidget(lbl_theme)
        h_theme.addWidget(self.cmb_theme, 1)
        v_appear.addLayout(h_theme)

        h_icon_theme = QHBoxLayout()
        lbl_icon_theme = QLabel("Icon style:", grp_appear)
        lbl_icon_theme.setFixedWidth(85)
        self.cmb_icon_theme = QComboBox(grp_appear)
        self.cmb_icon_theme.addItem("Classic Aero (Colourful)", "wlpg_aero")
        self.cmb_icon_theme.addItem("Microsoft Fluent UI (Windows 11)", "fluent")
        self.cmb_icon_theme.addItem("Modern Minimalist", "minimal")
        self.cmb_icon_theme.setToolTip(
            "Changes the ribbon and toolbar icon set to match Classic Aero, Windows 11 Fluent, or Minimalist styles."
        )
        i_idx = self.cmb_icon_theme.findData(icon_theme)
        if i_idx >= 0:
            self.cmb_icon_theme.setCurrentIndex(i_idx)
        h_icon_theme.addWidget(lbl_icon_theme)
        h_icon_theme.addWidget(self.cmb_icon_theme, 1)
        v_appear.addLayout(h_icon_theme)
        v_gen.addWidget(grp_appear)

        # Card 3: People & File Metadata
        grp_meta = QGroupBox("People && File Metadata", tab_general)
        v_meta = QVBoxLayout(grp_meta)
        v_meta.setContentsMargins(12, 8, 12, 8)
        v_meta.setSpacing(6)

        h_face_row = QHBoxLayout()
        h_face_row.setSpacing(8)
        self.chk_find_people = QCheckBox("Find people in your photos", grp_meta)
        self.chk_find_people.setChecked(find_people_enabled)
        self.chk_find_people.setToolTip(
            "Automatically detects faces in your photos in the background so you can tag and browse by person."
        )
        h_face_row.addWidget(self.chk_find_people)
        h_face_row.addStretch(1)

        self.btn_configure_face = QPushButton("Face Recognition Settings...", grp_meta)
        self.btn_configure_face.setToolTip(
            "Opens the Face Recognition tab to adjust detection accuracy, download AI models, or rescan photos."
        )
        self.btn_configure_face.clicked.connect(lambda: self.tab_widget.setCurrentWidget(self.face_tab))
        h_face_row.addWidget(self.btn_configure_face)
        v_meta.addLayout(h_face_row)

        from src.core.exiftool_service import ExifToolService

        self.chk_write_to_files = QCheckBox(
            "Write metadata to files", grp_meta
        )
        self.chk_write_to_files.setChecked(not pause_write_back)
        if ExifToolService.is_available():
            self.chk_write_to_files.setToolTip(
                "Embeds in JPEG, PNG, WebP (plus HEIC, TIFF, DNG, MP4/MOV via ExifTool) "
                "without touching the picture. BMP, GIF, AVI, MKV, and WMV stay cleanly in your local catalog."
            )
        else:
            self.chk_write_to_files.setToolTip(
                "Losslessly embeds ratings, captions, tags, confirmed people, and geotags directly inside JPEG, PNG, and WebP files "
                "(preserving Lightroom, digiKam, and Windows compatibility) without touching the picture. Metadata for BMP, GIF, HEIC, TIFF, "
                "and video files stays cleanly in your local catalog with zero .xmp sidecar clutter."
            )
        v_meta.addWidget(self.chk_write_to_files)
        self.chk_pause_write_back = self.chk_write_to_files

        self.chk_write_raw_sidecars = QCheckBox(
            "Also create .xmp sidecar files for Camera RAW files", grp_meta
        )
        self.chk_write_raw_sidecars.setChecked(
            QSettings("PhotoGallery64", "PhotoGallery64").value("metadata/write_raw_sidecars", False, type=bool)
        )
        self.chk_write_raw_sidecars.setEnabled(self.chk_write_to_files.isChecked())
        self.chk_write_raw_sidecars.setStyleSheet("padding-left: 20px;")
        self.chk_write_raw_sidecars.setToolTip(
            "Off by default so your folders stay clean. Turn on to save ratings, tags, captions, "
            "and people for RAW files (.dng, .raf, .cr3, .nef, .arw, etc.) into .xmp sidecar files "
            "for Lightroom or darktable."
        )
        self.chk_write_to_files.toggled.connect(self.chk_write_raw_sidecars.setEnabled)
        v_meta.addWidget(self.chk_write_raw_sidecars)

        self.lbl_safe_hint = QLabel(
            "When unchecked (default), all metadata is safely saved to the local catalog database "
            "without modifying files on disk. BMP, GIF, HEIC, and TIFF images and videos "
            "never create .xmp sidecars.",
            grp_meta,
        )
        self.lbl_safe_hint.setWordWrap(True)
        self.lbl_safe_hint.setStyleSheet(
            f"font-size: 8.5pt; padding-left: 20px; color: {'#94A3B8' if self._is_dark else '#55687D'};"
        )
        v_meta.addWidget(self.lbl_safe_hint)
        v_gen.insertWidget(0, grp_meta)

        # Card 4: Updates
        from src.version import (
            AUTO_UPDATE_CHECK_KEY,
            get_update_check_frequency,
        )

        grp_updates = QGroupBox("Updates", tab_general)
        v_upd = QVBoxLayout(grp_updates)
        v_upd.setContentsMargins(12, 8, 12, 8)
        v_upd.setSpacing(6)

        h_upd = QHBoxLayout()
        h_upd.setSpacing(10)

        self.chk_auto_check_updates = QCheckBox(
            "Automatically check for updates on startup", grp_updates
        )
        self.chk_auto_check_updates.setChecked(
            QSettings("PhotoGallery64", "PhotoGallery64").value(AUTO_UPDATE_CHECK_KEY, True, type=bool)
        )
        self.chk_auto_check_updates.setToolTip(
            "Checks for newer releases after launch on the chosen schedule and shows a quiet link in the status bar—no usage data is ever sent (queries GitHub Releases API)."
        )
        h_upd.addWidget(self.chk_auto_check_updates)
        h_upd.addStretch(1)

        lbl_upd_freq = QLabel("Frequency:", grp_updates)
        h_upd.addWidget(lbl_upd_freq)

        self.cmb_update_frequency = QComboBox(grp_updates)
        self.cmb_update_frequency.addItem("Once per day", "daily")
        self.cmb_update_frequency.addItem("Once per week", "weekly")
        self.cmb_update_frequency.addItem("Once per month", "monthly")
        cur_freq = get_update_check_frequency()
        freq_idx = self.cmb_update_frequency.findData(cur_freq)
        self.cmb_update_frequency.setCurrentIndex(freq_idx if freq_idx >= 0 else 1)
        self.cmb_update_frequency.setEnabled(self.chk_auto_check_updates.isChecked())
        self.cmb_update_frequency.setToolTip(
            "Choose how often Photo Gallery checks for updates when starting up (default: once per week)."
        )
        self.chk_auto_check_updates.toggled.connect(self.cmb_update_frequency.setEnabled)
        h_upd.addWidget(self.cmb_update_frequency)

        v_upd.addLayout(h_upd)
        v_gen.addWidget(grp_updates)

        # Card 5: First-Run Setup Wizard re-run
        self.rerun_setup_requested: bool = False
        h_setup = QHBoxLayout()
        h_setup.setContentsMargins(2, 4, 2, 0)
        lbl_setup_hint = QLabel("Want to revisit theme, folders, file safety, or face recognition setup?", tab_general)
        lbl_setup_hint.setStyleSheet(
            f"font-size: 8.5pt; color: {'#94A3B8' if self._is_dark else '#55687D'};"
        )
        h_setup.addWidget(lbl_setup_hint, 1)
        self.btn_rerun_setup = QPushButton("Re-run Setup Wizard...", tab_general)
        self.btn_rerun_setup.setToolTip(
            "Opens the 3-step welcome wizard to review your theme, watched folders, metadata write-back, and face recognition choices."
        )
        def _req_rerun_setup() -> None:
            self.rerun_setup_requested = True
            self.accept()
        self.btn_rerun_setup.clicked.connect(_req_rerun_setup)
        h_setup.addWidget(self.btn_rerun_setup)
        v_gen.addLayout(h_setup)

        v_gen.addStretch(1)

        self.tab_widget.addTab(tab_general, "General")
        self.general_tab = tab_general

        # -------------------------------------------------------------
        # Tab 2: Face Recognition
        # -------------------------------------------------------------
        from src.ui.options_dialog import FaceRecognitionOptionsTab

        self.face_tab = FaceRecognitionOptionsTab(engine=self.engine, parent=self)
        self.face_tab.purge_rescan_requested.connect(self._on_face_purge_rescan)
        self.face_tab.fast_rematch_requested.connect(self._on_face_fast_rematch)
        self.face_tab.heal_faces_requested.connect(self._on_face_heal_requested)
        self.face_tab.rescan_unscanned_requested.connect(self._on_face_rescan_unscanned)
        self.tab_widget.addTab(self.face_tab, "Face Recognition")

        # -------------------------------------------------------------
        # Tab 3: Import
        # -------------------------------------------------------------
        tab_import = QWidget()
        v_imp = QVBoxLayout(tab_import)
        v_imp.setContentsMargins(14, 14, 14, 14)
        v_imp.setSpacing(10)

        imp_settings = QSettings("PhotoGallery64", "ImportWizard")

        imp_group = QGroupBox("Cameras, Phones, SD Cards && USB Drives", tab_import)
        self.imp_frame = imp_group
        imp_frame_layout = QVBoxLayout(imp_group)
        imp_frame_layout.setContentsMargins(12, 10, 12, 10)
        imp_frame_layout.setSpacing(8)

        # Import to row
        h_to = QHBoxLayout()
        lbl_to = QLabel("Import to:", imp_group)
        lbl_to.setFixedWidth(105)
        self.cmb_import_dest = QComboBox(imp_group)
        from src.utils.paths import get_user_pictures_dir
        pics_dir = str(get_user_pictures_dir())
        docs_dir = str(Path.home() / "Documents")
        self.cmb_import_dest.addItem("Pictures", pics_dir)
        self.cmb_import_dest.addItem("Documents", docs_dir)
        saved_dest = str(imp_settings.value("dest_root", pics_dir) or pics_dir)
        dest_idx = self.cmb_import_dest.findData(saved_dest)
        if dest_idx < 0 and saved_dest:
            self.cmb_import_dest.addItem(Path(saved_dest).name or saved_dest, saved_dest)
            dest_idx = self.cmb_import_dest.count() - 1
        if dest_idx >= 0:
            self.cmb_import_dest.setCurrentIndex(dest_idx)
        self.cmb_import_dest.setToolTip(
            "Default base folder where photos and videos imported from cameras, phones, SD cards, or USB drives are saved."
        )
        self.btn_browse_dest = QPushButton("Browse...", imp_group)
        self.btn_browse_dest.setFixedWidth(80)
        self.btn_browse_dest.setToolTip("Browse for a custom destination folder for imported media.")
        self.btn_browse_dest.clicked.connect(self._on_browse_import_dest)
        h_to.addWidget(lbl_to)
        h_to.addWidget(self.cmb_import_dest, 1)
        h_to.addWidget(self.btn_browse_dest)
        imp_frame_layout.addLayout(h_to)

        # Folder structure row (matches ImportFromDeviceDialog.SUBFOLDER_TEMPLATES)
        h_fn = QHBoxLayout()
        lbl_fn = QLabel("Folder structure:", imp_group)
        lbl_fn.setFixedWidth(105)
        self.cmb_folder_naming = QComboBox(imp_group)
        self.cmb_folder_naming.addItems([
            "YYYY \\ YYYY-MM-DD [Event Name]",
            "YYYY \\ YYYY_MM [Event Name]",
            "YYYY-MM-DD [Event Name]",
            "Single Folder (No date subfolders)",
        ])
        saved_sub = int(imp_settings.value("subfolder_template", 0) or 0)
        self.cmb_folder_naming.setCurrentIndex(max(0, min(saved_sub, self.cmb_folder_naming.count() - 1)))
        self.cmb_folder_naming.setToolTip(
            "Default subfolder structure used by the Import Wizard when organizing new imports."
        )
        self.cmb_folder_naming.currentIndexChanged.connect(self._update_import_example)
        h_fn.addWidget(lbl_fn)
        h_fn.addWidget(self.cmb_folder_naming, 1)
        imp_frame_layout.addLayout(h_fn)

        # File naming row (matches ImportFromDeviceDialog.RENAMING_TEMPLATES)
        h_fin = QHBoxLayout()
        lbl_fin = QLabel("File naming:", imp_group)
        lbl_fin.setFixedWidth(105)
        self.cmb_file_naming = QComboBox(imp_group)
        self.cmb_file_naming.addItems([
            "Keep original filename (IMG_1234.jpg)",
            "Date & Time taken (YYYY-MM-DD HH.MM.SS.jpg)",
        ])
        saved_ren = int(imp_settings.value("renaming_template", 0) or 0)
        self.cmb_file_naming.setCurrentIndex(max(0, min(saved_ren, self.cmb_file_naming.count() - 1)))
        self.cmb_file_naming.setToolTip(
            "Keep the original camera/phone filename or rename files by date and time taken."
        )
        self.cmb_file_naming.currentIndexChanged.connect(self._update_import_example)
        h_fin.addWidget(lbl_fin)
        h_fin.addWidget(self.cmb_file_naming, 1)
        imp_frame_layout.addLayout(h_fin)

        # Live Example label
        h_ex = QHBoxLayout()
        lbl_ex_title = QLabel("Example:", imp_group)
        lbl_ex_title.setFixedWidth(105)
        self.lbl_import_example = QLabel("", imp_group)
        h_ex.addWidget(lbl_ex_title)
        h_ex.addWidget(self.lbl_import_example, 1)
        imp_frame_layout.addLayout(h_ex)

        # Import behaviour checkboxes
        self.chk_skip_duplicates = QCheckBox(
            "Automatically skip duplicates already in library", imp_group
        )
        self.chk_skip_duplicates.setChecked(imp_settings.value("skip_duplicates", True, type=bool))
        self.chk_skip_duplicates.setToolTip(
            "Pre-unchecks files on your device that already match an existing photo or video in your catalog."
        )

        self.chk_open_after_import = QCheckBox(
            "Open imported folder after import finishes", imp_group
        )
        self.chk_open_after_import.setChecked(imp_settings.value("open_after_import", True, type=bool))
        self.chk_open_after_import.setToolTip(
            "Automatically navigates to the newly imported folder once copying finishes."
        )

        self.chk_delete_after_import = QCheckBox(
            "Delete original files from device after verifying import", imp_group
        )
        self.chk_delete_after_import.setChecked(imp_settings.value("delete_source", False, type=bool))
        self.chk_delete_after_import.setToolTip(
            "Removes files from the camera, SD card, or USB drive only after each copy is verified on disk."
        )

        imp_frame_layout.addWidget(self.chk_skip_duplicates)
        imp_frame_layout.addWidget(self.chk_open_after_import)
        imp_frame_layout.addWidget(self.chk_delete_after_import)

        h_imp_footer = QHBoxLayout()
        h_imp_footer.addStretch(1)
        self.btn_restore_import_defaults = QPushButton("Restore defaults", imp_group)
        self.btn_restore_import_defaults.setIcon(make_wlpg_icon("restore", 14))
        self.btn_restore_import_defaults.setIconSize(QSize(14, 14))
        self.btn_restore_import_defaults.setMinimumWidth(134)
        self.btn_restore_import_defaults.setToolTip(
            "Resets all device import folder, naming, and checkbox defaults."
        )
        self.btn_restore_import_defaults.clicked.connect(self._restore_import_defaults)
        h_imp_footer.addWidget(self.btn_restore_import_defaults)
        imp_frame_layout.addLayout(h_imp_footer)

        self._update_import_example()
        v_imp.addWidget(imp_group)

        # Legacy Photo Manager Metadata Import (Google Picasa)
        picasa_group = QGroupBox("Import from Other Photo Managers", tab_import)
        picasa_lay = QVBoxLayout(picasa_group)
        picasa_lay.setSpacing(6)
        lbl_picasa = QLabel(
            "Bring in starred photos, captions, tags, people, and albums from Google Picasa folders (and subfolders).",
            picasa_group,
        )
        lbl_picasa.setWordWrap(True)
        picasa_lay.addWidget(lbl_picasa)
        picasa_btn_row = QHBoxLayout()
        picasa_btn_row.setSpacing(8)
        self.btn_import_picasa = QPushButton("Import Picasa Metadata...", picasa_group)
        self.btn_import_picasa.setMinimumWidth(175)
        self.btn_import_picasa.setToolTip(
            "Brings in stars, captions, tags, people, and albums from Google Picasa folders so you don't lose past organization (reads .picasa.ini files)."
        )
        self.btn_import_picasa.clicked.connect(self.picasa_import_requested.emit)
        picasa_btn_row.addWidget(self.btn_import_picasa)
        self.btn_view_picasa_folders = QPushButton("View Picasa Folders...", picasa_group)
        self.btn_view_picasa_folders.setMinimumWidth(160)
        self.btn_view_picasa_folders.setToolTip(
            "Lists all library folders that contain Picasa metadata so you can check import status or import individual folders."
        )
        self.btn_view_picasa_folders.clicked.connect(self.picasa_folders_requested.emit)
        picasa_btn_row.addWidget(self.btn_view_picasa_folders)
        picasa_btn_row.addStretch(1)
        picasa_lay.addLayout(picasa_btn_row)
        v_imp.addWidget(picasa_group)

        v_imp.addStretch(1)

        self.tab_widget.addTab(tab_import, "Import")
        self.import_tab = tab_import

        # -------------------------------------------------------------
        # Tab 3: Originals (docs: screenshot 4)
        # -------------------------------------------------------------
        # Tab 4: Save & Originals (merged from Originals + Save)
        # -------------------------------------------------------------
        tab_save_scroll = QScrollArea()
        tab_save_scroll.setFrameShape(QFrame.NoFrame)
        tab_save_scroll.setWidgetResizable(True)
        tab_save_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        tab_edit = QWidget()
        tab_edit.setObjectName("saveScrollContent")
        tab_edit.setStyleSheet("#saveScrollContent { background: transparent; border: none; }")
        v_edit = QVBoxLayout(tab_edit)
        v_edit.setContentsMargins(14, 14, 14, 14)
        v_edit.setSpacing(12)

        # JPEG quality group
        self.grp_jpeg = QGroupBox(f"JPEG quality: {jpeg_quality}%", tab_edit)
        v_jpeg = QVBoxLayout(self.grp_jpeg)
        v_jpeg.setContentsMargins(12, 10, 12, 10)
        v_jpeg.setSpacing(8)

        lbl_jpeg_desc = QLabel(
            "JPEG files are compressed to save space and to make them\n"
            "faster to upload or email. The JPEG quality level controls how\n"
            "much compression is applied to the file. A higher value will\n"
            "result in a higher quality image and a larger file size.",
            self.grp_jpeg,
        )
        lbl_jpeg_desc.setWordWrap(True)
        v_jpeg.addWidget(lbl_jpeg_desc)

        self.slider_jpeg_quality = QSlider(Qt.Horizontal, self.grp_jpeg)
        self.slider_jpeg_quality.setRange(50, 100)
        self.slider_jpeg_quality.setValue(max(50, min(100, int(jpeg_quality))))
        self.slider_jpeg_quality.setTickPosition(QSlider.TicksBelow)
        self.slider_jpeg_quality.setTickInterval(10)
        self.slider_jpeg_quality.setToolTip(
            "Controls the balance between image sharpness and file size when saving edited JPEGs—around 90% is recommended for most photos."
        )
        self.slider_jpeg_quality.valueChanged.connect(self._on_jpeg_slider_changed)
        v_jpeg.addWidget(self.slider_jpeg_quality)

        h_labels = QHBoxLayout()
        lbl_low = QLabel("Low", self.grp_jpeg)
        lbl_high = QLabel("High", self.grp_jpeg)
        h_labels.addWidget(lbl_low)
        h_labels.addStretch(1)
        h_labels.addWidget(lbl_high)
        v_jpeg.addLayout(h_labels)

        v_edit.addWidget(self.grp_jpeg)

        # Save as copy settings group
        self.grp_save_copy = QGroupBox("Save as copy settings", tab_edit)
        v_copy = QVBoxLayout(self.grp_save_copy)
        v_copy.setContentsMargins(12, 10, 12, 10)
        v_copy.setSpacing(6)

        lbl_naming = QLabel("File naming format:", self.grp_save_copy)
        v_copy.addWidget(lbl_naming)

        self.cmb_save_naming = QComboBox(self.grp_save_copy)
        self.cmb_save_naming.addItem("Original name + _edited (e.g. photo_edited.jpg)", "{stem}_edited")
        self.cmb_save_naming.addItem("Original name + (edited) (e.g. photo (edited).jpg)", "{stem} (edited)")
        self.cmb_save_naming.addItem("Original name + _copy (e.g. photo_copy.jpg)", "{stem}_copy")
        self.cmb_save_naming.addItem("Original name + -edit (e.g. photo-edit.jpg)", "{stem}-edit")
        self.cmb_save_naming.setToolTip(
            "Sets the suffix added to the filename when you choose 'Save as copy' so the original file stays untouched."
        )
        v_copy.addWidget(self.cmb_save_naming)

        naming_idx = self.cmb_save_naming.findData(self._init_save_copy_naming)
        if naming_idx >= 0:
            self.cmb_save_naming.setCurrentIndex(naming_idx)

        v_copy.addSpacing(2)
        lbl_dest = QLabel("Destination folder:", self.grp_save_copy)
        v_copy.addWidget(lbl_dest)

        self.rad_save_orig = QRadioButton("Save to original photo's folder", self.grp_save_copy)
        self.rad_save_orig.setToolTip("Saves edited copies right next to the original photo in the same folder.")
        self.rad_save_custom = QRadioButton("Save to a specific folder:", self.grp_save_copy)
        self.rad_save_custom.setToolTip("Saves all edited copies into one dedicated folder of your choice.")
        self.rad_save_ask = QRadioButton("Ask each time", self.grp_save_copy)
        self.rad_save_ask.setToolTip(
            "Opens a Save dialog so you can pick the folder and filename every time you click 'Save as copy'."
        )

        if self._init_save_copy_location == "custom":
            self.rad_save_custom.setChecked(True)
        elif self._init_save_copy_location in ("ask", "prompt"):
            self.rad_save_ask.setChecked(True)
        else:
            self.rad_save_orig.setChecked(True)
        v_copy.addWidget(self.rad_save_orig)
        v_copy.addWidget(self.rad_save_custom)

        h_cust = QHBoxLayout()
        h_cust.setContentsMargins(20, 0, 0, 0)
        self.txt_save_custom_folder = QLineEdit(self.grp_save_copy)
        self.txt_save_custom_folder.setText(self._init_save_copy_custom_folder)
        self.txt_save_custom_folder.setEnabled(self.rad_save_custom.isChecked())
        self.txt_save_custom_folder.setToolTip(
            "Folder path where edited copies are saved when 'Save to a specific folder' is selected."
        )
        self.btn_browse_custom_folder = QPushButton("Browse...", self.grp_save_copy)
        self.btn_browse_custom_folder.setEnabled(self.rad_save_custom.isChecked())
        self.btn_browse_custom_folder.setToolTip("Choose the folder where edited copies will be saved.")
        self.btn_browse_custom_folder.clicked.connect(self._on_browse_save_copy_folder)
        self.rad_save_custom.toggled.connect(self.txt_save_custom_folder.setEnabled)
        self.rad_save_custom.toggled.connect(self.btn_browse_custom_folder.setEnabled)
        h_cust.addWidget(self.txt_save_custom_folder)
        h_cust.addWidget(self.btn_browse_custom_folder)
        v_copy.addLayout(h_cust)

        v_copy.addWidget(self.rad_save_ask)

        v_copy.addSpacing(2)
        self.chk_save_switch_view = QCheckBox("Switch to viewing the new copy after saving", self.grp_save_copy)
        self.chk_save_switch_view.setChecked(self._init_save_copy_switch_view)
        self.chk_save_switch_view.setToolTip(
            "Automatically jumps to the newly saved copy in the viewer so any further edits apply to the copy instead of the original."
        )
        v_copy.addWidget(self.chk_save_switch_view)

        v_edit.addWidget(self.grp_save_copy)

        # Unsaved edits confirmation
        self.grp_unsaved = QGroupBox("Unsaved edits confirmation", tab_edit)
        v_unsaved = QVBoxLayout(self.grp_unsaved)
        v_unsaved.setContentsMargins(10, 10, 10, 10)
        v_unsaved.setSpacing(6)

        self.lbl_unsaved_desc = QLabel(
            "When closing or navigating away from a photo with unsaved adjustments:",
            self.grp_unsaved,
        )
        self.lbl_unsaved_desc.setStyleSheet(
            f"color: {'#94A3B8' if self._is_dark else '#1E395B'}; font-size: 9pt;"
        )
        v_unsaved.addWidget(self.lbl_unsaved_desc)

        self.cmb_unsaved_action = QComboBox(self.grp_unsaved)
        self.cmb_unsaved_action.addItem("Prompt what to do each time", "prompt")
        self.cmb_unsaved_action.addItem("Automatically Save (Overwrite original)", "overwrite")
        self.cmb_unsaved_action.addItem("Automatically Save as copy", "copy")
        self.cmb_unsaved_action.addItem("Discard changes without asking", "discard")
        self.cmb_unsaved_action.setToolTip(
            "Chooses what happens if you close or switch away from a photo that still has unsaved edits."
        )

        cur_idx = self.cmb_unsaved_action.findData(self._init_unsaved_edits_action)
        if cur_idx >= 0:
            self.cmb_unsaved_action.setCurrentIndex(cur_idx)
        else:
            self.cmb_unsaved_action.setCurrentIndex(0)
        v_unsaved.addWidget(self.cmb_unsaved_action)

        v_edit.addWidget(self.grp_unsaved)

        orig_group = QGroupBox("Original photos", tab_edit)
        orig_layout = QVBoxLayout(orig_group)
        orig_layout.setContentsMargins(12, 10, 12, 10)
        orig_layout.setSpacing(8)
        lbl_orig_desc = QLabel(
            "Edited photos keep untouched pre-edit copies inside .OriginalFiles so you can revert later. Clean up expired copies below to free disk space.",
            orig_group,
        )
        lbl_orig_desc.setWordWrap(True)
        orig_layout.addWidget(lbl_orig_desc)

        self.lbl_go_orig = QLabel(
            f"<a href='open_originals' style='color: {'#60A5FA' if self._is_dark else '#0066CC'}; text-decoration: underline;'>Go to original photos folder</a>",
            orig_group,
        )
        self.lbl_go_orig.setOpenExternalLinks(False)
        self.lbl_go_orig.setToolTip(
            "Opens the hidden backup folder where untouched pre-edit copies of your photos are kept (.OriginalFiles)."
        )
        self.lbl_go_orig.linkActivated.connect(self._on_open_originals_link)
        orig_layout.addWidget(self.lbl_go_orig)

        h_ret_row = QHBoxLayout()
        h_ret_row.setSpacing(10)
        h_ret_row.addWidget(QLabel("Move originals to Recycle Bin after:", orig_group))
        self.cmb_retention = QComboBox(orig_group)
        self.cmb_retention.setMinimumWidth(160)
        for _rlbl, _rdays in (("Never", 99999), ("One day", 1), ("One week", 7), ("One month", 30), ("Six months", 180), ("One year", 365)):
            self.cmb_retention.addItem(_rlbl, _rdays)
        self.cmb_retention.setToolTip(
            "Automatically cleans up old pre-edit backups after this time to save drive space; choose 'Never' to keep revert originals indefinitely."
        )
        best_idx = 4
        for i in range(self.cmb_retention.count()):
            if self.cmb_retention.itemData(i) == retention_days:
                best_idx = i
                break
        self.cmb_retention.setCurrentIndex(best_idx)
        self.cmb_retention.currentIndexChanged.connect(self._on_retention_cmb_changed)
        h_ret_row.addWidget(self.cmb_retention)
        h_ret_row.addStretch(1)
        orig_layout.addLayout(h_ret_row)

        h_prune_row = QHBoxLayout()
        h_prune_row.setSpacing(10)
        self.btn_prune_backups = QPushButton("Clean Up Edit Originals", orig_group)
        self.btn_prune_backups.setToolTip(
            "Immediately removes expired pre-edit copies inside .OriginalFiles past your retention period (does not affect catalog backups)."
        )
        self.btn_prune_backups.clicked.connect(self._on_prune_clicked)
        h_prune_row.addWidget(self.btn_prune_backups)
        h_prune_row.addStretch(1)
        orig_layout.addLayout(h_prune_row)

        self.lbl_orig_status = QLabel("", orig_group)
        self.lbl_orig_status.setWordWrap(True)
        self.lbl_orig_status.setStyleSheet("color: #3B82F6; font-weight: 600;")
        self.lbl_orig_status.setVisible(False)
        orig_layout.addWidget(self.lbl_orig_status)
        v_edit.addWidget(orig_group)

        self.spin_retention = QSpinBox(tab_edit)
        self.spin_retention.setRange(1, 99999)
        self.spin_retention.setValue(max(1, int(retention_days)))
        self.spin_retention.setVisible(False)
        self.spin_retention.valueChanged.connect(self._on_spin_retention_changed)
        v_edit.addWidget(self.spin_retention)
        v_edit.addStretch(1)

        tab_save_scroll.setWidget(tab_edit)
        self.tab_widget.addTab(tab_save_scroll, "Save && Originals")
        self.save_tab = tab_save_scroll
        self.edit_tab = tab_save_scroll
        self.originals_tab = tab_save_scroll

        # -------------------------------------------------------------
        # Tab 5: Unified Add-ons (Scrollable Optional AI & OCR Models)
        # -------------------------------------------------------------
        tab_ai_scroll = QScrollArea()
        tab_ai_scroll.setFrameShape(QFrame.NoFrame)
        tab_ai_scroll.setWidgetResizable(True)
        tab_ai_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        tab_ai = QWidget()
        tab_ai.setObjectName("addonsScrollContent")
        tab_ai.setStyleSheet("#addonsScrollContent { background: transparent; border: none; }")
        v_ai = QVBoxLayout(tab_ai)
        v_ai.setContentsMargins(14, 12, 14, 12)
        v_ai.setSpacing(9)

        self.lbl_ai_intro = QLabel(
            "Manage optional offline AI and text-recognition (OCR) add-ons from one place. Everything runs locally on your PC and can be uninstalled anytime.",
            tab_ai,
        )
        self.lbl_ai_intro.setWordWrap(True)
        self.lbl_ai_intro.setStyleSheet(
            f"color: {'#94A3B8' if self._is_dark else '#55687D'}; font-size: 8.5pt;"
        )
        v_ai.addWidget(self.lbl_ai_intro)

        from src.ui.options_dialog import build_face_addon_card
        v_ai.addWidget(build_face_addon_card(self, tab_ai))

        # 1. AI Neural Inpainting (LaMa)
        grp_lama = QGroupBox("AI Neural Inpainting (LaMa)", tab_ai)
        v_lama = QVBoxLayout(grp_lama)
        v_lama.setContentsMargins(12, 8, 12, 8)
        v_lama.setSpacing(6)
        self.lbl_lama_desc = QLabel(
            "Upgrades Object Eraser, Crop AI Expand, Panorama edge fill, and 3D Cinematic background fill for cleaner results; uses the built-in filler if not installed (optional offline LaMa model, ~208 MB).",
            grp_lama,
        )
        self.lbl_lama_desc.setWordWrap(True)
        self.lbl_lama_desc.setStyleSheet(
            f"color: {'#94A3B8' if self._is_dark else '#55687D'}; font-size: 8.5pt;"
        )
        v_lama.addWidget(self.lbl_lama_desc)

        self.lbl_opt_lama_status = QLabel("Checking status...", grp_lama)
        self.lbl_opt_lama_status.setWordWrap(True)
        v_lama.addWidget(self.lbl_opt_lama_status)

        self.chk_opt_lama_enabled = QCheckBox(
            "Use AI Object Eraser (LaMa) when installed", grp_lama
        )
        self.chk_opt_lama_enabled.setToolTip(
            "Uses the high-quality AI model to fill erased areas seamlessly; uncheck to switch back to the faster built-in filler without uninstalling."
        )
        self.chk_opt_lama_enabled.toggled.connect(self._on_opt_lama_enabled_toggled)
        v_lama.addWidget(self.chk_opt_lama_enabled)

        lama_btn_row = QHBoxLayout()
        self.btn_opt_lama_download = QPushButton("Download AI Object Eraser", grp_lama)
        self.btn_opt_lama_download.setToolTip(
            "Downloads the offline AI fill model for cleaner object removal, Crop AI Expand, and panorama edge fill (LaMa ONNX, ~208 MB)."
        )
        self.btn_opt_lama_uninstall = QPushButton("Uninstall Model", grp_lama)
        self.btn_opt_lama_uninstall.setToolTip(
            "Removes the downloaded AI fill model to free ~208 MB; editing tools will fall back to the built-in filler."
        )
        self.btn_opt_lama_download.clicked.connect(self._on_opt_lama_download)
        self.btn_opt_lama_uninstall.clicked.connect(self._on_opt_lama_uninstall)
        lama_btn_row.addWidget(self.btn_opt_lama_download)
        lama_btn_row.addWidget(self.btn_opt_lama_uninstall)
        lama_btn_row.addStretch(1)
        v_lama.addLayout(lama_btn_row)
        v_ai.addWidget(grp_lama)

        # 2. Offline Text Recognition (OCR)
        grp_ocr = QGroupBox("Offline Text Recognition (OCR)", tab_ai)
        v_ocr = QVBoxLayout(grp_ocr)
        v_ocr.setContentsMargins(12, 8, 12, 8)
        v_ocr.setSpacing(6)
        self.lbl_ocr_desc = QLabel(
            "• Windows Native OCR: Built into Windows 10/11 — zero download and best for photos (used first by Auto).\n"
            "• RapidOCR: Self-contained offline AI text reader downloaded to your PC (~15 MB).\n"
            "• Tesseract OCR: Uses an existing external installation on your PC if present (tesseract.exe).",
            grp_ocr,
        )
        self.lbl_ocr_desc.setWordWrap(True)
        self.lbl_ocr_desc.setStyleSheet(
            f"color: {'#94A3B8' if self._is_dark else '#55687D'}; font-size: 8.5pt;"
        )
        v_ocr.addWidget(self.lbl_ocr_desc)

        self.lbl_opt_ocr_status = QLabel("Detecting OCR engine...", grp_ocr)
        self.lbl_opt_ocr_status.setWordWrap(True)
        self.lbl_opt_ocr_status.setStyleSheet("font-weight: 600;")
        v_ocr.addWidget(self.lbl_opt_ocr_status)

        ocr_engine_row = QHBoxLayout()
        ocr_engine_row.addWidget(QLabel("Preferred Engine:", grp_ocr))
        self.cmb_opt_ocr_backend = QComboBox(grp_ocr)
        self.cmb_opt_ocr_backend.addItem("Auto (Recommended)", "auto")
        self.cmb_opt_ocr_backend.addItem("Windows Native OCR (WinRT)", "windows_media_ocr")
        self.cmb_opt_ocr_backend.addItem("RapidOCR (ONNX)", "rapidocr")
        self.cmb_opt_ocr_backend.addItem("Tesseract OCR", "pytesseract")
        self.cmb_opt_ocr_backend.setToolTip(
            "Chooses which offline engine reads text inside photos for searching and copying text; 'Auto' uses Windows Native OCR first with no download needed."
        )
        self.cmb_opt_ocr_backend.currentIndexChanged.connect(self._on_opt_ocr_backend_changed)
        ocr_engine_row.addWidget(self.cmb_opt_ocr_backend, 1)
        self.btn_opt_rescan_ocr = QPushButton("Re-scan All OCR...", grp_ocr)
        self.btn_opt_rescan_ocr.setToolTip(
            "Re-reads text across all OCR-enabled folders using the currently selected engine—useful after switching engines or installing RapidOCR."
        )
        self.btn_opt_rescan_ocr.clicked.connect(self._on_opt_rescan_ocr)
        ocr_engine_row.addWidget(self.btn_opt_rescan_ocr)
        v_ocr.addLayout(ocr_engine_row)

        self.lbl_opt_rapid_status = QLabel("RapidOCR Add-on: Checking...", grp_ocr)
        self.lbl_opt_rapid_status.setWordWrap(True)
        v_ocr.addWidget(self.lbl_opt_rapid_status)

        rapid_dl_row = QHBoxLayout()
        self.btn_opt_rapid_download = QPushButton("Download RapidOCR (~15 MB)", grp_ocr)
        self.btn_opt_rapid_download.setToolTip(
            "Downloads a lightweight offline text-recognition model as an alternative to Windows Native OCR (RapidOCR ONNX, ~15 MB)."
        )
        self.btn_opt_rapid_uninstall = QPushButton("Uninstall RapidOCR", grp_ocr)
        self.btn_opt_rapid_uninstall.setToolTip(
            "Removes the RapidOCR model files from your PC; Photo Gallery will fall back to Windows Native OCR."
        )
        self.btn_opt_rapid_download.clicked.connect(self._on_opt_rapid_download)
        self.btn_opt_rapid_uninstall.clicked.connect(self._on_opt_rapid_uninstall)
        rapid_dl_row.addWidget(self.btn_opt_rapid_download)
        rapid_dl_row.addWidget(self.btn_opt_rapid_uninstall)
        rapid_dl_row.addStretch(1)
        v_ocr.addLayout(rapid_dl_row)

        rapid_row = QHBoxLayout()
        rapid_lbl = QLabel("RapidOCR Folder:", grp_ocr)
        rapid_lbl.setMinimumWidth(105)
        rapid_row.addWidget(rapid_lbl)
        self.txt_opt_rapid_dir = QLabel("Default (AppData)", grp_ocr)
        self.txt_opt_rapid_dir.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.txt_opt_rapid_dir.setStyleSheet(
            f"color: {'#CBD5E1' if self._is_dark else '#475569'}; font-size: 8.5pt;"
        )
        self.txt_opt_rapid_dir.setWordWrap(True)
        self.btn_opt_browse_rapid = QPushButton("Browse...", grp_ocr)
        self.btn_opt_browse_rapid.setToolTip(
            "Lets you point Photo Gallery to an existing folder of RapidOCR model files instead of downloading them again (requires *det*.onnx and *rec*.onnx)."
        )
        self.btn_opt_reset_rapid = QPushButton("Reset", grp_ocr)
        self.btn_opt_reset_rapid.setToolTip("Switches back to the default RapidOCR folder inside AppData.")
        self.btn_opt_browse_rapid.clicked.connect(self._on_opt_browse_rapidocr)
        self.btn_opt_reset_rapid.clicked.connect(self._on_opt_reset_rapidocr)
        rapid_row.addWidget(self.txt_opt_rapid_dir, 1)
        rapid_row.addWidget(self.btn_opt_browse_rapid)
        rapid_row.addWidget(self.btn_opt_reset_rapid)
        v_ocr.addLayout(rapid_row)

        tess_row = QHBoxLayout()
        tess_lbl = QLabel("Tesseract (.exe):", grp_ocr)
        tess_lbl.setMinimumWidth(105)
        tess_row.addWidget(tess_lbl)
        self.txt_opt_tesseract_path = QLabel("Not detected", grp_ocr)
        self.txt_opt_tesseract_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.txt_opt_tesseract_path.setStyleSheet(
            f"color: {'#CBD5E1' if self._is_dark else '#475569'}; font-size: 8.5pt;"
        )
        self.txt_opt_tesseract_path.setWordWrap(True)
        self.btn_opt_browse_tess = QPushButton("Browse...", grp_ocr)
        self.btn_opt_browse_tess.setToolTip("Manually locate tesseract.exe on your PC if it is installed in a custom folder.")
        self.btn_opt_detect_tess = QPushButton("Auto-Detect", grp_ocr)
        self.btn_opt_detect_tess.setToolTip("Scans your PATH and Program Files folders to find tesseract.exe automatically.")
        self.btn_opt_browse_tess.clicked.connect(self._on_opt_browse_tesseract)
        self.btn_opt_detect_tess.clicked.connect(self._on_opt_detect_tesseract)
        tess_row.addWidget(self.txt_opt_tesseract_path, 1)
        tess_row.addWidget(self.btn_opt_browse_tess)
        tess_row.addWidget(self.btn_opt_detect_tess)
        v_ocr.addLayout(tess_row)

        v_ai.addWidget(grp_ocr)

        # Group 3: Optional Semantic Search & Subjects (MobileCLIP2-S2 ONNX ~162 MB)
        grp_sem = QGroupBox("Semantic Search && Subjects (MobileCLIP2-S2 ONNX)", tab_ai)
        v_sem = QVBoxLayout(grp_sem)
        v_sem.setContentsMargins(12, 8, 12, 8)
        v_sem.setSpacing(6)
        self.lbl_sem_desc = QLabel(
            "Lets you search photos in plain English (like 'dog on beach') and enables the Subjects sidebar; runs completely offline on cached thumbnails (MobileCLIP2-S2 ONNX, ~162 MB).",
            grp_sem,
        )
        self.lbl_sem_desc.setWordWrap(True)
        self.lbl_sem_desc.setStyleSheet(
            f"color: {'#94A3B8' if self._is_dark else '#55687D'}; font-size: 8.5pt;"
        )
        v_sem.addWidget(self.lbl_sem_desc)

        self.lbl_opt_semantic_status = QLabel("Checking MobileCLIP2-S2 add-on...", grp_sem)
        self.lbl_opt_semantic_status.setWordWrap(True)
        self.lbl_opt_semantic_status.setStyleSheet("font-weight: 600;")
        v_sem.addWidget(self.lbl_opt_semantic_status)

        sem_btn_row = QHBoxLayout()
        self.btn_opt_semantic_download = QPushButton("Download MobileCLIP2-S2 (~162 MB)", grp_sem)
        self.btn_opt_semantic_download.setToolTip(
            "Downloads the offline AI model that lets you search photos in plain English—like 'dog on beach'—and powers the Subjects sidebar (MobileCLIP2-S2 ONNX, ~162 MB)."
        )
        self.btn_opt_semantic_uninstall = QPushButton("Uninstall", grp_sem)
        self.btn_opt_semantic_uninstall.setToolTip(
            "Removes the MobileCLIP2-S2 AI search model from your PC."
        )
        self.btn_opt_semantic_download.clicked.connect(self._on_opt_semantic_download)
        self.btn_opt_semantic_uninstall.clicked.connect(self._on_opt_semantic_uninstall)
        sem_btn_row.addWidget(self.btn_opt_semantic_download)
        sem_btn_row.addWidget(self.btn_opt_semantic_uninstall)
        sem_btn_row.addStretch(1)
        v_sem.addLayout(sem_btn_row)
        v_ai.addWidget(grp_sem)
        from src.ui.options_dialog import build_exiftool_addon_card
        v_ai.addWidget(build_exiftool_addon_card(self, tab_ai))
        v_ai.addStretch(1)

        self._opt_lama_dl_thread = None
        self._opt_rapid_dl_thread = None
        self._opt_semantic_dl_thread = None
        self._opt_exiftool_dl_thread = None
        self._refresh_ai_downloads_tab()

        tab_ai_scroll.setWidget(tab_ai)
        self.addons_tab = tab_ai_scroll
        self.tab_widget.addTab(tab_ai_scroll, "Add-ons")
        self.ai_downloads_tab = tab_ai_scroll

        # -------------------------------------------------------------
        # Tab 6: Database
        # -------------------------------------------------------------
        tab_database = QWidget()
        v_db = QVBoxLayout(tab_database)
        v_db.setContentsMargins(14, 14, 14, 14)
        v_db.setSpacing(10)

        # Card 0: Catalog & Cache Statistics (counts + storage sizes)
        stats_group = QGroupBox("Catalog && Cache Statistics", tab_database)
        stats_layout = QVBoxLayout(stats_group)
        stats_layout.setContentsMargins(12, 10, 12, 10)
        stats_layout.setSpacing(4)

        self.lbl_db_stats = QLabel(stats_group)
        self.lbl_db_stats.setWordWrap(True)
        stats_layout.addWidget(self.lbl_db_stats)
        v_db.addWidget(stats_group)

        # Card 1: Maintenance & Backups (2x2 compact grid + Check Integrity utility row)
        maint_frame = QGroupBox("Maintenance && Backups", tab_database)
        maint_layout = QVBoxLayout(maint_frame)
        maint_layout.setContentsMargins(12, 10, 12, 10)
        maint_layout.setSpacing(8)

        lbl_maint_desc = QLabel(
            "Keep your gallery fast, regenerate preview thumbnails, refresh offline place names, back up your catalog, or check for database issues.",
            maint_frame,
        )
        lbl_maint_desc.setWordWrap(True)
        maint_layout.addWidget(lbl_maint_desc)

        maint_grid = QGridLayout()
        maint_grid.setContentsMargins(0, 0, 0, 0)
        maint_grid.setHorizontalSpacing(8)
        maint_grid.setVerticalSpacing(6)
        maint_grid.setColumnStretch(0, 1)
        maint_grid.setColumnStretch(1, 1)

        self.btn_compact_db = QPushButton("Optimize Databases", maint_frame)
        self.btn_compact_db.setToolTip(
            "Shrinks database files and speeds up browsing and searches after big imports or deletions (runs SQLite VACUUM and ANALYZE on catalog.db and thumbnails.db)."
        )
        self.btn_compact_db.clicked.connect(self._on_compact_clicked)
        maint_grid.addWidget(self.btn_compact_db, 0, 0)

        self.btn_rebuild_thumbs = QPushButton("Rebuild Thumbnails", maint_frame)
        self.btn_rebuild_thumbs.setToolTip(
            "Regenerate all preview thumbnails to fix broken, blurry, or outdated thumbnails (rebuilds thumbnails.db)."
        )
        self.btn_rebuild_thumbs.clicked.connect(self._on_rebuild_thumbs_clicked)
        maint_grid.addWidget(self.btn_rebuild_thumbs, 0, 1)

        self.btn_backup_catalog = QPushButton("Backup Catalog...", maint_frame)
        self.btn_backup_catalog.setToolTip(
            "Saves a safe copy of your tags, ratings, albums, and face tags in case of drive failure (creates an online SQLite snapshot of catalog.db)."
        )
        self.btn_backup_catalog.clicked.connect(self._on_backup_clicked)
        maint_grid.addWidget(self.btn_backup_catalog, 1, 0)

        self.btn_refresh_places = QPushButton("Refresh Place Names (Offline)", maint_frame)
        self.btn_refresh_places.setToolTip(
            "Re-matches place names for already-indexed geotagged photos using the built-in offline gazetteer (towns, villages, landmarks, and parks). Does not use the internet or edit files on disk."
        )
        self.btn_refresh_places.clicked.connect(self._on_refresh_places_clicked)
        maint_grid.addWidget(self.btn_refresh_places, 1, 1)

        maint_layout.addLayout(maint_grid)

        integrity_row = QHBoxLayout()
        integrity_row.setContentsMargins(0, 2, 0, 0)
        integrity_row.setSpacing(8)
        self.btn_check_integrity = QPushButton("Check Integrity", maint_frame)
        self.btn_check_integrity.setToolTip(
            "Checks that your photo catalog and thumbnail cache are healthy and free of file corruption, useful after a crash or power cut (runs SQLite PRAGMA quick_check(1) on catalog.db and thumbnails.db)."
        )
        self.btn_check_integrity.clicked.connect(self._on_check_integrity_clicked)
        integrity_row.addWidget(self.btn_check_integrity)

        last_chk_ts = int(QSettings("PhotoGallery64", "PhotoGallery64").value("db/last_thumb_quick_check_ts", 0) or 0)
        if last_chk_ts > 0:
            chk_dt = datetime.datetime.fromtimestamp(last_chk_ts).strftime("%Y-%m-%d %H:%M")
            init_chk_txt = f"Last checked: {chk_dt}"
        else:
            init_chk_txt = "Not checked yet"
        self.lbl_integrity_badge = QLabel(init_chk_txt, maint_frame)
        self.lbl_integrity_badge.setStyleSheet(
            f"font-size: 8.5pt; color: {'#94A3B8' if self._is_dark else '#55687D'};"
        )
        integrity_row.addWidget(self.lbl_integrity_badge, 1)
        maint_layout.addLayout(integrity_row)

        self.lbl_maint_status = QLabel("", maint_frame)
        self.lbl_maint_status.setWordWrap(True)
        self.lbl_maint_status.setStyleSheet("color: #3B82F6; font-weight: 600;")
        self.lbl_maint_status.setVisible(False)
        maint_layout.addWidget(self.lbl_maint_status)

        v_db.addWidget(maint_frame)

        from src.ui.options_dialog import ScheduledBackupGroupBox
        self.scheduled_backup_group = ScheduledBackupGroupBox(
            engine=self.engine, is_dark=self._is_dark, parent=tab_database
        )
        v_db.addWidget(self.scheduled_backup_group)

        # Card 2: Storage Location & Reset
        storage_frame = QGroupBox("Storage Location && Reset", tab_database)
        storage_v = QVBoxLayout(storage_frame)
        storage_v.setContentsMargins(12, 10, 12, 10)
        storage_v.setSpacing(8)

        loc_row = QHBoxLayout()
        loc_row.setSpacing(6)
        self.txt_db_location = QLineEdit(storage_frame)
        self.txt_db_location.setReadOnly(True)
        self.txt_db_location.setToolTip(
            "Shows where Essentials Photo Gallery stores its catalog and thumbnail cache (catalog.db, thumbnails.db, and optional AI vectors)."
        )
        loc_row.addWidget(self.txt_db_location, 1)

        self.btn_open_db_dir = QPushButton("Open", storage_frame)
        self.btn_open_db_dir.setToolTip(
            "Opens the database folder in File Explorer so you can inspect or manually back up the files."
        )
        self.btn_open_db_dir.clicked.connect(lambda: self._on_open_db_dir_link(""))
        loc_row.addWidget(self.btn_open_db_dir)

        self.btn_move_db_dir = QPushButton("Move Location...", storage_frame)
        self.btn_move_db_dir.setToolTip(
            "Moves your catalog and thumbnail cache to another drive or folder—useful if your C: drive is running low on space (restarts the app after copying)."
        )
        self.btn_move_db_dir.clicked.connect(lambda: self._on_relocate_db_clicked(use_default=False))
        loc_row.addWidget(self.btn_move_db_dir)

        from src.utils.paths import get_custom_db_dir

        self.btn_reset_db_dir = QPushButton("Default", storage_frame)
        self.btn_reset_db_dir.setToolTip(
            "Moves your catalog and thumbnail cache back to the default folder on this PC (restarts the app after copying)."
        )
        self.btn_reset_db_dir.setVisible(get_custom_db_dir() is not None)
        self.btn_reset_db_dir.clicked.connect(lambda: self._on_relocate_db_clicked(use_default=True))
        loc_row.addWidget(self.btn_reset_db_dir)
        storage_v.addLayout(loc_row)

        sep_danger = QFrame(storage_frame)
        sep_danger.setFrameShape(QFrame.HLine)
        sep_danger.setFrameShadow(QFrame.Sunken)
        storage_v.addWidget(sep_danger)

        danger_row = QHBoxLayout()
        danger_row.setSpacing(10)
        self.lbl_reset_hint = QLabel(
            "Clears catalog & cached thumbnails only — your photo files on disk are never deleted.",
            storage_frame,
        )
        self.lbl_reset_hint.setWordWrap(True)
        self.lbl_reset_hint.setStyleSheet(
            f"font-size: 8.5pt; color: {'#94A3B8' if self._is_dark else '#64748B'};"
        )
        danger_row.addWidget(self.lbl_reset_hint, 1)

        self.btn_fresh_start = QPushButton("Fresh Start...", storage_frame)
        self.btn_fresh_start.setStyleSheet(
            "QPushButton { color: #B91C1C; border: 1px solid #FCA5A5; background: #FEF2F2; "
            "border-radius: 3px; padding: 5px 12px; font-weight: 600; }"
            "QPushButton:hover { background: #FEE2E2; border-color: #EF4444; }"
            if not self._is_dark
            else "QPushButton { color: #FCA5A5; border: 1px solid #7F1D1D; background: #2D181B; "
            "border-radius: 3px; padding: 5px 12px; font-weight: 600; }"
            "QPushButton:hover { background: #451A20; border-color: #EF4444; }"
        )
        self.btn_fresh_start.setToolTip(
            "Resets the gallery to an empty catalog so you can re-index from scratch; your actual photo files on disk are never deleted (deletes catalog.db and thumbnails.db)."
        )
        self.btn_fresh_start.clicked.connect(self._on_fresh_start_clicked)
        danger_row.addWidget(self.btn_fresh_start)
        storage_v.addLayout(danger_row)

        v_db.addWidget(storage_frame)
        self._refresh_db_stats()
        v_db.addStretch(1)

        self.tab_widget.addTab(tab_database, "Database")
        self.database_tab = tab_database

        main_layout.addWidget(self.tab_widget)

        # OK / Cancel / Apply Buttons
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        apply_btn = self.button_box.button(QDialogButtonBox.Apply)
        if apply_btn:
            apply_btn.clicked.connect(self._on_apply)
        main_layout.addWidget(self.button_box)

        # Initial tab routing
        if initial_tab:
            itab = str(initial_tab).lower()
            if itab in ("save", "saving", "edit", "editing", "edits"):
                self.tab_widget.setCurrentWidget(self.edit_tab)
            elif itab in ("face_recognition", "face", "faces"):
                self.tab_widget.setCurrentWidget(self.face_tab)
            elif itab in ("general",):
                self.tab_widget.setCurrentWidget(self.general_tab)
            elif itab in ("import", "importing"):
                self.tab_widget.setCurrentWidget(self.import_tab)
            elif itab in ("originals", "original"):
                self.tab_widget.setCurrentWidget(self.originals_tab)
            elif itab in ("addons", "add-ons", "ocr", "ai"):
                self.tab_widget.setCurrentWidget(self.addons_tab)
            elif itab in ("database", "db"):
                self.tab_widget.setCurrentWidget(self.database_tab)
            elif itab in ("downloads", "ai_downloads", "ai", "addons", "optional_downloads"):
                self.tab_widget.setCurrentWidget(self.ai_downloads_tab)

        self._apply_dialog_theme(self._is_dark)

    def _apply_dialog_theme(self, is_dark: bool) -> None:
        """Apply light or dark stylesheet to this dialog and its tab widget (supports live Apply)."""
        from PySide6.QtGui import QColor, QPalette

        self._is_dark = bool(is_dark)
        dlg_pal = self.palette()
        if self._is_dark:
            dlg_pal.setColor(QPalette.ColorRole.Window, QColor("#1A1D24"))
            dlg_pal.setColor(QPalette.ColorRole.Base, QColor("#1A1D24"))
            dlg_pal.setColor(QPalette.ColorRole.WindowText, QColor("#E2E8F0"))
        else:
            dlg_pal.setColor(QPalette.ColorRole.Window, QColor("#F8FAFC"))
            dlg_pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
            dlg_pal.setColor(QPalette.ColorRole.WindowText, QColor("#0F172A"))
        self.setPalette(dlg_pal)
        self.setAutoFillBackground(True)
        if self.isVisible():
            try:
                from src.ui.win32_frame import apply_windows_dark_titlebar
                apply_windows_dark_titlebar(self, self._is_dark)
            except Exception:
                pass
        from src.ui.theme_tokens import build_combobox_qss

        combo_qss = build_combobox_qss(self._is_dark)
        if self._is_dark:
            self.setStyleSheet(
                """
                QDialog { background: #1A1D24; color: #E2E8F0; }
                QLabel, QCheckBox, QRadioButton, QGroupBox { color: #E2E8F0; background: transparent; }
                QFrame#ImportSettingsCard {
                    background-color: #232832;
                    border: 1px solid #3E4756;
                    border-radius: 4px;
                }
                QFrame[frameShape="4"] { color: #3E4756; }
                QGroupBox {
                    border: 1px solid #3E4756;
                    border-radius: 4px;
                    margin-top: 9px;
                    padding-top: 10px;
                    background: transparent;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    subcontrol-position: top left;
                    left: 10px;
                    padding: 0 5px;
                    color: #CBD5E1;
                }
                QLineEdit, QSpinBox { background: #262B35; color: #E2E8F0; border: 1px solid #3E4756; border-radius: 4px; padding: 3px 6px; }
                QPushButton { background: #262B35; color: #E2E8F0; border: 1px solid #3E4756; border-radius: 4px; padding: 4px 10px; }
                QPushButton:hover { background: #303744; }
                QProgressDialog { background: #1B1E24; color: #E2E8F0; }
                QProgressBar { border: 1px solid #334155; border-radius: 5px; background: #14171C; color: #F8FAFC; text-align: center; min-height: 20px; font-weight: 600; }
                QProgressBar::chunk { background-color: #2563EB; border-radius: 4px; }
                """
                + combo_qss
            )
            self.tab_widget.setStyleSheet(
                """
                QTabWidget::pane {
                    border: 1px solid #3E4756;
                    background: #1E222A;
                    top: -1px;
                }
                QTabBar::tab {
                    background: #262B35;
                    border: 1px solid #3E4756;
                    border-top-left-radius: 3px;
                    border-top-right-radius: 3px;
                    padding: 4px 12px;
                    margin-right: 2px;
                    color: #CBD5E1;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                }
                QTabBar::tab:hover {
                    background: #303744;
                    border-color: #4B5563;
                    color: #FFFFFF;
                }
                QTabBar::tab:selected {
                    background: #1E222A;
                    border: 1px solid #3E4756;
                    border-bottom: 1px solid #1E222A;
                    margin-bottom: -1px;
                    font-weight: 600;
                    color: #FFFFFF;
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QDialog { background: #F8FAFC; color: #0F172A; }
                QFrame#ImportSettingsCard {
                    background-color: #FFFFFF;
                    border: 1px solid #D1D5DB;
                    border-radius: 4px;
                }
                QGroupBox {
                    border: 1px solid #D1D5DB;
                    border-radius: 4px;
                    margin-top: 9px;
                    padding-top: 10px;
                    background: transparent;
                    color: #1E293B;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    subcontrol-position: top left;
                    left: 10px;
                    padding: 0 5px;
                    color: #334155;
                }
                """
                + combo_qss
            )
            self.tab_widget.setStyleSheet(
                """
                QTabWidget::pane {
                    border: 1px solid #9EB6CE;
                    background: #FFFFFF;
                    top: -1px;
                }
                QTabBar::tab {
                    background: #F0F4F9;
                    border: 1px solid #9EB6CE;
                    border-top-left-radius: 3px;
                    border-top-right-radius: 3px;
                    padding: 4px 12px;
                    margin-right: 2px;
                    color: #1E395B;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                }
                QTabBar::tab:hover {
                    background: #E5EEF8;
                    border-color: #7DA2CE;
                }
                QTabBar::tab:selected {
                    background: #FFFFFF;
                    border: 1px solid #9EB6CE;
                    border-bottom: 1px solid #FFFFFF;
                    margin-bottom: -1px;
                    font-weight: 600;
                    color: #000000;
                }
                """
            )
        muted = "#94A3B8" if self._is_dark else "#55687D"
        link_col = "#60A5FA" if self._is_dark else "#0066CC"
        if hasattr(self, "lbl_safe_hint"):
            self.lbl_safe_hint.setStyleSheet(
                f"font-size: 8.5pt; padding-left: 20px; color: {muted};"
            )
        if hasattr(self, "lbl_go_orig"):
            self.lbl_go_orig.setText(
                f"<a href='open_originals' style='color: {link_col}; text-decoration: underline;'>Go to original photos folder</a>"
            )
        if hasattr(self, "lbl_unsaved_desc"):
            self.lbl_unsaved_desc.setStyleSheet(
                f"color: {'#94A3B8' if self._is_dark else '#1E395B'}; font-size: 9pt;"
            )
        for attr_name in ("lbl_ai_intro", "lbl_face_addon_desc", "lbl_lama_desc", "lbl_ocr_desc", "lbl_sem_desc"):
            lbl = getattr(self, attr_name, None)
            if lbl is not None:
                lbl.setStyleSheet(f"color: {muted}; font-size: 8.5pt;")
        for attr_name in ("txt_opt_rapid_dir", "txt_opt_tesseract_path"):
            lbl = getattr(self, attr_name, None)
            if lbl is not None:
                lbl.setStyleSheet(
                    f"color: {'#CBD5E1' if self._is_dark else '#475569'}; font-size: 8.5pt;"
                )
        if hasattr(self, "lbl_integrity_badge") and not self.lbl_integrity_badge.text().startswith(("✓", "⚠")):
            self.lbl_integrity_badge.setStyleSheet(f"font-size: 8.5pt; color: {muted};")
        if hasattr(self, "lbl_reset_hint"):
            self.lbl_reset_hint.setStyleSheet(
                f"font-size: 8.5pt; color: {'#94A3B8' if self._is_dark else '#64748B'};"
            )
        if hasattr(self, "btn_fresh_start"):
            self.btn_fresh_start.setStyleSheet(
                "QPushButton { color: #FCA5A5; border: 1px solid #7F1D1D; background: #2D181B; "
                "border-radius: 3px; padding: 5px 12px; font-weight: 600; }"
                "QPushButton:hover { background: #451A20; border-color: #EF4444; }"
                if self._is_dark
                else "QPushButton { color: #B91C1C; border: 1px solid #FCA5A5; background: #FEF2F2; "
                "border-radius: 3px; padding: 5px 12px; font-weight: 600; }"
                "QPushButton:hover { background: #FEE2E2; border-color: #EF4444; }"
            )
        if hasattr(self, "btn_opt_semantic_download"):
            import os as _os
            if "PYTEST_CURRENT_TEST" in _os.environ:
                self._refresh_ai_downloads_tab()
            elif not getattr(self, "_ai_probe_started", False):
                self._start_ai_downloads_probe_async()
        if hasattr(self, "face_tab") and hasattr(self.face_tab, "apply_theme"):
            self.face_tab.apply_theme(self._is_dark)
        if hasattr(self, "scheduled_backup_group"):
            self.scheduled_backup_group.apply_theme(self._is_dark)

    def closeEvent(self, event: Any) -> None:
        self._stop_background_probes()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._stop_background_probes()
        super().done(result)

    def _stop_background_probes(self) -> None:
        w = getattr(self, "_ai_probe_worker", None)
        if w is not None:
            try:
                if w.isRunning():
                    w.quit()
                    w.wait(1500)
            except RuntimeError:
                pass
            self._ai_probe_worker = None
        if hasattr(self, "face_tab") and hasattr(self.face_tab, "stop_background_probes"):
            self.face_tab.stop_background_probes()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if self._is_dark:
            try:
                from src.ui.win32_frame import apply_windows_dark_titlebar
                apply_windows_dark_titlebar(self, True)
            except Exception:
                pass

    @staticmethod
    def _collect_ai_downloads_status() -> dict[str, Any]:
        """Collect LaMa, OCR, and MobileCLIP status dicts (safe to run on a worker thread)."""
        res: dict[str, Any] = {}
        try:
            from src.imaging.creative_effects import get_lama_model_status, is_lama_enabled
            res["lama_st"] = get_lama_model_status()
            res["lama_enabled"] = is_lama_enabled()
        except Exception as exc:
            res["lama_err"] = str(exc)
        try:
            from src.core.ocr_engine import OcrEngine, get_ocr_engine_status
            res["ocr_pref"] = OcrEngine.get_preferred_backend()
            res["ocr_st"] = get_ocr_engine_status()
        except Exception as exc:
            res["ocr_err"] = str(exc)
        try:
            from src.core.semantic_engine import get_semantic_addon_status
            res["sem_st"] = get_semantic_addon_status()
        except Exception as exc:
            res["sem_err"] = str(exc)
        from src.ui.options_dialog import probe_exiftool_addon_status, probe_face_addon_status
        probe_face_addon_status(res)
        probe_exiftool_addon_status(res)
        return res

    def _start_ai_downloads_probe_async(self) -> None:
        """Probe optional AI add-on statuses off the GUI thread so Options never stalls on first open."""
        self._ai_probe_started = True
        if hasattr(self, "lbl_opt_lama_status"):
            self.lbl_opt_lama_status.setText("Status: Checking...")
        if hasattr(self, "lbl_opt_ocr_status"):
            self.lbl_opt_ocr_status.setText("Active OCR Engine: Checking...")
        if hasattr(self, "lbl_opt_semantic_status"):
            self.lbl_opt_semantic_status.setText("MobileCLIP2-S2 Add-on: Checking...")
        if hasattr(self, "lbl_opt_exiftool_status"):
            self.lbl_opt_exiftool_status.setText("Checking ExifTool add-on...")

        collect_fn = self._collect_ai_downloads_status

        class _AiProbeWorker(QThread):
            done = Signal(dict)

            def run(self) -> None:
                self.done.emit(collect_fn())

        worker = _AiProbeWorker(self)
        self._ai_probe_worker = worker
        worker.done.connect(self._apply_ai_downloads_probe_result)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _apply_ai_downloads_probe_result(self, res: dict[str, Any]) -> None:
        if "lama_err" in res:
            self.lbl_opt_lama_status.setText(f"Status unavailable: {res['lama_err']}")
        elif "lama_st" in res:
            st = res["lama_st"]
            enabled = bool(res.get("lama_enabled", False))
            self.chk_opt_lama_enabled.blockSignals(True)
            self.chk_opt_lama_enabled.setChecked(enabled)
            self.chk_opt_lama_enabled.blockSignals(False)
            if st.get("installed"):
                state_txt = "Enabled" if enabled else "Disabled (using built-in synthesizer)"
                self.lbl_opt_lama_status.setText(
                    f"Status: Installed ({st.get('filename')}, {st.get('size_mb', 0):.0f} MB) — {state_txt}"
                )
                self.btn_opt_lama_download.setText("Reinstall / Repair")
                self.btn_opt_lama_uninstall.setVisible(True)
                self.btn_opt_lama_uninstall.setEnabled(True)
            else:
                self.lbl_opt_lama_status.setText(
                    f"Status: Not installed (using built-in multi-scale texture synthesizer). "
                    f"Optional download: ~{st.get('size_mb', 50)} MB."
                )
                self.btn_opt_lama_download.setText(f"Download AI Object Eraser (~{st.get('size_mb', 50)} MB)")
                self.btn_opt_lama_uninstall.setVisible(False)
                self.btn_opt_lama_uninstall.setEnabled(False)

        if "ocr_err" in res:
            self.lbl_opt_ocr_status.setText(f"OCR status unavailable: {res['ocr_err']}")
        elif "ocr_st" in res:
            pref = res.get("ocr_pref", "auto")
            ocr_st = res["ocr_st"]
            self.cmb_opt_ocr_backend.blockSignals(True)
            p_idx = self.cmb_opt_ocr_backend.findData(pref)
            self.cmb_opt_ocr_backend.setCurrentIndex(max(0, p_idx))
            self.cmb_opt_ocr_backend.blockSignals(False)
            labels = {
                "rapidocr": "RapidOCR (ONNX)",
                "winocr": "Windows Native OCR (WinRT)",
                "windows_media_ocr": "Windows Native OCR",
                "pytesseract": "Tesseract OCR",
                "stub": "Not configured (MSER stub)",
            }
            b_label = labels.get(ocr_st["backend"], ocr_st["backend"])
            self.lbl_opt_ocr_status.setText(f"Active OCR Engine: {b_label}")
            tess_det = ocr_st.get("tesseract_detected") or ""
            self.txt_opt_tesseract_path.setText(tess_det or "Not found on PC")
            self.txt_opt_tesseract_path.setToolTip(tess_det)
            rapid_installed = bool(ocr_st.get("rapidocr_installed"))
            rapid_mb = ocr_st.get("rapidocr_size_mb", 15)
            custom_dir = ocr_st.get("custom_model_dir") or ""
            if custom_dir:
                from src.core.ocr_engine import _find_rapidocr_files
                det_p, rec_p, _ = _find_rapidocr_files(Path(custom_dir))
                if det_p and rec_p:
                    self.txt_opt_rapid_dir.setText(custom_dir)
                else:
                    self.txt_opt_rapid_dir.setText(f"{custom_dir} (no .onnx models found — click Reset)")
            else:
                self.txt_opt_rapid_dir.setText("Default (AppData)")
            green_col = "#4ADE80" if self._is_dark else "#1B6E2D"
            muted_col = "#94A3B8" if self._is_dark else "#55687D"
            if rapid_installed:
                self.lbl_opt_rapid_status.setText(f"RapidOCR Add-on: Installed ({rapid_mb} MB)")
                self.lbl_opt_rapid_status.setStyleSheet(f"color: {green_col}; font-size: 8.5pt; font-weight: 600;")
                self.btn_opt_rapid_download.setText("Reinstall / Repair")
                self.btn_opt_rapid_uninstall.setVisible(True)
                self.btn_opt_rapid_uninstall.setEnabled(True)
            else:
                self.lbl_opt_rapid_status.setText(f"RapidOCR Add-on: Not installed (~{rapid_mb} MB download)")
                self.lbl_opt_rapid_status.setStyleSheet(f"color: {muted_col}; font-size: 8.5pt;")
                self.btn_opt_rapid_download.setText(f"Download RapidOCR (~{rapid_mb} MB)")
                self.btn_opt_rapid_uninstall.setVisible(False)
                self.btn_opt_rapid_uninstall.setEnabled(False)

        if "sem_err" in res:
            self.lbl_opt_semantic_status.setText(f"Semantic status unavailable: {res['sem_err']}")
        elif "sem_st" in res:
            sem_st = res["sem_st"]
            s2_ok = bool(sem_st.get("s2_installed", sem_st.get("installed")))
            up_avail = bool(sem_st.get("upgrade_available", False))
            sem_mb = sem_st.get("size_mb", 162)
            up_mb = sem_st.get("upgrade_size_mb", 162)
            green_col = "#4ADE80" if self._is_dark else "#1B6E2D"
            muted_col = "#94A3B8" if self._is_dark else "#55687D"
            if s2_ok:
                self.lbl_opt_semantic_status.setText(f"MobileCLIP2-S2 Add-on: Installed ({sem_mb} MB)")
                self.lbl_opt_semantic_status.setStyleSheet(f"color: {green_col}; font-size: 8.5pt; font-weight: 600;")
                self.btn_opt_semantic_download.setText("Reinstall / Repair")
            elif up_avail:
                self.lbl_opt_semantic_status.setText("Installed: MobileCLIP-S1 (Legacy) — MobileCLIP2-S2 upgrade available for improved search accuracy")
                self.lbl_opt_semantic_status.setStyleSheet(f"color: {green_col}; font-size: 8.5pt; font-weight: 600;")
                self.btn_opt_semantic_download.setText(f"Upgrade to MobileCLIP2-S2 (~{up_mb} MB)")
            else:
                self.lbl_opt_semantic_status.setText(f"MobileCLIP2-S2 Add-on: Not installed (~{up_mb} MB optional download)")
                self.lbl_opt_semantic_status.setStyleSheet(f"color: {muted_col}; font-size: 8.5pt;")
                self.btn_opt_semantic_download.setText(f"Download MobileCLIP2-S2 (~{up_mb} MB)")
            self.btn_opt_semantic_uninstall.setVisible(s2_ok or up_avail)
            self.btn_opt_semantic_uninstall.setEnabled(s2_ok or up_avail)
            owner = self.parent().window() if self.parent() is not None else None
            active_dl = getattr(owner, "_semantic_dl_thread", None) if owner is not None else getattr(self, "_opt_semantic_dl_thread", None)
            if active_dl is not None and active_dl.isRunning():
                self._attach_semantic_dl_thread(active_dl)
            if owner is not None and hasattr(owner, "get_active_addon_download"):
                lama_dl = owner.get_active_addon_download("lama")
                if lama_dl is not None:
                    self._attach_addon_dl_thread("lama", lama_dl, self.btn_opt_lama_download, self.btn_opt_lama_uninstall, self.lbl_opt_lama_status)
                rapid_dl = owner.get_active_addon_download("rapidocr")
                if rapid_dl is not None:
                    self._attach_addon_dl_thread("rapidocr", rapid_dl, self.btn_opt_rapid_download, self.btn_opt_rapid_uninstall, self.lbl_opt_rapid_status)
        from src.ui.options_dialog import apply_exiftool_addon_status, apply_face_addon_status
        apply_face_addon_status(self, res)
        apply_exiftool_addon_status(self, res)

    def _refresh_ai_downloads_tab(self) -> None:
        self._apply_ai_downloads_probe_result(self._collect_ai_downloads_status())

    def _on_opt_lama_enabled_toggled(self, checked: bool) -> None:
        from src.imaging.creative_effects import set_lama_enabled

        set_lama_enabled(bool(checked))
        self._refresh_ai_downloads_tab()

    def _on_opt_ocr_backend_changed(self, _idx: int) -> None:
        from src.core.ocr_engine import OcrEngine

        backend = str(self.cmb_opt_ocr_backend.currentData() or "auto")
        OcrEngine.set_preferred_backend(backend)
        self._refresh_ai_downloads_tab()

    def _attach_addon_dl_thread(
        self,
        addon_id: str,
        worker: Any,
        btn_dl: QPushButton,
        btn_uninst: QPushButton,
        lbl_status: QLabel,
    ) -> None:
        """Bind a running AddonDownloadThread to an Options Add-ons card with Cancel & live %."""
        attr = f"_opt_{addon_id}_dl_thread"
        setattr(self, attr, worker)
        btn_dl.setEnabled(True)
        btn_dl.setText("Cancel Download")
        btn_uninst.setVisible(False)
        lbl_status.setText(getattr(worker, "last_status", "Downloading..."))

        def _on_prog(done: int, total: int) -> None:
            if not self.isVisible():
                return
            pct = f"{int(min(99, (done * 100) // total))}%" if total > 0 else f"{done // (1024 * 1024)} MB"
            lbl_status.setText(f"{getattr(worker, 'last_status', 'Downloading')} ({pct})")

        def _on_status(msg: str) -> None:
            if self.isVisible():
                lbl_status.setText(msg)

        def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
            setattr(self, attr, None)
            if not self.isVisible():
                return
            self._refresh_ai_downloads_tab()
            owner = self.parent().window() if self.parent() is not None else None
            has_mw = owner is not None and hasattr(owner, "start_background_addon_download")
            if not ok and not cancelled and not has_mw:
                detail = f"\n\nDetails: {err_msg}" if err_msg else ""
                QMessageBox.warning(self, "Download Failed", "Could not download add-on model files." + detail)

        worker.progress.connect(_on_prog)
        worker.status_changed.connect(_on_status)
        worker.finished_result.connect(_on_done)

    def _start_or_cancel_opt_addon(
        self,
        addon_id: str,
        btn_dl: QPushButton,
        btn_uninst: QPushButton,
        lbl_status: QLabel,
    ) -> None:
        from src.workers.addon_download_worker import AddonDownloadThread

        attr = f"_opt_{addon_id}_dl_thread"
        active = getattr(self, attr, None)
        if active is not None and active.isRunning():
            active.cancel()
            return
        owner = self.parent().window() if self.parent() is not None else None
        if owner is not None and hasattr(owner, "start_background_addon_download"):
            worker = owner.start_background_addon_download(addon_id)
        else:
            worker = AddonDownloadThread(addon_id, QApplication.instance())
            worker.start()
        self._attach_addon_dl_thread(addon_id, worker, btn_dl, btn_uninst, lbl_status)

    def _on_opt_lama_download(self) -> None:
        self._start_or_cancel_opt_addon(
            "lama", self.btn_opt_lama_download, self.btn_opt_lama_uninstall, self.lbl_opt_lama_status
        )

    def _on_opt_lama_uninstall(self) -> None:
        from src.imaging.creative_effects import uninstall_lama_model

        if uninstall_lama_model():
            QMessageBox.information(self, "Uninstalled", "AI Object Eraser model removed from AppData.")
        self._refresh_ai_downloads_tab()

    def _on_opt_browse_tesseract(self) -> None:
        from src.core.ocr_engine import OcrEngine, resolve_tesseract_executable

        start_dir = r"C:\Program Files\Tesseract-OCR" if Path(r"C:\Program Files\Tesseract-OCR").is_dir() else ""
        exe, _ = QFileDialog.getOpenFileName(
            self,
            "Select tesseract.exe (e.g. C:\\Program Files\\Tesseract-OCR\\tesseract.exe)",
            start_dir,
            "Tesseract Executable (tesseract.exe);;Executables (*.exe);;All Files (*)",
        )
        if exe:
            resolved = resolve_tesseract_executable(exe) or exe
            OcrEngine.save_ocr_paths(tesseract_path=resolved)
            self._refresh_ai_downloads_tab()

    def _on_opt_detect_tesseract(self) -> None:
        from src.core.ocr_engine import OcrEngine, detect_tesseract_executable

        OcrEngine.save_ocr_paths(tesseract_path="")
        detected = detect_tesseract_executable()
        self._refresh_ai_downloads_tab()
        if detected:
            QMessageBox.information(self, "Tesseract Detected", f"Detected Tesseract at:\n{detected}")
        else:
            QMessageBox.information(
                self,
                "Tesseract Not Found",
                "Could not find tesseract.exe in PATH or standard Program Files folders.",
            )

    def _on_opt_browse_rapidocr(self) -> None:
        from src.core.ocr_engine import OcrEngine, _find_rapidocr_files

        folder = QFileDialog.getExistingDirectory(self, "Select RapidOCR ONNX Models Folder")
        if folder:
            det_p, rec_p, _ = _find_rapidocr_files(Path(folder))
            if not (det_p and rec_p):
                QMessageBox.warning(
                    self,
                    "No RapidOCR Models Found",
                    "The selected folder does not contain RapidOCR ONNX model files (*det*.onnx and *rec*.onnx).",
                )
                return
            OcrEngine.save_ocr_paths(custom_model_dir=folder)
            self._refresh_ai_downloads_tab()

    def _on_opt_reset_rapidocr(self) -> None:
        from src.core.ocr_engine import OcrEngine

        OcrEngine.save_ocr_paths(custom_model_dir="")
        self._refresh_ai_downloads_tab()

    def _on_opt_rapid_download(self) -> None:
        self._start_or_cancel_opt_addon(
            "rapidocr", self.btn_opt_rapid_download, self.btn_opt_rapid_uninstall, self.lbl_opt_rapid_status
        )

    def _on_opt_rapid_uninstall(self) -> None:
        from src.core.ocr_engine import uninstall_rapidocr_models

        if uninstall_rapidocr_models():
            QMessageBox.information(self, "Uninstalled", "RapidOCR models removed from AppData.")
        self._refresh_ai_downloads_tab()

    def _attach_semantic_dl_thread(self, worker: Any) -> None:
        self._opt_semantic_dl_thread = worker
        self.btn_opt_semantic_download.setEnabled(True)
        self.btn_opt_semantic_download.setText("Cancel Download")
        self.btn_opt_semantic_uninstall.setVisible(False)
        self.lbl_opt_semantic_status.setText(getattr(worker, "last_status", "Downloading MobileCLIP2-S2..."))

        def _on_prog(done: int, total: int) -> None:
            if not self.isVisible():
                return
            pct = f"{int(min(99, (done * 100) // total))}%" if total > 0 else f"{done // (1024 * 1024)} MB"
            self.lbl_opt_semantic_status.setText(f"{getattr(worker, 'last_status', 'Downloading')} ({pct})")

        def _on_status(msg: str) -> None:
            if self.isVisible():
                self.lbl_opt_semantic_status.setText(msg)

        def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
            self._opt_semantic_dl_thread = None
            if not self.isVisible():
                return
            self._refresh_ai_downloads_tab()
            owner = self.parent().window() if self.parent() is not None else None
            has_mw = owner is not None and hasattr(owner, "start_background_semantic_download")
            if ok and not has_mw:
                self.semantic_addon_downloaded.emit()
            elif not ok and not cancelled and not has_mw:
                detail = f"\n\nDetails: {err_msg}" if err_msg else ""
                QMessageBox.warning(self, "Download Failed", "Could not download MobileCLIP2-S2 models." + detail)

        worker.progress.connect(_on_prog)
        worker.status_changed.connect(_on_status)
        worker.finished_result.connect(_on_done)

    def _on_opt_semantic_download(self) -> None:
        from src.core.semantic_engine import get_semantic_addon_status
        from src.workers.semantic_worker import SemanticDownloadThread

        active = getattr(self, "_opt_semantic_dl_thread", None)
        if active is not None and active.isRunning():
            active.cancel()
            return
        sem_st = get_semantic_addon_status()
        upgrading = bool(sem_st.get("upgrade_available", False))
        if upgrading:
            up_mb = sem_st.get("upgrade_size_mb", 162)
            if QMessageBox.question(self, "Upgrade to MobileCLIP2-S2", f"Download MobileCLIP2-S2 (~{up_mb} MB), remove legacy MobileCLIP-S1 files, and re-index existing thumbnails quietly in the background?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
                return
        owner = self.parent().window() if self.parent() is not None else None
        if owner is not None and hasattr(owner, "start_background_semantic_download"):
            worker = owner.start_background_semantic_download(upgrading=upgrading)
        else:
            worker = SemanticDownloadThread(QApplication.instance(), upgrading=upgrading)
            worker.start()
        self._attach_semantic_dl_thread(worker)

    def _on_opt_semantic_uninstall(self) -> None:
        from src.core.semantic_engine import uninstall_semantic_models

        if uninstall_semantic_models():
            QMessageBox.information(self, "Uninstalled", "Semantic AI search models removed from AppData.")
        self._refresh_ai_downloads_tab()

    def _on_show_subjects_clicked(self, checked: bool) -> None:
        if not checked:
            return
        from src.core.semantic_engine import get_semantic_addon_status

        if bool(get_semantic_addon_status().get("installed", False)):
            return
        self._semantic_prompted_in_dialog = True
        ok = prompt_and_download_semantic_addon(
            self,
            on_more_options=lambda: (
                self.tab_widget.setCurrentWidget(self.ai_downloads_tab)
                if hasattr(self, "ai_downloads_tab")
                else None
            ),
        )
        if ok:
            self._refresh_ai_downloads_tab()
            self.semantic_addon_downloaded.emit()

    def _refresh_db_stats(self) -> None:
        if not hasattr(self, "lbl_db_stats"):
            return
        if self.engine is None:
            self.lbl_db_stats.setText("Database statistics unavailable.")
            if hasattr(self, "txt_db_location"):
                from src.utils.paths import get_default_db_dir
                self.txt_db_location.setText(str(get_default_db_dir()))
                QTimer.singleShot(0, lambda: self.txt_db_location.setCursorPosition(0))
            return
        try:
            from src.ui.main_window_nav_helpers import start_async_db_stats_refresh
            start_async_db_stats_refresh(self)
        except Exception:
            self.lbl_db_stats.setText("Database statistics ready.")

    def _on_open_db_dir_link(self, _link: str) -> None:
        if self.engine is not None and hasattr(self.engine, "catalog_path"):
            db_dir = Path(self.engine.catalog_path).parent
            db_dir.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(db_dir)))

    def _on_face_purge_rescan(self) -> None:
        self.purge_rescan_requested = True

    def _on_face_fast_rematch(self) -> None:
        self.fast_rematch_requested = True

    def _on_face_rescan_unscanned(self) -> None:
        self.rescan_unscanned_requested = True

    def _on_opt_rescan_ocr(self) -> None:
        engine_label = self.cmb_opt_ocr_backend.currentText()
        reply = QMessageBox.question(
            self,
            "Re-scan All OCR",
            f"Re-scan OCR text across all OCR-enabled folders using '{engine_label}'?\n\n"
            "This runs in the background and will update previously scanned photos.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.rescan_ocr_requested = True
            self.accept()

    def _on_apply(self) -> None:
        if hasattr(self, "face_tab") and self.face_tab:
            self.face_tab.save_settings()
        self._save_copy_preferences()
        self.settings_applied.emit()
        self._apply_dialog_theme(is_dark_theme(self.selected_theme()))

    def accept(self) -> None:
        if hasattr(self, "face_tab") and self.face_tab:
            self.face_tab.save_settings()
        self._save_copy_preferences()
        super().accept()

    def _save_copy_preferences(self) -> None:
        from src.version import AUTO_UPDATE_CHECK_KEY, AUTO_UPDATE_FREQ_KEY

        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        settings.setValue("save_copy_location", self.save_copy_location())
        settings.setValue("save_copy_custom_folder", self.save_copy_custom_folder())
        settings.setValue("save_copy_naming_pattern", self.save_copy_naming_pattern())
        settings.setValue("save_copy_switch_view", self.save_copy_switch_view())
        settings.setValue("unsaved_edits_action", self.unsaved_edits_action())
        if hasattr(self, "chk_auto_check_updates"):
            settings.setValue(AUTO_UPDATE_CHECK_KEY, self.chk_auto_check_updates.isChecked())
        if hasattr(self, "cmb_update_frequency"):
            settings.setValue(AUTO_UPDATE_FREQ_KEY, self.update_check_frequency())

        if hasattr(self, "scheduled_backup_group"):
            self.scheduled_backup_group.save_settings()
        # Persist Import Wizard defaults so Options -> Import directly drives ImportFromDeviceDialog
        if hasattr(self, "cmb_import_dest"):
            imp_settings = QSettings("PhotoGallery64", "ImportWizard")
            dest_val = self.cmb_import_dest.currentData() or self.cmb_import_dest.currentText()
            if dest_val:
                imp_settings.setValue("dest_root", str(dest_val))
            imp_settings.setValue("subfolder_template", self.cmb_folder_naming.currentIndex())
            imp_settings.setValue("renaming_template", self.cmb_file_naming.currentIndex())
            if hasattr(self, "chk_skip_duplicates"):
                imp_settings.setValue("skip_duplicates", self.chk_skip_duplicates.isChecked())
            if hasattr(self, "chk_open_after_import"):
                imp_settings.setValue("open_after_import", self.chk_open_after_import.isChecked())
            if hasattr(self, "chk_delete_after_import"):
                imp_settings.setValue("delete_source", self.chk_delete_after_import.isChecked())

    def _on_browse_save_copy_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Save as Copy Destination Folder")
        if folder:
            self.txt_save_custom_folder.setText(folder)

    def _on_browse_import_dest(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Import Folder")
        if folder:
            idx = self.cmb_import_dest.findData(folder)
            if idx < 0:
                self.cmb_import_dest.addItem(Path(folder).name, folder)
                idx = self.cmb_import_dest.count() - 1
            self.cmb_import_dest.setCurrentIndex(idx)

    def _update_import_example(self) -> None:
        sub_idx = self.cmb_folder_naming.currentIndex()
        ren_idx = self.cmb_file_naming.currentIndex()
        folder_examples = [
            "2026\\2026-06-14 Himalayas",
            "2026\\2026_06 Himalayas",
            "2026-06-14 Himalayas",
            "Himalayas",
        ]
        folder_ex = folder_examples[sub_idx] if 0 <= sub_idx < len(folder_examples) else "2026\\2026-06-14 Himalayas"
        file_ex = "2026-06-14 14.32.08.jpg" if ren_idx == 1 else "IMG_1234.jpg"
        self.lbl_import_example.setText(f"{folder_ex}\\{file_ex}")

    def _restore_import_defaults(self) -> None:
        self.cmb_import_dest.setCurrentIndex(0)
        self.cmb_folder_naming.setCurrentIndex(0)
        self.cmb_file_naming.setCurrentIndex(0)
        if hasattr(self, "chk_skip_duplicates"):
            self.chk_skip_duplicates.setChecked(True)
        self.chk_open_after_import.setChecked(True)
        self.chk_delete_after_import.setChecked(False)
        self._update_import_example()

    def _on_open_originals_link(self, _link: str) -> None:
        p = Path(self.originals_dir)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _on_retention_cmb_changed(self, idx: int) -> None:
        val = self.cmb_retention.itemData(idx)
        if val is not None:
            self.spin_retention.blockSignals(True)
            self.spin_retention.setValue(int(val))
            self.spin_retention.blockSignals(False)

    def _on_spin_retention_changed(self, val: int) -> None:
        for i in range(self.cmb_retention.count()):
            if self.cmb_retention.itemData(i) == val:
                self.cmb_retention.blockSignals(True)
                self.cmb_retention.setCurrentIndex(i)
                self.cmb_retention.blockSignals(False)
                return
        # If custom number entered not in dropdown, add it
        self.cmb_retention.addItem(f"{val} days", val)
        self.cmb_retention.setCurrentIndex(self.cmb_retention.count() - 1)

    def _on_jpeg_slider_changed(self, val: int) -> None:
        self.grp_jpeg.setTitle(f"JPEG quality: {val}%")

    def _on_compact_clicked(self) -> None:
        from src.ui.options_dialog import run_optimize_databases

        run_optimize_databases(self)

    def _on_rebuild_thumbs_clicked(self) -> None:
        from src.ui.options_dialog import run_rebuild_thumbnails_now

        run_rebuild_thumbnails_now(self)

    def _on_prune_clicked(self) -> None:
        from src.ui.options_dialog import run_prune_edit_originals

        run_prune_edit_originals(self)

    def _on_refresh_places_clicked(self) -> None:
        from src.ui.options_dialog import run_refresh_offline_places

        run_refresh_offline_places(self)

    def _on_backup_clicked(self) -> None:
        from src.ui.options_dialog import run_backup_catalog_now

        run_backup_catalog_now(self)

    def _on_check_integrity_clicked(self) -> None:
        if self.engine is None:
            self.lbl_integrity_badge.setText("Database engine unavailable")
            return
        self.btn_check_integrity.setEnabled(False)
        self.lbl_integrity_badge.setText("Checking catalog.db and thumbnails.db...")
        from PySide6.QtWidgets import QApplication

        QApplication.processEvents()
        try:
            cat_ok, cat_msg = self.engine.quick_check_catalog()
            th_ok, th_msg = self.engine.quick_check_thumbnails()
            QSettings("PhotoGallery64", "PhotoGallery64").setValue(
                "db/last_thumb_quick_check_ts",
                int(datetime.datetime.now(datetime.timezone.utc).timestamp()),
            )
            ok_col = "#34D399" if self._is_dark else "#15803D"
            warn_col = "#FCA5A5" if self._is_dark else "#B91C1C"
            if cat_ok and th_ok:
                self.lbl_integrity_badge.setStyleSheet(f"font-size: 8.5pt; font-weight: 600; color: {ok_col};")
                self.lbl_integrity_badge.setText("✓ OK — catalog.db & thumbnails.db healthy")
            elif cat_ok and not th_ok:
                self.lbl_integrity_badge.setStyleSheet(f"font-size: 8.5pt; font-weight: 600; color: {warn_col};")
                self.lbl_integrity_badge.setText(f"⚠ thumbnails.db error: {th_msg}")
                ans = QMessageBox.warning(
                    self,
                    "Thumbnail Cache Issue",
                    f"thumbnails.db reported an integrity issue:\n{th_msg}\n\n"
                    "Because thumbnails are purely cached previews, you can safely rebuild the thumbnail cache now.",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes,
                )
                if ans == QMessageBox.Yes:
                    self._on_rebuild_thumbs_clicked()
            else:
                self.lbl_integrity_badge.setStyleSheet(f"font-size: 8.5pt; font-weight: 600; color: {warn_col};")
                self.lbl_integrity_badge.setText(f"⚠ catalog.db error: {cat_msg}")
                QMessageBox.critical(
                    self,
                    "Catalog Integrity Warning",
                    f"catalog.db reported an integrity issue:\n{cat_msg}\n\n"
                    "Use 'Backup Catalog...' or restore a recent backup before continuing.",
                )
        finally:
            self.btn_check_integrity.setEnabled(True)

    def _on_relocate_db_clicked(self, *, use_default: bool = False) -> None:
        import sys
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from src.db.connection import migrate_database_directory
        from src.utils.paths import (
            get_default_db_dir,
            is_cloud_or_network_path,
            set_custom_db_dir,
        )

        if self.engine is None or not hasattr(self.engine, "catalog_path"):
            QMessageBox.warning(self, "Move Database", "Database engine is unavailable.")
            return

        src_dir = Path(self.engine.catalog_path).parent.resolve()
        if use_default:
            dest_dir = get_default_db_dir(ignore_custom=True).resolve()
        else:
            picked = QFileDialog.getExistingDirectory(
                self, "Select Destination Folder for Database & Cache", str(src_dir)
            )
            if not picked:
                return
            dest_dir = Path(picked).resolve()

        if dest_dir == src_dir:
            self.lbl_maint_status.setText("Databases are already in that folder.")
            return

        if is_cloud_or_network_path(dest_dir):
            ans_cloud = QMessageBox.warning(
                self,
                "Cloud / Network Folder Warning",
                f"'{dest_dir}' appears to be a cloud-synced (OneDrive/Dropbox) or network path.\n\n"
                "SQLite databases in synced or network folders can suffer file locks or corruption. "
                "A local SSD/HDD folder is strongly recommended.\n\nProceed anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans_cloud != QMessageBox.Yes:
                return

        confirm = QMessageBox.question(
            self,
            "Move Database & Cache",
            f"Move catalog.db, thumbnails.db, and optional AI vectors:\n\n"
            f"From: {src_dir}\nTo:   {dest_dir}\n\n"
            "Background tasks will pause, databases will be copied and verified, "
            "and Essentials Photo Gallery will automatically restart.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if confirm != QMessageBox.Yes:
            return

        prog = QProgressDialog("Preparing databases for move...", "Cancel", 0, 100, self)
        prog.setWindowTitle("Moving Database & Cache")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setValue(0)
        QApplication.processEvents()

        try:
            mw = self.parent()
            if mw is not None and hasattr(mw, "prepare_for_db_relocation"):
                mw.prepare_for_db_relocation()
            else:
                self.engine.checkpoint_and_close_all()

            def _on_prog(done: int, total: int, fname: str) -> None:
                pct = int((done / max(1, total)) * 100)
                prog.setLabelText(f"Moving {fname} ({done / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB)...")
                prog.setValue(min(99, pct))
                QApplication.processEvents()

            migrate_database_directory(
                src_dir,
                dest_dir,
                progress_cb=_on_prog,
                cancel_cb=prog.wasCanceled,
            )
            prog.setValue(100)
            set_custom_db_dir(None if use_default else dest_dir)

            QMessageBox.information(
                self,
                "Move Complete",
                f"Databases were verified and moved to:\n{dest_dir}\n\n"
                "Essentials Photo Gallery will now restart.",
            )
            prog.close()

            # Relaunch cleanly so all pools, watchers, and map scheme handlers bind to the new directory
            if getattr(sys, "frozen", False):
                QProcess.startDetached(sys.executable, [])
            else:
                QProcess.startDetached(sys.executable, list(sys.argv))
            app_inst = QApplication.instance()
            if app_inst is not None:
                app_inst.quit()
        except InterruptedError:
            prog.close()
            self.lbl_maint_status.setText("Database move cancelled (original files untouched).")
        except Exception as exc:
            prog.close()
            QMessageBox.critical(self, "Move Failed", f"Could not move databases:\n{exc}")

    def _on_fresh_start_clicked(self) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Fresh Start — Reset Catalog?")
        box.setText("Delete the photo catalog and start completely fresh?")
        box.setInformativeText(
            "This permanently deletes your catalog database (catalog.db), cached thumbnails "
            "(thumbnails.db), semantic search index (semantic_vectors.db), and saved app "
            "preferences, clearing all indexed folders, tags, people, albums, and face matches.\n\n"
            "Your original photo and video files on disk and downloaded AI add-on models will NOT be deleted."
        )
        btn_reset = box.addButton("Reset && Fresh Start", QMessageBox.DestructiveRole)
        btn_cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.exec()
        if box.clickedButton() == btn_reset:
            self.fresh_start_requested = True
            self.accept()

    def _on_heal_faces_clicked(self) -> None:
        self.heal_faces_requested = True
        self.lbl_maint_status.setText("✓ Re-parse & heal face regions queued on close.")

    def _on_face_heal_requested(self) -> None:
        self.heal_faces_requested = True

    def pause_write_back_enabled(self) -> bool:
        return not self.chk_write_to_files.isChecked()

    def write_to_files_enabled(self) -> bool:
        return self.chk_write_to_files.isChecked()

    def write_raw_sidecars_enabled(self) -> bool:
        return self.chk_write_raw_sidecars.isChecked()

    def retention_days(self) -> int:
        return int(self.spin_retention.value())

    def selected_theme(self) -> str:
        return str(self.cmb_theme.currentData() or "wlpg_aero")

    def selected_icon_theme(self) -> str:
        return str(self.cmb_icon_theme.currentData() or "wlpg_aero")

    def show_dates(self) -> bool:
        return self.chk_show_dates.isChecked()

    def show_tags(self) -> bool:
        return self.chk_show_tags.isChecked()

    def show_people(self) -> bool:
        return self.chk_show_people.isChecked()

    def show_ratings(self) -> bool:
        return self.chk_show_ratings.isChecked()

    def show_places(self) -> bool:
        return self.chk_show_places.isChecked()

    def show_albums(self) -> bool:
        return self.chk_show_albums.isChecked()

    def show_cameras(self) -> bool:
        return self.chk_show_cameras.isChecked()

    def show_subjects(self) -> bool:
        return self.chk_show_subjects.isChecked()

    def tooltip_previews_enabled(self) -> bool:
        return True

    def find_people_enabled(self) -> bool:
        return self.chk_find_people.isChecked()

    def jpeg_quality(self) -> int:
        return int(self.slider_jpeg_quality.value())

    def save_copy_location(self) -> str:
        if getattr(self, "rad_save_ask", None) and self.rad_save_ask.isChecked():
            return "ask"
        if getattr(self, "rad_save_custom", None) and self.rad_save_custom.isChecked():
            return "custom"
        return "original"

    def save_copy_custom_folder(self) -> str:
        return self.txt_save_custom_folder.text().strip() if hasattr(self, "txt_save_custom_folder") else ""

    def save_copy_naming_pattern(self) -> str:
        return str(self.cmb_save_naming.currentData()) if hasattr(self, "cmb_save_naming") else "{stem}_edited"

    def save_copy_switch_view(self) -> bool:
        return self.chk_save_switch_view.isChecked() if hasattr(self, "chk_save_switch_view") else True

    def unsaved_edits_action(self) -> str:
        return str(self.cmb_unsaved_action.currentData()) if hasattr(self, "cmb_unsaved_action") else "prompt"

    def auto_check_updates(self) -> bool:
        return self.chk_auto_check_updates.isChecked() if hasattr(self, "chk_auto_check_updates") else True

    def update_check_frequency(self) -> str:
        from src.version import DEFAULT_UPDATE_FREQUENCY

        return (
            str(self.cmb_update_frequency.currentData() or DEFAULT_UPDATE_FREQUENCY)
            if hasattr(self, "cmb_update_frequency")
            else DEFAULT_UPDATE_FREQUENCY
        )


def compute_resize_target(
    src_w: int,
    src_h: int,
    mode: str = "long_edge",
    max_dim: int = 1024,
    target_w: int = 1024,
    target_h: int = 768,
    percent: int = 50,
    lock_aspect: bool = True,
    center_crop: bool = False,
    no_upscale: bool = True,
) -> tuple[int, int, bool]:
    """
    Computes (out_w, out_h, use_center_crop) for the given source dimensions and resize settings.
    """
    src_w = max(1, int(src_w))
    src_h = max(1, int(src_h))

    if mode == "percent":
        pct = max(1, min(100, int(percent))) if no_upscale else max(1, int(percent))
        scale = pct / 100.0
        return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False

    if mode == "exact":
        tw = max(1, int(target_w))
        th = max(1, int(target_h))
        if no_upscale and src_w <= tw and src_h <= th:
            return src_w, src_h, False
        if not lock_aspect and center_crop:
            return tw, th, True
        if lock_aspect:
            scale = min(tw / float(src_w), th / float(src_h))
            if no_upscale and scale >= 1.0:
                return src_w, src_h, False
            return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False
        if no_upscale:
            return min(src_w, tw), min(src_h, th), False
        return tw, th, False

    # Default: "long_edge"
    md = max(1, int(max_dim))
    cur_max = max(src_w, src_h)
    if no_upscale and cur_max <= md:
        return src_w, src_h, False
    scale = md / float(cur_max)
    return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False


def _estimate_resized_file_bytes(out_w: int, out_h: int, fmt_ext: str, quality: int) -> int:
    """Estimates output file size in bytes for live UI preview."""
    px = max(1, int(out_w) * int(out_h))
    ext = fmt_ext.lower()
    if ext == ".png":
        return int(px * 1.8)
    q_norm = max(0.1, min(1.0, float(quality) / 100.0))
    jpeg_bpp = 0.12 + 1.85 * (q_norm ** 2.2)
    if ext == ".webp":
        return int(px * jpeg_bpp * 0.72 / 1.0)
    return int(px * jpeg_bpp)


def _format_bytes_human(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"~{num_bytes} B"
    kb = num_bytes / 1024.0
    if kb < 1024.0:
        return f"~{int(round(kb))} KB"
    return f"~{kb / 1024.0:.1f} MB"


def _resolve_output_format_and_ext(src_ext: str, out_format: str) -> tuple[str, str]:
    fmt_key = (out_format or "same").lower()
    if fmt_key == "jpeg":
        return "JPEG", ".jpg"
    if fmt_key == "webp":
        return "WEBP", ".webp"
    if fmt_key == "png":
        return "PNG", ".png"

    ext = (src_ext or ".jpg").lower()
    if ext in (".jpg", ".jpeg"):
        return "JPEG", src_ext or ".jpg"
    if ext == ".webp":
        return "WEBP", ".webp"
    if ext == ".png":
        return "PNG", ".png"
    return "JPEG", ".jpg"


def _resolve_export_filename_stem(
    src: Path,
    *,
    naming_pattern: str = "auto",
    resize_enabled: bool = False,
    mode: str = "long_edge",
    out_w: int = 0,
    out_h: int = 0,
    ext: str = ".jpg",
) -> str:
    """Resolve the output filename stem for Export / Resize using friendly presets or custom tokens."""
    import time as _time

    stem = src.stem
    pat = (naming_pattern or "auto").strip()
    size_tag = (
        f"{max(out_w, out_h)}px"
        if (resize_enabled and mode == "long_edge")
        else (f"{out_w}x{out_h}" if resize_enabled else "orig")
    )
    if pat in ("", "auto"):
        if resize_enabled:
            return f"{stem}_{size_tag}"
        src_ext = (src.suffix or "").lower()
        return stem if src_ext != ext.lower() else f"{stem}_export"

    if "{stem}" not in pat and "{size}" not in pat and "{w}" not in pat and "{h}" not in pat and "{date}" not in pat:
        # Plain suffix or exact stem
        if pat.startswith("_") or pat.startswith("-"):
            return f"{stem}{pat}"
        return pat

    date_str = _time.strftime("%Y%m%d")
    resolved = (
        pat.replace("{stem}", stem)
        .replace("{size}", size_tag)
        .replace("{w}", str(out_w))
        .replace("{h}", str(out_h))
        .replace("{date}", date_str)
    )
    # Sanitize Windows-invalid filename characters
    for bad in '<>:"/\\|?*':
        resolved = resolved.replace(bad, "_")
    return resolved.strip() or f"{stem}_export"


def _process_single_resize(
    src: Path,
    out_dir: Path,
    *,
    resize_enabled: bool = True,
    mode: str = "long_edge",
    max_dim: int = 1024,
    target_w: int = 1024,
    target_h: int = 768,
    percent: int = 50,
    lock_aspect: bool = True,
    center_crop: bool = False,
    no_upscale: bool = True,
    out_format: str = "same",
    quality: int = 88,
    strip_metadata: bool = False,
    naming_pattern: str = "auto",
    in_memory_image: Image.Image | None = None,
) -> Path | None:
    """Resizes/exports one image (or in-memory rendered image) and writes a non-destructive copy."""
    exif_bytes: bytes | None = None
    if in_memory_image is not None:
        img = in_memory_image.copy()
        if not strip_metadata and src.exists():
            try:
                with Image.open(src) as disk_img:
                    exif_bytes = disk_img.info.get("exif")
            except Exception:
                exif_bytes = None
    else:
        if not src.exists():
            return None
        with Image.open(src) as opened:
            exif_bytes = None if strip_metadata else opened.info.get("exif")
            img = ImageOps.exif_transpose(opened).copy()

    src_w, src_h = img.size
    if resize_enabled:
        out_w, out_h, use_crop = compute_resize_target(
            src_w,
            src_h,
            mode=mode,
            max_dim=max_dim,
            target_w=target_w,
            target_h=target_h,
            percent=percent,
            lock_aspect=lock_aspect,
            center_crop=center_crop,
            no_upscale=no_upscale,
        )
        if use_crop:
            res_img = ImageOps.fit(img, (out_w, out_h), method=Image.Resampling.LANCZOS)
        elif (out_w, out_h) != (src_w, src_h):
            res_img = img.resize((out_w, out_h), Image.Resampling.LANCZOS)
        else:
            res_img = img
    else:
        out_w, out_h = src_w, src_h
        res_img = img

    pil_fmt, ext = _resolve_output_format_and_ext(src.suffix or ".jpg", out_format)
    if pil_fmt == "JPEG" and res_img.mode not in ("RGB", "L"):
        res_img = res_img.convert("RGB")

    base_target_stem = _resolve_export_filename_stem(
        src,
        naming_pattern=naming_pattern,
        resize_enabled=resize_enabled,
        mode=mode,
        out_w=out_w,
        out_h=out_h,
        ext=ext,
    )

    target = out_dir / f"{base_target_stem}{ext}"
    if target.exists() or (src.exists() and target.resolve() == src.resolve()):
        c = 2
        while (out_dir / f"{base_target_stem}_{c}{ext}").exists():
            c += 1
        target = out_dir / f"{base_target_stem}_{c}{ext}"

    save_kwargs: dict[str, Any] = {"format": pil_fmt}
    if pil_fmt in ("JPEG", "WEBP"):
        save_kwargs["quality"] = max(1, min(100, int(quality)))
    if strip_metadata:
        for meta_key in ("exif", "XML:com.adobe.xmp", "xmp", "photoshop", "iptc"):
            res_img.info.pop(meta_key, None)
    elif exif_bytes and pil_fmt in ("JPEG", "WEBP"):
        save_kwargs["exif"] = exif_bytes

    res_img.save(target, **save_kwargs)
    return target


class _ResizeWorker(QThread):
    progress = Signal(int, int)  # current, total
    finished_batch = Signal(list)  # list[Path]

    def __init__(
        self,
        file_paths: list[Path],
        max_dim: int = 1024,
        out_dir: Path = Path("."),
        parent: QObject | None = None,
        *,
        resize_enabled: bool = True,
        mode: str = "long_edge",
        target_w: int = 1024,
        target_h: int = 768,
        percent: int = 50,
        lock_aspect: bool = True,
        center_crop: bool = False,
        no_upscale: bool = True,
        out_format: str = "same",
        quality: int = 88,
        strip_metadata: bool = False,
        naming_pattern: str = "auto",
        in_memory_image: Image.Image | None = None,
    ) -> None:
        super().__init__(parent)
        self.file_paths = file_paths
        self.max_dim = max_dim
        self.out_dir = out_dir
        self.resize_enabled = bool(resize_enabled)
        self.mode = mode
        self.target_w = target_w
        self.target_h = target_h
        self.percent = percent
        self.lock_aspect = lock_aspect
        self.center_crop = center_crop
        self.no_upscale = no_upscale
        self.out_format = out_format
        self.quality = quality
        self.strip_metadata = strip_metadata
        self.naming_pattern = naming_pattern
        self.in_memory_image = in_memory_image

    def run(self) -> None:
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        generated: list[Path] = []
        total = len(self.file_paths)
        for i, src in enumerate(self.file_paths):
            try:
                mem_img = self.in_memory_image if (i == 0 and total == 1) else None
                out_path = _process_single_resize(
                    src,
                    self.out_dir,
                    resize_enabled=self.resize_enabled,
                    mode=self.mode,
                    max_dim=self.max_dim,
                    target_w=self.target_w,
                    target_h=self.target_h,
                    percent=self.percent,
                    lock_aspect=self.lock_aspect,
                    center_crop=self.center_crop,
                    no_upscale=self.no_upscale,
                    out_format=self.out_format,
                    quality=self.quality,
                    strip_metadata=self.strip_metadata,
                    naming_pattern=self.naming_pattern,
                    in_memory_image=mem_img,
                )
                if out_path is not None:
                    generated.append(out_path)
            except Exception:
                pass
            self.progress.emit(i + 1, total)

        self.finished_batch.emit(generated)


class ResizePhotoDialog(QDialog):
    """
    Unified Resize dialog for both Gallery batch resizing and Single Image View
    ('Save Resized Copy...'). Supports Fit within (Long Edge), Exact WxH (with
    aspect lock and optional center-crop to fill), Percentage (%), saved custom
    presets in QSettings, live resolution/size readout, format/quality, and
    metadata stripping.
    """

    _SETTINGS_KEY = "resize/custom_presets"
    _session_state: dict[str, Any] | None = None

    def __init__(
        self,
        file_paths: Sequence[Path | str],
        parent: QWidget | None = None,
        *,
        in_memory_image: Image.Image | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export / Resize")
        self.setWindowIcon(make_wlpg_icon("gallery", 16))
        self.setMinimumWidth(480)

        self.file_paths = [Path(p) for p in file_paths]
        self._in_memory_image = in_memory_image
        self.generated_files: list[Path] = []
        self._updating_exact_inputs = False

        # Probe single-image source dimensions for live preview
        self._single_src_size: tuple[int, int] | None = None
        if len(self.file_paths) == 1:
            if self._in_memory_image is not None:
                self._single_src_size = self._in_memory_image.size
            elif self.file_paths[0].exists():
                try:
                    with Image.open(self.file_paths[0]) as im:
                        im_t = ImageOps.exif_transpose(im)
                        self._single_src_size = im_t.size
                except Exception:
                    self._single_src_size = None

        initial_dir = Path.home()
        for p in self.file_paths:
            if p.parent.exists():
                initial_dir = p.parent
                break

        self._custom_presets: list[dict[str, Any]] = self._load_custom_presets()

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(18, 16, 18, 16)
        vbox.setSpacing(12)

        from src.ui.theme_tokens import get_theme_tokens

        is_dark = bool(
            is_dark_theme(getattr(parent, "current_theme", ""))
            or (self.palette().window().color().lightness() < 128)
        )
        tok = get_theme_tokens(getattr(parent, "current_theme", None), is_dark=is_dark)

        # 1. Header + Friendly Subtitle
        lbl_title = QLabel("Export / Resize", self)
        lbl_title.setFont(QFont("Segoe UI", 14, QFont.DemiBold))
        lbl_title.setProperty("uiRole", "heading")
        vbox.addWidget(lbl_title)

        n_files = len(self.file_paths)
        lbl_sub = QLabel(
            f"Exporting {n_files} {'photo' if n_files == 1 else 'photos'} — originals on disk are never modified.",
            self,
        )
        lbl_sub.setFont(QFont("Segoe UI", 8.5))
        lbl_sub.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
        vbox.addWidget(lbl_sub)

        # 2. Photo Size Group Box (Size preset selector first, custom dimensions tucked cleanly inside)
        class _ResizeModeContainer(QGroupBox):
            toggled = Signal(bool)

            def __init__(self, title: str, parent_w: QWidget | None = None) -> None:
                super().__init__(title, parent_w)
                self._checked_state: bool = False

            def isChecked(self) -> bool:
                return self._checked_state

            def setChecked(self, checked: bool) -> None:
                new_v = bool(checked)
                if self._checked_state != new_v:
                    self._checked_state = new_v
                    if not self.signalsBlocked():
                        self.toggled.emit(new_v)

        self.mode_group = _ResizeModeContainer("Photo Size", self)
        mode_group = self.mode_group
        mode_layout = QVBoxLayout(mode_group)
        mode_layout.setSpacing(8)

        # Size Preset Row (Original size default; Delete button appears for saved custom presets)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        lbl_preset = QLabel("Size:", mode_group)
        lbl_preset.setFont(QFont("Segoe UI", 9))
        preset_row.addWidget(lbl_preset)

        self.cmb_size = QComboBox(mode_group)
        self.cmb_size.setFont(QFont("Segoe UI", 9))
        self._rebuild_presets_combo(select_index=0)  # Default: Original size (No resize)
        preset_row.addWidget(self.cmb_size, 1)

        self.btn_delete_preset = QPushButton("✕", mode_group)
        self.btn_delete_preset.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.btn_delete_preset.setMinimumWidth(30)
        self.btn_delete_preset.setFixedWidth(30)
        self.btn_delete_preset.setToolTip("Delete selected custom preset")
        self.btn_delete_preset.clicked.connect(self._on_delete_preset_clicked)
        self.btn_delete_preset.setVisible(False)
        preset_row.addWidget(self.btn_delete_preset)
        mode_layout.addLayout(preset_row)

        # Progressive-disclosure toggle for custom dimensions
        self.btn_toggle_custom_dims = QPushButton("▸ Customize dimensions && scaling", mode_group)
        self.btn_toggle_custom_dims.setFlat(True)
        self.btn_toggle_custom_dims.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_custom_dims.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; color: {tok.accent}; "
            "text-align: left; padding: 2px 0px; font-size: 8.5pt; }}"
            "QPushButton:hover { text-decoration: underline; }"
        )
        mode_layout.addWidget(self.btn_toggle_custom_dims)

        self._custom_dims_box = QWidget(mode_group)
        custom_lay = QVBoxLayout(self._custom_dims_box)
        custom_lay.setContentsMargins(6, 4, 0, 2)
        custom_lay.setSpacing(7)

        self.mode_btn_group = QButtonGroup(self)

        # Mode A: Fit within (Long Edge)
        row_long = QHBoxLayout()
        self.rb_mode_long_edge = QRadioButton("Fit within (Long Edge):", self._custom_dims_box)
        self.rb_mode_long_edge.setChecked(True)
        self.mode_btn_group.addButton(self.rb_mode_long_edge)
        row_long.addWidget(self.rb_mode_long_edge)

        self.txt_dim = QLineEdit(self._custom_dims_box)
        self.txt_dim.setValidator(QIntValidator(1, 99999, self))
        self.txt_dim.setText("1024")
        self.txt_dim.setFixedWidth(84)
        row_long.addWidget(self.txt_dim)
        row_long.addWidget(QLabel("px", self._custom_dims_box))
        row_long.addStretch(1)
        custom_lay.addLayout(row_long)

        # Mode B: Exact W x H
        row_exact = QHBoxLayout()
        self.rb_mode_exact = QRadioButton("Exact W × H:", self._custom_dims_box)
        self.mode_btn_group.addButton(self.rb_mode_exact)
        row_exact.addWidget(self.rb_mode_exact)

        init_w = str(self._single_src_size[0]) if self._single_src_size else "1024"
        init_h = str(self._single_src_size[1]) if self._single_src_size else "768"
        self.txt_exact_w = QLineEdit(init_w, self._custom_dims_box)
        self.txt_exact_w.setValidator(QIntValidator(1, 99999, self))
        self.txt_exact_w.setFixedWidth(72)
        self.txt_exact_h = QLineEdit(init_h, self._custom_dims_box)
        self.txt_exact_h.setValidator(QIntValidator(1, 99999, self))
        self.txt_exact_h.setFixedWidth(72)
        row_exact.addWidget(self.txt_exact_w)
        row_exact.addWidget(QLabel("×", self._custom_dims_box))
        row_exact.addWidget(self.txt_exact_h)
        row_exact.addWidget(QLabel("px", self._custom_dims_box))
        row_exact.addStretch(1)
        custom_lay.addLayout(row_exact)

        row_exact_opts = QHBoxLayout()
        row_exact_opts.setContentsMargins(22, 0, 0, 0)
        self.chk_lock_aspect = QCheckBox("Lock aspect ratio", self._custom_dims_box)
        self.chk_lock_aspect.setChecked(True)
        self.chk_center_crop = QCheckBox("Center-crop to fill", self._custom_dims_box)
        self.chk_center_crop.setChecked(False)
        self.chk_center_crop.setEnabled(False)
        row_exact_opts.addWidget(self.chk_lock_aspect)
        row_exact_opts.addWidget(self.chk_center_crop)
        row_exact_opts.addStretch(1)
        custom_lay.addLayout(row_exact_opts)

        # Mode C: Percentage (%)
        row_pct = QHBoxLayout()
        self.rb_mode_percent = QRadioButton("Percentage:", self._custom_dims_box)
        self.mode_btn_group.addButton(self.rb_mode_percent)
        row_pct.addWidget(self.rb_mode_percent)

        self.spin_percent = QSpinBox(self._custom_dims_box)
        self.spin_percent.setRange(10, 100)
        self.spin_percent.setValue(50)
        self.spin_percent.setSuffix("%")
        self.spin_percent.setFixedWidth(84)
        row_pct.addWidget(self.spin_percent)
        row_pct.addStretch(1)
        custom_lay.addLayout(row_pct)

        no_up_row = QHBoxLayout()
        self.chk_no_upscale = QCheckBox("Do not enlarge smaller photos", self._custom_dims_box)
        self.chk_no_upscale.setChecked(True)
        no_up_row.addWidget(self.chk_no_upscale)
        no_up_row.addStretch(1)

        self.btn_save_preset = QPushButton("+ Save Preset", self._custom_dims_box)
        self.btn_save_preset.setFont(QFont("Segoe UI", 8.5))
        self.btn_save_preset.setToolTip("Save these custom dimensions & format settings as a reusable preset")
        self.btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        no_up_row.addWidget(self.btn_save_preset)
        custom_lay.addLayout(no_up_row)

        self._custom_dims_box.setVisible(False)
        mode_layout.addWidget(self._custom_dims_box)
        self.btn_toggle_custom_dims.clicked.connect(self._toggle_custom_dims_drawer)

        vbox.addWidget(mode_group)

        # 4. Output Format, Quality & Privacy
        out_group = QGroupBox("Format && Privacy", self)
        out_grid = QGridLayout(out_group)
        out_grid.setHorizontalSpacing(10)
        out_grid.setVerticalSpacing(6)

        out_grid.addWidget(QLabel("Format:", out_group), 0, 0)
        self.cmb_format = QComboBox(out_group)
        self.cmb_format.addItem("Same as original", "same")
        self.cmb_format.addItem("JPEG", "jpeg")
        self.cmb_format.addItem("WebP", "webp")
        self.cmb_format.addItem("PNG", "png")
        out_grid.addWidget(self.cmb_format, 0, 1)

        out_grid.addWidget(QLabel("Quality:", out_group), 0, 2)
        q_row = QHBoxLayout()
        self.slider_quality = QSlider(Qt.Horizontal, out_group)
        self.slider_quality.setRange(50, 100)
        self.slider_quality.setValue(88)
        self.lbl_quality_val = QLabel("88%", out_group)
        self.lbl_quality_val.setFixedWidth(36)
        q_row.addWidget(self.slider_quality, 1)
        q_row.addWidget(self.lbl_quality_val)
        out_grid.addLayout(q_row, 0, 3)

        self.chk_strip_metadata = QCheckBox("Strip GPS && EXIF metadata", out_group)
        self.chk_strip_metadata.setChecked(False)
        out_grid.addWidget(self.chk_strip_metadata, 1, 0, 1, 4)

        out_grid.addWidget(QLabel("File name:", out_group), 2, 0)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self.cmb_naming = QComboBox(out_group)
        self.cmb_naming.addItem("Auto (name + size / _export)", "auto")
        self.cmb_naming.addItem("name_export", "{stem}_export")
        self.cmb_naming.addItem("name_size (e.g. _1024px)", "{stem}_{size}")
        self.cmb_naming.addItem("name_edited", "{stem}_edited")
        self.cmb_naming.addItem("Keep original name", "{stem}")
        self.cmb_naming.addItem("Custom...", "__custom__")
        name_row.addWidget(self.cmb_naming, 1)

        self.txt_naming_custom = QLineEdit(out_group)
        self.txt_naming_custom.setPlaceholderText("{stem}_{size}")
        self.txt_naming_custom.setToolTip("Tokens: {stem}, {size}, {w}, {h}, {date}")
        self.txt_naming_custom.setVisible(False)
        name_row.addWidget(self.txt_naming_custom, 1)
        out_grid.addLayout(name_row, 2, 1, 1, 3)

        vbox.addWidget(out_group)

        # 5. Live Output Size Summary (plain text, no box)
        self.lbl_preview_summary = QLabel("", self)
        self.lbl_preview_summary.setProperty("uiRole", "muted")
        self.lbl_preview_summary.setWordWrap(True)
        self.lbl_preview_summary.setStyleSheet(
            f"color: {tok.text_secondary}; background: transparent; border: none; font-size: 9pt;"
        )
        vbox.addWidget(self.lbl_preview_summary)

        # 6. Save to: Path + Browse...
        lbl_save = QLabel("Save to folder:", self)
        lbl_save.setFont(QFont("Segoe UI", 9))
        vbox.addWidget(lbl_save)

        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self.txt_save_path = QLineEdit(str(initial_dir), self)
        self.txt_save_path.setFont(QFont("Segoe UI", 9))
        save_row.addWidget(self.txt_save_path, 1)

        self.btn_browse = QPushButton("Browse...", self)
        self.btn_browse.setFont(QFont("Segoe UI", 9))
        self.btn_browse.clicked.connect(self._on_browse_clicked)
        save_row.addWidget(self.btn_browse)
        vbox.addLayout(save_row)

        self.lbl_preview_filename = QLabel("", self)
        self.lbl_preview_filename.setProperty("uiRole", "muted")
        self.lbl_preview_filename.setWordWrap(True)
        self.lbl_preview_filename.setStyleSheet(
            f"color: {tok.text_secondary}; background: transparent; border: none; "
            "font-size: 9pt; font-style: italic;"
        )
        vbox.addWidget(self.lbl_preview_filename)

        # Progress bar (visible during batch resizing)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(18)
        self.progress_bar.setVisible(False)
        vbox.addWidget(self.progress_bar)

        # 7. Action Buttons (Right-aligned with Primary Export CTA)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setFont(QFont("Segoe UI", 9))
        self.btn_cancel.setMinimumWidth(84)
        self.btn_cancel.setFixedHeight(30)
        self.btn_cancel.clicked.connect(self.reject)

        export_label = "Export" if len(self.file_paths) == 1 else f"Export {len(self.file_paths)} Photos"
        self.btn_resize = QPushButton(export_label, self)
        self.btn_resize.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        self.btn_resize.setDefault(True)
        self.btn_resize.setMinimumWidth(120)
        self.btn_resize.setFixedHeight(30)
        self.btn_resize.setStyleSheet(
            f"QPushButton {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border: none; border-radius: 5px; padding: 0 16px; }}"
            f"QPushButton:hover {{ background-color: {tok.accent_hover}; }}"
            "QPushButton:disabled { opacity: 0.5; }"
        )
        self.btn_resize.clicked.connect(self._on_resize_clicked)

        btn_row.addWidget(self.btn_resize)
        btn_row.addWidget(self.btn_cancel)
        vbox.addLayout(btn_row)

        self._worker: _ResizeWorker | None = None

        # Wire signals
        self.mode_group.toggled.connect(self._on_resize_toggled)
        self.cmb_size.currentIndexChanged.connect(self._on_size_combo_changed)
        self.txt_dim.textChanged.connect(self._on_dim_text_changed)
        self.rb_mode_long_edge.toggled.connect(self._on_mode_changed)
        self.rb_mode_exact.toggled.connect(self._on_mode_changed)
        self.rb_mode_percent.toggled.connect(self._on_mode_changed)
        self.txt_exact_w.textEdited.connect(self._on_exact_w_edited)
        self.txt_exact_h.textEdited.connect(self._on_exact_h_edited)
        self.chk_lock_aspect.toggled.connect(self._on_lock_aspect_toggled)
        self.chk_center_crop.toggled.connect(self._update_preview_summary)
        self.spin_percent.valueChanged.connect(self._update_preview_summary)
        self.chk_no_upscale.toggled.connect(self._update_preview_summary)
        self.cmb_format.currentIndexChanged.connect(self._on_format_or_quality_changed)
        self.slider_quality.valueChanged.connect(self._on_format_or_quality_changed)
        self.cmb_naming.currentIndexChanged.connect(self._on_naming_combo_changed)
        self.txt_naming_custom.textChanged.connect(self._update_preview_summary)

        self._restore_session_state()
        self._sync_mode_enabled_states()
        self._on_format_or_quality_changed()
        self._update_preview_summary()
        self.adjustSize()

    # ------------------------------------------------------------------
    # Preset Persistence
    # ------------------------------------------------------------------
    def _load_custom_presets(self) -> list[dict[str, Any]]:
        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        raw = settings.value(self._SETTINGS_KEY, "[]")
        try:
            items = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except Exception:
            items = []
        return [it for it in items if isinstance(it, dict) and "name" in it]

    def _save_custom_presets(self) -> None:
        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        settings.setValue(self._SETTINGS_KEY, json.dumps(self._custom_presets))

    def _rebuild_presets_combo(self, select_index: int | None = None, select_name: str | None = None) -> None:
        self.cmb_size.blockSignals(True)
        try:
            self.cmb_size.clear()
            self.cmb_size.addItem("Original size (No resize)", {"resize_enabled": False})
            self.cmb_size.addItem("Small — 640 px", {"resize_enabled": True, "mode": "long_edge", "dim": 640})
            self.cmb_size.addItem("Medium — 1024 px", {"resize_enabled": True, "mode": "long_edge", "dim": 1024})
            self.cmb_size.addItem("Full HD — 1920 px", {"resize_enabled": True, "mode": "long_edge", "dim": 1920})
            self.cmb_size.addItem("4K — 3840 px", {"resize_enabled": True, "mode": "long_edge", "dim": 3840})
            self.cmb_size.addItem("Custom", None)
            for p in self._custom_presets:
                self.cmb_size.addItem(str(p["name"]), {"custom": True, **p})

            if select_name is not None:
                idx = self.cmb_size.findText(select_name)
                self.cmb_size.setCurrentIndex(idx if idx >= 0 else 5)
            elif select_index is not None:
                self.cmb_size.setCurrentIndex(select_index)
        finally:
            self.cmb_size.blockSignals(False)

    def save_custom_preset(self, name: str) -> None:
        cfg = self._current_resize_config()
        entry: dict[str, Any] = {
            "name": name.strip(),
            "resize_enabled": bool(cfg["resize_enabled"]),
            "mode": cfg["mode"],
            "no_upscale": bool(cfg["no_upscale"]),
            "out_format": str(cfg["out_format"]),
            "quality": int(cfg["quality"]),
            "strip_metadata": bool(cfg["strip_metadata"]),
        }
        if cfg["mode"] == "long_edge":
            entry["dim"] = cfg["max_dim"]
        elif cfg["mode"] == "exact":
            entry["w"] = cfg["target_w"]
            entry["h"] = cfg["target_h"]
            entry["lock_aspect"] = cfg["lock_aspect"]
            entry["center_crop"] = cfg["center_crop"]
        else:
            entry["percent"] = cfg["percent"]
        self._custom_presets = [p for p in self._custom_presets if p.get("name") != entry["name"]]
        self._custom_presets.append(entry)
        self._save_custom_presets()
        self._rebuild_presets_combo(select_name=entry["name"])
        self.btn_delete_preset.setVisible(True)

    def _on_save_preset_clicked(self) -> None:
        cfg = self._current_resize_config()
        if not cfg["resize_enabled"]:
            fmt = str(cfg["out_format"]).upper() if cfg["out_format"] != "same" else "Original"
            default_name = f"Original ({fmt})"
        elif cfg["mode"] == "long_edge":
            default_name = f"Custom {cfg['max_dim']} px"
        elif cfg["mode"] == "exact":
            default_name = f"Custom {cfg['target_w']}×{cfg['target_h']}"
        else:
            default_name = f"Scale {cfg['percent']}%"
        name, ok = QInputDialog.getText(self, "Save Export Preset", "Preset name:", text=default_name)
        if ok and name.strip():
            self.save_custom_preset(name.strip())

    def _on_delete_preset_clicked(self) -> None:
        data = self.cmb_size.currentData()
        if not isinstance(data, dict) or not data.get("custom"):
            return
        name = self.cmb_size.currentText()
        self._custom_presets = [p for p in self._custom_presets if p.get("name") != name]
        self._save_custom_presets()
        self._rebuild_presets_combo(select_index=2)
        self._on_size_combo_changed(2)

    # ------------------------------------------------------------------
    # Mode & Input Synchronization
    # ------------------------------------------------------------------
    def active_mode(self) -> str:
        if self.rb_mode_exact.isChecked():
            return "exact"
        if self.rb_mode_percent.isChecked():
            return "percent"
        return "long_edge"

    def _toggle_custom_dims_drawer(self) -> None:
        vis = self._custom_dims_box.isHidden()
        if vis and not self.mode_group.isChecked():
            self.mode_group.blockSignals(True)
            self.mode_group.setChecked(True)
            self.mode_group.blockSignals(False)
            if self.cmb_size.currentIndex() == 0:
                self.cmb_size.blockSignals(True)
                self.cmb_size.setCurrentIndex(5)  # Custom
                self.cmb_size.blockSignals(False)
        self._custom_dims_box.setVisible(vis)
        self.btn_toggle_custom_dims.setText(
            "▾ Customize dimensions && scaling" if vis else "▸ Customize dimensions && scaling"
        )
        self._sync_mode_enabled_states()
        self._update_preview_summary()
        self.adjustSize()

    def _on_resize_toggled(self, checked: bool) -> None:
        if not checked:
            self.cmb_size.blockSignals(True)
            self.cmb_size.setCurrentIndex(0)  # Original size (No resize)
            self.cmb_size.blockSignals(False)
            self.btn_delete_preset.setVisible(False)
            self._custom_dims_box.setVisible(False)
            self.btn_toggle_custom_dims.setText("▸ Customize dimensions && scaling")
        else:
            if self.cmb_size.currentIndex() == 0:
                self.cmb_size.blockSignals(True)
                self.cmb_size.setCurrentIndex(5)  # Custom
                self.cmb_size.blockSignals(False)
        self._sync_mode_enabled_states()
        self._update_preview_summary()
        self.adjustSize()

    def _sync_mode_enabled_states(self) -> None:
        is_resizing = self.mode_group.isChecked()
        self.btn_toggle_custom_dims.setVisible(True)
        if not is_resizing:
            self._custom_dims_box.setVisible(False)
            self.btn_toggle_custom_dims.setText("▸ Customize dimensions && scaling")
            return
        mode = self.active_mode()
        self.txt_dim.setEnabled(mode == "long_edge")
        self.txt_exact_w.setEnabled(mode == "exact")
        self.txt_exact_h.setEnabled(mode == "exact")
        self.chk_lock_aspect.setEnabled(mode == "exact")
        self.chk_center_crop.setEnabled(mode == "exact" and not self.chk_lock_aspect.isChecked())
        self.spin_percent.setEnabled(mode == "percent")

    def _on_mode_changed(self) -> None:
        if not self.mode_group.isChecked():
            self.mode_group.blockSignals(True)
            self.mode_group.setChecked(True)
            self.mode_group.blockSignals(False)
            if self.cmb_size.currentIndex() == 0:
                self.cmb_size.blockSignals(True)
                self.cmb_size.setCurrentIndex(5)
                self.cmb_size.blockSignals(False)
        self._sync_mode_enabled_states()
        self._update_preview_summary()

    def _on_size_combo_changed(self, _index: int) -> None:
        data = self.cmb_size.currentData()
        is_custom_saved = isinstance(data, dict) and bool(data.get("custom"))
        self.btn_delete_preset.setVisible(is_custom_saved)
        if not isinstance(data, dict):
            # "Custom" selected -> enable resize and expand custom dimensions drawer
            self.mode_group.blockSignals(True)
            self.mode_group.setChecked(True)
            self.mode_group.blockSignals(False)
            self.btn_toggle_custom_dims.setVisible(True)
            self._custom_dims_box.setVisible(True)
            self.btn_toggle_custom_dims.setText("▾ Customize dimensions && scaling")
            self._sync_mode_enabled_states()
            self._update_preview_summary()
            self.adjustSize()
            return

        resize_enabled = bool(data.get("resize_enabled", True))
        self.mode_group.blockSignals(True)
        self.mode_group.setChecked(resize_enabled)
        self.mode_group.blockSignals(False)

        if "no_upscale" in data:
            self.chk_no_upscale.setChecked(bool(data["no_upscale"]))
        if "out_format" in data:
            fmt_idx = self.cmb_format.findData(str(data["out_format"]))
            if fmt_idx >= 0:
                self.cmb_format.blockSignals(True)
                self.cmb_format.setCurrentIndex(fmt_idx)
                self.cmb_format.blockSignals(False)
        if "quality" in data:
            self.slider_quality.blockSignals(True)
            self.slider_quality.setValue(int(data["quality"]))
            self.slider_quality.blockSignals(False)
        if "strip_metadata" in data:
            self.chk_strip_metadata.setChecked(bool(data["strip_metadata"]))

        mode = data.get("mode", "long_edge")
        if mode == "long_edge" and "dim" in data:
            self.rb_mode_long_edge.setChecked(True)
            self.txt_dim.blockSignals(True)
            self.txt_dim.setText(str(int(data.get("dim", 1024))))
            self.txt_dim.blockSignals(False)
        elif mode == "exact":
            self.rb_mode_exact.setChecked(True)
            self._updating_exact_inputs = True
            try:
                self.txt_exact_w.setText(str(int(data.get("w", 1024))))
                self.txt_exact_h.setText(str(int(data.get("h", 768))))
                self.chk_lock_aspect.setChecked(bool(data.get("lock_aspect", True)))
                self.chk_center_crop.setChecked(bool(data.get("center_crop", False)))
            finally:
                self._updating_exact_inputs = False
        elif mode == "percent":
            self.rb_mode_percent.setChecked(True)
            self.spin_percent.setValue(int(data.get("percent", 50)))

        self._sync_mode_enabled_states()
        self._on_format_or_quality_changed()
        self._update_preview_summary()

    def _on_dim_text_changed(self, text: str) -> None:
        val = int(text) if text.strip().isdigit() else None
        self.cmb_size.blockSignals(True)
        preset_map = {640: 1, 1024: 2, 1920: 3, 3840: 4}
        self.cmb_size.setCurrentIndex(preset_map.get(val, 5))
        self.cmb_size.blockSignals(False)
        self.btn_delete_preset.setVisible(False)
        self._update_preview_summary()

    def _on_exact_w_edited(self, text: str) -> None:
        if self._updating_exact_inputs:
            return
        if self.chk_lock_aspect.isChecked() and self._single_src_size and text.strip().isdigit():
            w_val = int(text.strip())
            sw, sh = self._single_src_size
            if w_val > 0 and sw > 0 and sh > 0:
                self._updating_exact_inputs = True
                try:
                    self.txt_exact_h.setText(str(max(1, int(round(w_val * (sh / float(sw)))))))
                finally:
                    self._updating_exact_inputs = False
        self._update_preview_summary()

    def _on_exact_h_edited(self, text: str) -> None:
        if self._updating_exact_inputs:
            return
        if self.chk_lock_aspect.isChecked() and self._single_src_size and text.strip().isdigit():
            h_val = int(text.strip())
            sw, sh = self._single_src_size
            if h_val > 0 and sw > 0 and sh > 0:
                self._updating_exact_inputs = True
                try:
                    self.txt_exact_w.setText(str(max(1, int(round(h_val * (sw / float(sh)))))))
                finally:
                    self._updating_exact_inputs = False
        self._update_preview_summary()

    def _on_lock_aspect_toggled(self, checked: bool) -> None:
        self.chk_center_crop.setEnabled(self.active_mode() == "exact" and not checked)
        if checked:
            self.chk_center_crop.setChecked(False)
        self._update_preview_summary()

    def _on_format_or_quality_changed(self) -> None:
        q = self.slider_quality.value()
        self.lbl_quality_val.setText(f"{q}%")
        fmt_choice = str(self.cmb_format.currentData() or "same")
        src_ext = self.file_paths[0].suffix if self.file_paths else ".jpg"
        pil_fmt, _ = _resolve_output_format_and_ext(src_ext, fmt_choice)
        self.slider_quality.setEnabled(pil_fmt != "PNG")
        self._update_preview_summary()

    def _on_naming_combo_changed(self) -> None:
        is_custom = str(self.cmb_naming.currentData() or "auto") == "__custom__"
        self.txt_naming_custom.setVisible(is_custom)
        if is_custom and not self.txt_naming_custom.text().strip():
            self.txt_naming_custom.setText("{stem}_{size}")
        self._update_preview_summary()

    def _effective_naming_pattern(self) -> str:
        val = str(self.cmb_naming.currentData() or "auto")
        if val == "__custom__":
            return self.txt_naming_custom.text().strip() or "{stem}_export"
        return val

    def _save_session_state(self) -> None:
        cfg = self._current_resize_config()
        ResizePhotoDialog._session_state = {
            **cfg,
            "size_text": self.cmb_size.currentText(),
            "naming_data": str(self.cmb_naming.currentData() or "auto"),
            "naming_custom": self.txt_naming_custom.text(),
            "custom_dims_open": not self._custom_dims_box.isHidden(),
        }

    def _restore_session_state(self) -> None:
        st = ResizePhotoDialog._session_state
        if not isinstance(st, dict):
            return
        size_text = str(st.get("size_text") or "")
        s_idx = self.cmb_size.findText(size_text) if size_text else -1
        if s_idx >= 0:
            self.cmb_size.blockSignals(True)
            self.cmb_size.setCurrentIndex(s_idx)
            self.cmb_size.blockSignals(False)
            data = self.cmb_size.currentData()
            self.btn_delete_preset.setVisible(isinstance(data, dict) and bool(data.get("custom")))

        self.mode_group.blockSignals(True)
        self.mode_group.setChecked(bool(st.get("resize_enabled", False)))
        self.mode_group.blockSignals(False)

        mode = str(st.get("mode") or "long_edge")
        if mode == "exact":
            self.rb_mode_exact.setChecked(True)
        elif mode == "percent":
            self.rb_mode_percent.setChecked(True)
        else:
            self.rb_mode_long_edge.setChecked(True)

        self.txt_dim.blockSignals(True)
        self.txt_dim.setText(str(int(st.get("max_dim", 1024))))
        self.txt_dim.blockSignals(False)

        self._updating_exact_inputs = True
        try:
            if "target_w" in st and len(self.file_paths) != 1:
                self.txt_exact_w.setText(str(int(st["target_w"])))
            if "target_h" in st and len(self.file_paths) != 1:
                self.txt_exact_h.setText(str(int(st["target_h"])))
        finally:
            self._updating_exact_inputs = False

        self.spin_percent.setValue(int(st.get("percent", 50)))
        self.chk_lock_aspect.setChecked(bool(st.get("lock_aspect", True)))
        self.chk_center_crop.setChecked(bool(st.get("center_crop", False)))
        self.chk_no_upscale.setChecked(bool(st.get("no_upscale", True)))

        fmt_idx = self.cmb_format.findData(str(st.get("out_format", "same")))
        if fmt_idx >= 0:
            self.cmb_format.setCurrentIndex(fmt_idx)
        self.slider_quality.setValue(int(st.get("quality", 88)))
        self.chk_strip_metadata.setChecked(bool(st.get("strip_metadata", False)))

        n_idx = self.cmb_naming.findData(str(st.get("naming_data", "auto")))
        if n_idx >= 0:
            self.cmb_naming.setCurrentIndex(n_idx)
        self.txt_naming_custom.setText(str(st.get("naming_custom") or ""))
        self.txt_naming_custom.setVisible(str(st.get("naming_data")) == "__custom__")

        if bool(st.get("custom_dims_open", False)) and self.mode_group.isChecked():
            self._custom_dims_box.setVisible(True)
            self.btn_toggle_custom_dims.setText("▾ Customize dimensions && scaling")

    def _current_resize_config(self) -> dict[str, Any]:
        dim_str = self.txt_dim.text().strip()
        w_str = self.txt_exact_w.text().strip()
        h_str = self.txt_exact_h.text().strip()
        return {
            "resize_enabled": self.mode_group.isChecked(),
            "mode": self.active_mode(),
            "max_dim": int(dim_str) if dim_str.isdigit() and int(dim_str) > 0 else 1024,
            "target_w": int(w_str) if w_str.isdigit() and int(w_str) > 0 else 1024,
            "target_h": int(h_str) if h_str.isdigit() and int(h_str) > 0 else 768,
            "percent": int(self.spin_percent.value()),
            "lock_aspect": self.chk_lock_aspect.isChecked(),
            "center_crop": self.chk_center_crop.isChecked(),
            "no_upscale": self.chk_no_upscale.isChecked(),
            "out_format": str(self.cmb_format.currentData() or "same"),
            "quality": int(self.slider_quality.value()),
            "strip_metadata": self.chk_strip_metadata.isChecked(),
            "naming_pattern": self._effective_naming_pattern(),
        }

    def _update_preview_summary(self) -> None:
        cfg = self._current_resize_config()
        if len(self.file_paths) == 1 and self._single_src_size is not None:
            sw, sh = self._single_src_size
            if cfg["resize_enabled"]:
                ow, oh, _ = compute_resize_target(
                    sw,
                    sh,
                    mode=cfg["mode"],
                    max_dim=cfg["max_dim"],
                    target_w=cfg["target_w"],
                    target_h=cfg["target_h"],
                    percent=cfg["percent"],
                    lock_aspect=cfg["lock_aspect"],
                    center_crop=cfg["center_crop"],
                    no_upscale=cfg["no_upscale"],
                )
            else:
                ow, oh = sw, sh
            _, ext = _resolve_output_format_and_ext(self.file_paths[0].suffix or ".jpg", cfg["out_format"])
            out_stem = _resolve_export_filename_stem(
                self.file_paths[0],
                naming_pattern=cfg["naming_pattern"],
                resize_enabled=cfg["resize_enabled"],
                mode=cfg["mode"],
                out_w=ow,
                out_h=oh,
                ext=ext,
            )
            est = _format_bytes_human(_estimate_resized_file_bytes(ow, oh, ext, cfg["quality"]))
            self.lbl_preview_summary.setText(
                f"Original: {sw} × {sh} px  →  Output: {ow} × {oh} px ({est})"
            )
            self.lbl_preview_filename.setText(f"Filename: {out_stem}{ext}")
        else:
            count = len(self.file_paths)
            if not cfg["resize_enabled"]:
                detail = "Original resolution"
            elif cfg["mode"] == "long_edge":
                detail = f"Longest edge capped at {cfg['max_dim']} px"
            elif cfg["mode"] == "exact":
                sub = "center-crop" if (not cfg["lock_aspect"] and cfg["center_crop"]) else (
                    "fit" if cfg["lock_aspect"] else "exact"
                )
                detail = f"Target size: {cfg['target_w']} × {cfg['target_h']} px ({sub})"
            else:
                detail = f"Scaled to {cfg['percent']}%"
            self.lbl_preview_summary.setText(f"{count} photos selected • {detail}")
            if self.file_paths:
                _, s_ext = _resolve_output_format_and_ext(self.file_paths[0].suffix or ".jpg", cfg["out_format"])
                s_stem = _resolve_export_filename_stem(
                    self.file_paths[0],
                    naming_pattern=cfg["naming_pattern"],
                    resize_enabled=cfg["resize_enabled"],
                    mode=cfg["mode"],
                    out_w=cfg["max_dim"] if cfg["mode"] == "long_edge" else cfg["target_w"],
                    out_h=cfg["max_dim"] if cfg["mode"] == "long_edge" else cfg["target_h"],
                    ext=s_ext,
                )
                self.lbl_preview_filename.setText(f"Filename: {s_stem}{s_ext} (example)")
            else:
                self.lbl_preview_filename.setText("")

    def _on_browse_clicked(self) -> None:
        curr = self.txt_save_path.text()
        chosen = QFileDialog.getExistingDirectory(self, "Select Folder to Save Resized Photos", curr)
        if chosen:
            self.txt_save_path.setText(chosen)

    def _on_resize_clicked(self) -> None:
        self._save_session_state()
        cfg = self._current_resize_config()
        out_dir = Path(self.txt_save_path.text().strip() or ".")
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        self.btn_resize.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        self._worker = _ResizeWorker(
            self.file_paths,
            cfg["max_dim"],
            out_dir,
            self,
            resize_enabled=cfg["resize_enabled"],
            mode=cfg["mode"],
            target_w=cfg["target_w"],
            target_h=cfg["target_h"],
            percent=cfg["percent"],
            lock_aspect=cfg["lock_aspect"],
            center_crop=cfg["center_crop"],
            no_upscale=cfg["no_upscale"],
            out_format=cfg["out_format"],
            quality=cfg["quality"],
            strip_metadata=cfg["strip_metadata"],
            naming_pattern=cfg["naming_pattern"],
            in_memory_image=self._in_memory_image,
        )
        self._worker.progress.connect(self._on_resize_progress)
        self._worker.finished_batch.connect(self._on_resize_finished)
        self._worker.start()

    def _on_resize_progress(self, current: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setValue(int(100 * current / total))

    def _on_resize_finished(self, generated: list[Path]) -> None:
        self.generated_files = generated
        self.accept()

    def execute_resize(self) -> list[Path]:
        """Synchronously resizes all input photos using the current dialog configuration."""
        self._save_session_state()
        cfg = self._current_resize_config()
        out_dir = Path(self.txt_save_path.text().strip() or ".")
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        generated: list[Path] = []
        total = len(self.file_paths)
        for i, src in enumerate(self.file_paths):
            try:
                mem_img = self._in_memory_image if (i == 0 and total == 1) else None
                out_path = _process_single_resize(
                    src,
                    out_dir,
                    resize_enabled=cfg["resize_enabled"],
                    mode=cfg["mode"],
                    max_dim=cfg["max_dim"],
                    target_w=cfg["target_w"],
                    target_h=cfg["target_h"],
                    percent=cfg["percent"],
                    lock_aspect=cfg["lock_aspect"],
                    center_crop=cfg["center_crop"],
                    no_upscale=cfg["no_upscale"],
                    out_format=cfg["out_format"],
                    quality=cfg["quality"],
                    strip_metadata=cfg["strip_metadata"],
                    naming_pattern=cfg["naming_pattern"],
                    in_memory_image=mem_img,
                )
                if out_path is not None:
                    generated.append(out_path)
            except Exception:
                pass

        self.generated_files = generated
        return generated


class UpdateAvailableDialog(QDialog):
    """Themed update prompt displaying formatted inline Markdown release notes and 1-click installer launch."""

    def __init__(self, release_info: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("UpdateAvailableDialog")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self._info = dict(release_info or {})
        self._dl_thread: QThread | None = None
        self.skipped_this_version: bool = False

        from PySide6.QtWidgets import QTextBrowser
        from src.ui.theme_tokens import get_theme_tokens
        from src.version import APP_VERSION, sanitize_release_notes_markdown, set_skipped_update_version

        theme_name = getattr(parent, "current_theme", None)
        is_dark = bool(
            is_dark_theme(theme_name)
            or (self.palette().window().color().lightness() < 128)
        )
        tok = get_theme_tokens(theme_name, is_dark=is_dark)
        self._tok = tok

        latest_ver = str(self._info.get("version") or "").strip().lstrip("vV")
        installer_url = str(self._info.get("installer_url") or "")
        html_url = str(self._info.get("html_url") or "")
        raw_body = str(self._info.get("body") or "").strip()

        self.setWindowTitle(f"Update Available — v{latest_ver}")
        self.resize(620, 460)
        self.setMinimumSize(520, 340)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(20, 18, 20, 16)
        vbox.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        lbl_ico = QLabel(self)
        try:
            from src.ui.icon_provider import make_wlpg_icon
            lbl_ico.setPixmap(make_wlpg_icon("app_logo", 40).pixmap(40, 40))
        except Exception:
            lbl_ico.setText("✨")
        hdr.addWidget(lbl_ico, 0, Qt.AlignTop)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        lbl_head = QLabel(f"Essentials Photo Gallery v{latest_ver} is available", self)
        lbl_head.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 12pt; font-weight: bold; "
            f"color: {tok.text_primary if tok.is_dark else '#1E395B'}; background: transparent;"
        )
        hdr_col.addWidget(lbl_head)
        sub_txt = f"You are currently running version {APP_VERSION}."
        if installer_url:
            sub_txt += " Click Download & Install to update (the app will close automatically to launch Setup)."
        lbl_sub = QLabel(sub_txt, self)
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; color: {tok.text_secondary}; background: transparent;"
        )
        hdr_col.addWidget(lbl_sub)
        hdr.addLayout(hdr_col, 1)
        vbox.addLayout(hdr)

        # Formatted Release Notes viewer
        notes_clean, has_tech = sanitize_release_notes_markdown(raw_body, include_technical=False)
        self.txt_notes = QTextBrowser(self)
        self.txt_notes.setOpenExternalLinks(True)
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setMarkdown(notes_clean or f"Version {latest_ver} is ready to download from GitHub Releases.")
        card_bg = tok.bg_card if tok.is_dark else "#F8FAFC"
        self.txt_notes.setStyleSheet(
            f"QTextBrowser {{ background-color: {card_bg}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 5px; padding: 8px; "
            f"font-family: 'Segoe UI', sans-serif; font-size: 9.5pt; }}"
        )
        vbox.addWidget(self.txt_notes, 1)

        self.chk_show_tech = QCheckBox("Show full technical changelog", self)
        self.chk_show_tech.setVisible(has_tech)
        if has_tech:
            def _toggle_tech(checked: bool) -> None:
                md_text, _ = sanitize_release_notes_markdown(raw_body, include_technical=checked)
                self.txt_notes.setMarkdown(md_text)
            self.chk_show_tech.toggled.connect(_toggle_tech)
        vbox.addWidget(self.chk_show_tech)

        # Action bar
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_skip = QPushButton("Skip This Version", self)
        self.btn_skip.clicked.connect(
            lambda: (set_skipped_update_version(latest_ver), setattr(self, "skipped_this_version", True), self.reject())
        )
        btn_row.addWidget(self.btn_skip)

        if html_url:
            self.btn_web = QPushButton("Open Release Page", self)
            self.btn_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(html_url)))
            btn_row.addWidget(self.btn_web)

        btn_row.addStretch(1)

        if installer_url:
            self.btn_dl = QPushButton("Download && Install", self)
            self.btn_dl.setDefault(True)
            self.btn_dl.clicked.connect(self._on_download_and_install)
            btn_row.addWidget(self.btn_dl)

        self.btn_later = QPushButton("Later", self)
        self.btn_later.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_later)
        vbox.addLayout(btn_row)

        bg_dlg = tok.bg_surface if tok.is_dark else "#FFFFFF"
        self.setStyleSheet(
            f"QDialog#UpdateAvailableDialog {{ background-color: {bg_dlg}; color: {tok.text_primary}; }} "
            f"QDialog#UpdateAvailableDialog QCheckBox {{ color: {tok.text_primary}; background: transparent; }}"
        )

    def _on_download_and_install(self) -> None:
        import os
        from PySide6.QtWidgets import QApplication
        from src.version import download_installer_exe

        if self._dl_thread is not None and self._dl_thread.isRunning():
            return
        tok = self._tok
        latest_ver = str(self._info.get("version") or "").strip().lstrip("vV")
        installer_url = str(self._info.get("installer_url") or "")
        installer_name = str(self._info.get("installer_name") or "EssentialsPhotoGallery_Setup_x64.exe")

        prog = QProgressDialog(f"Downloading v{latest_ver} installer...", "Cancel", 0, 100, self)
        prog.setWindowTitle("Updating Essentials Photo Gallery")
        prog.setWindowModality(Qt.WindowModal)
        style_progress_dialog(prog, self, is_dark=tok.is_dark, min_width=380)
        prog.show()
        cancelled = {"v": False}
        prog.canceled.connect(lambda: cancelled.__setitem__("v", True))

        class _InstallerDlWorker(QThread):
            progress = Signal(int, int)
            done = Signal(object)

            def run(self) -> None:
                p = download_installer_exe(
                    installer_url,
                    installer_name,
                    progress_cb=lambda d, t: self.progress.emit(int(d), int(t)),
                    cancel_cb=lambda: cancelled["v"],
                )
                self.done.emit(p)

        dl_w = _InstallerDlWorker(self)

        def _on_dl_progress(done_b: int, total_b: int) -> None:
            if total_b > 0:
                pct = int((done_b * 100) // total_b)
                prog.setValue(pct)
                prog.setLabelText(
                    f"Downloading v{latest_ver} installer... "
                    f"{done_b / (1024 * 1024):.1f} / {total_b / (1024 * 1024):.1f} MB ({pct}%)"
                )
            else:
                prog.setLabelText(
                    f"Downloading v{latest_ver} installer... {done_b / (1024 * 1024):.1f} MB"
                )

        dl_w.progress.connect(_on_dl_progress)

        def _on_dl_done(path_obj: object) -> None:
            self._dl_thread = None
            prog.close()
            if path_obj:
                launched = False
                try:
                    if hasattr(os, "startfile"):
                        os.startfile(str(path_obj))
                        launched = True
                except Exception:
                    launched = False
                if not launched:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path_obj)))
                self.accept()
                top_win = self.window() or self.parentWidget()
                for w in list(QApplication.topLevelWidgets()):
                    if w is not self and w.isVisible():
                        QTimer.singleShot(120, w.close)
                app = QApplication.instance()
                if app is not None:
                    QTimer.singleShot(350, app.quit)
            elif not cancelled["v"]:
                QMessageBox.warning(
                    self,
                    "Download Failed",
                    "Could not download the installer.\n\n"
                    "You can download the update manually from the GitHub Releases page.",
                )

        dl_w.done.connect(_on_dl_done)
        self._dl_thread = dl_w
        dl_w.start()


class UnsavedChangesDialog(QDialog):
    """Clean, themed unsaved-edits prompt with clear separation between Don't Save and Keep Editing."""

    def __init__(
        self,
        filename: str,
        action_name: str = "navigate",
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("UnsavedChangesDialog")
        self.setWindowTitle("Save Changes")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(490)
        self.setMaximumWidth(540)

        self.choice: str = "cancel"
        self._is_dark = bool(is_dark)

        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens("dark" if self._is_dark else "light", is_dark=self._is_dark)

        display_name = str(filename or "this photo")
        if len(display_name) > 42:
            display_name = f"{display_name[:22]}…{display_name[-17:]}"

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(22, 20, 22, 16)
        vbox.setSpacing(12)

        # Header row: icon badge + title & clear subtitle
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        icon_badge = QLabel(self)
        icon_badge.setFixedSize(36, 36)
        icon_badge.setAlignment(Qt.AlignCenter)
        icon_badge.setStyleSheet("background: transparent; border: none;")
        try:
            from src.ui.icon_provider import make_wlpg_icon

            icon_badge.setPixmap(make_wlpg_icon("save", 30).pixmap(30, 30))
        except Exception:
            icon_badge.setText("💾")
        hdr.addWidget(icon_badge, 0, Qt.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)

        self.lbl_title = QLabel(f"Save changes to '{display_name}'?", self)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 11pt; font-weight: 600; "
            f"color: {tok.text_primary}; background: transparent;"
        )
        text_col.addWidget(self.lbl_title)

        if action_name == "close":
            sub_msg = (
                "Your edits haven't been saved yet. Choose Don't Save to discard them, "
                "or Keep Editing to stay on this photo."
            )
        else:
            sub_msg = (
                "Your edits haven't been saved yet before switching photos. "
                "Choose Don't Save to discard them, or Keep Editing to stay."
            )
        self.lbl_subtitle = QLabel(sub_msg, self)
        self.lbl_subtitle.setWordWrap(True)
        self.lbl_subtitle.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; "
            f"color: {tok.text_secondary}; background: transparent;"
        )
        text_col.addWidget(self.lbl_subtitle)
        hdr.addLayout(text_col, 1)
        vbox.addLayout(hdr)

        # Subtle backup reassurance note
        hint_frame = QFrame(self)
        hint_frame.setObjectName("UnsavedBackupHint")
        hint_lay = QHBoxLayout(hint_frame)
        hint_lay.setContentsMargins(12, 8, 12, 8)
        lbl_hint = QLabel(
            "Saving overwrites the file and keeps an automatic backup in .OriginalFiles/ "
            "so you can Revert to original anytime.",
            hint_frame,
        )
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; "
            f"color: {'#94A3B8' if self._is_dark else '#475569'}; background: transparent; border: none;"
        )
        hint_lay.addWidget(lbl_hint)
        vbox.addWidget(hint_frame)

        # Remember preference checkbox (applies only to Save / Save as Copy)
        self.chk_remember = QCheckBox(
            "Use Save / Save as Copy as default next time (change in Options → Edit)", self
        )
        self.chk_remember.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; "
            f"color: {tok.text_secondary}; background: transparent; padding-top: 2px;"
        )
        vbox.addWidget(self.chk_remember)

        # Subtle divider above actions
        divider = QFrame(self)
        divider.setFrameShape(QFrame.HLine)
        divider.setFixedHeight(1)
        divider.setStyleSheet(
            f"background-color: {'#2D333B' if self._is_dark else '#E2E8F0'}; border: none;"
        )
        vbox.addWidget(divider)

        # Action bar: destructive Don't Save isolated on left; Keep Editing / Save as Copy / Save on right
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_discard = QPushButton("Don't Save", self)
        self.btn_discard.setObjectName("btnDontSave")
        self.btn_discard.setCursor(Qt.PointingHandCursor)
        self.btn_discard.setToolTip("Discard your unsaved edits and continue")
        self.btn_discard.clicked.connect(lambda: self._finish("discard"))
        btn_row.addWidget(self.btn_discard)

        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Keep Editing", self)
        self.btn_cancel.setObjectName("btnKeepEditing")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setToolTip("Stay on this photo with your edits untouched (Esc)")
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_copy = QPushButton("Save as Copy", self)
        self.btn_copy.setObjectName("btnSaveCopy")
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.setToolTip("Save the edited photo as a new separate file")
        self.btn_copy.clicked.connect(lambda: self._finish("copy"))
        btn_row.addWidget(self.btn_copy)

        self.btn_save = QPushButton("Save", self)
        self.btn_save.setObjectName("btnSavePrimary")
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.setToolTip("Overwrite original photo (safely backed up in .OriginalFiles/)")
        self.btn_save.setDefault(True)
        self.btn_save.setAutoDefault(True)
        self.btn_save.clicked.connect(lambda: self._finish("save"))
        btn_row.addWidget(self.btn_save)

        vbox.addLayout(btn_row)

        if self._is_dark:
            self.setStyleSheet(
                """
                QDialog#UnsavedChangesDialog {
                    background-color: #1E242C;
                    color: #E2E8F0;
                }
                QFrame#UnsavedBackupHint {
                    background-color: #161B22;
                    border: 1px solid #2D333B;
                    border-radius: 6px;
                }
                QPushButton {
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 9pt;
                    border-radius: 5px;
                    padding: 6px 14px;
                }
                QPushButton#btnDontSave {
                    background: transparent;
                    border: 1px solid #5C282B;
                    color: #FCA5A5;
                    font-weight: 500;
                }
                QPushButton#btnDontSave:hover {
                    background-color: #3B181A;
                    border-color: #EF4444;
                    color: #FEE2E2;
                }
                QPushButton#btnKeepEditing, QPushButton#btnSaveCopy {
                    background-color: #262C36;
                    border: 1px solid #3B4252;
                    color: #E2E8F0;
                }
                QPushButton#btnKeepEditing:hover, QPushButton#btnSaveCopy:hover {
                    background-color: #303744;
                    border-color: #60A5FA;
                }
                QPushButton#btnSavePrimary {
                    background-color: #2563EB;
                    border: 1px solid #3B82F6;
                    color: #FFFFFF;
                    font-weight: 600;
                    min-width: 78px;
                }
                QPushButton#btnSavePrimary:hover {
                    background-color: #1D4ED8;
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QDialog#UnsavedChangesDialog {
                    background-color: #FFFFFF;
                    color: #0F172A;
                }
                QFrame#UnsavedBackupHint {
                    background-color: #F8FAFC;
                    border: 1px solid #E2E8F0;
                    border-radius: 6px;
                }
                QPushButton {
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 9pt;
                    border-radius: 5px;
                    padding: 6px 14px;
                }
                QPushButton#btnDontSave {
                    background: transparent;
                    border: 1px solid #FECACA;
                    color: #B91C1C;
                    font-weight: 500;
                }
                QPushButton#btnDontSave:hover {
                    background-color: #FEF2F2;
                    border-color: #EF4444;
                    color: #991B1B;
                }
                QPushButton#btnKeepEditing, QPushButton#btnSaveCopy {
                    background-color: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    color: #1E293B;
                }
                QPushButton#btnKeepEditing:hover, QPushButton#btnSaveCopy:hover {
                    background-color: #F8FAFC;
                    border-color: #94A3B8;
                }
                QPushButton#btnSavePrimary {
                    background-color: #2563EB;
                    border: 1px solid #1D4ED8;
                    color: #FFFFFF;
                    font-weight: 600;
                    min-width: 78px;
                }
                QPushButton#btnSavePrimary:hover {
                    background-color: #1D4ED8;
                }
                """
            )

    @property
    def remember_choice(self) -> bool:
        return bool(self.chk_remember.isChecked())

    def _finish(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class FirstRunSetupWizard(QDialog):
    """3-step onboarding wizard for Theme, Library & File Safety, and Optional AI Add-ons."""

    theme_preview_changed = Signal(str)

    def __init__(
        self,
        current_theme: str = "wlpg_aero",
        initial_folders: list[str] | None = None,
        write_to_files: bool = False,
        find_people_enabled: bool = True,
        face_models_installed: bool = False,
        semantic_models_installed: bool | None = None,
        lama_model_installed: bool | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FirstRunSetupWizard")
        self.setWindowTitle("Welcome to Essentials Photo Gallery")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumSize(580, 440)
        self.resize(610, 465)

        self._theme: str = get_theme_tokens(current_theme).name
        self._face_models_installed: bool = bool(face_models_installed)
        if semantic_models_installed is None:
            try:
                from src.core.semantic_engine import get_semantic_addon_status
                semantic_models_installed = bool(get_semantic_addon_status().get("installed", False))
            except Exception:
                semantic_models_installed = False
        if lama_model_installed is None:
            try:
                from src.imaging.creative_effects import get_lama_model_status
                lama_model_installed = bool(get_lama_model_status().get("installed", False))
            except Exception:
                lama_model_installed = False
        self._semantic_models_installed: bool = bool(semantic_models_installed)
        self._lama_model_installed: bool = bool(lama_model_installed)
        self._step_index: int = 0

        from PySide6.QtWidgets import QFileDialog, QListWidget, QRadioButton, QStackedWidget

        self._QFileDialog = QFileDialog

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(24, 20, 24, 18)
        vbox.setSpacing(14)

        # Header + Step Indicator
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        lbl_logo = QLabel(self)
        lbl_logo.setFixedSize(36, 36)
        try:
            from src.ui.icon_provider import make_wlpg_icon

            lbl_logo.setPixmap(make_wlpg_icon("app_logo", 34).pixmap(34, 34))
        except Exception:
            lbl_logo.setText("✨")
        hdr.addWidget(lbl_logo, 0, Qt.AlignTop)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        self.lbl_wizard_title = QLabel("Welcome to Essentials Photo Gallery", self)
        self.lbl_wizard_title.setObjectName("WizardTitle")
        hdr_col.addWidget(self.lbl_wizard_title)
        self.lbl_wizard_sub = QLabel(
            "Let's set up a few quick defaults. You can change any of these later in Options.", self
        )
        self.lbl_wizard_sub.setObjectName("WizardSub")
        self.lbl_wizard_sub.setWordWrap(True)
        hdr_col.addWidget(self.lbl_wizard_sub)
        hdr.addLayout(hdr_col, 1)
        vbox.addLayout(hdr)

        # Step pills row
        step_row = QHBoxLayout()
        step_row.setSpacing(8)
        self._step_pills: list[QLabel] = []
        for label_txt in ("1. Appearance", "2. Library & Files", "3. Add-ons"):
            pill = QLabel(label_txt, self)
            pill.setAlignment(Qt.AlignCenter)
            pill.setFixedHeight(26)
            step_row.addWidget(pill, 1)
            self._step_pills.append(pill)
        vbox.addLayout(step_row)

        # Pages stack
        self.stack = QStackedWidget(self)
        vbox.addWidget(self.stack, 1)

        # --- Page 1: Theme ---
        page1 = QWidget(self.stack)
        p1 = QVBoxLayout(page1)
        p1.setContentsMargins(4, 8, 4, 8)
        p1.setSpacing(12)

        lbl_p1 = QLabel("Choose your preferred look:", page1)
        lbl_p1.setObjectName("WizardSectionLabel")
        p1.addWidget(lbl_p1)

        theme_cards = QGridLayout()
        theme_cards.setSpacing(10)

        self.btn_theme_light = QPushButton("Light Aero\nClassic bright Windows look", page1)
        self.btn_theme_light.setObjectName("ThemeCardBtn")
        self.btn_theme_light.setCheckable(True)
        self.btn_theme_light.setMinimumHeight(74)
        self.btn_theme_light.setCursor(Qt.PointingHandCursor)
        self.btn_theme_light.clicked.connect(lambda: self._select_theme("wlpg_aero"))
        theme_cards.addWidget(self.btn_theme_light, 0, 0)

        self.btn_theme_modern = QPushButton("Light Modern\nClean Windows 11 look", page1)
        self.btn_theme_modern.setObjectName("ThemeCardBtn")
        self.btn_theme_modern.setCheckable(True)
        self.btn_theme_modern.setMinimumHeight(74)
        self.btn_theme_modern.setCursor(Qt.PointingHandCursor)
        self.btn_theme_modern.clicked.connect(lambda: self._select_theme("modern"))
        theme_cards.addWidget(self.btn_theme_modern, 0, 1)

        self.btn_theme_dark = QPushButton("Dark Studio\nLow-glare dark editing look", page1)
        self.btn_theme_dark.setObjectName("ThemeCardBtn")
        self.btn_theme_dark.setCheckable(True)
        self.btn_theme_dark.setMinimumHeight(74)
        self.btn_theme_dark.setCursor(Qt.PointingHandCursor)
        self.btn_theme_dark.clicked.connect(lambda: self._select_theme("dark"))
        theme_cards.addWidget(self.btn_theme_dark, 1, 0)

        self.btn_theme_dark_modern = QPushButton("Dark Modern\nSleek dark Windows 11 look", page1)
        self.btn_theme_dark_modern.setObjectName("ThemeCardBtn")
        self.btn_theme_dark_modern.setCheckable(True)
        self.btn_theme_dark_modern.setMinimumHeight(74)
        self.btn_theme_dark_modern.setCursor(Qt.PointingHandCursor)
        self.btn_theme_dark_modern.clicked.connect(lambda: self._select_theme("dark_modern"))
        theme_cards.addWidget(self.btn_theme_dark_modern, 1, 1)

        p1.addLayout(theme_cards)
        p1.addStretch(1)
        self.stack.addWidget(page1)

        # --- Page 2: Folders & Metadata Write-Back ---
        page2 = QWidget(self.stack)
        p2 = QVBoxLayout(page2)
        p2.setContentsMargins(4, 8, 4, 8)
        p2.setSpacing(10)

        lbl_p2_folders = QLabel("Folders to include in your gallery:", page2)
        lbl_p2_folders.setObjectName("WizardSectionLabel")
        p2.addWidget(lbl_p2_folders)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        self.list_folders = QListWidget(page2)
        self.list_folders.setMinimumHeight(88)
        self.list_folders.setMaximumHeight(110)
        for fp in (initial_folders or []):
            if fp:
                self.list_folders.addItem(str(fp))
        folder_row.addWidget(self.list_folders, 1)

        f_btns = QVBoxLayout()
        f_btns.setSpacing(6)
        self.btn_add_folder = QPushButton("Add Folder...", page2)
        self.btn_add_folder.clicked.connect(self._on_add_folder)
        f_btns.addWidget(self.btn_add_folder)
        self.btn_remove_folder = QPushButton("Remove", page2)
        self.btn_remove_folder.clicked.connect(self._on_remove_folder)
        f_btns.addWidget(self.btn_remove_folder)
        f_btns.addStretch(1)
        folder_row.addLayout(f_btns)
        p2.addLayout(folder_row)

        lbl_p2_meta = QLabel("How should tags, ratings, and face names be saved?", page2)
        lbl_p2_meta.setObjectName("WizardSectionLabel")
        p2.addWidget(lbl_p2_meta)

        self.rad_catalog_only = QRadioButton(
            "Catalog only (Recommended: keeps original photo files untouched)", page2
        )
        self.rad_write_files = QRadioButton(
            "Write into photo files (EXIF/XMP) so other apps can read your tags", page2
        )
        if write_to_files:
            self.rad_write_files.setChecked(True)
        else:
            self.rad_catalog_only.setChecked(True)
        p2.addWidget(self.rad_catalog_only)
        p2.addWidget(self.rad_write_files)
        p2.addStretch(1)
        self.stack.addWidget(page2)

        # --- Page 3: Optional Offline AI Add-ons ---
        from src.ui.options_dialog import build_wizard_addons_page

        page3 = build_wizard_addons_page(
            self,
            self.stack,
            find_people_enabled=bool(find_people_enabled),
            face_installed=self._face_models_installed,
            semantic_installed=self._semantic_models_installed,
            lama_installed=self._lama_model_installed,
        )
        self.stack.addWidget(page3)

        # Footer divider + navigation buttons
        div = QFrame(self)
        div.setFrameShape(QFrame.HLine)
        div.setFixedHeight(1)
        div.setObjectName("WizardDivider")
        vbox.addWidget(div)

        nav = QHBoxLayout()
        nav.setSpacing(8)
        self.btn_skip = QPushButton("Skip", self)
        self.btn_skip.clicked.connect(self.reject)
        nav.addWidget(self.btn_skip)
        nav.addStretch(1)

        self.btn_back = QPushButton("Back", self)
        self.btn_back.clicked.connect(self._go_back)
        nav.addWidget(self.btn_back)

        self.btn_next = QPushButton("Next", self)
        self.btn_next.setObjectName("WizardPrimaryBtn")
        self.btn_next.setDefault(True)
        self.btn_next.clicked.connect(self._go_next)
        nav.addWidget(self.btn_next)
        vbox.addLayout(nav)

        self._select_theme(self._theme, emit_preview=False)
        self._update_step_ui()

    def _select_theme(self, theme_name: str, *, emit_preview: bool = True) -> None:
        self._theme = get_theme_tokens(theme_name).name
        self.btn_theme_light.setChecked(self._theme == "wlpg_aero")
        self.btn_theme_modern.setChecked(self._theme == "modern")
        self.btn_theme_dark.setChecked(self._theme == "dark")
        self.btn_theme_dark_modern.setChecked(self._theme == "dark_modern")
        self._apply_wizard_theme()
        if emit_preview:
            self.theme_preview_changed.emit(self._theme)

    def _apply_wizard_theme(self) -> None:
        is_dark = is_dark_theme(self._theme)
        bg = "#1B2028" if is_dark else "#FFFFFF"
        fg = "#E2E8F0" if is_dark else "#0F172A"
        sub = "#94A3B8" if is_dark else "#475569"
        card_bg = "#232A35" if is_dark else "#F8FAFC"
        border = "#334155" if is_dark else "#CBD5E1"
        div_col = "#2D333B" if is_dark else "#E2E8F0"
        self.setStyleSheet(
            f"""
            QDialog#FirstRunSetupWizard {{ background-color: {bg}; color: {fg}; }}
            QLabel#WizardTitle {{ font-family: 'Segoe UI'; font-size: 13pt; font-weight: 700; color: {fg}; }}
            QLabel#WizardSub {{ font-family: 'Segoe UI'; font-size: 9pt; color: {sub}; }}
            QLabel#WizardSectionLabel {{ font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: 600; color: {fg}; }}
            QFrame#WizardDivider {{ background-color: {div_col}; border: none; }}
            QCheckBox, QRadioButton {{ font-family: 'Segoe UI'; font-size: 9pt; color: {fg}; }}
            QListWidget {{ background-color: {card_bg}; color: {fg}; border: 1px solid {border}; border-radius: 5px; padding: 4px; }}
            QPushButton {{ font-family: 'Segoe UI'; font-size: 9pt; border-radius: 5px; padding: 6px 14px; background-color: {card_bg}; border: 1px solid {border}; color: {fg}; }}
            QPushButton:hover {{ border-color: #3B82F6; }}
            QPushButton#ThemeCardBtn {{ text-align: center; font-weight: 600; border-radius: 8px; padding: 14px; }}
            QPushButton#ThemeCardBtn:checked {{ border: 2px solid #2563EB; background-color: {'#1E3A5F' if is_dark else '#EFF6FF'}; }}
            QPushButton#WizardPrimaryBtn {{ background-color: #2563EB; border: 1px solid #1D4ED8; color: #FFFFFF; font-weight: 600; min-width: 84px; }}
            QPushButton#WizardPrimaryBtn:hover {{ background-color: #1D4ED8; }}
            """
        )
        self._update_step_pills()

    def _update_step_pills(self) -> None:
        is_dark = is_dark_theme(self._theme)
        for idx, pill in enumerate(self._step_pills):
            if idx == self._step_index:
                pill.setStyleSheet(
                    "background-color: #2563EB; color: #FFFFFF; border-radius: 4px; "
                    "font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600;"
                )
            elif idx < self._step_index:
                pill.setStyleSheet(
                    f"background-color: {'#1E3A5F' if is_dark else '#DBEAFE'}; "
                    f"color: {'#93C5FD' if is_dark else '#1D4ED8'}; border-radius: 4px; "
                    "font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600;"
                )
            else:
                pill.setStyleSheet(
                    f"background-color: {'#232A35' if is_dark else '#F1F5F9'}; "
                    f"color: {'#94A3B8' if is_dark else '#64748B'}; border-radius: 4px; "
                    "font-family: 'Segoe UI'; font-size: 8.5pt;"
                )

    def _update_step_ui(self) -> None:
        self.stack.setCurrentIndex(self._step_index)
        self.btn_back.setVisible(self._step_index > 0)
        self.btn_next.setText("Finish" if self._step_index == 2 else "Next")
        self._update_step_pills()

    def _go_back(self) -> None:
        if self._step_index > 0:
            self._step_index -= 1
            self._update_step_ui()

    def _go_next(self) -> None:
        if self._step_index < 2:
            self._step_index += 1
            self._update_step_ui()
        else:
            self.accept()

    def _on_add_folder(self) -> None:
        from src.utils.paths import get_user_pictures_dir

        start_dir = str(get_user_pictures_dir())
        folder = self._QFileDialog.getExistingDirectory(self, "Select Photo Folder", start_dir)
        if not folder:
            return
        norm = str(Path(folder))
        existing = {self.list_folders.item(i).text().lower() for i in range(self.list_folders.count())}
        if norm.lower() not in existing:
            self.list_folders.addItem(norm)

    def _on_remove_folder(self) -> None:
        row = self.list_folders.currentRow()
        if row >= 0:
            self.list_folders.takeItem(row)

    def selected_theme(self) -> str:
        return self._theme

    def selected_folders(self) -> list[str]:
        return [self.list_folders.item(i).text() for i in range(self.list_folders.count())]

    def write_to_files_enabled(self) -> bool:
        return bool(self.rad_write_files.isChecked())

    def find_people_enabled(self) -> bool:
        return bool(self.chk_find_people.isChecked())

    def download_face_models_requested(self) -> bool:
        return (
            bool(self.chk_find_people.isChecked())
            and (not self._face_models_installed)
            and bool(self.chk_download_face_models.isChecked())
        )

    def download_semantic_models_requested(self) -> bool:
        chk = getattr(self, "chk_download_semantic_models", None)
        return (not self._semantic_models_installed) and bool(chk is not None and chk.isChecked())

    def download_lama_model_requested(self) -> bool:
        chk = getattr(self, "chk_download_lama_model", None)
        return (not self._lama_model_installed) and bool(chk is not None and chk.isChecked())


class PasteAdjustmentsDialog(QDialog):
    """Selective checkmark dialog for pasting copied PhotoAdjustmentRecipe groups."""

    def __init__(
        self,
        changed_groups: dict[str, bool],
        target_count: int = 1,
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PasteAdjustmentsDialog")
        self.setWindowTitle("Paste Edit Adjustments")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(360)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(20, 18, 20, 16)
        vbox.setSpacing(10)

        target_txt = (
            f"Choose which copied adjustments to apply to {target_count} selected photos:"
            if target_count > 1
            else "Choose which copied adjustments to paste onto this photo:"
        )
        lbl_hdr = QLabel(target_txt, self)
        lbl_hdr.setWordWrap(True)
        lbl_hdr.setStyleSheet(
            f"font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: 600; "
            f"color: {'#E2E8F0' if is_dark else '#0F172A'};"
        )
        vbox.addWidget(lbl_hdr)

        self.chk_exposure = QCheckBox("Exposure & Tone (Brightness, Contrast, Shadows, Highlights, Curves)", self)
        self.chk_color = QCheckBox("Colour & Look (White Balance, Saturation, HSL, Effects)", self)
        self.chk_detail = QCheckBox("Detail & Clarity (Clarity, Structure, Sharpen, Denoise)", self)
        self.chk_geometry = QCheckBox("Straighten, Perspective & Flip", self)

        for key, chk in (
            ("exposure", self.chk_exposure),
            ("color", self.chk_color),
            ("detail", self.chk_detail),
            ("geometry", self.chk_geometry),
        ):
            has_chg = bool(changed_groups.get(key, False))
            chk.setChecked(has_chg)
            chk.setEnabled(has_chg)
            vbox.addWidget(chk)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("Cancel", self)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_ok = QPushButton("Paste Adjustments", self)
        btn_ok.setObjectName("PastePrimaryBtn")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        vbox.addLayout(btn_row)

        if is_dark:
            self.setStyleSheet(
                "QDialog#PasteAdjustmentsDialog { background-color: #1E242C; color: #E2E8F0; }"
                "QCheckBox { font-family: 'Segoe UI'; font-size: 9pt; color: #E2E8F0; }"
                "QCheckBox:disabled { color: #64748B; }"
                "QPushButton { font-family: 'Segoe UI'; font-size: 9pt; border-radius: 5px; padding: 6px 14px; background: #262C36; border: 1px solid #3B4252; color: #E2E8F0; }"
                "QPushButton#PastePrimaryBtn { background: #2563EB; border-color: #3B82F6; color: #FFFFFF; font-weight: 600; }"
            )
        else:
            self.setStyleSheet(
                "QDialog#PasteAdjustmentsDialog { background-color: #FFFFFF; color: #0F172A; }"
                "QCheckBox { font-family: 'Segoe UI'; font-size: 9pt; color: #0F172A; }"
                "QCheckBox:disabled { color: #94A3B8; }"
                "QPushButton { font-family: 'Segoe UI'; font-size: 9pt; border-radius: 5px; padding: 6px 14px; background: #FFFFFF; border: 1px solid #CBD5E1; color: #1E293B; }"
                "QPushButton#PastePrimaryBtn { background: #2563EB; border-color: #1D4ED8; color: #FFFFFF; font-weight: 600; }"
            )

    def selected_groups(self) -> dict[str, bool]:
        return {
            "exposure": self.chk_exposure.isChecked(),
            "color": self.chk_color.isChecked(),
            "detail": self.chk_detail.isChecked(),
            "geometry": self.chk_geometry.isChecked(),
        }


class AboutDialog(QDialog):
    """About dialog for Essentials Photo Gallery with inline offline Release Notes viewer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About Essentials Photo Gallery")
        self.setObjectName("AboutDialog")
        self.resize(520, 340)
        self.setMinimumSize(480, 310)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        from PySide6.QtWidgets import QTextBrowser
        from src.ui.theme_tokens import get_theme_tokens
        from src.version import APP_VERSION, load_local_release_notes, sanitize_release_notes_markdown

        theme_name = getattr(parent, "current_theme", None)
        self._is_dark = bool(
            is_dark_theme(theme_name)
            or (self.palette().window().color().lightness() < 128)
        )
        self._theme_tokens = get_theme_tokens(theme_name, is_dark=self._is_dark)
        tok = self._theme_tokens

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(24, 20, 24, 18)
        vbox.setSpacing(10)

        # Header with Logo & Title
        header_hbox = QHBoxLayout()
        header_hbox.setSpacing(16)

        lbl_icon = QLabel(self)
        try:
            from src.ui.icon_provider import make_wlpg_icon
            lbl_icon.setPixmap(make_wlpg_icon("app_logo", 48).pixmap(48, 48))
        except Exception:
            try:
                from src.ui.icon_provider import make_wlpg_icon
                lbl_icon.setPixmap(make_wlpg_icon("flower", 48).pixmap(48, 48))
            except Exception:
                lbl_icon.setText("🌸")
                lbl_icon.setStyleSheet("font-size: 32pt;")

        header_hbox.addWidget(lbl_icon, 0, Qt.AlignTop)

        info_vbox = QVBoxLayout()
        info_vbox.setSpacing(4)

        lbl_title = QLabel("Essentials Photo Gallery", self)
        title_color = tok.text_primary if tok.is_dark else "#1E395B"
        lbl_title.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 13pt; font-weight: bold; color: {title_color}; background: transparent;"
        )
        info_vbox.addWidget(lbl_title)

        lbl_ver = QLabel(f"Version {APP_VERSION} (64-bit)", self)
        ver_color = tok.text_secondary if tok.is_dark else "#55687D"
        lbl_ver.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; color: {ver_color}; background: transparent;"
        )
        info_vbox.addWidget(lbl_ver)

        lbl_desc = QLabel(
            "Essentials Photo Gallery recreates the beloved fluid ribbon interface and Aero experience "
            "with modern AI intelligence, hardware-accelerated monocular depth & portrait lighting, "
            "and lossless non-destructive photo management.",
            self,
        )
        lbl_desc.setWordWrap(True)
        desc_color = tok.text_primary if tok.is_dark else "#333333"
        lbl_desc.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; color: {desc_color}; margin-top: 4px; background: transparent;"
        )
        info_vbox.addWidget(lbl_desc)

        header_hbox.addLayout(info_vbox, 1)
        vbox.addLayout(header_hbox)

        # Separator line
        sep = QFrame(self)
        sep.setFrameShape(QFrame.HLine)
        sep.setFrameShadow(QFrame.Sunken)
        sep.setStyleSheet(f"color: {tok.border_subtle if tok.is_dark else '#DDE5EE'};")
        vbox.addWidget(sep)

        # Technical details
        qt_ver_parts = [p for p in (qVersion() or "").split(".")[:2] if p]
        qt_major_minor = ".".join(qt_ver_parts) if qt_ver_parts else "6.12"
        lbl_tech = QLabel(
            f"Powered by PySide6 (Qt {qt_major_minor}), OpenCV, ONNX Runtime (DirectML / CPU), "
            "and SQLite WAL.\n© 2026 Essentials Photo Gallery Contributors.",
            self,
        )
        tech_color = tok.text_secondary if tok.is_dark else "#667788"
        lbl_tech.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8pt; color: {tech_color}; background: transparent;"
        )
        vbox.addWidget(lbl_tech)

        # Expandable Offline Release Notes (from bundled RELEASES.md)
        local_notes_raw = load_local_release_notes(APP_VERSION)
        clean_notes, has_tech = sanitize_release_notes_markdown(local_notes_raw, include_technical=False)
        self._about_notes_wrap = QWidget(self)
        an_v = QVBoxLayout(self._about_notes_wrap)
        an_v.setContentsMargins(0, 2, 0, 2)
        an_v.setSpacing(6)
        self.txt_release_notes = QTextBrowser(self._about_notes_wrap)
        self.txt_release_notes.setOpenExternalLinks(True)
        self.txt_release_notes.setMinimumHeight(170)
        self.txt_release_notes.setMarkdown(clean_notes)
        card_bg = tok.bg_card if tok.is_dark else "#F8FAFC"
        self.txt_release_notes.setStyleSheet(
            f"QTextBrowser {{ background-color: {card_bg}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 5px; padding: 6px; "
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; }}"
        )
        an_v.addWidget(self.txt_release_notes, 1)
        self.chk_about_tech = QCheckBox("Show full technical changelog", self._about_notes_wrap)
        self.chk_about_tech.setVisible(has_tech)
        if has_tech:
            self.chk_about_tech.toggled.connect(
                lambda c: self.txt_release_notes.setMarkdown(
                    sanitize_release_notes_markdown(local_notes_raw, include_technical=c)[0]
                )
            )
        an_v.addWidget(self.chk_about_tech)
        self._about_notes_wrap.setVisible(False)
        vbox.addWidget(self._about_notes_wrap, 1)

        # Update status label + Release Notes, Check for Updates & OK buttons
        self.lbl_update_status = QLabel("", self)
        status_color = "#60A5FA" if tok.is_dark else "#3A6EA5"
        self.lbl_update_status.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; color: {status_color}; background: transparent;"
        )
        self.lbl_update_status.setWordWrap(True)
        vbox.addWidget(self.lbl_update_status)

        btn_box = QHBoxLayout()
        self.btn_check_updates = QPushButton("Check for Updates...", self)
        self.btn_check_updates.setFixedHeight(26)
        self.btn_check_updates.clicked.connect(self._on_check_updates)
        btn_box.addWidget(self.btn_check_updates)

        self.btn_toggle_notes = QPushButton("Release Notes ▾", self)
        self.btn_toggle_notes.setFixedHeight(26)
        self.btn_toggle_notes.setCheckable(True)
        self.btn_toggle_notes.setVisible(bool(clean_notes))
        def _toggle_about_notes(checked: bool) -> None:
            self._about_notes_wrap.setVisible(checked)
            self.btn_toggle_notes.setText("Hide Notes ▴" if checked else "Release Notes ▾")
            self.resize(560 if checked else 520, 540 if checked else 340)
        self.btn_toggle_notes.toggled.connect(_toggle_about_notes)
        btn_box.addWidget(self.btn_toggle_notes)

        btn_box.addStretch(1)
        self._update_thread = None
        btn_ok = QPushButton("OK", self)
        btn_ok.setFixedSize(85, 26)
        btn_ok.setDefault(True)
        if tok.is_dark:
            btn_ok.setStyleSheet(
                f"""
                QPushButton {{
                    background: {tok.accent};
                    border: 1px solid {tok.accent_hover};
                    border-radius: 3px;
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 9pt;
                    color: {tok.text_on_accent};
                }}
                QPushButton:hover {{
                    background: {tok.accent_hover};
                }}
                """
            )
        else:
            btn_ok.setStyleSheet(
                """
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FDFDFD, stop:1 #E5EBF2);
                    border: 1px solid #7DA2CE;
                    border-radius: 3px;
                    font-family: 'Segoe UI', sans-serif;
                    font-size: 9pt;
                    color: #1E395B;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F0F6FD, stop:1 #D9E8F8);
                    border: 1px solid #4888C8;
                }
                QPushButton:pressed {
                    background: #CCE0F4;
                    border: 1px solid #3377B8;
                }
                """
            )
        btn_ok.clicked.connect(self.accept)
        btn_box.addWidget(btn_ok)
        vbox.addLayout(btn_box)

        bg_dlg = tok.bg_surface if tok.is_dark else "#FFFFFF"
        self.setStyleSheet(
            f"""
            QDialog#AboutDialog {{
                background-color: {bg_dlg};
            }}
            """
        )

    def _on_check_updates(self) -> None:
        if self._update_thread is not None and self._update_thread.isRunning():
            return
        from PySide6.QtCore import QThread, Signal as QtSignal

        class _UpdateCheckWorker(QThread):
            result_ready = QtSignal(bool, object, str)

            def run(self) -> None:
                try:
                    from src.version import fetch_latest_release
                    info = fetch_latest_release()
                    self.result_ready.emit(True, info, "")
                except Exception as exc:
                    self.result_ready.emit(False, None, str(exc))

        self.btn_check_updates.setEnabled(False)
        self.lbl_update_status.setText("Checking GitHub Releases for updates...")
        worker = _UpdateCheckWorker(self)

        def _on_result(ok: bool, info: object, err: str) -> None:
            self._update_thread = None
            self.btn_check_updates.setEnabled(True)
            if not ok or not isinstance(info, dict):
                self.lbl_update_status.setText("Could not check for updates (offline or GitHub unreachable).")
                return
            from src.version import APP_VERSION, AUTO_UPDATE_LAST_CHECK_KEY, is_newer_version
            import time

            QSettings("PhotoGallery64", "PhotoGallery64").setValue(AUTO_UPDATE_LAST_CHECK_KEY, int(time.time()))
            latest_ver = str(info.get("version") or "")
            if not is_newer_version(latest_ver, APP_VERSION):
                self.lbl_update_status.setText(f"✓ You are running the latest version ({APP_VERSION}).")
                return

            self.lbl_update_status.setText(f"Update available: v{latest_ver} (current: {APP_VERSION}).")
            dlg = UpdateAvailableDialog(info, parent=self)
            dlg.exec()

        worker.result_ready.connect(_on_result)
        self._update_thread = worker
        worker.start()


def prompt_and_download_lama_addon(
    parent: QWidget | None = None,
    feature_name: str = "AI Neural Inpainting",
) -> bool:
    """
    Contextually prompt the user once to download the optional ~208 MB LaMa model
    when using Object Eraser / AI Expand / Panorama Fill for the first time.
    Returns True if the caller should proceed (downloaded or user chose Basic Inpainting),
    or False if the user cancelled.
    """
    from PySide6.QtCore import QSettings, QThread, Signal as QtSignal
    from PySide6.QtWidgets import QProgressDialog
    from src.imaging.creative_effects import (
        LAMA_MODEL_SIZE_MB,
        download_lama_model,
        get_lama_model_status,
    )

    if get_lama_model_status().get("installed"):
        return True

    settings = QSettings("PhotoGallery64", "PhotoGallery64")
    if bool(settings.value("ai/lama_prompted", False, type=bool)):
        return True

    box = QMessageBox(parent)
    box.setWindowTitle(f"Install AI Neural Inpainting (~{LAMA_MODEL_SIZE_MB} MB)?")
    box.setIcon(QMessageBox.Question)
    box.setText(f"Download the optional AI Neural Inpainting add-on (~{LAMA_MODEL_SIZE_MB} MB)?")
    box.setInformativeText(
        f"You're using {feature_name}. Installing the LaMa neural model greatly improves quality "
        "when removing objects or expanding borders.\n\n"
        "You can manage optional add-ons anytime in Options → Add-ons."
    )
    btn_dl = box.addButton(f"Download (~{LAMA_MODEL_SIZE_MB} MB)", QMessageBox.AcceptRole)
    btn_basic = box.addButton("Use Basic Inpainting", QMessageBox.NoRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    clicked = box.clickedButton()

    if clicked == btn_basic:
        settings.setValue("ai/lama_prompted", True)
        return True
    if clicked != btn_dl:
        return False

    settings.setValue("ai/lama_prompted", True)
    owner = parent.window() if parent is not None else None
    if owner is not None and hasattr(owner, "start_background_addon_download"):
        owner.start_background_addon_download("lama")
        return True

    from src.workers.addon_download_worker import AddonDownloadThread

    prog = QProgressDialog(f"Connecting to download AI Neural Inpainting (~{LAMA_MODEL_SIZE_MB} MB)...", "Cancel", 0, 100, parent)
    prog.setWindowTitle("Downloading Add-on")
    prog.setWindowModality(Qt.NonModal)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    prog.setMinimumDuration(0)
    style_progress_dialog(prog, parent, min_width=390)
    prog.show()

    t = AddonDownloadThread("lama", QApplication.instance())
    done_state: dict[str, Any] = {"ok": False, "cancelled": False, "err": ""}
    prog.canceled.connect(t.cancel)
    t.progress.connect(lambda d, tot: (prog.setValue(int(min(99, (d * 100) // tot))), prog.setLabelText(f"{t.last_status} ({d / (1024 * 1024):.1f} / {tot / (1024 * 1024):.1f} MB)")) if tot > 0 else None)
    t.status_changed.connect(lambda msg: prog.setLabelText(msg))
    t.finished_result.connect(lambda ok, canc, err: done_state.update({"ok": ok, "cancelled": canc, "err": err}))
    t.start()
    while t.isRunning():
        QApplication.processEvents()
        t.wait(30)
    if done_state["ok"]:
        prog.setValue(100)
    prog.close()
    prog.deleteLater()

    if not done_state["ok"] and not done_state["cancelled"]:
        detail = f"\n\nDetails: {done_state['err']}" if done_state["err"] else ""
        QMessageBox.warning(
            parent,
            "Download Failed",
            "Could not download the AI Neural Inpainting model. Falling back to Basic Inpainting." + detail,
        )
    return True


def prompt_and_download_rapidocr_addon(
    parent: QWidget | None = None,
    on_more_options: Any = None,
    engine: Any = None,
) -> bool:
    """
    When OCR is enabled by the user and no dedicated OCR engine (RapidOCR / Tesseract / winocr)
    is installed, prompt to 1-click download RapidOCR (~15 MB), open More Options, or Cancel.
    Returns True if an OCR engine is ready, False if downloading in background or cancelled.
    """
    from PySide6.QtWidgets import QProgressDialog
    from src.core.ocr_engine import (
        RAPIDOCR_SIZE_MB,
        has_configured_ocr_engine,
    )
    from src.workers.addon_download_worker import AddonDownloadThread

    if has_configured_ocr_engine():
        return True

    box = QMessageBox(parent)
    box.setWindowTitle("Enable Text Recognition (OCR)")
    box.setIcon(QMessageBox.Question)
    box.setText(f"Download RapidOCR (~{RAPIDOCR_SIZE_MB} MB) for offline text recognition?")
    box.setInformativeText(
        "No offline OCR engine (RapidOCR or Tesseract) is currently installed.\n\n"
        "You can also configure Tesseract or custom model paths in Options → Add-ons."
    )
    btn_dl = box.addButton(f"Download RapidOCR (~{RAPIDOCR_SIZE_MB} MB)", QMessageBox.AcceptRole)
    btn_more = box.addButton("More Options...", QMessageBox.ActionRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    clicked = box.clickedButton()

    if clicked == btn_more:
        if callable(on_more_options):
            on_more_options()
        else:
            dlg = AppSettingsDialog(initial_tab="addons", engine=engine, parent=parent)
            dlg.exec()
        return has_configured_ocr_engine()

    if clicked != btn_dl:
        return False

    owner = parent.window() if parent is not None else None
    if owner is not None and hasattr(owner, "start_background_addon_download"):
        owner.start_background_addon_download("rapidocr")
        return False

    prog = QProgressDialog(f"Downloading RapidOCR (~{RAPIDOCR_SIZE_MB} MB)...", "Cancel", 0, 100, parent)
    prog.setWindowTitle("Downloading OCR Add-on")
    prog.setWindowModality(Qt.NonModal)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    prog.setMinimumDuration(0)
    style_progress_dialog(prog, parent, min_width=380)
    prog.show()

    t = AddonDownloadThread("rapidocr", QApplication.instance())
    done_state: dict[str, Any] = {"ok": False, "cancelled": False, "err": ""}
    prog.canceled.connect(t.cancel)
    t.progress.connect(lambda d, tot: prog.setValue(int(min(99, (d * 100) // tot))) if tot > 0 else None)
    t.status_changed.connect(lambda msg: prog.setLabelText(msg))
    t.finished_result.connect(lambda ok, canc, err: done_state.update({"ok": ok, "cancelled": canc, "err": err}))
    t.start()
    while t.isRunning():
        QApplication.processEvents()
        t.wait(30)
    if done_state["ok"]:
        prog.setValue(100)
    prog.close()
    prog.deleteLater()

    if not done_state["ok"] and not done_state["cancelled"]:
        detail = f"\n\nDetails: {done_state['err']}" if done_state["err"] else ""
        QMessageBox.warning(
            parent,
            "Download Failed",
            "Could not download RapidOCR models. Check your internet connection and try again." + detail,
        )
        return False
    return bool(done_state["ok"])


def prompt_and_download_semantic_addon(
    parent: QWidget | None = None,
    on_more_options: Any = None,
) -> bool:
    """
    When Subjects is enabled or selected and the optional MobileCLIP2-S2 ONNX add-on
    is not yet installed, prompt to download it, open Add-ons settings, or Cancel.
    """
    from PySide6.QtWidgets import QProgressDialog
    from src.core.semantic_engine import SEMANTIC_ADDON_SIZE_MB, get_semantic_addon_status
    from src.workers.semantic_worker import SemanticDownloadThread

    if bool(get_semantic_addon_status().get("installed", False)):
        return True

    box = QMessageBox(parent)
    box.setWindowTitle("Enable Subjects & Semantic Search")
    box.setIcon(QMessageBox.Question)
    box.setText(f"Download MobileCLIP2-S2 (~{SEMANTIC_ADDON_SIZE_MB} MB) for offline Subjects and semantic search?")
    box.setInformativeText(
        "The optional MobileCLIP2-S2 ONNX add-on downloads in the background while you keep browsing, "
        "runs 100% locally offline from cached thumbnails, and can be managed anytime in Options -> Add-ons."
    )
    btn_dl = box.addButton(f"Download in Background (~{SEMANTIC_ADDON_SIZE_MB} MB)", QMessageBox.AcceptRole)
    btn_more = box.addButton("Open Add-ons...", QMessageBox.ActionRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    clicked = box.clickedButton()

    if clicked == btn_more:
        if callable(on_more_options):
            on_more_options()
        else:
            AppSettingsDialog(initial_tab="addons", parent=parent).exec()
        return bool(get_semantic_addon_status().get("installed", False))

    if clicked != btn_dl:
        return False

    owner = parent.window() if parent is not None else None
    if owner is not None and hasattr(owner, "start_background_semantic_download"):
        owner.start_background_semantic_download(upgrading=False)
        if hasattr(owner, "show_status_message"):
            owner.show_status_message("Downloading MobileCLIP2-S2 in the background - you can keep browsing", 5000)
        return False

    prog = QProgressDialog(f"Connecting to download MobileCLIP2-S2 (~{SEMANTIC_ADDON_SIZE_MB} MB)...", "Cancel", 0, 100, parent)
    prog.setWindowTitle("Downloading Subjects Add-on")
    prog.setWindowModality(Qt.NonModal)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    prog.setMinimumDuration(0)
    style_progress_dialog(prog, parent, min_width=420)
    prog.show()

    t = SemanticDownloadThread(QApplication.instance())
    done_state: dict[str, Any] = {"ok": False, "cancelled": False, "err": ""}
    prog.canceled.connect(t.cancel)
    t.progress.connect(lambda d, tot: (prog.setValue(int(min(99, (d * 100) // tot))), prog.setLabelText(f"{t.last_status} ({d / (1024 * 1024):.1f} / {tot / (1024 * 1024):.1f} MB)")) if tot > 0 else None)
    t.status_changed.connect(lambda msg: prog.setLabelText(msg))
    t.finished_result.connect(lambda ok, canc, err: done_state.update({"ok": ok, "cancelled": canc, "err": err}))
    t.start()
    while t.isRunning():
        QApplication.processEvents()
        t.wait(30)
    if done_state["ok"]:
        prog.setValue(100)
    prog.close()
    prog.deleteLater()

    if not done_state["ok"] and not done_state["cancelled"]:
        detail = f"\n\nDetails: {done_state['err']}" if done_state["err"] else ""
        QMessageBox.warning(parent, "Download Failed", "Could not download MobileCLIP2-S2 models." + detail)
        return False
    return bool(get_semantic_addon_status().get("installed", False))


