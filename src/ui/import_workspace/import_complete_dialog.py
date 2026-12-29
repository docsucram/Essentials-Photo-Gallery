"""
Import Complete popup dialog (`src/ui/import_workspace/import_complete_dialog.py`).

Displays transfer summary counts, destination folder, and scrollable/copyable error
details for completed, partial-error, or interrupted imports. Styled via `ThemeTokens`
across all four themes with `apply_windows_dark_titlebar()`.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.import_engine import ImportTransferSummary
from src.ui.theme_tokens import (
    ThemeTokens,
    button_qss,
    dialog_base_qss,
    get_theme_tokens,
)
from src.ui.win32_frame import apply_windows_dark_titlebar


def _make_status_badge(kind: str, tokens: ThemeTokens, size: int = 36) -> QPixmap:
    """Renders a crisp vector status badge (success / warning / error)."""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if kind == "error":
        fg = QColor(tokens.danger)
    elif kind == "warning":
        fg = QColor(tokens.warning)
    else:
        fg = QColor(tokens.success)

    bg = QColor(fg)
    bg.setAlpha(38 if tokens.is_dark else 28)
    border = QColor(fg)
    border.setAlpha(140 if tokens.is_dark else 110)

    rect = QRectF(1.5, 1.5, size - 3.0, size - 3.0)
    p.setBrush(bg)
    p.setPen(QPen(border, 1.4))
    p.drawEllipse(rect)

    pen = QPen(fg, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    cx = size / 2.0
    cy = size / 2.0

    if kind == "success":
        p.drawLine(int(cx - 7), int(cy + 1), int(cx - 2), int(cy + 6))
        p.drawLine(int(cx - 2), int(cy + 6), int(cx + 8), int(cy - 6))
    elif kind == "warning":
        # Exclamation mark
        p.drawLine(int(cx), int(cy - 8), int(cx), int(cy + 2))
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx - 1.6, cy + 5.6, 3.2, 3.2))
    else:
        # Cross mark
        p.drawLine(int(cx - 6), int(cy - 6), int(cx + 6), int(cy + 6))
        p.drawLine(int(cx + 6), int(cy - 6), int(cx - 6), int(cy + 6))

    p.end()
    return pm


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or f"{singular}s")


class ImportCompleteDialog(QDialog):
    """Modal summary popup shown when an import transfer finishes or disconnects."""

    view_imported_requested = Signal()
    open_folder_requested = Signal()
    refresh_resume_requested = Signal()

    def __init__(
        self,
        summary: ImportTransferSummary,
        *,
        folder_count: int = 0,
        last_folder: Path | None = None,
        has_ingested: bool = False,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._summary = summary
        self._folder_count = max(0, int(folder_count))
        self._last_folder = last_folder
        self._has_ingested = bool(has_ingested)
        self._tokens: ThemeTokens = get_theme_tokens(theme_name)
        self._errors: list[str] = [str(e) for e in getattr(summary, "errors", ()) if str(e).strip()]
        self._has_errors: bool = bool(summary.failed > 0 or self._errors)
        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

        if summary.disconnected:
            self._kind = "warning"
            self.setWindowTitle("Import Interrupted")
        elif summary.failed > 0 and summary.imported == 0:
            self._kind = "error"
            self.setWindowTitle("Import Failed")
        elif summary.failed > 0:
            self._kind = "warning"
            self.setWindowTitle(
                f"Import Complete — {summary.failed:,} {_plural(summary.failed, 'Error')}"
            )
        else:
            self._kind = "success"
            self.setWindowTitle("Import Complete")

        self.setObjectName("ImportCompleteDialog")
        self.setMinimumWidth(460)
        if self._has_errors:
            self.resize(560, 400)
            self.setMinimumHeight(300)
        else:
            self.resize(480, 210)

        self._build_ui()
        self.apply_theme_mode(self._tokens.name)

    def _build_ui(self) -> None:
        s = self._summary
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        # Header row: status badge + headline + subtitle
        header = QHBoxLayout()
        header.setSpacing(14)
        header.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.lbl_badge = QLabel(self)
        self.lbl_badge.setFixedSize(36, 36)
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.lbl_badge, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)

        if s.disconnected:
            title = "Device disconnected during import"
            subtitle = (
                f"{s.imported:,} {_plural(s.imported, 'item')} imported safely. "
                f"Reconnect your device and click Refresh & Resume for the remaining "
                f"{s.remaining:,} {_plural(s.remaining, 'item')}."
            )
        elif s.failed > 0 and s.imported == 0:
            title = f"Could not import {s.failed:,} {_plural(s.failed, 'item')}"
            subtitle = "Review the errors below and check that the source and destination are accessible."
        elif s.failed > 0:
            title = (
                f"Imported {s.imported:,} {_plural(s.imported, 'item')} "
                f"with {s.failed:,} {_plural(s.failed, 'error')}"
            )
            subtitle = "Successfully imported items were saved to your library. Review the failed items below."
        elif self._folder_count > 0:
            title = (
                f"Imported {s.imported:,} {_plural(s.imported, 'item')} "
                f"into {self._folder_count:,} {_plural(self._folder_count, 'folder')}"
            )
            subtitle = (
                f"Saved to {self._last_folder}"
                if self._last_folder is not None
                else "All selected items were copied and verified."
            )
        else:
            title = f"Imported {s.imported:,} {_plural(s.imported, 'item')}"
            subtitle = "All selected items were copied and verified."

        self.lbl_title = QLabel(title, self)
        self.lbl_title.setWordWrap(True)
        title_font = QFont(self.lbl_title.font())
        title_font.setPointSizeF(11.5)
        title_font.setBold(True)
        self.lbl_title.setFont(title_font)
        text_col.addWidget(self.lbl_title)

        self.lbl_subtitle = QLabel(subtitle, self)
        self.lbl_subtitle.setWordWrap(True)
        self.lbl_subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if self._last_folder is not None:
            self.lbl_subtitle.setToolTip(str(self._last_folder))
        text_col.addWidget(self.lbl_subtitle)

        header.addLayout(text_col, 1)
        root.addLayout(header)

        # Compact destination / stats card when we have a partial import with folder path
        self.info_card = QFrame(self)
        self.info_card.setObjectName("ImportCompleteSummaryCard")
        card_lay = QHBoxLayout(self.info_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(12)

        stats_parts: list[str] = [f"Imported: {s.imported:,}"]
        if self._folder_count > 0:
            stats_parts.append(f"Folders: {self._folder_count:,}")
        if s.skipped > 0:
            stats_parts.append(f"Skipped: {s.skipped:,}")
        if s.failed > 0:
            stats_parts.append(f"Errors: {s.failed:,}")
        if s.remaining > 0:
            stats_parts.append(f"Remaining: {s.remaining:,}")

        self.lbl_stats = QLabel("   ·   ".join(stats_parts), self.info_card)
        self.lbl_stats.setWordWrap(True)
        card_lay.addWidget(self.lbl_stats, 1)
        root.addWidget(self.info_card)

        # Error details section (visible immediately whenever errors occurred)
        self.error_section = QWidget(self)
        err_lay = QVBoxLayout(self.error_section)
        err_lay.setContentsMargins(0, 0, 0, 0)
        err_lay.setSpacing(6)

        err_hdr = QHBoxLayout()
        err_hdr.setSpacing(8)
        err_count = len(self._errors) if self._errors else s.failed
        self.lbl_errors_header = QLabel(
            f"Error Details ({err_count:,})" if err_count > 0 else "Error Details",
            self.error_section,
        )
        err_hdr_font = QFont(self.lbl_errors_header.font())
        err_hdr_font.setPointSizeF(9.0)
        err_hdr_font.setBold(True)
        self.lbl_errors_header.setFont(err_hdr_font)
        err_hdr.addWidget(self.lbl_errors_header)
        err_hdr.addStretch(1)

        self.btn_copy_errors = QPushButton("Copy Errors", self.error_section)
        self.btn_copy_errors.setToolTip("Copy all error messages to the clipboard")
        self.btn_copy_errors.clicked.connect(self._copy_errors)
        err_hdr.addWidget(self.btn_copy_errors)
        err_lay.addLayout(err_hdr)

        self.txt_errors = QPlainTextEdit(self.error_section)
        self.txt_errors.setReadOnly(True)
        self.txt_errors.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.txt_errors.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.txt_errors.setMinimumHeight(110)
        error_text = "\n".join(self._errors) if self._errors else "No detailed error message was recorded."
        self.txt_errors.setPlainText(error_text)
        err_lay.addWidget(self.txt_errors, 1)

        self.error_section.setVisible(self._has_errors)
        root.addWidget(self.error_section, 1 if self._has_errors else 0)

        # Keep clean vertical spacing when no error section is shown
        if not self._has_errors:
            root.addStretch(1)

        # Action buttons row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        can_view = bool(s.imported > 0 and self._has_ingested)
        can_open_folder = bool(s.imported > 0 and self._last_folder is not None)

        self.btn_open_folder = QPushButton("Open Folder", self)
        self.btn_open_folder.setToolTip("Open the destination folder in File Explorer")
        self.btn_open_folder.setVisible(can_open_folder)
        self.btn_open_folder.clicked.connect(self.open_folder_requested.emit)
        btn_row.addWidget(self.btn_open_folder)

        self.btn_refresh_resume = QPushButton("Refresh & Resume", self)
        self.btn_refresh_resume.setVisible(bool(s.disconnected))
        self.btn_refresh_resume.clicked.connect(self._on_refresh_resume_clicked)
        btn_row.addWidget(self.btn_refresh_resume)

        self.btn_view_imported = QPushButton("View Imported Photos", self)
        self.btn_view_imported.setVisible(can_view)
        self.btn_view_imported.clicked.connect(self._on_view_imported_clicked)
        btn_row.addWidget(self.btn_view_imported)

        dismiss_label = "Close" if (s.disconnected or s.imported == 0) else "Keep Importing"
        self.btn_dismiss = QPushButton(dismiss_label, self)
        self.btn_dismiss.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_dismiss)

        # Sensible default button for Enter key
        if s.disconnected:
            self.btn_refresh_resume.setDefault(True)
        elif can_view:
            self.btn_view_imported.setDefault(True)
        else:
            self.btn_dismiss.setDefault(True)

        root.addLayout(btn_row)

    def _copy_errors(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.txt_errors.toPlainText())
        self.btn_copy_errors.setText("Copied")
        self._copy_reset_timer.start(1800)

    def _reset_copy_button(self) -> None:
        self.btn_copy_errors.setText("Copy Errors")

    def _on_view_imported_clicked(self) -> None:
        self.view_imported_requested.emit()
        self.accept()

    def _on_refresh_resume_clicked(self) -> None:
        self.refresh_resume_requested.emit()
        self.accept()

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        self._tokens = tok
        self.setStyleSheet(dialog_base_qss(theme_name=tok.name))
        self.lbl_badge.setPixmap(_make_status_badge(self._kind, tok, 36))
        self.lbl_title.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
        self.lbl_subtitle.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 9pt; background: transparent;"
        )
        self.info_card.setStyleSheet(
            f"QFrame#ImportCompleteSummaryCard {{ background: {tok.bg_card}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_md}px; }}"
        )
        self.lbl_stats.setStyleSheet(
            f"color: {tok.text_primary}; font-size: 8.5pt; font-weight: 500; background: transparent;"
        )
        err_title_color = tok.danger if self._kind == "error" else tok.warning
        self.lbl_errors_header.setStyleSheet(f"color: {err_title_color}; background: transparent;")
        self.txt_errors.setStyleSheet(
            f"QPlainTextEdit {{ background: {tok.bg_card}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; "
            f"padding: 8px; font-family: Consolas, 'Segoe UI', monospace; font-size: 8.5pt; }}"
        )
        self.btn_copy_errors.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_open_folder.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self.btn_refresh_resume.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.btn_view_imported.setStyleSheet(button_qss("primary", theme_name=tok.name))
        dismiss_role = (
            "secondary"
            if (not self.btn_view_imported.isHidden() or not self.btn_refresh_resume.isHidden())
            else "primary"
        )
        self.btn_dismiss.setStyleSheet(button_qss(dismiss_role, theme_name=tok.name))
        try:
            apply_windows_dark_titlebar(self, tok.is_dark)
        except Exception:
            pass
