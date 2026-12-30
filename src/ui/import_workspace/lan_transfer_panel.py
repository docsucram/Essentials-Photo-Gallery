"""
Inline QR code transfer banner (`LanTransferPanel`) for the Import Workspace.

Renders a crisp HiDPI ISO/IEC 18004 QR code pointing at the active ephemeral
`LanPhoneTransferServer` URL, with copy-URL, optional network adapter switching,
live received counter, firewall hint, and stop action. Styled via `ThemeTokens`
across all four themes with strictly scoped container QSS.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.lan_phone_transfer import encode_qr_matrix
from src.ui.theme_tokens import (
    ThemeTokens,
    build_combobox_qss,
    button_qss,
    get_theme_tokens,
)


def _format_bytes(num_bytes: int) -> str:
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / (1024.0 ** 3):.1f} GB"
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024.0 ** 2):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024.0:.0f} KB"
    return f"{max(0, num_bytes)} B"


def render_qr_qimage(text: str, *, quiet_zone: int = 4, module_px: int = 6) -> QImage:
    """Renders `text` to a high-contrast RGB888 `QImage` with a white quiet zone."""
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    qz = max(4, int(quiet_zone))
    mp = max(1, int(module_px))
    total_px = (n + qz * 2) * mp

    img = QImage(total_px, total_px, QImage.Format.Format_RGB888)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#111827"))
    for r, row in enumerate(matrix):
        y = (r + qz) * mp
        for c, dark in enumerate(row):
            if dark:
                painter.drawRect((c + qz) * mp, y, mp, mp)
    painter.end()
    return img


def render_qr_pixmap(text: str, logical_size: int = 144, dpr: float = 2.0) -> QPixmap:
    """Renders a crisp `logical_size × logical_size` HiDPI `QPixmap` with >= 4-module quiet zone."""
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    qz = 4
    total_modules = n + qz * 2
    phys_size = max(total_modules, int(round(logical_size * dpr)))

    pm = QPixmap(phys_size, phys_size)
    pm.fill(QColor("#FFFFFF"))
    cell = phys_size / float(total_modules)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#111827"))
    for r, row in enumerate(matrix):
        y0 = int(round((r + qz) * cell))
        y1 = int(round((r + qz + 1) * cell))
        h = max(1, y1 - y0)
        for c, dark in enumerate(row):
            if dark:
                x0 = int(round((c + qz) * cell))
                x1 = int(round((c + qz + 1) * cell))
                painter.drawRect(x0, y0, max(1, x1 - x0), h)
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


class LanTransferPanel(QFrame):
    """Compact inline Wi-Fi QR transfer header mounted above `ImportGridView`."""

    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LanTransferPanel")
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._applied_theme_name: str | None = None
        self._port: int = 0
        self._token: str = ""
        self._lan_ips: list[str] = []
        self._current_url: str = ""
        self._received_count: int = 0
        self._received_bytes: int = 0

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button_text)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(16)

        # Left: white QR container (always light quiet zone for reliable camera scanning)
        self.qr_frame = QFrame(self)
        self.qr_frame.setObjectName("LanQrFrame")
        self.qr_frame.setFixedSize(152, 152)
        qlay = QVBoxLayout(self.qr_frame)
        qlay.setContentsMargins(4, 4, 4, 4)
        qlay.setSpacing(0)
        self.lbl_qr = QLabel(self.qr_frame)
        self.lbl_qr.setObjectName("LanQrLabel")
        self.lbl_qr.setFixedSize(144, 144)
        self.lbl_qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qlay.addWidget(self.lbl_qr)
        root.addWidget(self.qr_frame, 0, Qt.AlignmentFlag.AlignVCenter)

        # Right: info, URL, optional adapter picker, status, hint & stop button
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.lbl_title = QLabel("Receive Photos & Videos from Phone (Wi-Fi)", self)
        title_row.addWidget(self.lbl_title, 1)
        self.btn_stop = QPushButton("Stop Receiving", self)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        title_row.addWidget(self.btn_stop)
        right.addLayout(title_row)

        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self.txt_url = QLineEdit(self)
        self.txt_url.setObjectName("LanTransferUrl")
        self.txt_url.setReadOnly(True)
        self.txt_url.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        url_row.addWidget(self.txt_url, 1)
        self.btn_copy = QPushButton("Copy URL", self)
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self._on_copy_url)
        url_row.addWidget(self.btn_copy)
        right.addLayout(url_row)

        self.adapter_row = QWidget(self)
        self.adapter_row.setObjectName("LanAdapterRow")
        alay = QHBoxLayout(self.adapter_row)
        alay.setContentsMargins(0, 0, 0, 0)
        alay.setSpacing(6)
        self.lbl_adapter = QLabel("Network adapter:", self.adapter_row)
        alay.addWidget(self.lbl_adapter)
        self.cmb_adapter = QComboBox(self.adapter_row)
        self.cmb_adapter.currentIndexChanged.connect(self._on_adapter_changed)
        alay.addWidget(self.cmb_adapter, 1)
        alay.addStretch(1)
        self.adapter_row.setVisible(False)
        right.addWidget(self.adapter_row)

        self.lbl_status = QLabel("Scan the QR code with your phone camera · 0 items received", self)
        right.addWidget(self.lbl_status)

        self.lbl_hint = QLabel(
            "Phone and PC must be on the same Wi-Fi. Allow Private networks if Windows Firewall prompts.",
            self,
        )
        self.lbl_hint.setWordWrap(True)
        right.addWidget(self.lbl_hint)

        right.addStretch(1)
        root.addLayout(right, 1)

        self.apply_theme_mode(self._tokens.name)

    def current_url(self) -> str:
        return self._current_url

    def set_session(self, port: int, token: str, lan_ips: Sequence[str]) -> None:
        """Populates URL, optional network adapter selector, and QR code for a live session."""
        self._port = int(port)
        self._token = str(token)
        self._lan_ips = [str(ip).strip() for ip in lan_ips if str(ip).strip()] or ["127.0.0.1"]

        self.cmb_adapter.blockSignals(True)
        self.cmb_adapter.clear()
        for ip in self._lan_ips:
            self.cmb_adapter.addItem(ip, ip)
        self.cmb_adapter.setCurrentIndex(0)
        self.cmb_adapter.blockSignals(False)
        self.adapter_row.setVisible(len(self._lan_ips) > 1)

        self.update_received_stats(0, 0)
        self._apply_ip(self._lan_ips[0])

    def _apply_ip(self, ip: str) -> None:
        url = f"http://{ip}:{self._port}/t/{self._token}"
        self._current_url = url
        self.txt_url.setText(url)
        self.txt_url.setToolTip(url)
        try:
            pm = render_qr_pixmap(url, logical_size=144, dpr=2.0)
            self.lbl_qr.setPixmap(pm)
        except Exception:
            self.lbl_qr.setText("QR unavailable")

    def _on_adapter_changed(self, _index: int) -> None:
        ip = str(self.cmb_adapter.currentData() or "").strip()
        if ip and self._port and self._token:
            self._apply_ip(ip)

    def _on_copy_url(self) -> None:
        if not self._current_url:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._current_url)
        self.btn_copy.setText("Copied!")
        self._copy_reset_timer.start(1600)

    def _reset_copy_button_text(self) -> None:
        self.btn_copy.setText("Copy URL")

    def update_received_stats(self, count: int, total_bytes: int) -> None:
        self._received_count = max(0, int(count))
        self._received_bytes = max(0, int(total_bytes))
        if self._received_count == 0:
            self.lbl_status.setText("Scan the QR code with your phone camera · 0 items received")
        else:
            noun = "item" if self._received_count == 1 else "items"
            self.lbl_status.setText(
                f"{self._received_count:,} {noun} received ({_format_bytes(self._received_bytes)})"
            )

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        if self._applied_theme_name == tok.name:
            return
        self._applied_theme_name = tok.name
        self._tokens = tok

        self.setStyleSheet(
            f"QFrame#LanTransferPanel {{ background: {tok.bg_elevated}; "
            f"border-bottom: 1px solid {tok.border_subtle}; }}"
        )
        self.qr_frame.setStyleSheet(
            f"QFrame#LanQrFrame {{ background: #FFFFFF; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_md}px; }}"
        )
        self.lbl_qr.setStyleSheet("QLabel#LanQrLabel { background: #FFFFFF; color: #111827; border: none; }")
        self.lbl_title.setStyleSheet(
            f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 10.5pt; "
            f"font-weight: 700; background: transparent;"
        )
        self.txt_url.setStyleSheet(
            f"QLineEdit#LanTransferUrl {{ background: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; "
            f"padding: 4px 8px; font-family: 'Consolas', 'Segoe UI', monospace; font-size: 9pt; }}"
        )
        self.lbl_adapter.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;"
        )
        self.cmb_adapter.setStyleSheet(build_combobox_qss(tok.is_dark, compact=True))
        self.lbl_status.setStyleSheet(
            f"color: {tok.accent}; font-size: 9pt; font-weight: 600; background: transparent;"
        )
        self.lbl_hint.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8pt; background: transparent;"
        )
        self.btn_copy.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_stop.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
