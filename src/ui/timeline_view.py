"""
Mylio-style Visual Timeline View (v0.33.0 Part 4).

Provides a two-level visual timeline:
- Level 1: Decade-grouped Years grid with fluid edge-to-edge photo cover tiles,
  decade jump pills, Gallery-matched section headers, near-black frame skipping,
  empty years hidden, and right-click cover cycling / Year in Review.
- Level 2: Adaptive Year -> Months view with clickable breadcrumb, View all,
  Year in Review button, clickable 365-day activity heatmap strip, and populated
  month cover cards (quiet years <= 60 items or 1 month skip straight to Gallery).
"""

from __future__ import annotations

import calendar
import datetime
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
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from src.db.repository import CatalogRepository, ThumbnailRepository
from src.db.timeline_queries import (
    compute_heatmap_level,
    get_timeline_cover_candidates,
    get_timeline_cover_face_boxes,
    get_timeline_daily_counts,
    get_timeline_media_paths,
    get_timeline_month_counts,
    get_timeline_year_counts,
)
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, scrollbar_qss
from src.utils.paths import is_cloud_only_stat

QUIET_YEAR_ITEM_THRESHOLD = 60
_MIN_CARD_W = 220
_GRID_GAP = 12
_DARK_COVER_LUMINANCE_THRESHOLD = 14.0
_DECODE_W = 384
_DECODE_H = 240
_SETTINGS_GROUP = "ui/timeline_covers"


def _strip_thumb_header(blob: bytes) -> bytes:
    if blob.startswith(b"PG64THMB") and len(blob) > 8:
        return blob[8:]
    return blob


def _mean_qimage_luminance(img: QImage) -> float:
    """Computes fast mean perceptual luminance (0..255) on a 16x16 downsample."""
    if img.isNull():
        return 0.0
    tiny = img.scaled(
        16,
        16,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    ).convertToFormat(QImage.Format.Format_RGB32)
    total = 0.0
    w, h = tiny.width(), tiny.height()
    count = max(1, w * h)
    for y in range(h):
        for x in range(w):
            px = tiny.pixelColor(x, y)
            total += 0.299 * px.red() + 0.587 * px.green() + 0.114 * px.blue()
    return total / count


