"""
Virtualized QPainter canvas for the Named People directory grid.

Replaces hundreds of individual QWidget cards in a QGridLayout with a single
O(1)-layout, viewport-clipped QPainter widget supporting 4 themes via
ThemeTokens, O(1) hit-testing, hover/drop-target highlights, context menus,
and drag-to-merge.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import Any, Sequence

from PySide6.QtCore import QMimeData, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from src.ui.theme_tokens import AERO_TOKENS, ThemeTokens

PERSON_DRAG_MIME = "application/x-photogallery-person-id"


@dataclass(slots=True)
class PersonGridRecord:
    """Lightweight in-memory record backing one cell in VirtualizedPeopleGridCanvas."""

    person_id: int
    name: str
    photo_count: int = 0
    pending_count: int = 0
    cover_face_id: int | None = None
    avatar_pixmap: QPixmap | None = None
    thumbnail_blob: bytes | None = None


def _coerce_record(item: PersonGridRecord | dict[str, Any]) -> PersonGridRecord:
    if isinstance(item, PersonGridRecord):
        return item
    pid = int(item.get("person_id") if item.get("person_id") is not None else item["id"])
    pending = item.get("pending_count")
    if pending is None:
        pending = item.get("suggestion_count", 0)
    return PersonGridRecord(
        person_id=pid,
        name=str(item.get("name") or ""),
        photo_count=int(item.get("photo_count") or 0),
        pending_count=int(pending or 0),
        cover_face_id=item.get("cover_face_id"),
        avatar_pixmap=item.get("avatar_pixmap"),
        thumbnail_blob=item.get("thumbnail_blob"),
    )


def _initials_color(name: str) -> QColor:
    safe_name = (name or "").strip() or "Unknown"
    hue = zlib.crc32(safe_name.encode("utf-8")) % 360
    return QColor.fromHsl(hue, 110, 140)


class VirtualizedPeopleGridCanvas(QWidget):
    """Single virtualized QPainter canvas rendering the Named People grid at 60 FPS."""

    person_selected = Signal(int)
    person_suggestions_requested = Signal(int)
    person_context_menu_requested = Signal(int, QPoint)
    person_merge_requested = Signal(int, int)

    CARD_WIDTH = 162
    CARD_HEIGHT = 198
    AVATAR_SIZE = 120
    MIN_AVATAR_SIZE = 72
    MAX_AVATAR_SIZE = 234
    H_SPACING = 10
    V_SPACING = 10
    MIN_COLS = 2

    def __init__(self, parent: QWidget | None = None, tokens: ThemeTokens | None = None) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = tokens or AERO_TOKENS
        self._records: list[PersonGridRecord] = []
        self._id_to_index: dict[int, int] = {}
        self._avatar_size: int = self.AVATAR_SIZE
        self._card_width: int = self._avatar_size + 42
        self._card_height: int = self._avatar_size + 78
        self._cols: int = self.MIN_COLS
        self._total_height: int = 0

        self._hovered_person_id: int | None = None
        self._hovered_badge_person_id: int | None = None
        self._drop_target_person_id: int | None = None
        self._press_person_id: int | None = None
        self._press_pos: QPoint = QPoint()

        self._name_font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        self._count_font = QFont("Segoe UI", 8)
        self._badge_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        self._initials_font = QFont("Segoe UI", max(10, self._avatar_size // 3), QFont.Weight.Bold)

        self.setObjectName("VirtualizedPeopleGridCanvas")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFixedHeight(0)

    # ------------------------------------------------------------------
    # O(1) Layout & Hit-Testing
    # ------------------------------------------------------------------
    @classmethod
    def compute_layout(
        cls,
        width: int,
        count: int,
        *,
        card_width: int | None = None,
        card_height: int | None = None,
    ) -> tuple[int, int, int, int]:
        """Returns (cols, cell_w, cell_h, total_height) in O(1) arithmetic."""
        cw = int(card_width) if card_width is not None else cls.CARD_WIDTH
        ch = int(card_height) if card_height is not None else cls.CARD_HEIGHT
        step_x = cw + cls.H_SPACING
        cols = max(cls.MIN_COLS, (max(0, int(width)) + cls.H_SPACING) // step_x)
        if count <= 0:
            return cols, cw, ch, 0
        rows = (count + cols - 1) // cols
        total_h = rows * ch + max(0, rows - 1) * cls.V_SPACING
        return cols, cw, ch, total_h

    def avatar_size(self) -> int:
        return self._avatar_size

    def set_avatar_size(self, size_px: int) -> None:
        clamped = max(self.MIN_AVATAR_SIZE, min(self.MAX_AVATAR_SIZE, int(size_px)))
        if clamped == self._avatar_size:
            return
        self._avatar_size = clamped
        self._card_width = clamped + 42
        self._card_height = clamped + 78
        self._initials_font = QFont("Segoe UI", max(10, clamped // 3), QFont.Weight.Bold)
        self._recompute_geometry()
        self.update()

    def cols(self) -> int:
        return self._cols

    def count(self) -> int:
        return len(self._records)

    def total_height(self) -> int:
        return self._total_height

    def records(self) -> list[PersonGridRecord]:
        return self._records

    def record_for_id(self, person_id: int) -> PersonGridRecord | None:
        idx = self._id_to_index.get(int(person_id))
        return self._records[idx] if idx is not None else None

    def card_rect(self, index: int) -> QRect:
        """Returns the bounding QRect of card at `index` in O(1)."""
        step_x = self._card_width + self.H_SPACING
        step_y = self._card_height + self.V_SPACING
        row = index // self._cols
        col = index % self._cols
        return QRect(col * step_x, row * step_y, self._card_width, self._card_height)

    def card_rect_for_person(self, person_id: int) -> QRect | None:
        idx = self._id_to_index.get(int(person_id))
        if idx is None:
            return None
        return self.card_rect(idx)

    def hit_test_index(self, pos: QPoint) -> int | None:
        """Maps widget-local (x, y) to record index in O(1), or None in margins/trailing slots."""
        if not self._records:
            return None
        x = int(pos.x())
        y = int(pos.y())
        if x < 0 or y < 0:
            return None
        step_x = self._card_width + self.H_SPACING
        step_y = self._card_height + self.V_SPACING
        col = x // step_x
        row = y // step_y
        if col >= self._cols:
            return None
        if (x - col * step_x) >= self._card_width or (y - row * step_y) >= self._card_height:
            return None
        idx = row * self._cols + col
        if idx >= len(self._records):
            return None
        return idx

    def hit_test(self, pos: QPoint) -> int | None:
        """Maps widget-local (x, y) to person_id in O(1), or None in margins/trailing slots."""
        idx = self.hit_test_index(pos)
        return self._records[idx].person_id if idx is not None else None

    def _recompute_geometry(self) -> None:
        cols, _cw, _ch, total_h = self.compute_layout(
            self.width(),
            len(self._records),
            card_width=self._card_width,
            card_height=self._card_height,
        )
        self._cols = cols
        self._total_height = total_h
        if self.height() != total_h or self.minimumHeight() != total_h or self.maximumHeight() != total_h:
            self.setFixedHeight(total_h)

    def _repaint_person(self, person_id: int | None) -> None:
        if person_id is None:
            return
        rect = self.card_rect_for_person(person_id)
        if rect is not None:
            self.update(rect)

    # ------------------------------------------------------------------
    # Data Mutations & Theme Updates
    # ------------------------------------------------------------------
    def set_people(self, records: Sequence[PersonGridRecord | dict[str, Any]]) -> None:
        """Replaces the full person list in O(N) without creating any child QWidgets."""
        coerced = [_coerce_record(r) for r in records]
        self._records = coerced
        self._id_to_index = {rec.person_id: idx for idx, rec in enumerate(coerced)}
        if self._hovered_person_id is not None and self._hovered_person_id not in self._id_to_index:
            self._hovered_person_id = None
        if self._drop_target_person_id is not None and self._drop_target_person_id not in self._id_to_index:
            self._drop_target_person_id = None
        self._recompute_geometry()
        self.update()

    def set_avatar_pixmap(self, person_id: int, pixmap: QPixmap) -> bool:
        """Updates a single person's avatar pixmap and repaints only that card's rect."""
        idx = self._id_to_index.get(int(person_id))
        if idx is None:
            return False
        self._records[idx].avatar_pixmap = pixmap
        self.update(self.card_rect(idx))
        return True

    def update_person(
        self,
        person_id: int,
        *,
        name: str | None = None,
        photo_count: int | None = None,
        pending_count: int | None = None,
        cover_face_id: int | None = None,
        avatar_pixmap: QPixmap | None = None,
    ) -> bool:
        """Updates a person's fields in-place and repaints only their card rect."""
        idx = self._id_to_index.get(int(person_id))
        if idx is None:
            return False
        rec = self._records[idx]
        if name is not None:
            rec.name = str(name)
        if photo_count is not None:
            rec.photo_count = int(photo_count)
        if pending_count is not None:
            rec.pending_count = int(pending_count)
        if cover_face_id is not None:
            rec.cover_face_id = cover_face_id
        if avatar_pixmap is not None:
            rec.avatar_pixmap = avatar_pixmap
        self.update(self.card_rect(idx))
        return True

    def remove_person(self, person_id: int) -> bool:
        """Removes a person in-place and updates height without rebuilding widgets."""
        pid = int(person_id)
        idx = self._id_to_index.get(pid)
        if idx is None:
            return False
        self._records.pop(idx)
        self._id_to_index = {rec.person_id: i for i, rec in enumerate(self._records)}
        if self._hovered_person_id == pid:
            self._hovered_person_id = None
        if self._drop_target_person_id == pid:
            self._drop_target_person_id = None
        self._recompute_geometry()
        self.update()
        return True

    def apply_theme(self, tokens: ThemeTokens) -> None:
        """Applies ThemeTokens instantaneously with a single canvas repaint."""
        self._tokens = tokens
        self.update()

    # ------------------------------------------------------------------
    # Painting (Viewport-Clipped)
    # ------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:
        if not self._records:
            return
        paint_rect = event.rect()
        if paint_rect.isEmpty():
            return

        step_y = self._card_height + self.V_SPACING
        total_rows = (len(self._records) + self._cols - 1) // self._cols
        first_row = max(0, paint_rect.top() // step_y)
        last_row = min(total_rows - 1, paint_rect.bottom() // step_y)
        if first_row > last_row:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        tok = self._tokens
        hover_bg = QColor(tok.bg_hover)
        drop_bg = QColor(tok.selection_bg)
        drop_border = QColor(tok.accent)
        text_primary = QColor(tok.text_primary)
        text_secondary = QColor(tok.text_secondary)
        border_subtle = QColor(tok.border_subtle)
        badge_border = QColor(tok.bg_elevated)
        badge_fill = QColor("#F59E0B")
        name_fm = QFontMetrics(self._name_font)

        for row in range(first_row, last_row + 1):
            base_idx = row * self._cols
            for col in range(self._cols):
                idx = base_idx + col
                if idx >= len(self._records):
                    break
                rect = self.card_rect(idx)
                if not rect.intersects(paint_rect):
                    continue
                self._paint_card(
                    painter,
                    rect,
                    self._records[idx],
                    hover_bg=hover_bg,
                    drop_bg=drop_bg,
                    drop_border=drop_border,
                    text_primary=text_primary,
                    text_secondary=text_secondary,
                    border_subtle=border_subtle,
                    badge_border=badge_border,
                    badge_fill=badge_fill,
                    name_fm=name_fm,
                )

        painter.end()

    def _avatar_rect_for_card(self, rect: QRect) -> QRect:
        av_x = rect.x() + (self._card_width - self._avatar_size) // 2
        av_y = rect.y() + 10
        return QRect(av_x, av_y, self._avatar_size, self._avatar_size)

    def _badge_rect_for_card(self, rect: QRect, pending_count: int) -> QRect | None:
        if pending_count <= 0:
            return None
        av_rect = self._avatar_rect_for_card(rect)
        badge_text = f"+{pending_count}"
        bfm = QFontMetrics(self._badge_font)
        bw = max(20, bfm.horizontalAdvance(badge_text) + 12)
        bh = 18
        bx = av_rect.right() - bw - 1
        by = av_rect.top() + 2
        return QRect(bx, by, bw, bh)

    def _paint_card(
        self,
        painter: QPainter,
        rect: QRect,
        rec: PersonGridRecord,
        *,
        hover_bg: QColor,
        drop_bg: QColor,
        drop_border: QColor,
        text_primary: QColor,
        text_secondary: QColor,
        border_subtle: QColor,
        badge_border: QColor,
        badge_fill: QColor,
        name_fm: QFontMetrics,
    ) -> None:
        is_drop = rec.person_id == self._drop_target_person_id
        is_hover = rec.person_id == self._hovered_person_id

        if is_drop:
            painter.setBrush(QBrush(drop_bg))
            painter.setPen(QPen(drop_border, 2.0))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 12, 12)
        elif is_hover:
            painter.setBrush(QBrush(hover_bg))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 12, 12)

        av_rect = self._avatar_rect_for_card(rect)

        if rec.avatar_pixmap is not None and not rec.avatar_pixmap.isNull():
            painter.save()
            clip_path = QPainterPath()
            clip_path.addEllipse(av_rect)
            painter.setClipPath(clip_path)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(av_rect, rec.avatar_pixmap)
            painter.restore()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border_subtle, 1.0))
            painter.drawEllipse(av_rect)
        else:
            painter.setBrush(QBrush(_initials_color(rec.name)))
            painter.setPen(QPen(border_subtle, 1.0))
            painter.drawEllipse(av_rect)

            safe_name = (rec.name or "").strip()
            initials = (safe_name[:2] if safe_name else "?").upper()
            painter.setFont(self._initials_font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(av_rect, Qt.AlignmentFlag.AlignCenter, initials)

        badge_rect = self._badge_rect_for_card(rect, rec.pending_count)
        if badge_rect is not None:
            badge_text = f"+{rec.pending_count}"
            painter.setFont(self._badge_font)
            painter.setBrush(QBrush(badge_fill))
            painter.setPen(QPen(badge_border, 1.5))
            painter.drawRoundedRect(badge_rect, 9, 9)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        name_rect = QRect(rect.x() + 8, av_rect.bottom() + 8, self._card_width - 16, 22)
        elided_name = name_fm.elidedText(rec.name, Qt.TextElideMode.ElideRight, name_rect.width())
        painter.setFont(self._name_font)
        painter.setPen(text_primary)
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignCenter, elided_name)

        cnt_rect = QRect(rect.x() + 8, name_rect.bottom() + 2, self._card_width - 16, 18)
        cnt_str = f"{rec.photo_count:,} photo{'s' if rec.photo_count != 1 else ''}"
        painter.setFont(self._count_font)
        painter.setPen(text_secondary)
        painter.drawText(cnt_rect, Qt.AlignmentFlag.AlignCenter, cnt_str)

    # ------------------------------------------------------------------
    # Qt Events: Resize, Mouse, Context Menu, Drag-to-Merge
    # ------------------------------------------------------------------
    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._recompute_geometry()
        self.update()

    def _hit_test_badge(self, pos: QPoint, idx: int | None = None) -> int | None:
        if idx is None:
            idx = self.hit_test_index(pos)
        if idx is None:
            return None
        rec = self._records[idx]
        badge_rect = self._badge_rect_for_card(self.card_rect(idx), rec.pending_count)
        if badge_rect is not None and badge_rect.contains(pos):
            return rec.person_id
        return None

    def leaveEvent(self, event: Any) -> None:
        old = self._hovered_person_id
        self._hovered_badge_person_id = None
        if old is not None:
            self._hovered_person_id = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.setToolTip("")
            self._repaint_person(old)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            self._press_pos = pos
            self._press_person_id = self.hit_test(pos)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        if (
            (event.buttons() & Qt.MouseButton.LeftButton)
            and self._press_person_id is not None
            and (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            src_pid = self._press_person_id
            self._press_person_id = None
            self._start_person_drag(src_pid)
            event.accept()
            return

        idx = self.hit_test_index(pos)
        pid = self._records[idx].person_id if idx is not None else None
        badge_pid = self._hit_test_badge(pos, idx) if idx is not None else None

        if pid != self._hovered_person_id or badge_pid != self._hovered_badge_person_id:
            old_pid = self._hovered_person_id
            self._hovered_person_id = pid
            self._hovered_badge_person_id = badge_pid
            if pid is not None:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                rec = self._records[idx]
                if badge_pid is not None:
                    n = rec.pending_count
                    self.setToolTip(
                        f"{rec.name} — {n} face suggestion{'s' if n != 1 else ''} (click to review)"
                    )
                else:
                    self.setToolTip(rec.name)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
                self.setToolTip("")
            if old_pid != pid:
                self._repaint_person(old_pid)
                self._repaint_person(pid)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            idx = self.hit_test_index(pos)
            pid = self._records[idx].person_id if idx is not None else None
            if pid is not None and pid == self._press_person_id:
                if self._hit_test_badge(pos, idx) == pid:
                    self.person_suggestions_requested.emit(pid)
                else:
                    self.person_selected.emit(pid)
            self._press_person_id = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        pid = self.hit_test(event.pos())
        if pid is not None:
            self.person_context_menu_requested.emit(pid, event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def _build_drag_pixmap(self, rec: PersonGridRecord | None) -> QPixmap:
        size = 56
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if rec is not None and rec.avatar_pixmap is not None and not rec.avatar_pixmap.isNull():
            path = QPainterPath()
            path.addEllipse(0, 0, size, size)
            p.setClipPath(path)
            p.drawPixmap(QRect(0, 0, size, size), rec.avatar_pixmap)
        else:
            name = rec.name if rec is not None else ""
            p.setBrush(QBrush(_initials_color(name)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(0, 0, size, size)
            p.setPen(QColor("#FFFFFF"))
            p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
            initials = (name.strip()[:2] if name.strip() else "?").upper()
            p.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, initials)
        p.end()
        return pm

    def _start_person_drag(self, source_person_id: int) -> None:
        rec = self.record_for_id(source_person_id)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(PERSON_DRAG_MIME, str(source_person_id).encode("utf-8"))
        drag.setMimeData(mime)
        drag.setPixmap(self._build_drag_pixmap(rec))
        drag.setHotSpot(QPoint(28, 28))
        drag.exec(Qt.DropAction.MoveAction)
        if self._drop_target_person_id is not None:
            old = self._drop_target_person_id
            self._drop_target_person_id = None
            self._repaint_person(old)

    def _extract_drag_person_id(self, mime: QMimeData | None) -> int | None:
        if mime is None or not mime.hasFormat(PERSON_DRAG_MIME):
            return None
        try:
            return int(bytes(mime.data(PERSON_DRAG_MIME)).decode("utf-8"))
        except Exception:
            return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_drag_person_id(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        src_pid = self._extract_drag_person_id(event.mimeData())
        if src_pid is None:
            event.ignore()
            return
        target_pid = self.hit_test(event.position().toPoint())
        new_target = target_pid if (target_pid is not None and target_pid != src_pid) else None
        if new_target != self._drop_target_person_id:
            old = self._drop_target_person_id
            self._drop_target_person_id = new_target
            self._repaint_person(old)
            self._repaint_person(new_target)
        if new_target is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        if self._drop_target_person_id is not None:
            old = self._drop_target_person_id
            self._drop_target_person_id = None
            self._repaint_person(old)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        old = self._drop_target_person_id
        self._drop_target_person_id = None
        self._repaint_person(old)

        src_pid = self._extract_drag_person_id(event.mimeData())
        if src_pid is None:
            event.ignore()
            return
        target_pid = self.hit_test(event.position().toPoint())
        if target_pid is not None and target_pid != src_pid:
            event.acceptProposedAction()
            self.person_merge_requested.emit(src_pid, target_pid)
        else:
            event.ignore()
