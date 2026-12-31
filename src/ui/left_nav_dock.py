"""
LeftNavigationDock (QDockWidget) implementing Windows Live Photo Gallery's Unified Filter Tree:
- Folders (nested hierarchy with FavouritesMenu & 'Include subfolders' toggle)
- Date taken (Year -> Month -> 'Day, Weekday' with item counts, including pre-1970 dates)
- Descriptive tags (multi-level nested hierarchy with Boolean AND/OR and NOT exclusion)
- People (face/person filter nodes with media counts and face avatars)
- Ratings (5 stars .. 1 star, Unrated with counts)
"""

from __future__ import annotations

import calendar
import logging
import os
import time

logger = logging.getLogger(__name__)
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QDrag,
    QPen,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QToolTip,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import ArrangeMode, CatalogRepository, FilterQuerySpec
from src.ui import icon_provider
from src.ui.icon_provider import make_person_avatar_pixmap, make_wlpg_icon
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, left_nav_qss, menu_stylesheet

_NODE_TYPE_ROLE = Qt.UserRole + 10
_NODE_PAYLOAD_ROLE = Qt.UserRole + 11
_TAG_FILTER_STATE_ROLE = Qt.UserRole + 12  # "neutral" | "include" | "exclude"
_OLD_NAME_ROLE = Qt.UserRole + 13
_OLD_PATH_ROLE = Qt.UserRole + 14
_HAS_AVATAR_ROLE = Qt.UserRole + 15
_DESCENDANT_SELECTED_ROLE = Qt.UserRole + 16