def _crop_cover_qimage(
    src: QImage,
    target_w: int,
    target_h: int,
    face_boxes: list[tuple[float, float, float, float]] | None = None,
) -> QImage:
    """Scales and crops a QImage to (target_w, target_h) with face-aware headroom bias."""
    if src.isNull() or target_w <= 0 or target_h <= 0:
        return QImage()
    scaled = src.scaled(
        target_w,
        target_h,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    sw, sh = scaled.width(), scaled.height()
    if sw <= target_w and sh <= target_h:
        return scaled

    if face_boxes:
        cx = sum(rx + rw * 0.5 for rx, _ry, rw, _rh in face_boxes) / len(face_boxes)
        cy = sum(ry + rh * 0.35 for _rx, ry, _rw, rh in face_boxes) / len(face_boxes)
        cx = max(0.0, min(1.0, cx))
        cy = max(0.0, min(1.0, cy))
    else:
        cx = 0.5
        cy = 0.38

    x_off = max(0, min(sw - target_w, round(cx * sw - target_w * 0.5)))
    y_off = max(0, min(sh - target_h, round(cy * sh - target_h * 0.4)))
    return scaled.copy(x_off, y_off, min(target_w, sw), min(target_h, sh))


def _blend_hex(base_hex: str, overlay_hex: str, alpha: float) -> str:
    b = QColor(base_hex)
    o = QColor(overlay_hex)
    r = round(b.red() * (1.0 - alpha) + o.red() * alpha)
    g = round(b.green() * (1.0 - alpha) + o.green() * alpha)
    bl = round(b.blue() * (1.0 - alpha) + o.blue() * alpha)
    return f"#{r:02X}{g:02X}{bl:02X}"


class _TimelineDataSig(QObject):
    ready = Signal(int, object)
    finished = Signal(int)


class _TimelineDataWorker(QRunnable):
    """Fetches timeline counts, candidates, face boxes, and cached WebP QImages off-thread."""

    def __init__(
        self,
        engine: Any,
        gen: int,
        *,
        year: int | None,
        include_private: bool,
        custom_covers: dict[str, int],
        cancel_flag: threading.Event,
        sig: _TimelineDataSig,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._engine = engine
        self._gen = gen
        self._year = year
        self._include_private = include_private
        self._custom_covers = custom_covers
        self._cancel = cancel_flag
        self._sig = sig

    def run(self) -> None:
        try:
            if self._cancel.is_set():
                return
            repo = CatalogRepository(self._engine)
            thumb_repo = ThumbnailRepository(self._engine)

            if self._year is None:
                year_counts = get_timeline_year_counts(repo, include_private=self._include_private)
                month_counts = get_timeline_month_counts(repo, include_private=self._include_private)
                buckets = [y for y, _ in year_counts]
                candidates = get_timeline_cover_candidates(
                    repo,
                    year=None,
                    per_bucket_limit=8,
                    include_private=self._include_private,
                    buckets=buckets,
                )
                daily_counts: dict[str, int] = {}
                prefix = "year"
            else:
                year_counts = get_timeline_year_counts(repo, include_private=self._include_private)
                month_counts = get_timeline_month_counts(
                    repo, year=self._year, include_private=self._include_private
                )
                buckets = sorted(m for (_y, m) in month_counts)
                candidates = get_timeline_cover_candidates(
                    repo,
                    year=self._year,
                    per_bucket_limit=8,
                    include_private=self._include_private,
                    buckets=buckets,
                )
                daily_counts = get_timeline_daily_counts(
                    repo, self._year, include_private=self._include_private
                )
                prefix = f"month:{self._year}"

            if self._cancel.is_set():
                return

            all_cand_ids: list[int] = []
            chosen_ids: dict[int, int] = {}
            explicit_custom: set[int] = set()
            for b in buckets:
                cands = list(candidates.get(b) or ())
                custom_key = f"year:{b}" if self._year is None else f"month:{self._year}-{b:02d}"
                pref_id = self._custom_covers.get(custom_key)
                if pref_id is not None:
                    explicit_custom.add(b)
                    if pref_id not in cands:
                        cands.insert(0, pref_id)
                        candidates[b] = cands
                if cands:
                    chosen_ids[b] = pref_id if pref_id in cands else cands[0]
                    all_cand_ids.extend(cands)

            unique_ids = list(dict.fromkeys(all_cand_ids))
            blobs = thumb_repo.get_webp_blobs_batch(unique_ids) if unique_ids else {}
            face_boxes = get_timeline_cover_face_boxes(repo, unique_ids) if unique_ids else {}

            cover_images: dict[int, QImage] = {}
            missing_buckets: dict[int, list[int]] = {}
            for b in buckets:
                if self._cancel.is_set():
                    return
                cands = candidates.get(b) or []
                if not cands:
                    continue
                target_id = chosen_ids.get(b)
                ordered = ([target_id] if target_id is not None else []) + [c for c in cands if c != target_id]
                decoded: QImage | None = None
                dark_fallback: tuple[int, QImage] | None = None
                for mid in ordered:
                    raw = blobs.get(mid)
                    if not raw:
                        continue
                    img = QImage.fromData(_strip_thumb_header(raw))
                    if img.isNull():
                        continue
                    cropped = _crop_cover_qimage(img, _DECODE_W, _DECODE_H, face_boxes.get(mid))
                    if cropped.isNull():
                        continue
                    if b not in explicit_custom and _mean_qimage_luminance(cropped) < _DARK_COVER_LUMINANCE_THRESHOLD:
                        if dark_fallback is None:
                            dark_fallback = (mid, cropped)
                        continue
                    decoded = cropped
                    chosen_ids[b] = mid
                    break
                if decoded is not None:
                    cover_images[b] = decoded
                elif dark_fallback is not None and not any(m not in blobs for m in ordered):
                    chosen_ids[b] = dark_fallback[0]
                    cover_images[b] = dark_fallback[1]
                else:
                    missing_buckets[b] = ordered

            payload = {
                "year": self._year,
                "year_counts": year_counts,
                "month_counts": month_counts,
                "daily_counts": daily_counts,
                "candidates": candidates,
                "chosen_ids": chosen_ids,
                "cover_images": cover_images,
                "missing_buckets": missing_buckets,
                "prefix": prefix,
            }
            if not self._cancel.is_set():
                try:
                    self._sig.ready.emit(self._gen, payload)
                except RuntimeError:
                    pass
        except Exception:
            if not self._cancel.is_set():
                try:
                    self._sig.ready.emit(self._gen, {"year": self._year, "error": True})
                except RuntimeError:
                    pass
        finally:
            try:
                self._engine.close_thread_connections()
            except Exception:
                pass
            try:
                self._sig.finished.emit(self._gen)
            except RuntimeError:
                pass


class _TimelineCoverSig(QObject):
    cover_ready = Signal(int, int, int, object)
    finished = Signal(int)


class _TimelineCoverWorker(QRunnable):
    """Decodes uncached local online covers off-thread, skipping near-black frames."""

    def __init__(
        self,
        engine: Any,
        gen: int,
        missing_buckets: dict[int, list[int]],
        cancel_flag: threading.Event,
        sig: _TimelineCoverSig,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._engine = engine
        self._gen = gen
        self._missing = missing_buckets
        self._cancel = cancel_flag
        self._sig = sig

    def run(self) -> None:
        try:
            if self._cancel.is_set() or not self._missing:
                return
            repo = CatalogRepository(self._engine)
            thumb_repo = ThumbnailRepository(self._engine)
            all_ids = list(dict.fromkeys(mid for ids in self._missing.values() for mid in ids))
            paths = get_timeline_media_paths(repo, all_ids)
            face_boxes = get_timeline_cover_face_boxes(repo, all_ids)

            for bucket, cands in self._missing.items():
                if self._cancel.is_set():
                    break
                dark_fallback: tuple[int, QImage] | None = None
                chosen: tuple[int, QImage] | None = None
                for mid in cands:
                    if self._cancel.is_set():
                        break
                    info = paths.get(mid)
                    if not info:
                        continue
                    fpath, offline = info
                    if offline or not os.path.isfile(fpath):
                        continue
                    try:
                        st = os.stat(fpath)
                        if is_cloud_only_stat(st):
                            continue
                    except OSError:
                        continue
                    reader = QImageReader(fpath)
                    reader.setAutoTransform(True)
                    img = reader.read()
                    if img.isNull():
                        continue
                    try:
                        thumb_img = img.scaled(
                            320, 320, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                        )
                        buf = QBuffer()
                        buf.open(QIODevice.OpenModeFlag.WriteOnly)
                        if thumb_img.save(buf, "WEBP", 82):
                            thumb_repo.put_webp_blobs_batch(
                                [(mid, bytes(buf.data()), int(st.st_mtime), thumb_img.width(), thumb_img.height())]
                            )
                    except Exception:
                        pass
                    cropped = _crop_cover_qimage(img, _DECODE_W, _DECODE_H, face_boxes.get(mid))
                    if cropped.isNull():
                        continue
                    if _mean_qimage_luminance(cropped) < _DARK_COVER_LUMINANCE_THRESHOLD:
                        if dark_fallback is None:
                            dark_fallback = (mid, cropped)
                        continue
                    chosen = (mid, cropped)
                    break

                final_pair = chosen or dark_fallback
                if final_pair is not None and not self._cancel.is_set():
                    try:
                        self._sig.cover_ready.emit(self._gen, int(bucket), int(final_pair[0]), final_pair[1])
                    except RuntimeError:
                        pass
        finally:
            try:
                self._engine.close_thread_connections()
            except Exception:
                pass
            try:
                self._sig.finished.emit(self._gen)
            except RuntimeError:
                pass


class _YearHeatmapStrip(QWidget):
    """Slim 53x7 clickable 365-day activity heatmap strip for a selected year."""

    day_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumHeight(120)
        self.setMaximumHeight(126)
        self._year: int = datetime.date.today().year
        self._daily_counts: dict[str, int] = {}
        self._max_count: int = 0
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._cells: list[tuple[QRect, str, int]] = []
        self._hover_iso: str | None = None

    def set_data(self, year: int, daily_counts: dict[str, int], tokens: ThemeTokens) -> None:
        self._year = int(year)
        self._daily_counts = dict(daily_counts)
        self._max_count = max(self._daily_counts.values(), default=0)
        self._tokens = tokens
        self._hover_iso = None
        self.update()

    def apply_theme(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.update()

    def _cell_color(self, level: int) -> QColor:
        if level <= 0:
            return QColor(self._tokens.bg_card)
        alphas = {1: 0.24, 2: 0.46, 3: 0.72, 4: 0.96}
        return QColor(_blend_hex(self._tokens.bg_card, self._tokens.accent, alphas.get(level, 0.5)))

    def _compute_step(self) -> int:
        left_pad = 12
        top_pad = 20
        avail_w = max(200, self.width() - left_pad * 2)
        step_w = max(4, min(14, avail_w // 54))
        max_step_h = max(4, (self.height() - top_pad - 22) // 7)
        return min(step_w, max_step_h)

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = self._tokens

        rect = self.rect().adjusted(0, 0, -1, -1)
        p.setPen(QPen(QColor(tok.border_subtle), 1))
        p.setBrush(QColor(tok.bg_elevated))
        p.drawRoundedRect(rect, tok.radius_md, tok.radius_md)

        left_pad = 12
        top_pad = 20
        avail_w = max(200, self.width() - left_pad * 2)
        step = self._compute_step()
        cell_sz = max(3, step - 2)
        grid_w = step * 53
        x0 = left_pad + max(0, (avail_w - grid_w) // 2)

        jan1 = datetime.date(self._year, 1, 1)
        dec31 = datetime.date(self._year, 12, 31)
        start_offset = jan1.weekday()

        self._cells.clear()
        month_x: dict[int, int] = {}
        cur = jan1
        while cur <= dec31:
            day_idx = (cur - jan1).days + start_offset
            col = day_idx // 7
            row = day_idx % 7
            cx = x0 + col * step
            cy = top_pad + row * step
            if cur.month not in month_x:
                month_x[cur.month] = cx
            iso = cur.isoformat()
            cnt = self._daily_counts.get(iso, 0)
            lvl = compute_heatmap_level(cnt, self._max_count)
            r = QRect(cx, cy, cell_sz, cell_sz)
            self._cells.append((r, iso, cnt))

            p.setPen(QPen(QColor(tok.accent if iso == self._hover_iso else tok.border_subtle), 1))
            p.setBrush(self._cell_color(lvl))
            p.drawRoundedRect(r, 2, 2)
            cur += datetime.timedelta(days=1)

        font = QFont(self.font())
        font.setPointSize(8)
        p.setFont(font)
        p.setPen(QColor(tok.text_secondary))
        for m in range(1, 13):
            mx = month_x.get(m)
            if mx is not None:
                p.drawText(mx, top_pad - 5, calendar.month_abbr[m])

        ly = top_pad + 7 * step + 4
        rx = x0 + grid_w - 4
        p.drawText(rx - 28, ly + 8, "More")
        rx -= 34
        for lvl in range(4, -1, -1):
            rx -= 10
            p.setPen(QPen(QColor(tok.border_subtle), 1))
            p.setBrush(self._cell_color(lvl))
            p.drawRoundedRect(QRect(rx, ly, 8, 8), 2, 2)
            rx -= 2
        p.setPen(QColor(tok.text_secondary))
        p.drawText(rx - 26, ly + 8, "Less")

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position().toPoint()
        for r, iso, cnt in self._cells:
            if r.contains(pos):
                if self._hover_iso != iso:
                    self._hover_iso = iso
                    self.update()
                d = datetime.date.fromisoformat(iso)
                noun = "item" if cnt == 1 else "items"
                tip = (
                    f"{d.day} {calendar.month_abbr[d.month]} {d.year} — {cnt:,} {noun}"
                    if cnt > 0
                    else f"{d.day} {calendar.month_abbr[d.month]} {d.year} — No items"
                )
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
                self.setCursor(Qt.PointingHandCursor if cnt > 0 else Qt.ArrowCursor)
                return
        if self._hover_iso is not None:
            self._hover_iso = None
            self.update()
        self.setCursor(Qt.ArrowCursor)

    def leaveEvent(self, _event: Any) -> None:
        self._hover_iso = None
        self.update()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            for r, iso, cnt in self._cells:
                if r.contains(pos) and cnt > 0:
                    self.day_clicked.emit(iso)
                    return


class _TimelineCoverTile(QFrame):
    """Bright, edge-to-edge photo-cover tile for a Year or Month in TimelineView."""

    clicked = Signal()
    context_requested = Signal(QPoint)

    def __init__(
        self,
        title: str,
        subtitle: str,
        tokens: ThemeTokens,
        card_w: int = 240,
        card_h: int = 150,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setFixedSize(card_w, card_h)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self._title = title
        self._subtitle = subtitle
        self._tokens = tokens
        self._pixmap: QPixmap | None = None
        self._hovered = False

    def set_cover_pixmap(self, pm: QPixmap | None) -> None:
        self._pixmap = pm
        self.update()

    def apply_theme(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.update()

    def enterEvent(self, _event: Any) -> None:
        self._hovered = True
        self.update()

    def leaveEvent(self, _event: Any) -> None:
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        self.context_requested.emit(event.globalPos())
        event.accept()

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        tok = self._tokens
        rect = self.rect().adjusted(1, 1, -1, -1)
        rad = 8

        clip = QPainterPath()
        clip.addRoundedRect(rect, rad, rad)
        p.save()
        p.setClipPath(clip)

        if self._pixmap is not None and not self._pixmap.isNull():
            scaled_pm = self._pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled_pm.width() - rect.width()) // 2)
            sy = max(0, (scaled_pm.height() - rect.height()) // 2)
            p.drawPixmap(rect, scaled_pm, QRect(sx, sy, rect.width(), rect.height()))
        else:
            p.fillRect(rect, QColor(tok.bg_card))
            p.setPen(QColor(tok.text_secondary))
            f_ph = QFont(self.font())
            f_ph.setPointSize(9)
            p.setFont(f_ph)
            p.drawText(rect.adjusted(8, 8, -8, -42), Qt.AlignCenter, "No preview")

        if self._hovered:
            p.fillRect(rect, QColor(255, 255, 255, 18))

        # Tighter bottom 34% gradient scrim keeping upper photo bright & vivid
        scrim_h = max(48, round(rect.height() * 0.34))
        scrim_rect = QRect(rect.left(), rect.bottom() - scrim_h + 1, rect.width(), scrim_h)
        grad = QLinearGradient(0, scrim_rect.top(), 0, scrim_rect.bottom())
        grad.setColorAt(0.0, QColor(8, 12, 18, 0))
        grad.setColorAt(0.50, QColor(8, 12, 18, 150))
        grad.setColorAt(1.0, QColor(8, 12, 18, 225))
        p.fillRect(scrim_rect, grad)

        # Editorial typography with subtle 1px dark drop shadow
        f_title = QFont(self.font())
        f_title.setPixelSize(20)
        f_title.setBold(True)
        p.setFont(f_title)
        title_rect = rect.adjusted(12, 0, -12, -24)
        p.setPen(QColor(0, 0, 0, 195))
        p.drawText(title_rect.translated(1, 1), Qt.AlignLeft | Qt.AlignBottom, self._title)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(title_rect, Qt.AlignLeft | Qt.AlignBottom, self._title)

        f_sub = QFont(self.font())
        f_sub.setPixelSize(12)
        p.setFont(f_sub)
        sub_rect = rect.adjusted(12, 0, -12, -8)
        p.setPen(QColor(0, 0, 0, 185))
        p.drawText(sub_rect.translated(1, 1), Qt.AlignLeft | Qt.AlignBottom, self._subtitle)
        p.setPen(QColor(255, 255, 255, 230))
        p.drawText(sub_rect, Qt.AlignLeft | Qt.AlignBottom, self._subtitle)
        p.restore()

        brd_col = QColor(tok.accent if self._hovered else tok.border_subtle)
        p.setPen(QPen(brd_col, 2 if self._hovered else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, rad, rad)


class TimelineView(QWidget):
    """Mylio-style Visual Timeline View (Level 1: Decade/Years -> Level 2: Months + 365-day heatmap)."""

    MIN_CARD_SIZE = 160
    MAX_CARD_SIZE = 442
    DEFAULT_CARD_SIZE = 220

    open_year_in_gallery_requested = Signal(int)
    open_month_in_gallery_requested = Signal(int, int)
    open_day_in_gallery_requested = Signal(str)
    open_year_in_review_requested = Signal(int)
    back_to_gallery_requested = Signal()
    timeline_state_changed = Signal(object)  # None (Years) or int (Year Months)
    card_size_changed = Signal(int)
    data_loaded = Signal()

    def __init__(
        self,
        engine: Any,
        catalog_repo: Any = None,
        thumb_repo: Any = None,
        parent: QWidget | None = None,
        *,
        theme_name: str = "wlpg_aero",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TimelineView")
        self.engine = engine
        self.catalog_repo = catalog_repo or CatalogRepository(engine)
        self.thumb_repo = thumb_repo or ThumbnailRepository(engine)
        self._tokens: ThemeTokens = get_theme_tokens(theme_name)

        self._dirty: bool = True
        self._gen: int = 0
        self._level: str = "years"
        self._active_year: int | None = None
        self._years_scroll_pos: int = 0
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        try:
            raw_sz = int(settings.value("ui/timeline_card_size", self.DEFAULT_CARD_SIZE))
        except (TypeError, ValueError):
            raw_sz = self.DEFAULT_CARD_SIZE
        self._card_size: int = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, raw_sz))
        self._cols: int = 4
        self._card_w: int = self._card_size
        self._card_h: int = max(100, round(self._card_size * 10 / 16))

        self._year_counts: list[tuple[int, int]] = []
        self._month_counts: dict[tuple[int, int], int] = {}
        self._daily_counts: dict[str, int] = {}
        self._candidates: dict[int, list[int]] = {}
        self._chosen_ids: dict[int, int] = {}
        self._tiles: dict[int, _TimelineCoverTile] = {}
        self._section_grids: list[tuple[QGridLayout, list[_TimelineCoverTile]]] = []
        self._decade_headers: dict[int, QWidget] = {}
        self._decade_pills: dict[int, QPushButton] = {}
        self._active_decade: int | None = None
        self._active_workers: dict[int, tuple[Any, threading.Event]] = {}
        self._pool = QThreadPool.globalInstance()

        self._build_ui()
        self.apply_theme(theme_name)

    def current_level(self) -> str:
        return self._level

    def current_year(self) -> int | None:
        return self._active_year

    def mark_dirty(self) -> None:
        self._dirty = True

    def refresh_if_needed(self) -> None:
        if self._dirty:
            self.refresh(force=True)

    def show_years_grid(self, *, emit_state: bool = True) -> None:
        self._level = "years"
        self._active_year = None
        if emit_state:
            self.timeline_state_changed.emit(None)
        self.refresh(force=True)

    def show_year_months(self, year: int, *, emit_state: bool = True) -> None:
        self._years_scroll_pos = self.scroll_area.verticalScrollBar().value()
        self._level = "months"
        self._active_year = int(year)
        if emit_state:
            self.timeline_state_changed.emit(int(year))
        self.refresh(force=True)

    def set_timeline_state(self, year: int | None, *, emit_state: bool = False) -> None:
        if year is None:
            self.show_years_grid(emit_state=emit_state)
        else:
            self.show_year_months(int(year), emit_state=emit_state)

    def open_years_view(self) -> None:
        self.show_years_grid(emit_state=True)

    def open_year_months(self, year: int) -> None:
        self.show_year_months(year, emit_state=True)

    def handle_escape_key(self) -> bool:
        if self._level == "months":
            self.show_years_grid(emit_state=True)
            return True
        self.back_to_gallery_requested.emit()
        return True

    def card_size(self) -> int:
        return int(self._card_size)

    def set_card_size(self, size_px: int) -> None:
        clamped = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px)))
        changed = clamped != self._card_size
        self._card_size = clamped
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/timeline_card_size", clamped)
        self._relayout_responsive_grid()
        if changed:
            self.card_size_changed.emit(clamped)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if hasattr(self, "scroll_area") and obj is self.scroll_area.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                dy = event.angleDelta().y()
                if dy != 0:
                    step = 16 if dy > 0 else -16
                    self.set_card_size(self._card_size + step)
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def _compute_grid_metrics(self) -> tuple[int, int, int]:
        vp_w = self.scroll_area.viewport().width() if hasattr(self, "scroll_area") else self.width()
        avail_w = max(320, (vp_w if vp_w > 40 else max(320, self.width() - 32)) - 20)
        min_w = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, self._card_size))
        cols = max(1, int((avail_w + _GRID_GAP) // (min_w + _GRID_GAP)))
        if cols == 1:
            card_w = min(avail_w, min_w)
        else:
            card_w = min(int(min_w * 1.25), max(min_w, (avail_w - _GRID_GAP * (cols - 1)) // cols))
        card_h = max(100, round(card_w * 10 / 16))
        return cols, card_w, card_h

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._relayout_responsive_grid()

    def _relayout_responsive_grid(self) -> None:
        cols, card_w, card_h = self._compute_grid_metrics()
        if not self._section_grids:
            self._cols, self._card_w, self._card_h = cols, card_w, card_h
            return
        size_changed = abs(card_w - self._card_w) >= 2 or abs(card_h - self._card_h) >= 2
        cols_changed = cols != self._cols
        if not size_changed and not cols_changed:
            return
        self._cols, self._card_w, self._card_h = cols, card_w, card_h
        for grid, tiles in self._section_grids:
            if cols_changed:
                old_rows = grid.rowCount()
                old_cols = grid.columnCount()
                while grid.count() > 0:
                    grid.takeAt(0)
                for r in range(old_rows):
                    grid.setRowMinimumHeight(r, 0)
                    grid.setRowStretch(r, 0)
                for c in range(old_cols):
                    grid.setColumnStretch(c, 0)
            for idx, t in enumerate(tiles):
                if size_changed:
                    t.setFixedSize(card_w, card_h)
                if cols_changed:
                    grid.addWidget(t, idx // cols, idx % cols)
            if cols_changed:
                grid.setColumnStretch(cols, 1)
            grid.invalidate()
        if hasattr(self, "content_widget"):
            self.content_widget.adjustSize()
            self.content_widget.updateGeometry()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar
        self._header_frame = QFrame(self)
        self._header_frame.setObjectName("TimelineHeaderBar")
        hdr = QHBoxLayout(self._header_frame)
        hdr.setContentsMargins(18, 10, 18, 10)
        hdr.setSpacing(8)

        self.btn_back_timeline = QPushButton("Timeline", self._header_frame)
        self.btn_back_timeline.setObjectName("TimelineBreadcrumbBtn")
        self.btn_back_timeline.setCursor(Qt.PointingHandCursor)
        self.btn_back_timeline.setVisible(False)
        self.btn_back_timeline.clicked.connect(lambda: self.show_years_grid(emit_state=True))
        hdr.addWidget(self.btn_back_timeline)

        self.lbl_crumb_sep = QLabel("›", self._header_frame)
        self.lbl_crumb_sep.setVisible(False)
        hdr.addWidget(self.lbl_crumb_sep)

        self.lbl_title = QLabel("Timeline", self._header_frame)
        self.lbl_title.setObjectName("TimelineTitle")
        hdr.addWidget(self.lbl_title)

        self.btn_prev_year = QPushButton("‹", self._header_frame)
        self.btn_prev_year.setObjectName("TimelineYearNavBtn")
        self.btn_prev_year.setFixedSize(26, 26)
        self.btn_prev_year.setCursor(Qt.PointingHandCursor)
        self.btn_prev_year.setToolTip("Previous populated year")
        self.btn_prev_year.setVisible(False)
        self.btn_prev_year.clicked.connect(lambda: self._step_year(-1))
        hdr.addWidget(self.btn_prev_year)

        self.btn_next_year = QPushButton("›", self._header_frame)
        self.btn_next_year.setObjectName("TimelineYearNavBtn")
        self.btn_next_year.setFixedSize(26, 26)
        self.btn_next_year.setCursor(Qt.PointingHandCursor)
        self.btn_next_year.setToolTip("Next populated year")
        self.btn_next_year.setVisible(False)
        self.btn_next_year.clicked.connect(lambda: self._step_year(1))
        hdr.addWidget(self.btn_next_year)

        self.lbl_summary = QLabel("", self._header_frame)
        self.lbl_summary.setObjectName("TimelineSummary")
        hdr.addWidget(self.lbl_summary)

        hdr.addStretch(1)

        self._decade_bar = QWidget(self._header_frame)
        self._decade_lay = QHBoxLayout(self._decade_bar)
        self._decade_lay.setContentsMargins(0, 0, 0, 0)
        self._decade_lay.setSpacing(6)
        hdr.addWidget(self._decade_bar)

        self.btn_view_all = QPushButton("View all", self._header_frame)
        self.btn_view_all.setCursor(Qt.PointingHandCursor)
        self.btn_view_all.setVisible(False)
        self.btn_view_all.clicked.connect(self._on_view_all_clicked)
        hdr.addWidget(self.btn_view_all)

        self.btn_year_in_review = QPushButton("Year in Review", self._header_frame)
        self.btn_year_in_review.setObjectName("TimelineGhostActionBtn")
        self.btn_year_in_review.setCursor(Qt.PointingHandCursor)
        self.btn_year_in_review.setVisible(False)
        self.btn_year_in_review.clicked.connect(self._on_year_in_review_clicked)
        hdr.addWidget(self.btn_year_in_review)

        root.addWidget(self._header_frame)

        # Body container with clean equal margins
        body = QWidget(self)
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(16, 10, 16, 8)
        body_lay.setSpacing(10)

        self.heatmap_strip = _YearHeatmapStrip(body)
        self.heatmap_strip.setVisible(False)
        self.heatmap_strip.day_clicked.connect(self.open_day_in_gallery_requested.emit)
        body_lay.addWidget(self.heatmap_strip)

        self.scroll_area = QScrollArea(body)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.viewport().installEventFilter(self)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._update_active_decade_pill)
        self._content = QWidget(self.scroll_area)
        self._content_lay = QVBoxLayout(self._content)
        self._content_lay.setContentsMargins(0, 4, 4, 14)
        self._content_lay.setSpacing(16)
        self.scroll_area.setWidget(self._content)
        body_lay.addWidget(self.scroll_area, 1)

        root.addWidget(body, 1)

    def _cancel_workers(self) -> None:
        for _g, (_w, flag) in list(self._active_workers.items()):
            flag.set()
        self._active_workers.clear()

    def shutdown_workers(self) -> None:
        self._cancel_workers()

    def _load_custom_covers(self) -> dict[str, int]:
        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        s.beginGroup(_SETTINGS_GROUP)
        out: dict[str, int] = {}
        for k in s.childKeys():
            try:
                out[k] = int(s.value(k))
            except (TypeError, ValueError):
                pass
        s.endGroup()
        return out

    def _save_custom_cover(self, key: str, media_id: int | None) -> None:
        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        s.beginGroup(_SETTINGS_GROUP)
        if media_id is None:
            s.remove(key)
        else:
            s.setValue(key, int(media_id))
        s.endGroup()

    def refresh(self, force: bool = False) -> None:
        if not force and not self._dirty:
            return
        self._dirty = False
        self._cancel_workers()
        if self._level == "years":
            self.btn_back_timeline.setVisible(False)
            self.lbl_crumb_sep.setVisible(False)
            self.btn_prev_year.setVisible(False)
            self.btn_next_year.setVisible(False)
            self.lbl_title.setVisible(True)
            self.lbl_title.setText("Timeline")
        if not self._tiles:
            self._clear_content()
            self.lbl_summary.setText("Loading…")
            loading_lbl = QLabel("Loading timeline…", self._content)
            loading_lbl.setObjectName("TimelineLoadingLabel")
            loading_lbl.setAlignment(Qt.AlignCenter)
            loading_lbl.setStyleSheet(
                f"color: {self._tokens.text_secondary}; font-size: 13px; padding: 48px;"
            )
            self._content_lay.addWidget(loading_lbl)
            self._content_lay.addStretch(1)
        self._gen += 1
        gen = self._gen
        cancel_flag = threading.Event()
        sig = _TimelineDataSig(self)
        sig.ready.connect(self._on_data_ready, Qt.ConnectionType.QueuedConnection)
        sig.finished.connect(sig.deleteLater, Qt.ConnectionType.QueuedConnection)

        include_private = bool(getattr(self.catalog_repo, "include_private", False))
        worker = _TimelineDataWorker(
            self.engine,
            gen,
            year=self._active_year if self._level == "months" else None,
            include_private=include_private,
            custom_covers=self._load_custom_covers(),
            cancel_flag=cancel_flag,
            sig=sig,
        )
        self._active_workers[gen] = (worker, cancel_flag)
        self._pool.start(worker)

    def _on_data_ready(self, gen: int, payload: dict[str, Any]) -> None:
        self._active_workers.pop(gen, None)
        if gen != self._gen or payload.get("error"):
            return

        self._year_counts = payload["year_counts"]
        self._month_counts = payload["month_counts"]
        self._daily_counts = payload["daily_counts"]
        self._candidates = payload["candidates"]
        self._chosen_ids = payload["chosen_ids"]
        cover_images: dict[int, QImage] = payload["cover_images"]
        missing: dict[int, list[int]] = payload["missing_buckets"]

        if self._level == "years":
            self._render_years_grid(cover_images)
        else:
            self._render_months_grid(self._daily_counts, cover_images)

        if missing:
            cancel_flag = threading.Event()
            sig = _TimelineCoverSig(self)
            sig.cover_ready.connect(self._on_cover_ready, Qt.ConnectionType.QueuedConnection)
            sig.finished.connect(self._on_cover_worker_finished, Qt.ConnectionType.QueuedConnection)
            sig.finished.connect(sig.deleteLater, Qt.ConnectionType.QueuedConnection)
            cw = _TimelineCoverWorker(self.engine, gen, missing, cancel_flag, sig)
            self._active_workers[gen] = (cw, cancel_flag)
            self._pool.start(cw)

        self.data_loaded.emit()

    def _on_cover_worker_finished(self, gen: int) -> None:
        sig = self.sender()
        wmap = getattr(self, "_sig_worker_keys", None)
        key = wmap.pop(sig, gen) if wmap is not None else gen
        self._active_workers.pop(key, None)

    def _on_cover_ready(self, gen: int, bucket: int, media_id: int, img: QImage) -> None:
        if gen != self._gen or img.isNull():
            return
        tile = self._tiles.get(bucket)
        if tile is not None:
            self._chosen_ids[bucket] = media_id
            tile.set_cover_pixmap(QPixmap.fromImage(img))

    def _clear_content(self) -> None:
        self._tiles.clear()
        self._section_grids.clear()
        self._decade_headers.clear()
        self._decade_pills.clear()
        self._active_decade = None
        while self._content_lay.count():
            item = self._content_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        while self._decade_lay.count():
            item = self._decade_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _make_decade_header(self, dec: int, yr_items: list[tuple[int, int]]) -> QWidget:
        tok = self._tokens
        row = QWidget(self._content)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 4, 0, 2)
        lay.setSpacing(10)

        lbl_dec = QLabel(f"{dec}s", row)
        lbl_dec.setStyleSheet(f"color: {tok.text_primary}; font-size: 15pt; font-weight: 700;")
        lay.addWidget(lbl_dec)

        yr_cnt = len(yr_items)
        item_cnt = sum(c for _, c in yr_items)
        yr_word = "year" if yr_cnt == 1 else "years"
        it_word = "item" if item_cnt == 1 else "items"
        lbl_sub = QLabel(f"{yr_cnt} {yr_word} · {item_cnt:,} {it_word}", row)
        lbl_sub.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px;")
        lay.addWidget(lbl_sub)

        line = QFrame(row)
        line.setFrameShape(QFrame.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {tok.border_subtle}; border: none;")
        lay.addWidget(line, 1)
        return row

    def _render_years_grid(self, cover_images: dict[int, QImage]) -> None:
        self._clear_content()
        self.btn_back_timeline.setVisible(False)
        self.lbl_crumb_sep.setVisible(False)
        self.btn_prev_year.setVisible(False)
        self.btn_next_year.setVisible(False)
        self.lbl_title.setVisible(True)
        self.lbl_title.setText("Timeline")
        self.heatmap_strip.setVisible(False)
        self.btn_view_all.setVisible(False)
        self.btn_year_in_review.setVisible(False)
        self._decade_bar.setVisible(True)

        if not self._year_counts:
            self.lbl_summary.setText("0 items")
            empty = QLabel("No dated photos found", self._content)
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {self._tokens.text_secondary}; font-size: 13px; padding: 48px;")
            self._content_lay.addWidget(empty)
            self._content_lay.addStretch(1)
            return

        total_items = sum(c for _, c in self._year_counts)
        max_yr = self._year_counts[0][0]
        min_yr = self._year_counts[-1][0]
        span = f"{min_yr}–{max_yr}" if min_yr != max_yr else str(max_yr)
        self.lbl_summary.setText(f"{span} · {len(self._year_counts)} years · {total_items:,} items")

        decades: dict[int, list[tuple[int, int]]] = {}
        for yr, cnt in self._year_counts:
            decades.setdefault((yr // 10) * 10, []).append((yr, cnt))

        cols, card_w, card_h = self._compute_grid_metrics()
        self._cols, self._card_w, self._card_h = cols, card_w, card_h

        for dec in sorted(decades.keys(), reverse=True):
            pill = QPushButton(f"{dec}s", self._decade_bar)
            pill.setObjectName("DecadeJumpPill")
            pill.setCheckable(True)
            pill.setCursor(Qt.PointingHandCursor)
            pill.clicked.connect(lambda _c=False, d=dec: self._jump_to_decade(d))
            self._decade_pills[dec] = pill
            self._decade_lay.addWidget(pill)

            hdr = self._make_decade_header(dec, decades[dec])
            self._decade_headers[dec] = hdr
            self._content_lay.addWidget(hdr)

            grid_w = QWidget(self._content)
            grid = QGridLayout(grid_w)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(_GRID_GAP)
            sec_tiles: list[_TimelineCoverTile] = []
            for idx, (yr, cnt) in enumerate(decades[dec]):
                noun = "item" if cnt == 1 else "items"
                tile = _TimelineCoverTile(str(yr), f"{cnt:,} {noun}", self._tokens, card_w, card_h, grid_w)
                img = cover_images.get(yr)
                if img is not None and not img.isNull():
                    tile.set_cover_pixmap(QPixmap.fromImage(img))
                tile.clicked.connect(lambda y=yr, c=cnt: self._on_year_tile_clicked(y, c))
                tile.context_requested.connect(lambda pos, y=yr: self._show_year_context_menu(y, pos))
                self._tiles[yr] = tile
                sec_tiles.append(tile)
                grid.addWidget(tile, idx // cols, idx % cols)
            grid.setColumnStretch(cols, 1)
            self._section_grids.append((grid, sec_tiles))
            self._content_lay.addWidget(grid_w)

        self._content_lay.addStretch(1)
        if self._years_scroll_pos > 0:
            self.scroll_area.verticalScrollBar().setValue(self._years_scroll_pos)
        self._update_active_decade_pill()

    def _render_months_grid(self, daily_counts: dict[str, int], cover_images: dict[int, QImage]) -> None:
        self._clear_content()
        yr = self._active_year or datetime.date.today().year
        self.btn_back_timeline.setVisible(True)
        self.lbl_crumb_sep.setVisible(True)
        self.lbl_title.setVisible(True)
        self.lbl_title.setText(str(yr))
        self.btn_prev_year.setVisible(True)
        self.btn_next_year.setVisible(True)
        self._update_year_nav_buttons()
        self._decade_bar.setVisible(False)

        yr_total = sum(cnt for (_y, _m), cnt in self._month_counts.items())
        self.lbl_summary.setText(f"{yr_total:,} items")
        self.btn_view_all.setText(f"View all {yr_total:,} items")
        self.btn_view_all.setVisible(True)
        self.btn_year_in_review.setVisible(True)

        self.heatmap_strip.set_data(yr, daily_counts, self._tokens)
        self.heatmap_strip.setVisible(True)

        months = sorted(m for (_y, m) in self._month_counts)
        cols, card_w, card_h = self._compute_grid_metrics()
        self._cols, self._card_w, self._card_h = cols, card_w, card_h

        grid_w = QWidget(self._content)
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(_GRID_GAP)
        sec_tiles: list[_TimelineCoverTile] = []
        for idx, m in enumerate(months):
            cnt = self._month_counts.get((yr, m), 0)
            noun = "item" if cnt == 1 else "items"
            tile = _TimelineCoverTile(
                calendar.month_name[m], f"{cnt:,} {noun}", self._tokens, card_w, card_h, grid_w
            )
            img = cover_images.get(m)
            if img is not None and not img.isNull():
                tile.set_cover_pixmap(QPixmap.fromImage(img))
            tile.clicked.connect(lambda y=yr, mn=m: self.open_month_in_gallery_requested.emit(y, mn))
            tile.context_requested.connect(lambda pos, y=yr, mn=m: self._show_month_context_menu(y, mn, pos))
            self._tiles[m] = tile
            sec_tiles.append(tile)
            grid.addWidget(tile, idx // cols, idx % cols)
        grid.setColumnStretch(cols, 1)
        self._section_grids.append((grid, sec_tiles))
        self._content_lay.addWidget(grid_w)
        self._content_lay.addStretch(1)

    def _update_active_decade_pill(self) -> None:
        if self._level != "years" or not self._decade_headers:
            return
        scroll_y = self.scroll_area.verticalScrollBar().value()
        max_dec = max(self._decade_headers.keys())
        if scroll_y <= 2:
            best_dec = max_dec
        else:
            best_dec = max_dec
            for dec in sorted(self._decade_headers.keys(), reverse=True):
                hdr = self._decade_headers[dec]
                if (dec == max_dec or hdr.y() > 0) and hdr.y() <= scroll_y + 24:
                    best_dec = dec
        if best_dec != self._active_decade:
            self._active_decade = best_dec
            for dec, pill in self._decade_pills.items():
                pill.setChecked(dec == best_dec)

    def _jump_to_decade(self, dec: int) -> None:
        hdr = self._decade_headers.get(dec)
        if hdr is not None:
            self.scroll_area.verticalScrollBar().setValue(max(0, hdr.y() - 6))
            self._update_active_decade_pill()

    def _on_year_tile_clicked(self, year: int, count: int) -> None:
        populated_months = sum(1 for (y, _m) in self._month_counts if y == year)
        if count <= QUIET_YEAR_ITEM_THRESHOLD or populated_months <= 1:
            self.open_year_in_gallery_requested.emit(year)
            return
        self.show_year_months(year, emit_state=True)

    def _on_view_all_clicked(self) -> None:
        if self._active_year is not None:
            self.open_year_in_gallery_requested.emit(self._active_year)

    def _on_year_in_review_clicked(self) -> None:
        if self._active_year is not None:
            self.open_year_in_review_requested.emit(self._active_year)

    def _adjacent_populated_years(self) -> tuple[int | None, int | None]:
        if self._active_year is None or not self._year_counts:
            return None, None
        years_asc = sorted(y for y, _ in self._year_counts)
        yr = self._active_year
        prev_yr = max((y for y in years_asc if y < yr), default=None)
        next_yr = min((y for y in years_asc if y > yr), default=None)
        return prev_yr, next_yr

    def _update_year_nav_buttons(self) -> None:
        prev_yr, next_yr = self._adjacent_populated_years()
        self.btn_prev_year.setEnabled(prev_yr is not None)
        self.btn_next_year.setEnabled(next_yr is not None)
        self.btn_prev_year.setToolTip(f"Previous year ({prev_yr})" if prev_yr is not None else "No older year")
        self.btn_next_year.setToolTip(f"Next year ({next_yr})" if next_yr is not None else "No newer year")

    def _step_year(self, direction: int) -> None:
        prev_yr, next_yr = self._adjacent_populated_years()
        target = prev_yr if direction < 0 else next_yr
        if target is not None:
            self.show_year_months(target, emit_state=True)

    def _apply_cover_candidate_in_place(self, bucket: int, cand_ids: list[int], *, skip_dark: bool = False) -> None:
        if not cand_ids:
            return
        blobs = self.thumb_repo.get_webp_blobs_batch(cand_ids)
        face_boxes = get_timeline_cover_face_boxes(self.catalog_repo, cand_ids)
        dark_fallback: tuple[int, QImage] | None = None
        for mid in cand_ids:
            raw = blobs.get(mid)
            if not raw:
                continue
            img = QImage.fromData(_strip_thumb_header(raw))
            if img.isNull():
                continue
            cropped = _crop_cover_qimage(img, _DECODE_W, _DECODE_H, face_boxes.get(mid))
            if cropped.isNull():
                continue
            if skip_dark and _mean_qimage_luminance(cropped) < _DARK_COVER_LUMINANCE_THRESHOLD:
                if dark_fallback is None:
                    dark_fallback = (mid, cropped)
                continue
            self._chosen_ids[bucket] = mid
            tile = self._tiles.get(bucket)
            if tile is not None:
                tile.set_cover_pixmap(QPixmap.fromImage(cropped))
            return
        if dark_fallback is not None and not any(m not in blobs for m in cand_ids):
            self._chosen_ids[bucket] = dark_fallback[0]
            tile = self._tiles.get(bucket)
            if tile is not None:
                tile.set_cover_pixmap(QPixmap.fromImage(dark_fallback[1]))
            return
        # Queue single-bucket cover worker when uncached
        gen = self._gen
        worker_key = (gen, int(bucket))
        prev = self._active_workers.pop(worker_key, None)
        if prev is not None:
            prev[1].set()
        cancel_flag = threading.Event()
        sig = _TimelineCoverSig(self)
        sig.cover_ready.connect(self._on_cover_ready, Qt.ConnectionType.QueuedConnection)
        if not hasattr(self, "_sig_worker_keys"):
            self._sig_worker_keys: dict[Any, Any] = {}
        self._sig_worker_keys[sig] = worker_key
        sig.finished.connect(self._on_cover_worker_finished, Qt.ConnectionType.QueuedConnection)
        sig.finished.connect(sig.deleteLater, Qt.ConnectionType.QueuedConnection)
        cw = _TimelineCoverWorker(self.engine, gen, {int(bucket): list(cand_ids)}, cancel_flag, sig)
        self._active_workers[worker_key] = (cw, cancel_flag)
        self._pool.start(cw)

    def _cycle_cover(self, bucket: int, settings_key: str) -> None:
        cands = self._candidates.get(bucket) or []
        if len(cands) < 2:
            return
        cur = self._chosen_ids.get(bucket)
        idx = cands.index(cur) if cur in cands else 0
        nxt = cands[(idx + 1) % len(cands)]
        self._chosen_ids[bucket] = nxt
        self._save_custom_cover(settings_key, nxt)
        self._apply_cover_candidate_in_place(bucket, [nxt], skip_dark=False)

    def _reset_cover(self, bucket_or_key: int | str, settings_key: str | None = None) -> None:
        if settings_key is None:
            self._save_custom_cover(str(bucket_or_key), None)
            self.refresh(force=True)
            return
        self._save_custom_cover(settings_key, None)
        cands = self._candidates.get(int(bucket_or_key)) or []
        if cands:
            self._apply_cover_candidate_in_place(int(bucket_or_key), list(cands), skip_dark=True)

    def _show_year_context_menu(self, year: int, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_open = menu.addAction(f"Open {year}")
        act_open.triggered.connect(
            lambda: self._on_year_tile_clicked(year, next((c for y, c in self._year_counts if y == year), 0))
        )
        act_gal = menu.addAction("View all photos in Gallery")
        act_gal.triggered.connect(lambda: self.open_year_in_gallery_requested.emit(year))
        act_yir = menu.addAction("Open in Year in Review")
        act_yir.triggered.connect(lambda: self.open_year_in_review_requested.emit(year))
        menu.addSeparator()
        s_key = f"year:{year}"
        act_next = menu.addAction("Next cover photo")
        act_next.setEnabled(len(self._candidates.get(year) or []) > 1)
        act_next.triggered.connect(lambda: self._cycle_cover(year, s_key))
        if s_key in self._load_custom_covers():
            act_rst = menu.addAction("Reset cover")
            act_rst.triggered.connect(lambda: self._reset_cover(year, s_key))
        menu.exec(global_pos)

    def _show_month_context_menu(self, year: int, month: int, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_gal = menu.addAction("Open in Gallery")
        act_gal.triggered.connect(lambda: self.open_month_in_gallery_requested.emit(year, month))
        menu.addSeparator()
        s_key = f"month:{year}-{month:02d}"
        act_next = menu.addAction("Next cover photo")
        act_next.setEnabled(len(self._candidates.get(month) or []) > 1)
        act_next.triggered.connect(lambda: self._cycle_cover(month, s_key))
        if s_key in self._load_custom_covers():
            act_rst = menu.addAction("Reset cover")
            act_rst.triggered.connect(lambda: self._reset_cover(month, s_key))
        menu.exec(global_pos)

    def apply_theme(self, theme_name: str | None = None, *, is_dark: bool | None = None) -> None:
        tok = get_theme_tokens(theme_name, is_dark=is_dark)
        self._tokens = tok
        hdr_bg = tok.bg_header or tok.bg_elevated
        self.setStyleSheet(
            f"QWidget#TimelineView {{ background-color: {tok.bg_surface}; }}"
            f"QFrame#TimelineHeaderBar {{ background-color: {hdr_bg}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QLabel#TimelineTitle {{ color: {tok.text_primary}; font-size: 17pt; font-weight: 700; background: transparent; }}"
            f"QLabel#TimelineSummary {{ color: {tok.text_secondary}; font-size: 12px; background: transparent; }}"
            f"QPushButton#TimelineBreadcrumbBtn {{"
            f" border: none; background: transparent; color: {tok.accent}; font-size: 15pt; font-weight: 600; padding: 0px 2px;"
            f"}}"
            f"QPushButton#TimelineBreadcrumbBtn:hover {{ text-decoration: underline; }}"
            f"QPushButton#TimelineYearNavBtn {{"
            f" background-color: transparent; color: {tok.text_primary};"
            f" border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px;"
            f" padding: 0px; font-size: 15px; font-weight: 600;"
            f"}}"
            f"QPushButton#TimelineYearNavBtn:hover:enabled {{"
            f" background-color: {tok.bg_hover}; border-color: {tok.accent}; color: {tok.accent};"
            f"}}"
            f"QPushButton#TimelineYearNavBtn:disabled {{"
            f" color: {tok.text_secondary}; border-color: transparent;"
            f"}}"
            f"QPushButton#TimelineGhostActionBtn {{"
            f" background: transparent; border: none; border-radius: {tok.radius_sm}px;"
            f" color: {tok.text_secondary}; padding: 4px 10px; font-size: 12px; font-weight: 500;"
            f"}}"
            f"QPushButton#TimelineGhostActionBtn:hover {{"
            f" background-color: {tok.bg_hover}; color: {tok.accent}; border: none;"
            f"}}"
            f"QPushButton#DecadeJumpPill {{"
            f" background-color: {tok.bg_card}; color: {tok.text_primary};"
            f" border: 1px solid {tok.border_subtle}; border-radius: 13px; padding: 0px 12px; height: 26px; font-size: 11px; font-weight: 600;"
            f"}}"
            f"QPushButton#DecadeJumpPill:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            f"QPushButton#DecadeJumpPill:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; border-color: {tok.accent}; }}"
            f"QPushButton {{ background-color: {tok.bg_card}; color: {tok.text_primary};"
            f" border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; padding: 4px 12px; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            f"QScrollArea {{ background: transparent; }}"
            f"QScrollArea > QWidget > QWidget {{ background: transparent; }}"
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        )
        self.heatmap_strip.apply_theme(tok)
        for tile in self._tiles.values():
            tile.apply_theme(tok)
        for dec, hdr in self._decade_headers.items():
            labels = hdr.findChildren(QLabel)
            if len(labels) >= 2:
                labels[0].setStyleSheet(f"color: {tok.text_primary}; font-size: 15pt; font-weight: 700; background: transparent;")
                labels[1].setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px; background: transparent;")
            for line in hdr.findChildren(QFrame):
                if type(line) is QFrame:
                    line.setStyleSheet(f"background-color: {tok.border_subtle}; border: none;")

    def apply_theme_mode(self, theme_name: str | None = None) -> None:
        self.apply_theme(theme_name)
