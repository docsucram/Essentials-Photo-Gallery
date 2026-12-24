"""
Picasa-Style Folder Manager Dialog:
Provides per-folder monitoring policy ('always' | 'once' | 'excluded'),
Background AI indexing toggles (Faces, OCR), Private Folder isolation,
and cascading subfolder policy application.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from pathlib import Path
from typing import Any

from PySide6.QtCore import SIGNAL, QModelIndex, QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import CatalogRepository
from src.ui.theme_tokens import set_ui_role


def _privacy_settings() -> QSettings:
    return QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")


def has_private_pin() -> bool:
    return bool(str(_privacy_settings().value("privacy/pin_hash", "") or "").strip())


def hash_private_pin(pin: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt), 100_000)
    return f"{salt}:{dk.hex()}"


def verify_private_pin(pin: str) -> bool:
    stored = str(_privacy_settings().value("privacy/pin_hash", "") or "").strip()
    if ":" not in stored:
        return False
    salt_hex, expected_hex = stored.split(":", 1)
    try:
        dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt_hex), 100_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def get_private_auto_lock_minutes() -> int:
    try:
        return max(0, int(_privacy_settings().value("privacy/auto_lock_minutes", 0, type=int)))
    except Exception:
        return 0


def get_private_auth_mode() -> str:
    """Return private folder unlock mode: 'none', 'pin', or 'windows'."""
    mode = str(_privacy_settings().value("privacy/auth_mode", "") or "").strip().lower()
    if mode in ("none", "pin", "windows"):
        return mode
    return "pin" if has_private_pin() else "none"


def verify_windows_login(message: str = "Unlock Private Folders in Essentials Photo Gallery") -> bool:
    """Prompt Windows Hello / Windows Login verification on Windows 10/11."""
    import shutil
    import subprocess
    import sys

    if sys.platform != "win32":
        return False
    ps_exe = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not ps_exe:
        return False
    escaped = message.replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$null = [Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime]; "
        "$m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod })[0]; "
        "$op = [Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync('" + escaped + "'); "
        "$t = $m.MakeGenericMethod([Windows.Security.Credentials.UI.UserConsentVerificationResult]).Invoke($null, @($op)); "
        "$t.Wait(); Write-Output $t.Result"
    )
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=flags,
        )
        return proc.returncode == 0 and "Verified" in (proc.stdout or "")
    except Exception:
        return False


def set_private_lock_settings(
    *,
    pin: str | None = None,
    clear_pin: bool = False,
    auto_lock_minutes: int | None = None,
    auth_mode: str | None = None,
) -> None:
    s = _privacy_settings()
    if clear_pin:
        s.setValue("privacy/pin_hash", "")
    elif pin is not None and pin != "":
        s.setValue("privacy/pin_hash", hash_private_pin(pin))
    if auth_mode in ("none", "pin", "windows"):
        s.setValue("privacy/auth_mode", auth_mode)
    elif clear_pin and get_private_auth_mode() == "pin":
        s.setValue("privacy/auth_mode", "none")
    elif pin is not None and pin != "" and auth_mode is None:
        s.setValue("privacy/auth_mode", "pin")
    if auto_lock_minutes is not None:
        s.setValue("privacy/auto_lock_minutes", max(0, int(auto_lock_minutes)))


def format_folder_badges(folder: dict[str, Any]) -> str:
    """Build compact Picasa-style status prefix + badges for a folder row."""
    mode = str(folder.get("monitor_mode") or "always").lower()
    if mode == "once":
        prefix = "✓"
    elif mode == "excluded":
        prefix = "❌"
    else:
        prefix = "👁️"

    name = str(folder.get("name") or Path(str(folder.get("path") or "")).name or folder.get("path") or "")
    badges: list[str] = []
    if int(folder.get("is_private") or 0) == 1:
        badges.append("🔒 Private")
    if int(folder.get("scan_faces") if folder.get("scan_faces") is not None else 1) == 0:
        badges.append("No Faces")
    if int(folder.get("scan_ocr") if folder.get("scan_ocr") is not None else 1) == 0:
        badges.append("No OCR")
    if int(folder.get("scan_semantic") if folder.get("scan_semantic") is not None else 1) == 0:
        badges.append("No AI")
    if mode == "excluded":
        badges.append("Excluded")

    badge_str = f"  [{', '.join(badges)}]" if badges else ""
    return f"{prefix} {name}{badge_str}"


def _draw_status_pixmap(mode: str, size: int = 16) -> QPixmap:
    """Paint a crisp Picasa-style status icon (refresh, green check, or red X)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    m = mode.lower()
    if m == "once":
        pen = QPen(QColor("#16A34A"), 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(int(size * 0.2), int(size * 0.55), int(size * 0.42), int(size * 0.78))
        p.drawLine(int(size * 0.42), int(size * 0.78), int(size * 0.82), int(size * 0.25))
    elif m == "excluded":
        pen = QPen(QColor("#DC2626"), 2.3, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        pad = int(size * 0.22)
        p.drawLine(pad, pad, size - pad, size - pad)
        p.drawLine(size - pad, pad, pad, size - pad)
    else:
        # Blue circular refresh arrow (Scan Always)
        blue = QColor("#1D6FE8")
        pen = QPen(blue, 2.0, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        rect = QRectF(2.5, 2.5, size - 5.0, size - 5.0)
        p.drawArc(rect, 35 * 16, 285 * 16)
        # Arrowhead at top-right
        p.setBrush(blue)
        p.setPen(Qt.NoPen)
        ax = int(size * 0.78)
        ay = int(size * 0.30)
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPolygon
        tri = QPolygon([QPoint(ax + 2, ay + 2), QPoint(ax - 4, ay + 1), QPoint(ax + 1, ay - 4)])
        p.drawPolygon(tri)
    p.end()
    return pm


_STATUS_ICON_CACHE: dict[tuple[str, int], QIcon] = {}
_FOLDER_ROW_ICON_CACHE: dict[str, QIcon] = {}
_FEATURE_ICON_CACHE: dict[tuple[str, bool, int], QIcon] = {}


def _is_folder_offline(f: dict[str, Any]) -> bool:
    """Return True when a folder is marked offline or a local root folder is missing on disk."""
    if int(f.get("volume_offline") or 0) == 1:
        return True
    if f.get("parent_id") is None:
        raw_path = str(f.get("path") or "").strip()
        if raw_path and not raw_path.startswith("\\\\"):
            try:
                return not Path(raw_path).is_dir()
            except OSError:
                return True
    return False


def _make_status_icon(mode: str, size: int = 16) -> QIcon:
    key = (mode.lower(), int(size))
    cached = _STATUS_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    icon = QIcon(_draw_status_pixmap(mode, size))
    _STATUS_ICON_CACHE[key] = icon
    return icon


def _make_folder_row_icon(mode: str) -> QIcon:
    """Composite [Status Icon] + [Standard OS Folder Icon] for the left tree."""
    key = mode.lower()
    cached = _FOLDER_ROW_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    w, h = 36, 16
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    status_pm = _draw_status_pixmap(mode, 16)
    p.drawPixmap(0, 0, status_pm)

    app = QApplication.instance()
    if app is not None:
        folder_icon = app.style().standardIcon(QStyle.SP_DirIcon)
        folder_pm = folder_icon.pixmap(16, 16)
        p.drawPixmap(20, 0, folder_pm)
    p.end()
    icon = QIcon(pm)
    _FOLDER_ROW_ICON_CACHE[key] = icon
    return icon


def _make_feature_icon(kind: str, enabled: bool, size: int = 16) -> QIcon:
    """Paint crisp HiDPI indicator icons for Faces, OCR, AI, and Private."""
    key = (kind, bool(enabled), int(size))
    cached = _FEATURE_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 16.0, size / 16.0)

    if kind == "private":
        if enabled:
            color = QColor("#D97706")
            p.setPen(QPen(color, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(5, 2, 6, 6), 0, 180 * 16)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(3.5, 6.5, 9, 7.5), 1.5, 1.5)
        else:
            color = QColor("#94A3B8")
            p.setPen(QPen(color, 1.3))
            p.setBrush(Qt.NoBrush)
            # Open shackle (shifted up & open on right)
            p.drawArc(QRectF(5.5, 1.5, 6, 6), 20 * 16, 160 * 16)
            p.drawRoundedRect(QRectF(3.5, 7.0, 9, 7.0), 1.5, 1.5)
    elif kind == "faces":
        color = QColor("#2563EB") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(5.0, 2.5, 6.0, 6.0))
        p.drawArc(QRectF(2.5, 9.0, 11.0, 7.0), 0, 180 * 16)
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    elif kind == "ocr":
        color = QColor("#0D9488") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(2.5, 2.0, 11.0, 12.0), 1.5, 1.5)
        f = QFont()
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(2.5, 2.0, 11.0, 12.0), Qt.AlignCenter, "T")
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    elif kind == "ai":
        color = QColor("#7C3AED") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(color if enabled else Qt.NoBrush)
        # 4-point sparkle
        spark = QPolygonF([
            QPointF(8.0, 1.8),
            QPointF(9.6, 6.4),
            QPointF(14.2, 8.0),
            QPointF(9.6, 9.6),
            QPointF(8.0, 14.2),
            QPointF(6.4, 9.6),
            QPointF(1.8, 8.0),
            QPointF(6.4, 6.4),
        ])
        p.drawPolygon(spark)
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    p.end()
    icon = QIcon(pm)
    _FEATURE_ICON_CACHE[key] = icon
    return icon


