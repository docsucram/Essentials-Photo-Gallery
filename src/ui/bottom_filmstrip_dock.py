"""Reusable Bottom Dock hosting either Single Image View Filmstrip or active Create Workspace Tray."""
from __future__ import annotations

from collections import OrderedDict
import os
from pathlib import Path
import threading
from typing import Any, Sequence

from PySide6.QtCore import (
    QAbstractListModel,
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QMenu,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import get_theme_tokens, menu_stylesheet

_FILMSTRIP_ID_ROLE = Qt.ItemDataRole.UserRole + 101
_FILMSTRIP_IS_VIDEO_ROLE = Qt.ItemDataRole.UserRole + 102
_FILMSTRIP_NAME_ROLE = Qt.ItemDataRole.UserRole + 103
_FILMSTRIP_PATH_ROLE = Qt.ItemDataRole.UserRole + 104
_FILMSTRIP_FAV_ROLE = Qt.ItemDataRole.UserRole + 105
_FILMSTRIP_FLAG_ROLE = Qt.ItemDataRole.UserRole + 106
_FILMSTRIP_RATING_ROLE = Qt.ItemDataRole.UserRole + 107


class _FilmstripListModel(QAbstractListModel):
    """Lightweight horizontal model filtering out group headers from CatalogListModel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[Any] = []
        self._id_to_row: dict[int, int] = {}

    def set_records(self, records: list[Any]) -> None:
        self.beginResetModel()
        self._items = [
            rec
            for rec in records
            if not getattr(rec, "is_group_header", False) and getattr(rec, "id", None) is not None
        ]
        self._id_to_row = {int(rec.id): idx for idx, rec in enumerate(self._items)}
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def row_for_media_id(self, media_id: int | None) -> int | None:
        if media_id is None:
            return None
        return self._id_to_row.get(int(media_id))

    def media_id_at_row(self, row: int) -> int | None:
        if 0 <= row < len(self._items):
            return int(self._items[row].id)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        rec = self._items[index.row()]
        if role == _FILMSTRIP_ID_ROLE:
            return int(rec.id)
        if role == _FILMSTRIP_IS_VIDEO_ROLE:
            return bool(getattr(rec, "is_video", 0))
        if role == _FILMSTRIP_NAME_ROLE or role == Qt.ItemDataRole.ToolTipRole:
            return str(getattr(rec, "filename", ""))
        if role == _FILMSTRIP_PATH_ROLE:
            return str(getattr(rec, "file_path", "") or "")
        if role == _FILMSTRIP_FAV_ROLE:
            return bool(getattr(rec, "is_favourite", 0))
        if role == _FILMSTRIP_FLAG_ROLE:
            return int(getattr(rec, "flag", 0) or 0)
        if role == _FILMSTRIP_RATING_ROLE:
            return int(getattr(rec, "rating", 0) or 0)
        return None


class _FilmstripThumbSignals(QObject):
    """Plain-bytes signals emitted by _FilmstripThumbWorker (never QPixmap off-thread)."""

    thumb_ready = Signal(int, int, bytes)  # (generation, media_id, webp_bytes)
    finished = Signal(int)                 # (generation,)


class _FilmstripThumbWorker(QRunnable):
    """Bounded background worker decoding missing filmstrip thumbnails into thumbnails.db."""

    def __init__(
        self,
        engine: Any,
        generation: int,
        media_ids: list[int],
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.generation = int(generation)
        self.media_ids = [int(m) for m in media_ids]
        self.cancel_flag = cancel_flag
        self.signals = _FilmstripThumbSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set() or not self.media_ids:
                return
            from src.db.repository import ThumbnailRepository
            from src.utils.paths import is_cloud_only_stat
            from src.workers.scanner_thumb_worker import THUMB_WEBP_QUALITY, ThumbnailDecodeWorker

            conn = self.engine.catalog_conn()
            ph = ",".join("?" for _ in self.media_ids)
            rows = conn.execute(
                f"""
                SELECT m.id, f.path AS folder_path, m.filename,
                       COALESCE(m.mtime, 0) AS mtime,
                       COALESCE(m.is_video, 0) AS is_video,
                       COALESCE(m.orientation, 1) AS orientation,
                       COALESCE(f.volume_offline, 0) AS volume_offline
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.id IN ({ph}) AND COALESCE(m.is_missing, 0) = 0;
                """,
                self.media_ids,
            ).fetchall()
            by_id = {int(r["id"]): r for r in rows}
            thumb_repo = ThumbnailRepository(self.engine)

            for mid in self.media_ids:
                if self.cancel_flag.is_set():
                    return
                existing = thumb_repo.get_webp_blob(mid)
                if existing:
                    try:
                        self.signals.thumb_ready.emit(self.generation, mid, existing)
                    except RuntimeError:
                        return
                    continue
                r = by_id.get(mid)
                if r is None or bool(r["volume_offline"]):
                    continue
                fpath = Path(str(r["folder_path"])) / str(r["filename"])
                try:
                    st = os.stat(fpath)
                except OSError:
                    continue
                if is_cloud_only_stat(st):
                    continue
                is_vid = bool(r["is_video"])
                mtime = int(r["mtime"] or 0)
                orient = int(r["orientation"] or 1)
                decoder = ThumbnailDecodeWorker(
                    self.engine, mid, fpath, mtime, is_video=is_vid, orientation=orient, skip_cache_lookup=True
                )
                qimg = decoder._decode_video_thumbnail() if is_vid else decoder._decode_image_thumbnail()
                if qimg is None or qimg.isNull() or self.cancel_flag.is_set():
                    continue
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                qimg.save(buf, "WEBP", THUMB_WEBP_QUALITY)
                buf.close()
                webp_bytes = bytes(ba.data())
                if not webp_bytes:
                    continue
                thumb_repo.put_webp_blob(mid, webp_bytes, mtime, width=qimg.width(), height=qimg.height())
                if not self.cancel_flag.is_set():
                    try:
                        self.signals.thumb_ready.emit(self.generation, mid, webp_bytes)
                    except RuntimeError:
                        return
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


class _FilmstripItemDelegate(QStyledItemDelegate):
    """Crisp rounded thumbnail item delegate for Single Image View Filmstrip."""

    ITEM_W = 112
    ITEM_H = 84

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap_cache: dict[int, QPixmap] | None = None
        self._thumb_repo: Any = None
        self._local_thumbs: OrderedDict[int, QPixmap] = OrderedDict()
        self._scaled_cache: OrderedDict[tuple[int, int, int], QPixmap] = OrderedDict()
        self._theme_name: str = "wlpg_aero"
        self.favourites_enabled: bool = True  # Always enabled (kept for API compatibility)

    def set_sources(self, pixmap_cache: dict[int, QPixmap] | None, thumb_repo: Any) -> None:
        self._pixmap_cache = pixmap_cache
        self._thumb_repo = thumb_repo
        self._local_thumbs.clear()
        self._scaled_cache.clear()

    def set_theme_name(self, theme_name: str) -> None:
        self._theme_name = theme_name or "wlpg_aero"

    def set_item_height(self, h: int) -> bool:
        new_h = max(72, min(144, int(h)))
        new_w = int(round(new_h * 4 / 3))
        if new_h == self.ITEM_H and new_w == self.ITEM_W:
            return False
        self.ITEM_H = new_h
        self.ITEM_W = new_w
        return True

    def sizeHint(self, _option: QStyleOptionViewItem, _index: QModelIndex) -> QSize:
        return QSize(self.ITEM_W, self.ITEM_H)

    def put_decoded_blob(self, media_id: int, webp_bytes: bytes) -> bool:
        """Convert WebP bytes to QPixmap on the GUI thread and cache for immediate repaint."""
        if not webp_bytes:
            return False
        qimg = QImage.fromData(webp_bytes)
        if qimg.isNull():
            return False
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            return False
        mid = int(media_id)
        self._local_thumbs[mid] = pm
        self._local_thumbs.move_to_end(mid)
        if len(self._local_thumbs) > 256:
            self._local_thumbs.popitem(last=False)
        if self._pixmap_cache is not None:
            try:
                self._pixmap_cache[mid] = pm
            except Exception:
                pass
        for sk in [k for k in self._scaled_cache if k[0] == mid]:
            self._scaled_cache.pop(sk, None)
        return True

    def _resolve_pixmap(self, media_id: int, file_path: str = "", is_video: bool = False) -> QPixmap | None:
        if self._pixmap_cache is not None and media_id in self._pixmap_cache:
            pm = self._pixmap_cache[media_id]
            if isinstance(pm, QPixmap) and not pm.isNull():
                return pm
        if media_id in self._local_thumbs:
            self._local_thumbs.move_to_end(media_id)
            return self._local_thumbs[media_id]
        if self._thumb_repo is not None:
            try:
                blob = self._thumb_repo.get_webp_blob(media_id)
                if blob:
                    qimg = QImage.fromData(blob)
                    if not qimg.isNull():
                        pm = QPixmap.fromImage(qimg)
                        self._local_thumbs[media_id] = pm
                        if len(self._local_thumbs) > 256:
                            self._local_thumbs.popitem(last=False)
                        return pm
            except Exception:
                pass
        return None

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        mid = index.data(_FILMSTRIP_ID_ROLE)
        if mid is None:
            return
        is_video = bool(index.data(_FILMSTRIP_IS_VIDEO_ROLE))
        is_fav = bool(index.data(_FILMSTRIP_FAV_ROLE))
        flag_val = int(index.data(_FILMSTRIP_FLAG_ROLE) or 0)
        rating_val = int(index.data(_FILMSTRIP_RATING_ROLE) or 0)
        tok = get_theme_tokens(self._theme_name)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        outer = option.rect.adjusted(2, 3, -2, -3)
        thumb_rect = outer.adjusted(2, 2, -2, -2)

        # Card / selection ring
        if is_selected:
            painter.setBrush(QColor(tok.selection_bg))
            painter.setPen(QPen(QColor(tok.accent), 2.2))
            painter.drawRoundedRect(outer, 6, 6)
        elif is_hover:
            painter.setBrush(QColor(tok.bg_hover))
            painter.setPen(QPen(QColor(tok.border_subtle), 1.0))
            painter.drawRoundedRect(outer, 6, 6)
        else:
            painter.setBrush(QColor(tok.bg_card))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(outer, 6, 6)

        pm = self._resolve_pixmap(int(mid), str(index.data(_FILMSTRIP_PATH_ROLE) or ""), is_video)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(thumb_rect.x(), thumb_rect.y(), thumb_rect.width(), thumb_rect.height(), 4, 4)
        painter.setClipPath(clip_path)

        if pm is not None and not pm.isNull():
            tw, th = thumb_rect.width(), thumb_rect.height()
            skey = (int(mid), tw, th)
            scaled = self._scaled_cache.get(skey)
            if scaled is None:
                scaled = pm.scaled(
                    thumb_rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._scaled_cache[skey] = scaled
                if len(self._scaled_cache) > 160:
                    self._scaled_cache.popitem(last=False)
            else:
                self._scaled_cache.move_to_end(skey)
            sx = max(0, (scaled.width() - tw) // 2)
            sy = max(0, (scaled.height() - th) // 2)
            painter.drawPixmap(
                thumb_rect.topLeft(),
                scaled,
                QRect(sx, sy, tw, th),
            )
        else:
            painter.fillRect(thumb_rect, QColor(tok.bg_input))

        # Subtle focus dimming on inactive items (or stronger dim on rejected items)
        if flag_val == -1:
            painter.fillRect(thumb_rect, QColor(15, 23, 42, 125))
        elif not is_selected and not is_hover:
            painter.fillRect(thumb_rect, QColor(0, 0, 0, 38))

        painter.setClipping(False)

        # Top-right: Picked / Crossed-out Rejected Flag badge
        if flag_val in (1, -1):
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPolygonF

            fr = QRect(thumb_rect.right() - 17, thumb_rect.top() + 3, 14, 14)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 195))
            painter.drawRoundedRect(fr, 4, 4)
            px = fr.left() + 4
            painter.setPen(QPen(QColor("#E81123" if flag_val == 1 else "#CBD5E1"), 1.2))
            painter.drawLine(px, fr.top() + 2, px, fr.bottom() - 2)
            poly = QPolygonF([QPointF(px, fr.top() + 2), QPointF(fr.right() - 2, fr.top() + 5), QPointF(px, fr.top() + 8)])
            painter.setBrush(QColor("#E81123") if flag_val == 1 else Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)
            if flag_val == -1:
                painter.setPen(QPen(QColor("#EF4444"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(fr.left() + 2, fr.bottom() - 2, fr.right() - 2, fr.top() + 2)

        # Bottom-right squircle pill: Lap-style star-turns-into-heart when favourited (+ rating digit)
        if bool(is_fav) or rating_val > 0:
            from PySide6.QtCore import QPointF, QRectF
            from PySide6.QtGui import QLinearGradient, QPolygonF

            has_num = rating_val > 0
            pill_w = 28 if has_num else 18
            pill_h = 18
            # Shift left if video badge occupies bottom-right
            right_offset = 24 if is_video else 4
            pr = QRectF(
                thumb_rect.right() - pill_w - right_offset,
                thumb_rect.bottom() - pill_h - 4,
                pill_w,
                pill_h,
            )
            painter.setPen(QPen(QColor(255, 255, 255, 55), 0.9))
            painter.setBrush(QColor(15, 23, 42, 195))
            painter.drawRoundedRect(pr, 5.0, 5.0)

            icx = (pr.left() + 8.5) if has_num else pr.center().x()
            icy = pr.center().y()
            if bool(is_fav):
                r_h = 4.3
                hp = QPainterPath()
                hp.moveTo(icx, icy + 1.0 * r_h)
                hp.cubicTo(icx - 1.15 * r_h, icy + 0.30 * r_h, icx - 1.20 * r_h, icy - 0.72 * r_h, icx - 0.64 * r_h, icy - 0.96 * r_h)
                hp.cubicTo(icx - 0.28 * r_h, icy - 1.12 * r_h, icx - 0.06 * r_h, icy - 0.76 * r_h, icx, icy - 0.46 * r_h)
                hp.cubicTo(icx + 0.06 * r_h, icy - 0.76 * r_h, icx + 0.28 * r_h, icy - 1.12 * r_h, icx + 0.64 * r_h, icy - 0.96 * r_h)
                hp.cubicTo(icx + 1.20 * r_h, icy - 0.72 * r_h, icx + 1.15 * r_h, icy + 0.30 * r_h, icx, icy + 1.0 * r_h)
                hgrad = QLinearGradient(icx, icy - r_h, icx, icy + r_h)
                hgrad.setColorAt(0.0, QColor("#FB7185"))
                hgrad.setColorAt(1.0, QColor("#E11D48"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hgrad)
                painter.drawPath(hp)
            else:
                # 5-point gold star
                import math
                pts: list[QPointF] = []
                for k in range(10):
                    ang = -math.pi / 2.0 + k * (math.pi / 5.0)
                    rad = 4.6 if (k % 2 == 0) else 2.0
                    pts.append(QPointF(icx + math.cos(ang) * rad, icy + math.sin(ang) * rad))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#FBBF24"))
                painter.drawPolygon(QPolygonF(pts))

            if has_num:
                painter.setPen(QColor("#F8FAFC"))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                painter.drawText(
                    QRectF(pr.left() + 14.0, pr.top(), pr.width() - 16.0, pr.height()),
                    Qt.AlignmentFlag.AlignCenter,
                    str(rating_val),
                )

        if is_video:
            badge_w, badge_h = 18, 13
            bx = thumb_rect.right() - badge_w - 3
            by = thumb_rect.bottom() - badge_h - 3
            painter.setBrush(QColor(15, 23, 42, 190))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bx, by, badge_w, badge_h, 3, 3)
            painter.setBrush(QColor("#FFFFFF"))
            tri_x, tri_y = bx + 6, by + 3
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPolygonF

            painter.drawPolygon(
                QPolygonF([
                    QPointF(tri_x, tri_y),
                    QPointF(tri_x + 7, tri_y + 3.5),
                    QPointF(tri_x, tri_y + 7),
                ])
            )

        painter.restore()


class BottomFilmstripDock(QDockWidget):
    """
    Reusable bottom dock supporting:
    - Page 0: Optional Single Image View Filmstrip
    - Page 1: Create Studio Workspace Tray
    """

    media_selected = Signal(int)
    close_requested = Signal()
    height_anim_tick = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self.setObjectName("BottomFilmstripDock")
        self.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        _empty_tb = QWidget(self)
        _empty_tb.setFixedHeight(0)
        self.setTitleBarWidget(_empty_tb)  # 0px hidden QDockWidget title bar

        self._theme_name: str = "wlpg_aero"
        self.favourites_enabled: bool = True  # Always enabled (kept for API compatibility)
        self._catalog_model: Any = None
        self._pixmap_cache: dict[int, QPixmap] | None = None
        self._thumb_repo: Any = None
        self._hosted_tray: QWidget | None = None
        self._hosted_basket: QWidget | None = None
        self._syncing_selection = False
        self._active_media_id: int | None = None
        self._last_viewport_width: int = 0
        self._saved_filmstrip_height: int = 96
        self._animating_visibility: bool = False
        self._thumb_gen: int = 0
        self._active_thumb_workers: dict[int, tuple[_FilmstripThumbWorker, threading.Event]] = {}
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_backfill_timer = QTimer(self)
        self._thumb_backfill_timer.setSingleShot(True)
        self._thumb_backfill_timer.setInterval(40)
        self._thumb_backfill_timer.timeout.connect(self._schedule_visible_thumb_backfill)

        self.container = QFrame(self)
        self.container.setObjectName("BottomDockContainer")
        outer = QVBoxLayout(self.container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Compact Header Bar (shown in Create Workspace Tray mode; hidden in Filmstrip mode)
        header = QWidget(self.container)
        self._header = header
        header.setObjectName("BottomDockHeader")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        header.setFixedHeight(22)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(10, 1, 6, 1)
        h_lay.setSpacing(8)

        self.lbl_title = QLabel("Filmstrip", header)
        self.lbl_title.setFont(QFont("Segoe UI", 8.5, QFont.DemiBold))
        h_lay.addWidget(self.lbl_title)

        self.lbl_count = QLabel("", header)
        self.lbl_count.setFont(QFont("Segoe UI", 8))
        h_lay.addWidget(self.lbl_count)
        h_lay.addStretch(1)

        self.btn_close = QPushButton("✕", header)
        self.btn_close.setObjectName("BottomDockCloseBtn")
        self.btn_close.setFixedSize(20, 18)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("Hide bottom panel")
        self.btn_close.clicked.connect(self.close_requested.emit)
        h_lay.addWidget(self.btn_close)
        outer.addWidget(header)

        # Stacked content: Page 0 = Filmstrip, Page 1 = Workspace Tray
        self.stack = QStackedWidget(self.container)
        outer.addWidget(self.stack, 1)

        # Page 0: Filmstrip with edge-overlay ‹ / › scroll pills
        self.page_filmstrip = QWidget(self.stack)
        self.page_filmstrip.setObjectName("FilmstripPage")
        self.page_filmstrip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        p0_lay = QHBoxLayout(self.page_filmstrip)
        p0_lay.setContentsMargins(2, 0, 2, 2)
        p0_lay.setSpacing(0)

        self.filmstrip_model = _FilmstripListModel(self.page_filmstrip)
        self.filmstrip_delegate = _FilmstripItemDelegate(self.page_filmstrip)
        self.filmstrip_view = QListView(self.page_filmstrip)
        self.filmstrip_view.setObjectName("FilmstripListView")
        self.filmstrip_view.setFlow(QListView.Flow.LeftToRight)
        self.filmstrip_view.setWrapping(False)
        self.filmstrip_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.filmstrip_view.setUniformItemSizes(True)
        self.filmstrip_view.setLayoutMode(QListView.LayoutMode.Batched)
        self.filmstrip_view.setBatchSize(64)
        self.filmstrip_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.filmstrip_view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.filmstrip_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.filmstrip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.filmstrip_view.setFrameShape(QFrame.Shape.NoFrame)
        self.filmstrip_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.filmstrip_view.setModel(self.filmstrip_model)
        self.filmstrip_view.setItemDelegate(self.filmstrip_delegate)
        self.filmstrip_view.viewport().installEventFilter(self)
        self.page_filmstrip.installEventFilter(self)
        self.filmstrip_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.filmstrip_view.customContextMenuRequested.connect(
            lambda pos: self._show_filmstrip_context_menu(pos, self.filmstrip_view)
        )
        self.page_filmstrip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.page_filmstrip.customContextMenuRequested.connect(
            lambda pos: self._show_filmstrip_context_menu(pos, self.page_filmstrip)
        )
        self.filmstrip_view.selectionModel().currentChanged.connect(self._on_filmstrip_current_changed)
        self.filmstrip_view.clicked.connect(self._on_filmstrip_clicked)
        if self.filmstrip_view.horizontalScrollBar() is not None:
            self.filmstrip_view.horizontalScrollBar().valueChanged.connect(
                lambda _v: self._request_visible_thumb_backfill()
            )
        p0_lay.addWidget(self.filmstrip_view, 1)

        from PySide6.QtGui import QIcon

        def _make_chevron_icon(direction: str) -> QIcon:
            pm = QPixmap(32, 32)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor("#F8FAFC"), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            if direction == "left":
                p.drawLine(19, 9, 12, 16)
                p.drawLine(12, 16, 19, 23)
            else:
                p.drawLine(13, 9, 20, 16)
                p.drawLine(20, 16, 13, 23)
            p.end()
            pm.setDevicePixelRatio(2.0)
            return QIcon(pm)

        _overlay_btn_qss = (
            "QPushButton { background-color: rgba(15, 23, 42, 35); "
            "border: none; border-radius: 9px; }"
            "QPushButton:hover { background-color: rgba(15, 23, 42, 220); "
            "border: none; }"
        )
        self.btn_scroll_left = QPushButton(self.page_filmstrip)
        self.btn_scroll_left.setObjectName("FilmstripOverlayScrollBtn")
        self.btn_scroll_left.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_scroll_left.setIcon(_make_chevron_icon("left"))
        self.btn_scroll_left.setIconSize(QSize(16, 16))
        self.btn_scroll_left.setFixedSize(32, 32)
        self.btn_scroll_left.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scroll_left.setToolTip("Scroll filmstrip left")
        self.btn_scroll_left.setStyleSheet(_overlay_btn_qss)
        self.btn_scroll_left.clicked.connect(lambda: self._scroll_filmstrip(-3))

        self.btn_scroll_right = QPushButton(self.page_filmstrip)
        self.btn_scroll_right.setObjectName("FilmstripOverlayScrollBtn")
        self.btn_scroll_right.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_scroll_right.setIcon(_make_chevron_icon("right"))
        self.btn_scroll_right.setIconSize(QSize(16, 16))
        self.btn_scroll_right.setFixedSize(32, 32)
        self.btn_scroll_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scroll_right.setToolTip("Scroll filmstrip right")
        self.btn_scroll_right.setStyleSheet(_overlay_btn_qss)
        self.btn_scroll_right.clicked.connect(lambda: self._scroll_filmstrip(3))

        # Page 1: Create Studio Workspace Tray Host
        self.page_tray = QWidget(self.stack)
        self.page_tray.setObjectName("BottomTrayHost")
        self.page_tray.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tray_layout = QVBoxLayout(self.page_tray)
        self.tray_layout.setContentsMargins(6, 2, 6, 4)
        self.tray_layout.setSpacing(0)

        # Page 2: Image Basket Host (mounted lazily by ImageBasketController)
        self.page_basket = QWidget(self.stack)
        self.page_basket.setObjectName("BottomBasketHost")
        self.page_basket.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.basket_layout = QVBoxLayout(self.page_basket)
        self.basket_layout.setContentsMargins(0, 0, 0, 0)
        self.basket_layout.setSpacing(0)

        self.stack.addWidget(self.page_filmstrip)
        self.stack.addWidget(self.page_tray)
        self.stack.addWidget(self.page_basket)

        self.setWidget(self.container)
        self.setMinimumHeight(92)
        self.setMaximumHeight(148)
        self.apply_theme_mode("wlpg_aero")

    def _position_scroll_buttons(self) -> None:
        host = getattr(self, "page_filmstrip", None)
        if host is None:
            return
        w, h = host.width(), host.height()
        cy = max(4, (h - self.btn_scroll_right.height()) // 2)
        self.btn_scroll_left.move(8, cy)
        self.btn_scroll_right.move(max(8, w - self.btn_scroll_right.width() - 8), cy)
        if not getattr(self, "_animating_visibility", False) and self.stack.currentIndex() == 0:
            self.btn_scroll_left.show()
            self.btn_scroll_right.show()
        self.btn_scroll_left.raise_()
        self.btn_scroll_right.raise_()

    def saved_filmstrip_height(self) -> int:
        if self.isVisible() and self.stack.currentIndex() == 0 and not getattr(self, "_animating_visibility", False):
            h = self.height()
            if h >= 92:
                self._saved_filmstrip_height = max(92, min(148, h))
        return int(getattr(self, "_saved_filmstrip_height", 96))

    def set_saved_filmstrip_height(self, height: int) -> None:
        self._saved_filmstrip_height = max(92, min(148, int(height)))
        if self.stack.currentIndex() == 0 and self.isVisible():
            self._apply_saved_filmstrip_height()

    def _apply_saved_filmstrip_height(self) -> None:
        from PySide6.QtWidgets import QMainWindow
        h = max(92, min(148, int(getattr(self, "_saved_filmstrip_height", 96))))
        mw = self.parentWidget()
        if isinstance(mw, QMainWindow):
            mw.resizeDocks([self], [h], Qt.Orientation.Vertical)

    def animate_visible(self, show: bool) -> None:
        """Smoothly and quickly slide the filmstrip dock up or down."""
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation

        old_anim = getattr(self, "_slide_anim", None)
        if old_anim is not None:
            try:
                old_anim.stop()
            except Exception:
                pass

        if not show and self.isVisible() and self.stack.currentIndex() == 0 and self.height() >= 92:
            self._saved_filmstrip_height = max(92, min(148, self.height()))

        from PySide6.QtCore import QEasingCurve, QTimer, QVariantAnimation

        target_h = max(92, min(148, int(getattr(self, "_saved_filmstrip_height", 96))))
        self._animating_visibility = True
        self.btn_scroll_left.hide()
        self.btn_scroll_right.hide()
        # Freeze QListView relayout & delegate item height while animating so
        # thumbnails slide smoothly instead of relayout-flickering per frame.
        self.filmstrip_view.setResizeMode(QListView.ResizeMode.Fixed)
        self.filmstrip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if show:
            self.filmstrip_delegate.set_item_height(max(70, target_h - 32))

        anim = QVariantAnimation(self)
        anim.setDuration(200)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _apply_h(val: Any) -> None:
            h = max(0, int(round(float(val))))
            self.setFixedHeight(h)
            if hasattr(self, "height_anim_tick"):
                self.height_anim_tick.emit()

        anim.valueChanged.connect(_apply_h)
        if show:
            start_h = self.height() if (self.isVisible() and self.height() > 0) else 0
            if not self.isVisible():
                self.setFixedHeight(0)
                self.show()
            anim.setStartValue(float(start_h))
            anim.setEndValue(float(target_h))

            def _on_shown() -> None:
                self._animating_visibility = False
                self.setMinimumHeight(92)
                self.setMaximumHeight(148)
                self.filmstrip_view.setResizeMode(QListView.ResizeMode.Adjust)
                self.filmstrip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self._apply_saved_filmstrip_height()
                vp_h = self.filmstrip_view.viewport().height()
                if vp_h >= 70 and self.filmstrip_delegate.set_item_height(vp_h - 4):
                    self.filmstrip_view.doItemsLayout()
                self._center_active_media()
                QTimer.singleShot(0, self._center_active_media)
                self._position_scroll_buttons()
                self.height_anim_tick.emit()

            anim.finished.connect(_on_shown)
            self._slide_anim = anim

            def _start_show_anim() -> None:
                self._center_active_media()
                anim.start()

            # Start on next tick after show() so initial dock layout doesn't eat
            # the first half of the 200ms slide duration, and center the active
            # image once the viewport has a real width.
            QTimer.singleShot(0, _start_show_anim)
        else:
            if not self.isVisible():
                self._animating_visibility = False
                self.filmstrip_view.setResizeMode(QListView.ResizeMode.Adjust)
                self.filmstrip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                return
            anim.setStartValue(float(self.height()))
            anim.setEndValue(0.0)

            def _on_hidden() -> None:
                self._animating_visibility = False
                self.hide()
                self.setMinimumHeight(92)
                self.setMaximumHeight(148)
                self.filmstrip_view.setResizeMode(QListView.ResizeMode.Adjust)
                self.filmstrip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.height_anim_tick.emit()

            anim.finished.connect(_on_hidden)
            self._slide_anim = anim
            anim.start()

    def eventFilter(self, watched: Any, event: QEvent) -> bool:
        if watched is self.page_filmstrip and event.type() == QEvent.Type.Resize:
            if not getattr(self, "_animating_visibility", False):
                self._position_scroll_buttons()
        elif watched is self.filmstrip_view.viewport():
            if event.type() == QEvent.Type.Resize:
                if getattr(self, "_animating_visibility", False):
                    # Skip doItemsLayout / item-height recomputation during slide animation
                    # to eliminate per-frame thumbnail flicker.
                    return super().eventFilter(watched, event)
                if (
                    self.isVisible()
                    and self.stack.currentIndex() == 0
                    and self.height() >= 92
                ):
                    self._saved_filmstrip_height = max(92, min(148, self.height()))
                vp_h = self.filmstrip_view.viewport().height()
                vp_w = self.filmstrip_view.viewport().width()
                height_changed = vp_h >= 70 and self.filmstrip_delegate.set_item_height(vp_h - 4)
                if height_changed:
                    self.filmstrip_view.doItemsLayout()
                if height_changed or vp_w != self._last_viewport_width:
                    self._last_viewport_width = vp_w
                    self._center_active_media()
                self._position_scroll_buttons()
                self.height_anim_tick.emit()
            elif event.type() == QEvent.Type.Wheel:
                sb = self.filmstrip_view.horizontalScrollBar()
                if sb is not None:
                    delta = event.angleDelta().y() or event.angleDelta().x()
                    sb.setValue(sb.value() - int(delta * 0.6))
                    return True
        return super().eventFilter(watched, event)

    def bind_sources(
        self,
        catalog_model: Any,
        pixmap_cache: dict[int, QPixmap] | None = None,
        thumb_repo: Any = None,
    ) -> None:
        self._catalog_model = catalog_model
        self._pixmap_cache = pixmap_cache
        self._thumb_repo = thumb_repo
        self.filmstrip_delegate.set_sources(pixmap_cache, thumb_repo)
        self.refresh_items()

    def set_override_media_ids(self, media_ids: Sequence[int] | None) -> None:
        self._override_media_ids: list[int] | None = (
            [int(m) for m in media_ids] if media_ids is not None else None
        )

    def _build_override_records(self, media_ids: Sequence[int]) -> list[Any]:
        cache_key = tuple(int(m) for m in media_ids)
        cached = getattr(self, "_override_records_cache", None)
        if cached is not None and cached[0] == cache_key:
            return list(cached[1])

        by_id: dict[int, Any] = {}
        if self._catalog_model is not None:
            for rec in getattr(self._catalog_model, "_records", []) or []:
                rid = getattr(rec, "id", None)
                if rid is not None and not getattr(rec, "is_group_header", False):
                    by_id[int(rid)] = rec

        missing_ids = [mid for mid in cache_key if mid not in by_id]
        if missing_ids:
            mw = self.window()
            repo = getattr(mw, "catalog_repo", None)
            if repo is not None and hasattr(repo, "get_filmstrip_records_by_ids"):
                try:
                    for rec in repo.get_filmstrip_records_by_ids(missing_ids):
                        by_id[int(rec.id)] = rec
                except Exception:
                    pass

        out = [by_id[mid] for mid in cache_key if mid in by_id]
        self._override_records_cache = (cache_key, list(out))
        return out

    @staticmethod
    def _catalog_records_sig(records: Sequence[Any]) -> tuple[int, int | None, int | None]:
        n = len(records)
        if n == 0:
            return (0, None, None)
        first_id: int | None = None
        for rec in records:
            if not getattr(rec, "is_group_header", False):
                rid = getattr(rec, "id", None)
                if rid is not None:
                    first_id = int(rid)
                    break
        last_id: int | None = None
        for rec in reversed(records):
            if not getattr(rec, "is_group_header", False):
                rid = getattr(rec, "id", None)
                if rid is not None:
                    last_id = int(rid)
                    break
        return (n, first_id, last_id)

    def refresh_items(self) -> None:
        override = getattr(self, "_override_media_ids", None)
        if override is not None:
            override_key = tuple(override)
            if (
                override_key == getattr(self, "_last_override_key", None)
                and self.filmstrip_model._items
                and len(self.filmstrip_model._items) == len(override)
            ):
                self.filmstrip_view.viewport().update()
                cnt = self.filmstrip_model.rowCount()
                self.lbl_count.setText(f"({cnt:,} items)" if cnt else "")
                if self._active_media_id is not None and cnt > 0:
                    self._center_active_media()
                return
            self._last_override_key = override_key
            self._last_source_sig = None
            self._last_source_records = None
            filtered = self._build_override_records(override)
        else:
            self._last_override_key = None
            if self._catalog_model is None:
                self._last_source_sig = None
                self._last_source_records = None
                self.filmstrip_model.set_records([])
                self.lbl_count.setText("")
                return
            records = getattr(self._catalog_model, "_records", None) or []
            sig = self._catalog_records_sig(records)
            if (
                self.filmstrip_model._items
                and sig == getattr(self, "_last_source_sig", None)
                and (records is getattr(self, "_last_source_records", None) or sig[0] > 0)
            ):
                self.filmstrip_view.viewport().update()
                cnt = self.filmstrip_model.rowCount()
                self.lbl_count.setText(f"({cnt:,} items)" if cnt else "")
                if self._active_media_id is not None and cnt > 0:
                    self._center_active_media()
                return
            filtered = [
                rec
                for rec in records
                if not getattr(rec, "is_group_header", False) and getattr(rec, "id", None) is not None
            ]
            self._last_source_records = records
            self._last_source_sig = sig
        # Avoid resetting the QListView model (and its scrollbar/layout) on every
        # Next/Previous navigation when the ordered list of media IDs is unchanged.
        same_order = len(filtered) == len(self.filmstrip_model._items) and all(
            int(a.id) == int(b.id) for a, b in zip(filtered, self.filmstrip_model._items)
        )
        if same_order:
            self.filmstrip_model._items = filtered
            self.filmstrip_view.viewport().update()
        else:
            self.filmstrip_model.set_records(filtered)
        cnt = self.filmstrip_model.rowCount()
        self.lbl_count.setText(f"({cnt:,} items)" if cnt else "")
        if self._active_media_id is not None and cnt > 0:
            self._center_active_media()

    def _scroll_filmstrip(self, step_items: int) -> None:
        sb = self.filmstrip_view.horizontalScrollBar()
        if sb is not None:
            sb.setValue(sb.value() + step_items * self.filmstrip_delegate.ITEM_W)

    def _cancel_thumb_backfill(self) -> None:
        self._thumb_backfill_timer.stop()
        for _w, flag in list(self._active_thumb_workers.values()):
            flag.set()

    def _request_visible_thumb_backfill(self) -> None:
        if self.isVisible() and self.stack.currentIndex() == 0 and self.filmstrip_model.rowCount() > 0:
            self._thumb_backfill_timer.start()

    def _schedule_visible_thumb_backfill(self) -> None:
        if not self.isVisible() or self.stack.currentIndex() != 0:
            return
        if self._thumb_repo is None or not hasattr(self._thumb_repo, "engine"):
            return
        total = self.filmstrip_model.rowCount()
        if total <= 0:
            return
        item_w = max(1, int(self.filmstrip_delegate.ITEM_W))
        vp_w = max(item_w, self.filmstrip_view.viewport().width())
        sb = self.filmstrip_view.horizontalScrollBar()
        scroll_x = sb.value() if sb is not None else 0
        first_row = max(0, (scroll_x // item_w) - 6)
        last_row = min(total - 1, ((scroll_x + vp_w) // item_w) + 6)
        center_row = self.filmstrip_model.row_for_media_id(self._active_media_id)
        if center_row is None or not (first_row <= center_row <= last_row):
            center_row = (first_row + last_row) // 2

        rows = sorted(range(first_row, last_row + 1), key=lambda r: abs(r - center_row))
        cand_ids: list[int] = []
        for r in rows:
            mid = self.filmstrip_model.media_id_at_row(r)
            if mid is None:
                continue
            if self._pixmap_cache is not None and mid in self._pixmap_cache:
                continue
            if mid in self.filmstrip_delegate._local_thumbs:
                continue
            cand_ids.append(mid)
        if not cand_ids:
            return

        cached_blobs = self._thumb_repo.get_webp_blobs_batch(cand_ids) if hasattr(self._thumb_repo, "get_webp_blobs_batch") else {}
        missing_ids: list[int] = []
        repainted = False
        for mid in cand_ids:
            blob = cached_blobs.get(mid)
            if blob:
                if self.filmstrip_delegate.put_decoded_blob(mid, blob):
                    repainted = True
            else:
                missing_ids.append(mid)
        if repainted:
            self.filmstrip_view.viewport().update()
        if not missing_ids:
            return

        self._cancel_thumb_backfill()
        self._thumb_gen += 1
        gen = self._thumb_gen
        cancel_flag = threading.Event()
        worker = _FilmstripThumbWorker(self._thumb_repo.engine, gen, missing_ids, cancel_flag)
        worker.signals.thumb_ready.connect(
            self._on_filmstrip_thumb_ready, Qt.ConnectionType.QueuedConnection
        )
        worker.signals.finished.connect(
            self._on_filmstrip_thumb_finished, Qt.ConnectionType.QueuedConnection
        )
        self._active_thumb_workers[gen] = (worker, cancel_flag)
        self._thumb_pool.start(worker)

    @Slot(int, int, bytes)
    def _on_filmstrip_thumb_ready(self, generation: int, media_id: int, webp_bytes: bytes) -> None:
        if generation != self._thumb_gen:
            return
        if self.filmstrip_delegate.put_decoded_blob(media_id, webp_bytes):
            row = self.filmstrip_model.row_for_media_id(media_id)
            if row is not None:
                self.filmstrip_view.update(self.filmstrip_model.index(row, 0))

    @Slot(int)
    def _on_filmstrip_thumb_finished(self, generation: int) -> None:
        self._active_thumb_workers.pop(int(generation), None)

    def hideEvent(self, event: QEvent) -> None:
        self._cancel_thumb_backfill()
        super().hideEvent(event)

    def closeEvent(self, event: QEvent) -> None:
        self._cancel_thumb_backfill()
        self._thumb_pool.waitForDone(1500)
        super().closeEvent(event)

    def showEvent(self, event: QEvent) -> None:
        super().showEvent(event)
        if self.stack.currentIndex() == 0:
            if not getattr(self, "_animating_visibility", False):
                self._position_scroll_buttons()
            if self._active_media_id is not None:
                QTimer.singleShot(0, self._center_active_media)
            self._request_visible_thumb_backfill()

    def _center_active_media(self) -> None:
        """Scroll the filmstrip so the active item sits centered in the viewport,
        clamping cleanly to the first/last items at either end (no looping)."""
        if self.stack.currentIndex() != 0 or self._active_media_id is None:
            return
        row = self.filmstrip_model.row_for_media_id(self._active_media_id)
        if row is None:
            return
        self._syncing_selection = True
        try:
            idx = self.filmstrip_model.index(row, 0)
            self.filmstrip_view.setCurrentIndex(idx)
            self.filmstrip_view.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
            sb = self.filmstrip_view.horizontalScrollBar()
            vp_w = self.filmstrip_view.viewport().width()
            if sb is not None and vp_w > 0:
                vr = self.filmstrip_view.visualRect(idx)
                if vr.isValid() and vr.width() > 0:
                    item_center_x = sb.value() + vr.x() + vr.width() / 2.0
                else:
                    item_w = max(1, int(self.filmstrip_delegate.ITEM_W))
                    item_center_x = row * item_w + item_w / 2.0
                target = int(round(item_center_x - vp_w / 2.0))
                target = max(sb.minimum(), min(sb.maximum(), target))
                sb.setValue(target)
        finally:
            self._syncing_selection = False
        self._request_visible_thumb_backfill()

    def set_active_media_id(self, media_id: int | None) -> None:
        self._active_media_id = int(media_id) if media_id is not None else None
        row = self.filmstrip_model.row_for_media_id(self._active_media_id)
        if row is None:
            return
        self._center_active_media()
        cnt = self.filmstrip_model.rowCount()
        if self.stack.currentIndex() == 0 and cnt > 0:
            self.lbl_count.setText(f"({row + 1:,} of {cnt:,})")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._center_active_media)

    def _on_filmstrip_current_changed(self, current: QModelIndex, _prev: QModelIndex) -> None:
        if self._syncing_selection or not current.isValid():
            return
        mid = self.filmstrip_model.media_id_at_row(current.row())
        if mid is not None:
            self.media_selected.emit(mid)

    def _show_filmstrip_context_menu(
        self, pos: QPoint, source_widget: QWidget | None = None
    ) -> QMenu | None:
        if self.stack.currentIndex() != 0:
            return None
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))
        act_hide = menu.addAction(
            make_wlpg_icon("filmstrip", 16),
            "Hide filmstrip\tCtrl+Shift+F",
        )
        act_hide.triggered.connect(self.close_requested.emit)
        act_reset_h = menu.addAction("Reset filmstrip height")
        act_reset_h.setEnabled(self.saved_filmstrip_height() != 96)
        act_reset_h.triggered.connect(lambda: self.set_saved_filmstrip_height(96))
        if not getattr(self, "_suppress_menu_exec", False):
            target = source_widget if source_widget is not None else self.filmstrip_view
            menu.exec(target.mapToGlobal(pos))
        return menu

    def _on_filmstrip_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        mid = self.filmstrip_model.media_id_at_row(index.row())
        if mid is not None:
            self.media_selected.emit(mid)

    def set_filmstrip_mode(self) -> None:
        already_filmstrip = self.stack.currentIndex() == 0 and self._hosted_tray is None
        self.clear_tray_widget()
        self.stack.setCurrentIndex(0)
        if hasattr(self, "_header"):
            self._header.setVisible(False)
        if not already_filmstrip:
            self.setMinimumHeight(92)
            self.setMaximumHeight(148)
            self._apply_saved_filmstrip_height()
            self._position_scroll_buttons()

    def set_tray_widget(self, widget: QWidget | None, title: str = "") -> None:
        self.clear_tray_widget()
        if widget is None:
            return
        self._hosted_tray = widget
        widget.setParent(self.page_tray)
        self.tray_layout.addWidget(widget)
        self.stack.setCurrentIndex(1)
        clean_title = (title or "").strip()
        has_title = bool(clean_title)
        if hasattr(self, "_header"):
            self._header.setVisible(has_title)
        self.lbl_title.setText(clean_title)
        self.lbl_count.setText("")
        self.btn_close.setVisible(False)
        if has_title:
            from PySide6.QtWidgets import QMainWindow

            self.tray_layout.setContentsMargins(6, 2, 6, 4)
            hint_h = max(0, int(widget.sizeHint().height()))
            target_h = max(128, min(176, (hint_h + 22 + 8 + 14) if hint_h > 0 else 138))
            self.setMinimumHeight(124)
            self.setMaximumHeight(184)
            mw = self.parentWidget()
            if isinstance(mw, QMainWindow):
                mw.resizeDocks([self], [target_h], Qt.Orientation.Vertical)
        else:
            self.tray_layout.setContentsMargins(0, 0, 0, 0)
            self.setMinimumHeight(92)
            self.setMaximumHeight(148)
            self._apply_saved_filmstrip_height()

    def clear_tray_widget(self) -> None:
        if self._hosted_tray is not None:
            self.tray_layout.removeWidget(self._hosted_tray)
            self._hosted_tray.setParent(None)
            self._hosted_tray = None

    def set_basket_widget(self, widget: QWidget | None) -> None:
        """Mount or replace the Page 2 Image Basket widget without touching Pages 0/1."""
        if widget is self._hosted_basket:
            return
        if self._hosted_basket is not None:
            self.basket_layout.removeWidget(self._hosted_basket)
            self._hosted_basket.setParent(None)
            self._hosted_basket = None
        if widget is None:
            return
        self._hosted_basket = widget
        widget.setParent(self.page_basket)
        self.basket_layout.addWidget(widget)
        if hasattr(widget, "apply_theme_mode"):
            widget.apply_theme_mode(self._theme_name)

    def set_basket_mode(self, height: int = 112) -> None:
        """Switch bottom dock to Page 2 (Image Basket) with slim bounds."""
        from PySide6.QtWidgets import QMainWindow

        self.stack.setCurrentIndex(2)
        if hasattr(self, "_header"):
            self._header.setVisible(False)
        self.btn_scroll_left.hide()
        self.btn_scroll_right.hide()
        target_h = max(104, min(160, int(height)))
        self.setMinimumHeight(104)
        self.setMaximumHeight(160)
        mw = self.parentWidget()
        if isinstance(mw, QMainWindow):
            mw.resizeDocks([self], [target_h], Qt.Orientation.Vertical)

    def set_dark_mode(self, is_dark: bool) -> None:
        self.apply_theme_mode("dark" if is_dark else "wlpg_aero")

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name or "wlpg_aero"
        tok = get_theme_tokens(self._theme_name)
        self.filmstrip_delegate.set_theme_name(self._theme_name)
        self.container.setStyleSheet(
            f"""
            QFrame#BottomDockContainer {{
                background-color: {tok.bg_surface};
                border-top: 1px solid {tok.border_subtle};
            }}
            QWidget#BottomDockHeader {{
                background-color: {tok.bg_card};
                border-bottom: 1px solid {tok.border_subtle};
            }}
            QWidget#BottomDockHeader QLabel {{
                color: {tok.text_primary};
                background: transparent;
            }}
            QPushButton#BottomDockCloseBtn {{
                border: none;
                background: transparent;
                color: {tok.text_secondary};
                font-weight: bold;
                border-radius: 3px;
            }}
            QPushButton#BottomDockCloseBtn:hover {{
                background-color: {tok.danger};
                color: {tok.text_on_accent};
            }}
            QWidget#FilmstripPage {{
                background-color: {tok.bg_surface};
                border: none;
            }}
            QListView#FilmstripListView {{
                background-color: {tok.bg_surface};
                border: none;
            }}
            QListView#FilmstripListView::viewport {{
                background-color: {tok.bg_surface};
            }}
            QWidget#BottomTrayHost {{
                background-color: {tok.bg_surface};
            }}
            QWidget#BottomBasketHost {{
                background-color: {tok.bg_surface};
            }}
            """
        )
        self.lbl_count.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
        if self._hosted_basket is not None and hasattr(self._hosted_basket, "apply_theme_mode"):
            self._hosted_basket.apply_theme_mode(self._theme_name)
        self.filmstrip_view.viewport().update()
