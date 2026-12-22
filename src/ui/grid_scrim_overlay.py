"""Bottom gradient scrim detail overlay for Tiles, Mosaic, and Masonry photo layouts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QModelIndex, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath

from src.db.repository import _epoch_to_datetime_utc
from src.ui.grid_model import CatalogRoles
from src.utils.runtime_helpers import format_file_size

_PHOTO_LAYOUTS = ("tiles", "mosaic", "masonry")


def is_photo_layout_mode(mode: str) -> bool:
    return mode in _PHOTO_LAYOUTS


@dataclass(slots=True)
class ScrimLayout:
    scrim_rect: QRect
    star_rect: QRect | None
    has_stars: bool
    caption_text: str
    caption_is_placeholder: bool
    filename_text: str
    meta_lines: tuple[str, ...]
    badge_bottom_y: int
    fade_headroom: int = 32


def _compact_dimensions(raw_dims: str) -> str:
    return raw_dims.replace(" × ", "×").replace(" x ", "×").strip()


def compute_scrim_layout(
    target_rect: QRect,
    visible_details: set[str],
    index: QModelIndex,
    star_w: int,
    star_h: int,
    is_hovered: bool,
) -> ScrimLayout | None:
    if not visible_details or target_rect.width() < 40 or target_rect.height() < 40:
        return None

    show_all = "all" in visible_details
    has_stars = "rating" in visible_details or show_all
    want_caption = "caption" in visible_details or show_all
    want_filename = "filename" in visible_details or show_all

    raw_cap = str(index.data(CatalogRoles.CaptionRole) or "").strip() if want_caption else ""
    caption_is_placeholder = False
    caption_text = raw_cap
    if want_caption and not raw_cap and is_hovered:
        only_text_detail = not want_filename and not any(
            k in visible_details for k in ("date_taken", "size", "dimensions", "date_modified")
        )
        if only_text_detail:
            caption_text = "Add caption"
            caption_is_placeholder = True

    filename_text = str(index.data(CatalogRoles.FilenameRole) or "").strip() if want_filename else ""

    line1_parts: list[str] = []
    if "date_taken" in visible_details or show_all:
        dt_epoch = index.data(CatalogRoles.DateTakenRole)
        if dt_epoch:
            line1_parts.append(_epoch_to_datetime_utc(int(dt_epoch)).strftime("%d/%m/%Y"))
    if "size" in visible_details or show_all:
        sz = int(index.data(CatalogRoles.FileSizeRole) or 0)
        if sz > 0:
            line1_parts.append(format_file_size(sz))

    line2_parts: list[str] = []
    if "dimensions" in visible_details or show_all:
        dims = _compact_dimensions(str(index.data(CatalogRoles.DimensionsRole) or ""))
        if dims:
            line2_parts.append(dims)
    if "date_modified" in visible_details or show_all:
        mtime = index.data(CatalogRoles.DateModifiedRole)
        if mtime:
            line2_parts.append(_epoch_to_datetime_utc(int(mtime)).strftime("%d/%m/%Y"))

    meta_lines = tuple(
        " · ".join(parts) for parts in (line1_parts, line2_parts) if parts
    )

    content_h = 0
    if has_stars:
        content_h += star_h + 2
    if caption_text:
        content_h += 15
    if filename_text:
        content_h += 14
    if meta_lines:
        content_h += len(meta_lines) * 13

    if content_h == 0:
        return None

    # Separate visual gradient fade headroom from the actual rendered text/star band height.
    pad_bottom = 6
    fade_headroom = 32
    text_band_h = content_h + pad_bottom
    content_top = target_rect.bottom() - text_band_h + 1
    max_scrim_h = max(24, int(target_rect.height() * 0.55))
    scrim_h = min(max_scrim_h, text_band_h + fade_headroom)
    scrim_top = target_rect.bottom() - scrim_h + 1
    scrim_rect = QRect(target_rect.left(), scrim_top, target_rect.width(), scrim_h)

    star_rect: QRect | None = None
    if has_stars:
        sx = target_rect.left() + 6
        sy = target_rect.bottom() - star_h - pad_bottom
        sw = min(star_w, max(25, target_rect.width() - 12))
        star_rect = QRect(sx, sy, sw, star_h)

    # Anchor bottom badges tightly above the actual text band (not the fade headroom),
    # and clamp so they never climb into the top badge row (top + 30) on short landscape tiles.
    top_safe_y = target_rect.top() + 30
    badge_bottom_y = max(top_safe_y + 30, min(target_rect.bottom() - 4, content_top - 4))
    return ScrimLayout(
        scrim_rect=scrim_rect,
        star_rect=star_rect,
        has_stars=has_stars,
        caption_text=caption_text,
        caption_is_placeholder=caption_is_placeholder,
        filename_text=filename_text,
        meta_lines=meta_lines,
        badge_bottom_y=badge_bottom_y,
        fade_headroom=fade_headroom,
    )


def _draw_shadowed_text(
    painter: QPainter,
    rect: QRect,
    text: str,
    color: QColor,
    elide: Qt.TextElideMode = Qt.ElideRight,
) -> None:
    fm = painter.fontMetrics()
    elided = fm.elidedText(text, elide, rect.width())
    painter.setPen(QColor(0, 0, 0, 185))
    painter.drawText(rect.translated(0, 1), Qt.AlignLeft | Qt.AlignVCenter, elided)
    painter.setPen(color)
    painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, elided)


def paint_bottom_scrim_overlay(
    painter: QPainter,
    target_rect: QRect,
    scrim: ScrimLayout,
    *,
    is_tiles: bool,
    rating: int,
    row: int,
    delegate: Any,
    is_hovered: bool,
    is_selected: bool,
) -> None:
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if is_tiles:
        clip_p = QPainterPath()
        clip_p.addRoundedRect(QRectF(target_rect), 4.0, 4.0)
        painter.setClipPath(clip_p)
    else:
        painter.setClipRect(target_rect)

    sr = scrim.scrim_rect
    grad = QLinearGradient(sr.left(), sr.top(), sr.left(), sr.bottom())
    mid_stop = max(0.20, min(0.65, scrim.fade_headroom / max(1, sr.height())))
    grad.setColorAt(0.0, QColor(0, 0, 0, 0))
    grad.setColorAt(mid_stop, QColor(0, 0, 0, 165))
    grad.setColorAt(1.0, QColor(0, 0, 0, 225))
    painter.setPen(Qt.NoPen)
    painter.setBrush(grad)
    painter.drawRect(sr)

    y_bot = target_rect.bottom() - 6
    text_left = target_rect.left() + 7
    text_w = max(20, target_rect.width() - 14)

    if scrim.has_stars and scrim.star_rect is not None:
        delegate._paint_star_bar(
            painter,
            target_rect,
            row,
            rating,
            is_hovered,
            is_selected,
            override_rect=scrim.star_rect,
            scrim_mode=True,
        )
        y_bot = scrim.star_rect.top() - 2

    if scrim.meta_lines:
        painter.setFont(delegate._font_detail)
        for meta_line in reversed(scrim.meta_lines):
            if y_bot - 12 < sr.top() + 2:
                break
            meta_rect = QRect(text_left, y_bot - 13, text_w, 13)
            _draw_shadowed_text(
                painter, meta_rect, meta_line, QColor(255, 255, 255, 215), Qt.ElideRight
            )
            y_bot -= 13

    if scrim.filename_text and y_bot - 12 >= sr.top() + 2:
        painter.setFont(delegate._font_detail)
        fn_rect = QRect(text_left, y_bot - 14, text_w, 14)
        _draw_shadowed_text(
            painter, fn_rect, scrim.filename_text, QColor("#FFFFFF"), Qt.ElideMiddle
        )
        y_bot -= 14

    if scrim.caption_text and y_bot - 13 >= sr.top() + 2:
        painter.setFont(
            delegate._font_caption_italic
            if scrim.caption_is_placeholder
            else delegate._font_header_sub
        )
        cap_rect = QRect(text_left, y_bot - 15, text_w, 15)
        cap_col = QColor(255, 255, 255, 200) if scrim.caption_is_placeholder else QColor("#FFFFFF")
        _draw_shadowed_text(painter, cap_rect, scrim.caption_text, cap_col, Qt.ElideRight)

    painter.restore()
