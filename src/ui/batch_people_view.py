"""
Virtualized Batch People Tag confirmation view for Essentials Photo Gallery.
- Grouped sections by suggested person with collapsible headers and '[Confirm All]' button
- Top horizontal People Avatar Picker Strip for 1-click filtering
- Resizable 88–220 px face tiles with Outliers, Missing Boxes, and hover Confirm/Reject actions
- Dismissible guidance banner and full-photo context preview popover ('Space' key)
- Keyboard shortcuts: Enter (Confirm), Delete/Backspace (Not this person),
  I (Don't show again), Space (Quick preview), Esc (Back to gallery), Ctrl+A (Select all)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image, ImageOps
from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QRunnable,
    QSettings,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QResizeEvent,
    QKeySequence,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListView,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.utils.paths import is_cloud_only_stat
from src.utils.runtime_helpers import LruCache
from src.core.face_matcher import (
    FaceVectorMatcher,
    deserialize_embedding,
    normalize_vector,
    serialize_embedding,
)
from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.ui.person_header_bar import make_circular_avatar
from src.ui.tag_someone_dialog import TagSomeoneDialog
from src.ui.win32_frame import apply_windows_dark_titlebar

logger = logging.getLogger(__name__)

TILE_WIDTH = 112
TILE_HEIGHT = 118
THUMB_SIZE = 96


def _box_iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    """Return Intersection-over-Union (0..1) for two (x, y, w, h) normalized face boxes."""
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    if aw <= 0.0 or ah <= 0.0 or bw <= 0.0 or bh <= 0.0:
        return 0.0
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = ix * iy
    if inter <= 0.0:
        return 0.0
    union = (aw * ah) + (bw * bh) - inter
    return inter / union if union > 0.0 else 0.0


@dataclass(slots=True)
class FaceCardRecord:
    """Lightweight in-memory record for a single detected/suggested face."""

    face_id: int
    media_id: int
    suggested_person_id: int | None
    suggested_name: str | None
    confidence: float
    rect_x: float
    rect_y: float
    rect_w: float
    rect_h: float
    filename: str
    folder_path: str
    is_confirmed: bool = False
    outlier_reason: str | None = None
    boxless_id: int | None = None
    is_boxless_match: bool = False
    swap_person_id: int | None = None
    swap_person_name: str | None = None
    double_tag_overlap_iou: float = 0.0
    sibling_face_ids: tuple[int, ...] = ()
    sibling_rects: tuple[tuple[float, float, float, float], ...] = ()
    has_embedding: bool = False


class _FaceCardModel(QAbstractListModel):
    """List model holding FaceCardRecord items for a single person's group."""

    def __init__(self, records: list[FaceCardRecord], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._records = records

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._records)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._records)):
            return None
        rec = self._records[index.row()]
        if role == Qt.UserRole:
            return rec
        return None

    def remove_face_ids(self, face_ids: set[int]) -> None:
        """Removes the given face_ids from the model and emits appropriate rowsRemoved signals."""
        i = 0
        while i < len(self._records):
            if self._records[i].face_id in face_ids:
                self.beginRemoveRows(QModelIndex(), i, i)
                self._records.pop(i)
                self.endRemoveRows()
            else:
                i += 1


class _FaceCardDelegate(QStyledItemDelegate):
    """
    Renders a 96x96 polaroid face card tile:
    - 96x96 WebP face crop with subtle rounded border
    - Hover checkmark [✓] (Confirm) and cross [✕] (Not this person) buttons
    - Match confidence badge (e.g. 94%)
    - Blue Aero accent border on selection
    """

    confirm_clicked = Signal(int, int)  # (face_id, person_id)
    reject_clicked = Signal(int, int)   # (face_id, person_id)
    switch_clicked = Signal(int, int, str)  # (face_id, target_person_id, target_person_name)
    missing_thumb_requested = Signal(object)  # FaceCardRecord

    def __init__(
        self,
        thumb_repo: ThumbnailRepository,
        pixmap_cache: LruCache,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.thumb_repo = thumb_repo
        self.pixmap_cache = pixmap_cache
        self.hovered_row: int = -1
        self.hover_btn: str | None = None  # "confirm" or "reject"
        self.dark_mode: bool = False
        self._backfill_requested_ids: set[int] = set()
        self.tile_width: int = TILE_WIDTH
        self.tile_height: int = TILE_HEIGHT
        self.thumb_size: int = THUMB_SIZE

    def set_card_size(self, tile_width: int, tile_height: int, thumb_size: int) -> None:
        self.tile_width = int(tile_width)
        self.tile_height = int(tile_height)
        self.thumb_size = int(thumb_size)

    def sizeHint(self, option, index) -> QSize:
        return QSize(self.tile_width, self.tile_height)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        rec: FaceCardRecord | None = index.data(Qt.UserRole)
        if rec is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        rect = option.rect
        is_selected = bool(option.state & QStyle.State_Selected) if hasattr(option, "state") else False
        is_hovered = (index.row() == self.hovered_row)

        card_rect = rect.adjusted(4, 4, -4, -4)
        is_conf = getattr(rec, "is_confirmed", False)

        is_outlier = bool(getattr(rec, "outlier_reason", None))
        is_boxless = bool(getattr(rec, "is_boxless_match", False))

        # 1. Background card fill & border (Distinct attention border for outliers, blue for boxless, green for confirmed)
        is_dark = bool(getattr(self, "dark_mode", False))
        if is_dark:
            if is_outlier:
                bg_color = QColor("#3B1E22") if is_selected else (QColor("#332B19") if is_hovered else QColor("#1E232B"))
                border_color = QColor("#EF4444") if is_selected else (QColor("#F59E0B") if is_hovered else QColor("#B91C1C"))
            elif is_boxless:
                bg_color = QColor("#162C46") if is_selected else (QColor("#1B2A3E") if is_hovered else QColor("#1E232B"))
                border_color = QColor("#38BDF8") if is_selected else (QColor("#0284C7") if is_hovered else QColor("#1E3A5F"))
            elif is_conf:
                bg_color = QColor("#143324") if is_selected else (QColor("#182B22") if is_hovered else QColor("#1A2621"))
                border_color = QColor("#4ADE80") if is_selected else (QColor("#22C55E") if is_hovered else QColor("#166534"))
            else:
                bg_color = QColor("#1D3557") if is_selected else (QColor("#252B36") if is_hovered else QColor("#1C212A"))
                border_color = QColor("#60A5FA") if is_selected else (QColor("#3B82F6") if is_hovered else QColor("#2D3442"))
        else:
            if is_outlier:
                bg_color = QColor("#FEF2F2") if is_selected else (QColor("#FFFBEB") if is_hovered else QColor("#FFFFFF"))
                border_color = QColor("#DC2626") if is_selected else (QColor("#F59E0B") if is_hovered else QColor("#FCA5A5"))
            elif is_boxless:
                bg_color = QColor("#F0F9FF") if is_selected else (QColor("#E0F2FE") if is_hovered else QColor("#FFFFFF"))
                border_color = QColor("#0284C7") if is_selected else (QColor("#38BDF8") if is_hovered else QColor("#BAE6FD"))
            elif is_conf:
                bg_color = QColor("#DDF3E4") if is_selected else (QColor("#EAF7EE") if is_hovered else QColor("#F3FAF5"))
                border_color = QColor("#2E7D32") if is_selected else (QColor("#4CAF50") if is_hovered else QColor("#81C784"))
            else:
                bg_color = QColor("#E5F1FB") if is_selected else (QColor("#F0F8FF") if is_hovered else QColor("#FFFFFF"))
                border_color = QColor("#70C0E7") if is_selected else (QColor("#B8D6FB") if is_hovered else QColor("#D9D9D9"))

        path = QPainterPath()
        path.addRoundedRect(QRectF(card_rect), 4.0, 4.0)
        painter.fillPath(path, QBrush(bg_color))
        painter.setPen(QPen(border_color, 1.8 if (is_selected or is_outlier or is_conf) else 1.0))
        painter.drawPath(path)

        # 2. Draw Face Thumbnail
        ts = self.thumb_size
        thumb_x = card_rect.x() + (card_rect.width() - ts) // 2
        thumb_y = card_rect.y() + 4
        thumb_rect = QRect(thumb_x, thumb_y, ts, ts)

        pix = self.pixmap_cache.get(rec.face_id)
        if pix is None:
            blob = self.thumb_repo.get_face_thumbnail(rec.face_id)
            if blob:
                qimg = QImage.fromData(blob, "WEBP")
                if not qimg.isNull():
                    pix = QPixmap.fromImage(qimg)
                    self.pixmap_cache.put(rec.face_id, pix)
                else:
                    pix = QPixmap()
            else:
                pix = QPixmap()
            if pix.isNull():
                if rec.rect_w > 0.005 and rec.rect_h > 0.005 and rec.face_id not in self._backfill_requested_ids:
                    self._backfill_requested_ids.add(rec.face_id)
                    self.missing_thumb_requested.emit(rec)
                elif rec.rect_w <= 0.005 or rec.rect_h <= 0.005:
                    self.pixmap_cache.put(rec.face_id, pix)

        if pix and not pix.isNull():
            # Clip avatar to rounded rect
            avatar_path = QPainterPath()
            avatar_path.addRoundedRect(QRectF(thumb_rect), 3.0, 3.0)
            painter.save()
            painter.setClipPath(avatar_path)
            painter.drawPixmap(thumb_rect, pix)
            painter.restore()
        else:
            # Fallback neutral face silhouette
            painter.fillRect(thumb_rect, QColor("#252B36") if is_dark else QColor("#EAEAEA"))
            painter.setPen(QColor("#94A3B8") if is_dark else QColor("#888888"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(thumb_rect, Qt.AlignCenter, "Face")

        # 3. Status Badge: "✓ Tagged" (green) vs "? Suggestion" / "? 94%" (amber) / Outlier / Boxless
        badge_font = QFont("Segoe UI", 7, QFont.Bold)
        painter.setFont(badge_font)
        if is_outlier:
            full_reason = str(rec.outlier_reason)
            if "Looks like" in full_reason:
                # e.g. "Looks like Dolores Corsi (72%)" -> "⇄ Dolores?"
                inner = full_reason.replace("Looks like", "").strip()
                tname = inner.split("(")[0].strip()
                t_first = tname.split()[0] if tname else "someone"
                pct_str = ""
                if "(" in inner and ")" in inner:
                    pct_str = inner[inner.find("("):inner.find(")")+1]
                badge_text = f"⇄ {t_first}? {pct_str}".strip()
                badge_bg = QColor("#DC2626")
            elif "No face" in full_reason:
                badge_text = "No Face"
                badge_bg = QColor("#B91C1C")
            elif "Double" in full_reason:
                pct_ov = int(round(getattr(rec, "double_tag_overlap_iou", 0.0) * 100))
                badge_text = f"Dup ({pct_ov}%)" if pct_ov >= 70 else "Double-tagged"
                badge_bg = QColor("#9333EA")
            else:
                pct = int(round(rec.confidence * 100)) if rec.confidence else 0
                badge_text = f"Low match ({pct}%)" if pct > 0 else "Low match"
                badge_bg = QColor("#D97706")

            fm = painter.fontMetrics()
            elided = fm.elidedText(badge_text, Qt.TextElideMode.ElideRight, self.thumb_size - 8)
            bw = min(self.thumb_size - 6, fm.horizontalAdvance(elided) + 8)
            bh = 15
            badge_rect = QRect(thumb_x + 3, thumb_y + 3, bw, bh)
            badge_path = QPainterPath()
            badge_path.addRoundedRect(QRectF(badge_rect), 3.0, 3.0)
            painter.fillPath(badge_path, QBrush(badge_bg))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignCenter, elided)
        elif is_boxless:
            badge_text = "🔗 Missing Box"
            badge_bg = QColor("#0284C7")
            bw = 68
            bh = 15
            badge_rect = QRect(thumb_x + 3, thumb_y + 3, bw, bh)
            badge_path = QPainterPath()
            badge_path.addRoundedRect(QRectF(badge_rect), 3.0, 3.0)
            painter.fillPath(badge_path, QBrush(badge_bg))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignCenter, badge_text)
        elif is_conf:
            badge_text = "✓ Tagged"
            badge_bg = QColor("#2E7D32")
            bw = 50
            bh = 15
            badge_rect = QRect(thumb_x + 3, thumb_y + 3, bw, bh)
            badge_path = QPainterPath()
            badge_path.addRoundedRect(QRectF(badge_rect), 3.0, 3.0)
            painter.fillPath(badge_path, QBrush(badge_bg))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignCenter, badge_text)
        else:
            pct_val = int(round(rec.confidence * 100)) if rec.confidence > 0.05 else None
            badge_text = f"? {pct_val}%" if pct_val is not None else "? Suggestion"
            badge_bg = QColor("#D97706") if pct_val is not None else QColor("#0284C7")
            bw = 44 if pct_val is not None else 64
            bh = 15
            badge_rect = QRect(thumb_x + 3, thumb_y + 3, bw, bh)
            badge_path = QPainterPath()
            badge_path.addRoundedRect(QRectF(badge_rect), 3.0, 3.0)
            painter.fillPath(badge_path, QBrush(badge_bg))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # 4. Hover Action Overlay Buttons: [⇄] (Switch if swap outlier), [✓] (Confirm/Keep), and [✕] (Reject/Remove)
        show_action_buttons = (not getattr(rec, "is_confirmed", False)) or bool(getattr(rec, "outlier_reason", None)) or bool(getattr(rec, "is_boxless_match", False))
        if (is_hovered or is_selected) and show_action_buttons:
            outlier_reason = getattr(rec, "outlier_reason", None) or ""
            has_swap = bool(getattr(rec, "swap_person_name", None)) or ("Looks like" in outlier_reason)
            if has_swap:
                # Switch person button (top right - 58px)
                s_rect = QRect(thumb_x + self.thumb_size - 58, thumb_y + 3, 16, 16)
                s_hover = (is_hovered and self.hover_btn == "switch")
                s_draw = s_rect.adjusted(-1, -1, 1, 1) if s_hover else s_rect
                s_bg = QColor("#0284C7") if s_hover else QColor(0, 0, 0, 160)
                painter.setBrush(QBrush(s_bg))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.5) if s_hover else Qt.NoPen)
                painter.drawEllipse(s_draw)
                painter.setPen(QColor("#FFFFFF"))
                painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
                painter.drawText(s_draw, Qt.AlignCenter, "⇄")

            # Checkmark button (top right - 38px)
            c_rect = QRect(thumb_x + self.thumb_size - 38, thumb_y + 3, 16, 16)
            c_hover = (is_hovered and self.hover_btn == "confirm")
            c_draw = c_rect.adjusted(-1, -1, 1, 1) if c_hover else c_rect
            c_bg = QColor("#16A34A") if c_hover else QColor(0, 0, 0, 150)
            painter.setBrush(QBrush(c_bg))
            painter.setPen(QPen(QColor("#FFFFFF"), 1.5) if c_hover else Qt.NoPen)
            painter.drawEllipse(c_draw)
            painter.setPen(QPen(QColor("#FFFFFF"), 2.0 if c_hover else 1.8))
            # Draw checkmark
            cx = c_rect.x()
            cy = c_rect.y()
            painter.drawLine(cx + 4, cy + 8, cx + 7, cy + 12)
            painter.drawLine(cx + 7, cy + 12, cx + 12, cy + 5)

            # Reject cross button (top right - 18px)
            r_rect = QRect(thumb_x + self.thumb_size - 18, thumb_y + 3, 16, 16)
            r_hover = (is_hovered and self.hover_btn == "reject")
            r_draw = r_rect.adjusted(-1, -1, 1, 1) if r_hover else r_rect
            r_bg = QColor("#DC2626") if r_hover else QColor(0, 0, 0, 150)
            painter.setBrush(QBrush(r_bg))
            painter.setPen(QPen(QColor("#FFFFFF"), 1.5) if r_hover else Qt.NoPen)
            painter.drawEllipse(r_draw)
            painter.setPen(QPen(QColor("#FFFFFF"), 2.0 if r_hover else 1.8))
            # Draw cross
            rx = r_rect.x()
            ry = r_rect.y()
            painter.drawLine(rx + 5, ry + 5, rx + 11, ry + 11)
            painter.drawLine(rx + 11, ry + 5, rx + 5, ry + 11)

        painter.restore()

    def editorEvent(self, event: QEvent, model: QAbstractListModel, option, index: QModelIndex) -> bool:
        if not index.isValid():
            return False

        rec: FaceCardRecord | None = index.data(Qt.UserRole)
        if rec is None:
            return False

        show_action_buttons = (
            (not getattr(rec, "is_confirmed", False))
            or bool(getattr(rec, "outlier_reason", None))
            or bool(getattr(rec, "is_boxless_match", False))
        )
        if not show_action_buttons:
            if event.type() == QEvent.MouseMove:
                new_row = index.row()
                changed = (new_row != self.hovered_row or self.hover_btn is not None)
                self.hovered_row = new_row
                self.hover_btn = None
                w = getattr(option, "widget", None)
                if w is not None:
                    vp = w.viewport() if hasattr(w, "viewport") else w
                    if vp is not None:
                        vp.unsetCursor()
                        if vp.toolTip():
                            vp.setToolTip("")
                        if changed:
                            vp.update()
            return False

        outlier_reason = getattr(rec, "outlier_reason", None) or ""
        has_swap = bool(getattr(rec, "swap_person_name", None)) or ("Looks like" in outlier_reason)
        thumb_x = option.rect.x() + 4 + (option.rect.width() - 8 - self.thumb_size) // 2
        thumb_y = option.rect.y() + 8
        s_rect = QRect(thumb_x + self.thumb_size - 58, thumb_y + 3, 16, 16) if has_swap else QRect()
        c_rect = QRect(thumb_x + self.thumb_size - 38, thumb_y + 3, 16, 16)
        r_rect = QRect(thumb_x + self.thumb_size - 18, thumb_y + 3, 16, 16)

        if event.type() == QEvent.MouseMove:
            pos = event.pos()
            new_row = index.row()
            if has_swap and s_rect.adjusted(-2, -2, 2, 2).contains(pos):
                new_btn = "switch"
            elif c_rect.adjusted(-2, -2, 2, 2).contains(pos):
                new_btn = "confirm"
            elif r_rect.adjusted(-2, -2, 2, 2).contains(pos):
                new_btn = "reject"
            else:
                new_btn = None

            changed = (new_row != self.hovered_row or new_btn != self.hover_btn)
            self.hovered_row = new_row
            self.hover_btn = new_btn
            w = getattr(option, "widget", None)
            if w is not None:
                vp = w.viewport() if hasattr(w, "viewport") else w
                if vp is not None:
                    if new_btn is not None:
                        vp.setCursor(Qt.CursorShape.PointingHandCursor)
                        tip = (
                            "Confirm person"
                            if new_btn == "confirm"
                            else ("Dismiss suggestion" if new_btn == "reject" else "Switch to suggested person")
                        )
                        if vp.toolTip() != tip:
                            vp.setToolTip(tip)
                    else:
                        vp.unsetCursor()
                        if vp.toolTip():
                            vp.setToolTip("")
                    if changed:
                        vp.update()
            return False

        elif event.type() == QEvent.MouseButtonRelease:
            pos = event.pos()
            pid = rec.suggested_person_id or 0
            if has_swap and s_rect.contains(pos):
                t_pid = getattr(rec, "swap_person_id", None) or 0
                t_name = getattr(rec, "swap_person_name", None) or ""
                if not t_name and "Looks like" in outlier_reason:
                    inner = outlier_reason.replace("Looks like", "").strip()
                    t_name = inner.split("(")[0].strip()
                self.switch_clicked.emit(rec.face_id, t_pid, t_name)
                return True
            elif c_rect.contains(pos):
                self.confirm_clicked.emit(rec.face_id, pid)
                return True
            elif r_rect.contains(pos):
                self.reject_clicked.emit(rec.face_id, pid)
                return True

        return False


