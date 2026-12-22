"""
Shared visual cover-card browser (CategoryGridView) for Places, Cameras, and Subjects.

Lazy-imported exclusively from src.ui.secondary_view_factory so cold boot stays clean.
Follows TimelineView's visual grammar: fluid 16:10 rounded cover cards with bottom
gradient scrim, face-aware crop centering, near-black frame skipping, continuous
zoom (160..442 px), themed headers/breadcrumbs/jump pills, async workers, and
right-click in-place cover cycling.
"""

from __future__ import annotations

import math
import os
import threading
from typing import Any

from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSettings,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QImageReader,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.subject_catalog import load_pinned_subject_keys, save_pinned_subject_keys
from src.db.category_cover_queries import (
    NO_CAMERA_KEY,
    get_camera_buckets,
    get_camera_cover_candidates,
    get_place_buckets,
    get_place_cover_candidates,
    get_subject_buckets_and_covers,
)
from src.db.timeline_queries import get_timeline_cover_face_boxes, get_timeline_media_paths
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, scrollbar_qss
from src.ui.timeline_view import (
    _DARK_COVER_LUMINANCE_THRESHOLD,
    _DECODE_H,
    _DECODE_W,
    _GRID_GAP,
    _blend_hex,
    _crop_cover_qimage,
    _mean_qimage_luminance,
    _strip_thumb_header,
)
from src.utils.paths import is_cloud_only_file

MIN_CARD_SIZE = 160
MAX_CARD_SIZE = 442
DEFAULT_CARD_SIZE = 220
_QUIET_BUCKET_THRESHOLD = 60
_COVER_SETTINGS_GROUP = "ui/category_covers"
_ZOOM_SETTINGS_KEY = "ui/category_grid_card_size"


