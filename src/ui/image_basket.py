"""Lazy-loaded Image Basket tray widget, floating pull-tab, and session controller.

Zero imports from ``src.ui.main_window`` and never imported during cold boot.
Reuses ``BottomFilmstripDock``'s virtualized filmstrip model, delegate, and
background thumbnail worker to hold a temporary cross-folder shortlist.
"""
from __future__ import annotations

from collections import OrderedDict
import os
from pathlib import Path
import threading
from typing import Any, Sequence

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QMenu,
    QPushButton,
    QStyle,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from src.ui.bottom_filmstrip_dock import (
    _FILMSTRIP_ID_ROLE,
    _FilmstripItemDelegate,
    _FilmstripListModel,
    _FilmstripThumbWorker,
)
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import (
    draw_chevron,
    get_theme_tokens,
    make_chevron_icon,
    menu_stylesheet,
)

_GRID_MEDIA_IDS_MIME = "application/x-photogallery64-media-ids"


class _BasketItemDelegate(_FilmstripItemDelegate):
    """Filmstrip thumbnail delegate with a subtle circular ``×`` remove badge on hover."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ITEM_H = 68
        self.ITEM_W = 92
        self._hover_row: int = -1

    def set_hover_row(self, row: int) -> None:
        self._hover_row = int(row)

    @staticmethod
    def hover_remove_rect(option_rect: QRect) -> QRect:
        """Return the top-left hit-test rectangle for the hover remove badge."""
        outer = option_rect.adjusted(2, 3, -2, -3)
        thumb_rect = outer.adjusted(2, 2, -2, -2)
        return QRect(thumb_rect.left() + 4, thumb_rect.top() + 4, 16, 16)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver) or (
            index.row() == self._hover_row
        )
        if not is_hover:
            return
        mid = index.data(_FILMSTRIP_ID_ROLE)
        if mid is None:
            return
        br = self.hover_remove_rect(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 255, 255, 200), 1.0))
        painter.setBrush(QColor(15, 23, 42, 215))
        painter.drawEllipse(br)
        painter.setPen(
            QPen(QColor("#F8FAFC"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        m = 5
        painter.drawLine(br.left() + m, br.top() + m, br.right() - m, br.bottom() - m)
        painter.drawLine(br.right() - m, br.top() + m, br.left() + m, br.bottom() - m)
        painter.restore()


class _ChevronPushButton(QPushButton):
    """Push button rendering natural left-to-right text with a crisp vector chevron on the right."""

    def __init__(
        self,
        text: str,
        parent: QWidget | None = None,
        *,
        direction: str = "up",
        chevron_size: float = 7.0,
    ) -> None:
        super().__init__(text, parent)
        self.setAutoDefault(False)
        self.setDefault(False)
        self._chevron_direction = direction
        self._chevron_size = float(chevron_size)
        self._chevron_color = "#475569"
        self._chevron_disabled_color = "#94A3B8"

    def set_chevron_colors(self, color: str, disabled_color: str | None = None) -> None:
        self._chevron_color = str(color)
        self._chevron_disabled_color = str(disabled_color if disabled_color is not None else color)
        self.update()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        col = self._chevron_color if self.isEnabled() else self._chevron_disabled_color
        p = QPainter(self)
        try:
            draw_chevron(
                p,
                QRectF(float(self.width() - 17), 0.0, 10.0, float(self.height())),
                direction=self._chevron_direction,
                color=col,
                size=self._chevron_size,
                stroke=1.5,
            )
        finally:
            p.end()


class _BasketListView(QListView):
    """Horizontal virtualized strip supporting drag-in, hover ``×``, and middle-click remove."""

    remove_media_requested = Signal(int)
    media_ids_dropped = Signal(list)
    file_paths_dropped = Signal(list)

    def __init__(
        self,
        model: _FilmstripListModel,
        delegate: _BasketItemDelegate,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._delegate = delegate
        self._hint_color: QColor = QColor("#475569")
        self.setObjectName("ImageBasketListView")
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(64)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setModel(model)
        self.setItemDelegate(delegate)

    def set_hint_color(self, color_hex: str) -> None:
        self._hint_color = QColor(color_hex)
        self.viewport().update()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        row_count = self._model.rowCount()
        if row_count > 0:
            last_rect = self.visualRect(self._model.index(row_count - 1, 0))
            if last_rect.isValid():
                content_right = last_rect.right() + 1
            else:
                content_right = row_count * int(self._delegate.ITEM_W)
        else:
            content_right = 12
        vp_rect = self.viewport().rect()
        left_x = max(16, content_right + 18)
        avail_w = vp_rect.width() - left_x - 16
        if avail_w >= 260:
            hint = "Drag photos here or press Shift+B · Double-click to view"
            p = QPainter(self.viewport())
            try:
                f = QFont("Segoe UI")
                f.setPointSizeF(8.5)
                p.setFont(f)
                c = QColor(self._hint_color)
                c.setAlpha(135)
                p.setPen(c)
                elided = p.fontMetrics().elidedText(hint, Qt.TextElideMode.ElideRight, avail_w)
                p.drawText(
                    QRect(left_x, 0, avail_w, vp_rect.height()),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    elided,
                )
            finally:
                p.end()

    def wheelEvent(self, event: Any) -> None:
        sb = self.horizontalScrollBar()
        if sb is not None:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                sb.setValue(sb.value() - int(delta * 0.6))
                event.accept()
                return
        super().wheelEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        new_row = idx.row() if idx.isValid() else -1
        if new_row != self._delegate._hover_row:
            old_row = self._delegate._hover_row
            self._delegate.set_hover_row(new_row)
            if old_row >= 0:
                self.update(self._model.index(old_row, 0))
            if new_row >= 0:
                self.update(idx)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self._delegate._hover_row >= 0:
            old_row = self._delegate._hover_row
            self._delegate.set_hover_row(-1)
            self.update(self._model.index(old_row, 0))
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if idx.isValid():
            mid = self._model.media_id_at_row(idx.row())
            if mid is not None:
                if event.button() == Qt.MouseButton.MiddleButton:
                    self.remove_media_requested.emit(mid)
                    event.accept()
                    return
                if event.button() == Qt.MouseButton.LeftButton:
                    rect = self.visualRect(idx)
                    if _BasketItemDelegate.hover_remove_rect(rect).contains(pos):
                        self.remove_media_requested.emit(mid)
                        event.accept()
                        return
        super().mousePressEvent(event)

    def _can_accept_drag(self, mime: Any) -> bool:
        if mime is None:
            return False
        if mime.hasFormat(_GRID_MEDIA_IDS_MIME):
            return True
        return bool(mime.hasUrls())

    def dragEnterEvent(self, event: Any) -> None:
        if self._can_accept_drag(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:
        if self._can_accept_drag(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:
        mime = event.mimeData()
        if mime is None:
            event.ignore()
            return
        ids: list[int] = []
        if mime.hasFormat(_GRID_MEDIA_IDS_MIME):
            raw = bytes(mime.data(_GRID_MEDIA_IDS_MIME)).decode("ascii", errors="ignore")
            for part in raw.split(","):
                part = part.strip()
                if part.isdigit():
                    ids.append(int(part))
        if ids:
            self.media_ids_dropped.emit(ids)
            event.acceptProposedAction()
            return
        if mime.hasUrls():
            paths = [
                u.toLocalFile()
                for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile()
            ]
            if paths:
                self.file_paths_dropped.emit(paths)
                event.acceptProposedAction()
                return
        event.ignore()


class ImageBasketWidget(QWidget):
    """Compact horizontal Image Basket tray hosted on ``BottomFilmstripDock`` Page 2."""

    item_activated = Signal(int)
    item_remove_requested = Signal(int)
    clear_requested = Signal()
    collapse_requested = Signal()
    compare_requested = Signal()
    create_requested = Signal(str)          # "collage" | "panorama" | "photo_fuse" | "slideshow"
    export_dialog_requested = Signal()
    export_zip_requested = Signal()
    export_preset_requested = Signal(object)
    save_album_requested = Signal()
    batch_rename_requested = Signal()
    media_ids_dropped = Signal(list)
    file_paths_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ImageBasketWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._theme_name: str = "wlpg_aero"
        self._pixmap_cache: dict[int, QPixmap] | None = None
        self._thumb_repo: Any = None
        self._thumb_gen: int = 0
        self._active_thumb_workers: dict[int, tuple[_FilmstripThumbWorker, threading.Event]] = {}
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_backfill_timer = QTimer(self)
        self._thumb_backfill_timer.setSingleShot(True)
        self._thumb_backfill_timer.setInterval(40)
        self._thumb_backfill_timer.timeout.connect(self._schedule_visible_thumb_backfill)
        self._suppress_menu_exec: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 3, 6, 3)
        outer.setSpacing(2)

        # Compact header + actions bar (left-aligned workflow group, right-anchored dismiss controls)
        self.header_bar = QWidget(self)
        self.header_bar.setObjectName("ImageBasketHeader")
        h_lay = QHBoxLayout(self.header_bar)
        h_lay.setContentsMargins(4, 0, 2, 0)
        h_lay.setSpacing(6)

        self.lbl_title = QLabel("Basket (0)", self.header_bar)
        self.lbl_title.setObjectName("ImageBasketTitle")
        self.lbl_title.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        h_lay.addWidget(self.lbl_title)

        self.header_divider = QFrame(self.header_bar)
        self.header_divider.setObjectName("BasketHeaderDivider")
        self.header_divider.setFixedSize(1, 14)
        h_lay.addWidget(self.header_divider)

        self.btn_compare = QPushButton("Compare", self.header_bar)
        self.btn_compare.setObjectName("BasketActionBtn")
        self.btn_compare.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compare.setToolTip("Open Compare Light Table with Basket photos")
        self.btn_compare.clicked.connect(self.compare_requested.emit)
        h_lay.addWidget(self.btn_compare)

        self.btn_create = _ChevronPushButton("Create", self.header_bar, direction="up")
        self.btn_create.setObjectName("BasketMenuBtn")
        self.btn_create.setProperty("menuOpen", False)
        self.btn_create.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_create.setToolTip("Create a Collage, Panorama, Photo Fuse, Photo Movie, Web Gallery, or Slide show from Basket photos")
        self.btn_create.clicked.connect(self._show_create_menu)
        h_lay.addWidget(self.btn_create)

        self.btn_export = _ChevronPushButton("Export", self.header_bar, direction="up")
        self.btn_export.setObjectName("BasketMenuBtn")
        self.btn_export.setProperty("menuOpen", False)
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.setToolTip("Export Basket photos using dialog or a 1-click preset")
        self.btn_export.clicked.connect(self._show_export_menu)
        h_lay.addWidget(self.btn_export)

        self.btn_save_album = QPushButton("Save as Album…", self.header_bar)
        self.btn_save_album.setObjectName("BasketActionBtn")
        self.btn_save_album.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_album.setToolTip("Save Basket photos as a new Album")
        self.btn_save_album.clicked.connect(self.save_album_requested.emit)
        h_lay.addWidget(self.btn_save_album)

        self.btn_batch_rename = QPushButton("Batch Rename…", self.header_bar)
        self.btn_batch_rename.setObjectName("BasketActionBtn")
        self.btn_batch_rename.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch_rename.setToolTip("Batch rename Basket photos")
        self.btn_batch_rename.clicked.connect(self.batch_rename_requested.emit)
        h_lay.addWidget(self.btn_batch_rename)

        h_lay.addStretch(1)

        self.btn_clear = QPushButton("Clear", self.header_bar)
        self.btn_clear.setObjectName("BasketSubtleBtn")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setToolTip("Remove all photos from the Basket")
        self.btn_clear.clicked.connect(self.clear_requested.emit)
        h_lay.addWidget(self.btn_clear)

        self.btn_collapse = QPushButton("", self.header_bar)
        self.btn_collapse.setObjectName("BasketIconBtn")
        self.btn_collapse.setFixedSize(24, 22)
        self.btn_collapse.setIconSize(QSize(12, 12))
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.setToolTip("Hide Basket (keeps items)")
        self.btn_collapse.clicked.connect(self.collapse_requested.emit)
        h_lay.addWidget(self.btn_collapse)

        for b in (
            self.btn_compare,
            self.btn_create,
            self.btn_export,
            self.btn_save_album,
            self.btn_batch_rename,
            self.btn_clear,
            self.btn_collapse,
        ):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setAutoDefault(False)
            b.setDefault(False)

        outer.addWidget(self.header_bar)

        # Horizontal virtualized thumbnail strip
        self.basket_model = _FilmstripListModel(self)
        self.basket_delegate = _BasketItemDelegate(self)
        self.basket_view = _BasketListView(self.basket_model, self.basket_delegate, self)
        self.basket_view.remove_media_requested.connect(self.item_remove_requested.emit)
        self.basket_view.media_ids_dropped.connect(self.media_ids_dropped.emit)
        self.basket_view.file_paths_dropped.connect(self.file_paths_dropped.emit)
        self.basket_view.doubleClicked.connect(self._on_item_double_clicked)
        self.basket_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.basket_view.customContextMenuRequested.connect(self._show_tile_context_menu)
        if self.basket_view.horizontalScrollBar() is not None:
            self.basket_view.horizontalScrollBar().valueChanged.connect(
                lambda _v: self._request_visible_thumb_backfill()
            )
        outer.addWidget(self.basket_view, 1)

        self._update_controls_state(0)
        self.apply_theme_mode(self._theme_name)

    def bind_sources(
        self,
        pixmap_cache: dict[int, QPixmap] | None = None,
        thumb_repo: Any = None,
    ) -> None:
        self._pixmap_cache = pixmap_cache
        self._thumb_repo = thumb_repo
        self.basket_delegate.set_sources(pixmap_cache, thumb_repo)

    def set_records(self, records: list[Any]) -> None:
        self.basket_model.set_records(records)
        cnt = self.basket_model.rowCount()
        self.lbl_title.setText(f"Basket ({cnt})")
        self._update_controls_state(cnt)
        self._request_visible_thumb_backfill()

    def _update_controls_state(self, count: int) -> None:
        has_items = count >= 1
        self.btn_compare.setEnabled(has_items)
        self.btn_create.setEnabled(has_items)
        self.btn_export.setEnabled(has_items)
        self.btn_save_album.setEnabled(has_items)
        self.btn_batch_rename.setEnabled(has_items)
        self.btn_clear.setEnabled(has_items)

    def _on_item_double_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        mid = self.basket_model.media_id_at_row(index.row())
        if mid is not None:
            self.item_activated.emit(mid)

    def _build_styled_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))
        return menu

    def _set_menu_open(self, btn: QPushButton, is_open: bool) -> None:
        btn.setProperty("menuOpen", bool(is_open))
        st = btn.style()
        if st is not None:
            st.unpolish(btn)
            st.polish(btn)
        btn.update()

    def _compute_popup_pos_above(self, btn: QWidget, menu: QMenu) -> QPoint:
        sz = menu.sizeHint()
        menu_w = max(1, sz.width())
        menu_h = max(1, sz.height())
        pos = btn.mapToGlobal(QPoint(0, -menu_h - 4))
        screen = btn.screen() or QApplication.primaryScreen()
        x = pos.x()
        y = pos.y()
        if screen is not None:
            avail = screen.availableGeometry()
            max_x = max(avail.left(), avail.right() - menu_w + 1)
            x = max(avail.left(), min(x, max_x))
            if y < avail.top():
                y = btn.mapToGlobal(QPoint(0, btn.height() + 4)).y()
                max_y = max(avail.top(), avail.bottom() - menu_h + 1)
                y = max(avail.top(), min(y, max_y))
        return QPoint(x, y)

    def _exec_menu_above_button(self, btn: QPushButton, menu: QMenu) -> None:
        if self._suppress_menu_exec:
            return
        self._set_menu_open(btn, True)
        menu.aboutToHide.connect(lambda _b=btn: self._set_menu_open(_b, False))
        try:
            menu.exec(self._compute_popup_pos_above(btn, menu))
        finally:
            self._set_menu_open(btn, False)

    def _show_create_menu(self) -> QMenu:
        menu = self._build_styled_menu()
        menu.addAction(make_wlpg_icon("collage", 16), "Collage").triggered.connect(
            lambda: self.create_requested.emit("collage")
        )
        menu.addAction(make_wlpg_icon("panorama", 16), "Panorama").triggered.connect(
            lambda: self.create_requested.emit("panorama")
        )
        menu.addAction(make_wlpg_icon("photo_fuse", 16), "Photo Fuse").triggered.connect(
            lambda: self.create_requested.emit("photo_fuse")
        )
        menu.addAction(make_wlpg_icon("slideshow", 16), "Photo Movie").triggered.connect(
            lambda: self.create_requested.emit("photo_movie")
        )
        menu.addAction(make_wlpg_icon("export_html_story", 16), "Web Gallery").triggered.connect(
            lambda: self.create_requested.emit("web_gallery")
        )
        menu.addAction(make_wlpg_icon("slideshow", 16), "Slide show").triggered.connect(
            lambda: self.create_requested.emit("slideshow")
        )
        self._exec_menu_above_button(self.btn_create, menu)
        return menu

    def _show_export_menu(self) -> QMenu:
        from src.ui.export_dialog import populate_export_menu

        menu = self._build_styled_menu()
        populate_export_menu(
            menu,
            on_open_dialog=self.export_dialog_requested.emit,
            on_run_preset=lambda preset: self.export_preset_requested.emit(preset),
            on_export_zip=self.export_zip_requested.emit,
        )
        self._exec_menu_above_button(self.btn_export, menu)
        return menu

    def _show_tile_context_menu(self, pos: QPoint) -> QMenu | None:
        idx = self.basket_view.indexAt(pos)
        mid = self.basket_model.media_id_at_row(idx.row()) if idx.isValid() else None
        menu = self._build_styled_menu()
        if mid is not None:
            act_open = menu.addAction(make_wlpg_icon("viewer", 16), "Open in Viewer")
            act_open.triggered.connect(lambda _c=False, m=mid: self.item_activated.emit(m))
            act_rem = menu.addAction("Remove from Basket")
            act_rem.triggered.connect(lambda _c=False, m=mid: self.item_remove_requested.emit(m))
            menu.addSeparator()
        act_clear = menu.addAction("Clear Basket")
        act_clear.setEnabled(self.basket_model.rowCount() > 0)
        act_clear.triggered.connect(self.clear_requested.emit)
        if not self._suppress_menu_exec:
            menu.exec(self.basket_view.mapToGlobal(pos))
        return menu

    def _cancel_thumb_backfill(self) -> None:
        self._thumb_backfill_timer.stop()
        for _w, flag in list(self._active_thumb_workers.values()):
            flag.set()

    def _request_visible_thumb_backfill(self) -> None:
        if self.isVisible() and self.basket_model.rowCount() > 0:
            self._thumb_backfill_timer.start()

    def _schedule_visible_thumb_backfill(self) -> None:
        if not self.isVisible():
            return
        if self._thumb_repo is None or not hasattr(self._thumb_repo, "engine"):
            return
        total = self.basket_model.rowCount()
        if total <= 0:
            return
        item_w = max(1, int(self.basket_delegate.ITEM_W))
        vp_w = max(item_w, self.basket_view.viewport().width())
        sb = self.basket_view.horizontalScrollBar()
        scroll_x = sb.value() if sb is not None else 0
        first_row = max(0, (scroll_x // item_w) - 4)
        last_row = min(total - 1, ((scroll_x + vp_w) // item_w) + 4)

        cand_ids: list[int] = []
        for r in range(first_row, last_row + 1):
            mid = self.basket_model.media_id_at_row(r)
            if mid is None:
                continue
            if self._pixmap_cache is not None and mid in self._pixmap_cache:
                continue
            if mid in self.basket_delegate._local_thumbs:
                continue
            cand_ids.append(mid)
        if not cand_ids:
            return

        cached_blobs = (
            self._thumb_repo.get_webp_blobs_batch(cand_ids)
            if hasattr(self._thumb_repo, "get_webp_blobs_batch")
            else {}
        )
        missing_ids: list[int] = []
        repainted = False
        for mid in cand_ids:
            blob = cached_blobs.get(mid)
            if blob:
                if self.basket_delegate.put_decoded_blob(mid, blob):
                    repainted = True
            else:
                missing_ids.append(mid)
        if repainted:
            self.basket_view.viewport().update()
        if not missing_ids:
            return

        self._cancel_thumb_backfill()
        self._thumb_gen += 1
        gen = self._thumb_gen
        cancel_flag = threading.Event()
        worker = _FilmstripThumbWorker(self._thumb_repo.engine, gen, missing_ids, cancel_flag)
        worker.signals.thumb_ready.connect(
            self._on_thumb_ready, Qt.ConnectionType.QueuedConnection
        )
        worker.signals.finished.connect(
            self._on_thumb_finished, Qt.ConnectionType.QueuedConnection
        )
        self._active_thumb_workers[gen] = (worker, cancel_flag)
        self._thumb_pool.start(worker)

    @Slot(int, int, bytes)
    def _on_thumb_ready(self, generation: int, media_id: int, webp_bytes: bytes) -> None:
        if generation != self._thumb_gen:
            return
        if self.basket_delegate.put_decoded_blob(media_id, webp_bytes):
            row = self.basket_model.row_for_media_id(media_id)
            if row is not None:
                self.basket_view.update(self.basket_model.index(row, 0))

    @Slot(int)
    def _on_thumb_finished(self, generation: int) -> None:
        self._active_thumb_workers.pop(int(generation), None)

    def showEvent(self, event: QEvent) -> None:
        super().showEvent(event)
        self._request_visible_thumb_backfill()

    def hideEvent(self, event: QEvent) -> None:
        self._cancel_thumb_backfill()
        super().hideEvent(event)

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name or "wlpg_aero"
        tok = get_theme_tokens(self._theme_name)
        self.basket_delegate.set_theme_name(self._theme_name)
        self.btn_collapse.setIcon(
            make_chevron_icon(direction="down", color=tok.text_secondary, size=12)
        )
        self.btn_collapse.setIconSize(QSize(12, 12))
        self.btn_create.set_chevron_colors(tok.text_secondary, tok.text_secondary)
        self.btn_export.set_chevron_colors(tok.text_secondary, tok.text_secondary)
        self.basket_view.set_hint_color(tok.text_secondary)
        self.setStyleSheet(
            f"""
            QWidget#ImageBasketWidget {{
                background-color: {tok.bg_surface};
                border: none;
            }}
            QWidget#ImageBasketHeader {{
                background: transparent;
                border: none;
            }}
            QFrame#BasketHeaderDivider {{
                background-color: {tok.border_subtle};
                border: none;
            }}
            QLabel#ImageBasketTitle {{
                color: {tok.text_primary};
                background: transparent;
            }}
            QPushButton#BasketActionBtn {{
                background: transparent;
                color: {tok.text_primary};
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 2px 8px;
                font-size: 8.5pt;
                font-weight: 500;
            }}
            QPushButton#BasketMenuBtn {{
                background: transparent;
                color: {tok.text_primary};
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 2px 22px 2px 8px;
                font-size: 8.5pt;
                font-weight: 500;
            }}
            QPushButton#BasketActionBtn:hover,
            QPushButton#BasketMenuBtn:hover {{
                background-color: {tok.bg_hover};
                border: 1px solid transparent;
            }}
            QPushButton#BasketActionBtn:pressed,
            QPushButton#BasketMenuBtn:pressed,
            QPushButton#BasketActionBtn[menuOpen="true"],
            QPushButton#BasketMenuBtn[menuOpen="true"] {{
                background-color: {tok.selection_bg};
                color: {tok.selection_text};
                border: 1px solid {tok.accent};
            }}
            QPushButton#BasketActionBtn:disabled,
            QPushButton#BasketMenuBtn:disabled {{
                background: transparent;
                color: {tok.text_secondary};
                border: 1px solid transparent;
            }}
            QPushButton#BasketSubtleBtn {{
                background: transparent;
                color: {tok.text_secondary};
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 2px 7px;
                font-size: 8.5pt;
            }}
            QPushButton#BasketSubtleBtn:hover {{
                background-color: {tok.bg_hover};
                color: {tok.text_primary};
                border: 1px solid transparent;
            }}
            QPushButton#BasketSubtleBtn:pressed {{
                background-color: {tok.selection_bg};
                color: {tok.selection_text};
                border: 1px solid {tok.accent};
            }}
            QPushButton#BasketSubtleBtn:disabled {{
                background: transparent;
                color: {tok.text_secondary};
                border: 1px solid transparent;
            }}
            QPushButton#BasketIconBtn {{
                background: transparent;
                color: {tok.text_secondary};
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 0px;
                margin: 0px;
                min-width: 0px;
                min-height: 0px;
            }}
            QPushButton#BasketIconBtn:hover {{
                background-color: {tok.bg_hover};
                color: {tok.text_primary};
                border: 1px solid transparent;
            }}
            QPushButton#BasketIconBtn:pressed {{
                background-color: {tok.selection_bg};
                border: 1px solid {tok.accent};
            }}
            QListView#ImageBasketListView {{
                background-color: {tok.bg_surface};
                border: none;
            }}
            QListView#ImageBasketListView::viewport {{
                background-color: {tok.bg_surface};
                border: none;
            }}
            """
        )
        self.basket_view.viewport().update()


class ImageBasketController(QObject):
    """Session controller managing ordered deduplicated Basket IDs, pull-tab, and actions."""

    def __init__(self, mw: Any) -> None:
        super().__init__(mw)
        self._mw = mw
        self._media_ids: list[int] = []
        self._id_set: set[int] = set()
        self._collapsed: bool = False
        self._theme_name: str = str(getattr(mw, "current_theme", "wlpg_aero") or "wlpg_aero")

        self.widget = ImageBasketWidget()
        self.widget.bind_sources(
            getattr(mw, "pixmap_cache", None),
            getattr(mw, "thumb_repo", None),
        )
        self.widget.apply_theme_mode(self._theme_name)

        # Mount lazily onto BottomFilmstripDock Page 2
        bottom_dock = getattr(mw, "bottom_dock", None)
        if bottom_dock is not None and hasattr(bottom_dock, "set_basket_widget"):
            bottom_dock.set_basket_widget(self.widget)

        # Floating bottom-left pull-tab matching btn_filmstrip_toggle grammar
        vp = mw.grid_view.viewport() if getattr(mw, "grid_view", None) is not None else mw
        self.pull_tab = _ChevronPushButton("Basket (0)", vp, direction="up")
        self.pull_tab.setObjectName("ImageBasketPullTab")
        self.pull_tab.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pull_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pull_tab.setToolTip("Show Image Basket (Shift+B toggles selected photos)")
        self.pull_tab.setFixedHeight(24)
        self.pull_tab.clicked.connect(lambda: self.set_collapsed(False))
        self.pull_tab.hide()
        self._style_pull_tab()

        # Wire widget signals
        self.widget.item_activated.connect(self._on_item_activated)
        self.widget.item_remove_requested.connect(lambda mid: self.remove_media_ids([mid]))
        self.widget.clear_requested.connect(self.clear)
        self.widget.collapse_requested.connect(lambda: self.set_collapsed(True))
        self.widget.compare_requested.connect(self._on_compare_requested)
        self.widget.create_requested.connect(self._on_create_requested)
        self.widget.export_dialog_requested.connect(self._on_export_dialog_requested)
        self.widget.export_zip_requested.connect(self._on_export_zip_requested)
        self.widget.export_preset_requested.connect(self._on_export_preset_requested)
        self.widget.save_album_requested.connect(self._on_save_album_requested)
        self.widget.batch_rename_requested.connect(self._on_batch_rename_requested)
        self.widget.media_ids_dropped.connect(self.add_media_ids)
        self.widget.file_paths_dropped.connect(self._on_file_paths_dropped)

    def media_ids(self) -> list[int]:
        return list(self._media_ids)

    def contains(self, media_id: int) -> bool:
        return int(media_id) in self._id_set

    def is_collapsed(self) -> bool:
        return self._collapsed

    def add_media_ids(self, media_ids: Sequence[int]) -> int:
        added = 0
        for raw_id in media_ids:
            try:
                mid = int(raw_id)
            except (TypeError, ValueError):
                continue
            if mid not in self._id_set:
                self._media_ids.append(mid)
                self._id_set.add(mid)
                added += 1
        if added > 0:
            self._sync_all()
        return added

    def remove_media_ids(self, media_ids: Sequence[int]) -> int:
        rem = {int(m) for m in media_ids if m is not None}
        if not rem or not (self._id_set & rem):
            return 0
        before = len(self._media_ids)
        self._media_ids = [m for m in self._media_ids if m not in rem]
        self._id_set = set(self._media_ids)
        removed = before - len(self._media_ids)
        if not self._media_ids:
            self._collapsed = False
        self._sync_all()
        return removed

    def toggle_media_ids(self, media_ids: Sequence[int]) -> bool:
        """If all targeted IDs are in the Basket, remove them; otherwise add missing ones."""
        clean = list(dict.fromkeys(int(m) for m in media_ids if m is not None))
        if not clean:
            return False
        if all(m in self._id_set for m in clean):
            self.remove_media_ids(clean)
            return False
        self.add_media_ids(clean)
        return True

    def clear(self) -> None:
        if not self._media_ids:
            self.sync_visibility_for_current_view()
            return
        self._media_ids.clear()
        self._id_set.clear()
        self._collapsed = False
        self._sync_all()

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        self.sync_visibility_for_current_view()

    def prune_missing_or_private(self) -> int:
        """Drop any Basket IDs that are missing/deleted or in locked private folders."""
        if not self._media_ids:
            return 0
        repo = getattr(self._mw, "catalog_repo", None)
        if repo is None:
            return 0
        allowed: set[int] = set()
        engine = getattr(repo, "engine", None)
        if engine is not None and hasattr(engine, "catalog_conn"):
            try:
                conn = engine.catalog_conn()
                inc_priv = bool(getattr(repo, "include_private", False))
                priv_sql = "" if inc_priv else " AND COALESCE(f.is_private, 0) = 0"
                ids = list(self._media_ids)
                for i in range(0, len(ids), 500):
                    chunk = ids[i : i + 500]
                    ph = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"""
                        SELECT m.id
                        FROM media m
                        JOIN folders f ON f.id = m.folder_id
                        WHERE m.id IN ({ph})
                          AND COALESCE(m.is_missing, 0) = 0
                          {priv_sql};
                        """,
                        chunk,
                    ).fetchall()
                    for r in rows:
                        allowed.add(int(r[0]))
            except Exception:
                return 0
        elif hasattr(repo, "get_filmstrip_records_by_ids"):
            try:
                records = repo.get_filmstrip_records_by_ids(self._media_ids)
                allowed = {int(r.id) for r in records if getattr(r, "id", None) is not None}
            except Exception:
                return 0
        else:
            return 0
        stale = [m for m in self._media_ids if m not in allowed]
        if not stale:
            return 0
        return self.remove_media_ids(stale)

    def _fetch_records(self) -> list[Any]:
        if not self._media_ids:
            return []
        by_id: dict[int, Any] = {}
        model = getattr(self._mw, "catalog_model", None)
        if model is not None:
            for rec in getattr(model, "_records", []) or []:
                rid = getattr(rec, "id", None)
                if rid is not None and not getattr(rec, "is_group_header", False):
                    by_id[int(rid)] = rec
        missing = [m for m in self._media_ids if m not in by_id]
        if missing:
            repo = getattr(self._mw, "catalog_repo", None)
            if repo is not None and hasattr(repo, "get_filmstrip_records_by_ids"):
                try:
                    for rec in repo.get_filmstrip_records_by_ids(missing):
                        by_id[int(rec.id)] = rec
                except Exception:
                    pass
        return [by_id[m] for m in self._media_ids if m in by_id]

    def _sync_all(self) -> None:
        grid = getattr(self._mw, "grid_view", None)
        if grid is not None and hasattr(grid, "set_basket_media_ids"):
            grid.set_basket_media_ids(set(self._id_set))
        records = self._fetch_records()
        self.widget.set_records(records)
        self.pull_tab.setText(f"Basket ({len(self._media_ids)})")
        self.pull_tab.adjustSize()
        self.sync_visibility_for_current_view()

    def _is_in_gallery_grid(self) -> bool:
        mw = self._mw
        if getattr(mw, "_active_create_workspace", None) is not None:
            return False
        stack = getattr(mw, "central_stack", None)
        grid = getattr(mw, "grid_view", None)
        return stack is not None and grid is not None and stack.currentWidget() is grid

    def reposition_pull_tab(self) -> None:
        grid = getattr(self._mw, "grid_view", None)
        if grid is None:
            return
        vp = grid.viewport()
        self.pull_tab.adjustSize()
        w = max(92, self.pull_tab.sizeHint().width() + 6)
        h = 24
        self.pull_tab.setFixedSize(w, h)
        x = 12
        y = max(4, vp.height() - h)
        self.pull_tab.move(x, y)
        if self.pull_tab.isVisible():
            self.pull_tab.raise_()

    def sync_visibility_for_current_view(self) -> None:
        mw = self._mw
        bottom_dock = getattr(mw, "bottom_dock", None)
        in_grid = self._is_in_gallery_grid()
        has_items = len(self._media_ids) > 0

        if not has_items:
            self.pull_tab.hide()
            if bottom_dock is not None and bottom_dock.stack.currentIndex() == 2:
                bottom_dock.hide()
            return

        if not in_grid:
            self.pull_tab.hide()
            # Yield bottom_dock cleanly to Single Image View / Create Studio / other views
            if bottom_dock is not None and bottom_dock.stack.currentIndex() == 2:
                bottom_dock.hide()
            return

        # In Gallery Grid with items
        if self._collapsed:
            if bottom_dock is not None and bottom_dock.stack.currentIndex() == 2:
                bottom_dock.hide()
            self.pull_tab.setText(f"Basket ({len(self._media_ids)})")
            self.reposition_pull_tab()
            self.pull_tab.show()
            self.pull_tab.raise_()
        else:
            self.pull_tab.hide()
            if bottom_dock is not None:
                bottom_dock.set_basket_widget(self.widget)
                bottom_dock.set_basket_mode(112)
                bottom_dock.setVisible(True)

    def _style_pull_tab(self) -> None:
        tok = get_theme_tokens(self._theme_name)
        self.pull_tab.set_chevron_colors(tok.text_secondary, tok.text_secondary)
        self.pull_tab.setStyleSheet(
            f"""
            QPushButton#ImageBasketPullTab {{
                background-color: {tok.bg_elevated};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-bottom: none;
                border-top-left-radius: 7px;
                border-top-right-radius: 7px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
                padding: 2px 22px 2px 10px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 600;
            }}
            QPushButton#ImageBasketPullTab:hover {{
                background-color: {tok.bg_hover};
                border-color: {tok.accent};
            }}
            """
        )

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name or "wlpg_aero"
        self.widget.apply_theme_mode(self._theme_name)
        self._style_pull_tab()

    # ------------------------------------------------------------------
    # Action handlers routed to MainWindow without mutating grid selection
    # ------------------------------------------------------------------
    def _on_item_activated(self, media_id: int) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "open_single_viewer"):
            self._mw.open_single_viewer(int(media_id), nav_media_ids=ids)

    def _on_compare_requested(self) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "open_compare_view"):
            self._mw.open_compare_view(ids)

    def _on_create_requested(self, kind: str) -> None:
        ids = self.media_ids()
        if not ids:
            return
        if kind == "collage":
            self._mw.open_collage_dialog(media_ids=ids)
        elif kind == "panorama":
            self._mw.open_panorama_dialog(media_ids=ids)
        elif kind == "photo_fuse":
            self._mw.open_photo_fuse_dialog(media_ids=ids)
        elif kind == "photo_movie":
            self._mw.open_photo_movie_dialog(media_ids=ids)
        elif kind == "web_gallery":
            from src.ui.secondary_view_factory import open_web_gallery_workspace

            open_web_gallery_workspace(self._mw, media_ids=ids)
        elif kind == "slideshow":
            records = self._fetch_records()
            if not records:
                return
            from src.ui.slideshow_view import FullscreenSlideshowDialog

            theme = getattr(getattr(self._mw, "ribbon", None), "current_slideshow_theme", "static")
            dlg = FullscreenSlideshowDialog(
                records=records,
                start_index=0,
                catalog_repo=getattr(self._mw, "catalog_repo", None),
                theme=theme,
                parent=self._mw,
            )
            dlg.exec()

    def _on_export_dialog_requested(self) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "open_resize_dialog"):
            self._mw.open_resize_dialog(media_ids=ids)

    def _on_export_zip_requested(self) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "open_resize_dialog"):
            self._mw.open_resize_dialog(media_ids=ids, zip_output=True)

    def _on_export_preset_requested(self, preset: Any) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "run_export_preset"):
            self._mw.run_export_preset(preset, media_ids=ids)

    def _on_save_album_requested(self) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "create_album_from_media"):
            self._mw.create_album_from_media(ids)

    def _on_batch_rename_requested(self) -> None:
        ids = self.media_ids()
        if ids and hasattr(self._mw, "rename_selection"):
            self._mw.rename_selection(media_ids=ids)

    def _on_file_paths_dropped(self, paths: list[str]) -> None:
        if not paths:
            return
        repo = getattr(self._mw, "catalog_repo", None)
        if repo is None:
            return
        norm_targets = {os.path.normcase(os.path.normpath(p)) for p in paths}
        found: list[int] = []
        model = getattr(self._mw, "catalog_model", None)
        if model is not None:
            for rec in getattr(model, "_records", []) or []:
                fp = str(getattr(rec, "file_path", "") or "")
                if fp and os.path.normcase(os.path.normpath(fp)) in norm_targets:
                    rid = getattr(rec, "id", None)
                    if rid is not None:
                        found.append(int(rid))
        if found:
            self.add_media_ids(found)