class _FaceQuickPreviewDialog(QDialog):
    """
    Instant non-modal full-photo quick-preview popover centered on the face box
    (Space key trigger).
    """

    def __init__(
        self,
        record: FaceCardRecord,
        parent: QWidget | None = None,
        *,
        records: list[FaceCardRecord] | None = None,
        current_index: int = 0,
    ) -> None:
        super().__init__(parent)
        self._records: list[FaceCardRecord] = list(records) if records else [record]
        self._index: int = max(0, min(int(current_index), len(self._records) - 1))
        active_rec = self._records[self._index]
        self.setWindowTitle(f"Context Preview — {active_rec.filename}")
        self.resize(800, 640)
        self.setStyleSheet("background-color: #1E1E1E; color: #FFFFFF;")
        apply_windows_dark_titlebar(self, True)
        self._highlighted_pixmap: QPixmap | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Header info
        h_info = QHBoxLayout()
        self.lbl_info = QLabel(self._format_info_text(active_rec), self)
        self.lbl_info.setStyleSheet("font-size: 13px; color: #E0E0E0;")
        h_info.addWidget(self.lbl_info)
        h_info.addStretch(1)

        btn_close = QPushButton("✕ Close", self)
        btn_close.setFixedWidth(75)
        btn_close.setStyleSheet("background-color: #333333; color: white; border: 1px solid #555555; padding: 4px;")
        btn_close.clicked.connect(self.accept)
        h_info.addWidget(btn_close)
        layout.addLayout(h_info)

        # Image canvas
        self.lbl_image = QLabel(self)
        self.lbl_image.setAlignment(Qt.AlignCenter)
        self.lbl_image.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.lbl_image, 1)

        self._load_and_highlight(active_rec)

    def _format_info_text(self, record: FaceCardRecord) -> str:
        person_str = f"Suggested: {record.suggested_name}" if record.suggested_name else "Unnamed face"
        conf_str = f"({int(round(record.confidence * 100))}% match)" if record.confidence > 0 else ""
        pos_str = f" [{self._index + 1}/{len(self._records)}]" if len(self._records) > 1 else ""
        return f"<b>{record.filename}</b> — {person_str} {conf_str}{pos_str}"

    def _show_at_index(self, index: int) -> None:
        if not self._records:
            return
        self._index = index % len(self._records)
        rec = self._records[self._index]
        self.setWindowTitle(f"Context Preview — {rec.filename}")
        if hasattr(self, "lbl_info"):
            self.lbl_info.setText(self._format_info_text(rec))
        self._load_and_highlight(rec)

    def _load_and_highlight(self, record: FaceCardRecord) -> None:
        fpath = Path(record.folder_path) / record.filename
        if not fpath.exists():
            self._highlighted_pixmap = None
            self.lbl_image.setPixmap(QPixmap())
            self.lbl_image.setText("Image not found on disk.")
            return

        try:
            if is_cloud_only_stat(os.stat(fpath)):
                self._highlighted_pixmap = None
                self.lbl_image.setPixmap(QPixmap())
                self.lbl_image.setText(
                    "Online-only file (stored in OneDrive — open in Explorer to download)."
                )
                return
        except OSError:
            pass

        try:
            with Image.open(fpath) as pil_img:
                pil_img = ImageOps.exif_transpose(pil_img)
                rgb = pil_img.convert("RGB")
                w, h = rgb.size
                qimg = QImage(rgb.tobytes(), w, h, w * 3, QImage.Format_RGB888).copy()
                base_pix = QPixmap.fromImage(qimg)

            # Draw highlight rectangle over face
            highlighted = QPixmap(base_pix.size())
            highlighted.fill(Qt.transparent)
            painter = QPainter(highlighted)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.drawPixmap(0, 0, base_pix)

            fx = int(round(record.rect_x * w))
            fy = int(round(record.rect_y * h))
            fw = int(round(record.rect_w * w))
            fh = int(round(record.rect_h * h))
            face_box = QRect(fx, fy, fw, fh)

            # Gold / cyan glowing rectangle
            pen = QPen(QColor("#00E5FF"), max(2, int(w / 350.0)))
            painter.setPen(pen)
            painter.setBrush(QBrush(QColor(0, 229, 255, 30)))
            painter.drawRoundedRect(face_box, 4, 4)

            # Draw any sibling duplicate box(es) for the same person on this photo in purple
            sib_pen = QPen(QColor("#A855F7"), max(2, int(w / 350.0)), Qt.PenStyle.DashLine)
            badge_font_sib = QFont("Segoe UI", max(9, int(w / 85.0)), QFont.Bold)
            for srx, sry, srw, srh in getattr(record, "sibling_rects", ()) or ():
                if srw <= 0.0 or srh <= 0.0:
                    continue
                sbox = QRect(int(round(srx * w)), int(round(sry * h)), int(round(srw * w)), int(round(srh * h)))
                painter.setPen(sib_pen)
                painter.setBrush(QBrush(QColor(168, 85, 247, 26)))
                painter.drawRoundedRect(sbox, 4, 4)
                painter.setFont(badge_font_sib)
                sfm = painter.fontMetrics()
                slbl = "Other duplicate"
                srect = QRect(sbox.x(), max(0, sbox.y() - sfm.height() - 4), sfm.horizontalAdvance(slbl) + 10, sfm.height() + 4)
                painter.fillRect(srect, QColor(147, 51, 234, 210))
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(srect, Qt.AlignCenter, slbl)

            # Name badge
            tag_text = record.suggested_name or "Face"
            badge_font = QFont("Segoe UI", max(10, int(w / 70.0)), QFont.Bold)
            painter.setFont(badge_font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(tag_text) + 12
            th = fm.height() + 6
            t_rect = QRect(fx, max(0, fy - th - 4), tw, th)
            painter.fillRect(t_rect, QColor(0, 0, 0, 180))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(t_rect, Qt.AlignCenter, tag_text)
            painter.end()

            self._highlighted_pixmap = highlighted
            self._update_scaled_pixmap()
        except Exception as exc:
            self._highlighted_pixmap = None
            self.lbl_image.setText(f"Error loading preview: {exc}")

    def _update_scaled_pixmap(self) -> None:
        if self._highlighted_pixmap is None or self._highlighted_pixmap.isNull():
            return
        target_sz = self.lbl_image.size()
        if target_sz.width() <= 10 or target_sz.height() <= 10:
            target_sz = QSize(760, 560)
        scaled = self._highlighted_pixmap.scaled(
            target_sz, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.lbl_image.setPixmap(scaled)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scaled_pixmap()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key_Space, Qt.Key_Escape):
            self.accept()
        elif key == Qt.Key_Left and len(self._records) > 1:
            self._show_at_index(self._index - 1)
            event.accept()
        elif key == Qt.Key_Right and len(self._records) > 1:
            self._show_at_index(self._index + 1)
            event.accept()
        else:
            super().keyPressEvent(event)


_FaceContextPreviewDialog = _FaceQuickPreviewDialog


class _AutoHeightListView(QListView):
    """
    QListView that dynamically adjusts its height to fit all wrapped rows of face cards.
    Eliminates internal vertical clipping so all rows wrap naturally inside outer QScrollArea.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        m = self.model()
        count = m.rowCount() if m is not None else 0
        if count == 0:
            return QSize(0, 0)
        vw = self.viewport().width()
        if vw <= 50:
            vw = self.width()
        if vw <= 50:
            vw = 1000
        gs = self.gridSize()
        tw = gs.width() if gs.width() > 0 else TILE_WIDTH
        th = gs.height() if gs.height() > 0 else TILE_HEIGHT
        cols = max(1, vw // tw)
        rows = (count + cols - 1) // cols
        return QSize(vw, rows * th + 12)

    def update_height(self) -> None:
        sh = self.sizeHint()
        if self.height() != sh.height():
            self.setFixedHeight(sh.height())
            self.updateGeometry()

    def update(self, *args) -> None:
        if args:
            super().update(*args)
        elif self.viewport():
            self.viewport().update()
        else:
            QWidget.update(self)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.update_height()

    def leaveEvent(self, event: QEvent) -> None:
        delegate = self.itemDelegate()
        if delegate is not None and hasattr(delegate, "hovered_row"):
            if delegate.hovered_row != -1 or delegate.hover_btn is not None:
                delegate.hovered_row = -1
                delegate.hover_btn = None
                self.viewport().unsetCursor()
                self.viewport().setToolTip("")
                self.viewport().update()
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            p = self.parent()
            while p is not None:
                if hasattr(p, "back_to_gallery_requested"):
                    p.back_to_gallery_requested.emit()
                    event.accept()
                    return
                p = p.parent()
        super().keyPressEvent(event)


class _PersonGroupSectionWidget(QWidget):
    """
    Collapsible group section representing suggestions for a single person.
    Contains header chevron, counts, [Confirm All (N)] button or inline naming box, and child QListView.
    """

    confirm_all_requested = Signal(int, list)  # (person_id, list[int] face_ids)
    confirm_faces_requested = Signal(int, list)  # (person_id, list[int] face_ids)
    reject_faces_requested = Signal(int, list)   # (person_id, list[int] face_ids)
    not_a_face_requested = Signal(list)          # (list[int] face_ids)
    ignore_faces_requested = Signal(list)        # (list[int] face_ids)
    tag_as_requested = Signal(list)              # (list[int] face_ids)
    name_cluster_requested = Signal(str, list)   # (person_name, list[int] face_ids)
    open_media_requested = Signal(int)           # (media_id)
    preview_requested = Signal(object)           # (FaceCardRecord)
    rename_merge_requested = Signal(int, str)    # (person_id, person_name)
    view_person_photos_requested = Signal(int)   # (person_id)

    def __init__(
        self,
        person_id: int | None,
        person_name: str,
        confirmed_count: int,
        records: list[FaceCardRecord],
        thumb_repo: ThumbnailRepository,
        pixmap_cache: LruCache,
        parent: QWidget | None = None,
        owner_view: BatchPeopleView | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner_view_ref: BatchPeopleView | None = owner_view
        self.person_id = person_id
        self.person_name = person_name
        self.confirmed_count = confirmed_count
        self.thumb_repo = thumb_repo
        self.pixmap_cache = pixmap_cache
        self.is_collapsed: bool = False
        self._is_dark: bool = False
        self._theme_name: str | None = None
        self.is_unknown_cluster: bool = bool(not person_id and str(person_name).startswith("Unknown Person"))
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        self._build_ui(records)

    def _owner_view(self) -> BatchPeopleView | None:
        """Resolve the owning BatchPeopleView regardless of scroll_content parenting."""
        if self._owner_view_ref is not None:
            return self._owner_view_ref
        p = self.parent()
        while p is not None:
            if isinstance(p, BatchPeopleView):
                self._owner_view_ref = p
                return p
            p = p.parent() if hasattr(p, "parent") else None
        return None

    def _build_ui(self, records: list[FaceCardRecord]) -> None:
        v_layout = QVBoxLayout(self)
        v_layout.setContentsMargins(0, 4, 0, 8)
        v_layout.setSpacing(4)

        # Header Frame
        self.header_frame = QFrame(self)
        self.header_frame.setObjectName("PersonHeaderFrame")
        self.header_frame.setStyleSheet(
            "QFrame#PersonHeaderFrame { background-color: #F4F7FB; border: 1px solid #D0DBE5; border-radius: 4px; padding: 2px; }"
        )
        h_layout = QHBoxLayout(self.header_frame)
        h_layout.setContentsMargins(8, 4, 8, 4)
        h_layout.setSpacing(8)

        from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
        self.btn_toggle = QToolButton(self.header_frame)
        self.btn_toggle.setIcon(make_chevron_icon(expanded=not self.is_collapsed, color=tok.text_secondary, size=12))
        self.btn_toggle.setIconSize(QSize(12, 12))
        self.btn_toggle.setFixedSize(20, 20)
        self.btn_toggle.setStyleSheet("border: none; background: transparent; padding: 0;")
        self.btn_toggle.clicked.connect(self._toggle_collapse)
        h_layout.addWidget(self.btn_toggle)

        cnt = len(records)
        if self.person_id is not None:
            # Interactive clickable name linking to rename/merge with suggestions
            self.lbl_name = QLabel(self.person_name, self.header_frame)
            self.lbl_name.setCursor(Qt.CursorShape.PointingHandCursor)
            self.lbl_name.setToolTip(
                f"Click to rename or merge '{self.person_name}'. Right-click to view photos or rename/merge."
            )
            self.lbl_name.setStyleSheet(
                "QLabel { font-weight: bold; font-size: 13px; color: #005A9E; background: transparent; border: none; padding: 1px 4px; border-radius: 3px; }"
                "QLabel:hover { background-color: #E2E8F0; text-decoration: underline; }"
            )
            self.lbl_name.installEventFilter(self)
            self.lbl_name.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.lbl_name.customContextMenuRequested.connect(self._show_name_context_menu)
            h_layout.addWidget(self.lbl_name)

            self.lbl_counts = QLabel("", self.header_frame)
            self.lbl_counts.setStyleSheet("font-size: 11px; color: #55687C; background: transparent; border: none;")
            h_layout.addWidget(self.lbl_counts)
            self.lbl_title = self.lbl_counts
        elif self.is_unknown_cluster:
            title_text = f"{self.person_name} ({cnt} face{'s' if cnt != 1 else ''})"
            self.lbl_title = QLabel(title_text, self.header_frame)
            self.lbl_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #1E395B;")
            h_layout.addWidget(self.lbl_title)
        else:
            title_text = f"{self.person_name} ({cnt} face{'s' if cnt != 1 else ''})"
            self.lbl_title = QLabel(title_text, self.header_frame)
            self.lbl_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #1E395B;")
            h_layout.addWidget(self.lbl_title)
        h_layout.addStretch(1)

        if self.person_id is not None:
            self.btn_confirm_selected = QPushButton("✓ Confirm Selected (0)", self.header_frame)
            self.btn_confirm_selected.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_confirm_selected.setVisible(False)
            self.btn_confirm_selected.clicked.connect(self._on_confirm_selected_clicked)
            h_layout.addWidget(self.btn_confirm_selected)

            self.btn_reject_selected = QPushButton("✕ Not This Person (0)", self.header_frame)
            self.btn_reject_selected.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_reject_selected.setVisible(False)
            self.btn_reject_selected.clicked.connect(self._on_reject_selected_clicked)
            h_layout.addWidget(self.btn_reject_selected)

            self.btn_confirm_all = QPushButton("✓ Confirm All", self.header_frame)
            self.btn_confirm_all.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_confirm_all.clicked.connect(self._on_confirm_all_clicked)
            h_layout.addWidget(self.btn_confirm_all)
            self._apply_header_action_button_styles(0)
            self.txt_name = None
            self.btn_save_name = None
        elif self.is_unknown_cluster:
            self.btn_confirm_selected = None
            self.btn_reject_selected = None
            self.btn_confirm_all = None
            self.txt_name = QLineEdit(self.header_frame)
            self.txt_name.setPlaceholderText("Name this person...")
            self.txt_name.setFixedWidth(160)
            self.txt_name.setStyleSheet(
                "QLineEdit { background-color: #FFFFFF; border: 1px solid #B0C4DE; border-radius: 3px; padding: 3px 6px; font-size: 11px; }"
                "QLineEdit:focus { border: 1px solid #2B579A; }"
            )
            self.btn_save_name = QPushButton("Save", self.header_frame)
            self.btn_save_name.setStyleSheet(
                "QPushButton { background-color: #2E8B57; color: white; font-weight: bold; padding: 3px 10px; border-radius: 3px; border: 1px solid #236B42; font-size: 11px; }"
                "QPushButton:hover { background-color: #3CB371; }"
            )
            self.txt_name.returnPressed.connect(self._on_save_name_clicked)
            self.btn_save_name.clicked.connect(self._on_save_name_clicked)
            self._install_people_completer()
            h_layout.addWidget(self.txt_name)
            h_layout.addWidget(self.btn_save_name)
        else:
            self.btn_confirm_selected = None
            self.btn_reject_selected = None
            self.btn_confirm_all = None
            self.txt_name = None
            self.btn_save_name = None

        v_layout.addWidget(self.header_frame)

        # Child List View
        self.model = _FaceCardModel(records, self)
        self.delegate = _FaceCardDelegate(self.thumb_repo, self.pixmap_cache, self)
        self.delegate.confirm_clicked.connect(self._on_delegate_confirm)
        self.delegate.reject_clicked.connect(self._on_delegate_reject)
        self.delegate.switch_clicked.connect(self._on_delegate_switch)

        self.list_view = _AutoHeightListView(self)
        self.list_view.setMouseTracking(True)
        self.list_view.viewport().setMouseTracking(True)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.setViewMode(QListView.IconMode)
        self.list_view.setFlow(QListView.LeftToRight)
        self.list_view.setWrapping(True)
        self.list_view.setResizeMode(QListView.Adjust)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setGridSize(QSize(TILE_WIDTH, TILE_HEIGHT))
        self.list_view.setSelectionMode(QListView.ExtendedSelection)
        self.list_view.setStyleSheet("QListView { border: none; background: transparent; }")
        self.list_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._show_context_menu)
        self.list_view.doubleClicked.connect(self._on_double_clicked)

        self.list_view.selectionModel().selectionChanged.connect(self._on_selection_changed_update_header)
        self.model.modelReset.connect(self.list_view.update_height)
        self.model.rowsInserted.connect(self._on_model_rows_changed)
        self.model.rowsRemoved.connect(self._on_model_rows_changed)
        self.list_view.update_height()
        v_layout.addWidget(self.list_view)
        self._update_header_text()

    def eventFilter(self, obj: QObject, ev: Any) -> bool:
        if (
            obj is getattr(self, "lbl_name", None)
            and ev.type() == QEvent.Type.MouseButtonPress
            and ev.button() == Qt.MouseButton.LeftButton
            and self.person_id is not None
        ):
            self.rename_merge_requested.emit(self.person_id, self.person_name)
            return True
        return super().eventFilter(obj, ev)

    def _on_selection_changed_update_header(self, *_args: Any) -> None:
        self._update_header_text()

    def _on_model_rows_changed(self, *_args: Any) -> None:
        self.list_view.update_height()

    def cleanup(self) -> None:
        """Deterministically disconnect signals and release model/delegate references on GUI thread."""
        for obj, sig_name in (
            (getattr(self, "delegate", None), "confirm_clicked"),
            (getattr(self, "delegate", None), "reject_clicked"),
            (getattr(self, "delegate", None), "switch_clicked"),
            (getattr(self, "delegate", None), "missing_thumb_requested"),
            (getattr(self, "list_view", None), "customContextMenuRequested"),
            (getattr(self, "list_view", None), "doubleClicked"),
            (getattr(self, "model", None), "modelReset"),
            (getattr(self, "model", None), "rowsInserted"),
            (getattr(self, "model", None), "rowsRemoved"),
            (getattr(self, "btn_confirm_selected", None), "clicked"),
            (getattr(self, "btn_reject_selected", None), "clicked"),
            (getattr(self, "btn_confirm_all", None), "clicked"),
            (getattr(self, "btn_toggle", None), "clicked"),
        ):
            if obj is not None:
                try:
                    getattr(obj, sig_name).disconnect()
                except (RuntimeError, TypeError):
                    pass
        if getattr(self, "list_view", None) is not None:
            try:
                sel_m = self.list_view.selectionModel()
                if sel_m is not None:
                    sel_m.selectionChanged.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.list_view.setModel(None)
            self.list_view.setItemDelegate(None)
        if getattr(self, "lbl_name", None) is not None:
            try:
                self.lbl_name.removeEventFilter(self)
                self.lbl_name.customContextMenuRequested.disconnect()
            except (RuntimeError, TypeError):
                pass
        self.thumb_repo = None  # type: ignore[assignment]
        self.pixmap_cache = None  # type: ignore[assignment]
        self.hide()
        self.setParent(None)
        self.deleteLater()

    def set_card_size(self, tile_width: int, tile_height: int, thumb_size: int) -> None:
        self.delegate.set_card_size(tile_width, tile_height, thumb_size)
        self.list_view.setGridSize(QSize(tile_width, tile_height))
        self.list_view.setIconSize(QSize(thumb_size, thumb_size))
        self.list_view.update_height()
        if self.list_view.viewport():
            self.list_view.viewport().update()

    def _update_header_text(self) -> None:
        records = self.model._records
        outliers = [r for r in records if getattr(r, "outlier_reason", None)]
        boxless = [r for r in records if getattr(r, "is_boxless_match", False)]
        unconf = [r for r in records if not getattr(r, "is_confirmed", False) and not getattr(r, "outlier_reason", None) and not getattr(r, "is_boxless_match", False)]

        sel_cnt = len(self.list_view.selectionModel().selectedIndexes())
        sel_text = f", {sel_cnt} selected" if sel_cnt > 0 else ""

        if self.person_id is not None:
            if outliers:
                o_cnt = len(outliers)
                title_name = self.person_name
                confirmed_info = f", {self.confirmed_count} confirmed" if self.confirmed_count > 0 else ""
                counts_text = f"({o_cnt} flagged for review{sel_text}{confirmed_info})"
                short_p = self.person_name if len(self.person_name) <= 14 else (self.person_name[:12] + "…")
                btn_text = f"✓ Keep All as {short_p} ({o_cnt})"
                btn_enabled = o_cnt > 0
            elif boxless:
                b_cnt = len(boxless)
                title_name = self.person_name
                confirmed_info = f", {self.confirmed_count} confirmed" if self.confirmed_count > 0 else ""
                counts_text = f"({b_cnt} missing box{'' if b_cnt == 1 else 'es'}{sel_text}{confirmed_info})"
                btn_text = f"🔗 Link All ({b_cnt})"
                btn_enabled = b_cnt > 0
            else:
                u_cnt = len(unconf)
                title_name = f"{self.person_name}?" if u_cnt > 0 else self.person_name
                confirmed_info = f", {self.confirmed_count} confirmed" if self.confirmed_count > 0 else ""
                counts_text = f"({u_cnt} suggestion{'s' if u_cnt != 1 else ''}{sel_text}{confirmed_info})" if u_cnt > 0 else f"({self.confirmed_count} confirmed{sel_text})"
                btn_text = f"✓ Confirm All ({u_cnt})"
                btn_enabled = u_cnt > 0

            if hasattr(self, "lbl_name"):
                self.lbl_name.setText(title_name)
            if hasattr(self, "lbl_counts"):
                self.lbl_counts.setText(counts_text)
            elif hasattr(self, "lbl_title"):
                self.lbl_title.setText(f"{self.person_name} {counts_text}")
            if self.btn_confirm_all:
                self.btn_confirm_all.setText(btn_text)
                self.btn_confirm_all.setEnabled(btn_enabled)
            show_sel_btns = sel_cnt > 0 and not outliers and not boxless
            if self.btn_confirm_selected is not None:
                self.btn_confirm_selected.setText(f"✓ Confirm Selected ({sel_cnt})")
                self.btn_confirm_selected.setVisible(show_sel_btns)
            if self.btn_reject_selected is not None:
                self.btn_reject_selected.setText(f"✕ Not This Person ({sel_cnt})")
                self.btn_reject_selected.setVisible(show_sel_btns)
            self._apply_header_action_button_styles(sel_cnt if show_sel_btns else 0)
        elif self.is_unknown_cluster:
            total_cnt = len(self.model._records)
            title_text = f"{self.person_name} ({total_cnt} face{'s' if total_cnt != 1 else ''}{sel_text})"
            if hasattr(self, "lbl_title"):
                self.lbl_title.setText(title_text)
        else:
            total_cnt = len(self.model._records)
            title_text = f"{self.person_name} ({total_cnt} face{'s' if total_cnt != 1 else ''}{sel_text})"
            if hasattr(self, "lbl_title"):
                self.lbl_title.setText(title_text)

    def update_records(
        self,
        records: list[FaceCardRecord],
        *,
        confirmed_count: int | None = None,
        person_name: str | None = None,
    ) -> None:
        """Incrementally updates this section's records and header in-place without rebuilding widgets."""
        if confirmed_count is not None:
            self.confirmed_count = int(confirmed_count)
        if person_name is not None:
            self.person_name = str(person_name)
        self.model.beginResetModel()
        self.model._records = list(records)
        self.model.endResetModel()
        self._update_header_text()
        if not self.is_collapsed:
            self.list_view.update_height()

    def _on_save_name_clicked(self) -> None:
        if not self.txt_name:
            return
        name = self.txt_name.text().strip()
        if not name:
            return
        face_ids = [r.face_id for r in self.model._records]
        if face_ids:
            self.name_cluster_requested.emit(name, face_ids)

    def _toggle_collapse(self) -> None:
        from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

        self.is_collapsed = not self.is_collapsed
        self.list_view.setVisible(not self.is_collapsed)
        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
        self.btn_toggle.setIcon(make_chevron_icon(expanded=not self.is_collapsed, color=tok.text_secondary, size=12))
        if not self.is_collapsed:
            self.list_view.update_height()

    def _apply_header_action_button_styles(self, active_selection_count: int) -> None:
        """Apply ThemeTokens-compliant styles to section header action buttons."""
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
        rad = tok.radius_sm
        if tok.is_dark:
            primary_green_qss = (
                f"QPushButton {{ background-color: #15803D; color: #FFFFFF; font-weight: bold; "
                f"padding: 4px 10px; border-radius: {rad}px; border: 1px solid #22C55E; }}"
                f"QPushButton:hover {{ background-color: #16A34A; }}"
            )
            subtle_danger_qss = (
                f"QPushButton {{ background-color: #3B1A1E; color: #FCA5A5; font-weight: bold; "
                f"padding: 4px 10px; border-radius: {rad}px; border: 1px solid #991B1B; }}"
                f"QPushButton:hover {{ background-color: {tok.danger}; color: #FFFFFF; border-color: #EF4444; }}"
            )
        else:
            primary_green_qss = (
                f"QPushButton {{ background-color: #15803D; color: #FFFFFF; font-weight: bold; "
                f"padding: 4px 10px; border-radius: {rad}px; border: 1px solid #166534; }}"
                f"QPushButton:hover {{ background-color: #16A34A; }}"
            )
            subtle_danger_qss = (
                f"QPushButton {{ background-color: #FEF2F2; color: #B91C1C; font-weight: bold; "
                f"padding: 4px 10px; border-radius: {rad}px; border: 1px solid #FCA5A5; }}"
                f"QPushButton:hover {{ background-color: {tok.danger}; color: #FFFFFF; border-color: {tok.danger_hover}; }}"
            )
        secondary_qss = (
            f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_secondary}; font-weight: 600; "
            f"padding: 4px 10px; border-radius: {rad}px; border: 1px solid {tok.border_subtle}; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; border-color: {tok.border_strong or tok.border_subtle}; }}"
        )

        if getattr(self, "btn_confirm_selected", None) is not None:
            self.btn_confirm_selected.setStyleSheet(primary_green_qss)
        if getattr(self, "btn_reject_selected", None) is not None:
            self.btn_reject_selected.setStyleSheet(subtle_danger_qss)
        if getattr(self, "btn_confirm_all", None) is not None:
            self.btn_confirm_all.setStyleSheet(secondary_qss if active_selection_count > 0 else primary_green_qss)

    def _on_confirm_selected_clicked(self) -> None:
        face_ids = [r.face_id for r in self.get_selected_records()]
        if face_ids and self.person_id is not None:
            self.confirm_faces_requested.emit(self.person_id, face_ids)

    def _on_reject_selected_clicked(self) -> None:
        face_ids = [r.face_id for r in self.get_selected_records()]
        if face_ids and self.person_id is not None:
            self.reject_faces_requested.emit(self.person_id, face_ids)

    def _install_people_completer(self) -> None:
        if getattr(self, "txt_name", None) is None:
            return
        owner = self._owner_view()
        if owner is None or not hasattr(owner, "get_people_with_counts"):
            return
        try:
            people_counts = owner.get_people_with_counts()
            if not people_counts:
                return
            from src.ui.people_autocomplete import RankedPeopleCompleter

            completer = RankedPeopleCompleter(self.txt_name)
            completer.set_people_with_counts(people_counts)
            completer.attach_to_line_edit(self.txt_name)
        except Exception:
            pass

    def _on_confirm_all_clicked(self) -> None:
        face_ids = [r.face_id for r in self.model._records]
        if face_ids and self.person_id is not None:
            self.confirm_all_requested.emit(self.person_id, face_ids)

    def _on_delegate_confirm(self, face_id: int, person_id: int) -> None:
        rec = next((r for r in self.model._records if r.face_id == face_id), None)
        owner = self._owner_view()
        repo = getattr(owner, "repo", None)
        if rec and getattr(rec, "outlier_reason", None) and repo is not None:
            try:
                repo.verify_face_tag(face_id)
                self.model._records = [r for r in self.model._records if r.face_id != face_id]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(owner, "refresh_suggestions"):
                    owner.refresh_suggestions()
                return
            except Exception as exc:
                logger.warning("Failed to verify outlier tag: %s", exc)

        if rec and getattr(rec, "is_boxless_match", False) and rec.suggested_person_id and repo is not None:
            try:
                repo.assign_face_to_person(rec.face_id, rec.suggested_person_id)
                self.model._records = [r for r in self.model._records if r.face_id != face_id]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(owner, "faces_confirmed"):
                    owner.faces_confirmed.emit([face_id], rec.suggested_person_id)
                if hasattr(owner, "refresh_suggestions"):
                    owner.refresh_suggestions()
                return
            except Exception as exc:
                logger.warning("Failed to link boxless face: %s", exc)

        target_pid = person_id or self.person_id or 0
        if target_pid > 0:
            self.confirm_faces_requested.emit(target_pid, [face_id])
        else:
            self.tag_as_requested.emit([face_id])

    def _on_delegate_reject(self, face_id: int, person_id: int) -> None:
        rec = next((r for r in self.model._records if r.face_id == face_id), None)
        owner = self._owner_view()
        repo = getattr(owner, "repo", None)
        if rec and getattr(rec, "outlier_reason", None) and repo is not None:
            try:
                target_pid = person_id or self.person_id
                repo.unassign_face_person(face_id, target_pid)
                self.model._records = [r for r in self.model._records if r.face_id != face_id]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(owner, "faces_rejected"):
                    owner.faces_rejected.emit([face_id])
                if hasattr(owner, "refresh_suggestions"):
                    owner.refresh_suggestions()
                return
            except Exception as exc:
                logger.warning("Failed to unassign outlier face: %s", exc)

        target_pid = person_id or self.person_id or 0
        self.reject_faces_requested.emit(target_pid, [face_id])

    def _on_delegate_switch(self, face_id: int, target_pid: int, target_pname: str) -> None:
        rec = next((r for r in self.model._records if r.face_id == face_id), None)
        t_pid = target_pid or (getattr(rec, "swap_person_id", None) if rec else None)
        t_name = target_pname or (getattr(rec, "swap_person_name", None) if rec else None)
        if not t_pid and not t_name and rec and getattr(rec, "outlier_reason", None):
            reason = str(rec.outlier_reason)
            if "Looks like" in reason:
                inner = reason.replace("Looks like", "").strip()
                t_name = inner.split("(")[0].strip()

        owner = self._owner_view()
        repo = getattr(owner, "repo", None)
        dest = t_pid if (t_pid and t_pid > 0) else t_name
        if repo and dest:
            try:
                new_pid = repo.assign_face_to_person(face_id, dest)
                repo.verify_face_tag(face_id)
                self.model._records = [r for r in self.model._records if r.face_id != face_id]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(owner, "faces_confirmed"):
                    owner.faces_confirmed.emit([face_id], new_pid)
                if hasattr(owner, "refresh_suggestions"):
                    owner.refresh_suggestions()
            except Exception as exc:
                logger.warning("Failed to switch face %d to %s: %s", face_id, dest, exc)

    def _on_double_clicked(self, index: QModelIndex) -> None:
        rec = index.data(Qt.UserRole)
        if rec:
            self.open_media_requested.emit(rec.media_id)

    def get_selected_records(self) -> list[FaceCardRecord]:
        indexes = self.list_view.selectionModel().selectedIndexes()
        records: list[FaceCardRecord] = []
        for idx in indexes:
            r = idx.data(Qt.UserRole)
            if r:
                records.append(r)
        return records

    def select_all(self) -> None:
        self.list_view.selectAll()

    def set_dark_mode(self, is_dark: bool) -> None:
        """Applies dark or light theme to section header and face cards."""
        self._is_dark = bool(is_dark)
        if hasattr(self, "delegate"):
            self.delegate.dark_mode = bool(is_dark)
        if is_dark:
            self.header_frame.setStyleSheet(
                "QFrame#PersonHeaderFrame { background-color: #1E232B; border: 1px solid #2D333F; border-radius: 4px; padding: 2px; }"
            )
            if hasattr(self, "lbl_name"):
                self.lbl_name.setStyleSheet(
                    "QLabel { font-weight: bold; font-size: 13px; color: #60A5FA; background: transparent; border: none; padding: 1px 4px; border-radius: 3px; }"
                    "QLabel:hover { background-color: #2D3748; text-decoration: underline; }"
                )
            if hasattr(self, "lbl_counts"):
                self.lbl_counts.setStyleSheet("font-size: 11px; color: #94A3B8; background: transparent; border: none;")
            elif hasattr(self, "lbl_title"):
                self.lbl_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #E2E8F0; background: transparent; border: none;")
        else:
            self.header_frame.setStyleSheet(
                "QFrame#PersonHeaderFrame { background-color: #F4F7FB; border: 1px solid #D0DBE5; border-radius: 4px; padding: 2px; }"
            )
            if hasattr(self, "lbl_name"):
                self.lbl_name.setStyleSheet(
                    "QLabel { font-weight: bold; font-size: 13px; color: #005A9E; background: transparent; border: none; padding: 1px 4px; border-radius: 3px; }"
                    "QLabel:hover { background-color: #E2E8F0; text-decoration: underline; }"
                )
            if hasattr(self, "lbl_counts"):
                self.lbl_counts.setStyleSheet("font-size: 11px; color: #55687C; background: transparent; border: none;")
            elif hasattr(self, "lbl_title"):
                self.lbl_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #1E395B; background: transparent; border: none;")
        from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=self._is_dark)
        self.btn_toggle.setIcon(make_chevron_icon(expanded=not self.is_collapsed, color=tok.text_secondary, size=12))
        self.btn_toggle.setStyleSheet("border: none; background: transparent; padding: 0;")
        if getattr(self, "txt_name", None) is not None:
            self.txt_name.setStyleSheet(
                f"QLineEdit {{ background-color: {tok.bg_input}; color: {tok.text_primary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; "
                f"padding: 3px 6px; font-size: 11px; }}"
                f"QLineEdit:focus {{ border: 1px solid {tok.accent}; }}"
            )
        sel_cnt = len(self.list_view.selectionModel().selectedIndexes()) if hasattr(self, "list_view") and self.list_view.selectionModel() is not None else 0
        show_sel_btns = bool(getattr(self, "btn_confirm_selected", None) is not None and self.btn_confirm_selected.isVisible())
        self._apply_header_action_button_styles(sel_cnt if show_sel_btns else 0)
        if hasattr(self, "list_view") and self.list_view.viewport() is not None:
            self.list_view.viewport().update()

    def remove_face_ids(self, face_ids: set[int]) -> int:
        """Removes face IDs from this section. Returns remaining count."""
        self.model.remove_face_ids(face_ids)
        self._update_header_text()
        return len(self.model._records)

    def _show_context_menu(self, pos: QPoint) -> None:
        sel = self.get_selected_records()
        if not sel:
            idx = self.list_view.indexAt(pos)
            if idx.isValid():
                self.list_view.selectionModel().select(idx, QItemSelectionModel.Select)
                sel = self.get_selected_records()

        if not sel:
            return

        face_ids = [r.face_id for r in sel]
        menu = QMenu(self)
        is_outlier = any(getattr(r, "outlier_reason", None) for r in sel)

        act_switch = None
        swap_target_name = None
        swap_target_pid = None
        act_confirm = None
        act_reject = None
        act_not_a_face = None
        act_tag_as = None
        act_ignore = None

        act_keep_drop_dup = None
        if is_outlier:
            if len(sel) == 1 and getattr(sel[0], "sibling_face_ids", ()):
                act_keep_drop_dup = menu.addAction("✓ Keep this box (remove duplicate on photo)")
                bold_f = QFont()
                bold_f.setBold(True)
                act_keep_drop_dup.setFont(bold_f)
            # Check for swap suggestion
            for r in sel:
                s_name = getattr(r, "swap_person_name", None)
                reason_r = getattr(r, "outlier_reason", None) or ""
                if not s_name and "Looks like" in reason_r:
                    inner = reason_r.replace("Looks like", "").strip()
                    s_name = inner.split("(")[0].strip()
                if s_name:
                    swap_target_name = s_name
                    swap_target_pid = getattr(r, "swap_person_id", None)
                    break

            if swap_target_name:
                act_switch = menu.addAction(f"⇄ Change to {swap_target_name}")
                bold_font = QFont()
                bold_font.setBold(True)
                act_switch.setFont(bold_font)

            act_confirm = menu.addAction(f"✓ Keep as {self.person_name} (Mark verified)")
            act_reject = menu.addAction("✕ Remove tag from photo")
            act_not_a_face = menu.addAction("Not a face (Delete box)")
            act_tag_as = menu.addAction("Tag as somebody else...")
        else:
            act_confirm = menu.addAction(f"✓ Confirm ({len(face_ids)})")
            act_confirm.setEnabled(bool(self.person_id))
            act_reject = menu.addAction(f"✕ Not this person ({len(face_ids)})")
            act_not_a_face = menu.addAction("Not a face (Delete region)")
            act_tag_as = menu.addAction("Tag as...")
            act_ignore = menu.addAction("Don't show again")

        menu.addSeparator()
        act_view_person = None
        act_rename = None
        if self.person_id is not None:
            act_view_person = menu.addAction(f"View '{self.person_name}' photos")
            act_rename = menu.addAction(f"✏ Rename or merge '{self.person_name}'...")
            menu.addSeparator()
        act_open_single = menu.addAction("View photo in single image view")
        act_view_full = menu.addAction("View full photo (Space)")

        chosen = None
        if not getattr(self, "_suppress_menu_exec", False):
            chosen = menu.exec(self.list_view.viewport().mapToGlobal(pos))

        parent_view = self._owner_view()
        repo = getattr(parent_view, "repo", None)

        if chosen is not None and chosen == act_keep_drop_dup and sel and repo:
            keeper = sel[0]
            try:
                repo.verify_face_tag(keeper.face_id)
                dropped = list(getattr(keeper, "sibling_face_ids", ()) or ())
                for sib_id in dropped:
                    repo.unassign_face_person(int(sib_id), self.person_id)
                if hasattr(parent_view, "faces_rejected") and dropped:
                    parent_view.faces_rejected.emit(dropped)
            except Exception as exc:
                logger.warning("Failed to resolve double-tagged outlier: %s", exc)
            if hasattr(parent_view, "refresh_suggestions"):
                parent_view.refresh_suggestions()
        elif chosen is not None and chosen == act_switch and swap_target_name and repo:
            for r in sel:
                dest = getattr(r, "swap_person_id", None) or getattr(r, "swap_person_name", None) or swap_target_pid or swap_target_name
                if dest:
                    try:
                        new_pid = repo.assign_face_to_person(r.face_id, dest)
                        repo.verify_face_tag(r.face_id)
                        if hasattr(parent_view, "faces_confirmed"):
                            parent_view.faces_confirmed.emit([r.face_id], new_pid)
                    except Exception as exc:
                        logger.warning("Failed to switch outlier face: %s", exc)
            self.model._records = [r for r in self.model._records if r.face_id not in set(face_ids)]
            self.model.layoutChanged.emit()
            self._update_header_text()
            if hasattr(parent_view, "refresh_suggestions"):
                parent_view.refresh_suggestions()
        elif chosen == act_confirm:
            if is_outlier and repo:
                for fid in face_ids:
                    try:
                        repo.verify_face_tag(fid)
                    except Exception as exc:
                        logger.warning("Failed to verify outlier tag: %s", exc)
                self.model._records = [r for r in self.model._records if r.face_id not in set(face_ids)]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(parent_view, "refresh_suggestions"):
                    parent_view.refresh_suggestions()
            elif self.person_id is not None:
                self.confirm_faces_requested.emit(self.person_id, face_ids)
        elif chosen == act_reject:
            if is_outlier and repo:
                for fid in face_ids:
                    try:
                        repo.unassign_face_person(fid, self.person_id)
                    except Exception as exc:
                        logger.warning("Failed to unassign outlier tag: %s", exc)
                self.model._records = [r for r in self.model._records if r.face_id not in set(face_ids)]
                self.model.layoutChanged.emit()
                self._update_header_text()
                if hasattr(parent_view, "faces_rejected"):
                    parent_view.faces_rejected.emit(face_ids)
                if hasattr(parent_view, "refresh_suggestions"):
                    parent_view.refresh_suggestions()
            else:
                self.reject_faces_requested.emit(self.person_id or 0, face_ids)
        elif chosen == act_not_a_face:
            self.not_a_face_requested.emit(face_ids)
        elif chosen == act_tag_as:
            self.tag_as_requested.emit(face_ids)
        elif chosen == act_ignore:
            self.ignore_faces_requested.emit(face_ids)
        elif chosen == act_view_person and self.person_id is not None:
            self.view_person_photos_requested.emit(self.person_id)
        elif chosen == act_rename and self.person_id is not None:
            self.rename_merge_requested.emit(self.person_id, self.person_name)
        elif chosen == act_open_single and sel:
            self.open_media_requested.emit(sel[0].media_id)
        elif chosen == act_view_full and sel:
            self.preview_requested.emit(sel[0])
        return menu

    def _show_name_context_menu(self, pos: QPoint) -> QMenu | None:
        if self.person_id is None:
            return None
        menu = QMenu(self)
        act_view_person = menu.addAction(f"View '{self.person_name}' photos")
        act_rename = menu.addAction(f"✏ Rename or merge '{self.person_name}'...")
        chosen = None
        if not getattr(self, "_suppress_menu_exec", False) and hasattr(self, "lbl_name"):
            chosen = menu.exec(self.lbl_name.mapToGlobal(pos))
        if chosen == act_view_person:
            self.view_person_photos_requested.emit(self.person_id)
        elif chosen == act_rename:
            self.rename_merge_requested.emit(self.person_id, self.person_name)
        return menu