def _compute_card_dims(viewport_w: int, card_w: int, gap: int = _GRID_GAP) -> tuple[int, int, int]:
    """Computes (cols, actual_w, actual_h) for a fluid 16:10 grid matching TimelineView."""
    avail = max(card_w, int(viewport_w) - 24)
    cols = max(1, (avail + gap) // (card_w + gap))
    actual_w = max(MIN_CARD_SIZE, (avail - gap * (cols - 1)) // cols)
    actual_h = max(100, round(actual_w * 10 / 16))
    return cols, actual_w, actual_h


class _CategoryCoverCard(QFrame):
    """Edge-to-edge 16:10 photo cover tile with gradient scrim and drop-shadowed caption."""

    clicked = Signal(dict)
    context_menu_requested = Signal(dict, QPoint)

    def __init__(
        self,
        bucket: dict[str, Any],
        tokens: ThemeTokens,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.bucket = dict(bucket)
        self._tokens = tokens
        self._pixmap: QPixmap | None = None
        self._scaled_cache: QPixmap | None = None
        self._scaled_cache_size: tuple[int, int] = (0, 0)
        self._hovered = False
        self._pinned = bool(bucket.get("is_pinned", False))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setObjectName("CategoryCoverCard")

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.update()

    def set_pinned(self, pinned: bool) -> None:
        self._pinned = bool(pinned)
        self.update()

    def set_cover_pixmap(self, pm: QPixmap | None) -> None:
        self._pixmap = pm
        self._scaled_cache = None
        self._scaled_cache_size = (0, 0)
        self.update()

    def enterEvent(self, event: Any) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.bucket)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        self.context_menu_requested.emit(self.bucket, event.globalPos())

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = self.rect()
        r = 8.0
        clip = QPainterPath()
        clip.addRoundedRect(rect.adjusted(0, 0, -1, -1), r, r)
        p.save()
        p.setClipPath(clip)

        # Base fill
        bg = QColor(self._tokens.bg_elevated if self._tokens.is_dark else "#e6eaef")
        p.fillRect(rect, bg)

        if self._pixmap is not None and not self._pixmap.isNull():
            sz_key = (rect.width(), rect.height())
            if self._scaled_cache is None or self._scaled_cache_size != sz_key:
                self._scaled_cache = self._pixmap.scaled(
                    rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._scaled_cache_size = sz_key
            scaled = self._scaled_cache
            sx = max(0, (scaled.width() - rect.width()) // 2)
            sy = max(0, (scaled.height() - rect.height()) // 2)
            p.drawPixmap(0, 0, scaled, sx, sy, rect.width(), rect.height())
        else:
            # Subtle themed placeholder glyph
            p.setPen(QColor(self._tokens.text_secondary))
            ph_font = QFont("Segoe UI", 18, QFont.Weight.DemiBold)
            p.setFont(ph_font)
            lbl = str(self.bucket.get("label") or "")[:2].upper()
            p.drawText(rect.adjusted(0, -10, 0, -10), Qt.AlignmentFlag.AlignCenter, lbl)

        # Bottom 34% gradient scrim (0 -> 150 -> 225 alpha)
        scrim_top = int(rect.height() * 0.66)
        grad = QLinearGradient(0, scrim_top, 0, rect.height())
        grad.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad.setColorAt(0.55, QColor(0, 0, 0, 150))
        grad.setColorAt(1.0, QColor(0, 0, 0, 225))
        p.fillRect(QRect(0, scrim_top, rect.width(), rect.height() - scrim_top), grad)

        # Title + count with 1 px drop shadow
        pad_x = 12
        title_font = QFont("Segoe UI", 10 if rect.width() < 210 else 11, QFont.Weight.DemiBold)
        sub_font = QFont("Segoe UI", 8 if rect.width() < 210 else 9)
        cnt = int(self.bucket.get("count") or 0)
        child_cnt = int(self.bucket.get("child_count") or 0)
        lvl = str(self.bucket.get("level") or "")
        sub_parts = [f"{cnt:,} {'item' if cnt == 1 else 'items'}"]
        if lvl == "country" and child_cnt > 1:
            sub_parts.append(f"{child_cnt} areas")
        elif lvl == "manufacturer" and child_cnt > 1:
            sub_parts.append(f"{child_cnt} models")
        sub_txt = " · ".join(sub_parts)
        title_txt = str(self.bucket.get("label") or "")

        text_w = max(40, rect.width() - pad_x * 2)
        p.setFont(sub_font)
        fm_sub = p.fontMetrics()
        sub_y = rect.height() - 10
        sub_elided = fm_sub.elidedText(sub_txt, Qt.TextElideMode.ElideRight, text_w)
        p.setPen(QColor(0, 0, 0, 200))
        p.drawText(pad_x + 1, sub_y + 1, sub_elided)
        p.setPen(QColor(235, 240, 245, 235))
        p.drawText(pad_x, sub_y, sub_elided)

        p.setFont(title_font)
        fm_title = p.fontMetrics()
        title_y = sub_y - fm_sub.height() - 1
        title_elided = fm_title.elidedText(title_txt, Qt.TextElideMode.ElideRight, text_w)
        p.setPen(QColor(0, 0, 0, 210))
        p.drawText(pad_x + 1, title_y + 1, title_elided)
        p.setPen(QColor(255, 255, 255))
        p.drawText(pad_x, title_y, title_elided)

        # Optional subtle pinned indicator on Subject cards
        if self._pinned:
            badge_rect = QRect(rect.width() - 56, 8, 48, 18)
            p.setBrush(QColor(0, 0, 0, 145))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(badge_rect, 9, 9)
            p.setPen(QColor(255, 255, 255, 235))
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "Pinned")

        p.restore()

        # Border / hover highlight
        pen_col = QColor(self._tokens.accent if self._hovered else self._tokens.border_subtle)
        if not self._hovered:
            pen_col.setAlpha(150 if self._tokens.is_dark else 120)
        p.setPen(QPen(pen_col, 2.0 if self._hovered else 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), r, r)
        p.end()


class _LoadDataSig(QObject):
    ready = Signal(int, list, dict, bool)  # gen, buckets, covers, semantic_unavailable


class _LoadDataWorker(QRunnable):
    def __init__(
        self,
        gen: int,
        engine: Any,
        repo: Any,
        semantic_repo: Any,
        semantic_engine: Any,
        state: dict[str, Any],
        include_private: bool,
        sig: _LoadDataSig,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._engine = engine
        self._repo = repo
        self._sem_repo = semantic_repo
        self._sem_engine = semantic_engine
        self._state = dict(state)
        self._include_private = bool(include_private)
        self._sig = sig

    def run(self) -> None:
        buckets: list[dict[str, Any]] = []
        covers: dict[str, list[int]] = {}
        sem_unavail = False
        try:
            mode = str(self._state.get("mode") or "places")
            if mode == "places":
                c = self._state.get("country")
                s = self._state.get("state")
                buckets = get_place_buckets(
                    self._repo, country=c, state=s, include_private=self._include_private
                )
                covers = get_place_cover_candidates(
                    self._repo,
                    buckets,
                    country=c,
                    state=s,
                    per_bucket_limit=8,
                    include_private=self._include_private,
                )
            elif mode == "cameras":
                mfr = self._state.get("manufacturer")
                buckets = get_camera_buckets(
                    self._repo, manufacturer=mfr, include_private=self._include_private
                )
                covers = get_camera_cover_candidates(
                    self._repo,
                    buckets,
                    manufacturer=mfr,
                    per_bucket_limit=8,
                    include_private=self._include_private,
                )
            elif mode == "subjects":
                if self._sem_repo is None or self._sem_engine is None:
                    sem_unavail = True
                else:
                    try:
                        avail = bool(self._sem_engine.is_available())
                        has_idx = int(self._sem_repo.count_indexed()) > 0
                        if not avail and not has_idx:
                            sem_unavail = True
                    except Exception:
                        sem_unavail = True
                if not sem_unavail:
                    buckets, covers = get_subject_buckets_and_covers(
                        self._repo,
                        self._sem_repo,
                        self._sem_engine,
                        per_subject_limit=8,
                        include_private=self._include_private,
                    )
        except Exception:
            pass
        finally:
            try:
                self._engine.close_thread_connections()
            except Exception:
                pass
        try:
            self._sig.ready.emit(self._gen, buckets, covers, sem_unavail)
        except RuntimeError:
            pass


class _CoverDecodeSig(QObject):
    ready = Signal(int, str, QImage, int)  # gen, bucket_key, image, chosen_media_id


class _CoverDecodeWorker(QRunnable):
    """Decodes 384x240 cover image for one bucket with near-black skipping and face-aware crop."""

    def __init__(
        self,
        gen: int,
        engine: Any,
        repo: Any,
        thumb_repo: Any,
        bucket_key: str,
        candidates: list[int],
        cancel_event: threading.Event,
        sig: _CoverDecodeSig,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._engine = engine
        self._repo = repo
        self._thumb_repo = thumb_repo
        self._bucket_key = bucket_key
        self._candidates = list(candidates)
        self._cancel = cancel_event
        self._sig = sig

    def run(self) -> None:
        chosen_img = QImage()
        chosen_mid = 0
        try:
            if self._cancel.is_set() or not self._candidates:
                return
            face_map = get_timeline_cover_face_boxes(self._repo, self._candidates)
            path_map = get_timeline_media_paths(self._repo, self._candidates)

            fallback_img = QImage()
            fallback_mid = 0
            for mid in self._candidates:
                if self._cancel.is_set():
                    return
                img = self._load_cached_or_disk(mid)
                if img.isNull():
                    continue
                cropped = _crop_cover_qimage(img, _DECODE_W, _DECODE_H, face_map.get(mid))
                if cropped.isNull():
                    continue
                if fallback_img.isNull():
                    fallback_img = cropped
                    fallback_mid = mid
                if _mean_qimage_luminance(cropped) >= _DARK_COVER_LUMINANCE_THRESHOLD:
                    chosen_img = cropped
                    chosen_mid = mid
                    break
            if chosen_img.isNull():
                chosen_img = fallback_img
                chosen_mid = fallback_mid
            # Suppress unused variable warning for path_map if cached
            _ = path_map
        except Exception:
            pass
        finally:
            try:
                self._engine.close_thread_connections()
            except Exception:
                pass
        try:
            self._sig.ready.emit(self._gen, self._bucket_key, chosen_img, chosen_mid)
        except RuntimeError:
            pass

    def _load_cached_or_disk(self, media_id: int) -> QImage:
        # Try cached thumbnail blob first
        try:
            if self._thumb_repo is not None:
                blob = self._thumb_repo.get_thumbnail_blob(media_id)
                if blob:
                    raw = _strip_thumb_header(bytes(blob))
                    img = QImage.fromData(raw)
                    if not img.isNull():
                        return img
        except Exception:
            pass

        # Fallback: decode from disk (skip offline & OneDrive cloud-only placeholders)
        try:
            pmap = get_timeline_media_paths(self._repo, [media_id])
            info = pmap.get(media_id)
            if not info:
                return QImage()
            fpath, is_offline = info
            if is_offline or not fpath or not os.path.isfile(fpath):
                return QImage()
            if is_cloud_only_file(fpath):
                return QImage()
            st = os.stat(fpath)
            reader = QImageReader(fpath)
            reader.setAutoTransform(True)
            sz = reader.size()
            if sz.isValid() and sz.width() > 0 and sz.height() > 0:
                scale = max(_DECODE_W / sz.width(), _DECODE_H / sz.height())
                if scale < 1.0:
                    reader.setScaledSize(sz * scale)
            img = reader.read()
            if img.isNull():
                return QImage()
            # Persist compact JPEG thumbnail if thumb_repo available
            if self._thumb_repo is not None and hasattr(self._thumb_repo, "put_thumbnail"):
                buf = QBuffer()
                if buf.open(QIODevice.OpenModeFlag.WriteOnly):
                    img.save(buf, "JPEG", 82)
                    try:
                        self._thumb_repo.put_thumbnail(media_id, bytes(buf.data()), int(st.st_mtime))
                    except Exception:
                        pass
            return img
        except Exception:
            return QImage()


class CategoryGridView(QWidget):
    """Shared visual cover-card browser for Places, Cameras, and Subjects."""

    MIN_CARD_SIZE = MIN_CARD_SIZE
    MAX_CARD_SIZE = MAX_CARD_SIZE
    DEFAULT_CARD_SIZE = DEFAULT_CARD_SIZE

    state_changed = Signal(dict)
    drill_to_gallery_requested = Signal(dict)
    open_map_requested = Signal(dict)
    customize_subjects_requested = Signal()
    subjects_pins_changed = Signal()
    install_semantic_requested = Signal()
    card_size_changed = Signal(int)
    data_loaded = Signal()

    def __init__(
        self,
        engine: Any,
        catalog_repo: Any,
        thumb_repo: Any,
        parent: QWidget | None = None,
        *,
        semantic_repo: Any = None,
        semantic_engine: Any = None,
        theme_name: str = "wlpg_aero",
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._repo = catalog_repo
        self._thumb_repo = thumb_repo
        self._sem_repo = semantic_repo
        self._sem_engine = semantic_engine
        self._tokens: ThemeTokens = get_theme_tokens(theme_name)

        self._state: dict[str, Any] = {"mode": "places", "country": None, "state": None, "manufacturer": None}
        self._buckets: list[dict[str, Any]] = []
        self._covers: dict[str, list[int]] = {}
        self._cover_pixmaps: dict[str, QPixmap] = {}
        self._cards: dict[str, _CategoryCoverCard] = {}
        self._section_entries: list[tuple[QWidget, QGridLayout, list[_CategoryCoverCard]]] = []
        self._section_headers: dict[str, QLabel] = {}
        self._jump_pills: dict[str, QPushButton] = {}
        self._semantic_unavailable = False
        self._load_gen = 0
        self._cancel_event = threading.Event()
        self._active_sigs: list[QObject] = []
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(min(4, max(2, (os.cpu_count() or 2) // 2)))

        settings = QSettings()
        try:
            saved_sz = int(settings.value(_ZOOM_SETTINGS_KEY, DEFAULT_CARD_SIZE))
        except Exception:
            saved_sz = DEFAULT_CARD_SIZE
        self._card_size = max(MIN_CARD_SIZE, min(MAX_CARD_SIZE, saved_sz))

        self._build_ui()
        self.apply_theme(theme_name)

    def set_semantic_services(self, semantic_repo: Any, semantic_engine: Any) -> None:
        self._sem_repo = semantic_repo
        self._sem_engine = semantic_engine

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        self.header_frame = QFrame(self)
        self.header_frame.setObjectName("CategoryHeaderBar")
        hdr = QHBoxLayout(self.header_frame)
        hdr.setContentsMargins(18, 12, 18, 10)
        hdr.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        self.breadcrumb_row = QHBoxLayout()
        self.breadcrumb_row.setContentsMargins(0, 0, 0, 0)
        self.breadcrumb_row.setSpacing(4)
        title_col.addLayout(self.breadcrumb_row)

        self.lbl_subtitle = QLabel("", self.header_frame)
        self.lbl_subtitle.setObjectName("CategorySubtitle")
        title_col.addWidget(self.lbl_subtitle)
        hdr.addLayout(title_col, 1)

        self.btn_view_all = QPushButton("View all items", self.header_frame)
        self.btn_view_all.setObjectName("CategoryActionBtn")
        self.btn_view_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_all.clicked.connect(self._on_view_all_clicked)
        self.btn_view_all.hide()
        hdr.addWidget(self.btn_view_all)

        self.btn_open_map = QPushButton("Open on World Map", self.header_frame)
        self.btn_open_map.setObjectName("CategoryGhostBtn")
        self.btn_open_map.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_map.clicked.connect(lambda: self.open_map_requested.emit(dict(self._state)))
        self.btn_open_map.hide()
        hdr.addWidget(self.btn_open_map)

        self.btn_custom_subject = QPushButton("+ Custom subject…", self.header_frame)
        self.btn_custom_subject.setObjectName("CategoryActionBtn")
        self.btn_custom_subject.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_custom_subject.clicked.connect(self.customize_subjects_requested.emit)
        self.btn_custom_subject.hide()
        hdr.addWidget(self.btn_custom_subject)

        root.addWidget(self.header_frame)

        # Jump pills row (Subjects mode)
        self.pills_bar = QFrame(self)
        self.pills_bar.setObjectName("CategoryPillsBar")
        self.pills_layout = QHBoxLayout(self.pills_bar)
        self.pills_layout.setContentsMargins(18, 6, 18, 6)
        self.pills_layout.setSpacing(6)
        self.pills_layout.addStretch(1)
        self.pills_bar.hide()
        root.addWidget(self.pills_bar)

        # Scrollable grid area
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("CategoryScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.viewport().installEventFilter(self)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._sync_active_jump_pill)

        self.content_widget = QWidget(self.scroll_area)
        self.content_widget.setObjectName("CategoryContent")
        self.content_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(16, 14, 16, 20)
        self.content_layout.setSpacing(14)
        self.content_layout.addStretch(1)
        self.scroll_area.setWidget(self.content_widget)
        root.addWidget(self.scroll_area, 1)

        # Empty state overlay inside scroll area stack
        self.empty_frame = QFrame(self)
        self.empty_frame.setObjectName("CategoryEmptyFrame")
        ev = QVBoxLayout(self.empty_frame)
        ev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ev.setSpacing(10)
        self.lbl_empty_title = QLabel("", self.empty_frame)
        self.lbl_empty_title.setObjectName("CategoryEmptyTitle")
        self.lbl_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_body = QLabel("", self.empty_frame)
        self.lbl_empty_body.setObjectName("CategoryEmptyBody")
        self.lbl_empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_body.setWordWrap(True)
        self.lbl_empty_body.setMaximumWidth(460)
        self.btn_install_semantic = QPushButton("Install Semantic Search…", self.empty_frame)
        self.btn_install_semantic.setObjectName("CategoryActionBtn")
        self.btn_install_semantic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install_semantic.clicked.connect(self.install_semantic_requested.emit)
        self.btn_install_semantic.hide()
        ev.addWidget(self.lbl_empty_title)
        ev.addWidget(self.lbl_empty_body)
        ev.addWidget(self.btn_install_semantic, 0, Qt.AlignmentFlag.AlignCenter)
        self.empty_frame.hide()
        root.addWidget(self.empty_frame, 1)

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def apply_theme_mode(self, theme_name: str) -> None:
        self.apply_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        self._tokens = tok
        hover_bg = _blend_hex(tok.bg_elevated, tok.accent, 0.14 if tok.is_dark else 0.08)
        pill_active_bg = tok.accent
        pill_active_fg = tok.text_on_accent
        self.setStyleSheet(
            f"QWidget#CategoryContent, QFrame#CategoryEmptyFrame {{ background: {tok.bg_surface}; }}"
            f"QScrollArea#CategoryScrollArea {{ background: {tok.bg_surface}; border: none; }}"
            f"QFrame#CategoryHeaderBar {{ background: {tok.bg_header}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QFrame#CategoryPillsBar {{ background: {tok.bg_elevated}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QLabel#CategorySubtitle {{ color: {tok.text_secondary}; font-size: 9pt; }}"
            f"QLabel#CategorySectionTitle {{ color: {tok.text_primary}; font-size: 11pt; font-weight: 600; }}"
            f"QLabel#CategoryEmptyTitle {{ color: {tok.text_primary}; font-size: 13pt; font-weight: 600; }}"
            f"QLabel#CategoryEmptyBody {{ color: {tok.text_secondary}; font-size: 10pt; }}"
            f"QPushButton#CategoryBreadcrumb {{ background: transparent; border: none; color: {tok.text_secondary}; font-size: 12pt; font-weight: 600; padding: 2px 4px; }}"
            f"QPushButton#CategoryBreadcrumb:hover {{ color: {tok.accent}; }}"
            f"QPushButton#CategoryBreadcrumbCurrent {{ background: transparent; border: none; color: {tok.text_primary}; font-size: 12pt; font-weight: 600; padding: 2px 4px; }}"
            f"QPushButton#CategoryActionBtn {{ background: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; border-radius: 5px; color: {tok.text_primary}; padding: 4px 10px; font-size: 9pt; }}"
            f"QPushButton#CategoryActionBtn:hover {{ background: {hover_bg}; border-color: {tok.accent}; }}"
            f"QPushButton#CategoryGhostBtn {{ background: transparent; border: 1px solid transparent; border-radius: 5px; color: {tok.accent}; padding: 4px 8px; font-size: 9pt; }}"
            f"QPushButton#CategoryGhostBtn:hover {{ background: {hover_bg}; border-color: {tok.border_subtle}; }}"
            f"QPushButton#CategoryJumpPill {{ background: {tok.bg_surface}; border: 1px solid {tok.border_subtle}; border-radius: 11px; color: {tok.text_secondary}; padding: 2px 10px; font-size: 8.5pt; }}"
            f"QPushButton#CategoryJumpPill:hover {{ border-color: {tok.accent}; color: {tok.text_primary}; }}"
            f"QPushButton#CategoryJumpPill[active=\"true\"] {{ background: {pill_active_bg}; border-color: {pill_active_bg}; color: {pill_active_fg}; }}"
            + scrollbar_qss(is_dark=tok.is_dark, theme_name=tok.name)
        )
        for card in self._cards.values():
            card.set_tokens(tok)

    # ------------------------------------------------------------------
    # Public State & Zoom API
    # ------------------------------------------------------------------

    def current_state(self) -> dict[str, Any]:
        return dict(self._state)

    def current_mode(self) -> str:
        return str(self._state.get("mode") or "places")

    def bucket_count(self) -> int:
        return len(self._buckets)

    def total_item_count(self) -> int:
        return sum(int(b.get("count") or 0) for b in self._buckets)

    def card_size(self) -> int:
        return self._card_size

    def set_card_size(self, size_px: int) -> None:
        clamped = max(MIN_CARD_SIZE, min(MAX_CARD_SIZE, int(size_px)))
        if clamped == self._card_size:
            return
        self._card_size = clamped
        QSettings().setValue(_ZOOM_SETTINGS_KEY, clamped)
        self._relayout_responsive_grid()
        self.card_size_changed.emit(clamped)

    def set_view_state(self, state: dict[str, Any], *, emit_state: bool = False, sync_load: bool = False) -> None:
        new_state = {
            "mode": str(state.get("mode") or "places"),
            "country": state.get("country") or None,
            "state": state.get("state") or None,
            "manufacturer": state.get("manufacturer") or None,
        }
        self._state = new_state
        self._rebuild_header()
        if emit_state:
            self.state_changed.emit(dict(self._state))
        self.reload(sync=sync_load)

    def step_up(self) -> bool:
        """Steps up one drill-down level; returns False if already at Level 0."""
        mode = self.current_mode()
        if mode == "places":
            if self._state.get("state"):
                self.set_view_state({"mode": "places", "country": self._state.get("country")}, emit_state=True)
                return True
            if self._state.get("country"):
                self.set_view_state({"mode": "places"}, emit_state=True)
                return True
        elif mode == "cameras":
            if self._state.get("manufacturer"):
                self.set_view_state({"mode": "cameras"}, emit_state=True)
                return True
        return False

    def shutdown_workers(self) -> None:
        self._cancel_event.set()
        self._pool.waitForDone(1500)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if obj is self.scroll_area.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = 24 if event.angleDelta().y() > 0 else -24
                self.set_card_size(self._card_size + delta)
                return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self._section_entries:
            self._relayout_responsive_grid()

    def _relayout_responsive_grid(self) -> None:
        if not self._section_entries:
            return
        cols, card_w, card_h = _compute_card_dims(self.scroll_area.viewport().width() or 920, self._card_size)
        card_h = max(100, int(round(card_w * 10 / 16)))
        for grid_host, grid, cards in self._section_entries:
            old_rows = grid.rowCount()
            old_cols = grid.columnCount()
            while grid.count() > 0:
                grid.takeAt(0)
            for r in range(old_rows):
                grid.setRowMinimumHeight(r, 0)
                grid.setRowStretch(r, 0)
            for c in range(old_cols):
                grid.setColumnStretch(c, 0)
            for idx, card in enumerate(cards):
                card.setFixedSize(card_w, card_h)
                grid.addWidget(card, idx // cols, idx % cols, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            rows = max(1, math.ceil(len(cards) / cols)) if cards else 0
            host_h = rows * card_h + max(0, rows - 1) * _GRID_GAP
            grid_host.setFixedHeight(host_h)
            grid.invalidate()
            grid_host.updateGeometry()
        self.content_layout.invalidate()
        self.content_widget.adjustSize()
        self.content_widget.updateGeometry()

    # ------------------------------------------------------------------
    # Data Loading
    # ------------------------------------------------------------------

    def reload(self, *, sync: bool = False) -> None:
        self._load_gen += 1
        gen = self._load_gen
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        include_private = bool(getattr(self._repo, "include_private", False))

        if sync:
            buckets, covers, sem_unavail = self._load_sync(include_private)
            self._on_data_ready(gen, buckets, covers, sem_unavail)
            return

        sig = _LoadDataSig(self)
        self._active_sigs.append(sig)
        sig.ready.connect(self._on_data_ready)
        worker = _LoadDataWorker(
            gen,
            self._engine,
            self._repo,
            self._sem_repo,
            self._sem_engine,
            self._state,
            include_private,
            sig,
        )
        self._pool.start(worker)

    def _load_sync(self, include_private: bool) -> tuple[list[dict[str, Any]], dict[str, list[int]], bool]:
        mode = self.current_mode()
        if mode == "places":
            c, s = self._state.get("country"), self._state.get("state")
            buckets = get_place_buckets(self._repo, country=c, state=s, include_private=include_private)
            covers = get_place_cover_candidates(self._repo, buckets, country=c, state=s, per_bucket_limit=8, include_private=include_private)
            return buckets, covers, False
        if mode == "cameras":
            mfr = self._state.get("manufacturer")
            buckets = get_camera_buckets(self._repo, manufacturer=mfr, include_private=include_private)
            covers = get_camera_cover_candidates(self._repo, buckets, manufacturer=mfr, per_bucket_limit=8, include_private=include_private)
            return buckets, covers, False
        if self._sem_repo is None or self._sem_engine is None:
            return [], {}, True
        try:
            if not self._sem_engine.is_available() and int(self._sem_repo.count_indexed()) <= 0:
                return [], {}, True
        except Exception:
            return [], {}, True
        b, cov = get_subject_buckets_and_covers(
            self._repo, self._sem_repo, self._sem_engine, per_subject_limit=8, include_private=include_private
        )
        return b, cov, False

    def _on_data_ready(self, gen: int, buckets: list[dict[str, Any]], covers: dict[str, list[int]], sem_unavail: bool) -> None:
        sender = self.sender()
        if sender in self._active_sigs:
            self._active_sigs.remove(sender)
            sender.deleteLater()
        if gen != self._load_gen:
            return
        self._buckets = list(buckets)
        self._covers = dict(covers)
        self._semantic_unavailable = bool(sem_unavail)
        self._rebuild_header()
        self._rebuild_cards_grid()
        self._queue_cover_decodes(gen)
        self.data_loaded.emit()

    # ------------------------------------------------------------------
    # Header & Breadcrumbs
    # ------------------------------------------------------------------

    def _rebuild_header(self) -> None:
        while self.breadcrumb_row.count():
            item = self.breadcrumb_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        mode = self.current_mode()
        crumbs: list[tuple[str, dict[str, Any]]] = []
        if mode == "places":
            crumbs.append(("Places", {"mode": "places"}))
            if self._state.get("country"):
                crumbs.append((str(self._state["country"]), {"mode": "places", "country": self._state["country"]}))
            if self._state.get("state"):
                crumbs.append(
                    (
                        str(self._state["state"]),
                        {"mode": "places", "country": self._state.get("country"), "state": self._state["state"]},
                    )
                )
        elif mode == "cameras":
            crumbs.append(("Cameras", {"mode": "cameras"}))
            if self._state.get("manufacturer"):
                crumbs.append((str(self._state["manufacturer"]), {"mode": "cameras", "manufacturer": self._state["manufacturer"]}))
        else:
            crumbs.append(("Subjects", {"mode": "subjects"}))

        for i, (label, target_state) in enumerate(crumbs):
            is_last = i == len(crumbs) - 1
            if i > 0:
                sep = QLabel("›", self.header_frame)
                sep.setStyleSheet(f"color: {self._tokens.text_secondary}; font-size: 12pt;")
                self.breadcrumb_row.addWidget(sep)
            btn = QPushButton(label, self.header_frame)
            btn.setObjectName("CategoryBreadcrumbCurrent" if is_last else "CategoryBreadcrumb")
            btn.setCursor(Qt.CursorShape.ArrowCursor if is_last else Qt.CursorShape.PointingHandCursor)
            if not is_last:
                btn.clicked.connect(lambda _=False, st=target_state: self.set_view_state(st, emit_state=True))
            self.breadcrumb_row.addWidget(btn)
        self.breadcrumb_row.addStretch(1)

        total = self.total_item_count()
        n = len(self._buckets)
        is_drill = bool(self._state.get("country") or self._state.get("state") or self._state.get("manufacturer"))
        self.btn_view_all.setVisible(is_drill and total > 0)
        if is_drill and total > 0:
            self.btn_view_all.setText(f"View all {total:,} items")
        self.btn_open_map.setVisible(mode == "places")
        self.btn_custom_subject.setVisible(mode == "subjects")

        if self._semantic_unavailable and mode == "subjects":
            self.lbl_subtitle.setText("Semantic Search add-on not installed")
        elif n == 0:
            self.lbl_subtitle.setText("No matching items found")
        else:
            nouns = {
                "places": "locations",
                "cameras": "models" if self._state.get("manufacturer") else "manufacturers",
                "subjects": "subjects",
            }
            self.lbl_subtitle.setText(f"{n:,} {nouns.get(mode, 'groups')} · {total:,} {'item' if total == 1 else 'items'}")

    # ------------------------------------------------------------------
    # Grid Rendering & Jump Pills
    # ------------------------------------------------------------------

    def _clear_layout_widgets(self, layout: QVBoxLayout | QHBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            sub = item.layout()
            if sub is not None:
                self._clear_layout_widgets(sub)  # type: ignore[arg-type]

    def _rebuild_cards_grid(self) -> None:
        self._cards.clear()
        self._section_entries.clear()
        self._section_headers.clear()
        self._jump_pills.clear()
        self._clear_layout_widgets(self.content_layout)
        self._clear_layout_widgets(self.pills_layout)

        mode = self.current_mode()
        if not self._buckets:
            self.scroll_area.hide()
            self.pills_bar.hide()
            self.empty_frame.show()
            if mode == "subjects" and self._semantic_unavailable:
                self.lbl_empty_title.setText("Semantic Search is not installed")
                self.lbl_empty_body.setText(
                    "Install the optional Semantic Search add-on to browse your library visually across 100 built-in and custom subjects."
                )
                self.btn_install_semantic.show()
            elif mode == "places":
                self.lbl_empty_title.setText("No geotagged photos yet")
                self.lbl_empty_body.setText("Add GPS locations to photos or scan folders containing geotagged media to browse by place.")
                self.btn_install_semantic.hide()
            elif mode == "cameras":
                self.lbl_empty_title.setText("No camera records found")
                self.lbl_empty_body.setText("Scan folders with photo or video files to group your library by camera manufacturer and model.")
                self.btn_install_semantic.hide()
            else:
                self.lbl_empty_title.setText("No subject matches yet")
                self.lbl_empty_body.setText("Index your library with Semantic Search to populate subject cards.")
                self.btn_install_semantic.hide()
            return

        self.empty_frame.hide()
        self.scroll_area.show()

        pinned_keys = set(load_pinned_subject_keys()) if mode == "subjects" else set()
        cols, actual_w, actual_h = _compute_card_dims(self.scroll_area.viewport().width() or 920, self._card_size)

        if mode == "subjects":
            grouped: list[tuple[str, list[dict[str, Any]]]] = []
            cur_cat: str | None = None
            cur_list: list[dict[str, Any]] = []
            for b in self._buckets:
                cat = str(b.get("category") or "Other")
                if cat != cur_cat:
                    if cur_cat is not None:
                        grouped.append((cur_cat, cur_list))
                    cur_cat = cat
                    cur_list = [b]
                else:
                    cur_list.append(b)
            if cur_cat is not None:
                grouped.append((cur_cat, cur_list))

            self.pills_bar.setVisible(len(grouped) > 1)
            for idx, (cat, items) in enumerate(grouped):
                pill = QPushButton(cat.replace("&", "&&"), self.pills_bar)
                pill.setObjectName("CategoryJumpPill")
                pill.setProperty("active", "true" if idx == 0 else "false")
                pill.setCursor(Qt.CursorShape.PointingHandCursor)
                pill.clicked.connect(lambda _=False, c=cat: self._scroll_to_category(c))
                self.pills_layout.addWidget(pill)
                self._jump_pills[cat] = pill

                hdr_lbl = QLabel(f"{cat} ({len(items)})", self.content_widget)
                hdr_lbl.setObjectName("CategorySectionTitle")
                self.content_layout.addWidget(hdr_lbl)
                self._section_headers[cat] = hdr_lbl
                self._add_card_grid(items, cols, actual_w, actual_h, pinned_keys)
            self.pills_layout.addStretch(1)
        else:
            self.pills_bar.hide()
            self._add_card_grid(self._buckets, cols, actual_w, actual_h, pinned_keys)

        self.content_layout.addStretch(1)

    def _add_card_grid(
        self,
        items: list[dict[str, Any]],
        cols: int,
        card_w: int,
        card_h: int,
        pinned_keys: set[str],
    ) -> None:
        card_h = max(100, int(round(card_w * 10 / 16)))
        grid_host = QWidget(self.content_widget)
        grid_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(_GRID_GAP)
        grid.setVerticalSpacing(_GRID_GAP)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        cards_list: list[_CategoryCoverCard] = []
        for idx, b in enumerate(items):
            key = str(b["key"])
            card_b = dict(b)
            card_b["is_pinned"] = key in pinned_keys
            card = _CategoryCoverCard(card_b, self._tokens, grid_host)
            card.setFixedSize(card_w, card_h)
            pm = self._cover_pixmaps.get(self._cover_cache_key(key))
            if pm is not None:
                card.set_cover_pixmap(pm)
            card.clicked.connect(self._on_card_clicked)
            card.context_menu_requested.connect(self._on_card_context_menu)
            grid.addWidget(card, idx // cols, idx % cols, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            self._cards[key] = card
            cards_list.append(card)
        rows = max(1, math.ceil(len(cards_list) / cols)) if cards_list else 0
        grid_host.setFixedHeight(rows * card_h + max(0, rows - 1) * _GRID_GAP)
        self._section_entries.append((grid_host, grid, cards_list))
        self.content_layout.addWidget(grid_host)

    def _scroll_to_category(self, category: str) -> None:
        hdr = self._section_headers.get(category)
        if hdr is None:
            return
        self.scroll_area.verticalScrollBar().setValue(max(0, hdr.pos().y() - 8))
        self._highlight_jump_pill(category)

    def _sync_active_jump_pill(self, value: int) -> None:
        if not self._section_headers or not self._jump_pills:
            return
        active_cat = next(iter(self._section_headers.keys()))
        for cat, hdr in self._section_headers.items():
            if hdr.pos().y() <= value + 36:
                active_cat = cat
        self._highlight_jump_pill(active_cat)

    def _highlight_jump_pill(self, active_cat: str) -> None:
        for cat, pill in self._jump_pills.items():
            want = "true" if cat == active_cat else "false"
            if pill.property("active") != want:
                pill.setProperty("active", want)
                pill.style().unpolish(pill)
                pill.style().polish(pill)

    # ------------------------------------------------------------------
    # Covers (Async Decode + In-Place Cycling)
    # ------------------------------------------------------------------

    def _cover_cache_key(self, bucket_key: str) -> str:
        return f"{self.current_mode()}:{bucket_key}"

    def _cover_setting_key(self, bucket_key: str) -> str:
        return f"{_COVER_SETTINGS_GROUP}/{self.current_mode()}:{bucket_key}"

    def _ordered_candidates(self, bucket_key: str) -> list[int]:
        cands = list(self._covers.get(bucket_key) or ())
        if not cands:
            return []
        saved = QSettings().value(self._cover_setting_key(bucket_key))
        if saved is not None:
            try:
                saved_id = int(saved)
                if saved_id in cands:
                    return [saved_id] + [m for m in cands if m != saved_id]
            except Exception:
                pass
        return cands

    def _queue_cover_decodes(self, gen: int) -> None:
        for b in self._buckets:
            key = str(b["key"])
            cands = self._ordered_candidates(key)
            if not cands:
                continue
            self._decode_one_cover(gen, key, cands)

    def _decode_one_cover(self, gen: int, bucket_key: str, cands: list[int]) -> None:
        sig = _CoverDecodeSig(self)
        self._active_sigs.append(sig)
        sig.ready.connect(self._on_cover_ready)
        worker = _CoverDecodeWorker(
            gen,
            self._engine,
            self._repo,
            self._thumb_repo,
            bucket_key,
            cands,
            self._cancel_event,
            sig,
        )
        self._pool.start(worker)

    def _on_cover_ready(self, gen: int, bucket_key: str, img: QImage, _chosen_mid: int) -> None:
        sender = self.sender()
        if sender in self._active_sigs:
            self._active_sigs.remove(sender)
            sender.deleteLater()
        if gen != self._load_gen or img.isNull():
            return
        pm = QPixmap.fromImage(img)
        self._cover_pixmaps[self._cover_cache_key(bucket_key)] = pm
        card = self._cards.get(bucket_key)
        if card is not None:
            card.set_cover_pixmap(pm)

    def cycle_bucket_cover(self, bucket_key: str) -> int | None:
        """Cycles to the next cover candidate for bucket_key in place without full reload."""
        cands = list(self._covers.get(bucket_key) or ())
        if len(cands) <= 1:
            return cands[0] if cands else None
        skey = self._cover_setting_key(bucket_key)
        settings = QSettings()
        cur_val = settings.value(skey)
        try:
            idx = cands.index(int(cur_val)) if cur_val is not None else 0
        except Exception:
            idx = 0
        nxt_id = cands[(idx + 1) % len(cands)]
        settings.setValue(skey, nxt_id)
        reordered = [nxt_id] + [m for m in cands if m != nxt_id]
        self._decode_one_cover(self._load_gen, bucket_key, reordered)
        return nxt_id

    def reset_bucket_cover(self, bucket_key: str) -> None:
        """Clears any custom cover override for bucket_key and re-decodes default cover."""
        QSettings().remove(self._cover_setting_key(bucket_key))
        cands = list(self._covers.get(bucket_key) or ())
        if cands:
            self._decode_one_cover(self._load_gen, bucket_key, cands)

    # ------------------------------------------------------------------
    # Click & Context Menu Handlers
    # ------------------------------------------------------------------

    def _on_card_clicked(self, bucket: dict[str, Any]) -> None:
        mode = self.current_mode()
        lvl = str(bucket.get("level") or "")
        cnt = int(bucket.get("count") or 0)
        child_cnt = int(bucket.get("child_count") or 0)
        is_quiet_or_single = cnt <= _QUIET_BUCKET_THRESHOLD or child_cnt <= 1

        if mode == "places":
            if lvl == "city" or is_quiet_or_single:
                self.drill_to_gallery_requested.emit(
                    {
                        "mode": "places",
                        "country": str(bucket.get("country") or ""),
                        "state": str(bucket.get("state") or ""),
                        "city": str(bucket.get("city") or ""),
                    }
                )
            elif lvl == "country":
                self.set_view_state({"mode": "places", "country": str(bucket["country"])}, emit_state=True)
            elif lvl == "state":
                self.set_view_state(
                    {"mode": "places", "country": str(bucket["country"]), "state": str(bucket["state"])},
                    emit_state=True,
                )
            return

        if mode == "cameras":
            if lvl == "model" or is_quiet_or_single:
                cams = list(bucket.get("camera_models") or ())
                if not cams and bucket.get("key") == NO_CAMERA_KEY:
                    cams = [NO_CAMERA_KEY]
                self.drill_to_gallery_requested.emit(
                    {
                        "mode": "cameras",
                        "manufacturer": str(bucket.get("manufacturer") or ""),
                        "camera_models": cams,
                        "label": str(bucket.get("label") or ""),
                    }
                )
            else:
                self.set_view_state({"mode": "cameras", "manufacturer": str(bucket["manufacturer"])}, emit_state=True)
            return

        # Subjects
        self.drill_to_gallery_requested.emit(
            {
                "mode": "subjects",
                "subject_key": str(bucket["key"]),
                "label": str(bucket.get("label") or bucket["key"]),
            }
        )

    def _on_view_all_clicked(self) -> None:
        mode = self.current_mode()
        if mode == "places":
            self.drill_to_gallery_requested.emit(
                {
                    "mode": "places",
                    "country": str(self._state.get("country") or ""),
                    "state": str(self._state.get("state") or ""),
                    "city": "",
                }
            )
        elif mode == "cameras":
            all_models: list[str] = []
            for b in self._buckets:
                for m in b.get("camera_models") or ():
                    if m not in all_models:
                        all_models.append(str(m))
            self.drill_to_gallery_requested.emit(
                {
                    "mode": "cameras",
                    "manufacturer": str(self._state.get("manufacturer") or ""),
                    "camera_models": all_models,
                    "label": str(self._state.get("manufacturer") or ""),
                }
            )

    def _on_card_context_menu(self, bucket: dict[str, Any], global_pos: QPoint) -> None:
        key = str(bucket["key"])
        menu = QMenu(self)
        menu.addAction("Open in Gallery", lambda: self._open_bucket_in_gallery(bucket))
        cands = list(self._covers.get(key) or ())
        if len(cands) > 1:
            menu.addAction("Next cover photo", lambda: self.cycle_bucket_cover(key))
        menu.addAction("Reset cover", lambda: self.reset_bucket_cover(key))

        if self.current_mode() == "subjects":
            menu.addSeparator()
            pinned = load_pinned_subject_keys()
            is_pinned = key in pinned
            if is_pinned:
                menu.addAction("Unpin from sidebar", lambda: self._toggle_subject_pin(key, False))
            else:
                menu.addAction("Pin to sidebar", lambda: self._toggle_subject_pin(key, True))
        menu.exec(global_pos)

    def _open_bucket_in_gallery(self, bucket: dict[str, Any]) -> None:
        mode = self.current_mode()
        if mode == "places":
            self.drill_to_gallery_requested.emit(
                {
                    "mode": "places",
                    "country": str(bucket.get("country") or ""),
                    "state": str(bucket.get("state") or ""),
                    "city": str(bucket.get("city") or ""),
                }
            )
        elif mode == "cameras":
            self.drill_to_gallery_requested.emit(
                {
                    "mode": "cameras",
                    "manufacturer": str(bucket.get("manufacturer") or ""),
                    "camera_models": list(bucket.get("camera_models") or ()),
                    "label": str(bucket.get("label") or ""),
                }
            )
        else:
            self.drill_to_gallery_requested.emit(
                {
                    "mode": "subjects",
                    "subject_key": str(bucket["key"]),
                    "label": str(bucket.get("label") or bucket["key"]),
                }
            )

    def _toggle_subject_pin(self, key: str, pin: bool) -> None:
        pinned = load_pinned_subject_keys()
        if pin and key not in pinned:
            pinned.append(key)
        elif not pin and key in pinned:
            pinned = [k for k in pinned if k != key]
        save_pinned_subject_keys(pinned)
        card = self._cards.get(key)
        if card is not None:
            card.set_pinned(pin)
        self.subjects_pins_changed.emit()