class _CenteredIconDelegate(QStyledItemDelegate):
    """Centers QTreeWidgetItem icons inside fixed-width policy columns."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        raw_icon = index.data(Qt.DecorationRole)
        icon = raw_icon if isinstance(raw_icon, QIcon) and not raw_icon.isNull() else opt.icon
        opt.icon = QIcon()
        opt.features &= ~QStyleOptionViewItem.HasDecoration
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        if not icon.isNull():
            pm = icon.pixmap(16, 16)
            if not pm.isNull():
                x = opt.rect.x() + (opt.rect.width() - 16) // 2
                y = opt.rect.y() + (opt.rect.height() - 16) // 2
                painter.drawPixmap(x, y, pm)


class _ElidedPathLabel(QLabel):
    """Single-line label that middle-elides long folder paths to fit available width."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setMinimumWidth(80)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._full_text = text
        self.setToolTip(text)
        self._update_elided()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        w = max(80, self.width() - 4)
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideMiddle, w)
        super().setText(elided)


class _FolderManagerTree(QTreeWidget):
    """QTreeWidget with high-contrast branch chevrons, guide lines, and pointer cursor on icon columns."""

    def __init__(self, parent: QWidget | None = None, is_dark: bool = False) -> None:
        super().__init__(parent)
        self._is_dark = bool(is_dark)
        self.setMouseTracking(True)
        if self.viewport() is not None:
            self.viewport().setMouseTracking(True)

    def mouseMoveEvent(self, event: Any) -> None:
        idx = self.indexAt(event.pos())
        if idx.isValid() and idx.column() in (1, 2, 3, 4):
            self.viewport().setCursor(Qt.PointingHandCursor)
        else:
            self.viewport().setCursor(Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        if self.viewport() is not None:
            self.viewport().setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        self.viewport().update()

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        if not index.isValid():
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        indent = max(16, self.indentation())
        guide_col = QColor("#334155") if self._is_dark else QColor("#CBD5E1")
        arrow_col = QColor("#E2E8F0") if self._is_dark else QColor("#334155")

        ancestors: list[QModelIndex] = []
        cur = index
        while cur.isValid():
            ancestors.append(cur)
            cur = cur.parent()
        ancestors.reverse()
        depth = len(ancestors) - 1

        cy = rect.top() + rect.height() / 2.0
        half_indent = indent / 2.0

        painter.setPen(QPen(guide_col, 1.0))
        for lvl in range(depth):
            x_lvl = rect.left() + lvl * indent + half_indent
            if lvl < depth - 1:
                anc = ancestors[lvl + 1]
                parent_idx = anc.parent()
                sib_count = self.model().rowCount(parent_idx)
                if anc.row() < sib_count - 1:
                    painter.drawLine(QPointF(x_lvl, rect.top()), QPointF(x_lvl, rect.bottom()))
            else:
                parent_idx = index.parent()
                sib_count = self.model().rowCount(parent_idx)
                has_next = index.row() < sib_count - 1
                y_end = float(rect.bottom()) if has_next else cy
                painter.drawLine(QPointF(x_lvl, rect.top()), QPointF(x_lvl, y_end))
                painter.drawLine(QPointF(x_lvl, cy), QPointF(x_lvl + half_indent - 2.0, cy))

        if self.model().hasChildren(index):
            cx = rect.left() + depth * indent + half_indent
            painter.setPen(QPen(arrow_col, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if self.isExpanded(index):
                painter.drawPolyline(
                    QPolygonF([
                        QPointF(cx - 4.0, cy - 2.0),
                        QPointF(cx, cy + 2.5),
                        QPointF(cx + 4.0, cy - 2.0),
                    ])
                )
            else:
                painter.drawPolyline(
                    QPolygonF([
                        QPointF(cx - 2.0, cy - 4.0),
                        QPointF(cx + 2.5, cy),
                        QPointF(cx - 2.0, cy + 4.0),
                    ])
                )

        painter.restore()


class FolderManagerDialog(QDialog):
    """Picasa-style Folder Manager for monitoring, AI indexing, and Private Folder policies."""

    policies_changed = Signal()
    scan_ocr_requested = Signal(int)
    open_ocr_options_requested = Signal()
    folder_add_requested = Signal(str)
    folder_removed = Signal(list)
    folder_relocated = Signal(int, str, str)

    def __init__(
        self,
        repo: CatalogRepository,
        parent: QWidget | None = None,
        *,
        initial_folder_id: int | None = None,
        is_dark: bool | None = None,
        theme_name: str | None = None,
        semantic_repo: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FolderManagerDialog")
        self.repo = repo
        self._semantic_repo = semantic_repo if semantic_repo is not None else getattr(parent, "semantic_repo", None)
        self._initial_folder_id = initial_folder_id
        self._folder_map: dict[int, dict[str, Any]] = {}
        self._item_map: dict[int, QTreeWidgetItem] = {}
        self._loading_ui = False

        from src.ui.theme_tokens import get_theme_tokens, is_dark_theme

        resolved_name = theme_name or getattr(parent, "current_theme", None)
        if is_dark is None:
            is_dark = is_dark_theme(str(resolved_name or "")) or (
                self.palette().color(self.backgroundRole()).lightness() < 128
            )
        self._tokens = get_theme_tokens(resolved_name, is_dark=bool(is_dark))
        self._is_dark = bool(self._tokens.is_dark)

        self.setWindowTitle("Folder Manager")
        default_h = 715
        try:
            scr = self.screen() or QApplication.primaryScreen()
            if scr is not None:
                default_h = max(540, min(715, scr.availableGeometry().height() - 40))
        except Exception:
            default_h = 715
        self.resize(900, default_h)
        self.setMinimumSize(720, 540)
        self._setup_ui()
        self._apply_theme_styles()
        self.refresh_tree(select_folder_id=initial_folder_id)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(self, self._tokens.is_dark)

    def _setup_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(10)

        header = QLabel(
            "Configure how folders are monitored, indexed for Faces & Text (OCR), or hidden in Private Mode."
        )
        header.setWordWrap(True)
        root_layout.addWidget(header)

        splitter = QSplitter(Qt.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter, 1)

        # Left Pane: Hierarchical Folder Tree
        left_frame = QFrame(splitter)
        left_layout = QVBoxLayout(left_frame)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.addWidget(QLabel("Catalog & Monitored Folders:"))

        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(4)
        self.txt_filter_folders = QLineEdit(left_frame)
        self.txt_filter_folders.setPlaceholderText("Filter folders...")
        self.txt_filter_folders.setClearButtonEnabled(True)
        self.txt_filter_folders.textChanged.connect(self._apply_folder_filter)
        nav_row.addWidget(self.txt_filter_folders, 1)

        self.btn_expand_all = QPushButton("Expand", left_frame)
        self.btn_expand_all.setToolTip("Expand all folders")
        self.btn_expand_all.clicked.connect(lambda: self.tree_folders.expandAll())
        nav_row.addWidget(self.btn_expand_all)

        self.btn_collapse_all = QPushButton("Collapse", left_frame)
        self.btn_collapse_all.setToolTip("Collapse to top-level folders")
        self.btn_collapse_all.clicked.connect(lambda: self.tree_folders.collapseAll())
        nav_row.addWidget(self.btn_collapse_all)
        left_layout.addLayout(nav_row)

        self.tree_folders = _FolderManagerTree(left_frame, is_dark=self._is_dark)
        self.tree_folders.setIndentation(20)
        self.tree_folders.setColumnCount(5)
        self.tree_folders.setHeaderHidden(False)
        col_labels = ["Folder", "Faces", "OCR", "AI", "Private"]
        self.tree_folders.setHeaderLabels(col_labels)
        self.tree_folders.setAlternatingRowColors(True)
        self.tree_folders.setUniformRowHeights(True)
        self.tree_folders.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree_folders.setIconSize(QSize(36, 16))
        self.tree_folders.setViewportMargins(0, 0, 4, 0)
        hdr_item = self.tree_folders.headerItem()
        if hdr_item is not None:
            hdr_item.setTextAlignment(0, Qt.AlignLeft | Qt.AlignVCenter)
            for col in (1, 2, 3, 4):
                hdr_item.setTextAlignment(col, Qt.AlignCenter)
        hdr = self.tree_folders.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        header_fm = hdr.fontMetrics()
        self._col_icon_delegate = _CenteredIconDelegate(self.tree_folders)
        for col in (1, 2, 3, 4):
            hdr.setSectionResizeMode(col, QHeaderView.Fixed)
            col_w = max(36, header_fm.horizontalAdvance(col_labels[col]) + 16)
            self.tree_folders.setColumnWidth(col, col_w)
            self.tree_folders.setItemDelegateForColumn(col, self._col_icon_delegate)
        self.tree_folders.itemSelectionChanged.connect(self._on_tree_item_selection_changed)
        self.tree_folders.itemClicked.connect(self._on_tree_item_clicked)
        left_layout.addWidget(self.tree_folders, 1)

        folder_ops_row = QHBoxLayout()
        folder_ops_row.setContentsMargins(0, 2, 0, 0)
        folder_ops_row.setSpacing(6)
        self.btn_add_folder = QPushButton("+ Add Folder...", left_frame)
        self.btn_add_folder.setToolTip("Add a folder from disk to the catalog")
        self.btn_add_folder.clicked.connect(self._on_add_folder_clicked)
        folder_ops_row.addWidget(self.btn_add_folder)

        self.btn_relocate_folder = QPushButton("Relink Folder…", left_frame)
        self.btn_relocate_folder.setToolTip(
            "Update the saved catalog path if this folder already moved or its drive letter changed. "
            "Does NOT move or copy files on disk."
        )
        self.btn_relocate_folder.clicked.connect(self._on_relocate_folder_clicked)
        folder_ops_row.addWidget(self.btn_relocate_folder)

        self.btn_remove_folder = QPushButton("Remove from Catalog...", left_frame)
        self.btn_remove_folder.setToolTip("Remove selected folder(s) from catalog (files on disk are untouched)")
        self.btn_remove_folder.clicked.connect(self._on_remove_folder_clicked)
        folder_ops_row.addWidget(self.btn_remove_folder)
        folder_ops_row.addStretch(1)
        left_layout.addLayout(folder_ops_row)

        self.legend_label = QLabel("↻ Always  •  ✓ Once  •  × Excluded")
        self.legend_label.setStyleSheet("font-size: 11px;")
        set_ui_role(self.legend_label, "muted")
        left_layout.addWidget(self.legend_label)

        # Right Pane: Settings for Selected Folder (wrapped in frameless vertical QScrollArea)
        right_scroll = QScrollArea(splitter)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        right_frame = QWidget(right_scroll)
        right_layout = QVBoxLayout(right_frame)
        right_layout.setContentsMargins(8, 0, 6, 4)
        right_layout.setSpacing(10)
        right_scroll.setWidget(right_frame)

        self.lbl_selected_title = QLabel("Settings for Selected Folder", right_frame)
        self.lbl_selected_title.setStyleSheet("font-size: 13px;")
        set_ui_role(self.lbl_selected_title, "title")
        right_layout.addWidget(self.lbl_selected_title)

        self.lbl_selected_path = _ElidedPathLabel("Select a folder on the left.", right_frame)
        self.lbl_selected_path.setStyleSheet("font-size: 11px;")
        set_ui_role(self.lbl_selected_path, "muted")
        right_layout.addWidget(self.lbl_selected_path)

        self.offline_banner = QFrame(right_frame)
        self.offline_banner.setObjectName("FolderOfflineBanner")
        banner_layout = QHBoxLayout(self.offline_banner)
        banner_layout.setContentsMargins(10, 8, 10, 8)
        banner_layout.setSpacing(8)
        self.lbl_offline_banner = QLabel(
            "This folder is currently offline or missing on disk. If it moved or its drive letter "
            "changed, locate the existing folder to relink your catalog.",
            self.offline_banner,
        )
        self.lbl_offline_banner.setWordWrap(True)
        banner_layout.addWidget(self.lbl_offline_banner, 1)
        self.btn_banner_locate = QPushButton("Locate Folder…", self.offline_banner)
        self.btn_banner_locate.setToolTip(
            "Update the saved catalog path if this folder already moved or its drive letter changed. "
            "Does NOT move or copy files on disk."
        )
        self.btn_banner_locate.clicked.connect(self._on_relocate_folder_clicked)
        banner_layout.addWidget(self.btn_banner_locate, 0, Qt.AlignVCenter)
        self.offline_banner.setVisible(False)
        right_layout.addWidget(self.offline_banner)

        def _add_helper_note(parent_layout: QVBoxLayout, text: str, parent_w: QWidget) -> QLabel:
            lbl = QLabel(text, parent_w)
            lbl.setWordWrap(True)
            lbl.setContentsMargins(22, 0, 0, 2)
            lbl.setStyleSheet("font-size: 11px;")
            set_ui_role(lbl, "muted")
            parent_layout.addWidget(lbl)
            return lbl

        # 1. Monitoring Policy Radio Group
        grp_monitor = QGroupBox("Monitoring Policy", right_frame)
        mon_layout = QVBoxLayout(grp_monitor)
        mon_layout.setSpacing(3)
        self.radio_always = QRadioButton("Scan Always", grp_monitor)
        self.radio_always.setIcon(_make_status_icon("always"))
        mon_layout.addWidget(self.radio_always)
        self._lbl_always_hint = _add_helper_note(mon_layout, "Monitor for new or changed files", grp_monitor)

        self.radio_once = QRadioButton("Scan Once", grp_monitor)
        self.radio_once.setIcon(_make_status_icon("once"))
        mon_layout.addWidget(self.radio_once)
        self._lbl_once_hint = _add_helper_note(
            mon_layout, "Keep in catalog; skip live watching and startup rescans", grp_monitor
        )

        self.radio_excluded = QRadioButton("Exclude from catalog", grp_monitor)
        self.radio_excluded.setIcon(_make_status_icon("excluded"))
        mon_layout.addWidget(self.radio_excluded)
        self._lbl_excluded_hint = _add_helper_note(
            mon_layout, "Hides from catalog; keeps files on disk", grp_monitor
        )

        self.monitor_group = QButtonGroup(grp_monitor)
        self.monitor_group.addButton(self.radio_always)
        self.monitor_group.addButton(self.radio_once)
        self.monitor_group.addButton(self.radio_excluded)
        right_layout.addWidget(grp_monitor)

        self.radio_always.toggled.connect(self._on_policy_control_changed)
        self.radio_once.toggled.connect(self._on_policy_control_changed)
        self.radio_excluded.toggled.connect(self._on_policy_control_changed)

        # 2. Background AI Indexing Checkboxes
        grp_ai = QGroupBox("Background AI Indexing", right_frame)
        ai_layout = QVBoxLayout(grp_ai)
        ai_layout.setSpacing(6)
        self.chk_scan_faces = QCheckBox("Scan for Faces && People", grp_ai)
        self.chk_scan_faces.stateChanged.connect(self._on_policy_control_changed)
        ai_layout.addWidget(self.chk_scan_faces)

        self.btn_clear_faces = QPushButton("Clear Unconfirmed Face Suggestions in Folder", grp_ai)
        self.btn_clear_faces.clicked.connect(self._on_clear_unconfirmed_faces)
        ai_layout.addWidget(self.btn_clear_faces)

        self.chk_scan_ocr = QCheckBox("Scan for Text in Photos (OCR)", grp_ai)
        self.chk_scan_ocr.stateChanged.connect(self._on_scan_ocr_toggled)
        ai_layout.addWidget(self.chk_scan_ocr)

        self.btn_scan_ocr_now = QPushButton("Scan Folder for Text Now", grp_ai)
        self.btn_scan_ocr_now.clicked.connect(self._on_scan_ocr_now)
        ai_layout.addWidget(self.btn_scan_ocr_now)

        self.chk_scan_semantic = QCheckBox("Include in Semantic Search && AI Subjects", grp_ai)
        self.chk_scan_semantic.stateChanged.connect(self._on_policy_control_changed)
        ai_layout.addWidget(self.chk_scan_semantic)

        ocr_cfg_row = QHBoxLayout()
        self.lbl_ocr_backend = QLabel("OCR Engine: detecting...", grp_ai)
        self.lbl_ocr_backend.setStyleSheet("font-size: 11px;")
        set_ui_role(self.lbl_ocr_backend, "muted")
        self.btn_configure_ocr = QPushButton("OCR Settings in Options...", grp_ai)
        self.btn_configure_ocr.setToolTip("Open Options → Add-ons to choose the OCR engine or set model paths")
        self.btn_configure_ocr.clicked.connect(self._on_configure_ocr_path)
        ocr_cfg_row.addWidget(self.lbl_ocr_backend, 1)
        ocr_cfg_row.addWidget(self.btn_configure_ocr)
        ai_layout.addLayout(ocr_cfg_row)
        QTimer.singleShot(0, self._refresh_ocr_backend_label)
        right_layout.addWidget(grp_ai)

        # 3. Private Folders Checkbox + Unlock / Auto-Lock
        grp_priv = QGroupBox("Private Folders && Access", right_frame)
        priv_layout = QVBoxLayout(grp_priv)
        priv_layout.setSpacing(4)
        self.chk_is_private = QCheckBox("Private Folder", grp_priv)
        self.chk_is_private.stateChanged.connect(self._on_policy_control_changed)
        priv_layout.addWidget(self.chk_is_private)
        self._lbl_private_hint = _add_helper_note(
            priv_layout,
            "Hides photos, people, tags, and places when Private Mode is locked.",
            grp_priv,
        )

        self.btn_private_lock_settings = QPushButton("Unlock && Auto-Lock Settings...", grp_priv)
        self.btn_private_lock_settings.clicked.connect(self._on_private_lock_settings)
        priv_layout.addWidget(self.btn_private_lock_settings)
        right_layout.addWidget(grp_priv)

        # Automatic Subfolder Inheritance Checkbox (default ON)
        self.chk_auto_cascade = QCheckBox("Apply changes to subfolders automatically", right_frame)
        saved_cascade = _privacy_settings().value("ui/folder_manager_auto_cascade", True)
        if isinstance(saved_cascade, str):
            cascade_on = saved_cascade.strip().lower() not in ("false", "0", "no", "")
        else:
            cascade_on = bool(saved_cascade)
        self.chk_auto_cascade.setChecked(cascade_on)
        self.chk_auto_cascade.toggled.connect(
            lambda checked: _privacy_settings().setValue("ui/folder_manager_auto_cascade", bool(checked))
        )
        right_layout.addWidget(self.chk_auto_cascade)

        right_layout.addStretch(1)

        splitter.setStretchFactor(0, 6)
        splitter.setStretchFactor(1, 5)

        # Bottom Close row
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        root_layout.addLayout(btn_row)

        self._set_controls_enabled(False)

    def _apply_theme_styles(self) -> None:
        from src.ui.theme_tokens import scrollbar_qss

        tok = self._tokens
        is_dark = tok.is_dark
        inp_bg = tok.bg_input
        radio_border = tok.border_strong or tok.border_subtle
        banner_bg = "#3D2B10" if is_dark else "#FEF3C7"
        banner_border = tok.warning
        banner_text = "#FDE68A" if is_dark else "#78350F"
        hdr_bg = tok.bg_header or tok.bg_elevated

        self.setStyleSheet(
            f"""
            QDialog#FolderManagerDialog {{
                background-color: {tok.bg_surface};
                color: {tok.text_primary};
            }}
            QDialog#FolderManagerDialog QLabel {{
                color: {tok.text_primary};
                background: transparent;
            }}
            QDialog#FolderManagerDialog QScrollArea,
            QDialog#FolderManagerDialog QScrollArea > QWidget > QWidget {{
                background: transparent;
                border: none;
            }}
            QDialog#FolderManagerDialog QGroupBox {{
                color: {tok.accent};
                font-weight: 600;
                border: 1px solid {tok.border_subtle};
                border-radius: 5px;
                margin-top: 8px;
                padding-top: 10px;
                background-color: {tok.bg_card};
            }}
            QDialog#FolderManagerDialog QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
                color: {tok.accent};
            }}
            QDialog#FolderManagerDialog QRadioButton, QCheckBox {{
                color: {tok.text_primary};
                background: transparent;
                spacing: 6px;
            }}
            QDialog#FolderManagerDialog QRadioButton:disabled,
            QDialog#FolderManagerDialog QCheckBox:disabled {{
                color: {tok.text_secondary};
            }}
            QDialog#FolderManagerDialog QRadioButton::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 8px;
                border: 1.5px solid {radio_border};
                background-color: {inp_bg};
            }}
            QDialog#FolderManagerDialog QRadioButton::indicator:hover {{
                border-color: {tok.accent};
            }}
            QDialog#FolderManagerDialog QRadioButton::indicator:checked {{
                border: 1.5px solid {tok.accent};
                background-color: qradialgradient(
                    cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5,
                    stop: 0 {tok.accent},
                    stop: 0.50 {tok.accent},
                    stop: 0.56 {inp_bg},
                    stop: 1 {inp_bg}
                );
            }}
            QDialog#FolderManagerDialog QRadioButton::indicator:disabled {{
                border-color: {tok.border_subtle};
                background-color: {tok.bg_card};
            }}
            QDialog#FolderManagerDialog QLineEdit {{
                background-color: {inp_bg};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: 4px;
                padding: 3px 6px;
            }}
            QDialog#FolderManagerDialog QLineEdit:focus {{
                border-color: {tok.accent};
            }}
            QDialog#FolderManagerDialog QLineEdit:disabled {{
                color: {tok.text_secondary};
                background-color: {tok.bg_card};
            }}
            QDialog#FolderManagerDialog QPushButton {{
                background-color: {tok.bg_elevated};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: 4px;
                padding: 4px 10px;
            }}
            QDialog#FolderManagerDialog QPushButton:hover {{
                background-color: {tok.bg_hover};
                border: 1px solid {tok.accent};
            }}
            QDialog#FolderManagerDialog QPushButton:disabled {{
                color: {tok.text_secondary};
                background-color: {tok.bg_surface};
                border-color: {tok.border_subtle};
            }}
            QDialog#FolderManagerDialog QTreeWidget {{
                background-color: {inp_bg};
                alternate-background-color: {tok.bg_surface};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
            }}
            QDialog#FolderManagerDialog QTreeWidget::item:selected {{
                background-color: {tok.selection_bg};
                color: {tok.selection_text};
            }}
            QDialog#FolderManagerDialog QHeaderView::section {{
                background-color: {hdr_bg};
                color: {tok.text_primary};
                border: none;
                border-bottom: 1px solid {tok.border_subtle};
                border-right: 1px solid {tok.border_subtle};
                padding: 4px 6px;
                font-weight: 600;
            }}
            QFrame#FolderOfflineBanner {{
                background-color: {banner_bg};
                border: 1px solid {banner_border};
                border-radius: 5px;
            }}
            QFrame#FolderOfflineBanner QLabel {{
                color: {banner_text};
                font-size: 11px;
                background: transparent;
            }}
            {scrollbar_qss(theme_name=tok.name, is_dark=is_dark)}
            """
        )
        muted_css = f"color: {tok.text_secondary}; font-size: 11px;"
        for lbl in (
            self.lbl_selected_path,
            self.lbl_ocr_backend,
            self.legend_label,
            self._lbl_always_hint,
            self._lbl_once_hint,
            self._lbl_excluded_hint,
            self._lbl_private_hint,
        ):
            lbl.setStyleSheet(muted_css)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self.radio_always,
            self.radio_once,
            self.radio_excluded,
            self.chk_scan_faces,
            self.btn_clear_faces,
            self.chk_scan_ocr,
            self.btn_scan_ocr_now,
            self.chk_scan_semantic,
            self.chk_is_private,
            self.chk_auto_cascade,
        ):
            w.setEnabled(enabled)

    def _apply_folder_to_item(self, item: QTreeWidgetItem, f: dict[str, Any]) -> None:
        """Update an existing QTreeWidgetItem's icons, offline cue, and tooltips from folder policy dict."""
        mode = str(f.get("monitor_mode") or "always").lower()
        faces_on = int(f.get("scan_faces") if f.get("scan_faces") is not None else 1) == 1
        ocr_on = int(f.get("scan_ocr") if f.get("scan_ocr") is not None else 0) == 1
        sem_on = int(f.get("scan_semantic") if f.get("scan_semantic") is not None else 1) == 1
        is_priv = int(f.get("is_private") or 0) == 1
        is_offline = _is_folder_offline(f)

        base_name = str(f.get("name") or Path(str(f.get("path") or "")).name or f.get("path") or "")
        item.setText(0, f"{base_name} (Offline)" if is_offline else base_name)
        if is_offline:
            item.setForeground(0, QColor(self._tokens.warning))
        else:
            item.setForeground(0, QColor(self._tokens.text_primary))

        item.setIcon(0, _make_folder_row_icon(mode))
        tip0 = format_folder_badges(f)
        if is_offline:
            tip0 += "\nOffline or missing on disk — click Locate Folder… to relink."
        item.setToolTip(0, tip0)

        item.setIcon(1, _make_feature_icon("faces", faces_on))
        item.setToolTip(1, f"Scan Faces: {'On' if faces_on else 'Off'} (click to toggle)")

        item.setIcon(2, _make_feature_icon("ocr", ocr_on))
        item.setToolTip(2, f"Scan Text (OCR): {'On' if ocr_on else 'Off'} (click to toggle)")

        item.setIcon(3, _make_feature_icon("ai", sem_on))
        item.setToolTip(3, f"Semantic Search & AI Subjects: {'On' if sem_on else 'Off'} (click to toggle)")

        item.setIcon(4, _make_feature_icon("private", is_priv))
        item.setToolTip(
            4,
            f"Private Folder: {'On (Hidden when locked)' if is_priv else 'Off'} (click to toggle)",
        )

    def _sync_selection_actions(self, ids: list[int]) -> None:
        """Keep Remove, Relink/Locate, and the offline banner in sync with the current selection."""
        if hasattr(self, "btn_remove_folder"):
            self.btn_remove_folder.setEnabled(bool(ids))
        single_offline = False
        if len(ids) == 1 and ids[0] in self._folder_map:
            single_offline = _is_folder_offline(self._folder_map[ids[0]])
        if hasattr(self, "btn_relocate_folder"):
            self.btn_relocate_folder.setEnabled(len(ids) == 1)
            self.btn_relocate_folder.setText("Locate Folder…" if single_offline else "Relink Folder…")
        if hasattr(self, "offline_banner"):
            self.offline_banner.setVisible(single_offline)

    def refresh_tree(
        self,
        select_folder_id: int | None = None,
        select_folder_ids: list[int] | None = None,
    ) -> None:
        vbar = self.tree_folders.verticalScrollBar()
        prev_scroll = vbar.value() if vbar is not None else 0

        raw_folders = self.repo.get_all_folders_with_policies()
        folders: list[dict[str, Any]] = []
        for f in raw_folders:
            fname = str(f.get("name") or Path(str(f.get("path") or "")).name or "")
            parts_lower = {p.lower() for p in Path(str(f.get("path") or "")).parts}
            if fname.lower() == ".originalfiles" or ".originalfiles" in parts_lower:
                continue
            folders.append(f)

        self._folder_map = {int(f["id"]): f for f in folders}
        self._item_map.clear()

        self.tree_folders.setUpdatesEnabled(False)
        self.tree_folders.blockSignals(True)
        try:
            self.tree_folders.clear()

            for f in folders:
                fid = int(f["id"])
                name = str(f.get("name") or Path(str(f.get("path") or "")).name or f.get("path") or "")

                item = QTreeWidgetItem([name, "", "", "", ""])
                item.setData(0, Qt.UserRole, fid)
                if f.get("parent_id") is None:
                    root_font = item.font(0)
                    root_font.setBold(True)
                    item.setFont(0, root_font)
                self._apply_folder_to_item(item, f)
                self._item_map[fid] = item

            from src.db.folder_tree_ops import normalize_folder_path

            path_to_fid: dict[str, int] = {}
            for f in folders:
                norm_p = normalize_folder_path(f.get("path"))
                if norm_p:
                    path_to_fid[norm_p] = int(f["id"])

            for f in folders:
                fid = int(f["id"])
                pid = f.get("parent_id")
                item = self._item_map[fid]
                if pid is not None and int(pid) in self._item_map and int(pid) != fid:
                    self._item_map[int(pid)].addChild(item)
                else:
                    norm_p = normalize_folder_path(f.get("path"))
                    parent_fid: int | None = None
                    if norm_p:
                        cur_p = norm_p
                        while True:
                            slash_idx = cur_p.rfind("/")
                            if slash_idx <= 0:
                                break
                            cur_p = cur_p[:slash_idx]
                            cand = path_to_fid.get(cur_p)
                            if cand is not None and cand != fid and cand in self._item_map:
                                parent_fid = cand
                                break
                    if parent_fid is not None:
                        self._item_map[parent_fid].addChild(item)
                    else:
                        self.tree_folders.addTopLevelItem(item)

            targets: list[int] = []
            if select_folder_ids:
                targets = [int(i) for i in select_folder_ids if int(i) in self._item_map]
            elif select_folder_id is not None and int(select_folder_id) in self._item_map:
                targets = [int(select_folder_id)]
            elif folders:
                targets = [int(folders[0]["id"])]

            if targets:
                for tid in targets:
                    self._item_map[tid].setSelected(True)
                self.tree_folders.setCurrentItem(self._item_map[targets[0]])
        finally:
            self.tree_folders.blockSignals(False)
            self.tree_folders.setUpdatesEnabled(True)

        if vbar is not None:
            vbar.setValue(prev_scroll)
            if prev_scroll > 0:
                QTimer.singleShot(0, lambda v=prev_scroll, bar=vbar: bar.setValue(v))

        if targets:
            self._load_folders_into_controls(targets)
        else:
            self._set_controls_enabled(False)
        self._sync_selection_actions(targets)
        if hasattr(self, "txt_filter_folders") and self.txt_filter_folders.text().strip():
            self._apply_folder_filter(self.txt_filter_folders.text())

    def _apply_folder_filter(self, query: str) -> None:
        q = query.strip().lower()

        def _filter_item(item: QTreeWidgetItem) -> bool:
            name_match = not q or q in item.text(0).lower()
            child_match = False
            for i in range(item.childCount()):
                if _filter_item(item.child(i)):
                    child_match = True
            visible = name_match or child_match
            item.setHidden(not visible)
            if q and child_match:
                item.setExpanded(True)
            return visible

        self.tree_folders.setUpdatesEnabled(False)
        try:
            for i in range(self.tree_folders.topLevelItemCount()):
                _filter_item(self.tree_folders.topLevelItem(i))
        finally:
            self.tree_folders.setUpdatesEnabled(True)

    def _on_add_folder_clicked(self) -> None:
        from src.utils.paths import get_user_pictures_dir
        start_dir = str(get_user_pictures_dir())
        folder = QFileDialog.getExistingDirectory(self, "Add Folder to Catalog", start_dir)
        if not folder:
            return
        if self.receivers(SIGNAL("folder_add_requested(QString)")) > 0:
            self.folder_add_requested.emit(folder)
        else:
            p = Path(folder)
            self.repo.upsert_folder(str(p), p.name or str(p), None, int(p.stat().st_mtime))
            self.policies_changed.emit()
        self.refresh_tree()

    def _on_relocate_folder_clicked(self) -> None:
        from src.db.folder_tree_ops import collect_descendant_folder_ids, normalize_folder_path
        from src.utils.paths import get_user_pictures_dir

        ids = self.selected_folder_ids()
        if len(ids) != 1:
            return
        fid = ids[0]
        f = self._folder_map.get(fid)
        if not f:
            return

        old_path = str(f.get("path") or "")
        is_offline = _is_folder_offline(f)
        parent_candidate = Path(old_path).parent if old_path else None
        if parent_candidate is not None and not str(parent_candidate).startswith("\\\\") and parent_candidate.is_dir():
            start_dir = str(parent_candidate)
        else:
            start_dir = str(get_user_pictures_dir())

        dlg_title = "Locate Moved Folder" if is_offline else "Relink Folder (Updates Catalog Path Only)"
        chosen = QFileDialog.getExistingDirectory(self, dlg_title, start_dir)
        if not chosen:
            return

        old_cmp = normalize_folder_path(old_path)
        new_cmp = normalize_folder_path(chosen)
        if new_cmp == old_cmp:
            QMessageBox.warning(
                self,
                "Same Folder Selected",
                "The selected folder is already the current catalog path for this entry.",
            )
            return
        old_prefix_cmp = old_cmp if old_cmp.endswith("/") else f"{old_cmp}/"
        if old_cmp and new_cmp.startswith(old_prefix_cmp):
            QMessageBox.warning(
                self,
                "Invalid Target Folder",
                "Cannot relink a folder into one of its own subfolders.",
            )
            return
        for other_id, other_row in self._folder_map.items():
            if other_id != fid and normalize_folder_path(other_row.get("path")) == new_cmp:
                QMessageBox.warning(
                    self,
                    "Folder Already in Catalog",
                    f"Another cataloged folder already uses that path:\n{other_row.get('path')}",
                )
                return

        desc_ids = collect_descendant_folder_ids(self._folder_map, [fid], include_base=False)
        matched, sampled, total_items = self.repo.check_relocate_target_matches(fid, chosen)

        if total_items > 0 and matched == 0:
            warn_box = QMessageBox(self)
            warn_box.setIcon(QMessageBox.Warning)
            warn_box.setWindowTitle("No Matching Photos Found")
            warn_box.setText(
                f"0 of {sampled} checked photos were found in the selected folder."
            )
            warn_box.setInformativeText(
                "Relink Folder only updates paths in your catalog — it does NOT move or copy files on your PC. "
                "To move photos on disk, move the folder in File Explorer (or drag folders in the Left Navigation pane) first."
            )
            btn_anyway = warn_box.addButton("Relink Anyway", QMessageBox.AcceptRole)
            btn_cancel = warn_box.addButton("Cancel", QMessageBox.RejectRole)
            warn_box.setDefaultButton(btn_cancel)
            warn_box.exec()
            if warn_box.clickedButton() is not btn_anyway:
                return
        else:
            lines = [
                f"From: {old_path}",
                f"To: {chosen}",
                f"Subfolders affected: {len(desc_ids)}",
                f"Cataloged items: {total_items:,}",
            ]
            if sampled > 0:
                lines.append(f"Verified {matched} of {sampled} expected files in the new folder.")
            lines.append("")
            lines.append(
                "Files on disk are untouched. All tags, ratings, faces, albums, and cached thumbnails stay intact."
            )
            ans = QMessageBox.question(
                self,
                "Confirm Relink Folder",
                "\n".join(lines),
                QMessageBox.Ok | QMessageBox.Cancel,
                QMessageBox.Ok,
            )
            if ans != QMessageBox.Ok:
                return

        try:
            self.repo.relocate_folder_tree(fid, chosen)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Could Not Relink Folder", str(exc))
            return

        self.folder_relocated.emit(fid, old_path, chosen)
        self.policies_changed.emit()
        self.refresh_tree(select_folder_id=fid)

    def _on_remove_folder_clicked(self) -> None:
        fids = self.selected_folder_ids()
        if not fids:
            return
        # Skip descendants whose ancestor is also selected
        fid_set = set(fids)
        top_fids: list[int] = []
        for fid in fids:
            f = self._folder_map.get(fid)
            pid = f.get("parent_id") if f else None
            anc_selected = False
            while pid is not None:
                if int(pid) in fid_set:
                    anc_selected = True
                    break
                pf = self._folder_map.get(int(pid))
                pid = pf.get("parent_id") if pf else None
            if not anc_selected:
                top_fids.append(fid)

        label = (
            f"'{self._folder_map[top_fids[0]].get('name')}'"
            if len(top_fids) == 1 and top_fids[0] in self._folder_map
            else f"{len(top_fids)} selected folders"
        )
        ans = QMessageBox.question(
            self,
            "Remove Folder from Catalog",
            f"Remove {label} (and any subfolders) from the catalog?\n\n"
            "Your original files on disk will NOT be deleted.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        removed_ids: list[int] = []
        for fid in top_fids:
            removed_ids.extend(self.repo.remove_folder_tree(fid))
        if removed_ids:
            self.folder_removed.emit(removed_ids)
        self.policies_changed.emit()
        self.refresh_tree()

    def selected_folder_ids(self) -> list[int]:
        ids: list[int] = []
        for item in self.tree_folders.selectedItems():
            val = item.data(0, Qt.UserRole)
            if val is not None:
                fid = int(val)
                if fid not in ids:
                    ids.append(fid)
        if not ids:
            cur = self.tree_folders.currentItem()
            if cur is not None:
                val = cur.data(0, Qt.UserRole)
                if val is not None:
                    ids.append(int(val))
        return ids

    def selected_folder_id(self) -> int | None:
        ids = self.selected_folder_ids()
        return ids[0] if ids else None

    def _on_tree_item_selection_changed(self) -> None:
        ids = self.selected_folder_ids()
        if not ids:
            self._set_controls_enabled(False)
            self._sync_selection_actions([])
            return
        self._load_folders_into_controls(ids)
        self._sync_selection_actions(ids)

    def _collect_target_ids_with_descendants(self, base_ids: list[int]) -> list[int]:
        """Return base_ids plus all descendant folder IDs when auto-cascade is enabled."""
        ordered: list[int] = []
        seen: set[int] = set()
        for fid in base_ids:
            if fid not in seen:
                seen.add(fid)
                ordered.append(fid)
        if not (hasattr(self, "chk_auto_cascade") and self.chk_auto_cascade.isChecked()):
            return ordered

        from src.db.folder_tree_ops import collect_descendant_folder_ids

        return collect_descendant_folder_ids(self._folder_map, ordered, include_base=True)

    def _purge_semantic_vectors_for_folders(self, folder_ids: list[int]) -> None:
        """Delete persisted semantic embeddings for all media in folder_ids."""
        if not folder_ids or not hasattr(self.repo, "get_media_ids_in_folders"):
            return
        media_ids = self.repo.get_media_ids_in_folders(folder_ids)
        if not media_ids:
            return
        if self._semantic_repo is not None:
            self._semantic_repo.delete_vectors(media_ids)
            return
        engine = getattr(self.repo, "engine", None)
        cat_path = getattr(engine, "catalog_path", None)
        if cat_path is None:
            return
        sem_db_path = Path(cat_path).parent / "semantic_vectors.db"
        if not sem_db_path.is_file():
            return
        from src.core.semantic_engine import SemanticVectorRepository

        tmp_repo = SemanticVectorRepository(sem_db_path)
        try:
            tmp_repo.delete_vectors(media_ids)
        finally:
            tmp_repo.close()

    def _on_tree_item_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        if item is None or column not in (1, 2, 3, 4):
            return
        fid_val = item.data(0, Qt.UserRole)
        if fid_val is None:
            return
        clicked_fid = int(fid_val)
        sel_ids = self.selected_folder_ids()
        base_ids = sel_ids if (len(sel_ids) > 1 and clicked_fid in sel_ids) else [clicked_fid]
        target_ids = self._collect_target_ids_with_descendants(base_ids)

        f0 = self._folder_map.get(clicked_fid)
        if not f0:
            return

        col_map = {
            1: ("scan_faces", 1),
            2: ("scan_ocr", 0),
            3: ("scan_semantic", 1),
            4: ("is_private", 0),
        }
        field, default_val = col_map[column]
        cur_on = int(f0.get(field) if f0.get(field) is not None else default_val) == 1
        new_val = not cur_on

        if field == "scan_ocr" and new_val is True and not self._ensure_ocr_ready_prompt():
            return

        cascade = bool(hasattr(self, "chk_auto_cascade") and self.chk_auto_cascade.isChecked())
        if hasattr(self.repo, "update_folders_policy_batch"):
            self.repo.update_folders_policy_batch(
                target_ids, cascade_subfolders=cascade, **{field: new_val}
            )
        else:
            for tid in target_ids:
                self.repo.update_folder_policy(tid, **{field: new_val})

        for tid in target_ids:
            if tid in self._folder_map:
                self._folder_map[tid][field] = 1 if new_val else 0
                if tid in self._item_map:
                    self._apply_folder_to_item(self._item_map[tid], self._folder_map[tid])

        if field == "scan_semantic" and not new_val:
            self._purge_semantic_vectors_for_folders(target_ids)

        self._load_folders_into_controls(sel_ids or base_ids)
        self.policies_changed.emit()

    def _load_folder_into_controls(self, folder_id: int) -> None:
        self._load_folders_into_controls([folder_id])

    def _load_folders_into_controls(self, folder_ids: list[int]) -> None:
        rows = [self._folder_map[fid] for fid in folder_ids if fid in self._folder_map]
        if not rows:
            self._set_controls_enabled(False)
            return

        self._loading_ui = True
        try:
            self._set_controls_enabled(True)
            if len(rows) == 1:
                f = rows[0]
                self.lbl_selected_title.setText("Settings for Selected Folder")
                self.lbl_selected_path.setText(
                    f"{f['path']}  ({int(f.get('media_count') or 0):,} cataloged items)"
                )
            else:
                total_items = sum(int(r.get("media_count") or 0) for r in rows)
                self.lbl_selected_title.setText(f"Settings for {len(rows)} Selected Folders")
                self.lbl_selected_path.setText(
                    f"{len(rows)} folders selected  ({total_items:,} cataloged items total)"
                )

            modes = {str(r.get("monitor_mode") or "always").lower() for r in rows}
            self.monitor_group.setExclusive(False)
            if len(modes) == 1:
                m = next(iter(modes))
                self.radio_always.setChecked(m == "always")
                self.radio_once.setChecked(m == "once")
                self.radio_excluded.setChecked(m == "excluded")
            else:
                self.radio_always.setChecked(False)
                self.radio_once.setChecked(False)
                self.radio_excluded.setChecked(False)
            self.monitor_group.setExclusive(True)

            def _apply_check(chk: QCheckBox, key: str, default: int) -> None:
                vals = {int(r.get(key) if r.get(key) is not None else default) == 1 for r in rows}
                if len(vals) == 1:
                    chk.setTristate(False)
                    chk.setChecked(next(iter(vals)))
                else:
                    chk.setTristate(True)
                    chk.setCheckState(Qt.PartiallyChecked)

            _apply_check(self.chk_scan_faces, "scan_faces", 1)
            _apply_check(self.chk_scan_ocr, "scan_ocr", 0)
            _apply_check(self.chk_scan_semantic, "scan_semantic", 1)
            _apply_check(self.chk_is_private, "is_private", 0)
        finally:
            self._loading_ui = False

    def _current_mode_value(self) -> str | None:
        if self.radio_always.isChecked():
            return "always"
        if self.radio_once.isChecked():
            return "once"
        if self.radio_excluded.isChecked():
            return "excluded"
        return None

    def _on_policy_control_changed(self) -> None:
        if self._loading_ui:
            return
        fids = self.selected_folder_ids()
        if not fids:
            return

        new_mode = self._current_mode_value()
        if new_mode == "excluded":
            need_confirm = any(
                str(self._folder_map.get(fid, {}).get("monitor_mode") or "always").lower() != "excluded"
                for fid in fids
            )
            if need_confirm:
                msg = (
                    f"Remove {len(fids)} selected folder(s) and their subfolders from the Photo Gallery catalog?\n\n"
                    if len(fids) > 1
                    else "Remove this folder and its subfolders from the Photo Gallery catalog?\n\n"
                )
                reply = QMessageBox.question(
                    self,
                    "Exclude Folder from Catalog",
                    msg + "Your original files on disk will NOT be deleted, and parent folder scans will skip them.",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    self._load_folders_into_controls(fids)
                    return
                for fid in fids:
                    self.repo.exclude_folder_from_catalog(fid)

        faces_arg = None if self.chk_scan_faces.checkState() == Qt.PartiallyChecked else self.chk_scan_faces.isChecked()
        ocr_arg = None if self.chk_scan_ocr.checkState() == Qt.PartiallyChecked else self.chk_scan_ocr.isChecked()
        sem_arg = None if self.chk_scan_semantic.checkState() == Qt.PartiallyChecked else self.chk_scan_semantic.isChecked()
        priv_arg = None if self.chk_is_private.checkState() == Qt.PartiallyChecked else self.chk_is_private.isChecked()

        target_ids = self._collect_target_ids_with_descendants(fids)

        cascade = bool(hasattr(self, "chk_auto_cascade") and self.chk_auto_cascade.isChecked())
        if hasattr(self.repo, "update_folders_policy_batch"):
            self.repo.update_folders_policy_batch(
                target_ids,
                monitor_mode=new_mode,
                scan_faces=faces_arg,
                scan_ocr=ocr_arg,
                scan_semantic=sem_arg,
                is_private=priv_arg,
                cascade_subfolders=cascade,
            )
        else:
            for fid in target_ids:
                self.repo.update_folder_policy(
                    fid,
                    monitor_mode=new_mode,
                    scan_faces=faces_arg,
                    scan_ocr=ocr_arg,
                    scan_semantic=sem_arg,
                    is_private=priv_arg,
                )

        if new_mode == "excluded":
            self.refresh_tree(select_folder_ids=fids)
        else:
            for fid in target_ids:
                f_dict = self._folder_map.get(fid)
                if f_dict is not None:
                    if new_mode is not None:
                        f_dict["monitor_mode"] = new_mode
                    if faces_arg is not None:
                        f_dict["scan_faces"] = 1 if faces_arg else 0
                    if ocr_arg is not None:
                        f_dict["scan_ocr"] = 1 if ocr_arg else 0
                    if sem_arg is not None:
                        f_dict["scan_semantic"] = 1 if sem_arg else 0
                    if priv_arg is not None:
                        f_dict["is_private"] = 1 if priv_arg else 0
                    item = self._item_map.get(fid)
                    if item is not None:
                        self._apply_folder_to_item(item, f_dict)

        if sem_arg is False:
            self._purge_semantic_vectors_for_folders(target_ids)
        self.policies_changed.emit()

    def _on_apply_to_subfolders(self) -> None:
        fids = self.selected_folder_ids()
        if not fids:
            return
        updated = 0
        is_excluded = self._current_mode_value() == "excluded"
        for fid in fids:
            updated += self.repo.apply_folder_policy_to_subfolders(fid)
            if is_excluded:
                self.repo.exclude_folder_from_catalog(fid)

        if is_excluded:
            self.refresh_tree(select_folder_ids=fids)
        else:
            # Update descendant items in place so tree scroll position does not jump
            from src.db.folder_tree_ops import collect_descendant_folder_ids

            for fid in fids:
                src = self._folder_map.get(fid)
                if src is None:
                    continue
                for cid in collect_descendant_folder_ids(self._folder_map, [fid], include_base=False):
                    dst = self._folder_map.get(cid)
                    if dst is not None:
                        dst["monitor_mode"] = src.get("monitor_mode")
                        dst["scan_faces"] = src.get("scan_faces")
                        dst["scan_ocr"] = src.get("scan_ocr")
                        dst["scan_semantic"] = src.get("scan_semantic")
                        dst["is_private"] = src.get("is_private")
                        item = self._item_map.get(cid)
                        if item is not None:
                            self._apply_folder_to_item(item, dst)
        self.policies_changed.emit()
        QMessageBox.information(
            self,
            "Applied to Subfolders",
            f"Updated settings on {updated} subfolder(s).",
        )

    def _on_clear_unconfirmed_faces(self) -> None:
        fids = self.selected_folder_ids()
        if not fids:
            return
        cleared = sum(self.repo.clear_unconfirmed_faces_in_folder(fid) for fid in fids)
        self.policies_changed.emit()
        QMessageBox.information(
            self,
            "Cleared Unconfirmed Faces",
            f"Removed {cleared} unconfirmed face suggestion(s) in selected folder(s).",
        )

    def _ensure_ocr_ready_prompt(self) -> bool:
        from src.core.ocr_engine import has_configured_ocr_engine
        if has_configured_ocr_engine():
            return True
        from src.ui.dialogs import prompt_and_download_rapidocr_addon
        ok = prompt_and_download_rapidocr_addon(self, on_more_options=self._on_configure_ocr_path)
        self._refresh_ocr_backend_label()
        return ok

    def _on_scan_ocr_toggled(self, state: int) -> None:
        if self._loading_ui:
            return
        if self.chk_scan_ocr.isChecked() and not self._ensure_ocr_ready_prompt():
            self.chk_scan_ocr.blockSignals(True)
            self.chk_scan_ocr.setChecked(False)
            self.chk_scan_ocr.blockSignals(False)
            return
        self._on_policy_control_changed()

    def _on_scan_ocr_now(self) -> None:
        fids = self.selected_folder_ids()
        if not fids:
            return
        if not self._ensure_ocr_ready_prompt():
            return
        if not self.chk_scan_ocr.isChecked():
            self.chk_scan_ocr.blockSignals(True)
            self.chk_scan_ocr.setChecked(True)
            self.chk_scan_ocr.blockSignals(False)
            self._on_policy_control_changed()
        for fid in fids:
            self.scan_ocr_requested.emit(fid)

    def _refresh_ocr_backend_label(self) -> None:
        from src.core.ocr_engine import get_ocr_engine_status

        st = get_ocr_engine_status()
        labels = {
            "rapidocr": "RapidOCR (ONNX)",
            "winocr": "Windows Native OCR (WinRT)",
            "windows_media_ocr": "Windows.Media.Ocr",
            "pytesseract": "Tesseract OCR",
            "stub": "Not configured (MSER stub)",
        }
        b_name = st["backend"]
        desc = labels.get(b_name, b_name)
        if b_name == "pytesseract" and st.get("tesseract_detected"):
            desc = f"Tesseract ({Path(st['tesseract_detected']).name})"
        self.lbl_ocr_backend.setText(f"OCR Engine: {desc}")

    def _on_configure_ocr_path(self) -> None:
        from PySide6.QtCore import SIGNAL
        if hasattr(self.parent(), "_open_settings_dialog") or self.receivers(SIGNAL("open_ocr_options_requested()")) > 0:
            self.open_ocr_options_requested.emit()
            return
        from src.core.ocr_engine import (
            OcrEngine,
            detect_tesseract_executable,
            get_ocr_engine_status,
            resolve_tesseract_executable,
        )

        from src.ui.win32_frame import apply_windows_dark_titlebar

        tok = self._tokens
        dlg = QDialog(self)
        dlg.setWindowTitle("Configure Offline OCR Engine")
        dlg.setMinimumWidth(460)
        dlg.setStyleSheet(
            f"""
            QDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}
            QLabel {{ color: {tok.text_primary}; background: transparent; }}
            QPushButton {{
                background-color: {tok.bg_elevated}; color: {tok.text_primary};
                border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}
            """
        )
        v = QVBoxLayout(dlg)

        st = get_ocr_engine_status()
        info = QLabel(
            f"Active Engine: <b>{st['backend']}</b><br>"
            f"Detected Tesseract: <code>{st['tesseract_detected'] or 'Not found'}</code><br>"
            f"Custom RapidOCR Folder: <code>{st['custom_model_dir'] or 'Auto / None'}</code>",
            dlg,
        )
        info.setWordWrap(True)
        v.addWidget(info)

        hint = QLabel(
            "For Tesseract OCR, select <b>tesseract.exe</b> (usually inside "
            "<code>C:\\Program Files\\Tesseract-OCR\\</code>). For RapidOCR, select the folder "
            "containing <code>*det*.onnx</code> and <code>*rec*.onnx</code>.",
            dlg,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px;")
        v.addWidget(hint)

        btn_tess = QPushButton("Select tesseract.exe...", dlg)
        btn_rapid = QPushButton("Select RapidOCR Models Folder...", dlg)
        from src.ui.icon_provider import make_wlpg_icon

        btn_reset = QPushButton("Auto-Detect / Reset to Default", dlg)
        btn_reset.setIcon(make_wlpg_icon("restore", 14))
        btn_reset.setIconSize(QSize(14, 14))
        btn_close = QPushButton("Close", dlg)

        def _pick_tess() -> None:
            start_dir = r"C:\Program Files\Tesseract-OCR" if Path(r"C:\Program Files\Tesseract-OCR").is_dir() else ""
            exe, _ = QFileDialog.getOpenFileName(
                dlg,
                "Select tesseract.exe (e.g. C:\\Program Files\\Tesseract-OCR\\tesseract.exe)",
                start_dir,
                "Tesseract Executable (tesseract.exe);;Executables (*.exe);;All Files (*)",
            )
            if exe:
                resolved = resolve_tesseract_executable(exe) or exe
                OcrEngine.save_ocr_paths(tesseract_path=resolved)
                self._refresh_ocr_backend_label()
                dlg.accept()

        def _pick_rapid() -> None:
            folder = QFileDialog.getExistingDirectory(dlg, "Select RapidOCR ONNX Models Folder")
            if folder:
                OcrEngine.save_ocr_paths(custom_model_dir=folder)
                self._refresh_ocr_backend_label()
                dlg.accept()

        def _reset_auto() -> None:
            OcrEngine.save_ocr_paths(custom_model_dir="", tesseract_path="")
            detected = detect_tesseract_executable()
            self._refresh_ocr_backend_label()
            QMessageBox.information(
                dlg,
                "OCR Auto-Detect",
                f"Reset to auto-detect.\nDetected Tesseract: {detected or 'None'}\n"
                f"Active Engine: {OcrEngine().backend_name}",
            )
            dlg.accept()

        btn_tess.clicked.connect(_pick_tess)
        btn_rapid.clicked.connect(_pick_rapid)
        btn_reset.clicked.connect(_reset_auto)
        btn_close.clicked.connect(dlg.reject)

        v.addWidget(btn_tess)
        v.addWidget(btn_rapid)
        v.addWidget(btn_reset)
        v.addWidget(btn_close)
        apply_windows_dark_titlebar(dlg, tok.is_dark)
        dlg.exec()

    def _on_private_lock_settings(self) -> None:
        from src.ui.theme_tokens import build_combobox_qss
        from src.ui.win32_frame import apply_windows_dark_titlebar

        tok = self._tokens
        dlg = QDialog(self)
        dlg.setWindowTitle("Private Folders Unlock & Auto-Lock")
        dlg.setStyleSheet(
            f"""
            QDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}
            QLabel {{ color: {tok.text_primary}; background: transparent; }}
            QLineEdit {{
                background-color: {tok.bg_input}; color: {tok.text_primary};
                border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 3px 6px;
            }}
            QLineEdit:disabled {{ color: {tok.text_secondary}; background-color: {tok.bg_card}; }}
            QPushButton {{
                background-color: {tok.bg_elevated}; color: {tok.text_primary};
                border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}
            {build_combobox_qss(tok.is_dark)}
            """
        )
        form = QFormLayout(dlg)

        cmb_auth = QComboBox(dlg)
        cmb_auth.addItem("1-Click Unlock (No Passcode)", "none")
        cmb_auth.addItem("Passcode / PIN", "pin")
        cmb_auth.addItem("Windows Login / Windows Hello", "windows")
        cur_auth = get_private_auth_mode()
        auth_idx = cmb_auth.findData(cur_auth)
        cmb_auth.setCurrentIndex(max(0, auth_idx))
        form.addRow("Unlock Method:", cmb_auth)

        txt_pin = QLineEdit(dlg)
        txt_pin.setEchoMode(QLineEdit.Password)
        txt_pin.setPlaceholderText("Leave blank to keep current" if has_private_pin() else "Enter new PIN / Passcode")
        form.addRow("Passcode / PIN:", txt_pin)

        def _sync_pin_fields() -> None:
            is_pin = cmb_auth.currentData() == "pin"
            txt_pin.setEnabled(is_pin)

        cmb_auth.currentIndexChanged.connect(_sync_pin_fields)
        _sync_pin_fields()

        cmb_timeout = QComboBox(dlg)
        for label, mins in [("Off (Manual lock only)", 0), ("5 minutes", 5), ("15 minutes", 15), ("30 minutes", 30)]:
            cmb_timeout.addItem(label, mins)
        cur_mins = get_private_auto_lock_minutes()
        idx = cmb_timeout.findData(cur_mins)
        cmb_timeout.setCurrentIndex(max(0, idx))
        form.addRow("Auto-Lock Idle Timeout:", cmb_timeout)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        apply_windows_dark_titlebar(dlg, tok.is_dark)

        if dlg.exec() == QDialog.Accepted:
            chosen_mode = str(cmb_auth.currentData() or "none")
            pin_txt = txt_pin.text().strip()
            if chosen_mode == "pin" and not pin_txt and not has_private_pin():
                QMessageBox.warning(self, "Passcode Required", "Please enter a Passcode / PIN or choose another unlock method.")
                return
            set_private_lock_settings(
                pin=pin_txt or None,
                clear_pin=(chosen_mode == "none"),
                auto_lock_minutes=int(cmb_timeout.currentData() or 0),
                auth_mode=chosen_mode,
            )
            self.policies_changed.emit()