@lru_cache(maxsize=8)
def _make_builtin_smart_icon(kind: str) -> QIcon:
    """Builds and caches the built-in Smart Album icons (heart, picked, rejected, unflagged, recently_added, last_import)."""
    if kind == "last_import":
        return make_wlpg_icon("import", 16)
    from PySide6.QtGui import QLinearGradient, QPainterPath, QPolygonF

    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if kind == "heart":
        p.setPen(Qt.NoPen)
        cx, cy, r = 16.0, 16.0, 8.6
        grad = QLinearGradient(cx, cy - r, cx, cy + r)
        grad.setColorAt(0.0, QColor("#FB7185"))
        grad.setColorAt(1.0, QColor("#E11D48"))
        p.setBrush(grad)
        hpath = QPainterPath()
        hpath.moveTo(cx, cy + 1.0 * r)
        hpath.cubicTo(cx - 1.15 * r, cy + 0.30 * r, cx - 1.20 * r, cy - 0.72 * r, cx - 0.64 * r, cy - 0.96 * r)
        hpath.cubicTo(cx - 0.28 * r, cy - 1.12 * r, cx - 0.06 * r, cy - 0.76 * r, cx, cy - 0.46 * r)
        hpath.cubicTo(cx + 0.06 * r, cy - 0.76 * r, cx + 0.28 * r, cy - 1.12 * r, cx + 0.64 * r, cy - 0.96 * r)
        hpath.cubicTo(cx + 1.20 * r, cy - 0.72 * r, cx + 1.15 * r, cy + 0.30 * r, cx, cy + 1.0 * r)
        p.drawPath(hpath)
    elif kind == "picked":
        banner = QPolygonF([QPointF(9.0, 6.0), QPointF(26.0, 11.5), QPointF(9.0, 17.5)])
        grad = QLinearGradient(9.0, 6.0, 9.0, 18.0)
        grad.setColorAt(0.0, QColor("#F87171"))
        grad.setColorAt(0.5, QColor("#DC2626"))
        grad.setColorAt(1.0, QColor("#991B1B"))
        p.setPen(QPen(QColor("#7F1D1D"), 1.2))
        p.setBrush(grad)
        p.drawPolygon(banner)
        p.setPen(QPen(QColor("#94A3B8"), 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(8, 5, 8, 27)
    elif kind == "rejected":
        p.setPen(QPen(QColor("#94A3B8"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawLine(8, 5, 8, 27)
        banner = QPolygonF([QPointF(8.0, 6.0), QPointF(25.0, 11.5), QPointF(8.0, 17.5)])
        p.drawPolygon(banner)
        p.setPen(QPen(QColor("#EF4444"), 2.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(5, 26, 27, 5)
    elif kind == "recently_added":
        p.setPen(QPen(QColor("#2563EB"), 2.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(16.0, 16.0), 10.5, 10.5)
        p.drawLine(QPointF(16.0, 9.2), QPointF(16.0, 16.4))
        p.drawLine(QPointF(16.0, 16.4), QPointF(21.4, 19.2))
    else:  # unflagged
        p.setPen(QPen(QColor("#94A3B8"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawLine(8, 5, 8, 27)
        banner = QPolygonF([QPointF(8.0, 6.0), QPointF(25.0, 11.5), QPointF(8.0, 17.5)])
        p.drawPolygon(banner)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class _NoRowIndicatorStyle(QProxyStyle):
    """Suppresses Windows 11 PE_PanelItemViewRow so no x=0 vertical bar paints on tree rows."""

    def drawPrimitive(
        self,
        element: QStyle.PrimitiveElement,
        option: Any,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        if element == QStyle.PrimitiveElement.PE_PanelItemViewRow:
            return
        super().drawPrimitive(element, option, painter, widget)


class _LeftNavItemDelegate(QStyledItemDelegate):
    """Paints calm borderless selection pills distinguishing primary vs. auto-included rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._star_pixmap: QPixmap | None = None

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens

    def _get_star_pixmap(self) -> QPixmap:
        if self._star_pixmap is None or self._star_pixmap.isNull():
            self._star_pixmap = make_wlpg_icon("star_filled", 14).pixmap(14, 14)
        return self._star_pixmap

    def sizeHint(self, option: QStyleOptionViewItem, index: Any) -> QSize:
        sz = super().sizeHint(option, index)
        if index.data(_NODE_TYPE_ROLE) == "rating":
            r_val = int(index.data(_NODE_PAYLOAD_ROLE) or 0)
            if r_val > 0:
                sz.setWidth(sz.width() + r_val * 15 + 5)
        return sz

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: Any) -> None:
        tree = self.parent()
        sel_model = tree.selectionModel() if isinstance(tree, QTreeWidget) else None
        is_sel = bool(option.state & QStyle.StateFlag.State_Selected) or (
            sel_model is not None and bool(sel_model.isSelected(index))
        )
        tok = self._tokens
        fg_col: QColor | None = None
        if is_sel:
            has_focus = bool(tree.hasFocus()) if isinstance(tree, QWidget) else bool(
                option.state & QStyle.StateFlag.State_Active
            )
            is_desc = bool(index.data(_DESCENDANT_SELECTED_ROLE))
            if not has_focus:
                bg_col = QColor(tok.nav_sel_unfocused_bg or tok.bg_card)
                if is_desc:
                    bg_col.setAlpha(165)
                fg_col = QColor(tok.nav_sel_unfocused_text or tok.text_primary)
            elif is_desc:
                bg_col = QColor(tok.nav_sel_sub_bg or tok.selection_bg)
                fg_col = QColor(tok.nav_sel_sub_text or tok.text_primary)
            else:
                bg_col = QColor(tok.nav_sel_bg or tok.selection_bg)
                fg_col = QColor(tok.nav_sel_text or tok.text_primary)

            radius = 4.0 if tok.style_family == "modern" else 2.0
            pill = option.rect.adjusted(1, 1, -2, -1)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_col)
            painter.drawRoundedRect(pill, radius, radius)
            painter.restore()

        r_stars = 0
        if index.data(_NODE_TYPE_ROLE) == "rating":
            r_stars = max(0, min(5, int(index.data(_NODE_PAYLOAD_ROLE) or 0)))

        opt = QStyleOptionViewItem(option)
        if is_sel and fg_col is not None:
            opt.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
            opt.palette.setColor(QPalette.ColorRole.Text, fg_col)
            opt.palette.setColor(QPalette.ColorRole.HighlightedText, fg_col)

        if r_stars <= 0:
            super().paint(painter, opt, index)
            return

        count_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        widget = tree if isinstance(tree, QWidget) else None
        style = widget.style() if widget is not None else QApplication.style()
        self.initStyleOption(opt, index)
        if is_sel and fg_col is not None:
            opt.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
            opt.palette.setColor(QPalette.ColorRole.Text, fg_col)
            opt.palette.setColor(QPalette.ColorRole.HighlightedText, fg_col)
        opt.text = ""
        opt.icon = QIcon()
        opt.features &= ~(
            QStyleOptionViewItem.ViewItemFeature.HasDisplay
            | QStyleOptionViewItem.ViewItemFeature.HasDecoration
        )
        # Draw only checkbox and item chrome directly; super().paint() re-runs initStyleOption().
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        check_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, opt, widget)
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        star_pm = self._get_star_pixmap()
        star_sz = 14
        star_step = 15
        sx = (check_rect.right() + 6) if check_rect.isValid() else (text_rect.left() + 2)
        sy = option.rect.top() + (option.rect.height() - star_sz) // 2

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for i in range(r_stars):
            painter.drawPixmap(sx + i * star_step, sy, star_sz, star_sz, star_pm)
        if count_text:
            tx = sx + r_stars * star_step + 5
            tw = max(0, option.rect.right() - tx - 4)
            painter.setFont(option.font)
            painter.setPen(fg_col if fg_col is not None else QColor(tok.text_primary))
            painter.drawText(
                QRect(tx, option.rect.top(), tw, option.rect.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                count_text,
            )
        painter.restore()


class _LeftNavTree(QTreeWidget):
    """Custom tree widget supporting Left and Right click drag-and-drop file moves/copies onto folder nodes,
    and hierarchical drag-and-drop of descriptive tags onto other tags or root."""

    files_dropped = Signal(int, str, list, bool)  # target_folder_id, target_folder_path, [file_path_str], is_copy
    folder_dropped = Signal(int, str, int, str, bool)  # src_fid, src_path, dst_fid, dst_path, is_copy
    tag_dropped = Signal(int, object)  # source_tag_id, target_tag_id (int | None)
    media_dropped_on_album = Signal(int, str, list, list)  # album_id, album_name, media_ids, file_paths
    media_dropped_on_tag = Signal(int, str, list, list)    # tag_id, tag_name, media_ids, file_paths
    f2_rename_requested = Signal()
    delete_selected_requested = Signal()

    _active_drag_button: Qt.MouseButton = Qt.LeftButton

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self._drop_hover_item: QTreeWidgetItem | None = None
        self._last_drag_buttons: Qt.MouseButtons = Qt.NoButton
        self._auto_right_drop_action: str | None = None  # For headless testing ("move" | "copy" | "cancel")
        self._drag_start_pos: QPoint | None = None
        self._drag_start_item: QTreeWidgetItem | None = None
        self._drag_button: Qt.MouseButton = Qt.LeftButton
        self._last_drag_end_time: float = 0.0
        self._is_dark: bool = False

        # Non-interfering child badge inside viewport (never steals WindowFromPoint during Windows OLE DoDragDrop)
        self._drag_badge = QFrame(self.viewport())
        self._drag_badge.setObjectName("NavDragBadge")
        self._drag_badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        badge_lay = QHBoxLayout(self._drag_badge)
        badge_lay.setContentsMargins(7, 2, 8, 2)
        badge_lay.setSpacing(5)
        self._drag_badge_icon = QLabel(self._drag_badge)
        self._drag_badge_icon.setFixedSize(14, 14)
        self._drag_badge_icon.hide()
        self._drag_badge_text = QLabel(self._drag_badge)
        badge_lay.addWidget(self._drag_badge_icon)
        badge_lay.addWidget(self._drag_badge_text)
        self._apply_drag_badge_style(False)
        self._drag_badge.hide()

        self._drag_expand_timer = QTimer(self)
        self._drag_expand_timer.setSingleShot(True)
        self._drag_expand_timer.setInterval(450)
        self._drag_expand_timer.timeout.connect(self._on_drag_expand_timeout)

    def _apply_drag_badge_style(self, is_dark: bool = False, theme_name: str | None = None) -> None:
        self._is_dark = bool(is_dark)
        tok = get_theme_tokens(theme_name, is_dark=self._is_dark)
        text_col = tok.text_primary if tok.is_dark else "#003399"
        self._drag_badge.setStyleSheet(
            f"""
            QFrame#NavDragBadge {{
                background-color: {tok.bg_elevated};
                border: 1px solid {tok.accent};
                border-radius: 3px;
            }}
            QFrame#NavDragBadge QLabel {{
                background: transparent;
                color: {text_col};
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 600;
            }}
            """
        )

    def _set_drag_badge(self, text: str, icon_kind: str | None = None) -> None:
        self._drag_badge_text.setText(text)
        if icon_kind:
            pix = make_wlpg_icon(icon_kind, 14).pixmap(14, 14)
            if not pix.isNull():
                self._drag_badge_icon.setPixmap(pix)
                self._drag_badge_icon.show()
            else:
                self._drag_badge_icon.hide()
        else:
            self._drag_badge_icon.hide()
        self._drag_badge.adjustSize()

    def event(self, ev: QEvent) -> bool:
        if ev.type() == QEvent.Type.ShortcutOverride and isinstance(ev, QKeyEvent):
            if ev.key() == Qt.Key.Key_F2 and ev.modifiers() == Qt.KeyboardModifier.NoModifier:
                cur = self.currentItem()
                if cur is not None and cur.data(0, _NODE_TYPE_ROLE) in ("folder", "tag", "album"):
                    ev.accept()
                    return True
        return super().event(ev)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() == Qt.Key.Key_F2
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and self.state() != QAbstractItemView.State.EditingState
        ):
            cur = self.currentItem()
            if cur is not None and cur.data(0, _NODE_TYPE_ROLE) in ("folder", "tag", "album"):
                self.f2_rename_requested.emit()
                event.accept()
                return
        if (
            event.key() == Qt.Key.Key_Delete
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and self.state() != QAbstractItemView.State.EditingState
        ):
            has_alb = any(
                it.data(0, _NODE_TYPE_ROLE) in ("album", "smart_album")
                for it in self.selectedItems()
            )
            if has_alb:
                self.delete_selected_requested.emit()
                event.accept()
                return
        super().keyPressEvent(event)

    def _apply_context_menu_style(self, menu: QMenu) -> None:
        menu.setStyleSheet(menu_stylesheet(is_dark=self._is_dark))

    def _show_right_drop_menu(self) -> str:
        """Shows Move here / Copy here / Cancel menu for right-click drag-and-drop."""
        if self._auto_right_drop_action in ("move", "copy", "cancel"):
            return self._auto_right_drop_action
        menu = QMenu(self)
        self._apply_context_menu_style(menu)
        act_move = menu.addAction("Move here")
        f = act_move.font()
        f.setBold(True)
        act_move.setFont(f)
        act_copy = menu.addAction("Copy here")
        menu.addSeparator()
        act_cancel = menu.addAction("Cancel")
        chosen = menu.exec(QCursor.pos())
        if chosen == act_move:
            return "move"
        if chosen == act_copy:
            return "copy"
        return "cancel"

    def _is_right_drag_event(self, event: QDragMoveEvent | QDropEvent) -> bool:
        from src.ui.grid_view import ThumbnailGridView

        return bool(
            event.mimeData().data("application/x-photogallery64-drag-button") == b"right"
            or _LeftNavTree._active_drag_button == Qt.RightButton
            or getattr(ThumbnailGridView, "_active_drag_button", Qt.LeftButton) == Qt.RightButton
            or (self._last_drag_buttons & Qt.RightButton)
            or (event.buttons() & Qt.RightButton)
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.RightButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            if item is None:
                item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))
            if item is not None and item.data(0, _NODE_TYPE_ROLE) == "folder":
                self._drag_start_pos = pos
                self._drag_start_item = item
                self._drag_button = Qt.RightButton
            else:
                self._drag_start_pos = None
                self._drag_start_item = None
            # Do not mutate tree selection or currentItem on right-click (prevents jumping to top)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            if item is None:
                item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))
            if item is not None and item.data(0, _NODE_TYPE_ROLE) in ("tag", "folder"):
                self._drag_start_pos = pos
                self._drag_start_item = item
                self._drag_button = Qt.LeftButton
            else:
                self._drag_start_pos = None
                self._drag_start_item = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_start_item is not None
            and self._drag_start_pos is not None
            and (event.buttons() & self._drag_button)
        ):
            dist = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
            if dist >= QApplication.startDragDistance():
                item = self._drag_start_item
                drag_btn = self._drag_button
                self._drag_start_item = None
                self._drag_start_pos = None
                ntype = item.data(0, _NODE_TYPE_ROLE)
                if ntype == "tag":
                    self._start_tag_drag(item)
                elif ntype == "folder":
                    self._start_folder_drag(item, drag_button=drag_btn)
                return
            # Suppress Qt drag-selection jitter before startDragDistance() to avoid duplicate selection signals
            if self._drag_button == Qt.LeftButton and not (event.modifiers() & Qt.ShiftModifier):
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_start_item = None
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def _start_folder_drag(
        self, item: QTreeWidgetItem, drag_button: Qt.MouseButton = Qt.LeftButton
    ) -> None:
        fid = item.data(0, _NODE_PAYLOAD_ROLE)
        fpath = str(item.data(0, _OLD_PATH_ROLE) or item.toolTip(0) or "")
        if fid is None or not fpath:
            return
        fname = str(item.data(0, _OLD_NAME_ROLE) or item.text(0))

        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-photogallery-folder-id", QByteArray(str(int(fid)).encode("ascii")))
        mime.setData("application/x-photogallery-folder-path", QByteArray(fpath.encode("utf-8")))
        mime.setData(
            "application/x-photogallery64-drag-button",
            b"right" if drag_button == Qt.RightButton else b"left",
        )
        # Omit setText() so Windows OLE targets receive CF_HDROP instead of plain-text paths.
        mime.setUrls([QUrl.fromLocalFile(fpath)])
        drag.setMimeData(mime)

        pix = self._create_folder_drag_pixmap(fname)
        drag.setPixmap(pix)
        drag.setHotSpot(QPoint(12, 12))

        _LeftNavTree._active_drag_button = drag_button
        try:
            drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)
        finally:
            _LeftNavTree._active_drag_button = Qt.LeftButton
            self._last_drag_end_time = time.monotonic()

    def _create_folder_drag_pixmap(self, folder_name: str) -> QPixmap:
        font = QFont("Segoe UI", 9)
        fm = QFontMetrics(font)
        text_w = fm.horizontalAdvance(folder_name)
        h = 24
        w = 26 + text_w + 10
        pix = QPixmap(w, h)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor(255, 255, 255, 235))
        p.setPen(QPen(QColor("#A0B8D0"), 1))
        p.drawRoundedRect(0, 0, w - 1, h - 1, 3, 3)

        folder_icon = make_wlpg_icon("folder", 14)
        if not folder_icon.isNull():
            p.drawPixmap(5, 5, folder_icon.pixmap(14, 14))
        p.setFont(font)
        p.setPen(QColor("#000000"))
        p.drawText(24, 16, folder_name)
        p.end()
        return pix

    def _is_valid_folder_drop_target(
        self,
        target_item: QTreeWidgetItem,
        source_folder_id: int,
        source_folder_path: str,
        *,
        allow_same_parent: bool = False,
    ) -> bool:
        if target_item.data(0, _NODE_TYPE_ROLE) != "folder":
            return False
        target_id = target_item.data(0, _NODE_PAYLOAD_ROLE)
        if target_id is None or int(target_id) == int(source_folder_id):
            return False

        cur = target_item.parent()
        while cur is not None:
            if cur.data(0, _NODE_TYPE_ROLE) == "folder" and cur.data(0, _NODE_PAYLOAD_ROLE) == source_folder_id:
                return False
            cur = cur.parent()

        target_path = str(target_item.data(0, _OLD_PATH_ROLE) or target_item.toolTip(0) or "")
        if source_folder_path and target_path:
            norm_src = os.path.normcase(os.path.normpath(source_folder_path))
            norm_dst = os.path.normcase(os.path.normpath(target_path))
            if norm_dst == norm_src or norm_dst.startswith(norm_src + os.sep):
                return False
            if not allow_same_parent and os.path.normcase(os.path.dirname(norm_src)) == norm_dst:
                return False

        return True

    def _start_tag_drag(self, item: QTreeWidgetItem) -> None:
        tid = item.data(0, _NODE_PAYLOAD_ROLE)
        if tid is None:
            return
        tname = item.data(0, _OLD_NAME_ROLE) or item.text(0).split(" (")[0]

        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-photogallery-tag-id", QByteArray(str(tid).encode()))
        mime.setText(tname)
        drag.setMimeData(mime)

        pix = self._create_tag_drag_pixmap(tname)
        drag.setPixmap(pix)
        drag.setHotSpot(QPoint(12, 12))

        drag.exec(Qt.MoveAction, Qt.MoveAction)

    def _create_tag_drag_pixmap(self, tag_name: str) -> QPixmap:
        font = QFont("Segoe UI", 9)
        fm = QFontMetrics(font)
        text_w = fm.horizontalAdvance(tag_name)
        h = 24
        w = 26 + text_w + 10
        pix = QPixmap(w, h)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor(255, 255, 255, 235))
        p.setPen(QPen(QColor("#A0B8D0"), 1))
        p.drawRoundedRect(0, 0, w - 1, h - 1, 3, 3)

        tag_icon = make_wlpg_icon("tag", 14)
        if not tag_icon.isNull():
            p.drawPixmap(5, 5, tag_icon.pixmap(14, 14))
        p.setFont(font)
        p.setPen(QColor("#000000"))
        p.drawText(24, 16, tag_name)
        p.end()
        return pix

    def _is_valid_tag_drop_target(self, target_item: QTreeWidgetItem, source_tag_id: int) -> bool:
        ntype = target_item.data(0, _NODE_TYPE_ROLE)
        if ntype not in ("tag", "section_tags"):
            return False

        if ntype == "tag":
            target_id = target_item.data(0, _NODE_PAYLOAD_ROLE)
            # Cannot drop onto itself
            if target_id == source_tag_id:
                return False

            # Cannot drop onto a descendant of source tag
            cur = target_item.parent()
            while cur is not None:
                if cur.data(0, _NODE_TYPE_ROLE) == "tag" and cur.data(0, _NODE_PAYLOAD_ROLE) == source_tag_id:
                    return False
                cur = cur.parent()

        return True

    def _on_drag_expand_timeout(self) -> None:
        if (
            self._drop_hover_item is not None
            and self._drop_hover_item.childCount() > 0
            and not self._drop_hover_item.isExpanded()
        ):
            self._drop_hover_item.setExpanded(True)

    def _media_drop_target_at(self, pos: QPoint) -> QTreeWidgetItem | None:
        item = self.itemAt(pos)
        if item is None:
            item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))
        if item is not None and item.data(0, _NODE_TYPE_ROLE) in ("folder", "album", "tag"):
            return item
        return None

    def _position_drag_badge(self, pos: QPoint, *, y_above_offset: int = 22) -> None:
        bx = min(
            max(6, pos.x() + 10),
            max(6, self.viewport().width() - self._drag_badge.width() - 4),
        )
        by = max(2, pos.y() + 18)
        if by + self._drag_badge.height() > self.viewport().height() - 2:
            by = max(2, pos.y() - self._drag_badge.height() - y_above_offset)
        self._drag_badge.move(bx, by)
        self._drag_badge.show()
        self._drag_badge.raise_()

    def _clear_drag_hover(self) -> None:
        self._drag_expand_timer.stop()
        self._drag_badge.hide()
        if self._drop_hover_item is not None:
            self._drop_hover_item = None
            self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drop_hover_item is not None:
            try:
                rect = self.visualItemRect(self._drop_hover_item)
                if rect.isValid():
                    p = QPainter(self.viewport())
                    p.setRenderHint(QPainter.Antialiasing, False)
                    box = rect.adjusted(1, 0, -2, -1)
                    p.setBrush(QColor(204, 232, 255, 95))
                    p.setPen(QPen(QColor("#0078D7"), 1))
                    p.drawRect(box)
                    p.end()
            except (RuntimeError, Exception):
                self._drop_hover_item = None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        md = event.mimeData()
        if md.hasFormat("application/x-photogallery-tag-id"):
            event.setDropAction(Qt.MoveAction)
            event.acceptProposedAction()
            return
        if md.hasFormat("application/x-photogallery-folder-id"):
            if event.buttons() != Qt.NoButton:
                self._last_drag_buttons = event.buttons()
            is_copy = bool(event.modifiers() & Qt.ControlModifier)
            action = Qt.CopyAction if is_copy else Qt.MoveAction
            if action in event.possibleActions():
                event.setDropAction(action)
                event.accept()
            else:
                event.acceptProposedAction()
            return
        if md.hasUrls() or md.hasFormat("application/x-photogallery64-media-ids"):
            if event.buttons() != Qt.NoButton:
                self._last_drag_buttons = event.buttons()
            is_copy = bool(event.modifiers() & Qt.ControlModifier)
            action = Qt.CopyAction if is_copy else Qt.MoveAction
            if action in event.possibleActions():
                event.setDropAction(action)
                event.accept()
            else:
                event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        md = event.mimeData()
        if md.hasFormat("application/x-photogallery-tag-id"):
            pos = event.position().toPoint()
            target_item = self.itemAt(pos)
            if target_item is None:
                target_item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))

            source_id_bytes = md.data("application/x-photogallery-tag-id")
            source_tag_id = int(source_id_bytes.data().decode()) if source_id_bytes else -1

            if target_item is not None and self._is_valid_tag_drop_target(target_item, source_tag_id):
                if self._drop_hover_item is not target_item:
                    self._drop_hover_item = target_item
                    self.viewport().update()
                    if target_item.childCount() > 0 and not target_item.isExpanded():
                        self._drag_expand_timer.start()
                    else:
                        self._drag_expand_timer.stop()

                ntype = target_item.data(0, _NODE_TYPE_ROLE)
                if ntype == "section_tags":
                    target_name = "Descriptive tags"
                else:
                    target_name = target_item.data(0, _OLD_NAME_ROLE) or target_item.text(0).split(" (")[0]

                self._set_drag_badge(f"➔ Move to {target_name}", None)
                self._position_drag_badge(pos, y_above_offset=22)

                event.setDropAction(Qt.MoveAction)
                event.acceptProposedAction()
                return
            self._clear_drag_hover()
            event.ignore()
            return

        if md.hasFormat("application/x-photogallery-folder-id"):
            if event.buttons() != Qt.NoButton:
                self._last_drag_buttons = event.buttons()
            pos = event.position().toPoint()
            target_item = self.itemAt(pos)
            if target_item is None:
                target_item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))

            src_id_bytes = md.data("application/x-photogallery-folder-id")
            src_fid = int(bytes(src_id_bytes.data()).decode("ascii")) if src_id_bytes else -1
            src_path_bytes = md.data("application/x-photogallery-folder-path")
            src_fpath = bytes(src_path_bytes.data()).decode("utf-8", errors="ignore") if src_path_bytes else ""
            is_copy = bool(event.modifiers() & Qt.ControlModifier)
            is_right = self._is_right_drag_event(event)

            if target_item is not None and self._is_valid_folder_drop_target(
                target_item, src_fid, src_fpath, allow_same_parent=(is_copy or is_right)
            ):
                if self._drop_hover_item is not target_item:
                    self._drop_hover_item = target_item
                    self.viewport().update()
                    if target_item.childCount() > 0 and not target_item.isExpanded():
                        self._drag_expand_timer.start()
                    else:
                        self._drag_expand_timer.stop()

                folder_name = target_item.text(0)
                verb = "Copy" if is_copy else "Move"
                self._set_drag_badge(f"➔ {verb} to {folder_name}", None)
                self._position_drag_badge(pos, y_above_offset=22)

                action = Qt.CopyAction if is_copy else Qt.MoveAction
                if action in event.possibleActions():
                    event.setDropAction(action)
                    event.accept()
                else:
                    event.acceptProposedAction()
                return
            self._clear_drag_hover()
            event.ignore()
            return

        if md.hasUrls() or md.hasFormat("application/x-photogallery64-media-ids"):
            if event.buttons() != Qt.NoButton:
                self._last_drag_buttons = event.buttons()
            pos = event.position().toPoint()
            item = self._media_drop_target_at(pos)
            if item is not None:
                if self._drop_hover_item is not item:
                    self._drop_hover_item = item
                    self.viewport().update()
                    if item.childCount() > 0 and not item.isExpanded():
                        self._drag_expand_timer.start()
                    else:
                        self._drag_expand_timer.stop()

                ntype = item.data(0, _NODE_TYPE_ROLE)
                if ntype == "folder":
                    folder_name = item.text(0)
                    is_copy = bool(event.modifiers() & Qt.ControlModifier)
                    verb = "Copy" if is_copy else "Move"
                    self._set_drag_badge(f"➔ {verb} to {folder_name}", None)
                    self._position_drag_badge(pos, y_above_offset=80)
                    action = Qt.CopyAction if is_copy else Qt.MoveAction
                elif ntype == "album":
                    payload = item.data(0, _NODE_PAYLOAD_ROLE)
                    alb_name = str(
                        item.data(0, _OLD_NAME_ROLE)
                        or (payload[1] if isinstance(payload, tuple) and len(payload) > 1 else item.text(0).rsplit(" (", 1)[0])
                    )
                    self._set_drag_badge(f"Add to {alb_name}", "pictures_library")
                    self._position_drag_badge(pos, y_above_offset=24)
                    action = Qt.CopyAction
                else:
                    tag_name = str(item.data(0, _OLD_NAME_ROLE) or item.text(0).rsplit(" (", 1)[0])
                    self._set_drag_badge(f"Apply {tag_name}", "tag")
                    self._position_drag_badge(pos, y_above_offset=24)
                    action = Qt.CopyAction

                if action in event.possibleActions():
                    event.setDropAction(action)
                    event.accept()
                else:
                    event.acceptProposedAction()
                return
            self._clear_drag_hover()
            event.ignore()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._clear_drag_hover()
        super().dragLeaveEvent(event)

    @staticmethod
    def _parse_dropped_media_ids(md: QMimeData) -> list[int]:
        if not md.hasFormat("application/x-photogallery64-media-ids"):
            return []
        raw = bytes(md.data("application/x-photogallery64-media-ids").data()).decode("ascii", errors="ignore")
        out: list[int] = []
        for tok in raw.split(","):
            tok = tok.strip()
            if tok.isdigit():
                out.append(int(tok))
        return out

    def dropEvent(self, event: QDropEvent) -> None:
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item is None:
            item = self.itemAt(QPoint(max(24, self.viewport().width() // 2), pos.y()))
        target_item = item or self._drop_hover_item
        self._clear_drag_hover()

        md = event.mimeData()
        if md.hasFormat("application/x-photogallery-tag-id") and target_item is not None:
            source_id_bytes = md.data("application/x-photogallery-tag-id")
            source_tag_id = int(source_id_bytes.data().decode()) if source_id_bytes else -1
            if self._is_valid_tag_drop_target(target_item, source_tag_id):
                ntype = target_item.data(0, _NODE_TYPE_ROLE)
                target_tag_id = (
                    int(target_item.data(0, _NODE_PAYLOAD_ROLE))
                    if ntype == "tag"
                    else None
                )
                self.tag_dropped.emit(source_tag_id, target_tag_id)
                event.setDropAction(Qt.MoveAction)
                event.acceptProposedAction()
                return

        if md.hasFormat("application/x-photogallery-folder-id") and target_item is not None:
            src_id_bytes = md.data("application/x-photogallery-folder-id")
            src_fid = int(bytes(src_id_bytes.data()).decode("ascii")) if src_id_bytes else -1
            src_path_bytes = md.data("application/x-photogallery-folder-path")
            src_fpath = bytes(src_path_bytes.data()).decode("utf-8", errors="ignore") if src_path_bytes else ""
            is_copy = bool(event.modifiers() & Qt.ControlModifier)
            is_right = self._is_right_drag_event(event)
            self._last_drag_buttons = Qt.NoButton

            if self._is_valid_folder_drop_target(
                target_item, src_fid, src_fpath, allow_same_parent=(is_copy or is_right)
            ):
                dst_fid = int(target_item.data(0, _NODE_PAYLOAD_ROLE))
                dst_fpath = str(target_item.data(0, _OLD_PATH_ROLE) or target_item.toolTip(0) or "")
                if is_right:
                    choice = self._show_right_drop_menu()
                    if choice == "move":
                        if (
                            src_fpath
                            and dst_fpath
                            and os.path.normcase(os.path.dirname(os.path.normpath(src_fpath)))
                            == os.path.normcase(os.path.normpath(dst_fpath))
                        ):
                            event.ignore()
                            return
                        event.setDropAction(Qt.MoveAction)
                        event.accept()
                        self.folder_dropped.emit(src_fid, src_fpath, dst_fid, dst_fpath, False)
                    elif choice == "copy":
                        event.setDropAction(Qt.CopyAction)
                        event.accept()
                        self.folder_dropped.emit(src_fid, src_fpath, dst_fid, dst_fpath, True)
                    else:
                        event.ignore()
                    return
                event.setDropAction(Qt.CopyAction if is_copy else Qt.MoveAction)
                event.accept()
                self.folder_dropped.emit(src_fid, src_fpath, dst_fid, dst_fpath, is_copy)
                return
            event.ignore()
            return

        if (md.hasUrls() or md.hasFormat("application/x-photogallery64-media-ids")) and target_item is not None:
            ntype = target_item.data(0, _NODE_TYPE_ROLE)
            file_paths = [url.toLocalFile() for url in md.urls() if url.isLocalFile()]
            media_ids = self._parse_dropped_media_ids(md)

            if ntype == "album":
                payload = target_item.data(0, _NODE_PAYLOAD_ROLE)
                if isinstance(payload, tuple) and (media_ids or file_paths):
                    aid = int(payload[0])
                    aname = str(target_item.data(0, _OLD_NAME_ROLE) or payload[1])
                    event.setDropAction(Qt.CopyAction)
                    event.accept()
                    self.media_dropped_on_album.emit(aid, aname, media_ids, file_paths)
                    return

            if ntype == "tag":
                tid = target_item.data(0, _NODE_PAYLOAD_ROLE)
                if tid is not None and (media_ids or file_paths):
                    tname = str(target_item.data(0, _OLD_NAME_ROLE) or target_item.text(0).rsplit(" (", 1)[0])
                    event.setDropAction(Qt.CopyAction)
                    event.accept()
                    self.media_dropped_on_tag.emit(int(tid), tname, media_ids, file_paths)
                    return

            if ntype == "folder":
                fid = target_item.data(0, _NODE_PAYLOAD_ROLE)
                fpath = target_item.data(0, _OLD_PATH_ROLE) or target_item.toolTip(0)
                if fid is not None and file_paths:
                    is_right = self._is_right_drag_event(event)
                    self._last_drag_buttons = Qt.NoButton

                    if is_right:
                        choice = self._show_right_drop_menu()
                        if choice == "move":
                            event.setDropAction(Qt.MoveAction)
                            event.accept()
                            self.files_dropped.emit(int(fid), str(fpath), file_paths, False)
                        elif choice == "copy":
                            event.setDropAction(Qt.CopyAction)
                            event.accept()
                            self.files_dropped.emit(int(fid), str(fpath), file_paths, True)
                        else:
                            event.ignore()
                        return
                    is_copy = bool(event.modifiers() & Qt.ControlModifier)
                    event.setDropAction(Qt.CopyAction if is_copy else Qt.MoveAction)
                    event.accept()
                    self.files_dropped.emit(int(fid), str(fpath), file_paths, is_copy)
                    return
        self._last_drag_buttons = Qt.NoButton
        event.ignore()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.viewport().update()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.viewport().update()

    def drawRow(self, painter: QPainter, options: QStyleOptionViewItem, index: QModelIndex) -> None:
        """Clear row-level selection before drawRow so Windows 11 never paints an x=0 vertical indicator bar."""
        opt = QStyleOptionViewItem(options)
        opt.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        super().drawRow(painter, opt, index)

    def drawBranches(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        """Paint a crisp vector disclosure chevron beside nodes with children (or pending deferred roots)."""
        model = self.model()
        if not index.isValid() or model is None:
            return
        item = self.itemFromIndex(index)
        has_kids = model.hasChildren(index) or (
            item is not None
            and item.childIndicatorPolicy() == QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
        )
        if not has_kids:
            return
        indent = max(12, self.indentation())
        chev_rect = QRect(rect.right() - indent + 1, rect.top(), indent, rect.height())
        is_dark = getattr(self, "_is_dark", False)
        col = QColor("#94A3B8") if is_dark else QColor("#64748B")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(col, 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = float(chev_rect.center().x())
        cy = float(chev_rect.center().y())
        if self.isExpanded(index):
            painter.drawLine(QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2.0))
            painter.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 3.5, cy - 1.5))
        else:
            painter.drawLine(QPointF(cx - 1.5, cy - 3.5), QPointF(cx + 2.0, cy))
            painter.drawLine(QPointF(cx + 2.0, cy), QPointF(cx - 1.5, cy + 3.5))
        painter.restore()


class LeftNavigationDock(QDockWidget):
    """
    Unified collapsible Left Navigation Pane.
    Produces an immutable FilterQuerySpec in <1ms whenever any filter node is clicked or toggled.
    """

    filter_changed = Signal()
    folder_add_requested = Signal()
    folder_remove_requested = Signal(int, str, str)  # folder_id, folder_path, folder_name
    folder_about_to_rename = Signal(str)  # old_path (release watcher handles before os.rename)
    folder_renamed = Signal(str, str, str)  # old_path, new_path, new_name
    folder_created = Signal(str)  # new_folder_path
    folder_deleted = Signal(int, str)  # folder_id, folder_path
    favourite_path_selected = Signal(str)
    favourite_filter_requested = Signal(bool)
    files_dropped_on_folder = Signal(int, str, list, bool)
    folder_dropped_on_folder = Signal(int, str, int, str, bool)
    folder_paste_requested = Signal(int, str)
    people_directory_requested = Signal()
    albums_view_requested = Signal()
    timeline_view_requested = Signal()
    places_root_clicked = Signal()
    cameras_root_clicked = Signal()
    subjects_root_clicked = Signal()
    albums_section_requested = Signal(str)  # "all" | "my" | "smart"
    dates_section_requested = Signal()
    section_order_changed = Signal(list)
    tag_hierarchy_changed = Signal()
    place_selected = Signal(str, str, str)  # country, state, city
    subject_selected = Signal(str, str)     # subject_key, display_label
    subjects_selected = Signal(list)        # list[(subject_key, display_label)]
    subjects_section_clicked = Signal()
    new_album_requested = Signal()
    rename_album_requested = Signal(int, str)
    delete_album_requested = Signal(int, str)
    delete_albums_requested = Signal(list)  # list[(album_id, name)]
    new_smart_album_requested = Signal()
    edit_smart_album_requested = Signal(int)
    rename_smart_album_requested = Signal(int, str)
    delete_smart_album_requested = Signal(int, str)
    delete_smart_albums_requested = Signal(list)  # list[(smart_album_id, name)]
    save_filter_as_smart_album_requested = Signal()
    album_create_movie_requested = Signal(str, object)  # (album_kind, album_identifier)
    album_create_web_gallery_requested = Signal(str, object)  # (album_kind, album_identifier)
    folder_options_requested = Signal(int)  # folder_id
    folder_locate_requested = Signal(int, str, str)  # folder_id, folder_path, folder_name
    folder_best_shots_requested = Signal(int)  # folder_id
    private_mode_toggled = Signal(bool)  # include_private
    flag_filter_requested = Signal(object)  # int | None (1=picked, -1=rejected, 0=unflagged, None=all)
    builtin_smart_albums_changed = Signal()
    builtin_smart_album_requested = Signal(str)
    manage_tags_requested = Signal()
    customize_subjects_requested = Signal()
    hide_subject_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Navigation", parent)
        self.setObjectName("LeftNavigationDock")
        self.setFeatures(
            QDockWidget.DockWidgetClosable
        )
        # Hide the dock titlebar so the left pane starts cleanly with the tree like WLPG
        self.setTitleBarWidget(QWidget(self))
        self.setMinimumWidth(200)

        # Internal filter state
        self._folder_id: int | None = None
        self._folder_ids: list[int] = []
        self._folder_name: str = "All folders"
        self._folder_names: list[str] = []
        self._include_subfolders: bool = True
        self._date_year: int | None = None
        self._date_month: int | None = None
        self._date_day: int | None = None
        self._dates: list[tuple[int, int | None, int | None]] = []
        self._include_tag_ids: set[int] = set()
        self._exclude_tag_ids: set[int] = set()
        self._tag_boolean_mode: Literal["AND", "OR"] = "OR"
        self._untagged_only: bool = False
        self._person_ids: set[int] = set()
        self._person_boolean_mode: Literal["AND", "OR"] = "OR"
        self._ratings: set[int] = set()
        self._flagged_only: bool = False
        self._flag_filter: int | None = None
        self._edited_only: bool = False
        self._edited_filter: int | None = None
        self._maintenance_filter: str | None = None
        self._media_type: str = "all"
        self._orientation_filter: Literal["all", "landscape", "portrait"] = "all"
        self._iso_bucket: str | None = None
        self._focal_bucket: str | None = None
        self._aperture_bucket: str | None = None
        self._lens_model: str | None = None
        self._lens_filter: str | None = None
        self._film_mode_filter: str | None = None
        self._color_ids: list[str] = []
        self._favourite_paths: list[str] = []
        self._location_country: str | None = None
        self._location_state: str | None = None
        self._location_city: str | None = None
        self._locations: list[tuple[str, str, str]] = []
        self._camera_model: str | None = None
        self._camera_models: list[str] = []
        self._active_subject_key: str | None = None
        self._active_subject_label: str = ""
        self._active_subject_keys: list[str] = []
        self._active_subject_labels: list[str] = []
        self._album_id: int | None = None
        self._album_ids: list[int] = []
        self._album_name: str = ""
        self._album_names: list[str] = []
        self._smart_album_id: int | None = None
        self._smart_album_ids: list[int] = []
        self._smart_album_name: str = ""
        self._smart_album_names: list[str] = []
        self._smart_album_rules: str | None = None
        self._dates_section_active: bool = False

        # Section visibility state (Options dialog)
        self._show_albums: bool = True
        self._show_dates: bool = True
        self._show_tags: bool = True
        self._show_people: bool = True
        self._show_ratings: bool = True
        self._show_places: bool = True
        self._show_cameras: bool = False
        self._show_subjects: bool = False
        self._show_smart_favourites: bool = True
        self._show_smart_picked: bool = True
        self._show_smart_rejected: bool = True
        self._show_smart_unflagged: bool = False
        self._show_smart_recently_added: bool = True
        self._show_smart_last_import: bool = True
        from src.ui.smart_album_visibility import load_builtin_smart_visibility_prefs as _load_sv
        self._show_smart_maint: dict[str, bool] = dict(_load_sv()["maintenance"])
        self._maint_group_item: QTreeWidgetItem | None = None
        self._default_section_order: tuple[str, ...] = (
            "all_media",
            "section_albums",
            "section_dates",
            "section_people",
            "section_tags",
            "section_ratings",
            "section_places",
            "section_cameras",
            "section_subjects",
        )
        self._section_order: list[str] = list(self._default_section_order)

        # Fast lookup maps for tree items
        self._album_items: dict[int, QTreeWidgetItem] = {}
        self._smart_album_items: dict[int, QTreeWidgetItem] = {}
        self._smart_album_count_cache: dict[int, int] = {}
        self._smart_album_count_gen: int = 0
        self._active_smart_count_workers: set[Any] = set()
        self._maint_items: dict[str, QTreeWidgetItem] = {}
        self._maint_count_cache: dict[str, int] = {}
        self._maint_count_gen: int = 0
        self._active_maint_count_workers: set[Any] = set()
        self._async_maintenance_counts: bool | None = None
        self._folder_items: dict[int, QTreeWidgetItem] = {}
        self._tag_items: dict[int, QTreeWidgetItem] = {}
        self._person_items: dict[int, QTreeWidgetItem] = {}
        self._rating_items: dict[int, QTreeWidgetItem] = {}
        self._camera_items: dict[str, QTreeWidgetItem] = {}
        self._subject_items: dict[str, QTreeWidgetItem] = {}
        self._subject_counts: dict[str, int] = {}
        self._date_days_by_ym: dict[tuple[int, int], list[tuple[int, str, int]]] = {}
        self._populated_date_months: set[tuple[int, int]] = set()
        self._person_avatar_icon_cache: dict[tuple[int, int], QIcon] = {}
        self._current_theme_mode: str = "wlpg_aero"
        self._updating_tree: bool = False
        self._checkbox_just_changed: bool = False
        self._descendant_selected_items: list[QTreeWidgetItem] = []
        self._folder_expansion_restored: bool = False
        self._expand_save_timer = QTimer(self)
        self._expand_save_timer.setSingleShot(True)
        self._expand_save_timer.setInterval(200)
        self._expand_save_timer.timeout.connect(self._persist_expanded_folders)

        # Build UI
        container = QFrame(self)
        container.setObjectName("LeftNavContainer")
        container.setMinimumWidth(200)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Keep btn_private_mode attribute for signal/API compatibility, but keep it hidden
        # (Private Mode is controlled cleanly from the File menu).
        self.btn_private_mode = QPushButton("🔒 Private: Locked", container)
        self.btn_private_mode.setCheckable(True)
        self.btn_private_mode.setChecked(False)
        self.btn_private_mode.setVisible(False)
        self.btn_private_mode.toggled.connect(self._on_private_btn_toggled)

        # Unified QTreeWidget occupying the primary vertical area (matches main_ui.png)
        self.tree = _LeftNavTree(container)
        self.tree.setObjectName("LeftNavTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setAnimated(True)
        self.tree.setFrameShape(QFrame.NoFrame)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemExpanded.connect(self._on_tree_item_expanded)
        self._pending_sections: set[str] = set()
        self.tree.itemCollapsed.connect(self._on_tree_item_collapsed)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.tree.files_dropped.connect(self.files_dropped_on_folder)
        self.tree.folder_dropped.connect(self.folder_dropped_on_folder)
        self.tree.tag_dropped.connect(self._on_tag_dropped)
        self.tree.media_dropped_on_album.connect(self._on_media_dropped_on_album)
        self.tree.media_dropped_on_tag.connect(self._on_media_dropped_on_tag)
        self.tree.f2_rename_requested.connect(self._on_f2_rename_current_item)
        self.tree.delete_selected_requested.connect(self._on_tree_delete_requested)
        self._creating_tag_item: QTreeWidgetItem | None = None
        self._creating_tag_parent_id: int | None = None
        self._renaming_item: QTreeWidgetItem | None = None
        self._renaming_kind: str = ""
        self._renaming_id: int = 0
        self._renaming_old_name: str = ""
        self._renaming_display_text: str = ""
        self._context_menu_keep_scroll: bool = False
        self._clipboard_mime: QMimeData | None = None
        self._nav_delegate = _LeftNavItemDelegate(self.tree)
        self.tree.setItemDelegate(self._nav_delegate)
        self._nav_delegate.closeEditor.connect(self._on_tree_close_editor)
        app_style = QApplication.style()
        style_key = app_style.objectName() if app_style is not None else ""
        self._tree_proxy_style = _NoRowIndicatorStyle(style_key) if style_key else _NoRowIndicatorStyle()
        self.tree.setStyle(self._tree_proxy_style)
        layout.addWidget(self.tree, 1)

        # Clean bottom footer with only the Subfolders toggle
        footer = QFrame(container)
        footer.setObjectName("LeftNavFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 4, 10, 5)
        footer_layout.setSpacing(4)

        self.chk_subfolders = QCheckBox("Subfolders", footer)
        self.chk_subfolders.setToolTip("Include subfolders when a folder is selected")
        self.chk_subfolders.setChecked(True)
        self.chk_subfolders.toggled.connect(self._on_subfolders_toggled)
        footer_layout.addWidget(self.chk_subfolders)
        footer_layout.addStretch(1)

        layout.addWidget(footer, 0)

        self.setWidget(container)
        self._apply_stylesheet()
        self._init_root_sections()
        icon_provider.signals.theme_changed.connect(self._on_icon_theme_changed)

    def sizeHint(self) -> QSize:
        return QSize(230, 600)

    def _on_icon_theme_changed(self, _theme_name: str = "") -> None:
        self.refresh_icons()

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        self._current_theme_mode = tok.name
        self._dark_mode = tok.is_dark
        self._is_dark = tok.is_dark
        if hasattr(self, "_nav_delegate"):
            self._nav_delegate.set_tokens(tok)
        self.setStyleSheet(left_nav_qss(tok))
        if hasattr(self, "tree") and hasattr(self.tree, "_apply_drag_badge_style"):
            self.tree._apply_drag_badge_style(tok.is_dark, tok.name)
        self._sync_tree_item_colors()
        self.refresh_icons()

    def _apply_stylesheet(self) -> None:
        tok = get_theme_tokens(getattr(self, "_current_theme_mode", "wlpg_aero"))
        if hasattr(self, "_nav_delegate"):
            self._nav_delegate.set_tokens(tok)
        self.setStyleSheet(left_nav_qss(tok))

    def set_dark_mode(self, is_dark: bool) -> None:
        cur = get_theme_tokens(getattr(self, "_current_theme_mode", None), is_dark=bool(is_dark))
        if cur.is_dark != bool(is_dark):
            target = "dark" if is_dark else ("modern" if cur.style_family == "modern" else "wlpg_aero")
        else:
            target = cur.name
        self.apply_theme_mode(target)

    def _sync_tree_item_colors(self) -> None:
        tok = get_theme_tokens(getattr(self, "_current_theme_mode", "wlpg_aero"))
        sec_brush = QBrush(QColor("#93C5FD" if tok.is_dark else "#1E395B"))
        prev_updating = self._updating_tree
        self._updating_tree = True
        self.tree.blockSignals(True)
        try:
            for i in range(self.tree.topLevelItemCount()):
                top = self.tree.topLevelItem(i)
                if top is not None:
                    top.setForeground(0, sec_brush)
            for sub_root in (
                getattr(self, "root_my_albums", None),
                getattr(self, "root_smart_albums", None),
            ):
                if sub_root is not None:
                    sub_root.setForeground(0, sec_brush)
            for t_item in getattr(self, "_tag_items", {}).values():
                if t_item is not None:
                    state = t_item.data(0, _TAG_FILTER_STATE_ROLE) or "neutral"
                    self._apply_tag_item_visual_state(t_item, state)
        finally:
            self.tree.blockSignals(False)
            self._updating_tree = prev_updating

    def refresh_icons(self) -> None:
        """Updates all tree item icons in-place when the icon theme changes in Options."""
        try:
            if not hasattr(self, "tree") or self.tree is None:
                return
            self.tree.blockSignals(True)
        except RuntimeError:
            return
        try:
            folder_icon = make_wlpg_icon("folder", 16)
            pic_lib_icon = make_wlpg_icon("pictures_library", 16)
            vid_lib_icon = make_wlpg_icon("videos_library", 16)
            cal_icon = make_wlpg_icon("calendar", 16)
            tag_icon = make_wlpg_icon("tag", 16)
            person_icon = make_wlpg_icon("person", 16)
            star_icon = make_wlpg_icon("star_filled", 16)
            empty_star_icon = make_wlpg_icon("star_empty", 16)
            places_icon = make_wlpg_icon("geotag", 16)
            cam_icon = make_wlpg_icon("camera", 16)
            subj_icon = make_wlpg_icon("subjects", 16)

            if hasattr(self, "root_all") and self.root_all is not None:
                self.root_all.setIcon(0, make_wlpg_icon("all_media", 16))
            if hasattr(self, "root_dates") and self.root_dates is not None:
                self.root_dates.setIcon(0, cal_icon)
            if hasattr(self, "root_people") and self.root_people is not None:
                self.root_people.setIcon(0, person_icon)
            if hasattr(self, "root_tags") and self.root_tags is not None:
                self.root_tags.setIcon(0, tag_icon)
            if hasattr(self, "root_ratings") and self.root_ratings is not None:
                self.root_ratings.setIcon(0, star_icon)
            if hasattr(self, "root_places") and self.root_places is not None:
                self.root_places.setIcon(0, places_icon)
            if hasattr(self, "root_cameras") and self.root_cameras is not None:
                self.root_cameras.setIcon(0, cam_icon)
            if hasattr(self, "root_subjects") and self.root_subjects is not None:
                self.root_subjects.setIcon(0, subj_icon)

            for item in self._folder_items.values():
                fname_lower = (item.data(0, _OLD_NAME_ROLE) or item.text(0) or "").lower()
                if "picture" in fname_lower:
                    item.setIcon(0, pic_lib_icon)
                elif "video" in fname_lower:
                    item.setIcon(0, vid_lib_icon)
                else:
                    item.setIcon(0, folder_icon)

            def _update_recursive_icons(parent_item: QTreeWidgetItem, icn: QIcon) -> None:
                for idx in range(parent_item.childCount()):
                    ch = parent_item.child(idx)
                    if ch is not None:
                        ch.setIcon(0, icn)
                        _update_recursive_icons(ch, icn)

            if hasattr(self, "root_dates") and self.root_dates is not None:
                _update_recursive_icons(self.root_dates, cal_icon)

            if hasattr(self, "item_untagged") and self.item_untagged is not None:
                self.item_untagged.setIcon(0, tag_icon)
            for item in self._tag_items.values():
                item.setIcon(0, tag_icon)

            for item in self._person_items.values():
                if not item.data(0, _HAS_AVATAR_ROLE):
                    item.setIcon(0, person_icon)

            for r_val, item in self._rating_items.items():
                item.setIcon(0, QIcon() if r_val > 0 else empty_star_icon)
            if hasattr(self, "_nav_delegate") and self._nav_delegate is not None:
                self._nav_delegate._star_pixmap = None

            if hasattr(self, "root_places") and self.root_places is not None:
                _update_recursive_icons(self.root_places, places_icon)
            if hasattr(self, "root_cameras") and self.root_cameras is not None:
                _update_recursive_icons(self.root_cameras, cam_icon)
            if hasattr(self, "root_subjects") and self.root_subjects is not None:
                _update_recursive_icons(self.root_subjects, subj_icon)
        except RuntimeError:
            return
        finally:
            try:
                self.tree.blockSignals(False)
            except RuntimeError:
                return
        try:
            self.tree.viewport().update()
        except RuntimeError:
            pass

    def _init_root_sections(self) -> None:
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self._album_items.clear()
            self._smart_album_items.clear()
            self._folder_items.clear()
            self._tag_items.clear()
            self._person_items.clear()
            self._rating_items.clear()
            self.item_untagged = None

            sec_font = QFont("Segoe UI", 9, QFont.Bold)
            section_color = QBrush(QColor("#1E395B"))

            def _build_albums() -> None:
                self.root_albums = QTreeWidgetItem(self.tree, ["Albums"])
                self.root_albums.setData(0, _NODE_TYPE_ROLE, "section_albums")
                self.root_albums.setIcon(0, make_wlpg_icon("pictures_library", 16))
                self.root_albums.setFont(0, sec_font)
                self.root_albums.setForeground(0, section_color)
                self.root_albums.setExpanded(True)

                self.root_my_albums = QTreeWidgetItem(self.root_albums, ["My Albums"])
                self.root_my_albums.setData(0, _NODE_TYPE_ROLE, "section_my_albums")
                self.root_my_albums.setIcon(0, make_wlpg_icon("folder", 16))
                self.root_my_albums.setFont(0, sec_font)
                self.root_my_albums.setForeground(0, section_color)
                self.root_my_albums.setExpanded(True)

                self.root_smart_albums = QTreeWidgetItem(self.root_albums, ["Smart Albums"])
                self.root_smart_albums.setData(0, _NODE_TYPE_ROLE, "section_smart_albums")
                self.root_smart_albums.setIcon(0, make_wlpg_icon("star_filled", 16))
                self.root_smart_albums.setFont(0, sec_font)
                self.root_smart_albums.setForeground(0, section_color)
                self.root_smart_albums.setExpanded(True)

            def _build_all() -> None:
                self.root_all = QTreeWidgetItem(self.tree, ["All photos and videos"])
                self.root_all.setData(0, _NODE_TYPE_ROLE, "all_media")
                self.root_all.setIcon(0, make_wlpg_icon("all_media", 16))
                self.root_all.setFont(0, sec_font)
                self.root_all.setForeground(0, section_color)
                self.root_all.setExpanded(True)
                self.root_folders = self.root_all

            def _build_dates() -> None:
                self.root_dates = QTreeWidgetItem(self.tree, ["Date taken"])
                self.root_dates.setData(0, _NODE_TYPE_ROLE, "section_dates")
                self.root_dates.setIcon(0, make_wlpg_icon("calendar", 16))
                self.root_dates.setFont(0, sec_font)
                self.root_dates.setForeground(0, section_color)
                self.root_dates.setExpanded(False)

            def _build_people() -> None:
                self.root_people = QTreeWidgetItem(self.tree, ["People"])
                self.root_people.setData(0, _NODE_TYPE_ROLE, "section_people")
                self.root_people.setIcon(0, make_wlpg_icon("person", 16))
                self.root_people.setFont(0, sec_font)
                self.root_people.setForeground(0, section_color)
                self.root_people.setExpanded(False)

            def _build_tags() -> None:
                self.root_tags = QTreeWidgetItem(self.tree, ["Descriptive tags"])
                self.root_tags.setData(0, _NODE_TYPE_ROLE, "section_tags")
                self.root_tags.setIcon(0, make_wlpg_icon("tag", 16))
                self.root_tags.setFont(0, sec_font)
                self.root_tags.setForeground(0, section_color)
                self.root_tags.setExpanded(True)

            def _build_ratings() -> None:
                self.root_ratings = QTreeWidgetItem(self.tree, ["Ratings"])
                self.root_ratings.setData(0, _NODE_TYPE_ROLE, "section_ratings")
                self.root_ratings.setIcon(0, make_wlpg_icon("star_filled", 16))
                self.root_ratings.setFont(0, sec_font)
                self.root_ratings.setForeground(0, section_color)
                self.root_ratings.setExpanded(False)

            def _build_places() -> None:
                self.root_places = QTreeWidgetItem(self.tree, ["Places"])
                self.root_places.setData(0, _NODE_TYPE_ROLE, "section_places")
                self.root_places.setIcon(0, make_wlpg_icon("geotag", 16))
                self.root_places.setFont(0, sec_font)
                self.root_places.setForeground(0, section_color)
                self.root_places.setExpanded(False)

            def _build_cameras() -> None:
                self.root_cameras = QTreeWidgetItem(self.tree, ["Cameras"])
                self.root_cameras.setData(0, _NODE_TYPE_ROLE, "section_cameras")
                self.root_cameras.setIcon(0, make_wlpg_icon("camera", 16))
                self.root_cameras.setFont(0, sec_font)
                self.root_cameras.setForeground(0, section_color)
                self.root_cameras.setExpanded(False)

            def _build_subjects() -> None:
                self.root_subjects = QTreeWidgetItem(self.tree, ["Subjects"])
                self.root_subjects.setData(0, _NODE_TYPE_ROLE, "section_subjects")
                self.root_subjects.setIcon(0, make_wlpg_icon("subjects", 16))
                self.root_subjects.setFont(0, sec_font)
                self.root_subjects.setForeground(0, section_color)
                self.root_subjects.setExpanded(False)

            builders = {
                "all_media": _build_all,
                "section_albums": _build_albums,
                "section_dates": _build_dates,
                "section_people": _build_people,
                "section_tags": _build_tags,
                "section_ratings": _build_ratings,
                "section_places": _build_places,
                "section_cameras": _build_cameras,
                "section_subjects": _build_subjects,
            }
            for key in self._section_order:
                if key in builders:
                    builders[key]()
            for key, fn in builders.items():
                if key not in self._section_order:
                    fn()

            # Apply user-configured navigation section visibilities
            if hasattr(self, "_show_albums"):
                self.root_albums.setHidden(not self._show_albums)
            if hasattr(self, "_show_dates"):
                self.root_dates.setHidden(not self._show_dates)
            if hasattr(self, "_show_people"):
                self.root_people.setHidden(not self._show_people)
            if hasattr(self, "_show_tags"):
                self.root_tags.setHidden(not self._show_tags)
            if hasattr(self, "_show_ratings"):
                self.root_ratings.setHidden(not self._show_ratings)
            if hasattr(self, "_show_places"):
                self.root_places.setHidden(not self._show_places)
            if hasattr(self, "root_cameras"):
                self.root_cameras.setHidden(not getattr(self, "_show_cameras", False))
            if hasattr(self, "root_subjects"):
                self.root_subjects.setHidden(not getattr(self, "_show_subjects", False))
        finally:
            self.tree.blockSignals(False)

    def set_navigation_sections_visibility(
        self,
        show_dates: bool = True,
        show_tags: bool = True,
        show_people: bool = True,
        show_ratings: bool = True,
        show_places: bool = True,
        show_albums: bool = True,
        show_cameras: bool | None = None,
        show_subjects: bool | None = None,
    ) -> None:
        """Shows or hides top-level navigation sections per Photo Gallery Options dialog."""
        self._show_albums = bool(show_albums)
        self._show_dates = bool(show_dates)
        self._show_tags = bool(show_tags)
        self._show_people = bool(show_people)
        self._show_ratings = bool(show_ratings)
        self._show_places = bool(show_places)
        if show_cameras is not None:
            self._show_cameras = bool(show_cameras)
        if show_subjects is not None:
            self._show_subjects = bool(show_subjects)
        if hasattr(self, "root_albums"):
            self.root_albums.setHidden(not self._show_albums)
        if hasattr(self, "root_dates"):
            self.root_dates.setHidden(not self._show_dates)
        if hasattr(self, "root_tags"):
            self.root_tags.setHidden(not self._show_tags)
        if hasattr(self, "root_people"):
            self.root_people.setHidden(not self._show_people)
        if hasattr(self, "root_ratings"):
            self.root_ratings.setHidden(not self._show_ratings)
        if hasattr(self, "root_places"):
            self.root_places.setHidden(not self._show_places)
        if hasattr(self, "root_cameras"):
            self.root_cameras.setHidden(not getattr(self, "_show_cameras", False))
            if (
                getattr(self, "_show_cameras", False)
                and not self._camera_items
                and getattr(self, "_repo", None) is not None
            ):
                self.refresh_trees(self._repo, sections={"cameras"})
        if hasattr(self, "root_subjects"):
            self.root_subjects.setHidden(not getattr(self, "_show_subjects", False))

    def set_section_visible(self, section_name: str, visible: bool) -> None:
        """Toggles visibility of an individual section by name."""
        sec = section_name.lower()
        if "album" in sec:
            self._show_albums = bool(visible)
            if hasattr(self, "root_albums"):
                self.root_albums.setHidden(not self._show_albums)
        elif "date" in sec:
            self._show_dates = bool(visible)
            if hasattr(self, "root_dates"):
                self.root_dates.setHidden(not self._show_dates)
        elif "tag" in sec:
            self._show_tags = bool(visible)
            if hasattr(self, "root_tags"):
                self.root_tags.setHidden(not self._show_tags)
        elif "people" in sec or "person" in sec:
            self._show_people = bool(visible)
            if hasattr(self, "root_people"):
                self.root_people.setHidden(not self._show_people)
        elif "rating" in sec:
            self._show_ratings = bool(visible)
            if hasattr(self, "root_ratings"):
                self.root_ratings.setHidden(not self._show_ratings)
        elif "place" in sec:
            self._show_places = bool(visible)
            if hasattr(self, "root_places"):
                self.root_places.setHidden(not self._show_places)
        elif "camera" in sec:
            self._show_cameras = bool(visible)
            if hasattr(self, "root_cameras"):
                self.root_cameras.setHidden(not self._show_cameras)
                if self._show_cameras and not self._camera_items and getattr(self, "_repo", None) is not None:
                    self.refresh_trees(self._repo, sections={"cameras"})
        elif "subject" in sec:
            self._show_subjects = bool(visible)
            if hasattr(self, "root_subjects"):
                self.root_subjects.setHidden(not self._show_subjects)

    def get_section_order(self) -> list[str]:
        """Return the current top-level navigation section order."""
        return list(self._section_order)

    def set_section_order(self, order: Sequence[str]) -> None:
        """Apply a saved top-level section order and reorder existing tree roots in place."""
        valid = set(self._default_section_order)
        cleaned = [s for s in order if s in valid]
        for s in self._default_section_order:
            if s not in cleaned:
                cleaned.append(s)
        if cleaned == self._section_order:
            return
        self._section_order = cleaned
        self._apply_section_order_to_tree()

    def move_section(self, section_type: str, delta: int) -> None:
        """Move a top-level section up (-1) or down (+1) in the navigation tree."""
        if section_type not in self._section_order:
            return
        idx = self._section_order.index(section_type)
        new_idx = idx + delta
        if not (0 <= new_idx < len(self._section_order)):
            return
        self._section_order[idx], self._section_order[new_idx] = (
            self._section_order[new_idx],
            self._section_order[idx],
        )
        self._apply_section_order_to_tree()
        self.section_order_changed.emit(list(self._section_order))

    def reset_section_order(self) -> None:
        """Restore the default navigation section order (Albums directly under All photos and videos)."""
        self._section_order = list(self._default_section_order)
        self._apply_section_order_to_tree()
        self.section_order_changed.emit(list(self._section_order))

    def _apply_section_order_to_tree(self) -> None:
        """Reorder existing top-level QTreeWidgetItems in place without losing children or expanded state."""
        root_map = {
            "all_media": getattr(self, "root_all", None),
            "section_albums": getattr(self, "root_albums", None),
            "section_dates": getattr(self, "root_dates", None),
            "section_people": getattr(self, "root_people", None),
            "section_tags": getattr(self, "root_tags", None),
            "section_ratings": getattr(self, "root_ratings", None),
            "section_places": getattr(self, "root_places", None),
            "section_cameras": getattr(self, "root_cameras", None),
            "section_subjects": getattr(self, "root_subjects", None),
        }
        self.tree.blockSignals(True)
        try:
            target_pos = 0
            for key in self._section_order:
                item = root_map.get(key)
                if item is None:
                    continue
                cur_idx = self.tree.indexOfTopLevelItem(item)
                if cur_idx < 0:
                    continue
                if cur_idx != target_pos:
                    was_exp = item.isExpanded()
                    taken = self.tree.takeTopLevelItem(cur_idx)
                    if taken is not None:
                        self.tree.insertTopLevelItem(target_pos, taken)
                        taken.setExpanded(was_exp)
                target_pos += 1
        finally:
            self.tree.blockSignals(False)

    # -------------------------------------------------------------------------
    # Populate / Refresh from CatalogRepository
    # -------------------------------------------------------------------------
    def _ensure_date_month_days_populated(self, m_item: QTreeWidgetItem) -> None:
        """Lazily populates Day child items under a Date Taken Month node on demand."""
        payload = m_item.data(0, _NODE_PAYLOAD_ROLE)
        if not (
            isinstance(payload, tuple)
            and len(payload) == 3
            and payload[0] is not None
            and payload[1] is not None
            and payload[2] is None
        ):
            return
        ym = (int(payload[0]), int(payload[1]))
        if ym in self._populated_date_months:
            return
        self._populated_date_months.add(ym)
        days_list = self._date_days_by_ym.get(ym)
        if not days_list:
            return
        cal_icon = make_wlpg_icon("calendar", 16)
        day_items: list[QTreeWidgetItem] = []
        for day, day_label, cnt in days_list:
            d_item = QTreeWidgetItem([f"{day_label} ({cnt})"])
            d_item.setData(0, _NODE_TYPE_ROLE, "date")
            d_item.setData(0, _NODE_PAYLOAD_ROLE, (ym[0], ym[1], day))
            d_item.setIcon(0, cal_icon)
            day_items.append(d_item)
        if day_items:
            was_blocked = self.tree.signalsBlocked()
            self.tree.blockSignals(True)
            try:
                m_item.addChildren(day_items)
            finally:
                self.tree.blockSignals(was_blocked)

    def _mark_descendants_selected(
        self,
        item: QTreeWidgetItem,
        selected: bool = True,
        *,
        skip_excluded_tags: bool = False,
        expanded_only: bool = False,
    ) -> None:
        """Recursively marks instantiated child tree nodes selected to match WLPG subtree highlighting."""
        for i in range(item.childCount()):
            child = item.child(i)
            if child is None:
                continue
            if skip_excluded_tags and child.data(0, _NODE_TYPE_ROLE) == "tag":
                tid = child.data(0, _NODE_PAYLOAD_ROLE)
                if tid is not None and int(tid) in self._exclude_tag_ids:
                    if not expanded_only or child.isExpanded():
                        self._mark_descendants_selected(
                            child,
                            selected,
                            skip_excluded_tags=skip_excluded_tags,
                            expanded_only=expanded_only,
                        )
                    continue
            child.setData(0, _DESCENDANT_SELECTED_ROLE, bool(selected))
            if selected:
                self._descendant_selected_items.append(child)
            child.setSelected(selected)
            if child.childCount() > 0 and (not expanded_only or child.isExpanded()):
                self._mark_descendants_selected(
                    child,
                    selected,
                    skip_excluded_tags=skip_excluded_tags,
                    expanded_only=expanded_only,
                )

    @staticmethod
    def _prune_redundant_descendant_items(items: list[QTreeWidgetItem]) -> list[QTreeWidgetItem]:
        """Filters out any tree item whose ancestor is also present in `items`."""
        if len(items) <= 1:
            return list(items)
        item_set = set(items)
        result: list[QTreeWidgetItem] = []
        for it in items:
            has_selected_ancestor = False
            p = it.parent()
            while p is not None:
                if p in item_set:
                    has_selected_ancestor = True
                    break
                p = p.parent()
            if not has_selected_ancestor:
                result.append(it)
        return result

    def _persist_expanded_folders(self) -> None:
        if not hasattr(self, "_folder_items"):
            return
        expanded_paths = sorted(
            {
                os.path.normcase(str(itm.data(0, _OLD_PATH_ROLE) or "").rstrip("\\/"))
                for itm in self._folder_items.values()
                if itm.isExpanded() and itm.data(0, _OLD_PATH_ROLE)
            }
        )
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("nav/expanded_folder_paths", expanded_paths)
        if hasattr(self, "root_all") and self.root_all is not None:
            settings.setValue("nav/root_all_expanded", bool(self.root_all.isExpanded()))

    @Slot(QTreeWidgetItem)
    def _on_tree_item_collapsed(self, item: QTreeWidgetItem) -> None:
        if item is None or self._updating_tree:
            return
        ntype = item.data(0, _NODE_TYPE_ROLE)
        if ntype in ("all_media", "folder") and hasattr(self, "_expand_save_timer"):
            self._expand_save_timer.start()
        elif ntype == "smart_maint_group":
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/nav_maint_expanded", False)

    @Slot(QTreeWidgetItem)
    def _on_tree_item_expanded(self, item: QTreeWidgetItem) -> None:
        if item is None:
            return
        ntype = item.data(0, _NODE_TYPE_ROLE)
        if ntype == "smart_maint_group" and not self._updating_tree:
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/nav_maint_expanded", True)
        _section_map = {
            "section_dates": "dates",
            "section_people": "people",
            "section_ratings": "ratings",
            "section_places": "places",
            "section_cameras": "cameras",
            "section_subjects": "subjects",
        }
        pending_sec = _section_map.get(ntype)
        if pending_sec and pending_sec in getattr(self, "_pending_sections", ()):
            self._pending_sections.discard(pending_sec)
            if getattr(self, "_repo", None) is not None:
                self.refresh_trees(self._repo, sections={pending_sec})
        if not self._updating_tree and ntype in ("all_media", "folder") and hasattr(self, "_expand_save_timer"):
            self._expand_save_timer.start()
        if ntype == "date":
            self._ensure_date_month_days_populated(item)
        if item.isSelected() and (
            ntype in ("date", "tag", "place")
            or (ntype == "folder" and self._include_subfolders)
        ):
            prev_block = self.tree.blockSignals(True)
            sel_model = self.tree.selectionModel()
            prev_sel_block = sel_model.blockSignals(True) if sel_model is not None else False
            self.tree.setUpdatesEnabled(False)
            try:
                self._mark_descendants_selected(
                    item,
                    True,
                    skip_excluded_tags=(ntype == "tag"),
                    expanded_only=True,
                )
            finally:
                self.tree.setUpdatesEnabled(True)
                if sel_model is not None:
                    sel_model.blockSignals(prev_sel_block)
                self.tree.blockSignals(prev_block)

    def mark_sections_pending(self, sections: set[str]) -> None:
        """Marks deferred sections as pending and shows their disclosure chevron until populated."""
        self._pending_sections = set(sections)
        _attr_map = {
            "dates": "root_dates",
            "people": "root_people",
            "ratings": "root_ratings",
            "places": "root_places",
            "cameras": "root_cameras",
            "subjects": "root_subjects",
        }
        for sec in self._pending_sections:
            attr = _attr_map.get(sec)
            itm = getattr(self, attr, None) if attr else None
            if itm is not None:
                itm.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)

    def refresh_trees(
        self,
        repo: CatalogRepository,
        preloaded_people: list[dict[str, Any]] | None = None,
        preloaded_tags: list[dict[str, Any]] | None = None,
        sections: set[str] | frozenset[str] | Sequence[str] | None = None,
    ) -> None:
        """Populates Folders, Date Taken, Descriptive Tags, People, Ratings, Places, Cameras, and Subjects.

        When ``sections`` is provided (e.g. ``{"tags", "albums"}``) and the tree is already
        initialized, only those sections are queried and rebuilt—avoiding unnecessary SQL and
        QTreeWidget churn across untouched sections.
        """
        self._repo = repo
        self._updating_tree = True
        sb = self.tree.verticalScrollBar()
        prev_scroll_y = sb.value() if sb is not None else 0
        self.tree.blockSignals(True)
        self.tree.setUpdatesEnabled(False)
        try:
            had_existing_tree = hasattr(self, "root_all") and self.root_all is not None
            full_rebuild = (sections is None) or (not had_existing_tree)
            target_sections: set[str] = (
                {"folders", "albums", "dates", "tags", "people", "ratings", "places", "cameras", "subjects"}
                if full_rebuild
                else {str(s).strip().lower() for s in sections if str(s).strip()}
            )
            if not target_sections:
                return

            was_all_expanded = self.root_all.isExpanded() if hasattr(self, "root_all") else True
            was_dates_expanded = self.root_dates.isExpanded() if hasattr(self, "root_dates") else True
            was_tags_expanded = self.root_tags.isExpanded() if hasattr(self, "root_tags") else True
            was_ratings_expanded = self.root_ratings.isExpanded() if hasattr(self, "root_ratings") else False
            was_people_expanded = self.root_people.isExpanded() if hasattr(self, "root_people") else False
            was_places_expanded = self.root_places.isExpanded() if hasattr(self, "root_places") else False
            was_cameras_expanded = self.root_cameras.isExpanded() if hasattr(self, "root_cameras") else False
            was_subjects_expanded = self.root_subjects.isExpanded() if hasattr(self, "root_subjects") else False
            was_albums_expanded = self.root_albums.isExpanded() if hasattr(self, "root_albums") else True
            was_my_albums_expanded = self.root_my_albums.isExpanded() if hasattr(self, "root_my_albums") else True
            was_smart_albums_expanded = (
                self.root_smart_albums.isExpanded() if hasattr(self, "root_smart_albums") else True
            )
            expanded_folder_ids = (
                {fid for fid, itm in self._folder_items.items() if itm.isExpanded()}
                if "folders" in target_sections
                else set()
            )
            expanded_tag_ids = (
                {tid for tid, itm in self._tag_items.items() if itm.isExpanded()}
                if "tags" in target_sections
                else set()
            )
            expanded_date_payloads: set[tuple] = set()
            if "dates" in target_sections and hasattr(self, "root_dates") and self.root_dates is not None:
                def _collect_expanded_payloads(parent_item: QTreeWidgetItem, out: set[tuple]) -> None:
                    for idx in range(parent_item.childCount()):
                        ch = parent_item.child(idx)
                        if ch is not None and ch.isExpanded():
                            pl = ch.data(0, _NODE_PAYLOAD_ROLE)
                            if isinstance(pl, tuple):
                                out.add(pl)
                            _collect_expanded_payloads(ch, out)
                _collect_expanded_payloads(self.root_dates, expanded_date_payloads)
            expanded_place_payloads: set[tuple] = set()
            if "places" in target_sections and hasattr(self, "root_places") and self.root_places is not None:
                def _collect_expanded_places(parent_item: QTreeWidgetItem, out: set[tuple]) -> None:
                    for idx in range(parent_item.childCount()):
                        ch = parent_item.child(idx)
                        if ch is not None and ch.isExpanded():
                            pl = ch.data(0, _NODE_PAYLOAD_ROLE)
                            if isinstance(pl, tuple):
                                out.add(pl)
                            _collect_expanded_places(ch, out)
                _collect_expanded_places(self.root_places, expanded_place_payloads)

            if full_rebuild:
                self._init_root_sections()
                self.tree.blockSignals(True)

            if "albums" in target_sections:
                self._populate_albums_section(repo)
                self.root_albums.setExpanded(was_albums_expanded)
                self.root_my_albums.setExpanded(was_my_albums_expanded)
                self.root_smart_albums.setExpanded(was_smart_albums_expanded)

            # 1. Populate Folders hierarchy under All photos and videos
            if "folders" in target_sections:
                if not full_rebuild:
                    self.root_all.takeChildren()
                    self._folder_items.clear()
                folder_icon = make_wlpg_icon("folder", 16)
                folders = repo.get_folders()
                for f in folders:
                    fid = int(f["id"])
                    fname = str(f["name"])
                    fpath_str = str(f["path"])
                    fname_lower = fname.lower()
                    if "picture" in fname_lower:
                        f_icon = make_wlpg_icon("pictures_library", 16)
                    elif "video" in fname_lower:
                        f_icon = make_wlpg_icon("videos_library", 16)
                    else:
                        f_icon = folder_icon

                    is_priv = int(f.get("is_private") or 0) == 1
                    is_offline = int(f.get("volume_offline") or 0) == 1
                    display_name = f"🔒 {fname}" if is_priv else fname
                    if is_offline:
                        display_name = f"{display_name} (Offline)"
                    item = QTreeWidgetItem([display_name])
                    item.setData(0, _NODE_TYPE_ROLE, "folder")
                    item.setData(0, _NODE_PAYLOAD_ROLE, fid)
                    item.setData(0, _OLD_NAME_ROLE, fname)
                    item.setData(0, _OLD_PATH_ROLE, fpath_str)
                    item.setData(0, Qt.ItemDataRole.UserRole + 42, is_offline)
                    item.setIcon(0, f_icon)
                    if is_offline:
                        from PySide6.QtGui import QBrush, QColor
                        from src.ui.theme_tokens import get_theme_tokens
                        _tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
                        item.setForeground(0, QBrush(QColor(_tok.warning)))
                        tip = f"{fpath_str} — Offline (showing cached thumbnails). Right-click to Locate Folder."
                    else:
                        tip = f"{fpath_str} (Private)" if is_priv else fpath_str
                    item.setToolTip(0, tip)
                    self._folder_items[fid] = item

                path_to_fid = {
                    os.path.normcase(str(f["path"]).rstrip("\\/")): int(f["id"])
                    for f in folders
                    if f.get("path")
                }

                for f in folders:
                    fid = int(f["id"])
                    pid = f["parent_id"]
                    item = self._folder_items[fid]
                    if pid is not None and int(pid) in self._folder_items and int(pid) != fid:
                        self._folder_items[int(pid)].addChild(item)
                    else:
                        parent_path = os.path.normcase(str(Path(str(f["path"])).parent).rstrip("\\/"))
                        inferred_pid = path_to_fid.get(parent_path)
                        if inferred_pid is not None and inferred_pid != fid and inferred_pid in self._folder_items:
                            self._folder_items[inferred_pid].addChild(item)
                        else:
                            self.root_all.addChild(item)

                saved_expanded_paths: set[str] = set()
                saved_root_exp: bool | None = None
                if not getattr(self, "_folder_expansion_restored", False):
                    st = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
                    raw_paths = st.value("nav/expanded_folder_paths", [])
                    if isinstance(raw_paths, str):
                        raw_paths = [raw_paths] if raw_paths else []
                    saved_expanded_paths = {
                        os.path.normcase(str(p).rstrip("\\/"))
                        for p in (raw_paths or [])
                        if p
                    }
                    raw_root = st.value("nav/root_all_expanded", None)
                    if raw_root is not None:
                        saved_root_exp = str(raw_root).strip().lower() not in ("false", "0", "")
                    self._folder_expansion_restored = True

                for fid, item in self._folder_items.items():
                    fpath_norm = os.path.normcase(str(item.data(0, _OLD_PATH_ROLE) or "").rstrip("\\/"))
                    if fid in expanded_folder_ids or (fpath_norm and fpath_norm in saved_expanded_paths):
                        item.setExpanded(True)
                if hasattr(self, "root_all") and self.root_all is not None:
                    if saved_root_exp is not None:
                        self.root_all.setExpanded(saved_root_exp)
                    else:
                        self.root_all.setExpanded(was_all_expanded if had_existing_tree else True)

            # 2. Populate Date Taken hierarchy (Year -> Month, with Day nodes lazily populated on expand)
            if "dates" in target_sections:
                if not full_rebuild:
                    self.root_dates.takeChildren()
                cal_icon = make_wlpg_icon("calendar", 16)
                self._date_days_by_ym.clear()
                self._populated_date_months.clear()
                date_rows = repo.get_date_tree_counts()
                # Strict nested aggregation: year -> month -> list of (day, day_label, cnt)
                years_data: dict[int, dict[int, list[tuple[int, str, int]]]] = {}
                for d in date_rows:
                    y = int(d["year"])
                    m = int(d["month"])
                    day = int(d["day"])
                    day_label = str(d["day_label"])
                    cnt = int(d["count"])
                    years_data.setdefault(y, {}).setdefault(m, []).append((day, day_label, cnt))

                year_items: list[QTreeWidgetItem] = []
                for y in sorted(years_data.keys(), reverse=True):
                    months_data = years_data[y]
                    year_total = sum(cnt for m_days in months_data.values() for (_, _, cnt) in m_days)
                    y_item = QTreeWidgetItem([f"{y} ({year_total})"])
                    y_item.setData(0, _NODE_TYPE_ROLE, "date")
                    y_item.setData(0, _NODE_PAYLOAD_ROLE, (y, None, None))
                    y_item.setIcon(0, cal_icon)

                    month_items: list[QTreeWidgetItem] = []
                    for m in sorted(months_data.keys(), reverse=True):
                        days_list = sorted(months_data[m], key=lambda x: x[0], reverse=True)
                        month_total = sum(cnt for (_, _, cnt) in days_list)
                        m_name = calendar.month_name[m] if 1 <= m <= 12 else f"Month {m}"
                        m_item = QTreeWidgetItem([f"{m_name} ({month_total})"])
                        m_item.setData(0, _NODE_TYPE_ROLE, "date")
                        m_item.setData(0, _NODE_PAYLOAD_ROLE, (y, m, None))
                        m_item.setIcon(0, cal_icon)
                        if days_list:
                            self._date_days_by_ym[(y, m)] = days_list
                            m_item.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
                        month_items.append(m_item)
                    if month_items:
                        y_item.addChildren(month_items)
                    year_items.append(y_item)
                if year_items:
                    self.root_dates.addChildren(year_items)
                if hasattr(self, "root_dates") and self.root_dates is not None:
                    self.root_dates.setExpanded(was_dates_expanded if had_existing_tree else True)
                    if expanded_date_payloads:
                        for yi in range(self.root_dates.childCount()):
                            y_itm = self.root_dates.child(yi)
                            if y_itm is None:
                                continue
                            if y_itm.data(0, _NODE_PAYLOAD_ROLE) in expanded_date_payloads:
                                y_itm.setExpanded(True)
                            for mi in range(y_itm.childCount()):
                                m_itm = y_itm.child(mi)
                                if m_itm is not None and m_itm.data(0, _NODE_PAYLOAD_ROLE) in expanded_date_payloads:
                                    self._ensure_date_month_days_populated(m_itm)
                                    m_itm.setExpanded(True)

            # 3. Populate Descriptive Tags hierarchy + "Not tagged" node
            if "tags" in target_sections:
                if not full_rebuild:
                    self.root_tags.takeChildren()
                    self._tag_items.clear()
                tag_icon = make_wlpg_icon("tag", 16)
                self.item_untagged = QTreeWidgetItem(["Not tagged"])
                self.item_untagged.setData(0, _NODE_TYPE_ROLE, "untagged")
                self.item_untagged.setIcon(0, tag_icon)
                if self._untagged_only:
                    self.item_untagged.setSelected(True)
                self.root_tags.addChild(self.item_untagged)

                tag_rows = preloaded_tags if preloaded_tags is not None else repo.get_tag_tree()
                for t in tag_rows:
                    tid = int(t["id"])
                    tname = str(t["name"])
                    cnt = int(t["direct_count"])
                    label = f"{tname} ({cnt})" if cnt > 0 else tname
                    t_item = QTreeWidgetItem([label])
                    t_item.setData(0, _NODE_TYPE_ROLE, "tag")
                    t_item.setData(0, _NODE_PAYLOAD_ROLE, tid)
                    t_item.setData(0, _TAG_FILTER_STATE_ROLE, "neutral")
                    t_item.setData(0, _OLD_NAME_ROLE, tname)
                    t_item.setData(0, _OLD_PATH_ROLE, str(t["full_path"]))
                    t_item.setIcon(0, tag_icon)
                    t_item.setToolTip(0, f"{t['full_path']} (Click to select, Ctrl+click to multi-select)")
                    self._tag_items[tid] = t_item

                for t in tag_rows:
                    tid = int(t["id"])
                    pid = t["parent_id"]
                    t_item = self._tag_items[tid]
                    if pid is not None and int(pid) in self._tag_items:
                        self._tag_items[int(pid)].addChild(t_item)
                    else:
                        self.root_tags.addChild(t_item)
                    if tid in self._include_tag_ids:
                        t_item.setSelected(True)
                        self._apply_tag_item_visual_state(t_item, "include")
                    elif tid in self._exclude_tag_ids:
                        self._apply_tag_item_visual_state(t_item, "exclude")
                if hasattr(self, "root_tags") and self.root_tags is not None:
                    self.root_tags.setExpanded(was_tags_expanded if had_existing_tree else True)
                    for tid_exp in expanded_tag_ids:
                        t_itm = self._tag_items.get(tid_exp)
                        if t_itm is not None:
                            t_itm.setExpanded(True)

            # 4. Populate People nodes (with real face avatar icon when available)
            if "people" in target_sections:
                if not full_rebuild:
                    self.root_people.takeChildren()
                    self._person_items.clear()
                person_icon = make_wlpg_icon("person", 16)
                people_rows = preloaded_people if preloaded_people is not None else repo.get_people_list()
                for p in people_rows:
                    pid = int(p["id"])
                    pname = str(p["name"])
                    cnt = int(p["media_count"])
                    blob = p.get("thumbnail_blob")
                    p_item = QTreeWidgetItem([f"{pname} ({cnt})" if cnt > 0 else pname])
                    p_item.setData(0, _NODE_TYPE_ROLE, "person")
                    p_item.setData(0, _NODE_PAYLOAD_ROLE, pid)
                    p_item.setData(0, _HAS_AVATAR_ROLE, bool(blob))
                    if blob:
                        cache_key = (pid, len(blob))
                        av_icon = self._person_avatar_icon_cache.get(cache_key)
                        if av_icon is None:
                            av_icon = QIcon(make_person_avatar_pixmap(pname, blob, 18))
                            self._person_avatar_icon_cache[cache_key] = av_icon
                        p_item.setIcon(0, av_icon)
                    else:
                        p_item.setIcon(0, person_icon)
                    if pid in self._person_ids:
                        p_item.setSelected(True)
                    self.root_people.addChild(p_item)
                    self._person_items[pid] = p_item
                self.root_people.setExpanded(was_people_expanded)

            # 5. Populate Ratings nodes (5 stars .. 1 star, Unrated)
            if "ratings" in target_sections:
                if not full_rebuild:
                    self.root_ratings.takeChildren()
                    self._rating_items.clear()
                empty_star_icon = make_wlpg_icon("star_empty", 16)
                rating_counts = repo.get_rating_counts()
                for r_val in (5, 4, 3, 2, 1, 0):
                    cnt = rating_counts.get(r_val, 0)
                    if r_val > 0:
                        r_item = QTreeWidgetItem([f"({cnt})"])
                        word = "star" if r_val == 1 else "stars"
                        r_item.setToolTip(0, f"{r_val} {word} ({cnt})")
                    else:
                        r_item = QTreeWidgetItem([f"Unrated ({cnt})"])
                        r_item.setIcon(0, empty_star_icon)
                        r_item.setToolTip(0, f"Unrated ({cnt})")
                    r_item.setData(0, _NODE_TYPE_ROLE, "rating")
                    r_item.setData(0, _NODE_PAYLOAD_ROLE, r_val)
                    r_item.setFlags(r_item.flags() | Qt.ItemIsUserCheckable)
                    r_item.setCheckState(
                        0, Qt.Checked if r_val in self._ratings else Qt.Unchecked
                    )
                    self.root_ratings.addChild(r_item)
                    self._rating_items[r_val] = r_item
                if hasattr(self, "root_ratings") and self.root_ratings is not None:
                    self.root_ratings.setExpanded(was_ratings_expanded)

            # 6. Populate Places hierarchy (Country -> State/Region -> City)
            if "places" in target_sections:
                if not full_rebuild:
                    self.root_places.takeChildren()
                places_icon = make_wlpg_icon("geotag", 16)
                if hasattr(repo, "get_places_hierarchy"):
                    places_data = repo.get_places_hierarchy()
                    countries: dict[str, dict[str, dict[str, int]]] = {}
                    for p in places_data:
                        c = (p.get("country") or "").strip()
                        s = (p.get("state") or "").strip()
                        city = (p.get("city") or "").strip()
                        cnt = int(p.get("count", 0))

                        # Normalize UK subdivision codes (ENG -> England)
                        if c in ("United Kingdom", "GB", "UK"):
                            if s.upper() in ("ENG", "ENGLAND"):
                                s = "England"
                            elif s.upper() in ("WLS", "WALES"):
                                s = "Wales"
                            elif s.upper() in ("SCT", "SCOTLAND"):
                                s = "Scotland"
                            elif s.upper() in ("NIR", "NORTHERN IRELAND"):
                                s = "Northern Ireland"

                        # If state is numeric code (e.g. '01', '07', '39'), treat as empty so city attaches directly to country
                        if s.isdigit():
                            s = ""

                        countries.setdefault(c, {}).setdefault(s, {})[city] = (
                            countries.setdefault(c, {}).setdefault(s, {}).get(city, 0) + cnt
                        )

                    for c_name in sorted(countries.keys(), key=str.casefold):
                        states = countries[c_name]
                        c_total = sum(cnt for s_cities in states.values() for cnt in s_cities.values())
                        c_label = c_name or "Unknown Country"
                        c_item = QTreeWidgetItem([f"{c_label} ({c_total})"])
                        c_item.setData(0, _NODE_TYPE_ROLE, "place")
                        c_item.setData(0, _NODE_PAYLOAD_ROLE, (c_name, "", ""))
                        c_item.setIcon(0, places_icon)
                        self.root_places.addChild(c_item)

                        for s_name in sorted(states.keys(), key=str.casefold):
                            cities = states[s_name]
                            if s_name:
                                s_total = sum(cities.values())
                                s_item = QTreeWidgetItem([f"{s_name} ({s_total})"])
                                s_item.setData(0, _NODE_TYPE_ROLE, "place")
                                s_item.setData(0, _NODE_PAYLOAD_ROLE, (c_name, s_name, ""))
                                s_item.setIcon(0, places_icon)
                                c_item.addChild(s_item)
                                parent_for_city = s_item
                            else:
                                parent_for_city = c_item

                            for city_name, city_cnt in sorted(cities.items(), key=lambda kv: kv[0].casefold()):
                                if city_name:
                                    ct_item = QTreeWidgetItem([f"{city_name} ({city_cnt})"])
                                    ct_item.setData(0, _NODE_TYPE_ROLE, "place")
                                    ct_item.setData(0, _NODE_PAYLOAD_ROLE, (c_name, s_name, city_name))
                                    ct_item.setIcon(0, places_icon)
                                    parent_for_city.addChild(ct_item)
                if hasattr(self, "root_places") and self.root_places is not None:
                    self.root_places.setExpanded(was_places_expanded)
                    if expanded_place_payloads:
                        def _restore_expanded_places(parent_item: QTreeWidgetItem) -> None:
                            for idx in range(parent_item.childCount()):
                                ch = parent_item.child(idx)
                                if ch is not None:
                                    if ch.data(0, _NODE_PAYLOAD_ROLE) in expanded_place_payloads:
                                        ch.setExpanded(True)
                                    if ch.childCount() > 0:
                                        _restore_expanded_places(ch)
                        _restore_expanded_places(self.root_places)

            # 7. Populate Cameras (Optional section, default hidden)
            if "cameras" in target_sections:
                if not full_rebuild and hasattr(self, "root_cameras") and self.root_cameras is not None:
                    self.root_cameras.takeChildren()
                self._camera_items.clear()
                if (
                    self._show_cameras
                    and hasattr(self, "root_cameras")
                    and self.root_cameras is not None
                    and hasattr(repo, "query_camera_counts")
                ):
                    cam_icon = make_wlpg_icon("camera", 16)
                    for cam_name, cam_cnt in repo.query_camera_counts():
                        disp_name = "No camera info" if cam_name == "__NO_CAMERA__" else cam_name
                        c_item = QTreeWidgetItem([f"{disp_name} ({cam_cnt})"])
                        c_item.setData(0, _NODE_TYPE_ROLE, "camera_item")
                        c_item.setData(0, _NODE_PAYLOAD_ROLE, cam_name)
                        c_item.setIcon(0, cam_icon)
                        if self._camera_model and self._camera_model.lower() == cam_name.lower():
                            c_item.setSelected(True)
                        self.root_cameras.addChild(c_item)
                        self._camera_items[cam_name.lower()] = c_item
                if hasattr(self, "root_cameras"):
                    self.root_cameras.setExpanded(was_cameras_expanded or bool(self._camera_models or self._camera_model))

            if "subjects" in target_sections:
                self._populate_subjects_children(self._subject_counts)
                if hasattr(self, "root_subjects"):
                    self.root_subjects.setExpanded(was_subjects_expanded or bool(self._active_subject_keys or self._active_subject_key))

            if getattr(self, "_dark_mode", False):
                self._sync_tree_item_colors()
            self._sync_tree_selection(scroll_to_selected=False)
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            if sb is not None:
                sb.setValue(prev_scroll_y)
            self._updating_tree = False
        self._update_summary_label()

    def _populate_subjects_children(self, counts: dict[str, int] | None = None) -> None:
        if not hasattr(self, "root_subjects") or self.root_subjects is None:
            return
        from src.core.subject_catalog import get_visible_subject_presets, load_subjects_grouped

        self.root_subjects.takeChildren()
        self._subject_items.clear()
        subj_icon = make_wlpg_icon("subjects", 16)
        cnt_map = counts if counts is not None else self._subject_counts
        active_keys = set(self._active_subject_keys) if self._active_subject_keys else (
            {self._active_subject_key} if self._active_subject_key else set()
        )
        visible_presets = get_visible_subject_presets()
        grouped = load_subjects_grouped()
        cat_nodes: dict[str, QTreeWidgetItem] = {}
        if grouped:
            by_cat: dict[str, list[tuple[str, str]]] = {}
            for p in visible_presets:
                by_cat.setdefault(p.category or "Other", []).append((p.key, p.label))
            for cat_name, child_pairs in by_cat.items():
                c_item = QTreeWidgetItem([f"{cat_name}"])
                c_item.setData(0, _NODE_TYPE_ROLE, "subject_category")
                c_item.setData(0, _NODE_PAYLOAD_ROLE, (cat_name, list(child_pairs)))
                c_item.setIcon(0, subj_icon)
                f_cat = c_item.font(0)
                f_cat.setWeight(QFont.Weight.DemiBold)
                c_item.setFont(0, f_cat)
                self.root_subjects.addChild(c_item)
                c_item.setExpanded(True)
                cat_nodes[cat_name] = c_item

        for preset in visible_presets:
            key, label = preset.key, preset.label
            cnt = int(cnt_map.get(key, 0))
            s_item = QTreeWidgetItem([f"{label} ({cnt})"])
            s_item.setData(0, _NODE_TYPE_ROLE, "subject_item")
            s_item.setData(0, _NODE_PAYLOAD_ROLE, (key, label))
            s_item.setIcon(0, subj_icon)
            if key in active_keys:
                s_item.setSelected(True)
            parent_node = cat_nodes.get(preset.category or "Other") if grouped else self.root_subjects
            (parent_node or self.root_subjects).addChild(s_item)
            self._subject_items[key] = s_item

    def _toggle_subjects_grouped(self, enabled: bool) -> None:
        from src.core.subject_catalog import save_subjects_grouped

        save_subjects_grouped(enabled)
        self.refresh_subjects()

    def _hide_subject_item(self, subject_key: str) -> None:
        from src.core.subject_catalog import load_pinned_subject_keys, save_pinned_subject_keys

        pinned = [k for k in load_pinned_subject_keys() if k != str(subject_key)]
        save_pinned_subject_keys(pinned)
        self.refresh_subjects()
        self.hide_subject_requested.emit(str(subject_key))

    def refresh_subjects(self, counts: dict[str, int] | None = None) -> None:
        """Update the optional AI Subjects tree items with real calibrated counts."""
        if counts is not None:
            self._subject_counts = {str(k): int(v) for k, v in counts.items()}
        if not hasattr(self, "root_subjects") or self.root_subjects is None:
            return
        self._updating_tree = True
        sb = self.tree.verticalScrollBar()
        prev_scroll_y = sb.value() if sb is not None else 0
        self.tree.blockSignals(True)
        try:
            self._populate_subjects_children(self._subject_counts)
        finally:
            self.tree.blockSignals(False)
            if sb is not None:
                sb.setValue(prev_scroll_y)
            self._updating_tree = False

    def set_active_subject(
        self, subject_key: str | None, label: str = ""
    ) -> None:
        if subject_key:
            self._active_subject_keys = [str(subject_key)]
            self._active_subject_labels = [str(label or subject_key)]
            self._active_subject_key = str(subject_key)
            self._active_subject_label = str(label or "")
        else:
            self._active_subject_keys = []
            self._active_subject_labels = []
            self._active_subject_key = None
            self._active_subject_label = ""
        self._sync_tree_selection(scroll_to_selected=False)
        self._update_summary_label()

    def refresh_people_only(self, repo: CatalogRepository) -> list[dict[str, Any]]:
        """Refreshes only the People section without rebuilding Folders, Dates, Tags, or Ratings."""
        self._repo = repo
        people_rows = repo.get_people_list()
        if not hasattr(self, "root_people") or self.root_people is None:
            self.refresh_trees(repo, preloaded_people=people_rows)
            return people_rows
        self._updating_tree = True
        sb = self.tree.verticalScrollBar()
        prev_scroll_y = sb.value() if sb is not None else 0
        self.tree.blockSignals(True)
        self.tree.setUpdatesEnabled(False)
        try:
            was_expanded = self.root_people.isExpanded()
            self.root_people.takeChildren()
            self._person_items.clear()
            person_icon = make_wlpg_icon("person", 16)
            for p in people_rows:
                pid = int(p["id"])
                pname = str(p["name"])
                cnt = int(p["media_count"])
                blob = p.get("thumbnail_blob")
                p_item = QTreeWidgetItem([f"{pname} ({cnt})" if cnt > 0 else pname])
                p_item.setData(0, _NODE_TYPE_ROLE, "person")
                p_item.setData(0, _NODE_PAYLOAD_ROLE, pid)
                p_item.setData(0, _HAS_AVATAR_ROLE, bool(blob))
                if blob:
                    cache_key = (pid, len(blob))
                    av_icon = self._person_avatar_icon_cache.get(cache_key)
                    if av_icon is None:
                        av_icon = QIcon(make_person_avatar_pixmap(pname, blob, 18))
                        self._person_avatar_icon_cache[cache_key] = av_icon
                    p_item.setIcon(0, av_icon)
                else:
                    p_item.setIcon(0, person_icon)
                if pid in self._person_ids:
                    p_item.setSelected(True)
                self.root_people.addChild(p_item)
                self._person_items[pid] = p_item
            self.root_people.setExpanded(was_expanded)
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            if sb is not None:
                sb.setValue(prev_scroll_y)
            self._updating_tree = False
        return people_rows

    def _populate_albums_section(self, repo: CatalogRepository) -> None:
        """Populate My Albums and Smart Albums child items under ``root_albums``."""
        if not hasattr(self, "root_my_albums") or not hasattr(self, "root_smart_albums"):
            return
        while self.root_my_albums.childCount():
            self.root_my_albums.takeChild(0)
        while self.root_smart_albums.childCount():
            self.root_smart_albums.takeChild(0)
        self._album_items.clear()
        self._smart_album_items.clear()

        album_icon = make_wlpg_icon("pictures_library", 16)
        smart_icon = make_wlpg_icon("star_filled", 16)

        # Permanent built-in smart items (Favourites + Picked / Flagged, Rejected, Unflagged)
        try:
            counts = repo.get_favourite_and_flag_counts() or {}
        except Exception:
            counts = {}
        fav_cnt = int(counts.get("favourites", 0))
        picked_cnt = int(counts.get("picked", 0))
        rejected_cnt = int(counts.get("rejected", 0))
        unflagged_cnt = int(counts.get("unflagged", 0))
        recent_cnt = int(counts.get("recently_added", 0))
        last_import_cnt = int(counts.get("last_import", 0))

        # Collapsible Library Maintenance child group above Favourites (hidden if all 6 toggles are off)
        maint_prefs = dict(getattr(self, "_show_smart_maint", {}) or {})
        from src.db.library_maintenance_ops import MAINTENANCE_SMART_ALBUMS as _MAINT_DEFS
        from src.ui.smart_album_visibility import make_maintenance_icon as _make_maint_icon
        enabled_maint = [m for m in _MAINT_DEFS if maint_prefs.get(m["key"], False)]
        self._maint_group_item = None
        if enabled_maint:
            prev_exp = None
            if hasattr(self, "tree"):
                for ci in range(self.root_smart_albums.childCount()):
                    ch = self.root_smart_albums.child(ci)
                    if ch.data(0, _NODE_TYPE_ROLE) == "smart_maint_group":
                        prev_exp = ch.isExpanded()
                        break
            if prev_exp is None:
                raw_exp = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/nav_maint_expanded", False)
                prev_exp = str(raw_exp).strip().lower() in ("true", "1", "yes") if not isinstance(raw_exp, bool) else raw_exp
            maint_group = QTreeWidgetItem(["Library Maintenance"])
            maint_group.setData(0, _NODE_TYPE_ROLE, "smart_maint_group")
            maint_group.setData(0, _NODE_PAYLOAD_ROLE, "maintenance_group")
            tok = get_theme_tokens(getattr(self, "_current_theme_mode", "wlpg_aero"))
            maint_group.setIcon(0, _make_maint_icon("broom", 16, color_hex=tok.text_secondary))
            self._maint_items.clear()
            force_async_maint = getattr(self, "_async_maintenance_counts", None)
            use_sync_maint = (
                ("PYTEST_CURRENT_TEST" in os.environ)
                if force_async_maint is None
                else (not bool(force_async_maint))
            )
            if use_sync_maint:
                try:
                    m_summaries = {s["key"]: int(s.get("item_count", 0)) for s in repo.get_library_maintenance_summaries()}
                except Exception:
                    m_summaries = {}
                for mdef in enabled_maint:
                    mkey = mdef["key"]
                    mcnt = m_summaries.get(mkey, 0)
                    self._maint_count_cache[mkey] = mcnt
                    m_item = QTreeWidgetItem([f"{mdef['name']} ({mcnt})"])
                    m_item.setData(0, _NODE_TYPE_ROLE, "smart_maintenance")
                    m_item.setData(0, _NODE_PAYLOAD_ROLE, mkey)
                    m_item.setIcon(0, _make_maint_icon(mkey, 16, color_hex=tok.text_secondary))
                    if mdef.get("description"):
                        m_item.setToolTip(0, mdef["description"])
                    maint_group.addChild(m_item)
                    self._maint_items[mkey] = m_item
            else:
                for mdef in enabled_maint:
                    mkey = mdef["key"]
                    cached_mcnt = self._maint_count_cache.get(mkey)
                    label = f"{mdef['name']} ({cached_mcnt})" if cached_mcnt is not None else mdef["name"]
                    m_item = QTreeWidgetItem([label])
                    m_item.setData(0, _NODE_TYPE_ROLE, "smart_maintenance")
                    m_item.setData(0, _NODE_PAYLOAD_ROLE, mkey)
                    m_item.setIcon(0, _make_maint_icon(mkey, 16, color_hex=tok.text_secondary))
                    if mdef.get("description"):
                        m_item.setToolTip(0, mdef["description"])
                    maint_group.addChild(m_item)
                    self._maint_items[mkey] = m_item
                if getattr(repo, "engine", None) is not None:
                    from PySide6.QtCore import QThreadPool
                    from src.ui.async_ui_workers import LibraryMaintenanceCountsWorker

                    self._maint_count_gen += 1
                    mgen = self._maint_count_gen
                    mworker = LibraryMaintenanceCountsWorker(repo.engine, mgen)
                    mworker.setAutoDelete(False)
                    mworker.signals.setParent(self)
                    self._active_maint_count_workers.add(mworker)
                    mworker.signals.ready.connect(
                        self._on_maint_counts_ready,
                        Qt.ConnectionType.QueuedConnection,
                    )
                    mworker.signals.finished.connect(
                        lambda w=mworker: self._retire_maint_count_worker(w),
                        Qt.ConnectionType.QueuedConnection,
                    )
                    QThreadPool.globalInstance().start(mworker)
            self.root_smart_albums.addChild(maint_group)
            maint_group.setExpanded(bool(prev_exp))
            self._maint_group_item = maint_group

        if getattr(self, "_show_smart_favourites", True):
            fav_item = QTreeWidgetItem([f"Favourites ({fav_cnt})"])
            fav_item.setData(0, _NODE_TYPE_ROLE, "favourites")
            fav_item.setData(0, _NODE_PAYLOAD_ROLE, True)
            fav_item.setIcon(0, _make_builtin_smart_icon("heart"))
            self.root_smart_albums.addChild(fav_item)

        if getattr(self, "_show_smart_picked", True):
            pick_item = QTreeWidgetItem([f"Picked ({picked_cnt})"])
            pick_item.setData(0, _NODE_TYPE_ROLE, "smart_flag")
            pick_item.setData(0, _NODE_PAYLOAD_ROLE, 1)
            pick_item.setIcon(0, _make_builtin_smart_icon("picked"))
            self.root_smart_albums.addChild(pick_item)

        if getattr(self, "_show_smart_rejected", True):
            rej_item = QTreeWidgetItem([f"Rejected ({rejected_cnt})"])
            rej_item.setData(0, _NODE_TYPE_ROLE, "smart_flag")
            rej_item.setData(0, _NODE_PAYLOAD_ROLE, -1)
            rej_item.setIcon(0, _make_builtin_smart_icon("rejected"))
            self.root_smart_albums.addChild(rej_item)

        if getattr(self, "_show_smart_unflagged", True):
            unf_item = QTreeWidgetItem([f"Unflagged ({unflagged_cnt})"])
            unf_item.setData(0, _NODE_TYPE_ROLE, "smart_flag")
            unf_item.setData(0, _NODE_PAYLOAD_ROLE, 0)
            unf_item.setIcon(0, _make_builtin_smart_icon("unflagged"))
            self.root_smart_albums.addChild(unf_item)

        recent_item: QTreeWidgetItem | None = None
        if getattr(self, "_show_smart_recently_added", True):
            recent_item = QTreeWidgetItem([f"Recently Added ({recent_cnt})"])
            recent_item.setData(0, _NODE_TYPE_ROLE, "smart_recently_added")
            recent_item.setData(0, _NODE_PAYLOAD_ROLE, "recently_added")
            recent_item.setIcon(0, _make_builtin_smart_icon("recently_added"))
            self.root_smart_albums.addChild(recent_item)

        if getattr(self, "_show_smart_last_import", True) and last_import_cnt > 0:
            li_item = QTreeWidgetItem([f"Last Import ({last_import_cnt})"])
            li_item.setData(0, _NODE_TYPE_ROLE, "smart_last_import")
            li_item.setData(0, _NODE_PAYLOAD_ROLE, "last_import")
            li_item.setIcon(0, _make_builtin_smart_icon("last_import"))
            self.root_smart_albums.addChild(li_item)

        try:
            static_albums = repo.get_albums_with_counts()
        except Exception:
            static_albums = []
        for alb in static_albums:
            aid = int(alb["id"])
            name = str(alb["name"])
            cnt = int(alb.get("item_count", 0))
            item = QTreeWidgetItem([f"{name} ({cnt})"])
            item.setData(0, _NODE_TYPE_ROLE, "album")
            item.setData(0, _NODE_PAYLOAD_ROLE, (aid, name))
            item.setData(0, _OLD_NAME_ROLE, name)
            item.setIcon(0, album_icon)
            if alb.get("description"):
                item.setToolTip(0, str(alb["description"]))
            self.root_my_albums.addChild(item)
            self._album_items[aid] = item

        use_sync_smart = "PYTEST_CURRENT_TEST" in os.environ
        if use_sync_smart:
            try:
                smart_albums = repo.get_smart_albums_with_counts()
            except Exception:
                smart_albums = []
            for salb in smart_albums:
                sid = int(salb["id"])
                name = str(salb["name"])
                insert_idx: int | None = None
                if recent_item is not None and name.strip().lower() == "recently added":
                    idx = self.root_smart_albums.indexOfChild(recent_item)
                    if idx >= 0:
                        self.root_smart_albums.takeChild(idx)
                        insert_idx = idx
                    recent_item = None
                cnt = int(salb.get("item_count", 0))
                self._smart_album_count_cache[sid] = cnt
                item = QTreeWidgetItem([f"{name} ({cnt})"])
                item.setData(0, _NODE_TYPE_ROLE, "smart_album")
                item.setData(0, _NODE_PAYLOAD_ROLE, (sid, name))
                item.setIcon(0, smart_icon)
                if insert_idx is not None:
                    self.root_smart_albums.insertChild(insert_idx, item)
                else:
                    self.root_smart_albums.addChild(item)
                self._smart_album_items[sid] = item
        else:
            try:
                rows = repo.engine.catalog_conn().execute(
                    "SELECT id, name FROM smart_albums ORDER BY id ASC;"
                ).fetchall()
            except Exception:
                rows = []
            for r in rows:
                sid = int(r["id"])
                name = str(r["name"])
                insert_idx: int | None = None
                if recent_item is not None and name.strip().lower() == "recently added":
                    idx = self.root_smart_albums.indexOfChild(recent_item)
                    if idx >= 0:
                        self.root_smart_albums.takeChild(idx)
                        insert_idx = idx
                    recent_item = None
                cached_cnt = self._smart_album_count_cache.get(sid)
                label = f"{name} ({cached_cnt})" if cached_cnt is not None else name
                item = QTreeWidgetItem([label])
                item.setData(0, _NODE_TYPE_ROLE, "smart_album")
                item.setData(0, _NODE_PAYLOAD_ROLE, (sid, name))
                item.setIcon(0, smart_icon)
                if insert_idx is not None:
                    self.root_smart_albums.insertChild(insert_idx, item)
                else:
                    self.root_smart_albums.addChild(item)
                self._smart_album_items[sid] = item
            if rows and getattr(repo, "engine", None) is not None:
                from PySide6.QtCore import QThreadPool
                from src.ui.async_ui_workers import SmartAlbumCountsWorker

                self._smart_album_count_gen += 1
                gen = self._smart_album_count_gen
                worker = SmartAlbumCountsWorker(repo.engine, gen)
                worker.setAutoDelete(False)
                worker.signals.setParent(self)
                self._active_smart_count_workers.add(worker)
                worker.signals.ready.connect(
                    self._on_smart_album_counts_ready,
                    Qt.ConnectionType.QueuedConnection,
                )
                worker.signals.finished.connect(
                    lambda w=worker: self._retire_smart_count_worker(w),
                    Qt.ConnectionType.QueuedConnection,
                )
                QThreadPool.globalInstance().start(worker)

    def _on_smart_album_counts_ready(self, generation: int, smart_albums: list[dict[str, Any]]) -> None:
        if generation != getattr(self, "_smart_album_count_gen", 0):
            return
        self._updating_tree = True
        self.tree.blockSignals(True)
        try:
            for salb in smart_albums:
                sid = int(salb["id"])
                name = str(salb["name"])
                cnt = int(salb.get("item_count", 0))
                self._smart_album_count_cache[sid] = cnt
                item = self._smart_album_items.get(sid)
                if item is not None:
                    item.setText(0, f"{name} ({cnt})")
        finally:
            self.tree.blockSignals(False)
            self._updating_tree = False

    def _retire_smart_count_worker(self, worker: Any) -> None:
        self._active_smart_count_workers.discard(worker)
        sig = getattr(worker, "signals", None)
        if sig is not None:
            try:
                sig.deleteLater()
            except RuntimeError:
                pass

    def _on_maint_counts_ready(self, generation: int, summaries: list[dict[str, Any]]) -> None:
        if generation != getattr(self, "_maint_count_gen", 0):
            return
        self._updating_tree = True
        self.tree.blockSignals(True)
        try:
            for s in summaries or []:
                mkey = str(s.get("key") or "")
                if not mkey:
                    continue
                cnt = int(s.get("item_count", 0))
                self._maint_count_cache[mkey] = cnt
                item = self._maint_items.get(mkey)
                if item is not None:
                    name = str(s.get("name") or item.text(0))
                    try:
                        item.setText(0, f"{name} ({cnt})")
                    except RuntimeError:
                        pass
        finally:
            self.tree.blockSignals(False)
            self._updating_tree = False

    def _retire_maint_count_worker(self, worker: Any) -> None:
        self._active_maint_count_workers.discard(worker)
        sig = getattr(worker, "signals", None)
        if sig is not None:
            try:
                sig.deleteLater()
            except RuntimeError:
                pass

    def refresh_albums_only(self, repo: CatalogRepository) -> None:
        """Refresh only the Static and Smart Albums counts without rebuilding the full tree."""
        self._repo = repo
        self._updating_tree = True
        sb = self.tree.verticalScrollBar()
        prev_scroll_y = sb.value() if sb is not None else 0
        self.tree.blockSignals(True)
        try:
            self._populate_albums_section(repo)
            if getattr(self, "_dark_mode", False):
                self._sync_tree_item_colors()
            self._sync_tree_selection(scroll_to_selected=False)
        finally:
            self.tree.blockSignals(False)
            if sb is not None:
                sb.setValue(prev_scroll_y)
            self._updating_tree = False
        self._update_summary_label()

    def set_builtin_smart_albums_visibility(
        self,
        *,
        favourites: bool | None = None,
        picked: bool | None = None,
        rejected: bool | None = None,
        unflagged: bool | None = None,
        recently_added: bool | None = None,
        last_import: bool | None = None,
        maintenance: dict[str, bool] | None = None,
        emit_signal: bool = True,
    ) -> None:
        changed = False
        if favourites is not None and bool(favourites) != getattr(self, "_show_smart_favourites", True):
            self._show_smart_favourites = bool(favourites)
            changed = True
        if picked is not None and bool(picked) != getattr(self, "_show_smart_picked", True):
            self._show_smart_picked = bool(picked)
            changed = True
        if rejected is not None and bool(rejected) != getattr(self, "_show_smart_rejected", True):
            self._show_smart_rejected = bool(rejected)
            changed = True
        if unflagged is not None and bool(unflagged) != getattr(self, "_show_smart_unflagged", False):
            self._show_smart_unflagged = bool(unflagged)
            changed = True
        if recently_added is not None and bool(recently_added) != getattr(self, "_show_smart_recently_added", True):
            self._show_smart_recently_added = bool(recently_added)
            changed = True
        if last_import is not None and bool(last_import) != getattr(self, "_show_smart_last_import", True):
            self._show_smart_last_import = bool(last_import)
            changed = True
        if maintenance is not None:
            cur_m = dict(getattr(self, "_show_smart_maint", {}) or {})
            for k, v in maintenance.items():
                sk, bv = str(k), bool(v)
                if cur_m.get(sk) != bv:
                    cur_m[sk] = bv
                    changed = True
            self._show_smart_maint = cur_m
        if changed and getattr(self, "_repo", None) is not None:
            self.refresh_albums_only(self._repo)
        if emit_signal:
            self.builtin_smart_albums_changed.emit()

    def active_album_id(self) -> int | None:
        """Return currently selected Static Album id, or None."""
        return self._album_id

    def active_smart_album_id(self) -> int | None:
        """Return currently selected Smart Album id, or None."""
        return self._smart_album_id

    def _apply_tag_item_visual_state(
        self, item: QTreeWidgetItem, state: Literal["neutral", "include", "exclude"]
    ) -> None:
        tok = get_theme_tokens(getattr(self, "_current_theme_mode", "wlpg_aero"))
        base_text = item.text(0)
        if base_text.startswith("[NOT] "):
            base_text = base_text[6:]
        item.setData(0, _TAG_FILTER_STATE_ROLE, state)
        font = item.font(0)
        if state == "include":
            font.setStrikeOut(False)
            font.setBold(True)
            item.setFont(0, font)
            inc_col = (tok.nav_sel_accent_bar or "#60A5FA") if tok.is_dark else "#005A9E"
            item.setForeground(0, QBrush(QColor(inc_col)))
            item.setText(0, base_text)
            item.setSelected(True)
        elif state == "exclude":
            font.setStrikeOut(True)
            font.setBold(True)
            item.setFont(0, font)
            exc_col = "#F87171" if tok.is_dark else "#C50F1F"
            item.setForeground(0, QBrush(QColor(exc_col)))
            item.setText(0, f"[NOT] {base_text}")
        else:
            font.setStrikeOut(False)
            font.setBold(False)
            item.setFont(0, font)
            item.setForeground(0, QBrush(QColor(tok.text_primary)))
            item.setText(0, base_text)

    # -------------------------------------------------------------------------
    # Visual Selection Synchronization
    # -------------------------------------------------------------------------
    def _sync_tree_selection(
        self,
        *,
        scroll_to_selected: bool = True,
        select_all_default: bool = True,
    ) -> None:
        """Synchronizes tree node visual selection (.setSelected) with internal filter state."""
        prev_block = self.tree.blockSignals(True)
        try:
            for d_it in getattr(self, "_descendant_selected_items", []):
                try:
                    d_it.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                except RuntimeError:
                    pass
            self._descendant_selected_items.clear()
            self.tree.clearSelection()

            # 0. Albums & Smart Albums (single or multi-selection)
            has_album = False
            eff_album_ids = list(self._album_ids) if self._album_ids else (
                [self._album_id] if self._album_id is not None else []
            )
            eff_smart_ids = list(self._smart_album_ids) if self._smart_album_ids else (
                [self._smart_album_id] if self._smart_album_id is not None else []
            )
            first_alb_item: QTreeWidgetItem | None = None
            for aid in eff_album_ids:
                a_item = self._album_items.get(int(aid))
                if a_item is None:
                    continue
                a_item.setSelected(True)
                p = a_item.parent()
                while p:
                    p.setExpanded(True)
                    p = p.parent()
                if first_alb_item is None:
                    first_alb_item = a_item
                has_album = True
            for sid in eff_smart_ids:
                s_item = self._smart_album_items.get(int(sid))
                if s_item is None:
                    continue
                s_item.setSelected(True)
                p = s_item.parent()
                while p:
                    p.setExpanded(True)
                    p = p.parent()
                if first_alb_item is None:
                    first_alb_item = s_item
                has_album = True
            if first_alb_item is not None:
                self.tree.setCurrentItem(first_alb_item, 0, QItemSelectionModel.NoUpdate)
                if scroll_to_selected:
                    self.tree.scrollToItem(first_alb_item)

            # 1. Folders (single or multi-selection + descendant subfolder highlight when Subfolders is ON)
            has_folder = False
            eff_folder_ids = list(self._folder_ids) if self._folder_ids else (
                [self._folder_id] if self._folder_id is not None else []
            )
            if not has_album and eff_folder_ids:
                first_f_item: QTreeWidgetItem | None = None
                names: list[str] = []
                for fid in eff_folder_ids:
                    f_item = self._folder_items.get(fid)
                    if f_item is None:
                        continue
                    names.append(f_item.text(0))
                    f_item.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                    f_item.setSelected(True)
                    if self._include_subfolders:
                        self._mark_descendants_selected(f_item, True)
                    p = f_item.parent()
                    while p:
                        p.setExpanded(True)
                        p = p.parent()
                    if first_f_item is None:
                        first_f_item = f_item
                    has_folder = True
                for fid in eff_folder_ids:
                    f_item = self._folder_items.get(fid)
                    if f_item is not None:
                        f_item.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                if names:
                    self._folder_names = names
                    self._folder_name = names[0] if len(names) == 1 else f"{len(names)} folders"
                if first_f_item is not None:
                    self.tree.setCurrentItem(
                        first_f_item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                    )
                    if scroll_to_selected:
                        self.tree.scrollToItem(first_f_item)

            # 2. Dates (single or multi-selection + descendant Month/Day highlight)
            has_date = False
            eff_dates = list(self._dates) if self._dates else (
                [(self._date_year, self._date_month, self._date_day)]
                if self._date_year is not None
                else []
            )
            if eff_dates and hasattr(self, "root_dates") and self.root_dates is not None:
                def find_date_item(
                    parent_item: QTreeWidgetItem,
                    target_pl: tuple[int, int | None, int | None],
                ) -> QTreeWidgetItem | None:
                    ty, tm, td = target_pl
                    for i in range(parent_item.childCount()):
                        child = parent_item.child(i)
                        if child is not None:
                            c_payload = child.data(0, _NODE_PAYLOAD_ROLE)
                            if c_payload == target_pl:
                                return child
                            if (
                                td is not None
                                and isinstance(c_payload, tuple)
                                and len(c_payload) == 3
                                and c_payload[2] is None
                                and c_payload[1] is not None
                                and c_payload[0] == ty
                                and c_payload[1] == tm
                            ):
                                self._ensure_date_month_days_populated(child)
                            found = find_date_item(child, target_pl)
                            if found is not None:
                                return found
                    return None

                first_d_item: QTreeWidgetItem | None = None
                for target_payload in eff_dates:
                    matched = find_date_item(self.root_dates, target_payload)
                    if matched is not None:
                        matched.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                        matched.setSelected(True)
                        self._mark_descendants_selected(matched, True)
                        p = matched.parent()
                        while p:
                            p.setExpanded(True)
                            p = p.parent()
                        if first_d_item is None:
                            first_d_item = matched
                        has_date = True
                if first_d_item is not None and not has_folder:
                    self.tree.setCurrentItem(
                        first_d_item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                    )
                    if scroll_to_selected:
                        self.tree.scrollToItem(first_d_item)

            # 3. Tags (including descendant subtags visually highlighted under included parent tags)
            for tid, t_item in self._tag_items.items():
                if tid in self._include_tag_ids:
                    t_item.setSelected(True)
                    self._apply_tag_item_visual_state(t_item, "include")
                    self._mark_descendants_selected(t_item, True, skip_excluded_tags=True)
                elif tid in self._exclude_tag_ids:
                    self._apply_tag_item_visual_state(t_item, "exclude")
                else:
                    self._apply_tag_item_visual_state(t_item, "neutral")
            # Re-apply include descendant highlights after neutral reset pass
            for tid in self._include_tag_ids:
                t_item = self._tag_items.get(tid)
                if t_item is not None:
                    t_item.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                    t_item.setSelected(True)
                    self._mark_descendants_selected(t_item, True, skip_excluded_tags=True)
            for tid in self._include_tag_ids:
                t_item = self._tag_items.get(tid)
                if t_item is not None:
                    t_item.setData(0, _DESCENDANT_SELECTED_ROLE, False)

            # 4. Untagged
            if hasattr(self, "item_untagged") and self.item_untagged is not None:
                self.item_untagged.setSelected(self._untagged_only)

            # 5. People
            for pid, p_item in self._person_items.items():
                p_item.setSelected(pid in self._person_ids)

            # 6. Ratings
            for r_val, r_item in self._rating_items.items():
                r_item.setCheckState(0, Qt.Checked if r_val in self._ratings else Qt.Unchecked)

            # 6b. Places (single or multi-selection + descendant State/City highlight)
            has_place = False
            eff_locs = list(self._locations) if self._locations else (
                [(self._location_country or "", self._location_state or "", self._location_city or "")]
                if (self._location_country or self._location_state or self._location_city)
                else []
            )
            if eff_locs and hasattr(self, "root_places") and self.root_places is not None:
                def find_place_item(
                    parent_item: QTreeWidgetItem, target_pl: tuple[str, str, str]
                ) -> QTreeWidgetItem | None:
                    for i in range(parent_item.childCount()):
                        child = parent_item.child(i)
                        if child is not None:
                            if child.data(0, _NODE_PAYLOAD_ROLE) == target_pl:
                                return child
                            found = find_place_item(child, target_pl)
                            if found is not None:
                                return found
                    return None

                first_p_item: QTreeWidgetItem | None = None
                for target_place in eff_locs:
                    matched_place = find_place_item(self.root_places, target_place)
                    if matched_place is not None:
                        matched_place.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                        matched_place.setSelected(True)
                        self._mark_descendants_selected(matched_place, True)
                        p = matched_place.parent()
                        while p:
                            p.setExpanded(True)
                            p = p.parent()
                        if first_p_item is None:
                            first_p_item = matched_place
                        has_place = True
                if first_p_item is not None and not has_folder:
                    self.tree.setCurrentItem(
                        first_p_item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                    )
                    if scroll_to_selected:
                        self.tree.scrollToItem(first_p_item)

            # 6c. Cameras & Subjects (single or multi-selection)
            has_camera = False
            eff_cams = list(self._camera_models) if self._camera_models else (
                [self._camera_model] if self._camera_model else []
            )
            if eff_cams and self._camera_items:
                first_cam_item: QTreeWidgetItem | None = None
                for cam_m in eff_cams:
                    cam_item = self._camera_items.get(cam_m.lower())
                    if cam_item is not None:
                        cam_item.setSelected(True)
                        if first_cam_item is None:
                            first_cam_item = cam_item
                        has_camera = True
                if first_cam_item is not None:
                    self.tree.setCurrentItem(
                        first_cam_item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                    )
                    if hasattr(self, "root_cameras") and self.root_cameras is not None:
                        self.root_cameras.setExpanded(True)
                    if scroll_to_selected:
                        self.tree.scrollToItem(first_cam_item)

            has_subject = False
            eff_subjs = list(self._active_subject_keys) if self._active_subject_keys else (
                [self._active_subject_key] if self._active_subject_key else []
            )
            if eff_subjs and self._subject_items:
                first_subj_item: QTreeWidgetItem | None = None
                for skey in eff_subjs:
                    subj_item = self._subject_items.get(skey)
                    if subj_item is not None:
                        subj_item.setSelected(True)
                        if first_subj_item is None:
                            first_subj_item = subj_item
                        has_subject = True
                if first_subj_item is not None:
                    self.tree.setCurrentItem(
                        first_subj_item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                    )
                    if hasattr(self, "root_subjects") and self.root_subjects is not None:
                        self.root_subjects.setExpanded(True)
                    if scroll_to_selected:
                        self.tree.scrollToItem(first_subj_item)

            # 7. All photos and videos (highlighted whenever no specific facet filter is active)
            is_all_media = (
                not has_album
                and not has_folder
                and not has_date
                and not has_place
                and not has_camera
                and not has_subject
                and not self._include_tag_ids
                and not self._exclude_tag_ids
                and not self._untagged_only
                and not self._person_ids
                and not self._ratings
            )
            if select_all_default:
                if is_all_media and self._dates_section_active and hasattr(self, "root_dates") and self.root_dates is not None:
                    self.root_dates.setSelected(True)
                    self.tree.setCurrentItem(self.root_dates)
                elif hasattr(self, "root_all") and self.root_all is not None:
                    self.root_all.setSelected(is_all_media)
                    if is_all_media:
                        self.tree.setCurrentItem(self.root_all)
        finally:
            self.tree.blockSignals(prev_block)

    # -------------------------------------------------------------------------
    # User Interaction Slots
    # -------------------------------------------------------------------------
    def _on_subfolders_toggled(self, checked: bool) -> None:
        self._include_subfolders = bool(checked)
        self._sync_tree_selection(scroll_to_selected=False)
        self._update_summary_label()
        self.filter_changed.emit()

    def _on_tag_boolean_changed(self, _index: int) -> None:
        if hasattr(self, "cmb_tag_boolean"):
            mode = self.cmb_tag_boolean.currentData()
            self._tag_boolean_mode = "OR" if mode == "OR" else "AND"
        self._update_summary_label()
        self.filter_changed.emit()

    def _on_tree_selection_changed(self) -> None:
        if self._updating_tree:
            return
        selected = self.tree.selectedItems()
        if not selected:
            self._sync_tree_selection(scroll_to_selected=False)
            return
        if all(str(it.data(0, _NODE_TYPE_ROLE) or "").startswith("section_") for it in selected):
            return

        tag_items: list[QTreeWidgetItem] = []
        person_ids: set[int] = set()
        untagged_sel = False
        folder_items: list[QTreeWidgetItem] = []
        date_items: list[QTreeWidgetItem] = []
        place_items: list[QTreeWidgetItem] = []
        album_tuples: list[tuple[int, str]] = []
        smart_album_tuples: list[tuple[int, str]] = []
        seen_aids: set[int] = set()
        seen_sids: set[int] = set()
        camera_vals: list[str] = []
        subject_tuples: list[tuple[str, str]] = []
        all_media = False

        for it in selected:
            ntype = it.data(0, _NODE_TYPE_ROLE)
            payload = it.data(0, _NODE_PAYLOAD_ROLE)
            if ntype == "tag" and payload is not None:
                tag_items.append(it)
            elif ntype == "untagged":
                untagged_sel = True
            elif ntype == "person" and payload is not None:
                person_ids.add(int(payload))
            elif ntype == "folder" and payload is not None:
                folder_items.append(it)
            elif ntype == "date" and isinstance(payload, tuple):
                date_items.append(it)
            elif ntype == "place" and isinstance(payload, tuple):
                place_items.append(it)
            elif ntype == "album" and isinstance(payload, tuple):
                aid = int(payload[0])
                if aid not in seen_aids:
                    seen_aids.add(aid)
                    album_tuples.append((aid, str(payload[1])))
            elif ntype == "smart_album" and isinstance(payload, tuple):
                sid = int(payload[0])
                if sid not in seen_sids:
                    seen_sids.add(sid)
                    smart_album_tuples.append((sid, str(payload[1])))
            elif ntype == "camera_item" and payload is not None:
                cam_s = str(payload)
                if cam_s not in camera_vals:
                    camera_vals.append(cam_s)
            elif ntype == "subject_item" and isinstance(payload, tuple):
                tup = (str(payload[0]), str(payload[1]))
                if tup not in subject_tuples:
                    subject_tuples.append(tup)
            elif ntype == "subject_category" and isinstance(payload, tuple) and len(payload) >= 2:
                for ck, cl in payload[1]:
                    tup = (str(ck), str(cl))
                    if tup not in subject_tuples:
                        subject_tuples.append(tup)
            elif ntype == "favourites":
                self._flag_filter = None
                self._flagged_only = False
                self.favourite_filter_requested.emit(True)
                return
            elif ntype == "smart_flag" and payload is not None:
                self.flag_filter_requested.emit(int(payload))
                return
            elif ntype == "smart_recently_added":
                self.builtin_smart_album_requested.emit("recently_added")
                return
            elif ntype == "smart_last_import":
                self.builtin_smart_album_requested.emit("last_import")
                return
            elif ntype == "smart_maintenance" and payload:
                self.builtin_smart_album_requested.emit(f"maintenance:{payload}")
                return
            elif ntype == "smart_maint_group":
                return
            elif ntype == "all_media":
                all_media = True

        # Prune descendant nodes that were automatically highlighted beneath a selected ancestor
        pruned_tags = self._prune_redundant_descendant_items(tag_items)
        tag_ids: set[int] = {int(it.data(0, _NODE_PAYLOAD_ROLE)) for it in pruned_tags}
        pruned_folders = (
            self._prune_redundant_descendant_items(folder_items)
            if self._include_subfolders
            else folder_items
        )
        folder_tuples: list[tuple[int, str]] = [
            (int(it.data(0, _NODE_PAYLOAD_ROLE)), it.text(0)) for it in pruned_folders
        ]
        pruned_dates = self._prune_redundant_descendant_items(date_items)
        date_tuples: list[tuple[int, int | None, int | None]] = [
            (int(pl[0]), pl[1], pl[2])
            for pl in (it.data(0, _NODE_PAYLOAD_ROLE) for it in pruned_dates)
            if isinstance(pl, tuple) and len(pl) == 3 and pl[0] is not None
        ]
        pruned_places = self._prune_redundant_descendant_items(place_items)
        place_tuples: list[tuple[str, str, str]] = [
            (str(pl[0] or ""), str(pl[1] or ""), str(pl[2] or ""))
            for pl in (it.data(0, _NODE_PAYLOAD_ROLE) for it in pruned_places)
            if isinstance(pl, tuple) and len(pl) == 3
        ]

        if all_media and (
            bool(album_tuples)
            or bool(smart_album_tuples)
            or folder_tuples
            or date_tuples
            or place_tuples
            or camera_vals
            or subject_tuples
            or tag_ids
            or person_ids
            or untagged_sel
        ):
            all_media = False
            if hasattr(self, "root_all") and self.root_all is not None:
                self.root_all.setSelected(False)

        if all_media:
            self._last_sel_handled_node = ("all_media", None)
            self._last_sel_handled_ts = time.monotonic()
            self._all_media_handled_on_press = True
            self.clear_all_filters()
            return

        if album_tuples or smart_album_tuples:
            if len(album_tuples) == 1 and not smart_album_tuples:
                self._last_sel_handled_node = ("album", int(album_tuples[0][0]))
            elif len(smart_album_tuples) == 1 and not album_tuples:
                self._last_sel_handled_node = ("smart_album", int(smart_album_tuples[0][0]))
            else:
                self._last_sel_handled_node = None
            self._last_sel_handled_ts = time.monotonic()
            self._select_albums_scope(
                album_tuples=album_tuples,
                smart_album_tuples=smart_album_tuples,
            )
            return

        if subject_tuples:
            new_keys = [k for k, _ in subject_tuples]
            new_labels = [l for _, l in subject_tuples]
            ctrl_held = bool(QGuiApplication.keyboardModifiers() & Qt.ControlModifier)
            self._updating_tree = True
            try:
                if not ctrl_held:
                    self._folder_ids = []
                    self._folder_id = None
                    self._folder_names = []
                    self._folder_name = "All folders"
                    self._dates = []
                    self._date_year = self._date_month = self._date_day = None
                    self._camera_models = []
                    self._camera_model = None
                    self._locations = []
                    self._location_country = self._location_state = self._location_city = None
                self._active_subject_keys = new_keys
                self._active_subject_labels = new_labels
                self._active_subject_key = new_keys[0]
                self._active_subject_label = " + ".join(new_labels) if len(new_labels) > 1 else new_labels[0]
                self._sync_tree_selection(scroll_to_selected=False)
            finally:
                self._updating_tree = False
            self._update_summary_label()
            if len(subject_tuples) == 1:
                self.subject_selected.emit(subject_tuples[0][0], subject_tuples[0][1])
            self.subjects_selected.emit(list(subject_tuples))
            return

        changed = False
        if self._active_subject_key is not None or self._active_subject_keys:
            self._active_subject_key = None
            self._active_subject_label = ""
            self._active_subject_keys = []
            self._active_subject_labels = []
            changed = True
        if self._clear_album_fields():
            changed = True
        ctrl_held = bool(QGuiApplication.keyboardModifiers() & Qt.ControlModifier)

        # Locations (single or multi-selection)
        if place_tuples:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)
            if self._locations != place_tuples:
                self._locations = place_tuples
                c0, s0, ci0 = place_tuples[0]
                self._location_country = c0 or None
                self._location_state = s0 or None
                self._location_city = ci0 or None
                changed = True
            if not ctrl_held:
                if self._folder_ids or self._folder_id is not None:
                    self._folder_ids = []
                    self._folder_id = None
                    self._folder_names = []
                    self._folder_name = "All folders"
                    changed = True
                if self._dates or self._date_year is not None:
                    self._dates = []
                    self._date_year = self._date_month = self._date_day = None
                    changed = True
                if self._camera_models or self._camera_model is not None:
                    self._camera_models = []
                    self._camera_model = None
                    changed = True
        elif not ctrl_held and (self._locations or self._location_country or self._location_state or self._location_city) and (
            folder_tuples or date_tuples or camera_vals
        ):
            self._locations = []
            self._location_country = None
            self._location_state = None
            self._location_city = None
            changed = True

        # Folders (single or multi-selection)
        if folder_tuples:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)
            new_fids = [fid for fid, _ in folder_tuples]
            new_fnames = [fn for _, fn in folder_tuples]
            if self._folder_ids != new_fids:
                self._folder_ids = new_fids
                self._folder_names = new_fnames
                self._folder_id = new_fids[0]
                self._folder_name = new_fnames[0] if len(new_fnames) == 1 else f"{len(new_fnames)} folders"
                changed = True
            if not ctrl_held and (self._dates or self._date_year is not None or self._date_month is not None or self._date_day is not None):
                self._dates = []
                self._date_year = None
                self._date_month = None
                self._date_day = None
                changed = True
        elif not ctrl_held and date_tuples:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)
            if self._folder_ids or self._folder_id is not None:
                self._folder_ids = []
                self._folder_names = []
                self._folder_id = None
                self._folder_name = "All folders"
                changed = True

        # Dates (single or multi-selection)
        if date_tuples:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)
            if self._dates != date_tuples:
                self._dates = date_tuples
                y0, m0, d0 = date_tuples[0]
                self._date_year, self._date_month, self._date_day = y0, m0, d0
                changed = True

        if self._include_tag_ids != tag_ids:
            self._include_tag_ids = tag_ids
            changed = True
        if self._untagged_only != untagged_sel:
            self._untagged_only = untagged_sel
            changed = True
        if self._person_ids != person_ids:
            self._person_ids = person_ids
            changed = True

        # Cameras (single or multi-selection)
        if camera_vals:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)
            if self._camera_models != camera_vals:
                self._camera_models = camera_vals
                self._camera_model = camera_vals[0]
                changed = True
        elif not ctrl_held and (self._camera_models or self._camera_model is not None) and (
            folder_tuples or date_tuples or place_tuples or tag_ids or person_ids or untagged_sel
        ):
            self._camera_models = []
            self._camera_model = None
            changed = True

        if tag_ids or person_ids or untagged_sel:
            if hasattr(self, "root_all") and self.root_all is not None and self.root_all.isSelected():
                self.root_all.setSelected(False)

        if changed or folder_tuples or date_tuples or place_tuples or tag_ids:
            # Refresh tree visual highlights so descendant subfolders/dates/places/tags match WLPG
            self._updating_tree = True
            try:
                self._sync_tree_selection(scroll_to_selected=False)
            finally:
                self._updating_tree = False

        if changed:
            if folder_tuples and len(folder_tuples) == 1:
                self._last_sel_handled_node = ("folder", int(folder_tuples[0][0]))
            elif date_tuples and len(date_tuples) == 1:
                self._last_sel_handled_node = ("date", tuple(date_tuples[0]))
            elif place_tuples and len(place_tuples) == 1:
                self._last_sel_handled_node = ("place", tuple(place_tuples[0]))
            else:
                self._last_sel_handled_node = None
            self._last_sel_handled_ts = time.monotonic()
            self._dates_section_active = False
            self._update_summary_label()
            self.filter_changed.emit()

    def _on_item_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._updating_tree:
            return
        if self._checkbox_just_changed:
            self._checkbox_just_changed = False
            return

        ntype = item.data(0, _NODE_TYPE_ROLE)
        payload = item.data(0, _NODE_PAYLOAD_ROLE)
        ctrl_held = bool(QGuiApplication.keyboardModifiers() & Qt.ControlModifier)
        shift_held = bool(QGuiApplication.keyboardModifiers() & Qt.ShiftModifier)

        if ntype == "all_media":
            if getattr(self, "_all_media_handled_on_press", False):
                self._all_media_handled_on_press = False
                return
            self.clear_all_filters()
            return
        self._all_media_handled_on_press = False
        if ntype == "section_albums":
            item.setExpanded(True)
            self.albums_view_requested.emit()
            self.albums_section_requested.emit("all")
            return
        if ntype == "section_my_albums":
            item.setExpanded(True)
            self.albums_section_requested.emit("my")
            return
        if ntype == "section_smart_albums":
            item.setExpanded(True)
            self.albums_section_requested.emit("smart")
            return
        if ntype == "album" and isinstance(payload, tuple):
            if ctrl_held or shift_held or (len(self._album_ids) + len(self._smart_album_ids) > 1):
                return
            if (
                getattr(self, "_last_sel_handled_node", None) == ("album", int(payload[0]))
                and (time.monotonic() - getattr(self, "_last_sel_handled_ts", 0.0)) < 0.35
            ):
                return
            self._select_album_scope(album_id=int(payload[0]), album_name=str(payload[1]))
            return
        if ntype == "smart_album" and isinstance(payload, tuple):
            if ctrl_held or shift_held or (len(self._album_ids) + len(self._smart_album_ids) > 1):
                return
            if (
                getattr(self, "_last_sel_handled_node", None) == ("smart_album", int(payload[0]))
                and (time.monotonic() - getattr(self, "_last_sel_handled_ts", 0.0)) < 0.35
            ):
                return
            self._select_smart_album_scope(smart_album_id=int(payload[0]), smart_album_name=str(payload[1]))
            return
        if ntype == "section_folders":
            self._folder_id = None
            self._folder_ids = []
            self._folder_name = "All folders"
            self._folder_names = []
            item.setExpanded(True)
            self._sync_tree_selection(scroll_to_selected=False)
            self._update_summary_label()
            self.filter_changed.emit()
            return
        if ntype == "section_dates":
            if item.childCount() > 0:
                item.setExpanded(True)
            self.timeline_view_requested.emit()
            return
        if ntype == "section_tags":
            self._updating_tree = True
            try:
                self._include_tag_ids.clear()
                self._exclude_tag_ids.clear()
                self._untagged_only = False
                for d_it in getattr(self, "_descendant_selected_items", []):
                    try:
                        d_it.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                        d_it.setSelected(False)
                    except RuntimeError:
                        pass
                self._descendant_selected_items.clear()
                if item.childCount() > 0:
                    item.setExpanded(True)
                for t_item in self._tag_items.values():
                    t_item.setSelected(False)
                    self._apply_tag_item_visual_state(t_item, "neutral")
                self._mark_descendants_selected(item, True, skip_excluded_tags=True)
                if hasattr(self, "item_untagged") and self.item_untagged is not None:
                    self.item_untagged.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                    self.item_untagged.setSelected(False)
                item.setSelected(True)
            finally:
                self._updating_tree = False
            self._update_summary_label()
            self.filter_changed.emit()
            return
        if ntype == "section_people":
            self.select_person(None, emit_signal=False)
            self.people_directory_requested.emit()
            return
        if ntype == "section_ratings":
            if item.childCount() > 0:
                item.setExpanded(not item.isExpanded())
            return
        if ntype == "section_places":
            self.places_root_clicked.emit()
            return
        if ntype == "smart_maint_group":
            item.setExpanded(not item.isExpanded())
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/nav_maint_expanded", item.isExpanded())
            return
        if ntype == "section_cameras":
            self.cameras_root_clicked.emit()
            return
        if ntype == "section_subjects":
            self.subjects_section_clicked.emit()
            self.subjects_root_clicked.emit()
            return
        if ntype == "place":
            if ctrl_held or shift_held or len(self._locations) > 1:
                return
            country, state, city = payload if isinstance(payload, tuple) else (str(payload), "", "")
            if (
                getattr(self, "_last_sel_handled_node", None) == ("place", (str(country or ""), str(state or ""), str(city or "")))
                and (time.monotonic() - getattr(self, "_last_sel_handled_ts", 0.0)) < 0.35
            ):
                return
            self.place_selected.emit(country, state, city)
            return
        if ntype == "folder":
            if item.childCount() > 0:
                item.setExpanded(True)
            if ctrl_held or shift_held or len(self._folder_ids) > 1:
                return
            if (
                (
                    getattr(self, "_last_sel_handled_node", None) == ("folder", int(payload))
                    and (time.monotonic() - getattr(self, "_last_sel_handled_ts", 0.0)) < 0.35
                )
                or (self._folder_ids == [int(payload)] and not self._dates and self._album_id is None)
            ):
                return
            self._folder_id = int(payload)
            self._folder_ids = [int(payload)]
            self._folder_name = item.text(0)
            self._folder_names = [item.text(0)]
            if hasattr(self, "root_all") and self.root_all is not None:
                self.root_all.setSelected(False)
            self._updating_tree = True
            try:
                self._sync_tree_selection(scroll_to_selected=False)
            finally:
                self._updating_tree = False
            self._update_summary_label()
            self.filter_changed.emit()
            return
        if ntype == "date" and isinstance(payload, tuple):
            if ctrl_held or shift_held or len(self._dates) > 1:
                return
            if (
                (
                    getattr(self, "_last_sel_handled_node", None) == ("date", tuple(payload))
                    and (time.monotonic() - getattr(self, "_last_sel_handled_ts", 0.0)) < 0.35
                )
                or (self._dates == [(int(payload[0]), payload[1], payload[2])] and not self._folder_ids)
            ):
                return
            self._date_year, self._date_month, self._date_day = payload
            self._dates = [(int(payload[0]), payload[1], payload[2])]
            if hasattr(self, "root_all") and self.root_all is not None:
                self.root_all.setSelected(False)
            self._updating_tree = True
            try:
                self._sync_tree_selection(scroll_to_selected=False)
            finally:
                self._updating_tree = False
            self._update_summary_label()
            self.filter_changed.emit()
            return
        if ntype in ("tag", "untagged", "person", "camera_item", "subject_item", "subject_category"):
            # Handled reactively by itemSelectionChanged
            return
        if ntype == "rating":
            r_val = int(payload)
            if ctrl_held:
                new_set = set(self._ratings)
                if r_val in new_set:
                    new_set.discard(r_val)
                else:
                    new_set.add(r_val)
                self.select_ratings(sorted(new_set))
            else:
                self.select_ratings([r_val])
            return

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._updating_tree:
            return
        ntype = item.data(0, _NODE_TYPE_ROLE)
        payload = item.data(0, _NODE_PAYLOAD_ROLE)

        # Handle inline folder rename completion
        if ntype == "folder" and getattr(self, "_editing_folder_item", None) is item:
            new_name = item.text(0).strip()
            old_name = self._editing_folder_old_name
            if new_name == old_name:
                return  # Initial setFlags trigger; editing still active

            # User committed a new name: finish editing
            old_path = self._editing_folder_old_path
            is_priv = bool(
                getattr(self, "_editing_folder_was_private", False)
                or item.toolTip(0).endswith(" (Private)")
            )
            self._editing_folder_item = None
            self._editing_folder_was_private = False
            restore_old_text = f"🔒 {old_name}" if is_priv and not old_name.startswith("🔒 ") else old_name
            self._updating_tree = True
            try:
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            finally:
                self._updating_tree = False

            if not new_name:
                self._updating_tree = True
                try:
                    item.setText(0, restore_old_text)
                finally:
                    self._updating_tree = False
                return

            invalid_chars = set(r'\/:*?"<>|')
            if any(c in invalid_chars for c in new_name):
                self._updating_tree = True
                try:
                    item.setText(0, restore_old_text)
                finally:
                    self._updating_tree = False
                QToolTip.showText(
                    QCursor.pos(),
                    "A folder name cannot contain any of the following characters:\n\\ / : * ? \" < > |",
                    self.tree,
                )
                return

            old_p = Path(old_path)
            new_p = old_p.parent / new_name

            if new_p.exists():
                self._updating_tree = True
                try:
                    item.setText(0, restore_old_text)
                finally:
                    self._updating_tree = False
                QToolTip.showText(
                    QCursor.pos(),
                    f"A folder named '{new_name}' already exists in this location.",
                    self.tree,
                )
                return

            self.folder_about_to_rename.emit(str(old_p))
            rename_err: Exception | None = None
            for attempt in range(4):
                try:
                    os.rename(str(old_p), str(new_p))
                    rename_err = None
                    break
                except PermissionError as exc:
                    rename_err = exc
                    QApplication.processEvents()
                    time.sleep(0.05)
                except Exception as exc:
                    rename_err = exc
                    break
            if rename_err is not None:
                logger.warning("Could not rename folder '%s' -> '%s': %s", old_p, new_p, rename_err)
                self._updating_tree = True
                try:
                    item.setText(0, restore_old_text)
                finally:
                    self._updating_tree = False
                QMessageBox.warning(
                    self,
                    "Rename Folder",
                    f"Could not rename folder:\n{rename_err}",
                )
                return

            display_name = f"🔒 {new_name}" if is_priv else new_name
            tooltip_str = f"{new_p} (Private)" if is_priv else str(new_p)
            self._updating_tree = True
            try:
                item.setText(0, display_name)
                item.setToolTip(0, tooltip_str)
                item.setData(0, _OLD_NAME_ROLE, new_name)
                item.setData(0, _OLD_PATH_ROLE, str(new_p))
            finally:
                self._updating_tree = False

            if old_path in self._favourite_paths:
                idx = self._favourite_paths.index(old_path)
                self._favourite_paths[idx] = str(new_p)
                self._rebuild_favourites_menu()

            self.folder_renamed.emit(str(old_p), str(new_p), new_name)
            return

        self._checkbox_just_changed = True
        checked = item.checkState(0) == Qt.Checked

        self._updating_tree = True
        try:
            if ntype == "tag":
                tid = int(payload)
                if checked:
                    self._include_tag_ids.add(tid)
                    self._exclude_tag_ids.discard(tid)
                    self._apply_tag_item_visual_state(item, "include")
                else:
                    self._include_tag_ids.discard(tid)
                    self._exclude_tag_ids.discard(tid)
                    self._apply_tag_item_visual_state(item, "neutral")
            elif ntype == "untagged":
                self._untagged_only = checked
            elif ntype == "person":
                pid = int(payload)
                if checked:
                    self._person_ids.add(pid)
                else:
                    self._person_ids.discard(pid)
            elif ntype == "rating":
                r_val = int(payload)
                if checked:
                    self._ratings.add(r_val)
                else:
                    self._ratings.discard(r_val)
        finally:
            self._updating_tree = False

        self._update_summary_label()
        self.filter_changed.emit()

    def _apply_context_menu_style(self, menu: QMenu) -> None:
        is_dark = bool(getattr(self, "_is_dark", False) or getattr(self, "_dark_mode", False))
        menu.setStyleSheet(
            menu_stylesheet(
                is_dark=is_dark,
                theme_name=getattr(self, "_current_theme_mode", None),
            )
        )

    def _set_subtree_expanded(self, item: QTreeWidgetItem, expanded: bool) -> None:
        """Recursively expand or collapse ``item`` and its existing child items."""
        if item is None:
            return
        self.tree.setUpdatesEnabled(False)
        try:
            stack = [item]
            while stack:
                cur = stack.pop()
                if cur.childCount() > 0 or cur is item:
                    cur.setExpanded(expanded)
                for idx in range(cur.childCount()):
                    ch = cur.child(idx)
                    if ch is not None and ch.childCount() > 0:
                        stack.append(ch)
        finally:
            self.tree.setUpdatesEnabled(True)

    def _build_context_menu(self, item: QTreeWidgetItem) -> QMenu:
        """Constructs the QMenu corresponding to the given navigation item."""
        ntype = item.data(0, _NODE_TYPE_ROLE)
        payload = item.data(0, _NODE_PAYLOAD_ROLE)

        menu = QMenu(self)
        self._apply_context_menu_style(menu)

        # Expand / Collapse actions for root navigation sections
        if ntype in ("section_albums", "section_dates", "section_tags", "section_places"):
            act_exp_all = QAction("Expand all", menu)
            act_exp_all.setEnabled(item.childCount() > 0)
            act_exp_all.triggered.connect(lambda _c=False, it=item: self._set_subtree_expanded(it, True))
            menu.addAction(act_exp_all)

            act_col_all = QAction("Collapse all", menu)
            act_col_all.setEnabled(item.childCount() > 0)
            act_col_all.triggered.connect(lambda _c=False, it=item: self._set_subtree_expanded(it, False))
            menu.addAction(act_col_all)
        elif ntype in ("all_media", "section_folders", "section_people", "section_ratings", "section_cameras", "section_subjects"):
            is_exp = item.isExpanded()
            act_toggle_exp = QAction("Collapse" if is_exp else "Expand", menu)
            act_toggle_exp.setEnabled(item.childCount() > 0)
            act_toggle_exp.triggered.connect(lambda _c=False, it=item, cur=is_exp: it.setExpanded(not cur))
            menu.addAction(act_toggle_exp)

        if ntype == "section_tags":
            if not menu.isEmpty():
                menu.addSeparator()
            act_add_tag = QAction(make_wlpg_icon("tag", 16), "Add new tag", menu)
            act_add_tag.triggered.connect(
                lambda _c=False, it=item: self._create_new_tag_action(it, parent_tag_id=None)
            )
            menu.addAction(act_add_tag)

            act_manage = QAction(make_wlpg_icon("tag_hierarchy", 16), "Manage Tags...", menu)
            act_manage.triggered.connect(self.manage_tags_requested.emit)
            menu.addAction(act_manage)

            act_clean = QAction("Delete unused tags", menu)
            act_clean.triggered.connect(self._on_delete_unused_tags)
            menu.addAction(act_clean)
        elif ntype == "tag":
            tid = int(payload)
            tag_path = str(item.data(0, _OLD_PATH_ROLE) or item.data(0, _OLD_NAME_ROLE) or item.text(0).split(" (")[0]).strip()
            act_inc = QAction("Include tag", menu)
            act_exc = QAction("Exclude tag (NOT)", menu)
            act_clr = QAction("Clear tag filter", menu)
            act_inc.triggered.connect(lambda: self.set_tag_filter_state(tid, "include"))
            act_exc.triggered.connect(lambda: self.set_tag_filter_state(tid, "exclude"))
            act_clr.triggered.connect(lambda: self.set_tag_filter_state(tid, "neutral"))
            menu.addAction(act_inc)
            menu.addAction(act_exc)
            menu.addAction(act_clr)
            menu.addSeparator()

            act_add_subtag = QAction(make_wlpg_icon("tag", 16), "Add new tag", menu)
            act_add_subtag.triggered.connect(
                lambda _c=False, it=item, p_tid=tid: self._create_new_tag_action(it, parent_tag_id=p_tid)
            )
            menu.addAction(act_add_subtag)

            act_rename_tag = QAction(make_wlpg_icon("rename", 16), "Rename", menu)
            act_rename_tag.setShortcut("F2")
            act_rename_tag.triggered.connect(lambda _c=False, it=item: self._start_tag_inline_rename(it))
            menu.addAction(act_rename_tag)

            from src.ui.shortcuts_dialog import populate_quick_tag_shortcut_submenu

            populate_quick_tag_shortcut_submenu(menu, tag_path)
            act_manage = QAction(make_wlpg_icon("tag_hierarchy", 16), "Manage Tags...", menu)
            act_manage.triggered.connect(self.manage_tags_requested.emit)
            menu.addAction(act_manage)
            menu.addSeparator()

            act_del_this = QAction("Delete tag", menu)
            act_del_this.triggered.connect(lambda: self._on_delete_tag(tid, item.text(0)))
            menu.addAction(act_del_this)

            act_clean = QAction("Delete unused tags", menu)
            act_clean.triggered.connect(self._on_delete_unused_tags)
            menu.addAction(act_clean)
        elif ntype == "folder":
            folder_path = str(item.data(0, _OLD_PATH_ROLE) or item.toolTip(0) or "")
            folder_name = str(item.data(0, _OLD_NAME_ROLE) or item.text(0))
            fid = int(payload) if payload is not None else 0
            is_offline_folder = bool(item.data(0, Qt.ItemDataRole.UserRole + 42))

            if is_offline_folder:
                act_locate = QAction("Locate Folder…", menu)
                act_locate.triggered.connect(
                    lambda _c=False, folder_id=fid, fp=folder_path, fn=folder_name: self.folder_locate_requested.emit(folder_id, fp, fn)
                )
                menu.addAction(act_locate)
                menu.addSeparator()

            # 1. Expand / Collapse (matches WLPG folder context menu)
            is_expanded = item.isExpanded()
            act_expand = QAction("Collapse" if is_expanded else "Expand", menu)
            act_expand.setEnabled(item.childCount() > 0)
            act_expand.triggered.connect(lambda: item.setExpanded(not is_expanded))
            menu.addAction(act_expand)

            if folder_path:
                act_open_loc = QAction(make_wlpg_icon("open_file_location", 16), "Open folder location", menu)
                act_open_loc.triggered.connect(lambda _c=False, fp=folder_path: self._open_folder_location(fp))
                menu.addAction(act_open_loc)

            act_folder_opts = QAction("Folder Options...", menu)
            act_folder_opts.triggered.connect(lambda _c=False, folder_id=fid: self.folder_options_requested.emit(folder_id))
            menu.addAction(act_folder_opts)

            act_best_shots = QAction(make_wlpg_icon("favourite", 16), "Show Best Shots", menu)
            act_best_shots.triggered.connect(lambda _c=False, folder_id=fid: self.folder_best_shots_requested.emit(folder_id))
            menu.addAction(act_best_shots)

            menu.addSeparator()

            # 2. Cut, Copy & Paste
            act_cut = QAction("Cut", menu)
            act_cut.triggered.connect(lambda: self._clipboard_copy_folder(folder_path, is_cut=True))
            menu.addAction(act_cut)

            act_copy = QAction("Copy", menu)
            act_copy.triggered.connect(lambda: self._clipboard_copy_folder(folder_path, is_cut=False))
            menu.addAction(act_copy)

            act_paste = QAction("Paste", menu)
            act_paste.setShortcut("Ctrl+V")
            pasteable = bool(folder_path and self._get_pasteable_clipboard_paths(folder_path))
            act_paste.setEnabled(pasteable)
            act_paste.triggered.connect(
                lambda _c=False, folder_id=fid, fp=folder_path: self.folder_paste_requested.emit(
                    folder_id, fp
                )
            )
            menu.addAction(act_paste)

            menu.addSeparator()

            # 3. Delete & Rename
            act_delete = QAction("Delete", menu)
            act_delete.triggered.connect(lambda: self._delete_folder_action(item, fid, folder_path, folder_name))
            menu.addAction(act_delete)

            act_rename = QAction("Rename", menu)
            act_rename.triggered.connect(lambda: self._start_inline_rename(item))
            menu.addAction(act_rename)

            menu.addSeparator()

            # 4. Create new folder
            act_new_folder = QAction("Create new folder", menu)
            act_new_folder.triggered.connect(lambda: self._create_new_folder_action(item, folder_path))
            menu.addAction(act_new_folder)

            menu.addSeparator()

            act_rem = QAction("Remove from library", menu)
            act_rem.triggered.connect(
                lambda _c=False, fid_val=fid, fp=folder_path, fn=folder_name: self.folder_remove_requested.emit(
                    fid_val, fp, fn
                )
            )
            menu.addAction(act_rem)
        elif ntype in ("section_folders", "all_media"):
            if not menu.isEmpty():
                menu.addSeparator()
            act_add = QAction(make_wlpg_icon("folder_add", 16), "Add folder to gallery...", menu)
            act_add.triggered.connect(self.folder_add_requested.emit)
            menu.addAction(act_add)
            menu.addSeparator()
            act_save_smart = QAction(
                make_wlpg_icon("star_filled", 16),
                "Save Current Filter as Smart Album...",
                menu,
            )
            act_save_smart.triggered.connect(self.save_filter_as_smart_album_requested.emit)
            menu.addAction(act_save_smart)
        elif ntype in ("section_albums", "section_my_albums"):
            if not menu.isEmpty():
                menu.addSeparator()
            act_new_alb = QAction(make_wlpg_icon("pictures_library", 16), "New Album...", menu)
            act_new_alb.triggered.connect(self.new_album_requested.emit)
            menu.addAction(act_new_alb)
            if ntype == "section_albums":
                act_new_smart = QAction(
                    make_wlpg_icon("star_filled", 16), "New Smart Album...", menu
                )
                act_new_smart.triggered.connect(self.new_smart_album_requested.emit)
                menu.addAction(act_new_smart)
        elif ntype == "section_smart_albums":
            act_new_smart = QAction(
                make_wlpg_icon("star_filled", 16), "New Smart Album...", menu
            )
            act_new_smart.triggered.connect(self.new_smart_album_requested.emit)
            menu.addAction(act_new_smart)
            act_save_smart = QAction(
                "Save Current Filter as Smart Album...",
                menu,
            )
            act_save_smart.triggered.connect(self.save_filter_as_smart_album_requested.emit)
            menu.addAction(act_save_smart)

            menu.addSeparator()
            act_show_fav = QAction("Show Favourites", menu)
            act_show_fav.setCheckable(True)
            act_show_fav.setChecked(bool(getattr(self, "_show_smart_favourites", True)))
            act_show_fav.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(favourites=checked)
            )
            menu.addAction(act_show_fav)

            act_show_pick = QAction("Show Picked", menu)
            act_show_pick.setCheckable(True)
            act_show_pick.setChecked(bool(getattr(self, "_show_smart_picked", True)))
            act_show_pick.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(picked=checked)
            )
            menu.addAction(act_show_pick)

            act_show_rej = QAction("Show Rejected", menu)
            act_show_rej.setCheckable(True)
            act_show_rej.setChecked(bool(getattr(self, "_show_smart_rejected", True)))
            act_show_rej.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(rejected=checked)
            )
            menu.addAction(act_show_rej)

            act_show_unf = QAction("Show Unflagged", menu)
            act_show_unf.setCheckable(True)
            act_show_unf.setChecked(bool(getattr(self, "_show_smart_unflagged", True)))
            act_show_unf.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(unflagged=checked)
            )
            menu.addAction(act_show_unf)

            act_show_recent = QAction("Show Recently Added", menu)
            act_show_recent.setCheckable(True)
            act_show_recent.setChecked(bool(getattr(self, "_show_smart_recently_added", True)))
            act_show_recent.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(recently_added=checked)
            )
            menu.addAction(act_show_recent)

            act_show_li = QAction("Show Last Import", menu)
            act_show_li.setCheckable(True)
            act_show_li.setChecked(bool(getattr(self, "_show_smart_last_import", True)))
            act_show_li.toggled.connect(
                lambda checked: self.set_builtin_smart_albums_visibility(last_import=checked)
            )
            menu.addAction(act_show_li)

            from src.db.library_maintenance_ops import MAINTENANCE_KEYS as _M_KEYS
            from src.ui.smart_album_visibility import populate_maintenance_visibility_submenu as _pop_m_sub
            _pop_m_sub(
                menu,
                dict(getattr(self, "_show_smart_maint", {}) or {}),
                lambda k, checked: self.set_builtin_smart_albums_visibility(maintenance={k: checked}),
                lambda val: self.set_builtin_smart_albums_visibility(maintenance={k: val for k in _M_KEYS}),
                menu_style=menu.styleSheet(),
            )
        elif ntype == "favourites":
            empty = self._is_album_item_empty(item, ntype, payload)
            act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
            act_movie.setEnabled(not empty)
            act_movie.triggered.connect(
                lambda _c=False: self.album_create_movie_requested.emit("builtin_smart", "favourites")
            )
            menu.addAction(act_movie)
            act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
            act_web.setEnabled(not empty)
            act_web.triggered.connect(
                lambda _c=False: self.album_create_web_gallery_requested.emit("builtin_smart", "favourites")
            )
            menu.addAction(act_web)
            menu.addSeparator()
            act_hide = QAction("Hide Favourites", menu)
            act_hide.triggered.connect(lambda _c=False: self.set_builtin_smart_albums_visibility(favourites=False))
            menu.addAction(act_hide)
        elif ntype == "smart_flag":
            flag_map = {1: ("Picked", "picked"), -1: ("Rejected", "rejected"), 0: ("Unflagged", "unflagged")}
            if payload in flag_map:
                lbl, kw = flag_map[payload]
                if payload == 1:
                    empty = self._is_album_item_empty(item, ntype, payload)
                    act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
                    act_movie.setEnabled(not empty)
                    act_movie.triggered.connect(
                        lambda _c=False: self.album_create_movie_requested.emit("builtin_smart", "picked")
                    )
                    menu.addAction(act_movie)
                    act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
                    act_web.setEnabled(not empty)
                    act_web.triggered.connect(
                        lambda _c=False: self.album_create_web_gallery_requested.emit("builtin_smart", "picked")
                    )
                    menu.addAction(act_web)
                    menu.addSeparator()
                act_hide = QAction(f"Hide {lbl}", menu)
                act_hide.triggered.connect(lambda _c=False, k=kw: self.set_builtin_smart_albums_visibility(**{k: False}))
                menu.addAction(act_hide)
        elif ntype == "smart_recently_added":
            empty = self._is_album_item_empty(item, ntype, payload)
            act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
            act_movie.setEnabled(not empty)
            act_movie.triggered.connect(
                lambda _c=False: self.album_create_movie_requested.emit("builtin_smart", "recently_added")
            )
            menu.addAction(act_movie)
            act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
            act_web.setEnabled(not empty)
            act_web.triggered.connect(
                lambda _c=False: self.album_create_web_gallery_requested.emit("builtin_smart", "recently_added")
            )
            menu.addAction(act_web)
            menu.addSeparator()
            act_hide = QAction("Hide Recently Added", menu)
            act_hide.triggered.connect(lambda _c=False: self.set_builtin_smart_albums_visibility(recently_added=False))
            menu.addAction(act_hide)
        elif ntype == "smart_last_import":
            empty = self._is_album_item_empty(item, ntype, payload)
            act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
            act_movie.setEnabled(not empty)
            act_movie.triggered.connect(
                lambda _c=False: self.album_create_movie_requested.emit("builtin_smart", "last_import")
            )
            menu.addAction(act_movie)
            act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
            act_web.setEnabled(not empty)
            act_web.triggered.connect(
                lambda _c=False: self.album_create_web_gallery_requested.emit("builtin_smart", "last_import")
            )
            menu.addAction(act_web)
            menu.addSeparator()
            act_hide = QAction("Hide Last Import", menu)
            act_hide.triggered.connect(lambda _c=False: self.set_builtin_smart_albums_visibility(last_import=False))
            menu.addAction(act_hide)
        elif ntype == "smart_maintenance" and payload:
            mkey = str(payload)
            from src.db.library_maintenance_ops import get_maintenance_album_spec as _get_mspec
            mspec = _get_mspec(mkey)
            mlbl = mspec["name"] if mspec else mkey
            act_hide = QAction(f"Hide {mlbl}", menu)
            act_hide.triggered.connect(lambda _c=False, k=mkey: self.set_builtin_smart_albums_visibility(maintenance={k: False}))
            menu.addAction(act_hide)
        elif ntype == "smart_maint_group":
            from src.db.library_maintenance_ops import MAINTENANCE_KEYS as _M_KEYS
            act_hide = QAction("Hide Library Maintenance", menu)
            act_hide.triggered.connect(lambda _c=False: self.set_builtin_smart_albums_visibility(maintenance={k: False for k in _M_KEYS}))
            menu.addAction(act_hide)
        elif ntype in ("section_subjects", "subject_category", "subject_item"):
            from src.core.subject_catalog import load_subjects_grouped

            if ntype == "subject_item" and isinstance(payload, tuple):
                skey, slabel = str(payload[0]), str(payload[1])
                act_hide = QAction(f"Hide '{slabel}' from Subjects", menu)
                act_hide.triggered.connect(lambda _c=False, k=skey: self._hide_subject_item(k))
                menu.addAction(act_hide)
            if not menu.isEmpty():
                menu.addSeparator()
            act_grp = QAction("Group by category", menu)
            act_grp.setCheckable(True)
            act_grp.setChecked(load_subjects_grouped())
            act_grp.toggled.connect(self._toggle_subjects_grouped)
            menu.addAction(act_grp)
            act_cust_subj = QAction(make_wlpg_icon("subjects", 16), "Customize Subjects...", menu)
            act_cust_subj.triggered.connect(self.customize_subjects_requested.emit)
            menu.addAction(act_cust_subj)
        elif ntype in ("album", "smart_album") and isinstance(payload, tuple):
            sel_albums, sel_smart = self._selected_album_tuples(anchor_item=item)
            total_alb = len(sel_albums) + len(sel_smart)
            if total_alb > 1:
                if sel_albums and not sel_smart:
                    act_del = QAction(f"Delete {len(sel_albums)} Albums", menu)
                    act_del.triggered.connect(lambda _c=False, items=list(sel_albums): self.delete_albums_requested.emit(items))
                    menu.addAction(act_del)
                elif sel_smart and not sel_albums:
                    act_del = QAction(f"Delete {len(sel_smart)} Smart Albums", menu)
                    act_del.triggered.connect(lambda _c=False, items=list(sel_smart): self.delete_smart_albums_requested.emit(items))
                    menu.addAction(act_del)
                else:
                    act_del = QAction(f"Delete {total_alb} Selected Albums", menu)
                    act_del.triggered.connect(
                        lambda _c=False, albs=list(sel_albums), smts=list(sel_smart): (
                            self.delete_albums_requested.emit(albs),
                            self.delete_smart_albums_requested.emit(smts),
                        )
                    )
                    menu.addAction(act_del)
            elif ntype == "album":
                aid, aname = int(payload[0]), str(payload[1])
                empty = self._is_album_item_empty(item, ntype, payload)
                act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
                act_movie.setEnabled(not empty)
                act_movie.triggered.connect(
                    lambda _c=False, i=aid: self.album_create_movie_requested.emit("static", i)
                )
                menu.addAction(act_movie)
                act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
                act_web.setEnabled(not empty)
                act_web.triggered.connect(
                    lambda _c=False, i=aid: self.album_create_web_gallery_requested.emit("static", i)
                )
                menu.addAction(act_web)
                menu.addSeparator()
                act_ren = QAction(make_wlpg_icon("rename", 16), "Rename", menu)
                act_ren.setShortcut("F2")
                act_ren.triggered.connect(lambda _c=False, it=item: self._start_album_inline_rename(it))
                menu.addAction(act_ren)
                act_del = QAction("Delete Album", menu)
                act_del.triggered.connect(lambda _c=False, i=aid, n=aname: self.delete_album_requested.emit(i, n))
                menu.addAction(act_del)
            else:
                sid, sname = int(payload[0]), str(payload[1])
                empty = self._is_album_item_empty(item, ntype, payload)
                act_movie = QAction(make_wlpg_icon("slideshow", 16), "Create Photo Movie…", menu)
                act_movie.setEnabled(not empty)
                act_movie.triggered.connect(
                    lambda _c=False, i=sid: self.album_create_movie_requested.emit("smart", i)
                )
                menu.addAction(act_movie)
                act_web = QAction(make_wlpg_icon("export_html_story", 16), "Create Web Gallery…", menu)
                act_web.setEnabled(not empty)
                act_web.triggered.connect(
                    lambda _c=False, i=sid: self.album_create_web_gallery_requested.emit("smart", i)
                )
                menu.addAction(act_web)
                menu.addSeparator()
                act_edit = QAction("Edit Rules...", menu)
                act_edit.triggered.connect(lambda _c=False, i=sid: self.edit_smart_album_requested.emit(i))
                menu.addAction(act_edit)
                act_ren = QAction("Rename Smart Album...", menu)
                act_ren.triggered.connect(lambda _c=False, i=sid, n=sname: self.rename_smart_album_requested.emit(i, n))
                menu.addAction(act_ren)
                menu.addSeparator()
                act_del = QAction("Delete Smart Album", menu)
                act_del.triggered.connect(lambda _c=False, i=sid, n=sname: self.delete_smart_album_requested.emit(i, n))
                menu.addAction(act_del)

        if ntype in self._section_order:
            if not menu.isEmpty():
                menu.addSeparator()
            idx = self._section_order.index(ntype)
            act_up = QAction("Move Section Up", menu)
            act_up.setEnabled(idx > 0)
            act_up.triggered.connect(lambda _c=False, st=ntype: self.move_section(st, -1))
            menu.addAction(act_up)

            act_down = QAction("Move Section Down", menu)
            act_down.setEnabled(idx < len(self._section_order) - 1)
            act_down.triggered.connect(lambda _c=False, st=ntype: self.move_section(st, 1))
            menu.addAction(act_down)

            if self._section_order != list(self._default_section_order):
                act_reset = QAction("Reset Default Section Order", menu)
                act_reset.triggered.connect(self.reset_section_order)
                menu.addAction(act_reset)

        return menu

    def _is_album_item_empty(self, item: QTreeWidgetItem, ntype: str, payload: Any) -> bool:
        if ntype == "smart_album" and isinstance(payload, tuple) and payload:
            cached = getattr(self, "_smart_album_count_cache", {}).get(int(payload[0]))
            if cached is not None:
                return int(cached) == 0
        txt = str(item.text(0) or "").strip()
        if txt.endswith("(0)"):
            return True
        col1 = str(item.text(1) or "").strip()
        if col1 == "0":
            return True
        return False

    def _on_context_menu(self, pos) -> None:
        if time.monotonic() - getattr(self.tree, "_last_drag_end_time", 0.0) < 0.3:
            return
        item = self.tree.itemAt(pos)
        if item is None:
            item = self.tree.itemAt(QPoint(max(24, self.tree.viewport().width() // 2), pos.y()))
        if item is None:
            return
        sb = self.tree.verticalScrollBar()
        saved_scroll = sb.value() if sb is not None else 0
        self._context_menu_keep_scroll = True
        menu = self._build_context_menu(item)
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(pos))
        if (
            self._context_menu_keep_scroll
            and self._creating_tag_item is None
            and getattr(self, "_editing_folder_item", None) is None
            and sb is not None
        ):
            sb.setValue(saved_scroll)
            QTimer.singleShot(
                0,
                lambda v=saved_scroll: (
                    self.tree.verticalScrollBar().setValue(v)
                    if self.tree.verticalScrollBar() is not None
                    and self._creating_tag_item is None
                    and getattr(self, "_editing_folder_item", None) is None
                    else None
                ),
            )

    def _create_new_tag_action(self, parent_item: QTreeWidgetItem, parent_tag_id: int | None) -> None:
        """Insert a draft 'New tag' child node and open inline rename (matching Windows Explorer/WLPG)."""
        if not hasattr(self, "_repo") or self._repo is None:
            return
        self._context_menu_keep_scroll = False
        if self._creating_tag_item is not None:
            self._finalize_new_tag_edit(committed=False)

        child = QTreeWidgetItem()
        child.setText(0, "New tag")
        child.setIcon(0, make_wlpg_icon("tag", 16))
        child.setData(0, _NODE_TYPE_ROLE, "new_tag_draft")
        child.setData(0, _NODE_PAYLOAD_ROLE, parent_tag_id)

        self._creating_tag_item = child
        self._creating_tag_parent_id = parent_tag_id
        self._updating_tree = True
        try:
            parent_item.insertChild(0, child)
            parent_item.setExpanded(True)
            child.setFlags(child.flags() | Qt.ItemIsEditable)
            self.tree.setCurrentItem(child)
        finally:
            self._updating_tree = False
        self.tree.scrollToItem(child, QAbstractItemView.ScrollHint.EnsureVisible)
        self.tree.editItem(child, 0)

    def _on_tree_close_editor(
        self, _editor: QWidget, hint: QAbstractItemDelegate.EndEditHint
    ) -> None:
        committed = hint != QAbstractItemDelegate.EndEditHint.RevertModelCache
        if self._creating_tag_item is not None:
            self._finalize_new_tag_edit(committed=committed)
            return
        if self._renaming_item is not None:
            self._finalize_inline_entity_rename(committed=committed)
            return
        editing_folder = getattr(self, "_editing_folder_item", None)
        if editing_folder is not None:
            self._editing_folder_item = None
            old_name = str(
                getattr(self, "_editing_folder_old_name", "")
                or editing_folder.data(0, _OLD_NAME_ROLE)
                or editing_folder.text(0)
            )
            is_priv = bool(
                getattr(self, "_editing_folder_was_private", False)
                or editing_folder.toolTip(0).endswith(" (Private)")
            )
            self._editing_folder_was_private = False
            restore_text = (
                f"🔒 {old_name}" if is_priv and not old_name.startswith("🔒 ") else old_name
            )
            prev_updating = self._updating_tree
            self._updating_tree = True
            try:
                editing_folder.setFlags(editing_folder.flags() & ~Qt.ItemIsEditable)
                editing_folder.setText(0, restore_text)
            finally:
                self._updating_tree = prev_updating

    def _on_f2_rename_current_item(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        ntype = item.data(0, _NODE_TYPE_ROLE)
        if ntype == "folder":
            self._start_inline_rename(item)
        elif ntype == "tag":
            self._start_tag_inline_rename(item)
        elif ntype == "album":
            self._start_album_inline_rename(item)

    def _start_tag_inline_rename(self, item: QTreeWidgetItem) -> None:
        tid = item.data(0, _NODE_PAYLOAD_ROLE)
        if tid is None:
            return
        old_name = str(item.data(0, _OLD_NAME_ROLE) or item.text(0).rsplit(" (", 1)[0]).strip()
        self._begin_inline_entity_rename(item, "tag", int(tid), old_name)

    def _start_album_inline_rename(self, item: QTreeWidgetItem) -> None:
        payload = item.data(0, _NODE_PAYLOAD_ROLE)
        if not isinstance(payload, tuple):
            return
        old_name = str(item.data(0, _OLD_NAME_ROLE) or payload[1]).strip()
        self._begin_inline_entity_rename(item, "album", int(payload[0]), old_name)

    def _begin_inline_entity_rename(
        self, item: QTreeWidgetItem, kind: str, entity_id: int, old_name: str
    ) -> None:
        if not hasattr(self, "_repo") or self._repo is None:
            return
        if self._renaming_item is not None:
            self._finalize_inline_entity_rename(committed=False)
        self._context_menu_keep_scroll = False
        self._renaming_display_text = item.text(0)
        self._renaming_item = item
        self._renaming_kind = kind
        self._renaming_id = int(entity_id)
        self._renaming_old_name = old_name
        self._updating_tree = True
        try:
            item.setText(0, old_name)
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            self.tree.setCurrentItem(item)
        finally:
            self._updating_tree = False
        self.tree.editItem(item, 0)

    def _rename_tag_in_db(self, tag_id: int, new_name: str) -> None:
        assert self._repo is not None
        with self._repo.engine.write_lock:
            conn = self._repo.engine.catalog_conn()
            row = conn.execute(
                "SELECT id, parent_id, full_path FROM tags WHERE id = ?;", (int(tag_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Tag {tag_id} not found")
            parent_id = row["parent_id"]
            existing = self._repo.find_child_tag_by_name(parent_id, new_name)
            if existing is not None and int(existing["id"]) != int(tag_id):
                raise ValueError(f"A tag named '{new_name}' already exists here.")
            old_prefix = str(row["full_path"])
            if "/" in old_prefix:
                parent_prefix = old_prefix.rsplit("/", 1)[0]
                new_prefix = f"{parent_prefix}/{new_name}"
            else:
                new_prefix = new_name
            conn.execute(
                "UPDATE tags SET name = ?, full_path = ? WHERE id = ?;",
                (new_name, new_prefix, int(tag_id)),
            )
            descendants = conn.execute(
                "SELECT t.id, t.full_path FROM tags t JOIN tag_closure tc ON t.id = tc.descendant_id "
                "WHERE tc.ancestor_id = ? AND tc.depth > 0;",
                (int(tag_id),),
            ).fetchall()
            for d in descendants:
                suffix = str(d["full_path"])[len(old_prefix) :]
                conn.execute("UPDATE tags SET full_path = ? WHERE id = ?;", (f"{new_prefix}{suffix}", int(d["id"])))
            from src.db.connection import WRITABLE_MEDIA_ROW_SQL

            conn.execute(
                f"UPDATE media SET metadata_dirty = 1 WHERE id IN "
                f"(SELECT mt.media_id FROM media_tags mt JOIN tag_closure tc ON mt.tag_id = tc.descendant_id WHERE tc.ancestor_id = ?) "
                f"AND {WRITABLE_MEDIA_ROW_SQL};",
                (int(tag_id),),
            )
            conn.commit()

    def _finalize_inline_entity_rename(self, *, committed: bool) -> None:
        item = getattr(self, "_renaming_item", None)
        kind = getattr(self, "_renaming_kind", "")
        entity_id = getattr(self, "_renaming_id", 0)
        old_name = getattr(self, "_renaming_old_name", "")
        display_text = getattr(self, "_renaming_display_text", "")
        self._renaming_item = None
        self._renaming_kind = ""
        self._renaming_id = 0
        self._renaming_old_name = ""
        self._renaming_display_text = ""
        if item is None:
            return

        new_name = item.text(0).strip()
        self._updating_tree = True
        try:
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        finally:
            self._updating_tree = False

        def _restore() -> None:
            self._updating_tree = True
            try:
                item.setText(0, display_text)
            finally:
                self._updating_tree = False

        if not committed or not new_name or new_name == old_name or not hasattr(self, "_repo") or self._repo is None:
            _restore()
            return

        sb = self.tree.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0

        if kind == "tag":
            if "/" in new_name or "|" in new_name:
                _restore()
                QToolTip.showText(QCursor.pos(), "Tag names cannot contain '/' or '|'.", self.tree)
                return
            try:
                self._rename_tag_in_db(entity_id, new_name)
            except Exception as exc:
                _restore()
                QToolTip.showText(QCursor.pos(), f"Could not rename tag: {exc}", self.tree)
                return
            self.refresh_trees(self._repo, sections={"tags"})
            if sb is not None:
                sb.setValue(prev_scroll)
            self._refresh_window_right_dock_selection()
            self.tag_hierarchy_changed.emit()
        elif kind == "album":
            try:
                self._repo.rename_album(entity_id, new_name)
            except Exception as exc:
                _restore()
                QToolTip.showText(QCursor.pos(), f"Could not rename album: {exc}", self.tree)
                return
            if self._album_id == entity_id:
                self._album_name = new_name
            mw = self.window()
            if hasattr(mw, "_update_scope_bar_visibility") and self._album_id == entity_id:
                mw._update_scope_bar_visibility()
            if hasattr(mw, "_refresh_albums_ui"):
                mw._refresh_albums_ui()
            else:
                self.refresh_albums_only(self._repo)
            if sb is not None:
                sb.setValue(prev_scroll)

    def _resolve_dropped_media_ids(
        self, media_ids: list[int], file_paths: list[str]
    ) -> list[int]:
        resolved = [int(m) for m in media_ids if int(m) > 0]
        if resolved or not file_paths or not hasattr(self, "_repo") or self._repo is None:
            return resolved
        conn = self._repo.engine.catalog_conn()
        seen: set[int] = set()
        for fp in file_paths:
            norm = os.path.normpath(fp)
            parent_dir = os.path.dirname(norm)
            fname = os.path.basename(norm)
            row = conn.execute(
                "SELECT m.id FROM media m JOIN folders f ON f.id = m.folder_id "
                "WHERE LOWER(f.path) = LOWER(?) AND LOWER(m.filename) = LOWER(?) LIMIT 1;",
                (parent_dir, fname),
            ).fetchone()
            if row is not None and int(row["id"]) not in seen:
                seen.add(int(row["id"]))
                resolved.append(int(row["id"]))
        return resolved

    def _on_media_dropped_on_album(
        self, album_id: int, album_name: str, media_ids: list[int], file_paths: list[str]
    ) -> None:
        if not hasattr(self, "_repo") or self._repo is None:
            return
        mids = self._resolve_dropped_media_ids(media_ids, file_paths)
        if not mids:
            return
        sb = self.tree.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        mw = self.window()
        if hasattr(mw, "add_media_to_album"):
            mw.add_media_to_album(int(album_id), mids)
        else:
            self._repo.add_media_to_album(int(album_id), mids)
            self.refresh_albums_only(self._repo)
        if sb is not None:
            sb.setValue(prev_scroll)
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"✓ Added {len(mids)} item(s) to '{album_name}'", 3000)

    def _refresh_window_right_dock_selection(
        self, affected_media_ids: Sequence[int] | None = None
    ) -> None:
        """Re-bind the right Info pane & grid badge metadata immediately when tags change."""
        if not hasattr(self, "_repo") or self._repo is None:
            return
        mw = self.window()
        if affected_media_ids:
            cm = getattr(mw, "catalog_model", None)
            if cm is not None and hasattr(cm, "update_items_metadata"):
                cm.update_items_metadata(list(affected_media_ids), has_desc_tags=1)
        dock = getattr(mw, "right_tag_dock", None)
        if dock is None:
            return
        active_ids = [
            int(m)
            for m in (getattr(mw, "_selected_ids", None) or getattr(dock, "_selected_ids", None) or [])
        ]
        if not active_ids:
            return
        if affected_media_ids is not None:
            affected_set = {int(m) for m in affected_media_ids}
            if not affected_set.intersection(active_ids):
                return
        summary = self._repo.get_selection_summary(active_ids)
        dock.bind_selection(active_ids, summary)

    def _on_media_dropped_on_tag(
        self, tag_id: int, tag_name: str, media_ids: list[int], file_paths: list[str]
    ) -> None:
        if not hasattr(self, "_repo") or self._repo is None:
            return
        mids = self._resolve_dropped_media_ids(media_ids, file_paths)
        if not mids:
            return
        sb = self.tree.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        self._repo.assign_tag(mids, int(tag_id))
        self.refresh_trees(self._repo, sections={"tags"})
        if sb is not None:
            sb.setValue(prev_scroll)
        self._refresh_window_right_dock_selection(mids)
        self.tag_hierarchy_changed.emit()
        mw = self.window()
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"✓ Applied '{tag_name}' to {len(mids)} item(s)", 3000)

    def _finalize_new_tag_edit(self, *, committed: bool) -> None:
        item = getattr(self, "_creating_tag_item", None)
        parent_tid = getattr(self, "_creating_tag_parent_id", None)
        self._creating_tag_item = None
        self._creating_tag_parent_id = None
        if item is None:
            return

        new_name = item.text(0).strip().replace("|", " ").replace("/", " ").strip()
        p_item = item.parent()
        self._updating_tree = True
        try:
            if p_item is not None:
                p_item.removeChild(item)
        finally:
            self._updating_tree = False

        if not committed or not new_name or not hasattr(self, "_repo") or self._repo is None:
            return

        full_path = new_name
        if parent_tid is not None:
            conn = self._repo.engine.catalog_conn()
            prow = conn.execute("SELECT full_path FROM tags WHERE id = ?;", (int(parent_tid),)).fetchone()
            if prow is not None and prow["full_path"]:
                full_path = f"{prow['full_path']}/{new_name}"

        sb = self.tree.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        new_tid = self._repo.create_tag(full_path)
        self.refresh_trees(self._repo, sections={"tags"})

        if hasattr(self, "root_tags") and self.root_tags is not None:
            self.root_tags.setExpanded(True)
        if parent_tid is not None and int(parent_tid) in self._tag_items:
            anc: QTreeWidgetItem | None = self._tag_items[int(parent_tid)]
            while anc is not None:
                anc.setExpanded(True)
                anc = anc.parent()
        if sb is not None:
            sb.setValue(prev_scroll)
        if new_tid in self._tag_items:
            self.tree.scrollToItem(self._tag_items[new_tid], QAbstractItemView.ScrollHint.EnsureVisible)
        self.tag_hierarchy_changed.emit()

    def _on_private_btn_toggled(self, checked: bool) -> None:
        self.btn_private_mode.setText("🔓 Private: Shown" if checked else "🔒 Private: Locked")
        self.private_mode_toggled.emit(bool(checked))

    def set_private_mode_state(self, enabled: bool) -> None:
        """Synchronize the Private Mode toggle button without re-emitting signals."""
        if not hasattr(self, "btn_private_mode"):
            return
        self.btn_private_mode.blockSignals(True)
        self.btn_private_mode.setChecked(bool(enabled))
        self.btn_private_mode.setText("🔓 Private: Shown" if enabled else "🔒 Private: Locked")
        self.btn_private_mode.blockSignals(False)

    def _on_delete_unused_tags(self) -> None:
        if not hasattr(self, "_repo") or self._repo is None:
            return
        deleted = self._repo.delete_unused_tags()
        self.refresh_trees(self._repo, sections={"tags", "albums"})
        self.filter_changed.emit()
        QMessageBox.information(
            self,
            "Clean Up Tags",
            f"Removed {deleted} unused tag{'s' if deleted != 1 else ''}.\n\n"
            "This only removed tags with zero associated photos. If a photo with these tags is imported later, "
            "the tags will be automatically recreated.",
        )

    def _on_delete_tag(self, tag_id: int, tag_label: str) -> None:
        if not hasattr(self, "_repo") or self._repo is None:
            return
        clean_name = tag_label.split(" (")[0] if " (" in tag_label else tag_label
        reply = QMessageBox.question(
            self,
            "Delete Tag",
            f"Are you sure you want to delete the tag '{clean_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._repo.delete_tag(tag_id)
            self.refresh_trees(self._repo, sections={"tags", "albums"})
            self.filter_changed.emit()

    def _on_tag_dropped(self, source_tag_id: int, target_tag_id: int | None) -> None:
        """Handles moving or merging a dragged descriptive tag onto another tag or Descriptive tags root."""
        if not hasattr(self, "_repo") or self._repo is None:
            return
        if source_tag_id == target_tag_id:
            return

        conn = self._repo.engine.catalog_conn()
        source_row = conn.execute(
            "SELECT id, parent_id, name, full_path FROM tags WHERE id = ?;", (source_tag_id,)
        ).fetchone()
        if source_row is None:
            return

        current_parent_id = source_row["parent_id"]
        # If dropping onto the current parent, nothing needs to be done
        if (target_tag_id is None and current_parent_id is None) or (target_tag_id == current_parent_id):
            return

        source_name = str(source_row["name"])

        # Check if a sibling tag with the same name already exists under the target parent
        existing = self._repo.find_child_tag_by_name(target_tag_id, source_name)
        if existing is not None and int(existing["id"]) != source_tag_id:
            existing_tag_id = int(existing["id"])
            settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
            suppress = settings.value("suppress_tag_merge_warning", False, type=bool)

            if not suppress:
                from src.ui.dialogs import TagMergeConfirmDialog

                dlg = TagMergeConfirmDialog(self)
                if getattr(self, "_auto_tag_merge_decision", None) is not None:
                    res = QDialog.Accepted if self._auto_tag_merge_decision else QDialog.Rejected
                else:
                    res = dlg.exec()

                if res != QDialog.Accepted:
                    return

                if dlg.dont_show_again:
                    settings.setValue("suppress_tag_merge_warning", True)

            # Perform tag merge
            self._repo.merge_tags(source_tag_id, existing_tag_id)
        else:
            # Perform tag move
            self._repo.move_tag(source_tag_id, target_tag_id)

        # Refresh navigation tree and notify application
        self.refresh_trees(self._repo, sections={"tags"})
        self.tag_hierarchy_changed.emit()

        # Keep target tag (and ancestors) expanded so the moved/merged tag is visible
        if target_tag_id is not None and target_tag_id in self._tag_items:
            t_item = self._tag_items[target_tag_id]
            t_item.setExpanded(True)
            p = t_item.parent()
            while p is not None:
                p.setExpanded(True)
                p = p.parent()
        elif target_tag_id is None and hasattr(self, "root_tags"):
            self.root_tags.setExpanded(True)

    def _open_folder_location(self, folder_path: str) -> None:
        """Reveals the folder in Windows File Explorer."""
        if not folder_path:
            return
        norm = os.path.normpath(folder_path)
        if os.path.exists(norm):
            try:
                import subprocess
                subprocess.Popen(f'explorer.exe "{norm}"')
            except Exception as e:
                logger.warning("Could not open folder location in File Explorer: %s", e)

    def _start_inline_rename(self, item: QTreeWidgetItem) -> None:
        """Starts in-place inline renaming on the tree item, exactly like Windows File Explorer."""
        self._editing_folder_item = item
        self._editing_folder_was_private = bool(
            item.toolTip(0).endswith(" (Private)") or item.text(0).startswith("🔒 ")
        )
        raw_name = item.data(0, _OLD_NAME_ROLE) or item.text(0)
        raw_path = item.data(0, _OLD_PATH_ROLE) or item.toolTip(0)
        self._editing_folder_old_name = str(raw_name)
        self._editing_folder_old_path = str(raw_path)
        self._updating_tree = True
        try:
            if item.text(0) != self._editing_folder_old_name:
                item.setText(0, self._editing_folder_old_name)
            item.setFlags(item.flags() | Qt.ItemIsEditable)
        finally:
            self._updating_tree = False
        self.tree.setCurrentItem(item)
        self.tree.editItem(item, 0)

    def _create_new_folder_action(self, parent_item: QTreeWidgetItem, parent_path_str: str) -> None:
        """Creates a new folder on disk and enters inline rename mode in the tree."""
        parent_p = Path(parent_path_str)
        if not parent_p.is_dir():
            return

        candidate = "New folder"
        i = 2
        while (parent_p / candidate).exists():
            candidate = f"New folder ({i})"
            i += 1

        new_dir = parent_p / candidate
        try:
            new_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            QToolTip.showText(QCursor.pos(), f"Could not create folder: {exc}", self.tree)
            return

        child = QTreeWidgetItem(parent_item, [candidate])
        child.setData(0, _NODE_TYPE_ROLE, "folder")
        child.setData(0, _NODE_PAYLOAD_ROLE, None)
        child.setData(0, _OLD_NAME_ROLE, candidate)
        child.setData(0, _OLD_PATH_ROLE, str(new_dir))
        child.setToolTip(0, str(new_dir))
        child.setIcon(0, make_wlpg_icon("folder", 16))
        parent_item.setExpanded(True)
        self.tree.setCurrentItem(child)

        self._editing_folder_item = child
        self._editing_folder_old_name = candidate
        self._editing_folder_old_path = str(new_dir)
        self._updating_tree = True
        try:
            child.setFlags(child.flags() | Qt.ItemIsEditable)
        finally:
            self._updating_tree = False
        self.tree.editItem(child, 0)

        self.folder_created.emit(str(new_dir))

    def _delete_folder_action(
        self,
        item: QTreeWidgetItem,
        folder_id: int,
        folder_path: str,
        folder_name: str,
    ) -> None:
        """Confirms and moves the folder to the Windows Recycle Bin."""
        reply = QMessageBox.question(
            self,
            "Delete Folder",
            f"Are you sure you want to move '{folder_name}' and all its contents to the Recycle Bin?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        p = Path(folder_path)
        if p.exists():
            try:
                import send2trash
                send2trash.send2trash(str(p))
            except Exception:
                pass

        parent_item = item.parent()
        if parent_item:
            parent_item.removeChild(item)
        else:
            idx = self.tree.indexOfTopLevelItem(item)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)

        self.folder_deleted.emit(folder_id, folder_path)

    def _get_pasteable_clipboard_paths(self, target_folder_path: str = "") -> list[str]:
        """Returns valid local file/folder paths currently on the clipboard that can be pasted into target_folder_path."""
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        if mime is None or not mime.hasUrls():
            win = self.window()
            mime = getattr(win, "_clipboard_mime", None) if win is not None else None
        if mime is None or not mime.hasUrls():
            mime = getattr(self, "_clipboard_mime", None)
        if mime is None or not mime.hasUrls():
            return []

        norm_target = os.path.normcase(os.path.normpath(target_folder_path)) if target_folder_path else ""
        valid: list[str] = []
        for u in mime.urls():
            if not u.isLocalFile():
                continue
            p = u.toLocalFile()
            if not p or not os.path.exists(p):
                continue
            if os.path.isdir(p) and norm_target:
                norm_src = os.path.normcase(os.path.normpath(p))
                if norm_target == norm_src or norm_target.startswith(norm_src + os.sep):
                    continue
            valid.append(p)
        return valid

    def _clipboard_copy_folder(self, folder_path: str, is_cut: bool = False) -> None:
        """Copies or cuts a folder to the clipboard with Windows Explorer Preferred DropEffect."""
        if not folder_path:
            return
        from src.ui.folder_clipboard_ops import build_file_clipboard_mime

        self._clipboard_mime = build_file_clipboard_mime([folder_path], is_cut=is_cut)
        main_win = self.window()
        if main_win is not None:
            if hasattr(main_win, "_clipboard_mime"):
                main_win._clipboard_mime = build_file_clipboard_mime([folder_path], is_cut=is_cut)
            if hasattr(main_win, "grid_view") and main_win.grid_view is not None:
                main_win.grid_view.set_cut_media_ids(set())
        try:
            QGuiApplication.clipboard().setMimeData(build_file_clipboard_mime([folder_path], is_cut=is_cut))
        except Exception:
            pass
        if main_win is not None and hasattr(main_win, "show_status_message"):
            action_name = "Cut" if is_cut else "Copied"
            main_win.show_status_message(
                f"✓ {action_name} folder '{Path(folder_path).name}' to clipboard", 3500
            )

    def add_favourite(self, folder_path: str) -> None:
        if folder_path and folder_path not in self._favourite_paths:
            self._favourite_paths.append(folder_path)
            self._rebuild_favourites_menu()

    def _remove_folder_from_favourites(self, folder_path: str) -> None:
        if folder_path in self._favourite_paths:
            self._favourite_paths.remove(folder_path)
            self._rebuild_favourites_menu()

    def _rebuild_favourites_menu(self) -> None:
        if hasattr(self, "favourites_menu"):
            self.favourites_menu.clear()
            for p in self._favourite_paths:
                act = QAction(p, self.favourites_menu)
                act.setData(p)
                act.triggered.connect(
                    lambda _checked=False, path=p: self.favourite_path_selected.emit(path)
                )
                self.favourites_menu.addAction(act)

    # -------------------------------------------------------------------------
    # Programmatic Filter Control & Inspection API
    # -------------------------------------------------------------------------
    def select_folder(
        self, folder_id: int | None, include_subfolders: bool | None = None
    ) -> None:
        self._folder_id = folder_id
        self._folder_ids = [int(folder_id)] if folder_id is not None else []
        if folder_id is not None and folder_id in self._folder_items:
            self._folder_name = self._folder_items[folder_id].text(0)
            self._folder_names = [self._folder_name]
        else:
            self._folder_name = "All folders"
            self._folder_names = []
        if include_subfolders is not None:
            self._include_subfolders = bool(include_subfolders)
            self.chk_subfolders.blockSignals(True)
            self.chk_subfolders.setChecked(self._include_subfolders)
            self.chk_subfolders.blockSignals(False)
        self._sync_tree_selection()
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_folder_filter(self, *, emit_signal: bool = True) -> None:
        """Removes the folder filter, searching all folders while keeping all other filters intact."""
        self._folder_id = None
        self._folder_ids = []
        self._folder_name = "All folders"
        self._folder_names = []
        self._sync_tree_selection()
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def selected_folder_name(self) -> str | None:
        """Returns the name of the currently filtered folder(s), or None if searching all folders."""
        eff_ids = self._folder_ids or ([self._folder_id] if self._folder_id is not None else [])
        if len(eff_ids) > 1:
            if self._folder_names:
                return ", ".join(self._folder_names[:2]) + (
                    f" +{len(self._folder_names) - 2}" if len(self._folder_names) > 2 else ""
                )
            return f"{len(eff_ids)} folders"
        if self._folder_id is not None:
            return self._folder_name
        return None

    def select_place(
        self,
        country: str | None = None,
        state: str | None = None,
        city: str | None = None,
        *,
        clear_scope: bool = True,
    ) -> None:
        """Filters the gallery to a place from the Places hierarchy."""
        if clear_scope:
            self._clear_album_fields()
            self._folder_id = None
            self._folder_ids = []
            self._folder_name = "All folders"
            self._folder_names = []
        c_s = (country or "").strip()
        s_s = (state or "").strip()
        ci_s = (city or "").strip()
        self._location_country = c_s or None
        self._location_state = s_s or None
        self._location_city = ci_s or None
        self._locations = [(c_s, s_s, ci_s)] if (c_s or s_s or ci_s) else []
        self._camera_model = None
        self._camera_models = []
        self._active_subject_key = None
        self._active_subject_label = ""
        self._active_subject_keys = []
        self._active_subject_labels = []
        self._sync_tree_selection()
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_place_filter(self, *, emit_signal: bool = True) -> None:
        """Clears the active Places hierarchy filter."""
        if (
            self._location_country is None
            and self._location_state is None
            and self._location_city is None
            and not self._locations
        ):
            return
        self._location_country = None
        self._location_state = None
        self._location_city = None
        self._locations = []
        self._sync_tree_selection()
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def set_camera_filter(self, camera_name: str | None) -> None:
        """Toggles or sets a single camera model filter from the Find ribbon."""
        val = str(camera_name or "").strip() or None
        if val is None or (self._camera_model == val and self._camera_models == [val]):
            self.clear_camera_filter(emit_signal=True)
            return
        self._camera_model = val
        self._camera_models = [val]
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_camera_filter(self, *, emit_signal: bool = True) -> None:
        """Clears any active Cameras section filter."""
        if not self._camera_models and self._camera_model is None:
            return
        self._camera_models = []
        self._camera_model = None
        self._sync_tree_selection(scroll_to_selected=False)
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def select_date(
        self,
        year: int | None = None,
        month: int | None = None,
        day: int | None = None,
    ) -> None:
        self._date_year = year
        self._date_month = month
        self._date_day = day
        self._dates = [(int(year), month, day)] if year is not None else []
        self._sync_tree_selection()
        self._update_summary_label()
        self.filter_changed.emit()

    def set_tag_filter_state(
        self, tag_id: int, state: Literal["neutral", "include", "exclude"]
    ) -> None:
        self._updating_tree = True
        try:
            self._include_tag_ids.discard(tag_id)
            self._exclude_tag_ids.discard(tag_id)
            if state == "include":
                self._include_tag_ids.add(tag_id)
            elif state == "exclude":
                self._exclude_tag_ids.add(tag_id)

            item = self._tag_items.get(tag_id)
            if item is not None:
                self._apply_tag_item_visual_state(item, state)
            self._sync_tree_selection(scroll_to_selected=False)
        finally:
            self._updating_tree = False
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_tag_filters(self) -> None:
        self._updating_tree = True
        try:
            self._include_tag_ids.clear()
            self._exclude_tag_ids.clear()
            self._untagged_only = False
            if hasattr(self, "item_untagged"):
                self.item_untagged.setSelected(False)
            for t_item in self._tag_items.values():
                self._apply_tag_item_visual_state(t_item, "neutral")
        finally:
            self._updating_tree = False
        self._update_summary_label()
        self.filter_changed.emit()

    def set_tag_boolean_mode(self, mode: Literal["AND", "OR"]) -> None:
        self._tag_boolean_mode = mode
        if hasattr(self, "cmb_tag_boolean"):
            idx = 1 if mode == "OR" else 0
            self.cmb_tag_boolean.blockSignals(True)
            self.cmb_tag_boolean.setCurrentIndex(idx)
            self.cmb_tag_boolean.blockSignals(False)
        self._update_summary_label()
        self.filter_changed.emit()

    def set_person_boolean_mode(self, mode: Literal["AND", "OR"]) -> None:
        self._person_boolean_mode = mode
        self._update_summary_label()
        self.filter_changed.emit()

    def set_untagged_only(self, untagged: bool) -> None:
        self._untagged_only = bool(untagged)
        if hasattr(self, "item_untagged"):
            self._updating_tree = True
            self.item_untagged.setSelected(self._untagged_only)
            self._updating_tree = False
        self._update_summary_label()
        self.filter_changed.emit()

    def select_person(self, person_id: int | None, toggle: bool = False, *, emit_signal: bool = True) -> None:
        self._updating_tree = True
        try:
            if person_id is None:
                self._person_ids.clear()
            elif toggle:
                if person_id in self._person_ids:
                    self._person_ids.discard(person_id)
                else:
                    self._person_ids.add(person_id)
            else:
                self._person_ids = {person_id}

            for pid, p_item in self._person_items.items():
                p_item.setSelected(pid in self._person_ids)
        finally:
            self._updating_tree = False
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def unselect_person(self, person_id: int) -> None:
        """Removes a single person from active people filters."""
        if person_id in self._person_ids:
            self.select_person(person_id, toggle=True)

    def select_ratings(self, ratings: Sequence[int]) -> None:
        self._updating_tree = True
        try:
            self._ratings = {int(r) for r in ratings}
            for r_val, r_item in self._rating_items.items():
                r_item.setCheckState(
                    0, Qt.Checked if r_val in self._ratings else Qt.Unchecked
                )
        finally:
            self._updating_tree = False
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_rating_filters(self) -> None:
        """Clears all active star rating filters."""
        self.select_ratings(())

    def set_flagged_only(self, flagged_only: bool) -> None:
        self._flagged_only = bool(flagged_only)
        self._flag_filter = 1 if flagged_only else None
        self._update_summary_label()
        self.filter_changed.emit()

    def set_flag_filter(self, flag_filter: int | None) -> None:
        self._flag_filter = flag_filter
        self._flagged_only = (flag_filter == 1)
        self._update_summary_label()
        self.filter_changed.emit()

    def set_edited_only(self, edited_only: bool) -> None:
        self._edited_only = bool(edited_only)
        self._edited_filter = 1 if edited_only else None
        self._update_summary_label()
        self.filter_changed.emit()

    def set_edited_filter(self, edited_filter: int | None) -> None:
        self._edited_filter = edited_filter
        self._edited_only = (edited_filter == 1)
        self._update_summary_label()
        self.filter_changed.emit()

    def set_maintenance_filter(self, key: str | None) -> None:
        from src.db.library_maintenance_ops import normalize_maintenance_key
        self._maintenance_filter = normalize_maintenance_key(key)
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_maintenance_filter(self) -> None:
        if self._maintenance_filter is not None:
            self._maintenance_filter = None
            self._update_summary_label()
            self.filter_changed.emit()

    def set_media_type(self, media_type: str | None) -> None:
        self._media_type = media_type or "all"
        self._update_summary_label()
        self.filter_changed.emit()

    def set_orientation_filter(self, orientation: Literal["all", "landscape", "portrait"]) -> None:
        self._orientation_filter = orientation
        self._update_summary_label()
        self.filter_changed.emit()

    def set_iso_bucket(self, bucket: str | None) -> None:
        val = str(bucket or "").strip().lower() or None
        self._iso_bucket = None if self._iso_bucket == val else val
        self._update_summary_label()
        self.filter_changed.emit()

    def set_focal_bucket(self, bucket: str | None) -> None:
        val = str(bucket or "").strip().lower() or None
        self._focal_bucket = None if self._focal_bucket == val else val
        self._update_summary_label()
        self.filter_changed.emit()

    def set_aperture_bucket(self, bucket: str | None) -> None:
        val = str(bucket or "").strip().lower() or None
        self._aperture_bucket = None if self._aperture_bucket == val else val
        self._update_summary_label()
        self.filter_changed.emit()

    def set_lens_filter(self, lens_name: str | None, *, toggle: bool = True) -> None:
        val = str(lens_name or "").strip() or None
        if val is None:
            self._lens_filter = None
        elif toggle and self._lens_filter == val:
            self._lens_filter = None
        else:
            self._lens_filter = val
        self._update_summary_label()
        self.filter_changed.emit()

    def set_film_mode_filter(self, film_name: str | None, *, toggle: bool = True) -> None:
        val = str(film_name or "").strip() or None
        if val is None:
            self._film_mode_filter = None
        elif toggle and self._film_mode_filter == val:
            self._film_mode_filter = None
        else:
            self._film_mode_filter = val
        self._update_summary_label()
        self.filter_changed.emit()

    def clear_exif_filters(self) -> None:
        self._iso_bucket = None
        self._focal_bucket = None
        self._aperture_bucket = None
        self._lens_model = None
        self._lens_filter = None
        self._film_mode_filter = None
        self._update_summary_label()
        self.filter_changed.emit()

    def toggle_color_filter(self, color_id: str) -> None:
        cid = str(color_id or "").strip().lower()
        if not cid:
            return
        if self._color_ids == [cid]:
            self._color_ids = []
        else:
            self._color_ids = [cid]
        self._update_summary_label()
        self.filter_changed.emit()

    def remove_color_filter(self, color_id: str) -> None:
        cid = str(color_id or "").strip().lower()
        if cid in self._color_ids:
            self._color_ids.remove(cid)
            self._update_summary_label()
            self.filter_changed.emit()

    def clear_color_filters(self) -> None:
        if self._color_ids:
            self._color_ids.clear()
            self._update_summary_label()
            self.filter_changed.emit()

    def _reset_non_album_facets(self) -> None:
        self._dates_section_active = False
        self._folder_id = None
        self._folder_ids = []
        self._folder_name = "All folders"
        self._folder_names = []
        self._date_year = None
        self._date_month = None
        self._date_day = None
        self._dates = []
        self._location_country = None
        self._location_state = None
        self._location_city = None
        self._locations = []
        self._camera_model = None
        self._camera_models = []
        self._active_subject_key = None
        self._active_subject_label = ""
        self._active_subject_keys = []
        self._active_subject_labels = []
        self._include_tag_ids.clear()
        self._exclude_tag_ids.clear()
        self._tag_boolean_mode = "OR"
        self._untagged_only = False
        self._person_ids.clear()
        self._person_boolean_mode = "OR"
        self._ratings.clear()
        self._flagged_only = False
        self._flag_filter = None
        self._edited_only = False
        self._edited_filter = None
        self._maintenance_filter = None
        self._media_type = "all"
        self._orientation_filter = "all"
        self._iso_bucket = None
        self._focal_bucket = None
        self._aperture_bucket = None
        self._lens_model = None
        self._lens_filter = None
        self._film_mode_filter = None
        self._color_ids = []

    def clear_search_filter_facets(self, *, emit_signal: bool = True) -> None:
        """Clears search/facet filters while preserving the active folder, album, or smart album scope."""
        saved_folder_id = self._folder_id
        saved_folder_ids = list(self._folder_ids)
        saved_folder_name = self._folder_name
        saved_folder_names = list(self._folder_names)
        saved_dates_active = self._dates_section_active
        self._updating_tree = True
        try:
            self._reset_non_album_facets()
            self._folder_id = saved_folder_id
            self._folder_ids = saved_folder_ids
            self._folder_name = saved_folder_name
            self._folder_names = saved_folder_names
            self._dates_section_active = saved_dates_active
            self._sync_tree_selection(scroll_to_selected=False)
        finally:
            self._updating_tree = False
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def _clear_album_fields(self) -> bool:
        had = bool(
            self._album_id is not None
            or self._album_ids
            or self._smart_album_id is not None
            or self._smart_album_ids
            or self._smart_album_rules is not None
        )
        self._album_id = None
        self._album_ids = []
        self._album_name = ""
        self._album_names = []
        self._smart_album_id = None
        self._smart_album_ids = []
        self._smart_album_name = ""
        self._smart_album_names = []
        self._smart_album_rules = None
        return had

    def _selected_album_tuples(
        self, anchor_item: QTreeWidgetItem | None = None
    ) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
        selected = self.tree.selectedItems()
        if anchor_item is not None and anchor_item not in selected:
            items = [anchor_item]
        else:
            items = selected or ([anchor_item] if anchor_item is not None else [])
        albums: list[tuple[int, str]] = []
        smart_albums: list[tuple[int, str]] = []
        seen_a: set[int] = set()
        seen_s: set[int] = set()
        for it in items:
            ntype = it.data(0, _NODE_TYPE_ROLE)
            pl = it.data(0, _NODE_PAYLOAD_ROLE)
            if not isinstance(pl, tuple):
                continue
            if ntype == "album":
                aid = int(pl[0])
                if aid not in seen_a:
                    seen_a.add(aid)
                    albums.append((aid, str(pl[1])))
            elif ntype == "smart_album":
                sid = int(pl[0])
                if sid not in seen_s:
                    seen_s.add(sid)
                    smart_albums.append((sid, str(pl[1])))
        return albums, smart_albums

    def _on_tree_delete_requested(self) -> None:
        albums, smart_albums = self._selected_album_tuples()
        if len(albums) == 1 and not smart_albums:
            self.delete_album_requested.emit(albums[0][0], albums[0][1])
        elif albums:
            self.delete_albums_requested.emit(albums)
        if len(smart_albums) == 1 and not albums:
            self.delete_smart_album_requested.emit(smart_albums[0][0], smart_albums[0][1])
        elif smart_albums:
            self.delete_smart_albums_requested.emit(smart_albums)

    def _select_albums_scope(
        self,
        *,
        album_tuples: Sequence[tuple[int, str]] = (),
        smart_album_tuples: Sequence[tuple[int, str]] = (),
    ) -> None:
        """Select one or more Static Albums and/or Smart Albums (union scope)."""
        new_aids = [int(a[0]) for a in album_tuples]
        new_anames = [str(a[1]) for a in album_tuples]
        new_sids = [int(s[0]) for s in smart_album_tuples]
        new_snames = [str(s[1]) for s in smart_album_tuples]
        if (
            self._album_ids == new_aids
            and self._smart_album_ids == new_sids
            and self._album_id == (new_aids[0] if new_aids else None)
            and self._smart_album_id == (new_sids[0] if new_sids else None)
            and not self._folder_id
            and not self._include_tag_ids
            and not self._person_ids
        ):
            return
        self._updating_tree = True
        try:
            self._reset_non_album_facets()
            self._album_ids = new_aids
            self._album_names = new_anames
            self._album_id = new_aids[0] if new_aids else None
            self._album_name = ", ".join(new_anames) if len(new_anames) > 1 else (new_anames[0] if new_anames else "")
            self._smart_album_ids = new_sids
            self._smart_album_names = new_snames
            self._smart_album_id = new_sids[0] if new_sids else None
            self._smart_album_name = ", ".join(new_snames) if len(new_snames) > 1 else (new_snames[0] if new_snames else "")
            self._smart_album_rules = None
            self._sync_tree_selection()
        finally:
            self._updating_tree = False
        self._update_summary_label()
        self.filter_changed.emit()

    def _select_album_scope(self, album_id: int, album_name: str = "") -> None:
        """Select a Static Album as the active gallery scope."""
        self._select_albums_scope(album_tuples=[(int(album_id), str(album_name))])

    def _select_smart_album_scope(self, smart_album_id: int, smart_album_name: str = "") -> None:
        """Select a Smart Album as the active gallery scope."""
        self._select_albums_scope(smart_album_tuples=[(int(smart_album_id), str(smart_album_name))])

    def clear_all_filters(
        self,
        *,
        emit_signal: bool = True,
        select_all_default: bool = True,
    ) -> None:
        self._updating_tree = True
        try:
            self._clear_album_fields()
            self._reset_non_album_facets()

            self._sync_tree_selection(
                scroll_to_selected=select_all_default,
                select_all_default=select_all_default,
            )
        finally:
            self._updating_tree = False
        self._update_summary_label()
        if emit_signal:
            self.filter_changed.emit()

    def select_people_root(self) -> None:
        """Selects and scrolls to the People root node with signals blocked so no gallery query fires."""
        root = getattr(self, "root_people", None)
        if root is None:
            return
        prev_updating = self._updating_tree
        self._updating_tree = True
        prev_block = self.tree.blockSignals(True)
        try:
            for d_it in getattr(self, "_descendant_selected_items", []):
                try:
                    d_it.setData(0, _DESCENDANT_SELECTED_ROLE, False)
                except RuntimeError:
                    pass
            self._descendant_selected_items.clear()
            self.tree.clearSelection()
            root.setSelected(True)
            self.tree.setCurrentItem(root, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.tree.scrollToItem(root)
        finally:
            self.tree.blockSignals(prev_block)
            self._updating_tree = prev_updating

    def selected_scope_description(self) -> str:
        parts: list[str] = []
        if len(self._album_ids) > 1:
            parts.append(f"Albums: {len(self._album_ids)}")
        elif self._album_id is not None:
            parts.append(f"Album: {self._album_name or self._album_id}")
        if len(self._smart_album_ids) > 1:
            parts.append(f"Smart Albums: {len(self._smart_album_ids)}")
        elif self._smart_album_id is not None:
            parts.append(f"Smart Album: {self._smart_album_name or self._smart_album_id}")
        if len(self._folder_ids) > 1:
            parts.append(f"Folders: {len(self._folder_ids)}")
        elif self._folder_id is not None:
            parts.append(f"Folder: {self._folder_name}")
        if len(self._dates) > 1:
            parts.append(f"Dates: {len(self._dates)}")
        elif self._date_year is not None:
            if self._date_day is not None and self._date_month is not None:
                parts.append(f"Date: {self._date_day}/{self._date_month:02d}/{self._date_year}")
            elif self._date_month is not None:
                parts.append(f"Date: {self._date_month:02d}/{self._date_year}")
            else:
                parts.append(f"Year: {self._date_year}")
        if self._include_tag_ids:
            parts.append(f"Tags ({self._tag_boolean_mode}): {len(self._include_tag_ids)}")
        if self._exclude_tag_ids:
            parts.append(f"Excluded Tags: {len(self._exclude_tag_ids)}")
        if self._untagged_only:
            parts.append("Not tagged")
        if self._person_ids:
            parts.append(f"People: {len(self._person_ids)}")
        if len(self._locations) > 1:
            parts.append(f"Places: {len(self._locations)}")
        elif self._location_country or self._location_state or self._location_city:
            loc_parts = [p for p in (self._location_city, self._location_state, self._location_country) if p]
            parts.append(f"Place: {', '.join(loc_parts)}")
        if len(self._camera_models) > 1:
            parts.append(f"Cameras: {len(self._camera_models)}")
        elif self._camera_model:
            cam_disp = "No camera info" if self._camera_model == "__NO_CAMERA__" else self._camera_model
            parts.append(f"Camera: {cam_disp}")
        if len(self._active_subject_labels) > 1:
            parts.append(f"Subjects: {' + '.join(self._active_subject_labels)}")
        elif self._active_subject_key:
            parts.append(f"Subject: {self._active_subject_label or self._active_subject_key}")
        if self._ratings:
            parts.append(f"Ratings: {sorted(self._ratings, reverse=True)}")
        if self._flagged_only:
            parts.append("Flagged")
        if getattr(self, "_edited_filter", None) == 1 or self._edited_only:
            parts.append("Edited")
        elif getattr(self, "_edited_filter", None) == 0:
            parts.append("Not edited")
        if self._media_type == "image":
            parts.append("Photos")
        elif self._media_type == "video":
            parts.append("Video")
        elif self._media_type == "raw":
            parts.append("RAW")
        elif self._media_type == "motion":
            parts.append("Motion photos")
        elif self._media_type == "hdr":
            parts.append("HDR")
        elif self._media_type == "docs_screenshots":
            parts.append("Docs & Screenshots")
        elif self._media_type == "documents":
            parts.append("Documents & Receipts")
        elif self._media_type == "screenshots":
            parts.append("Screenshots")
        if getattr(self, "_orientation_filter", "all") == "landscape":
            parts.append("Landscape only")
        elif getattr(self, "_orientation_filter", "all") == "portrait":
            parts.append("Portrait only")
        if getattr(self, "_maintenance_filter", None):
            from src.db.library_maintenance_ops import get_maintenance_album_spec
            m_spec = get_maintenance_album_spec(self._maintenance_filter)
            m_name = m_spec["name"] if m_spec else str(self._maintenance_filter)
            parts.append(f"Library Maintenance: {m_name}")
        return " | ".join(parts) if parts else "All photos and videos"

    def _update_summary_label(self) -> None:
        if hasattr(self, "lbl_active_summary"):
            self.lbl_active_summary.setText(self.selected_scope_description())

    def current_filter_state(self) -> dict[str, Any]:
        return {
            "album_id": self._album_id,
            "album_ids": tuple(self._album_ids),
            "album_name": self._album_name,
            "smart_album_id": self._smart_album_id,
            "smart_album_ids": tuple(self._smart_album_ids),
            "smart_album_name": self._smart_album_name,
            "smart_album_rules": self._smart_album_rules,
            "folder_id": self._folder_id,
            "folder_ids": tuple(self._folder_ids),
            "include_subfolders": self._include_subfolders,
            "date_year": self._date_year,
            "date_month": self._date_month,
            "date_day": self._date_day,
            "dates": tuple(self._dates),
            "include_tag_ids": tuple(sorted(self._include_tag_ids)),
            "tag_boolean_mode": self._tag_boolean_mode,
            "exclude_tag_ids": tuple(sorted(self._exclude_tag_ids)),
            "untagged_only": self._untagged_only,
            "person_ids": tuple(sorted(self._person_ids)),
            "person_boolean_mode": self._person_boolean_mode,
            "ratings": tuple(sorted(self._ratings)),
            "flagged_only": self._flagged_only,
            "flag_filter": getattr(self, "_flag_filter", None),
            "edited_only": self._edited_only,
            "edited_filter": getattr(self, "_edited_filter", (1 if self._edited_only else None)),
            "maintenance_filter": getattr(self, "_maintenance_filter", None),
            "media_type": self._media_type,
            "orientation_filter": getattr(self, "_orientation_filter", "all"),
            "iso_bucket": getattr(self, "_iso_bucket", None),
            "focal_bucket": getattr(self, "_focal_bucket", None),
            "aperture_bucket": getattr(self, "_aperture_bucket", None),
            "lens_model": getattr(self, "_lens_model", None),
            "lens_filter": getattr(self, "_lens_filter", None),
            "film_mode_filter": getattr(self, "_film_mode_filter", None),
            "color_ids": tuple(getattr(self, "_color_ids", ()) or ()),
            "location_country": self._location_country,
            "location_state": self._location_state,
            "location_city": self._location_city,
            "locations": tuple(self._locations),
            "camera_model": self._camera_model,
            "camera_models": tuple(self._camera_models),
            "active_subject_key": self._active_subject_key,
            "active_subject_label": self._active_subject_label,
            "active_subject_keys": tuple(self._active_subject_keys),
            "active_subject_labels": tuple(self._active_subject_labels),
        }

    def restore_filter_state(self, state: dict[str, Any]) -> None:
        """Restores filter state from a dictionary (used for back/forward navigation history and startup restore)."""
        self._album_id = state.get("album_id")
        rest_aids = list(state.get("album_ids") or ())
        if not rest_aids and self._album_id is not None:
            rest_aids = [int(self._album_id)]
        self._album_ids = [int(x) for x in rest_aids]
        self._album_name = str(state.get("album_name") or "")
        self._album_names = []
        self._smart_album_id = state.get("smart_album_id")
        rest_sids = list(state.get("smart_album_ids") or ())
        if not rest_sids and self._smart_album_id is not None:
            rest_sids = [int(self._smart_album_id)]
        self._smart_album_ids = [int(x) for x in rest_sids]
        self._smart_album_name = str(state.get("smart_album_name") or "")
        self._smart_album_names = []
        self._smart_album_rules = state.get("smart_album_rules")
        self._folder_id = state.get("folder_id")
        rest_fids = list(state.get("folder_ids") or ())
        if not rest_fids and self._folder_id is not None:
            rest_fids = [int(self._folder_id)]
        self._folder_ids = [int(x) for x in rest_fids]
        self._include_subfolders = state.get("include_subfolders", True)
        self._date_year = state.get("date_year")
        self._date_month = state.get("date_month")
        self._date_day = state.get("date_day")
        rest_dates = list(state.get("dates") or ())
        if not rest_dates and self._date_year is not None:
            rest_dates = [(int(self._date_year), self._date_month, self._date_day)]
        self._dates = [tuple(d) for d in rest_dates]
        self._include_tag_ids = set(state.get("include_tag_ids", ()))
        self._tag_boolean_mode = state.get("tag_boolean_mode", "OR")
        self._exclude_tag_ids = set(state.get("exclude_tag_ids", ()))
        self._untagged_only = state.get("untagged_only", False)
        self._person_ids = set(state.get("person_ids", ()))
        self._person_boolean_mode = state.get("person_boolean_mode", "OR")
        self._ratings = set(state.get("ratings", ()))
        self._flag_filter = state.get("flag_filter", (1 if state.get("flagged_only", False) else None))
        self._flagged_only = bool(state.get("flagged_only", False)) or (self._flag_filter == 1)
        self._edited_filter = state.get("edited_filter", (1 if state.get("edited_only", False) else None))
        self._edited_only = (self._edited_filter == 1)
        self._maintenance_filter = state.get("maintenance_filter")
        self._media_type = state.get("media_type", "all")
        self._orientation_filter = state.get("orientation_filter", "all")
        self._iso_bucket = state.get("iso_bucket")
        self._focal_bucket = state.get("focal_bucket")
        self._aperture_bucket = state.get("aperture_bucket")
        self._lens_model = state.get("lens_model")
        self._lens_filter = state.get("lens_filter")
        self._film_mode_filter = state.get("film_mode_filter")
        self._color_ids = list(state.get("color_ids") or ())
        self._location_country = state.get("location_country")
        self._location_state = state.get("location_state")
        self._location_city = state.get("location_city")
        rest_locs = list(state.get("locations") or ())
        if not rest_locs and (self._location_country or self._location_state or self._location_city):
            rest_locs = [(self._location_country or "", self._location_state or "", self._location_city or "")]
        self._locations = [tuple(l) for l in rest_locs]
        self._camera_model = state.get("camera_model")
        rest_cams = list(state.get("camera_models") or ())
        if not rest_cams and self._camera_model:
            rest_cams = [self._camera_model]
        self._camera_models = [str(c) for c in rest_cams]
        self._active_subject_key = state.get("active_subject_key")
        self._active_subject_label = str(state.get("active_subject_label") or "")
        rest_skeys = list(state.get("active_subject_keys") or ())
        if not rest_skeys and self._active_subject_key:
            rest_skeys = [self._active_subject_key]
        self._active_subject_keys = [str(k) for k in rest_skeys]
        self._active_subject_labels = list(state.get("active_subject_labels") or (
            [self._active_subject_label] if self._active_subject_label else []
        ))

        self._updating_tree = True
        try:
            self._sync_tree_selection()

            # Update subfolders checkbox
            if hasattr(self, "chk_subfolders"):
                self.chk_subfolders.blockSignals(True)
                self.chk_subfolders.setChecked(self._include_subfolders)
                self.chk_subfolders.blockSignals(False)
        finally:
            self._updating_tree = False

        self._update_summary_label()

    def select_month(self, month: int) -> None:
        """Filters to photos taken in the specified month (1..12) or all dates (0)."""
        if month <= 0:
            self._date_month = None
        else:
            self._date_month = month
        self._update_summary_label()
        self.filter_changed.emit()

    def build_filter_spec(
        self,
        arrange_by: ArrangeMode = "date",
        reverse_sort: bool = False,
        search_text: str = "",
        bbox: tuple[float, float, float, float] | None = None,
        media_ids: tuple[int, ...] | None = None,
        group_by: str = "month",
        sort_by: str = "date",
        sort_reverse: bool = False,
        group_reverse: bool = False,
    ) -> FilterQuerySpec:
        """Constructs an immutable FilterQuerySpec ready for CatalogRepository.query_media_records."""
        return FilterQuerySpec(
            album_id=self._album_id,
            album_ids=tuple(self._album_ids),
            smart_album_id=self._smart_album_id,
            smart_album_ids=tuple(self._smart_album_ids),
            smart_album_rules=self._smart_album_rules,
            folder_id=self._folder_id,
            folder_ids=tuple(self._folder_ids),
            include_subfolders=self._include_subfolders,
            date_year=self._date_year,
            date_month=self._date_month,
            date_day=self._date_day,
            dates=tuple(self._dates),
            include_tag_ids=tuple(sorted(self._include_tag_ids)),
            tag_boolean_mode=self._tag_boolean_mode,
            exclude_tag_ids=tuple(sorted(self._exclude_tag_ids)),
            untagged_only=self._untagged_only,
            person_ids=tuple(sorted(self._person_ids)),
            person_boolean_mode=self._person_boolean_mode,
            ratings=tuple(sorted(self._ratings)),
            flagged_only=self._flagged_only,
            flag_filter=getattr(self, "_flag_filter", (1 if self._flagged_only else None)),
            edited_only=self._edited_only,
            edited_filter=getattr(self, "_edited_filter", (1 if self._edited_only else None)),
            maintenance_filter=getattr(self, "_maintenance_filter", None),
            media_type=self._media_type,
            orientation_filter=getattr(self, "_orientation_filter", "all"),
            search_text=search_text,
            bbox=bbox,
            media_ids=media_ids,
            location_country=self._location_country,
            location_state=self._location_state,
            location_city=self._location_city,
            locations=tuple(self._locations),
            camera_model=self._camera_model,
            camera_models=tuple(self._camera_models),
            iso_bucket=getattr(self, "_iso_bucket", None),
            focal_bucket=getattr(self, "_focal_bucket", None),
            aperture_bucket=getattr(self, "_aperture_bucket", None),
            lens_model=getattr(self, "_lens_model", None),
            lens_filter=getattr(self, "_lens_filter", None),
            film_mode_filter=getattr(self, "_film_mode_filter", None),
            color_ids=tuple(getattr(self, "_color_ids", ()) or ()),
            arrange_by=arrange_by,
            reverse_sort=reverse_sort,
            group_by=group_by,
            sort_by=sort_by,
            sort_reverse=sort_reverse,
            group_reverse=group_reverse,
        )

    def closeEvent(self, event: Any) -> None:
        if hasattr(self, "_expand_save_timer") and self._expand_save_timer.isActive():
            self._expand_save_timer.stop()
            self._persist_expanded_folders()
        super().closeEvent(event)