class _PeopleAvatarPickerStrip(QWidget):
    """
    Horizontal top strip displaying circular avatars of people with suggestions.
    Allows 1-click filtering of the suggestion grid.
    Scrollable with smooth mouse-wheel navigation and overflow chevrons so
    names never overlap, crowd, or get crushed even with dozens of people.
    """

    person_selected = Signal(object)  # person_id (int) or None for All
    rename_merge_requested = Signal(int, str)  # (person_id, person_name)
    view_person_photos_requested = Signal(int)  # (person_id)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(52)
        self._is_dark: bool = False
        self.__active_person_id: int | None = None
        self._buttons: dict[int | None, QPushButton] = {}
        self._avatar_icon_cache: dict[tuple[int | None, int, str], QIcon | None] = {}
        self._btn_avatar_keys: dict[int | None, tuple[int | None, int, str]] = {}

        # Main layout holds left chevron, scroll area, right chevron
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(6, 2, 6, 2)
        main_layout.setSpacing(4)

        # Left scroll button (‹)
        self.btn_left = QToolButton(self)
        self.btn_left.setText("‹")
        self.btn_left.setFixedSize(26, 32)
        self.btn_left.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_left.setToolTip("Scroll left")
        self.btn_left.clicked.connect(lambda: self._scroll_by(-280))
        self.btn_left.setVisible(False)
        main_layout.addWidget(self.btn_left)

        # Horizontal Scroll Area
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.viewport().installEventFilter(self)

        # Scroll Content Container
        self.scroll_content = QWidget(self.scroll_area)
        self.scroll_content.installEventFilter(self)
        self._strip_layout = QHBoxLayout(self.scroll_content)
        self._strip_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._strip_layout.setContentsMargins(4, 6, 4, 6)
        self._strip_layout.setSpacing(6)
        self._strip_layout.addStretch(1)

        self.scroll_area.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll_area, 1)

        # Right scroll button (›)
        self.btn_right = QToolButton(self)
        self.btn_right.setText("›")
        self.btn_right.setFixedSize(26, 32)
        self.btn_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_right.setToolTip("Scroll right")
        self.btn_right.clicked.connect(lambda: self._scroll_by(280))
        self.btn_right.setVisible(False)
        main_layout.addWidget(self.btn_right)

        # Listen for scroll updates to show/hide chevrons
        sb = self.scroll_area.horizontalScrollBar()
        sb.valueChanged.connect(self._update_scroll_buttons)
        sb.rangeChanged.connect(self._update_scroll_buttons)

        self._apply_theme()

    @property
    def _active_person_id(self) -> int | None:
        return self.__active_person_id

    @_active_person_id.setter
    def _active_person_id(self, person_id: int | None) -> None:
        self.set_active_person_id(person_id)

    def set_active_person_id(self, person_id: int | None) -> None:
        self.__active_person_id = person_id
        for pid, b in self._buttons.items():
            b.setChecked(pid == person_id)
        btn = self._buttons.get(person_id)
        if btn is not None:
            self.scroll_area.ensureWidgetVisible(btn, 50, 0)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        self._apply_theme()

    def _apply_theme(self) -> None:
        if self._is_dark:
            self.setStyleSheet("background-color: #171A20; border-bottom: 1px solid #2D323B;")
            self.scroll_area.setObjectName(self.scroll_area.objectName() or 'BatchPeopleView_scroll_area')
            self.scroll_area.setStyleSheet("QWidget#" + self.scroll_area.objectName() + " { " + ("background: transparent; border: none;") + " }")
            self.scroll_content.setObjectName(self.scroll_content.objectName() or 'BatchPeopleView_scroll_content')
            self.scroll_content.setStyleSheet("QWidget#" + self.scroll_content.objectName() + " { " + ("background: transparent;") + " }")
            chev_style = (
                "QToolButton { border: 1px solid #374151; border-radius: 13px; background-color: #1F2937; "
                "color: #D1D5DB; font-size: 16px; font-weight: bold; padding-bottom: 2px; } "
                "QToolButton:hover { background-color: #2D333E; border-color: #4B5563; color: #FFFFFF; } "
                "QToolButton:pressed { background-color: #374151; } "
                "QToolButton:disabled { border-color: #262B34; color: #4B5563; background-color: #1A1D23; }"
            )
        else:
            self.setStyleSheet("background-color: #F8FAFC; border-bottom: 1px solid #D9E2EC;")
            self.scroll_area.setObjectName(self.scroll_area.objectName() or 'BatchPeopleView_scroll_area')
            self.scroll_area.setStyleSheet("QWidget#" + self.scroll_area.objectName() + " { " + ("background: transparent; border: none;") + " }")
            self.scroll_content.setObjectName(self.scroll_content.objectName() or 'BatchPeopleView_scroll_content')
            self.scroll_content.setStyleSheet("QWidget#" + self.scroll_content.objectName() + " { " + ("background: transparent;") + " }")
            chev_style = (
                "QToolButton { border: 1px solid #CBD5E1; border-radius: 13px; background-color: #FFFFFF; "
                "color: #475569; font-size: 16px; font-weight: bold; padding-bottom: 2px; } "
                "QToolButton:hover { background-color: #F1F5F9; border-color: #94A3B8; color: #0F172A; } "
                "QToolButton:pressed { background-color: #E2E8F0; } "
                "QToolButton:disabled { border-color: #E2E8F0; color: #CBD5E1; background-color: #F8FAFC; }"
            )
        self.btn_left.setStyleSheet(chev_style)
        self.btn_right.setStyleSheet(chev_style)
        for btn_key, btn in self._buttons.items():
            btn.setStyleSheet(self._button_style(has_icon=(btn_key is not None)))
        self._update_scroll_buttons()

    def _button_style(self, has_icon: bool) -> str:
        padding = "padding: 0px 10px 0px 6px;" if has_icon else "padding: 0px 12px;"
        if self._is_dark:
            return (
                f"QPushButton {{ border: 1px solid #374151; border-radius: 16px; {padding} "
                "background-color: #1F2937; color: #E5E7EB; font-size: 11px; font-weight: 500; text-align: left; } "
                "QPushButton:hover { background-color: #2D333E; border-color: #4B5563; } "
                "QPushButton:checked { background-color: #2563EB; color: #FFFFFF; border-color: #2563EB; font-weight: bold; } "
                "QPushButton:checked:hover { background-color: #1D4ED8; border-color: #1D4ED8; }"
            )
        else:
            return (
                f"QPushButton {{ border: 1px solid #CBD5E1; border-radius: 16px; {padding} "
                "background-color: #FFFFFF; color: #1E293B; font-size: 11px; font-weight: 500; text-align: left; } "
                "QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; } "
                "QPushButton:checked { background-color: #0078D4; color: #FFFFFF; border-color: #0078D4; font-weight: bold; } "
                "QPushButton:checked:hover { background-color: #0067B8; border-color: #0067B8; }"
            )

    def eventFilter(self, watched: Any, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            if isinstance(event, QWheelEvent):
                delta = event.pixelDelta().x() or event.pixelDelta().y()
                if delta == 0:
                    delta = event.angleDelta().x() or event.angleDelta().y()
                if delta != 0:
                    sb = self.scroll_area.horizontalScrollBar()
                    step = int(delta * 1.5) if abs(delta) > 30 else (120 if delta < 0 else -120)
                    sb.setValue(sb.value() - step)
                    return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scroll_buttons()

    def _scroll_by(self, delta: int) -> None:
        sb = self.scroll_area.horizontalScrollBar()
        sb.setValue(sb.value() + delta)

    def _update_scroll_buttons(self) -> None:
        sb = self.scroll_area.horizontalScrollBar()
        max_val = sb.maximum()
        if max_val <= 0:
            self.btn_left.setVisible(False)
            self.btn_right.setVisible(False)
        else:
            self.btn_left.setVisible(True)
            self.btn_right.setVisible(True)
            self.btn_left.setEnabled(sb.value() > 0)
            self.btn_right.setEnabled(sb.value() < max_val)

    @staticmethod
    def _pill_width_for_text(btn: QPushButton, text: str, *, has_avatar: bool) -> int:
        """Computes pill width using bold font metrics (matching checked state) + icon & CSS padding so counts never clip."""
        f = QFont(btn.font())
        f.setBold(True)
        text_w = QFontMetrics(f).horizontalAdvance(text)
        extra = 54 if has_avatar else 34
        return max(74, text_w + extra)

    def _get_cached_avatar_icon(
        self, pid: int | None, name_clean: str, thumb_blob: bytes | None
    ) -> tuple[tuple[int | None, int, str], QIcon | None]:
        blob_ver = hash(thumb_blob) if thumb_blob else 0
        key = (pid, blob_ver, name_clean)
        if key not in self._avatar_icon_cache:
            pm = make_circular_avatar(thumb_blob, name_clean, size=24)
            self._avatar_icon_cache[key] = QIcon(pm) if (pm and not pm.isNull()) else None
        return key, self._avatar_icon_cache[key]

    def populate(
        self,
        people_counts: list[tuple[int | None, str, int, bytes | None]],
        mode: str = "suggestions",
    ) -> None:
        """
        Populates avatar buttons: list of (person_id, name, count, thumb_blob).
        person_id=None represents 'All Suggestions' / 'All Flagged'.
        Caches circular avatars by (person_id, thumb_version, name) and updates
        pill counts in-place when the ordered set of people hasn't changed.
        """
        strip_sig = (
            mode,
            tuple((pid, name, cnt, hash(blob) if blob else 0) for pid, name, cnt, blob in people_counts),
        )
        if strip_sig == getattr(self, "_last_strip_sig", None) and self._buttons:
            self.set_active_person_id(self.__active_person_id)
            return
        self._last_strip_sig = strip_sig

        ordered_entries = [(pid, name, cnt, blob) for pid, name, cnt, blob in people_counts if cnt > 0]
        total_count = sum(cnt for _pid, _name, cnt, _blob in ordered_entries)
        if mode == "outliers":
            all_text = f"All Flagged ({total_count})"
        elif mode == "boxless":
            all_text = f"All Missing Boxes ({total_count})"
        else:
            all_text = f"All Suggestions ({total_count})"

        new_keys: list[int | None] = [None] + [(-1 if pid is None else pid) for pid, _n, _c, _b in ordered_entries]
        if self._buttons and list(self._buttons.keys()) == new_keys:
            # Incremental in-place pill update (no widget teardown/recreation)
            btn_all = self._buttons[None]
            btn_all.setText(all_text)
            btn_all.setToolTip(f"Show all face suggestions ({total_count} total)")
            btn_all.setFixedWidth(max(120, self._pill_width_for_text(btn_all, all_text, has_avatar=False)))
            for pid, name, count, thumb_blob in ordered_entries:
                btn_key = -1 if pid is None else pid
                btn = self._buttons[btn_key]
                name_clean = (str(name) if name is not None else "").strip() or "Unnamed"
                display_name = name_clean if len(name_clean) <= 26 else name_clean[:24] + "…"
                btn_text = f"{display_name} ({count})"
                btn.setText(btn_text)
                btn.setToolTip(f"{name_clean} ({count} suggestion{'s' if count != 1 else ''})")
                av_key, icon = self._get_cached_avatar_icon(pid, name_clean, thumb_blob)
                if self._btn_avatar_keys.get(btn_key) != av_key:
                    self._btn_avatar_keys[btn_key] = av_key
                    if icon is not None:
                        btn.setIcon(icon)
                        btn.setIconSize(QSize(22, 22))
                    else:
                        btn.setIcon(QIcon())
                has_avatar = icon is not None
                btn.setFixedWidth(self._pill_width_for_text(btn, btn_text, has_avatar=has_avatar))
            spacing = self._strip_layout.spacing()
            total_w = sum(b.width() for b in self._buttons.values()) + max(0, len(self._buttons) - 1) * spacing + 32
            self.scroll_content.setMinimumWidth(total_w)
            self.scroll_content.adjustSize()
            self.set_active_person_id(self.__active_person_id)
            QTimer.singleShot(0, self._update_scroll_buttons)
            return

        while self._strip_layout.count() > 0:
            item = self._strip_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self._buttons.clear()
        self._btn_avatar_keys.clear()

        # All button
        btn_all = QPushButton(all_text, self.scroll_content)
        btn_all.setFixedHeight(32)
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all.setCheckable(True)
        btn_all.setChecked(self.__active_person_id is None)
        btn_all.setToolTip(f"Show all face suggestions ({total_count} total)")

        all_w = max(120, self._pill_width_for_text(btn_all, all_text, has_avatar=False))
        btn_all.setFixedWidth(all_w)
        btn_all.setStyleSheet(self._button_style(has_icon=False))
        btn_all.clicked.connect(lambda: self._on_clicked(None))
        self._strip_layout.addWidget(btn_all)
        self._buttons[None] = btn_all

        for pid, name, count, thumb_blob in ordered_entries:
            btn_key = -1 if pid is None else pid
            name_clean = (str(name) if name is not None else "").strip() or "Unnamed"
            display_name = name_clean if len(name_clean) <= 26 else name_clean[:24] + "…"
            btn_text = f"{display_name} ({count})"
            btn = QPushButton(btn_text, self.scroll_content)
            btn.setFixedHeight(32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setCheckable(True)
            btn.setChecked(self.__active_person_id == btn_key)
            btn.setToolTip(f"{name_clean} ({count} suggestion{'s' if count != 1 else ''})")

            # Cached high-res circular avatar or color-coded initials fallback
            av_key, icon = self._get_cached_avatar_icon(pid, name_clean, thumb_blob)
            self._btn_avatar_keys[btn_key] = av_key
            has_avatar = icon is not None
            if icon is not None:
                btn.setIcon(icon)
                btn.setIconSize(QSize(22, 22))

            btn.setFixedWidth(self._pill_width_for_text(btn, btn_text, has_avatar=has_avatar))

            btn.setStyleSheet(self._button_style(has_icon=has_avatar))
            btn.clicked.connect(lambda checked=False, p=btn_key: self._on_clicked(p))
            if pid is not None:
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, p=pid, n=name_clean, b=btn: self._show_btn_context_menu(pos, p, n, b)
                )
            self._strip_layout.addWidget(btn)
            self._buttons[btn_key] = btn

        self._strip_layout.addStretch(1)

        # Enforce minimum width on scroll_content so QScrollArea never crushes buttons
        spacing = self._strip_layout.spacing()
        total_w = sum(b.width() for b in self._buttons.values()) + max(0, len(self._buttons) - 1) * spacing + 32
        self.scroll_content.setMinimumWidth(total_w)
        self.scroll_content.adjustSize()

        active_btn = self._buttons.get(self.__active_person_id)
        if active_btn is not None:
            active_btn.setChecked(True)
            QTimer.singleShot(0, lambda: self.scroll_area.ensureWidgetVisible(active_btn, 50, 0))

        QTimer.singleShot(0, self._update_scroll_buttons)

    def _show_btn_context_menu(self, pos: QPoint, person_id: int, person_name: str, btn: QWidget) -> QMenu:
        menu = QMenu(self)
        act_view_person = menu.addAction(f"View '{person_name}' photos")
        act_rename = menu.addAction(f"✏ Rename or merge '{person_name}'...")
        act = None
        if not getattr(self, "_suppress_menu_exec", False):
            act = menu.exec(btn.mapToGlobal(pos))
        if act == act_view_person:
            self.view_person_photos_requested.emit(person_id)
        elif act == act_rename:
            self.rename_merge_requested.emit(person_id, person_name)
        return menu

    def _on_clicked(self, person_id: int | None) -> None:
        self.set_active_person_id(person_id)
        self.person_selected.emit(person_id)


class _SuggestionsFetchSignals(QObject):
    ready = Signal(int, object)


class _SuggestionsFetchWorker(QRunnable):
    """Background worker fetching pending face suggestions without holding any QWidget reference."""

    def __init__(
        self,
        repo_obj: CatalogRepository,
        gen: int,
        conf_thresh: float,
        filter_person_id: int | None,
        show_tagged: bool,
        sig: _SuggestionsFetchSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._repo = repo_obj
        self._gen = gen
        self._ct = conf_thresh
        self._fpid = filter_person_id
        self._st = show_tagged
        self._sig = sig

    def run(self) -> None:
        try:
            payload = BatchPeopleView._fetch_suggestions_payload_from_repo(
                self._repo,
                conf_thresh=self._ct,
                filter_person_id=self._fpid,
                show_tagged=self._st,
            )
        except Exception:
            logger.exception("Async batch suggestions fetch failed")
            payload = None
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self._repo.engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._sig.ready.emit(self._gen, payload)
        except RuntimeError:
            pass


class BatchPeopleView(QWidget):
    """
    Virtualised 'Batch people tag' Confirmation View.
    Provides instant multi-selection face confirmation, rejection, naming,
    quick context preview, and background centroid updating.
    """

    faces_confirmed = Signal(list, int)        # (list[int] face_ids, int person_id)
    faces_rejected = Signal(list)              # (list[int] face_ids)
    faces_ignored = Signal(list)               # (list[int] face_ids)
    person_renamed = Signal(int, str)          # (int person_id, str new_name)
    view_person_photos_requested = Signal(int) # (int person_id)
    person_filter_changed = Signal(object)     # (int | None)
    back_to_gallery_requested = Signal()
    open_media_requested = Signal(int)         # (media_id)
    open_media_queue_requested = Signal(int, list)  # (media_id, ordered_nav_media_ids)
    card_selection_changed = Signal(str, object, str)  # (mode, swap_suggested_name, person_name)
    card_size_changed = Signal(int)

    MIN_CARD_SIZE = 88
    MAX_CARD_SIZE = 220
    DEFAULT_CARD_SIZE = 112

    def __init__(
        self,
        engine: DualDatabaseEngine,
        parent: QWidget | None = None,
        repo: CatalogRepository | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self._is_dark: bool = False
        self.repo = repo if repo is not None else CatalogRepository(engine)
        self.thumb_repo = ThumbnailRepository(engine)
        self.pixmap_cache = LruCache(5000)

        from PySide6.QtCore import QSettings
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        self._min_confidence_threshold: float = float(settings.value("face_match_threshold", 0.52))
        try:
            raw_sz = int(settings.value("ui/batch_people_thumb_size", self.DEFAULT_CARD_SIZE))
        except Exception:
            raw_sz = self.DEFAULT_CARD_SIZE
        self._card_size: int = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, raw_sz))
        self._theme_name: str | None = None

        self._sections: dict[int | None, _PersonGroupSectionWidget] = {}
        self._all_records: list[FaceCardRecord] = []
        self._filter_person_id: int | None = None
        self._current_view_mode: str = "suggestions"
        self._active_outlier_filter: str = "all"
        self._all_outliers_unfiltered: list[FaceCardRecord] = []
        self._scan_current: int = 0
        self._scan_total: int = 0
        self._sort_mode: str = str(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("people/review_sort", "count_desc")
            or "count_desc"
        )
        self._last_render_signature: Any = None
        self._refresh_gen: int = 0
        self._last_user_action_ts: float = 0.0
        self._idle_coalesce_seconds: float = 5.0
        self._pending_idle_refresh: bool = False
        self._deferred_async_payload: tuple[int, dict[str, Any]] | None = None
        self._refresh_pool = QThreadPool(self)
        self._refresh_pool.setMaxThreadCount(1)
        self._inflight_refresh_workers: set[QRunnable] = set()
        self._backfill_gen: int = 0
        self._pending_thumb_backfill: dict[int, FaceCardRecord] = {}
        self._backfill_pool = QThreadPool(self)
        self._backfill_pool.setMaxThreadCount(1)
        self._inflight_backfill_workers: set[QRunnable] = set()
        self._backfill_timer = QTimer(self)
        self._backfill_timer.setSingleShot(True)
        self._backfill_timer.setInterval(40)
        self._backfill_timer.timeout.connect(self._flush_missing_thumb_backfill)

        # Debounce timer to prevent multiple rapid re-clustering passes
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(250)
        self._refresh_timer.timeout.connect(self._do_refresh_suggestions)

        # Idle coalescing timer: defers background-scan refreshes during active tagging clicks
        self._idle_coalesce_timer = QTimer(self)
        self._idle_coalesce_timer.setSingleShot(True)
        self._idle_coalesce_timer.timeout.connect(self._on_idle_coalesce_timeout)

        # Incremental section renderer: mounts first 3 new sections synchronously, rest in batches of 2
        self._section_render_gen: int = 0
        self._pending_section_queue: list[tuple[int, tuple[Any, int | None, str, int, list[FaceCardRecord]]]] = []
        self._section_render_timer = QTimer(self)
        self._section_render_timer.setSingleShot(True)
        self._section_render_timer.setInterval(10)
        self._section_render_timer.timeout.connect(self._flush_next_section_batch)

        self._build_ui()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ---------------------------------------------------------------------
        # 1. Top Action Ribbon Bar
        # ---------------------------------------------------------------------
        self.action_bar = QFrame(self)
        self.action_bar.setFixedHeight(48)
        self.action_bar.setObjectName(self.action_bar.objectName() or 'BatchPeopleView_action_bar')
        self.action_bar.setStyleSheet("QWidget#" + self.action_bar.objectName() + " { " + ("background-color: #F0F4F8; border-bottom: 1px solid #D0DBE5;") + " }")
        h_bar = QHBoxLayout(self.action_bar)
        h_bar.setContentsMargins(12, 6, 12, 6)
        h_bar.setSpacing(8)

        self.btn_select_all = QPushButton("Select all (Ctrl+A)", self.action_bar)
        self.btn_select_all.setStyleSheet("padding: 5px 10px; font-size: 11px;")
        self.btn_select_all.clicked.connect(self.select_all)
        h_bar.addWidget(self.btn_select_all)

        self.btn_confirm = QPushButton("✓ Confirm (Enter)", self.action_bar)
        self.btn_confirm.setStyleSheet(
            "QPushButton { background-color: #2E8B57; color: white; font-weight: bold; padding: 5px 12px; border-radius: 3px; border: 1px solid #236B42; }"
            "QPushButton:hover { background-color: #3CB371; }"
        )
        self.btn_confirm.clicked.connect(self.confirm_selected)
        h_bar.addWidget(self.btn_confirm)

        self.btn_reject = QPushButton("✕ Not this person (Del)", self.action_bar)
        self.btn_reject.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #D32F2F; border: 1px solid #D32F2F; padding: 5px 10px; border-radius: 3px; }"
            "QPushButton:hover { background-color: #FFEBEE; }"
        )
        self.btn_reject.clicked.connect(self.reject_selected)
        h_bar.addWidget(self.btn_reject)

        self.btn_tag_as = QPushButton("Tag as...", self.action_bar)
        self.btn_tag_as.setStyleSheet("padding: 5px 10px; font-size: 11px;")
        self.btn_tag_as.clicked.connect(self._on_tag_as_clicked)
        h_bar.addWidget(self.btn_tag_as)

        self.btn_ignore = QPushButton("Don't show again (I)", self.action_bar)
        self.btn_ignore.setStyleSheet("padding: 5px 10px; font-size: 11px;")
        self.btn_ignore.clicked.connect(self.ignore_selected)
        h_bar.addWidget(self.btn_ignore)

        self.btn_toggle_tagged = QPushButton("Show tagged faces", self.action_bar)
        self.btn_toggle_tagged.setCheckable(True)
        self.btn_toggle_tagged.setChecked(False)
        self.btn_toggle_tagged.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; border: 1px solid #B0C4DE; padding: 5px 10px; border-radius: 3px; font-size: 11px; }"
            "QPushButton:checked { background-color: #1E395B; color: white; border-color: #1E395B; font-weight: bold; }"
        )
        self.btn_toggle_tagged.clicked.connect(self._on_toggle_tagged_clicked)
        h_bar.addWidget(self.btn_toggle_tagged)

        self.btn_face_options = QPushButton("⚙ Face Options / Rebuild...", self.action_bar)
        self.btn_face_options.setStyleSheet("padding: 5px 10px; font-size: 11px;")
        self.btn_face_options.clicked.connect(self._open_face_options_dialog)
        h_bar.addWidget(self.btn_face_options)

        self.lbl_sort = QLabel("Sort:", self.action_bar)
        self.lbl_sort.setStyleSheet("color: #334155; font-size: 11px; background: transparent;")
        h_bar.addWidget(self.lbl_sort)

        self.cmb_sort = QComboBox(self.action_bar)
        self.cmb_sort.setObjectName("cmbReviewSort")
        self.cmb_sort.setMinimumWidth(140)
        self.cmb_sort.setStyleSheet(
            "QComboBox#cmbReviewSort { background-color: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; "
            "border-radius: 3px; padding: 4px 8px; font-size: 11px; }"
        )
        for label, key in (
            ("Most suggestions", "count_desc"),
            ("Fewest suggestions", "count_asc"),
            ("Name (A-Z)", "name_asc"),
            ("Name (Z-A)", "name_desc"),
        ):
            self.cmb_sort.addItem(label, key)
        sort_idx = self.cmb_sort.findData(self._sort_mode)
        if sort_idx >= 0:
            self.cmb_sort.setCurrentIndex(sort_idx)
        else:
            self._sort_mode = "count_desc"
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        h_bar.addWidget(self.cmb_sort)

        h_bar.addStretch(1)

        self.btn_back = QPushButton("✕ Back to Gallery (Esc)", self.action_bar)
        self.btn_back.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; font-weight: bold; border: 1px solid #B0C4DE; padding: 5px 12px; border-radius: 3px; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
        )
        self.btn_back.clicked.connect(self.back_to_gallery_requested.emit)
        h_bar.addWidget(self.btn_back)

        main_layout.addWidget(self.action_bar)

        # ---------------------------------------------------------------------
        # 2. Dismissible Information Banner
        # ---------------------------------------------------------------------
        self.banner = QFrame(self)
        self.banner.setStyleSheet(
            "QFrame { background-color: #FFF9DB; border-bottom: 1px solid #F5E79E; padding: 4px; }"
        )
        h_banner = QHBoxLayout(self.banner)
        h_banner.setContentsMargins(14, 6, 14, 6)
        h_banner.setSpacing(12)
        self.lbl_banner_text = QLabel(
            "ℹ  As you act on these suggestions, the faces will be removed from the list below, and the confirmed faces will be tagged in your photos.",
            self.banner,
        )
        self.lbl_banner_text.setStyleSheet("color: #665200; font-size: 11px;")
        h_banner.addWidget(self.lbl_banner_text)

        self.chk_include_no_face = QCheckBox("Show tags without detected face (side profiles, occluded)", self.banner)
        self.chk_include_no_face.setStyleSheet("color: #665200; font-size: 11px;")
        self.chk_include_no_face.setChecked(False)
        self.chk_include_no_face.setVisible(False)
        self.chk_include_no_face.toggled.connect(lambda: self.refresh_suggestions(debounce=False))
        h_banner.addWidget(self.chk_include_no_face)

        h_banner.addStretch(1)

        self.btn_dismiss_banner = QToolButton(self.banner)
        self.btn_dismiss_banner.setText("✕")
        self.btn_dismiss_banner.setStyleSheet("border: none; color: #887000; font-size: 11px;")
        self.btn_dismiss_banner.clicked.connect(lambda: self.banner.setVisible(False))
        h_banner.addWidget(self.btn_dismiss_banner)

        main_layout.addWidget(self.banner)

        # Inline Review Outliers Sub-Filter Strip + Auto-Clean Overlapping Duplicates
        self.outlier_filter_bar = QFrame(self)
        self.outlier_filter_bar.setObjectName("OutlierFilterBar")
        self.outlier_filter_bar.setStyleSheet(
            "QFrame#OutlierFilterBar { background-color: #F8FAFC; border-bottom: 1px solid #E2E8F0; }"
        )
        h_ofilt = QHBoxLayout(self.outlier_filter_bar)
        h_ofilt.setContentsMargins(14, 5, 14, 5)
        h_ofilt.setSpacing(6)
        self._outlier_filter_grp = QButtonGroup(self.outlier_filter_bar)
        self._outlier_filter_grp.setExclusive(True)
        self._outlier_filter_buttons: dict[str, QPushButton] = {}
        pill_css = (
            "QPushButton { background: #FFFFFF; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 11px; padding: 2px 10px; font-size: 11px; }"
            "QPushButton:hover { background: #EFF6FF; border-color: #93C5FD; }"
            "QPushButton:checked { background: #1D4ED8; color: #FFFFFF; border-color: #1D4ED8; font-weight: 600; }"
        )
        for fkey, flabel in (
            ("all", "All"),
            ("swap", "Wrong person ⇄"),
            ("low_match", "Low match"),
            ("double_tagged", "Double-tagged"),
            ("no_face", "No face"),
        ):
            btn_f = QPushButton(flabel, self.outlier_filter_bar)
            btn_f.setCheckable(True)
            btn_f.setChecked(fkey == "all")
            btn_f.setFixedHeight(22)
            btn_f.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_f.setStyleSheet(pill_css)
            btn_f.clicked.connect(lambda _c=False, k=fkey: self._set_outlier_filter(k))
            self._outlier_filter_grp.addButton(btn_f)
            self._outlier_filter_buttons[fkey] = btn_f
            h_ofilt.addWidget(btn_f)

        h_ofilt.addStretch(1)
        self.btn_auto_clean_double = QPushButton(
            "✨ Auto-Clean Overlapping Duplicates...", self.outlier_filter_bar
        )
        self.btn_auto_clean_double.setFixedHeight(24)
        self.btn_auto_clean_double.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto_clean_double.setStyleSheet(
            "QPushButton { background: #F3E8FF; color: #6B21A8; border: 1px solid #C084FC; "
            "border-radius: 12px; padding: 2px 12px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: #E9D5FF; border-color: #9333EA; }"
        )
        self.btn_auto_clean_double.clicked.connect(self._auto_clean_overlapping_double_tags)
        self.btn_auto_clean_double.setVisible(False)
        h_ofilt.addWidget(self.btn_auto_clean_double)
        self.outlier_filter_bar.setVisible(False)
        main_layout.addWidget(self.outlier_filter_bar)

        # ---------------------------------------------------------------------
        # 3. People Avatar Picker Strip
        # ---------------------------------------------------------------------
        self.avatar_strip = _PeopleAvatarPickerStrip(self)
        self.avatar_strip.person_selected.connect(self._on_avatar_strip_filtered)
        self.avatar_strip.rename_merge_requested.connect(self._on_rename_merge_person)
        self.avatar_strip.view_person_photos_requested.connect(self.view_person_photos_requested.emit)
        main_layout.addWidget(self.avatar_strip)

        # Active single-person filter banner (clear one-click reset to All People)
        self.filter_banner = QFrame(self)
        self.filter_banner.setObjectName("BatchFilterBanner")
        self.filter_banner.setStyleSheet(
            "QFrame#BatchFilterBanner { background-color: #EFF6FF; border-bottom: 1px solid #BFDBFE; }"
        )
        h_fbanner = QHBoxLayout(self.filter_banner)
        h_fbanner.setContentsMargins(14, 5, 14, 5)
        h_fbanner.setSpacing(10)
        self.lbl_filter_status = QLabel("", self.filter_banner)
        self.lbl_filter_status.setStyleSheet("color: #1E3A8A; font-size: 11px; font-weight: 600;")
        h_fbanner.addWidget(self.lbl_filter_status)
        self.btn_clear_filter = QPushButton("✕ Show All People", self.filter_banner)
        self.btn_clear_filter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_filter.setFixedHeight(22)
        self.btn_clear_filter.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #1D4ED8; border: 1px solid #93C5FD; "
            "border-radius: 11px; padding: 0px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background-color: #DBEAFE; border-color: #60A5FA; }"
        )
        self.btn_clear_filter.clicked.connect(lambda: self.filter_to_person(None))
        h_fbanner.addWidget(self.btn_clear_filter)
        h_fbanner.addStretch(1)
        self.filter_banner.setVisible(False)
        main_layout.addWidget(self.filter_banner)

        # ---------------------------------------------------------------------
        # 4. Scrollable Container for Group Sections
        # ---------------------------------------------------------------------
        from src.ui.theme_tokens import get_theme_tokens, scrollbar_qss

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.viewport().installEventFilter(self)
        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
        sb_qss = scrollbar_qss(is_dark=tok.is_dark, theme_name=tok.name)
        self.scroll_area.setStyleSheet(
            f"QScrollArea {{ border: none; background-color: {tok.bg_elevated}; }}\n" + sb_qss
        )

        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(16, 12, 16, 16)
        self.scroll_layout.setSpacing(12)

        self.lbl_empty_state = QLabel(self.scroll_content)
        self.lbl_empty_state.setAlignment(Qt.AlignCenter)
        self.lbl_empty_state.setStyleSheet(
            "color: #4A6585; font-family: 'Segoe UI'; font-size: 11pt; padding: 48px 24px;"
        )
        self.lbl_empty_state.setVisible(False)
        self.scroll_layout.addWidget(self.lbl_empty_state)
        self.scroll_layout.addStretch(1)

        self.scroll_area.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll_area, 1)

    def set_dark_mode(self, is_dark: bool) -> None:
        """Applies Dark Studio or standard light styling to BatchPeopleView."""
        self._is_dark = bool(is_dark)
        if is_dark:
            self.action_bar.setObjectName(self.action_bar.objectName() or 'BatchPeopleView_action_bar')
            self.action_bar.setStyleSheet("QWidget#" + self.action_bar.objectName() + " { " + ("background-color: #1B1E24; border-bottom: 1px solid #2D323B;") + " }")
            if hasattr(self, "lbl_sort"):
                self.lbl_sort.setStyleSheet("color: #CBD5E1; font-size: 11px; background: transparent;")
            if hasattr(self, "cmb_sort"):
                self.cmb_sort.setStyleSheet(
                    "QComboBox#cmbReviewSort { background-color: #252A34; color: #E2E8F0; border: 1px solid #3E4756; "
                    "border-radius: 3px; padding: 4px 8px; font-size: 11px; }"
                    "QComboBox#cmbReviewSort QAbstractItemView { background-color: #1F242D; color: #E2E8F0; "
                    "selection-background-color: #2563EB; selection-color: #FFFFFF; }"
                )
            if hasattr(self, "banner"):
                self.banner.setStyleSheet(
                    "QFrame { background-color: #1E2430; border-bottom: 1px solid #2E3646; padding: 4px; }"
                )
                self.lbl_banner_text.setStyleSheet("color: #CBD5E1; font-size: 11px; background: transparent;")
                self.chk_include_no_face.setStyleSheet("color: #CBD5E1; font-size: 11px; background: transparent;")
                if hasattr(self, "btn_dismiss_banner"):
                    self.btn_dismiss_banner.setStyleSheet(
                        "border: none; color: #94A3B8; background: transparent; font-size: 11px;"
                    )
            self.avatar_strip.set_dark_mode(True)
            if hasattr(self, "filter_banner"):
                self.filter_banner.setStyleSheet(
                    "QFrame#BatchFilterBanner { background-color: #172554; border-bottom: 1px solid #1E3A8A; }"
                )
                self.lbl_filter_status.setStyleSheet("color: #BFDBFE; font-size: 11px; font-weight: 600;")
                self.btn_clear_filter.setStyleSheet(
                    "QPushButton { background-color: #1E3A8A; color: #EFF6FF; border: 1px solid #3B82F6; "
                    "border-radius: 11px; padding: 0px 10px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background-color: #2563EB; border-color: #60A5FA; }"
                )
            from src.ui.theme_tokens import get_theme_tokens, scrollbar_qss

            tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=True)
            self.scroll_area.setStyleSheet(
                "QScrollArea { border: none; background-color: #121417; }\n"
                + scrollbar_qss(is_dark=True, theme_name=tok.name)
            )
            self.scroll_content.setObjectName(self.scroll_content.objectName() or 'BatchPeopleView_scroll_content')
            self.scroll_content.setStyleSheet("QWidget#" + self.scroll_content.objectName() + " { " + ("background-color: #121417;") + " }")
            self.lbl_empty_state.setStyleSheet(
                "color: #94A3B8; font-family: 'Segoe UI'; font-size: 11pt; padding: 48px 24px;"
            )
        else:
            self.action_bar.setObjectName(self.action_bar.objectName() or 'BatchPeopleView_action_bar')
            self.action_bar.setStyleSheet("QWidget#" + self.action_bar.objectName() + " { " + ("background-color: #F0F4F8; border-bottom: 1px solid #D0DBE5;") + " }")
            if hasattr(self, "lbl_sort"):
                self.lbl_sort.setStyleSheet("color: #334155; font-size: 11px; background: transparent;")
            if hasattr(self, "cmb_sort"):
                self.cmb_sort.setStyleSheet(
                    "QComboBox#cmbReviewSort { background-color: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; "
                    "border-radius: 3px; padding: 4px 8px; font-size: 11px; }"
                    "QComboBox#cmbReviewSort QAbstractItemView { background-color: #FFFFFF; color: #1E293B; "
                    "selection-background-color: #0078D4; selection-color: #FFFFFF; }"
                )
            if hasattr(self, "banner"):
                self.banner.setStyleSheet(
                    "QFrame { background-color: #FFF9DB; border-bottom: 1px solid #F5E79E; padding: 4px; }"
                )
                self.lbl_banner_text.setStyleSheet("color: #665200; font-size: 11px; background: transparent;")
                self.chk_include_no_face.setStyleSheet("color: #665200; font-size: 11px; background: transparent;")
                if hasattr(self, "btn_dismiss_banner"):
                    self.btn_dismiss_banner.setStyleSheet(
                        "border: none; color: #887000; background: transparent; font-size: 11px;"
                    )
            self.avatar_strip.set_dark_mode(False)
            if hasattr(self, "filter_banner"):
                self.filter_banner.setStyleSheet(
                    "QFrame#BatchFilterBanner { background-color: #EFF6FF; border-bottom: 1px solid #BFDBFE; }"
                )
                self.lbl_filter_status.setStyleSheet("color: #1E3A8A; font-size: 11px; font-weight: 600;")
                self.btn_clear_filter.setStyleSheet(
                    "QPushButton { background-color: #FFFFFF; color: #1D4ED8; border: 1px solid #93C5FD; "
                    "border-radius: 11px; padding: 0px 10px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background-color: #DBEAFE; border-color: #60A5FA; }"
                )
            from src.ui.theme_tokens import get_theme_tokens, scrollbar_qss

            tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=False)
            self.scroll_area.setStyleSheet(
                f"QScrollArea {{ border: none; background-color: {tok.bg_elevated}; }}\n"
                + scrollbar_qss(is_dark=False, theme_name=tok.name)
            )
            self.scroll_content.setStyleSheet("")
            self.lbl_empty_state.setStyleSheet(
                "color: #4A6585; font-family: 'Segoe UI'; font-size: 11pt; padding: 48px 24px;"
            )
        from src.ui.theme_tokens import get_theme_tokens, scrollbar_qss

        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=self._is_dark)
        self._apply_outlier_filter_bar_theme(tok)
        for sec in getattr(self, "_sections", {}).values():
            sec._theme_name = tok.name
            if hasattr(sec, "set_dark_mode"):
                sec.set_dark_mode(self._is_dark)

    def _apply_outlier_filter_bar_theme(self, tok: Any) -> None:
        if hasattr(self, "outlier_filter_bar") and self.outlier_filter_bar is not None:
            self.outlier_filter_bar.setStyleSheet(
                f"QFrame#OutlierFilterBar {{ background-color: {tok.bg_card}; border-bottom: 1px solid {tok.border_subtle}; }}"
            )
        if hasattr(self, "_outlier_filter_buttons"):
            pill_css = (
                f"QPushButton {{ background: {tok.bg_input}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; "
                f"border-radius: 11px; padding: 2px 10px; font-size: 11px; }}"
                f"QPushButton:hover {{ background: {tok.bg_hover}; border-color: {tok.accent}; }}"
                f"QPushButton:checked {{ background: {tok.accent}; color: {tok.text_on_accent}; border-color: {tok.accent}; font-weight: 600; }}"
            )
            for btn_f in self._outlier_filter_buttons.values():
                btn_f.setStyleSheet(pill_css)
        if hasattr(self, "btn_auto_clean_double") and self.btn_auto_clean_double is not None:
            if tok.is_dark:
                self.btn_auto_clean_double.setStyleSheet(
                    "QPushButton { background: #3B1F5E; color: #E9D5FF; border: 1px solid #9333EA; "
                    "border-radius: 12px; padding: 2px 12px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background: #4C287A; border-color: #A855F7; }"
                )
            else:
                self.btn_auto_clean_double.setStyleSheet(
                    "QPushButton { background: #F3E8FF; color: #6B21A8; border: 1px solid #C084FC; "
                    "border-radius: 12px; padding: 2px 12px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background: #E9D5FF; border-color: #9333EA; }"
                )

    def get_people_with_counts(self) -> list[tuple[str, int]]:
        try:
            conn = self.engine.catalog_conn()
            rows = conn.execute(
                "SELECT name, COALESCE(confirmed_count, 0) FROM people "
                "WHERE name IS NOT NULL AND TRIM(name) != '' "
                "ORDER BY COALESCE(confirmed_count, 0) DESC, name COLLATE NOCASE ASC;"
            ).fetchall()
            return [(str(r[0]), int(r[1] or 0)) for r in rows]
        except Exception:
            return []

    def apply_theme_mode(self, theme_name: str) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self.set_dark_mode(tok.is_dark)

    def card_size(self) -> int:
        return int(getattr(self, "_card_size", self.DEFAULT_CARD_SIZE))

    def _card_metrics(self, size_px: int | None = None) -> tuple[int, int, int]:
        w = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px if size_px is not None else self._card_size)))
        thumb_sz = max(72, w - 16)
        tile_h = thumb_sz + 22
        return w, tile_h, thumb_sz

    def set_card_size(self, size_px: int) -> None:
        clamped = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px)))
        if clamped != self._card_size:
            self._card_size = clamped
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/batch_people_thumb_size", clamped)
            self.card_size_changed.emit(clamped)
        tile_w, tile_h, thumb_sz = self._card_metrics(clamped)
        for sec in getattr(self, "_sections", {}).values():
            if hasattr(sec, "set_card_size"):
                sec.set_card_size(tile_w, tile_h, thumb_sz)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (
            hasattr(self, "scroll_area")
            and obj is self.scroll_area.viewport()
            and event.type() == QEvent.Type.Wheel
        ):
            we = event  # type: ignore[assignment]
            if hasattr(we, "modifiers") and (we.modifiers() & Qt.KeyboardModifier.ControlModifier):
                delta = we.angleDelta().y() if hasattr(we, "angleDelta") else 0
                if delta != 0:
                    step = 12 if delta > 0 else -12
                    self.set_card_size(self._card_size + step)
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def set_scan_progress(self, current: int, total: int) -> None:
        """Updates live face detection progress indicator in BatchPeopleView."""
        self._scan_current = current
        self._scan_total = total
        self._update_empty_state_label()

    def filter_to_person(self, person_id: int | None) -> None:
        """Filters BatchPeopleView to a specific person_id (or None for All)."""
        self.avatar_strip._active_person_id = person_id
        self._filter_person_id = person_id
        self._update_filter_banner()
        self.person_filter_changed.emit(person_id)
        self.refresh_suggestions()

    def _update_filter_banner(self, person_name: str | None = None) -> None:
        """Shows a clear active-filter bar when narrowed to a single person or Unnamed group."""
        if not hasattr(self, "filter_banner"):
            return
        pid = self._filter_person_id
        if pid is None:
            self.filter_banner.setVisible(False)
            return
        label_name = person_name
        if not label_name:
            if pid == -1:
                label_name = "Unnamed Faces"
            else:
                btn = self.avatar_strip._buttons.get(pid)
                if btn is not None and btn.toolTip():
                    label_name = btn.toolTip().split(" (")[0]
                else:
                    try:
                        row = self.engine.catalog_conn().execute(
                            "SELECT name FROM people WHERE id = ?;", (int(pid),)
                        ).fetchone()
                        label_name = str(row["name"]) if row and row["name"] else "Selected Person"
                    except Exception:
                        label_name = "Selected Person"
        self.lbl_filter_status.setText(f"Filtered to: {label_name}")
        self.filter_banner.setVisible(True)

    def set_use_ribbon_mode(self, use_ribbon: bool) -> None:
        """Shows or hides the internal action bar when ribbon has a dedicated contextual tab."""
        self._use_ribbon_mode = bool(use_ribbon)
        if hasattr(self, "action_bar"):
            self.action_bar.setVisible(not use_ribbon)

    def set_view_mode(self, mode: str) -> None:
        """Sets active view mode: 'suggestions', 'outliers', or 'boxless'."""
        if mode not in ("suggestions", "outliers", "boxless"):
            mode = "suggestions"
        if getattr(self, "_current_view_mode", "suggestions") == mode:
            return
        self._current_view_mode = mode
        self._cancel_pending_section_renders()
        if hasattr(self, "lbl_banner_text") and self.lbl_banner_text is not None:
            if mode == "outliers":
                self.lbl_banner_text.setText(
                    "⚠  Review Potential Outliers: These faces were tagged with a person but have low visual similarity to that person's other photos, closely resemble someone else, or appear more than once on the same photo (double-tagged). Confirm to keep or reject to unassign."
                )
            elif mode == "boxless":
                self.lbl_banner_text.setText(
                    "🔗  Missing Face Boxes: These photos have person tags that lack bounding boxes, and an unassigned face box was detected in the photo. Confirm to link the box to the person."
                )
            else:
                self.lbl_banner_text.setText(
                    "ℹ  As you act on these suggestions, the faces will be removed from the list below, and the confirmed faces will be tagged in your photos."
                )
        if hasattr(self, "chk_include_no_face") and self.chk_include_no_face is not None:
            self.chk_include_no_face.setVisible(mode == "outliers")
        if hasattr(self, "outlier_filter_bar") and self.outlier_filter_bar is not None:
            self.outlier_filter_bar.setVisible(mode == "outliers")
            if mode != "outliers":
                self._active_outlier_filter = "all"
        if hasattr(self, "btn_confirm"):
            if mode == "outliers":
                self.btn_confirm.setText("✓ Keep (Enter)")
                self.btn_reject.setText("✕ Remove Tag (Del)")
            elif mode == "boxless":
                self.btn_confirm.setText("✓ Link Box (Enter)")
                self.btn_reject.setText("✕ Skip (Del)")
            else:
                self.btn_confirm.setText("✓ Confirm (Enter)")
                self.btn_reject.setText("✕ Not this person (Del)")
        self.refresh_suggestions(debounce=("PYTEST_CURRENT_TEST" not in os.environ))
        self._on_selection_changed()

    def _update_empty_state_label(self) -> None:
        has_visible_sections = any(not sec.isHidden() for sec in self._sections.values())
        if has_visible_sections:
            self.lbl_empty_state.setVisible(False)
            return
        self.lbl_empty_state.setVisible(True)
        if self._current_view_mode == "outliers":
            self.lbl_empty_state.setText(
                "✓ No face tag outliers found!\n\nAll confirmed face tags match their person models closely."
            )
        elif self._current_view_mode == "boxless":
            self.lbl_empty_state.setText(
                "✓ No missing face boxes found!\n\nAll person tags either have bounding boxes or have no unassigned detected faces."
            )
        elif self._current_view_mode == "suggestions" and getattr(self, "_inflight_refresh_workers", None):
            self.lbl_empty_state.setText("Loading face suggestions…")
        elif self._scan_total > 0 and self._scan_current < self._scan_total:
            self.lbl_empty_state.setText(
                f"Finding people in your photos... ({self._scan_current:,} of {self._scan_total:,} photos scanned)\n\n"
                "Detected face suggestions will appear here automatically as scanning progresses."
            )
        elif self._filter_person_id is not None:
            self.lbl_empty_state.setText(
                "No pending face suggestions for this person right now.\n\n"
                "Click '✕ Show All People' above to view pending suggestions for everyone else."
            )
        else:
            self.lbl_empty_state.setText(
                "No pending face suggestions right now.\n\n"
                "Tip: Tag a few faces manually in your photos using 'People tag', or make sure 'Find people in your photos' is enabled in Options."
            )

    def _on_toggle_tagged_clicked(self) -> None:
        self._show_tagged_faces = self.btn_toggle_tagged.isChecked()
        self.btn_toggle_tagged.setText("Hide tagged faces" if self._show_tagged_faces else "Show tagged faces")
        self.refresh_suggestions()

    # -------------------------------------------------------------------------
    # Data Loading & Section Population
    # -------------------------------------------------------------------------
    def _mark_user_tagging_activity(self) -> None:
        """Records user tagging interaction so background-scan refreshes coalesce until idle."""
        self._last_user_action_ts = time.monotonic()

    def _has_inflight_rematch(self) -> bool:
        return bool(
            getattr(self, "_rematch_running", False)
            or getattr(self, "_inflight_rematch_workers", None)
            or getattr(self, "_rematch_pending_score", None) is not None
        )

    def _auto_refresh_defer_ms(self) -> int | None:
        """Returns defer delay in ms if a rematch worker is in flight or user was recently active."""
        if self._has_inflight_rematch():
            return 300
        last_ts = float(getattr(self, "_last_user_action_ts", 0.0))
        if last_ts > 0.0:
            elapsed = time.monotonic() - last_ts
            if elapsed < self._idle_coalesce_seconds:
                return max(200, int((self._idle_coalesce_seconds - elapsed) * 1000) + 50)
        return None

    def _on_idle_coalesce_timeout(self) -> None:
        defer_ms = self._auto_refresh_defer_ms()
        if defer_ms is not None:
            self._idle_coalesce_timer.start(defer_ms)
            return
        deferred = getattr(self, "_deferred_async_payload", None)
        self._deferred_async_payload = None
        pending = bool(getattr(self, "_pending_idle_refresh", False))
        self._pending_idle_refresh = False
        if pending:
            self._do_refresh_suggestions()
        elif deferred is not None:
            gen, payload = deferred
            if gen == self._refresh_gen:
                self._apply_suggestions_payload(payload)

    def refresh_suggestions(self, debounce: bool = False, *, async_load: bool | None = None) -> None:
        """Reloads unassigned face suggestions from catalog.db and updates UI (optionally debounced)."""
        if debounce:
            defer_ms = self._auto_refresh_defer_ms()
            if defer_ms is not None:
                self._pending_idle_refresh = True
                self._idle_coalesce_timer.start(defer_ms)
                return
            self._refresh_timer.start()
        else:
            self._refresh_timer.stop()
            self._idle_coalesce_timer.stop()
            self._pending_idle_refresh = False
            self._deferred_async_payload = None
            self._do_refresh_suggestions(async_load=async_load)

    @staticmethod
    def _outlier_category(rec: FaceCardRecord | dict[str, Any]) -> str:
        reason = str(rec.get("outlier_reason", "") if isinstance(rec, dict) else (getattr(rec, "outlier_reason", "") or ""))
        if "Looks like" in reason:
            return "swap"
        if "No face" in reason:
            return "no_face"
        if "Double" in reason:
            return "double_tagged"
        return "low_match"

    def _set_outlier_filter(self, filter_key: str) -> None:
        if filter_key not in ("all", "swap", "low_match", "double_tagged", "no_face"):
            filter_key = "all"
        if self._active_outlier_filter == filter_key:
            return
        self._active_outlier_filter = filter_key
        btn = self._outlier_filter_buttons.get(filter_key)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        self._do_refresh_suggestions()

    def _query_double_tagged_outliers(
        self,
        person_id: int | None = None,
        existing_face_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Return confirmed face tags where the same person is tagged >1 time in the same photo, with IoU."""
        try:
            conn = self.repo.engine.catalog_conn()
        except Exception:
            return []
        priv_clause = (
            self.repo._private_folder_clause("f")
            if hasattr(self.repo, "_private_folder_clause")
            else "1=1"
        )
        params: list[Any] = []
        person_clause = ""
        if person_id is not None:
            person_clause = "AND mp.person_id = ?"
            params.append(int(person_id))
        sql = f"""
            SELECT mp.id AS id, mp.id AS face_id, mp.media_id, mp.person_id,
                   p.name AS person_name, mp.rect_x, mp.rect_y, mp.rect_w, mp.rect_h,
                   COALESCE(mp.similarity_score, 0.0) AS confidence,
                   CASE WHEN mp.embedding IS NOT NULL THEN 1 ELSE 0 END AS has_emb,
                   m.filename, f.path AS folder_path
            FROM media_people mp
            JOIN people p ON p.id = mp.person_id
            JOIN media m ON m.id = mp.media_id
            JOIN folders f ON f.id = m.folder_id
            WHERE mp.state = 1
              AND COALESCE(m.is_missing, 0) = 0
              AND {priv_clause}
              {person_clause}
              AND (mp.media_id, mp.person_id) IN (
                  SELECT media_id, person_id
                  FROM media_people
                  WHERE state = 1
                  GROUP BY media_id, person_id
                  HAVING COUNT(*) > 1
              )
            ORDER BY mp.person_id, mp.media_id DESC, confidence DESC, mp.id ASC
            LIMIT 2000;
        """
        grouped: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for fr in conn.execute(sql, tuple(params)).fetchall():
            key = (int(fr["media_id"]), int(fr["person_id"]))
            grouped.setdefault(key, []).append(
                {
                    "id": int(fr["face_id"]),
                    "face_id": int(fr["face_id"]),
                    "media_id": key[0],
                    "person_id": key[1],
                    "person_name": str(fr["person_name"]),
                    "rect_x": float(fr["rect_x"] or 0.0),
                    "rect_y": float(fr["rect_y"] or 0.0),
                    "rect_w": float(fr["rect_w"] or 0.0),
                    "rect_h": float(fr["rect_h"] or 0.0),
                    "confidence": float(fr["confidence"] or 0.0),
                    "has_embedding": bool(fr["has_emb"]),
                    "filename": str(fr["filename"]),
                    "folder_path": str(fr["folder_path"]),
                }
            )

        skip = existing_face_ids or set()
        out: list[dict[str, Any]] = []
        for grp in grouped.values():
            # Only surface duplicate pair/cluster while at least one tag is unverified (< 0.99)
            if not any(r["confidence"] < 0.99 for r in grp):
                continue
            for row in grp:
                if row["face_id"] in skip:
                    continue
                if row["confidence"] >= 0.99 and sum(1 for x in grp if x["confidence"] < 0.99) == 1:
                    # Only include unverified duplicate unless multiple unverified exist
                    continue
                my_rect = (row["rect_x"], row["rect_y"], row["rect_w"], row["rect_h"])
                siblings = [o for o in grp if o["face_id"] != row["face_id"]]
                sib_rects = tuple(
                    (o["rect_x"], o["rect_y"], o["rect_w"], o["rect_h"]) for o in siblings
                )
                sib_ids = tuple(int(o["face_id"]) for o in siblings)
                max_iou = max((_box_iou(my_rect, sr) for sr in sib_rects), default=0.0)
                reason = (
                    f"Double-tagged (Overlap {int(round(max_iou * 100))}%)"
                    if max_iou >= 0.70
                    else "Double-tagged in photo"
                )
                row["outlier_reason"] = reason
                row["double_tag_overlap_iou"] = float(max_iou)
                row["sibling_face_ids"] = sib_ids
                row["sibling_rects"] = sib_rects
                out.append(row)
        return out

    def _find_overlapping_duplicate_pairs(
        self, records: Sequence[FaceCardRecord]
    ) -> list[tuple[FaceCardRecord, list[FaceCardRecord]]]:
        """Group overlapping (IoU >= 0.70) double-tagged records into (keeper, duplicates_to_drop)."""
        by_photo_person: dict[tuple[int, int], list[FaceCardRecord]] = {}
        for r in records:
            if r.suggested_person_id is None or "Double" not in str(r.outlier_reason or ""):
                continue
            by_photo_person.setdefault((r.media_id, int(r.suggested_person_id)), []).append(r)

        plan: list[tuple[FaceCardRecord, list[FaceCardRecord]]] = []
        for grp in by_photo_person.values():
            if len(grp) < 2:
                continue
            ranked = sorted(
                grp,
                key=lambda x: (int(x.has_embedding), float(x.confidence), x.rect_w * x.rect_h, -x.face_id),
                reverse=True,
            )
            dropped_ids: set[int] = set()
            for idx, keeper in enumerate(ranked):
                if keeper.face_id in dropped_ids:
                    continue
                k_rect = (keeper.rect_x, keeper.rect_y, keeper.rect_w, keeper.rect_h)
                dups: list[FaceCardRecord] = []
                for other in ranked[idx + 1 :]:
                    if other.face_id in dropped_ids:
                        continue
                    o_rect = (other.rect_x, other.rect_y, other.rect_w, other.rect_h)
                    if _box_iou(k_rect, o_rect) >= 0.70:
                        dups.append(other)
                        dropped_ids.add(other.face_id)
                if dups:
                    plan.append((keeper, dups))
        return plan

    def _auto_clean_overlapping_double_tags(self) -> int:
        """Auto-remove overlapping (IoU >= 0.70) double-tagged boxes, keeping best confidence."""
        source = getattr(self, "_all_outliers_unfiltered", None) or self._all_records
        plan = self._find_overlapping_duplicate_pairs(source)
        if not plan:
            return 0
        drop_cnt = sum(len(dups) for _, dups in plan)
        if "PYTEST_CURRENT_TEST" not in os.environ and not getattr(self, "_auto_confirm_clean", False):
            resp = QMessageBox.question(
                self,
                "Auto-Clean Overlapping Duplicates",
                f"Remove {drop_cnt} redundant overlapping face box(es) (IoU >= 70%), keeping the "
                "highest-confidence tag on each photo?\n\nNon-overlapping boxes will be kept for manual review.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if resp != QMessageBox.StandardButton.Yes:
                return 0

        dropped_fids: list[int] = []
        for keeper, dups in plan:
            try:
                self.repo.verify_face_tag(keeper.face_id)
                for dup in dups:
                    self.repo.unassign_face_person(dup.face_id, dup.suggested_person_id)
                    dropped_fids.append(dup.face_id)
            except Exception as exc:
                logger.warning("Failed auto-cleaning double tag on media %d: %s", keeper.media_id, exc)
        if dropped_fids:
            self.faces_rejected.emit(dropped_fids)
            self.refresh_suggestions(debounce=False)
        return len(dropped_fids)

    def _sync_outlier_filter_bar(self, records: Sequence[FaceCardRecord], inc_no_face: bool) -> None:
        if not hasattr(self, "outlier_filter_bar"):
            return
        counts = {"swap": 0, "low_match": 0, "double_tagged": 0, "no_face": 0}
        for r in records:
            counts[self._outlier_category(r)] += 1
        total = len(records)
        labels = {
            "all": f"All ({total})",
            "swap": f"Wrong person ⇄ ({counts['swap']})",
            "low_match": f"Low match ({counts['low_match']})",
            "double_tagged": f"Double-tagged ({counts['double_tagged']})",
            "no_face": f"No face ({counts['no_face']})",
        }
        for k, btn in self._outlier_filter_buttons.items():
            btn.setText(labels[k])
            if k == "no_face":
                btn.setVisible(inc_no_face or counts["no_face"] > 0)
        has_overlap_dups = bool(self._find_overlapping_duplicate_pairs(records))
        self.btn_auto_clean_double.setVisible(has_overlap_dups)

    def _on_sort_changed(self, _idx: int = -1) -> None:
        key = str(self.cmb_sort.currentData() or "count_desc")
        self._sort_mode = key
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("people/review_sort", key)
        self.refresh_suggestions(debounce=False)

    def _sort_person_ids(
        self,
        person_names: dict[int, str],
        person_counts: dict[int, int],
    ) -> list[int]:
        mode = getattr(self, "_sort_mode", "count_desc")
        pids = list(person_names.keys())
        if mode == "count_asc":
            return sorted(pids, key=lambda pid: (person_counts.get(pid, 0), person_names[pid].lower()))
        if mode == "name_asc":
            return sorted(pids, key=lambda pid: (person_names[pid].lower(), -person_counts.get(pid, 0)))
        if mode == "name_desc":
            return sorted(pids, key=lambda pid: (person_names[pid].lower(), person_counts.get(pid, 0)), reverse=True)
        return sorted(pids, key=lambda pid: (-person_counts.get(pid, 0), person_names[pid].lower()))

    def _do_refresh_suggestions(self, *, async_load: bool | None = None) -> None:
        """Internal execution of suggestion reload (off-thread with generation token for suggestions mode)."""
        mode = getattr(self, "_current_view_mode", "suggestions")
        if mode == "suggestions":
            use_async = async_load if async_load is not None else ("PYTEST_CURRENT_TEST" not in os.environ)
            self._refresh_gen = int(getattr(self, "_refresh_gen", 0)) + 1
            gen = self._refresh_gen
            conf_thresh = float(getattr(self, "_min_confidence_threshold", 0.52))
            filter_pid = self._filter_person_id
            show_tagged = bool(getattr(self, "_show_tagged_faces", False))
            if use_async:
                sig = _SuggestionsFetchSignals(self)
                worker = _SuggestionsFetchWorker(self.repo, gen, conf_thresh, filter_pid, show_tagged, sig)
                self._inflight_refresh_workers.add(worker)

                def _on_ready(g: int, payload: Any, _w: QRunnable = worker, _s: _SuggestionsFetchSignals = sig) -> None:
                    self._inflight_refresh_workers.discard(_w)
                    _s.deleteLater()
                    if payload is None or g != self._refresh_gen or self._current_view_mode != "suggestions":
                        self._update_empty_state_label()
                        return
                    defer_ms = self._auto_refresh_defer_ms()
                    if defer_ms is not None:
                        self._deferred_async_payload = (g, payload)
                        self._idle_coalesce_timer.start(defer_ms)
                        return
                    self._apply_suggestions_payload(payload)

                sig.ready.connect(_on_ready, Qt.ConnectionType.QueuedConnection)
                self._refresh_pool.start(worker)
                return

            payload = self._fetch_suggestions_payload(
                conf_thresh=conf_thresh,
                filter_person_id=filter_pid,
                show_tagged=show_tagged,
            )
            self._apply_suggestions_payload(payload)
            return

        if mode == "outliers":
            target_pid = None if (self._filter_person_id is None or self._filter_person_id == -1) else self._filter_person_id
            inc_no_face = getattr(self, "chk_include_no_face", None) is not None and self.chk_include_no_face.isChecked()
            raw_rows = self.repo.get_face_tag_outliers(
                min_similarity_threshold=0.38,
                limit=1000,
                include_no_face_boxes=inc_no_face,
            )
            if target_pid is not None:
                raw_rows = [r for r in raw_rows if r.get("person_id") == target_pid]
            seen_fids = {int(r["id"]) for r in raw_rows}
            raw_rows.extend(self._query_double_tagged_outliers(target_pid, seen_fids))
            unfiltered = [
                FaceCardRecord(
                    face_id=int(r["id"]),
                    media_id=int(r["media_id"]),
                    suggested_person_id=int(r.get("person_id")) if r.get("person_id") is not None else None,
                    suggested_name=str(r.get("person_name") or ""),
                    confidence=float(r.get("confidence") or 0.0),
                    rect_x=float(r["rect_x"]),
                    rect_y=float(r["rect_y"]),
                    rect_w=float(r["rect_w"]),
                    rect_h=float(r["rect_h"]),
                    filename=str(r["filename"]),
                    folder_path=str(r["folder_path"]),
                    is_confirmed=True,
                    outlier_reason=str(r.get("outlier_reason") or "Outlier"),
                    swap_person_id=int(r["swap_person_id"]) if r.get("swap_person_id") else None,
                    swap_person_name=str(r["swap_person_name"]) if r.get("swap_person_name") else None,
                    double_tag_overlap_iou=float(r.get("double_tag_overlap_iou") or 0.0),
                    sibling_face_ids=tuple(r.get("sibling_face_ids") or ()),
                    sibling_rects=tuple(r.get("sibling_rects") or ()),
                    has_embedding=bool(r.get("has_embedding", False)),
                )
                for r in raw_rows
            ]
            self._all_outliers_unfiltered = unfiltered
            self._sync_outlier_filter_bar(unfiltered, inc_no_face)
            active_f = getattr(self, "_active_outlier_filter", "all")
            filtered = (
                [r for r in unfiltered if self._outlier_category(r) == active_f]
                if active_f != "all"
                else list(unfiltered)
            )
            if active_f == "double_tagged":
                filtered.sort(
                    key=lambda r: (r.suggested_person_id or 0, -r.media_id, -r.confidence, r.face_id)
                )
            self._all_records = filtered
        elif mode == "boxless":
            raw_rows = self.repo.get_boxless_people_matches(limit=1000)
            if self._filter_person_id is not None and self._filter_person_id != -1:
                raw_rows = [r for r in raw_rows if r.get("person_id") == self._filter_person_id]
            self._all_records = [
                FaceCardRecord(
                    face_id=int(r["face_id"]),
                    media_id=int(r["media_id"]),
                    suggested_person_id=int(r["person_id"]),
                    suggested_name=str(r["person_name"]),
                    confidence=float(r.get("confidence") or 0.88),
                    rect_x=float(r["rect_x"]),
                    rect_y=float(r["rect_y"]),
                    rect_w=float(r["rect_w"]),
                    rect_h=float(r["rect_h"]),
                    filename=str(r["filename"]),
                    folder_path=str(r["folder_path"]),
                    is_confirmed=False,
                    boxless_id=int(r["boxless_id"]),
                    is_boxless_match=True,
                )
                for r in raw_rows
            ]
        else:
            return

        # Group records by suggested_person_id (outliers / boxless modes)
        grouped: dict[int | None, list[FaceCardRecord]] = {}
        person_names: dict[int, str] = {}
        person_thumbs: dict[int, bytes | None] = {}

        for rec in self._all_records:
            pid = rec.suggested_person_id
            if pid not in grouped:
                grouped[pid] = []
            grouped[pid].append(rec)
            if pid is not None and rec.suggested_name:
                person_names[pid] = rec.suggested_name

        # Query confirmed counts and avatar blobs for each person
        conn = self.engine.catalog_conn()
        confirmed_counts: dict[int, int] = {}
        if person_names:
            p_rows = conn.execute(
                f"SELECT id, name, confirmed_count, thumbnail_blob FROM people WHERE id IN ({','.join('?' for _ in person_names)});"
                , list(person_names.keys())
            ).fetchall()
            for r in p_rows:
                confirmed_counts[int(r["id"])] = int(r["confirmed_count"] or 0)
                person_thumbs[int(r["id"])] = bytes(r["thumbnail_blob"]) if r["thumbnail_blob"] else None

        # Sort named people according to active sort option
        person_counts: dict[int, int] = {}
        for pid in person_names:
            if mode == "outliers":
                person_counts[pid] = len([r for r in grouped.get(pid, []) if getattr(r, "outlier_reason", None)])
            elif mode == "boxless":
                person_counts[pid] = len([r for r in grouped.get(pid, []) if getattr(r, "is_boxless_match", False)])
            else:
                person_counts[pid] = len([r for r in grouped.get(pid, []) if not r.is_confirmed])

        ordered_pids = self._sort_person_ids(person_names, person_counts)

        # Populate Avatar Picker Strip
        picker_data: list[tuple[int | None, str, int, bytes | None]] = []
        for pid in ordered_pids:
            picker_data.append((pid, person_names[pid], person_counts.get(pid, 0), person_thumbs.get(pid)))

        if None in grouped and grouped[None]:
            unnamed_cnt = len([r for r in grouped[None] if not r.is_confirmed])
            picker_data.append((None, "Unnamed", unnamed_cnt, None))

        inc_no_face = (
            getattr(self, "chk_include_no_face", None) is not None
            and self.chk_include_no_face.isChecked()
        )
        if self._filter_person_id is None:
            visible_records = self._all_records
        elif self._filter_person_id == -1:
            visible_records = [r for r in self._all_records if r.suggested_person_id is None]
        else:
            visible_records = [r for r in self._all_records if r.suggested_person_id == self._filter_person_id]

        strip_sig = (
            mode,
            self._sort_mode,
            tuple((pid, p_name, cnt) for pid, p_name, cnt, _ in picker_data),
        )
        section_sig = (
            mode,
            self._sort_mode,
            self._filter_person_id,
            getattr(self, "_active_outlier_filter", "all"),
            bool(getattr(self, "_show_tagged_faces", False)),
            bool(inc_no_face),
            tuple(
                (
                    pid,
                    person_names.get(pid, ""),
                    confirmed_counts.get(pid, 0),
                )
                for pid in ordered_pids
                if any(r.suggested_person_id == pid for r in visible_records)
            ),
            tuple(
                (
                    r.face_id,
                    r.suggested_person_id,
                    r.is_confirmed,
                    r.outlier_reason,
                    r.is_boxless_match,
                )
                for r in visible_records
            ),
        )
        render_sig = (strip_sig, section_sig)
        if render_sig == getattr(self, "_last_render_signature", None):
            self._update_empty_state_label()
            return
        self._last_render_signature = render_sig

        self.avatar_strip.populate(picker_data, mode=mode)
        if section_sig == getattr(self, "_last_section_signature", None) and self._sections:
            self._update_empty_state_label()
            return
        self._last_section_signature = section_sig

        v_scroll = self.scroll_area.verticalScrollBar().value() if hasattr(self, "scroll_area") else 0
        self.scroll_content.setUpdatesEnabled(False)
        try:
            # Clear existing section widgets immediately so layout ordering stays exact
            for sec in self._sections.values():
                self.scroll_layout.removeWidget(sec)
                sec.cleanup()
            self._sections.clear()
            self._sections_filtered_at_build = self._filter_person_id

            # 1. Populate Named Person Sections in chosen sort order
            named_grouped = {pid: recs for pid, recs in grouped.items() if pid is not None}
            for pid in ordered_pids:
                records = named_grouped.get(pid)
                if not records:
                    continue
                if self._filter_person_id is not None:
                    target_pid = None if self._filter_person_id == -1 else self._filter_person_id
                    if pid != target_pid:
                        continue

                p_name = person_names.get(pid, "Unnamed")
                conf_cnt = confirmed_counts.get(pid, 0)

                sec = _PersonGroupSectionWidget(
                    person_id=pid,
                    person_name=p_name,
                    confirmed_count=conf_cnt,
                    records=records,
                    thumb_repo=self.thumb_repo,
                    pixmap_cache=self.pixmap_cache,
                    parent=self.scroll_content,
                    owner_view=self,
                )
                sec.confirm_all_requested.connect(self._on_section_confirm_all)
                sec.confirm_faces_requested.connect(self._on_section_confirm_faces)
                sec.reject_faces_requested.connect(self._on_section_reject_faces)
                sec.not_a_face_requested.connect(self._on_section_not_a_face)
                sec.ignore_faces_requested.connect(self._on_section_ignore_faces)
                sec.tag_as_requested.connect(self._on_section_tag_as)
                sec.rename_merge_requested.connect(self._on_rename_merge_person)
                sec.view_person_photos_requested.connect(self.view_person_photos_requested.emit)
                sec.open_media_requested.connect(self._on_section_open_media_sender)
                sec.preview_requested.connect(self._open_quick_preview_sender)
                sec.delegate.missing_thumb_requested.connect(self._queue_missing_thumb_backfill)
                sec.list_view.selectionModel().selectionChanged.connect(self._on_section_selection_changed)

                sec._theme_name = getattr(self, "_theme_name", None)
                sec.set_dark_mode(bool(getattr(self, "_is_dark", False)))
                sec.set_card_size(*self._card_metrics())
                idx = max(0, self.scroll_layout.count() - 1)
                self.scroll_layout.insertWidget(idx, sec)
                sec.show()
                self._sections[pid] = sec

            # 2. Cluster and Populate Unnamed Face Sections
            unnamed_records = grouped.get(None, [])
            if unnamed_records and (self._filter_person_id is None or self._filter_person_id == -1):
                unnamed_fids = [r.face_id for r in unnamed_records]
                fid_to_rec = {r.face_id: r for r in unnamed_records}
                valid_fids: list[int] = []
                emb_list: list[np.ndarray] = []

                for chunk_start in range(0, len(unnamed_fids), 500):
                    chunk = unnamed_fids[chunk_start : chunk_start + 500]
                    rows = conn.execute(
                        f"SELECT id, embedding FROM media_people WHERE id IN ({','.join('?' for _ in chunk)}) AND embedding IS NOT NULL;",
                        chunk,
                    ).fetchall()
                    for row in rows:
                        raw_emb = bytes(row["embedding"]) if row["embedding"] else None
                        if raw_emb and len(raw_emb) >= 1024:
                            valid_fids.append(int(row["id"]))
                            emb_list.append(deserialize_embedding(raw_emb))

                unnamed_sections: list[tuple[str, list[FaceCardRecord]]] = []
                if len(valid_fids) >= 3 and len(emb_list) >= 3:
                    clusters = FaceVectorMatcher.cluster_unnamed_faces(
                        valid_fids, np.stack(emb_list, axis=0), sim_threshold=0.58, min_cluster_size=4
                    )
                    assigned_unnamed_fids = set()
                    # Sort clusters by face count (largest first) and keep top 20 significant clusters
                    sorted_clusters = sorted(
                        [(k, v) for k, v in clusters.items() if k != "Other Unnamed Faces"],
                        key=lambda x: len(x[1]),
                        reverse=True,
                    )
                    for idx, (_, c_fids) in enumerate(sorted_clusters[:20], 1):
                        c_recs = [fid_to_rec[fid] for fid in c_fids if fid in fid_to_rec]
                        assigned_unnamed_fids.update(c_fids)
                        if c_recs:
                            unnamed_sections.append((f"Unknown Person #{idx}", c_recs))

                    remaining_fids = [fid for fid in unnamed_fids if fid not in assigned_unnamed_fids]
                    if remaining_fids:
                        rem_recs = [fid_to_rec[fid] for fid in remaining_fids]
                        unnamed_sections.append(("Other Unnamed Faces", rem_recs))
                else:
                    unnamed_sections.append(("Other Unnamed Faces", unnamed_records))

                for cluster_name, records in unnamed_sections:
                    sec_key = None if cluster_name in ("Unnamed Faces", "Other Unnamed Faces") else cluster_name
                    sec = _PersonGroupSectionWidget(
                        person_id=None,
                        person_name=cluster_name,
                        confirmed_count=0,
                        records=records,
                        thumb_repo=self.thumb_repo,
                        pixmap_cache=self.pixmap_cache,
                        parent=self.scroll_content,
                        owner_view=self,
                    )
                    sec.name_cluster_requested.connect(self._on_section_name_cluster)
                    sec.confirm_all_requested.connect(self._on_section_confirm_all)
                    sec.confirm_faces_requested.connect(self._on_section_confirm_faces)
                    sec.reject_faces_requested.connect(self._on_section_reject_faces)
                    sec.not_a_face_requested.connect(self._on_section_not_a_face)
                    sec.ignore_faces_requested.connect(self._on_section_ignore_faces)
                    sec.tag_as_requested.connect(self._on_section_tag_as)
                    sec.open_media_requested.connect(self._on_section_open_media_sender)
                    sec.preview_requested.connect(self._open_quick_preview_sender)
                    sec.delegate.missing_thumb_requested.connect(self._queue_missing_thumb_backfill)
                    sec.list_view.selectionModel().selectionChanged.connect(self._on_section_selection_changed)

                    sec._theme_name = getattr(self, "_theme_name", None)
                    sec.set_dark_mode(bool(getattr(self, "_is_dark", False)))
                    sec.set_card_size(*self._card_metrics())
                    idx = max(0, self.scroll_layout.count() - 1)
                    self.scroll_layout.insertWidget(idx, sec)
                    sec.show()
                    self._sections[sec_key] = sec

            self._update_empty_state_label()
            self._update_filter_banner(
                person_names.get(self._filter_person_id) if self._filter_person_id not in (None, -1) else None
            )
        finally:
            self.scroll_content.setUpdatesEnabled(True)
        if v_scroll > 0 and hasattr(self, "scroll_area"):
            self.scroll_area.verticalScrollBar().setValue(v_scroll)

    def _fetch_suggestions_payload(
        self,
        *,
        conf_thresh: float,
        filter_person_id: int | None,
        show_tagged: bool,
    ) -> dict[str, Any]:
        return self._fetch_suggestions_payload_from_repo(
            self.repo,
            conf_thresh=conf_thresh,
            filter_person_id=filter_person_id,
            show_tagged=show_tagged,
        )

    @staticmethod
    def _fetch_suggestions_payload_from_repo(
        repo: CatalogRepository,
        *,
        conf_thresh: float,
        filter_person_id: int | None,
        show_tagged: bool,
    ) -> dict[str, Any]:
        """Thread-safe DB fetch and unnamed clustering for suggestions mode."""
        raw_rows = repo.get_pending_face_suggestions(limit=5000, min_confidence=conf_thresh, include_unnamed=True)
        if filter_person_id is not None and filter_person_id != -1:
            seen_ids = {int(r["id"]) for r in raw_rows}
            person_rows = repo.get_pending_face_suggestions(
                limit=5000, min_confidence=0.0, person_id=filter_person_id
            )
            for pr in person_rows:
                if int(pr["id"]) not in seen_ids:
                    raw_rows.append(pr)
                    seen_ids.add(int(pr["id"]))
        if show_tagged:
            target_pid = None if (filter_person_id is None or filter_person_id == -1) else filter_person_id
            confirmed_rows = repo.get_confirmed_faces(limit=5000, person_id=target_pid)
        else:
            confirmed_rows = []

        all_records = [
            FaceCardRecord(
                face_id=int(r["id"]),
                media_id=int(r["media_id"]),
                suggested_person_id=int(r["suggested_person_id"]) if r.get("suggested_person_id") is not None else None,
                suggested_name=str(r["suggested_name"]) if r.get("suggested_name") else None,
                confidence=float(r.get("confidence") or 0.0),
                rect_x=float(r["rect_x"]),
                rect_y=float(r["rect_y"]),
                rect_w=float(r["rect_w"]),
                rect_h=float(r["rect_h"]),
                filename=str(r["filename"]),
                folder_path=str(r["folder_path"]),
                is_confirmed=bool(r.get("is_confirmed", False)),
            )
            for r in (raw_rows + confirmed_rows)
        ]

        grouped: dict[int | None, list[FaceCardRecord]] = {}
        person_names: dict[int, str] = {}
        person_thumbs: dict[int, bytes | None] = {}
        for rec in all_records:
            pid = rec.suggested_person_id
            grouped.setdefault(pid, []).append(rec)
            if pid is not None and rec.suggested_name:
                person_names[pid] = rec.suggested_name

        conn = repo.engine.catalog_conn()
        confirmed_counts: dict[int, int] = {}
        if person_names:
            p_rows = conn.execute(
                f"SELECT id, name, confirmed_count, thumbnail_blob FROM people WHERE id IN ({','.join('?' for _ in person_names)});",
                list(person_names.keys()),
            ).fetchall()
            for r in p_rows:
                confirmed_counts[int(r["id"])] = int(r["confirmed_count"] or 0)
                person_thumbs[int(r["id"])] = bytes(r["thumbnail_blob"]) if r["thumbnail_blob"] else None

        unnamed_sections: list[tuple[str, list[FaceCardRecord]]] = []
        unnamed_records = grouped.get(None, [])
        if unnamed_records and (filter_person_id is None or filter_person_id == -1):
            unnamed_fids = [r.face_id for r in unnamed_records]
            fid_to_rec = {r.face_id: r for r in unnamed_records}
            valid_fids: list[int] = []
            emb_list: list[np.ndarray] = []
            for chunk_start in range(0, len(unnamed_fids), 500):
                chunk = unnamed_fids[chunk_start : chunk_start + 500]
                rows = conn.execute(
                    f"SELECT id, embedding FROM media_people WHERE id IN ({','.join('?' for _ in chunk)}) AND embedding IS NOT NULL;",
                    chunk,
                ).fetchall()
                for row in rows:
                    raw_emb = bytes(row["embedding"]) if row["embedding"] else None
                    if raw_emb and len(raw_emb) >= 1024:
                        valid_fids.append(int(row["id"]))
                        emb_list.append(deserialize_embedding(raw_emb))
            if len(valid_fids) >= 3 and len(emb_list) >= 3:
                clusters = FaceVectorMatcher.cluster_unnamed_faces(
                    valid_fids, np.stack(emb_list, axis=0), sim_threshold=0.58, min_cluster_size=4
                )
                assigned_unnamed_fids: set[int] = set()
                sorted_clusters = sorted(
                    [(k, v) for k, v in clusters.items() if k != "Other Unnamed Faces"],
                    key=lambda x: len(x[1]),
                    reverse=True,
                )
                for idx, (_, c_fids) in enumerate(sorted_clusters[:20], 1):
                    c_recs = [fid_to_rec[fid] for fid in c_fids if fid in fid_to_rec]
                    assigned_unnamed_fids.update(c_fids)
                    if c_recs:
                        unnamed_sections.append((f"Unknown Person #{idx}", c_recs))
                remaining_fids = [fid for fid in unnamed_fids if fid not in assigned_unnamed_fids]
                if remaining_fids:
                    unnamed_sections.append(("Other Unnamed Faces", [fid_to_rec[fid] for fid in remaining_fids]))
            else:
                unnamed_sections.append(("Other Unnamed Faces", unnamed_records))

        return {
            "all_records": all_records,
            "grouped": grouped,
            "person_names": person_names,
            "person_thumbs": person_thumbs,
            "confirmed_counts": confirmed_counts,
            "unnamed_sections": unnamed_sections,
        }

    def _apply_suggestions_payload(self, payload: dict[str, Any]) -> None:
        """Applies a fetched suggestions payload to the UI incrementally on the GUI thread."""
        mode = "suggestions"
        self._all_records = payload["all_records"]
        grouped: dict[int | None, list[FaceCardRecord]] = payload["grouped"]
        person_names: dict[int, str] = payload["person_names"]
        person_thumbs: dict[int, bytes | None] = payload["person_thumbs"]
        confirmed_counts: dict[int, int] = payload["confirmed_counts"]
        unnamed_sections: list[tuple[str, list[FaceCardRecord]]] = payload["unnamed_sections"]

        person_counts = {
            pid: len([r for r in grouped.get(pid, []) if not r.is_confirmed])
            for pid in person_names
        }
        ordered_pids = self._sort_person_ids(person_names, person_counts)

        picker_data: list[tuple[int | None, str, int, bytes | None]] = [
            (pid, person_names[pid], person_counts.get(pid, 0), person_thumbs.get(pid))
            for pid in ordered_pids
        ]
        if None in grouped and grouped[None]:
            unnamed_cnt = len([r for r in grouped[None] if not r.is_confirmed])
            picker_data.append((None, "Unnamed", unnamed_cnt, None))

        if self._filter_person_id is None:
            visible_records = self._all_records
        elif self._filter_person_id == -1:
            visible_records = [r for r in self._all_records if r.suggested_person_id is None]
        else:
            visible_records = [r for r in self._all_records if r.suggested_person_id == self._filter_person_id]

        strip_sig = (mode, self._sort_mode, tuple((pid, p_name, cnt) for pid, p_name, cnt, _ in picker_data))
        section_sig = (
            mode,
            self._sort_mode,
            self._filter_person_id,
            bool(getattr(self, "_show_tagged_faces", False)),
            tuple(
                (pid, person_names.get(pid, ""), confirmed_counts.get(pid, 0))
                for pid in ordered_pids
                if any(r.suggested_person_id == pid for r in visible_records)
            ),
            tuple((r.face_id, r.suggested_person_id, r.is_confirmed) for r in visible_records),
        )
        render_sig = (strip_sig, section_sig)
        if render_sig == getattr(self, "_last_render_signature", None):
            self._update_empty_state_label()
            return
        self._last_render_signature = render_sig

        self.avatar_strip.populate(picker_data, mode=mode)
        if section_sig == getattr(self, "_last_section_signature", None) and self._sections:
            self._update_empty_state_label()
            return
        self._last_section_signature = section_sig

        # Build target ordered section specs
        section_specs: list[tuple[Any, int | None, str, int, list[FaceCardRecord]]] = []
        named_grouped = {pid: recs for pid, recs in grouped.items() if pid is not None}
        for pid in ordered_pids:
            records = named_grouped.get(pid)
            if not records:
                continue
            if self._filter_person_id is not None:
                target_pid = None if self._filter_person_id == -1 else self._filter_person_id
                if pid != target_pid:
                    continue
            section_specs.append((pid, pid, person_names.get(pid, "Unnamed"), confirmed_counts.get(pid, 0), records))
        if self._filter_person_id is None or self._filter_person_id == -1:
            for cluster_name, records in unnamed_sections:
                sec_key = None if cluster_name in ("Unnamed Faces", "Other Unnamed Faces") else cluster_name
                section_specs.append((sec_key, None, cluster_name, 0, records))

        target_keys = [spec[0] for spec in section_specs]
        target_keys_set = set(target_keys)
        # Reconcile existing sections in-place; mount first 3 new sections synchronously and enqueue the rest.
        self._cancel_pending_section_renders()
        cur_gen = self._section_render_gen
        v_scroll = self.scroll_area.verticalScrollBar().value() if hasattr(self, "scroll_area") else 0
        self.scroll_content.setUpdatesEnabled(False)
        try:
            for old_key in list(self._sections.keys()):
                if old_key not in target_keys_set:
                    sec = self._sections.pop(old_key)
                    self.scroll_layout.removeWidget(sec)
                    sec.cleanup()

            reconciled: dict[Any, _PersonGroupSectionWidget] = {}
            new_mounted = 0
            pending_new: list[tuple[int, tuple[Any, int | None, str, int, list[FaceCardRecord]]]] = []
            for target_idx, spec in enumerate(section_specs):
                sec_key, pid, p_name, conf_cnt, records = spec
                sec = self._sections.get(sec_key)
                if sec is not None:
                    sec.update_records(records, confirmed_count=conf_cnt, person_name=p_name)
                    if self.scroll_layout.indexOf(sec) != target_idx:
                        self.scroll_layout.removeWidget(sec)
                        self.scroll_layout.insertWidget(target_idx, sec)
                    reconciled[sec_key] = sec
                elif new_mounted < 3:
                    reconciled[sec_key] = self._mount_new_section(target_idx, spec)
                    new_mounted += 1
                else:
                    pending_new.append((target_idx, spec))

            self._sections = reconciled
            self._sections_filtered_at_build = self._filter_person_id
            self._pending_section_queue = pending_new

            self._update_empty_state_label()
            self._update_filter_banner(
                person_names.get(self._filter_person_id) if self._filter_person_id not in (None, -1) else None
            )
        finally:
            self.scroll_content.setUpdatesEnabled(True)
        if pending_new and self._section_render_gen == cur_gen:
            self._section_render_timer.start()
        if v_scroll > 0 and hasattr(self, "scroll_area"):
            self.scroll_area.verticalScrollBar().setValue(v_scroll)

    def _cancel_pending_section_renders(self) -> None:
        self._section_render_gen = getattr(self, "_section_render_gen", 0) + 1
        timer = getattr(self, "_section_render_timer", None)
        if timer is not None:
            timer.stop()
        self._pending_section_queue = []

    def _mount_new_section(
        self, target_idx: int, spec: tuple[Any, int | None, str, int, list[FaceCardRecord]]
    ) -> _PersonGroupSectionWidget:
        _sec_key, pid, p_name, conf_cnt, records = spec
        sec = _PersonGroupSectionWidget(
            person_id=pid,
            person_name=p_name,
            confirmed_count=conf_cnt,
            records=records,
            thumb_repo=self.thumb_repo,
            pixmap_cache=self.pixmap_cache,
            parent=self.scroll_content,
            owner_view=self,
        )
        if pid is None:
            sec.name_cluster_requested.connect(self._on_section_name_cluster)
        else:
            sec.rename_merge_requested.connect(self._on_rename_merge_person)
            sec.view_person_photos_requested.connect(self.view_person_photos_requested.emit)
        sec.confirm_all_requested.connect(self._on_section_confirm_all)
        sec.confirm_faces_requested.connect(self._on_section_confirm_faces)
        sec.reject_faces_requested.connect(self._on_section_reject_faces)
        sec.not_a_face_requested.connect(self._on_section_not_a_face)
        sec.ignore_faces_requested.connect(self._on_section_ignore_faces)
        sec.tag_as_requested.connect(self._on_section_tag_as)
        sec.open_media_requested.connect(self._on_section_open_media_sender)
        sec.preview_requested.connect(self._open_quick_preview_sender)
        sec.delegate.missing_thumb_requested.connect(self._queue_missing_thumb_backfill)
        sec.list_view.selectionModel().selectionChanged.connect(self._on_section_selection_changed)
        sec._theme_name = getattr(self, "_theme_name", None)
        sec.set_dark_mode(bool(getattr(self, "_is_dark", False)))
        sec.set_card_size(*self._card_metrics())
        insert_pos = min(target_idx, self.scroll_layout.count())
        self.scroll_layout.insertWidget(insert_pos, sec)
        sec.show()
        return sec

    def _flush_next_section_batch(self, gen: int | None = None) -> None:
        if gen is not None and gen != self._section_render_gen:
            return
        if not self._pending_section_queue:
            return
        batch = self._pending_section_queue[:2]
        self._pending_section_queue = self._pending_section_queue[2:]
        self.scroll_content.setUpdatesEnabled(False)
        try:
            for target_idx, spec in batch:
                sec_key = spec[0]
                if sec_key in self._sections:
                    continue
                self._sections[sec_key] = self._mount_new_section(target_idx, spec)
            self._update_empty_state_label()
        finally:
            self.scroll_content.setUpdatesEnabled(True)
        if self._pending_section_queue:
            self._section_render_timer.start()

    def hideEvent(self, event: Any) -> None:
        self._cancel_pending_section_renders()
        super().hideEvent(event)

    def closeEvent(self, event: Any) -> None:
        self._cancel_pending_section_renders()
        super().closeEvent(event)

    def _queue_missing_thumb_backfill(self, rec: FaceCardRecord) -> None:
        """Queues a visible FaceCardRecord missing its cached face_thumbnails WebP for async crop generation."""
        if rec is None or rec.face_id in self._pending_thumb_backfill:
            return
        self._pending_thumb_backfill[rec.face_id] = rec
        if not self._backfill_timer.isActive():
            self._backfill_timer.start()

    def _flush_missing_thumb_backfill(self) -> None:
        """Runs async on-demand crop generation for visible grey 'Face' tiles and repaints them in place."""
        if not self._pending_thumb_backfill:
            return
        batch = list(self._pending_thumb_backfill.values())[:64]
        for rec in batch:
            self._pending_thumb_backfill.pop(rec.face_id, None)
        if self._pending_thumb_backfill:
            self._backfill_timer.start()

        self._backfill_gen += 1
        gen = self._backfill_gen

        class _BackfillSig(QObject):
            ready = Signal(int, list)  # (gen, list[(face_id, QImage | None)])

        class _BackfillWorker(QRunnable):
            def __init__(self, engine: DualDatabaseEngine, recs: list[FaceCardRecord], g: int, sig: _BackfillSig) -> None:
                super().__init__()
                self.setAutoDelete(False)
                self._engine = engine
                self._recs = recs
                self._gen = g
                self._sig = sig

            def run(self) -> None:
                from src.workers.thumb_scheduler import decode_crisp_face_crop_qimage

                results: list[tuple[int, QImage | None]] = []
                try:
                    t_repo = ThumbnailRepository(self._engine)
                    conn = self._engine.catalog_conn()
                    mids = list({r.media_id for r in self._recs})
                    orient_map: dict[int, int] = {}
                    if mids:
                        for i in range(0, len(mids), 500):
                            chunk = mids[i : i + 500]
                            ph = ",".join("?" for _ in chunk)
                            for row in conn.execute(f"SELECT id, COALESCE(orientation, 1) FROM media WHERE id IN ({ph});", chunk).fetchall():
                                orient_map[int(row[0])] = int(row[1] or 1)
                    thumb_blobs = t_repo.get_webp_blobs_batch(mids) if mids else {}
                    for r in self._recs:
                        fpath = os.path.join(r.folder_path, r.filename) if (r.folder_path and r.filename) else None
                        qimg, webp_bytes = decode_crisp_face_crop_qimage(
                            fpath,
                            orient_map.get(r.media_id, 1),
                            r.rect_x,
                            r.rect_y,
                            r.rect_w,
                            r.rect_h,
                            target_size=180,
                            fallback_thumb_blob=thumb_blobs.get(r.media_id),
                            return_webp=True,
                        )
                        if webp_bytes:
                            try:
                                t_repo.put_face_thumbnail(r.face_id, webp_bytes)
                            except Exception:
                                pass
                        results.append((r.face_id, qimg))
                except Exception as exc:
                    logger.debug("BatchPeopleView face thumb backfill failed: %s", exc)
                finally:
                    try:
                        if threading.current_thread() is not threading.main_thread():
                            self._engine.close_thread_connections()
                    except Exception:
                        pass
                try:
                    self._sig.ready.emit(self._gen, results)
                except RuntimeError:
                    pass

        sig = _BackfillSig(self)
        worker = _BackfillWorker(self.engine, batch, gen, sig)
        self._inflight_backfill_workers.add(worker)

        def _on_ready(g: int, items: list[tuple[int, QImage | None]], _w: QRunnable = worker, _s: _BackfillSig = sig) -> None:
            try:
                self._inflight_backfill_workers.discard(_w)
                _s.deleteLater()
                updated = False
                for fid, qimg in items:
                    if qimg is not None and not qimg.isNull():
                        self.pixmap_cache.put(fid, QPixmap.fromImage(qimg))
                        updated = True
                    else:
                        self.pixmap_cache.put(fid, QPixmap())
                if updated:
                    for sec in self._sections.values():
                        if not sec.isHidden():
                            sec.list_view.viewport().update()
            except RuntimeError:
                return

        sig.ready.connect(_on_ready, Qt.ConnectionType.QueuedConnection)
        self._backfill_pool.start(worker)

    def _on_avatar_strip_filtered(self, person_id: int | None) -> None:
        """Filters section visibility when a chip is clicked on the avatar strip."""
        self._filter_person_id = person_id
        self._update_filter_banner()
        self.person_filter_changed.emit(person_id)
        built_filter = getattr(self, "_sections_filtered_at_build", None)
        needs_rebuild = (
            (built_filter is not None and person_id != built_filter)
            or (person_id not in (None, -1) and person_id not in self._sections)
        )
        if needs_rebuild:
            self.refresh_suggestions()
            return
        for sec in self._sections.values():
            if person_id is None:
                sec.setVisible(True)
            elif person_id == -1:
                sec.setVisible(sec.person_id is None)
            else:
                sec.setVisible(sec.person_id == person_id)
        self._update_empty_state_label()

    def _on_rename_merge_person(self, person_id: int, current_name: str) -> None:
        """Opens MergePeopleDialog to rename a contact with suggestions or merge into another."""
        from src.ui.people_directory_view import MergePeopleDialog

        try:
            all_named = self.repo.get_people_list()
        except Exception:
            all_named = []

        candidates = [p for p in all_named if int(p["id"]) != int(person_id)]
        src_info = next((p for p in all_named if int(p["id"]) == int(person_id)), None)
        src_thumb = src_info.get("thumbnail_blob") if src_info else None
        src_cnt = src_info.get("photo_count", 0) if src_info else 0

        dlg = MergePeopleDialog(
            source_person_name=current_name,
            candidates=candidates,
            source_person_id=person_id,
            source_photo_count=src_cnt,
            source_thumb_blob=src_thumb,
            parent=self,
        )
        if dlg.exec() == QDialog.Accepted:
            if dlg.is_rename():
                target_name = dlg.target_person_name()
                try:
                    actual_id = self.repo.rename_person(person_id, target_name)
                    self.refresh_suggestions()
                    self.person_renamed.emit(actual_id, target_name)
                except Exception as exc:
                    logger.warning("Failed to rename person: %s", exc)
            else:
                dst_id = dlg.target_person_id()
                if dst_id is not None:
                    try:
                        self.repo.merge_people(person_id, dst_id)
                        self.refresh_suggestions()
                        self.person_renamed.emit(dst_id, "")
                    except Exception as exc:
                        logger.warning("Failed to merge people: %s", exc)

    # -------------------------------------------------------------------------
    # Batch Actions: Confirm, Reject, Ignore, Tag As
    # -------------------------------------------------------------------------
    def get_all_selected_records(self) -> list[FaceCardRecord]:
        """Gathers selected FaceCardRecords across all visible sections."""
        selected: list[FaceCardRecord] = []
        for sec in self._sections.values():
            if not sec.isHidden():
                selected.extend(sec.get_selected_records())
        return selected

    def select_all(self) -> None:
        """Selects all face cards across all visible sections (Ctrl+A)."""
        for sec in self._sections.values():
            if not sec.isHidden():
                sec.select_all()

    def confirm_selected(self) -> None:
        """Confirms all currently selected face suggestions (Enter key)."""
        self._mark_user_tagging_activity()
        selected = self.get_all_selected_records()
        if not selected:
            # Fallback: confirm first visible section's suggestions
            for sec in self._sections.values():
                if not sec.isHidden() and sec.person_id is not None:
                    sec._on_confirm_all_clicked()
                    return
            return

        # Check if any cards are outliers (Review Outliers mode)
        outlier_cards = [r for r in selected if getattr(r, "outlier_reason", None)]
        for r in outlier_cards:
            try:
                self.repo.verify_face_tag(r.face_id)
            except Exception as exc:
                logger.warning("Failed to verify outlier tag: %s", exc)

        if outlier_cards:
            outlier_fids = {r.face_id for r in outlier_cards}
            self._remove_faces_from_view(outlier_fids)
            self.refresh_suggestions()
            return

        # Check if any cards are boxless matches
        boxless_cards = [r for r in selected if getattr(r, "is_boxless_match", False)]
        for r in boxless_cards:
            if r.suggested_person_id:
                try:
                    self.repo.assign_face_to_person(r.face_id, r.suggested_person_id)
                except Exception as exc:
                    logger.warning("Failed to link boxless face: %s", exc)

        normal_cards = [r for r in selected if not getattr(r, "is_boxless_match", False)]
        # Group by suggested person
        by_person: dict[int, list[int]] = {}
        unnamed_ids: list[int] = []
        for r in normal_cards:
            if r.suggested_person_id:
                by_person.setdefault(r.suggested_person_id, []).append(r.face_id)
            else:
                unnamed_ids.append(r.face_id)

        for pid, fids in by_person.items():
            self._confirm_and_update_centroid(pid, fids)

        if unnamed_ids:
            self._prompt_tag_as(unnamed_ids)

        if boxless_cards:
            boxless_fids = {r.face_id for r in boxless_cards}
            self._remove_faces_from_view(boxless_fids)
            self.faces_confirmed.emit(list(boxless_fids), 0)
            self.refresh_suggestions()

    def reject_selected(self) -> None:
        """Rejects all currently selected face suggestions or unassigns outliers (Delete / Backspace)."""
        self._mark_user_tagging_activity()
        selected = self.get_all_selected_records()
        if not selected:
            return

        outlier_cards = [r for r in selected if getattr(r, "outlier_reason", None)]
        for r in outlier_cards:
            try:
                self.repo.unassign_face_person(r.face_id, r.suggested_person_id)
            except Exception:
                self.repo.reject_face_suggestion(r.face_id, r.suggested_person_id)

        normal_cards = [r for r in selected if not getattr(r, "outlier_reason", None)]
        for r in normal_cards:
            pid = r.suggested_person_id
            self.repo.reject_face_suggestion(r.face_id, pid)

        rejected_fids = {r.face_id for r in selected}
        self._remove_faces_from_view(rejected_fids)
        self.faces_rejected.emit(list(rejected_fids))
        rematch_floor = min(0.42, float(getattr(self, "_min_confidence_threshold", 0.52)))
        if "PYTEST_CURRENT_TEST" in os.environ:
            try:
                self.repo.recalculate_signatures_and_rematch(min_match_score=rematch_floor)
                self.refresh_suggestions()
            except Exception as e:
                logger.debug("Fast rematch after reject failed: %s", e)
        else:
            self._schedule_async_rematch(rematch_floor)

    def switch_selected(self) -> None:
        """Switches all currently selected outlier cards to their suggested/swap person."""
        selected = self.get_all_selected_records()
        if not selected:
            return

        switched_fids: set[int] = set()
        for r in selected:
            t_pid = getattr(r, "swap_person_id", None)
            t_name = getattr(r, "swap_person_name", None)
            if not t_pid and not t_name and getattr(r, "outlier_reason", None):
                reason = str(r.outlier_reason)
                if "Looks like" in reason:
                    inner = reason.replace("Looks like", "").strip()
                    t_name = inner.split("(")[0].strip()

            dest = t_pid if (t_pid and t_pid > 0) else t_name
            if dest:
                try:
                    new_pid = self.repo.assign_face_to_person(r.face_id, dest)
                    self.repo.verify_face_tag(r.face_id)
                    switched_fids.add(r.face_id)
                    self.faces_confirmed.emit([r.face_id], new_pid)
                except Exception as exc:
                    logger.warning("Failed to switch selected face %d to %s: %s", r.face_id, dest, exc)

        if switched_fids:
            self._remove_faces_from_view(switched_fids)
            self.refresh_suggestions()
            self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        mode = getattr(self, "_current_view_mode", "suggestions")
        selected = self.get_all_selected_records()
        swap_name = None
        person_name = None
        if selected:
            for r in selected:
                s_name = getattr(r, "swap_person_name", None)
                reason_r = getattr(r, "outlier_reason", None) or ""
                if not s_name and "Looks like" in reason_r:
                    inner = reason_r.replace("Looks like", "").strip()
                    s_name = inner.split("(")[0].strip()
                if s_name:
                    swap_name = s_name
                    break
            person_name = selected[0].suggested_name
        self.card_selection_changed.emit(mode, swap_name, person_name)

    def ignore_selected(self) -> None:
        """Sets selected faces to state = -2 (Don't show again, I key)."""
        self._mark_user_tagging_activity()
        selected = self.get_all_selected_records()
        if not selected:
            return

        fids = [r.face_id for r in selected]
        self.repo.ignore_face(fids)
        self._remove_faces_from_view(set(fids))
        self.faces_ignored.emit(fids)

    def _on_tag_as_clicked(self) -> None:
        selected = self.get_all_selected_records()
        if not selected:
            return
        self._prompt_tag_as([r.face_id for r in selected])

    def _prompt_tag_as(self, face_ids: list[int]) -> None:
        """Prompts the user for a person's name with autocomplete and assigns the faces."""
        if not face_ids:
            return
        all_people = self.repo.get_people_list()
        name, pid = TagSomeoneDialog.prompt(all_people, self, title="Tag someone")
        if name and name.strip():
            self._mark_user_tagging_activity()
            clean_name = name.strip()
            if pid is None or pid < 0:
                pid = self.repo.upsert_person(clean_name)

            # Immediately remove from view so thumbnails disappear with zero lag
            fids_set = set(face_ids)
            self._remove_faces_from_view(fids_set)

            is_outliers = (getattr(self, "_current_view_mode", "suggestions") == "outliers")
            for fid in face_ids:
                try:
                    self.repo.assign_face_to_person(fid, pid)
                    if is_outliers:
                        self.repo.verify_face_tag(fid)
                except Exception as exc:
                    logger.warning("Failed to assign face %d to %s: %s", fid, clean_name, exc)

            self.faces_confirmed.emit(face_ids, pid)
            self.refresh_suggestions()
            self._on_selection_changed()

    # -------------------------------------------------------------------------
    # Internal Section Action Handlers
    # -------------------------------------------------------------------------
    def _on_section_confirm_all(self, person_id: int, face_ids: list[int]) -> None:
        self._mark_user_tagging_activity()
        if getattr(self, "_current_view_mode", "suggestions") == "outliers":
            for fid in face_ids:
                try:
                    self.repo.verify_face_tag(fid)
                except Exception as exc:
                    logger.warning("Failed to verify outlier tag: %s", exc)
            self._remove_faces_from_view(set(face_ids))
            self.refresh_suggestions()
            return

        if getattr(self, "_current_view_mode", "suggestions") == "boxless":
            for fid in face_ids:
                try:
                    self.repo.assign_face_to_person(fid, person_id)
                except Exception as exc:
                    logger.warning("Failed to link boxless face: %s", exc)
            self._remove_faces_from_view(set(face_ids))
            self.faces_confirmed.emit(face_ids, person_id)
            self.refresh_suggestions()
            return

        self._confirm_and_update_centroid(person_id, face_ids)

    def _on_section_name_cluster(self, name: str, face_ids: list[int]) -> None:
        clean_name = name.strip()
        if not clean_name or not face_ids:
            return
        self._mark_user_tagging_activity()
        pid = self.repo.upsert_person(clean_name)
        self._confirm_and_update_centroid(pid, face_ids)

    def _on_section_confirm_faces(self, person_id: int, face_ids: list[int]) -> None:
        self._mark_user_tagging_activity()
        if getattr(self, "_current_view_mode", "suggestions") == "outliers":
            for fid in face_ids:
                try:
                    self.repo.verify_face_tag(fid)
                except Exception as exc:
                    logger.warning("Failed to verify outlier tag: %s", exc)
            self._remove_faces_from_view(set(face_ids))
            self.refresh_suggestions()
            self._on_selection_changed()
            return
        self._confirm_and_update_centroid(person_id, face_ids)

    def _on_section_reject_faces(self, person_id: int, face_ids: list[int]) -> None:
        self._mark_user_tagging_activity()
        for fid in face_ids:
            self.repo.reject_face_suggestion(fid, person_id if person_id > 0 else None)
        self._remove_faces_from_view(set(face_ids))
        self.faces_rejected.emit(face_ids)
        rematch_floor = min(0.42, float(getattr(self, "_min_confidence_threshold", 0.52)))
        if "PYTEST_CURRENT_TEST" in os.environ:
            try:
                self.repo.recalculate_signatures_and_rematch(min_match_score=rematch_floor)
                self.refresh_suggestions()
            except Exception as e:
                logger.debug("Fast rematch after reject failed: %s", e)
        else:
            self._schedule_async_rematch(rematch_floor)

    def _on_section_not_a_face(self, face_ids: list[int]) -> None:
        self._mark_user_tagging_activity()
        self.repo.mark_not_a_face(face_ids)
        self._remove_faces_from_view(set(face_ids))
        self.faces_ignored.emit(face_ids)

    def _on_section_ignore_faces(self, face_ids: list[int]) -> None:
        self._mark_user_tagging_activity()
        self.repo.ignore_face(face_ids)
        self._remove_faces_from_view(set(face_ids))
        self.faces_ignored.emit(face_ids)

    def _on_section_tag_as(self, face_ids: list[int]) -> None:
        self._prompt_tag_as(face_ids)

    def _open_face_options_dialog(self) -> None:
        from src.ui.options_dialog import OptionsDialog
        dlg = OptionsDialog(engine=self.engine, initial_tab="face_recognition", parent=self)
        dlg.face_tab.match_threshold_changed.connect(self._on_match_threshold_slider_changed)
        dlg.face_tab.purge_rescan_requested.connect(self.refresh_suggestions)
        dlg.face_tab.fast_rematch_requested.connect(self.refresh_suggestions)
        dlg.exec()
        self.refresh_suggestions()

    def _on_match_threshold_slider_changed(self, threshold: float) -> None:
        self._min_confidence_threshold = threshold
        self.refresh_suggestions()

    def _confirm_and_update_centroid(self, person_id: int, face_ids: list[int]) -> None:
        """
        Executes atomic database confirmation (state = 1) and incremental
        centroid / multi-era sub-centroid updating for person_id.
        """
        if not face_ids or person_id <= 0:
            return

        # 1. Update SQLite state = 1, metadata_dirty = 1, and people.confirmed_count
        self.repo.confirm_faces(face_ids, person_id)

        # 2. Centroid / Sub-Centroid Updating
        conn = self.engine.catalog_conn()
        all_emb_rows = conn.execute(
            "SELECT embedding FROM media_people WHERE person_id = ? AND state = 1 AND embedding IS NOT NULL;",
            (person_id,),
        ).fetchall()

        if all_emb_rows:
            all_vectors = [deserialize_embedding(bytes(r["embedding"])) for r in all_emb_rows if r["embedding"]]
            if all_vectors:
                if len(all_vectors) >= 10:
                    sub_c = FaceVectorMatcher.compute_sub_centroids(np.stack(all_vectors, axis=0), max_k=5)
                    self.repo.update_person_centroid(person_id, serialize_embedding(sub_c))
                else:
                    mean_c = normalize_vector(np.mean(np.stack(all_vectors, axis=0), axis=0))
                    self.repo.update_person_centroid(person_id, serialize_embedding(mean_c))

        # 3. Update first avatar thumbnail if person lacks an avatar
        p_row = conn.execute("SELECT thumbnail_blob FROM people WHERE id = ?;", (person_id,)).fetchone()
        if p_row and not p_row["thumbnail_blob"]:
            thumb = self.thumb_repo.get_face_thumbnail(face_ids[0])
            if thumb:
                with self.engine.write_lock:
                    conn.execute("UPDATE people SET thumbnail_blob = ? WHERE id = ?;", (thumb, person_id))
                    conn.commit()

        # 4. Re-match remaining unassigned faces against updated centroids off the GUI thread
        min_score = min(0.42, float(getattr(self, "_min_confidence_threshold", 0.52)))
        if "PYTEST_CURRENT_TEST" in os.environ:
            try:
                self.repo.recalculate_signatures_and_rematch(min_match_score=min_score)
            except Exception as e:
                logger.debug("Fast rematch after confirm failed: %s", e)
            self._remove_faces_from_view(set(face_ids))
            self.faces_confirmed.emit(face_ids, person_id)
            self.refresh_suggestions()
        else:
            self._remove_faces_from_view(set(face_ids))
            self.faces_confirmed.emit(face_ids, person_id)
            self._schedule_async_rematch(min_score)

    def _schedule_async_rematch(self, min_score: float) -> None:
        """Coalesces rapid confirm clicks (250 ms) and runs at most 1 _RematchWorker at a time."""
        self._rematch_coalesce_score = float(min_score)
        if getattr(self, "_rematch_running", False):
            self._rematch_pending_score = float(min_score)
            return
        timer = getattr(self, "_rematch_coalesce_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(250)
            timer.timeout.connect(self._launch_rematch_worker)
            self._rematch_coalesce_timer = timer
        timer.start()

    def _launch_rematch_worker(self) -> None:
        min_score = float(getattr(self, "_rematch_coalesce_score", 0.52))
        if getattr(self, "_rematch_running", False):
            self._rematch_pending_score = min_score
            return
        pool = getattr(self, "_rematch_pool", None)
        if pool is None:
            pool = QThreadPool(self)
            pool.setMaxThreadCount(1)
            self._rematch_pool = pool
            self._inflight_rematch_workers: set[QRunnable] = set()

        class _RematchSig(QObject):
            finished = Signal()

        class _RematchWorker(QRunnable):
            def __init__(self, engine: DualDatabaseEngine, thresh: float, sig: _RematchSig) -> None:
                super().__init__()
                self.setAutoDelete(False)
                self.engine = engine
                self.thresh = float(thresh)
                self.signals = sig

            def run(self) -> None:
                try:
                    CatalogRepository(self.engine).recalculate_signatures_and_rematch(
                        min_match_score=self.thresh
                    )
                except Exception as exc:
                    logger.debug("Async rematch after confirm failed: %s", exc)
                finally:
                    if threading.current_thread() is not threading.main_thread():
                        self.engine.close_thread_connections()
                    try:
                        self.signals.finished.emit()
                    except RuntimeError:
                        pass

        self._rematch_running = True
        self._rematch_pending_score = None

        sig = _RematchSig(self)
        worker = _RematchWorker(self.engine, min_score, sig)
        self._inflight_rematch_workers.add(worker)

        def _on_done(w: QRunnable = worker, s: QObject = sig) -> None:
            try:
                self._inflight_rematch_workers.discard(w)
                self._rematch_running = False
                s.deleteLater()
                pending_score = getattr(self, "_rematch_pending_score", None)
                if pending_score is not None:
                    self._rematch_pending_score = None
                    self._rematch_coalesce_score = float(pending_score)
                    self._launch_rematch_worker()
                    return
                if self.isVisible():
                    self.refresh_suggestions(debounce=True)
            except RuntimeError:
                return

        sig.finished.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        pool.start(worker)

    def sync_external_face_change(self, face_ids: list[int] | set[int] | None = None) -> None:
        """Immediately reflects face confirmations/dismissals made in other views (e.g. SingleMediaViewer)."""
        self._last_render_signature = None
        self._needs_external_refresh = True
        if face_ids and self._sections:
            self._remove_faces_from_view(set(int(fid) for fid in face_ids))

    def _remove_faces_from_view(self, face_ids: set[int]) -> None:
        """Removes the given face_ids from all sections and prunes empty sections."""
        self._last_render_signature = None
        for pid in list(self._sections.keys()):
            sec = self._sections[pid]
            remaining = sec.remove_face_ids(face_ids)
            if remaining <= 0:
                self.scroll_layout.removeWidget(sec)
                sec.cleanup()
                del self._sections[pid]
        self._update_empty_state_label()

    def _collect_section_records(
        self, section: _PersonGroupSectionWidget | None = None
    ) -> list[FaceCardRecord]:
        """Return ordered FaceCardRecords for the active section (or all visible sections)."""
        if (
            section is not None
            and self._filter_person_id is None
            and getattr(self, "_current_view_mode", "suggestions") == "suggestions"
        ):
            return list(getattr(section.model, "_records", []) or [])
        out: list[FaceCardRecord] = []
        for sec in self._sections.values():
            if not sec.isHidden():
                out.extend(getattr(sec.model, "_records", []) or [])
        if not out and section is not None:
            out.extend(getattr(section.model, "_records", []) or [])
        return out

    def get_navigation_media_ids(
        self, section: _PersonGroupSectionWidget | None = None
    ) -> list[int]:
        """Return ordered, deduplicated media_ids for album-style viewer navigation."""
        seen: set[int] = set()
        ordered: list[int] = []
        for rec in self._collect_section_records(section):
            mid = int(rec.media_id)
            if mid not in seen:
                seen.add(mid)
                ordered.append(mid)
        return ordered

    def _on_section_selection_changed(self, *_args: Any) -> None:
        self._on_selection_changed()

    def _on_section_open_media_sender(self, media_id: int) -> None:
        sender = self.sender()
        sec = sender if isinstance(sender, _PersonGroupSectionWidget) else None
        if sec is not None:
            self._on_section_open_media(sec, media_id)

    def _open_quick_preview_sender(self, record: FaceCardRecord) -> None:
        sender = self.sender()
        sec = sender if isinstance(sender, _PersonGroupSectionWidget) else None
        self._open_quick_preview(record, sec)

    def _on_section_open_media(self, section: _PersonGroupSectionWidget, media_id: int) -> None:
        nav_ids = self.get_navigation_media_ids(section)
        if int(media_id) not in nav_ids:
            nav_ids = [int(media_id)] + nav_ids
        self.open_media_queue_requested.emit(int(media_id), nav_ids)
        self.open_media_requested.emit(int(media_id))

    def _open_quick_preview(
        self, record: FaceCardRecord, section: _PersonGroupSectionWidget | None = None
    ) -> None:
        """Opens full photo quick-preview popover centered on face box (Space key)."""
        if section is None:
            for sec in self._sections.values():
                if any(r.face_id == record.face_id for r in getattr(sec.model, "_records", []) or []):
                    section = sec
                    break
        records = self._collect_section_records(section)
        if not records:
            records = [record]
        cur_idx = 0
        for i, rec in enumerate(records):
            if rec.face_id == record.face_id:
                cur_idx = i
                break
        dlg = _FaceQuickPreviewDialog(record, self, records=records, current_index=cur_idx)
        dlg.exec()

    # -------------------------------------------------------------------------
    # Keyboard Navigation & Shortcuts
    # -------------------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()

        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.confirm_selected()
            event.accept()
            return

        elif key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.reject_selected()
            event.accept()
            return

        elif key == Qt.Key_I:
            self.ignore_selected()
            event.accept()
            return

        elif key == Qt.Key_Space:
            sel = self.get_all_selected_records()
            if sel:
                self._open_quick_preview(sel[0])
            event.accept()
            return

        elif key == Qt.Key_Escape:
            self.back_to_gallery_requested.emit()
            event.accept()
            return

        elif event.matches(QKeySequence.SelectAll):
            self.select_all()
            event.accept()
            return

        super().keyPressEvent(event)
