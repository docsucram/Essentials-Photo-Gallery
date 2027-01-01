"""
Centralized High-DPI Icon Provider with Theme Support.
Supports:
  - 'wlpg_aero': Windows Live Photo Gallery Classic Aero glossy/colorful vectors & PNGs.
  - 'fluent': Microsoft Fluent UI (Windows 11) style icons using qtawesome / vector glyphs.
  - 'minimal': Monochrome vector icons.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

# Ensure QtPy uses PySide6 if imported via qtawesome
os.environ.setdefault("QT_API", "pyside6")

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from src.utils.paths import get_icons_dir

_CURRENT_ICON_THEME: str = "wlpg_aero"
_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}
_AERO_RENDERER: Callable[[str, int], QIcon] | None = None
_QTA_MODULE: Any = None

# Fluent UI / Modern vector glyph mapping using QtAwesome
# Prefixes: msc (Microsoft / VS icons), ri (Remix Icon), fa5s (FontAwesome 5 Solid), mdi6 (Material Design 6)
_FLUENT_MAP: dict[str, tuple[str, str]] = {
    # File / Folder / Import
    "folder": ("msc.folder", "#0078D4"),
    "folder_open": ("msc.folder-opened", "#0078D4"),
    "open_with": ("ri.external-link-line", "#0078D4"),
    "open_file_location": ("ri.folder-shared-line", "#D97706"),
    "go_to_folder": ("mdi6.folder-image", "#0078D4"),
    "folder_add": ("msc.new-folder", "#107C41"),
    "folder_manager": ("mdi6.folder-cog-outline", "#0078D4"),
    "cloud": ("mdi6.cloud-outline", "#0078D4"),
    "pictures_library": ("mdi6.image-album", "#0078D4"),
    "albums": ("mdi6.image-album", "#0078D4"),
    "save_highlights_album": ("mdi6.star-box-multiple-outline", "#0078D4"),
    "export_all_slides": ("mdi6.image-multiple-outline", "#0078D4"),
    "videos_library": ("ri.film-line", "#0078D4"),
    "camera": ("ri.camera-line", "#0078D4"),
    "wifi_phone": ("mdi6.cellphone-wireless", "#0078D4"),
    "phone_link": ("mdi6.cellphone-link", "#0078D4"),
    "cameras": ("ri.camera-line", "#0078D4"),
    "subjects": ("mdi6.creation", "#0078D4"),
    "import": ("ri.download-cloud-2-line", "#107C41"),
    "options": ("msc.settings-gear", "#484644"),
    "settings": ("msc.settings-gear", "#484644"),
    "app_logo": ("ri.gallery-fill", "#0078D4"),
    "flower": ("ri.gallery-fill", "#0078D4"),
    "about": ("ri.gallery-fill", "#0078D4"),
    "about_photo_gallery": ("ri.gallery-fill", "#0078D4"),
    "photo_gallery": ("ri.gallery-fill", "#0078D4"),
    "qat_menu": ("ri.arrow-down-s-line", "#555555"),
    # Manage
    "delete": ("msc.trash", "#D83B01"),
    "recycle_bin": ("msc.trash", "#D83B01"),
    "trash": ("msc.trash", "#D83B01"),
    "copy": ("msc.copy", "#0078D4"),
    "duplicates": ("msc.files", "#0078D4"),
    "find_duplicates": ("msc.files", "#0078D4"),
    "cut": ("ri.scissors-cut-line", "#0078D4"),
    "trim_video": ("ri.scissors-cut-line", "#0078D4"),
    "paste": ("ri.clipboard-line", "#0078D4"),
    "select_all": ("msc.checklist", "#0078D4"),
    "deselect_all": ("ri.checkbox-blank-line", "#475569"),
    "hide_imported": ("ri.eye-off-line", "#0078D4"),
    "undo": ("ri.arrow-go-back-line", "#0078D4"),
    "redo": ("ri.arrow-go-forward-line", "#0078D4"),
    "rotate_ccw": ("ri.anticlockwise-2-line", "#0078D4"),
    "rotate_cw": ("ri.clockwise-2-line", "#0078D4"),
    "check": ("ri.check-line", "#107C41"),
    "confirm": ("ri.check-line", "#107C41"),
    "cross": ("ri.close-line", "#D83B01"),
    "cancel": ("ri.close-line", "#D83B01"),
    "clear_filters": ("ri.filter-off-line", "#D83B01"),
    # Find / Dates / Media
    "print": ("ri.printer-line", "#0078D4"),
    "panoramic": ("ri.landscape-line", "#0078D4"),
    "panorama": ("ri.landscape-line", "#0078D4"),
    "collage": ("ri.layout-masonry-line", "#0078D4"),
    "year_in_review": ("mdi6.calendar-star", "#0078D4"),
    "photo_fuse": ("ri.camera-lens-line", "#0078D4"),
    "fuse": ("ri.camera-lens-line", "#0078D4"),
    "calendar": ("msc.calendar", "#0078D4"),
    "dates": ("msc.calendar", "#0078D4"),
    "dates_grid": ("msc.calendar", "#0078D4"),
    "months": ("ri.calendar-event-line", "#0078D4"),
    "years": ("ri.calendar-2-line", "#0078D4"),
    "text_search": ("msc.search", "#0078D4"),
    "binoculars": ("msc.search", "#0078D4"),
    "edited": ("msc.edit", "#0078D4"),
    "not_edited": ("msc.edit", "#888888"),
    "not-edited": ("msc.edit", "#888888"),
    "orientation": ("ri.aspect-ratio-line", "#0078D4"),
    "media_type": ("ri.movie-line", "#881798"),
    "all_media": ("ri.gallery-line", "#0078D4"),
    "document": ("ri.file-text-line", "#0078D4"),
    "docs_all": ("ri.file-list-3-line", "#0078D4"),
    "screenshot": ("ri.screenshot-2-line", "#0F766E"),
    "best_shots": ("ri.sparkling-2-fill", "#D97706"),
    # Tags & People
    "tag": ("msc.tag", "#0078D4"),
    "tag_add": ("ri.price-tag-3-line", "#107C41"),
    "tag_as": ("ri.user-shared-line", "#0078D4"),
    "not_tagged": ("ri.price-tag-3-line", "#888888"),
    "tag_hierarchy": ("msc.list-tree", "#0078D4"),
    "person": ("msc.account", "#0078D4"),
    "people_tag": ("msc.account", "#0078D4"),
    "person_none": ("ri.user-unfollow-line", "#888888"),
    "person_question": ("ri.user-search-line", "#0078D4"),
    "batch_people": ("ri.group-line", "#0078D4"),
    "caption": ("ri.chat-new-line", "#0078D4"),
    "geotag": ("msc.globe", "#0078D4"),
    "globe": ("msc.globe", "#0078D4"),
    "world_map": ("msc.globe", "#0078D4"),
    "map_light": ("ri.map-2-line", "#0078D4"),
    "map_street": ("ri.road-map-line", "#107C41"),
    "map_satellite": ("mdi6.satellite-variant", "#005A9E"),
    "map_dark": ("ri.map-2-fill", "#60A5FA"),
    "view_area_grid": ("ri.grid-fill", "#0078D4"),
    "warning": ("ri.alert-line", "#FFB900"),
    "outlier": ("ri.alert-line", "#FFB900"),
    # Ratings & Flags
    "flag": ("ri.flag-fill", "#D83B01"),
    "flag_on": ("ri.flag-fill", "#D83B01"),
    "flag_off": ("ri.flag-line", "#888888"),
    "favourite": ("ri.heart-fill", "#E11D48"),
    "favourites": ("ri.heart-fill", "#E11D48"),
    "badges": ("mdi6.tag-heart-outline", "#0078D4"),
    "photo_grouping": ("mdi6.image-multiple-outline", "#0078D4"),
    "burst_stack": ("mdi6.image-multiple-outline", "#0078D4"),
    "pin": ("msc.pin", "#0078D4"),
    "pin_active": ("msc.pinned", "#D83B01"),
    "star": ("ri.star-fill", "#FFB900"),
    "rate": ("ri.star-fill", "#FFB900"),
    "rating": ("ri.star-fill", "#FFB900"),
    "star_filled": ("ri.star-fill", "#FFB900"),
    "star_empty": ("ri.star-line", "#888888"),
    # Navigation & View
    "nav_back": ("msc.arrow-left", "#0078D4"),
    "nav_forward": ("msc.arrow-right", "#0078D4"),
    "slideshow": ("ri.slideshow-3-line", "#0078D4"),
    "layout_grid": ("ri.grid-fill", "#0078D4"),
    "thumbnail_view": ("ri.grid-fill", "#0078D4"),
    "thumbnail_grid": ("ri.grid-fill", "#0078D4"),
    "view_details": ("ri.list-check-2", "#0078D4"),
    "layout_mosaic": ("ri.dashboard-line", "#0078D4"),
    "pane_left": ("msc.layout-sidebar-left", "#0078D4"),
    "pane_right": ("msc.layout-sidebar-right", "#0078D4"),
    "pane_bottom": ("msc.layout-panel", "#0078D4"),
    "filmstrip": ("ri.film-line", "#0078D4"),
    "image_basket": ("mdi6.basket-outline", "#0078D4"),
    "image_basket_add": ("mdi6.basket-plus-outline", "#0078D4"),
    "image_basket_remove": ("mdi6.basket-minus-outline", "#D83B01"),
    "tag_caption_pane": ("msc.layout-sidebar-right", "#0078D4"),
    "zoom_in": ("msc.zoom-in", "#0078D4"),
    "zoom_out": ("msc.zoom-out", "#0078D4"),
    "lock_zoom": ("mdi6.lock-outline", "#0078D4"),
    "fit_window": ("ri.aspect-ratio-line", "#0078D4"),
    "fit_photos": ("ri.focus-3-line", "#0078D4"),
    "actual_size": ("ri.fullscreen-line", "#0078D4"),
    "actual_pixels": ("ri.fullscreen-line", "#0078D4"),
    "reverse_sort": ("ri.arrow-up-down-line", "#0078D4"),
    "sort": ("ri.arrow-up-down-line", "#0078D4"),
    "group_by": ("ri.stack-line", "#0078D4"),
    "detail_all": ("ri.list-check-2", "#0078D4"),
    "detail_filename": ("msc.file", "#0078D4"),
    "detail_filesize": ("ri.hard-drive-2-line", "#0078D4"),
    "detail_date_taken": ("msc.calendar", "#0078D4"),
    "detail_dimensions": ("ri.aspect-ratio-line", "#0078D4"),
    "detail_date_modified": ("ri.time-line", "#0078D4"),
    # Photo Adjustments (Edit Tab)
    "auto_adjust": ("msc.wand", "#0078D4"),
    "crop": ("ri.crop-line", "#0078D4"),
    "red_eye": ("ri.eye-line", "#D83B01"),
    "retouch": ("fa5s.paint-brush", "#0078D4"),
    "spot_fix": ("fa5s.band-aid", "#0078D4"),
    "markup": ("ri.markup-line", "#0078D4"),
    "pen": ("ri.pen-nib-line", "#0078D4"),
    "highlighter": ("fa5s.highlighter", "#FFB900"),
    "arrow": ("ri.arrow-right-line", "#0078D4"),
    "rect": ("ri.checkbox-blank-line", "#0078D4"),
    "ellipse": ("ri.checkbox-blank-circle-line", "#0078D4"),
    "star_shape": ("ri.star-line", "#0078D4"),
    "blur": ("ri.blur-off-line", "#0078D4"),
    "pixelate": ("ri.grid-line", "#0078D4"),
    "magnify": ("ri.search-eye-line", "#0078D4"),
    "text": ("ri.text", "#0078D4"),
    "stamp": ("ri.award-line", "#0078D4"),
    "align_left": ("ri.align-left", "#0078D4"),
    "align_center": ("ri.align-center", "#0078D4"),
    "align_right": ("ri.align-right", "#0078D4"),
    "fill_bucket": ("ri.paint-fill", "#0078D4"),
    "swap": ("ri.arrow-left-right-line", "#0078D4"),
    "straighten": ("ri.ruler-line", "#0078D4"),
    "noise_reduction": ("ri.magic-line", "#0078D4"),
    "adjust_color": ("ri.palette-line", "#0078D4"),
    "color_adjust": ("ri.palette-line", "#0078D4"),
    "color_spectrum": ("ri.rainbow-line", "#FFB900"),
    "adjust_exposure": ("ri.sun-line", "#FFB900"),
    "exposure_adjust": ("ri.sun-line", "#FFB900"),
    "fine_tune": ("ri.equalizer-line", "#0078D4"),
    "depth_light": ("ri.contrast-2-line", "#0078D4"),
    "theme": ("ri.contrast-2-line", "#0078D4"),
    "copy_subject": ("ri.user-smile-line", "#0078D4"),
    "remove_background": ("ri.eraser-line", "#D83B01"),
    "save": ("ri.save-line", "#0078D4"),
    "revert_original": ("msc.discard", "#D83B01"),
    "revert": ("msc.discard", "#D83B01"),
    "restore": ("ri.refresh-line", "#0078D4"),
    "reset_angle": ("ri.refresh-line", "#0078D4"),
    "select_cursor": ("ri.cursor-line", "#0078D4"),
    "duplicate": ("ri.file-copy-line", "#0078D4"),
    "make_copy": ("ri.file-copy-line", "#0078D4"),
    "view_file": ("msc.file", "#0078D4"),
    "close_file": ("msc.close", "#D83B01"),
    "rename": ("msc.edit", "#0078D4"),
    "rename_file": ("msc.edit", "#0078D4"),
    "rename_photo": ("msc.edit", "#0078D4"),
    "resize": ("ri.aspect-ratio-line", "#0078D4"),
    "resize_photo": ("ri.aspect-ratio-line", "#0078D4"),
    "rated_higher": ("msc.arrow-up", "#0078D4"),
    "rated_lower": ("msc.arrow-down", "#0078D4"),
    "rated_only": ("ri.equalizer-line", "#0078D4"),
    "boolean_and": ("ri.add-line", "#0078D4"),
    # Create Tools & Creative UI
    "eyedropper": ("ri.sip-line", "#0078D4"),
    "pipette": ("ri.sip-line", "#0078D4"),
    "brush": ("fa5s.paint-brush", "#0078D4"),
    "eraser": ("fa5s.eraser", "#D83B01"),
    "compare": ("ri.split-cells-horizontal", "#0078D4"),
    "add_region": ("ri.shape-2-line", "#0078D4"),
    "shuffle": ("ri.shuffle-line", "#0078D4"),
    "face": ("msc.account", "#0078D4"),
    "refresh": ("msc.refresh", "#0078D4"),
    "invert": ("ri.contrast-drop-line", "#0078D4"),
    "swatch_red": ("fa5s.circle", "#DC2626"),
    "swatch_blue": ("fa5s.circle", "#2563EB"),
    "swatch_green": ("fa5s.circle", "#16A34A"),
    "swatch_warm": ("fa5s.sun", "#F59E0B"),
    "swatch_cool": ("fa5s.snowflake", "#0284C7"),
    "plus": ("msc.add", "#107C10"),
    "minus": ("msc.remove", "#D83B01"),
    "play": ("ri.play-fill", "#0078D4"),
    "pause": ("ri.pause-fill", "#0078D4"),
    "stop": ("ri.stop-fill", "#0078D4"),
    "volume": ("ri.volume-up-fill", "#0078D4"),
    "volume_low": ("ri.volume-down-fill", "#0078D4"),
    "volume_mute": ("ri.volume-mute-fill", "#666666"),
}


class _IconProviderSignals(QObject):
    theme_changed = Signal(str)


signals = _IconProviderSignals()


def set_aero_renderer(renderer: Callable[[str, int], QIcon]) -> None:
    """Registers the procedural WLPG Classic Aero icon renderer from ribbon_toolbar."""
    global _AERO_RENDERER
    _AERO_RENDERER = renderer


def set_icon_theme(theme_name: str) -> None:
    """Sets the active icon theme ('wlpg_aero', 'fluent', 'minimal')."""
    global _CURRENT_ICON_THEME
    if theme_name in ("wlpg_aero", "fluent", "minimal"):
        _CURRENT_ICON_THEME = theme_name
        _ICON_CACHE.clear()
        signals.theme_changed.emit(theme_name)


def get_icon_theme() -> str:
    """Returns the current icon theme name."""
    return _CURRENT_ICON_THEME


def _render_fluent_slash_icon(color: str = "#0078D4") -> QIcon:
    """Renders a crisp Fluent vector forward slash for boolean OR, distinctly contrasting with + (AND)."""
    icon = QIcon()
    for sz in (12, 14, 16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(color), max(1.8, sz * 0.12), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        s = float(sz)
        p.drawLine(QPointF(s * 0.25, s * 0.80), QPointF(s * 0.75, s * 0.20))
        p.end()
        icon.addPixmap(pm)
    return icon


def _render_fluent_lock_zoom_icon(color: str = "#0078D4") -> QIcon:
    """Renders a crisp Fluent/Minimalist magnifying glass with a small padlock badge."""
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(sz)
        pen = QPen(QColor(color), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(s * 0.42, s * 0.42), s * 0.27, s * 0.27)
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.84))
        # Small padlock badge at bottom-right
        p.drawArc(QRectF(s * 0.56, s * 0.48, s * 0.22, s * 0.22), 0, 180 * 16)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(s * 0.52, s * 0.60, s * 0.30, s * 0.24), 1.8, 1.8)
        p.end()
        icon.addPixmap(pm)
    return icon


_THEME_ASSET_FILES: dict[str, set[str]] = {}


def _get_theme_asset_files(theme_dir: Path) -> set[str]:
    """Cache directory filenames per icon theme so get_icon() avoids ~1,200 os.stat() calls on launch."""
    key = str(theme_dir)
    cached = _THEME_ASSET_FILES.get(key)
    if cached is not None:
        return cached
    files: set[str] = set()
    try:
        if theme_dir.is_dir():
            with os.scandir(theme_dir) as it:
                for entry in it:
                    if entry.is_file():
                        files.add(entry.name)
    except OSError:
        pass
    _THEME_ASSET_FILES[key] = files
    return files


def _render_fluent_smart_album_icon(minimal: bool = False) -> QIcon:
    """Renders a crisp gold Smart Album star with a '+' badge for Fluent and Minimalist packs."""
    import math as _math
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(sz)
        cx, cy, r_out, r_in = s * 0.44, s * 0.46, s * 0.36, s * 0.16
        star_pts = []
        for k in range(10):
            ang = -_math.pi / 2 + k * (_math.pi / 5)
            rad = r_out if k % 2 == 0 else r_in
            star_pts.append(QPointF(cx + rad * _math.cos(ang), cy + rad * _math.sin(ang)))
        p.setPen(QPen(QColor("#92400E" if not minimal else "#525252"), max(1.0, s * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#FBBF24" if not minimal else "#F59E0B"))
        p.drawPolygon(QPolygonF(star_pts))
        bx, by, br = s * 0.74, s * 0.74, s * 0.21
        p.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.07)))
        p.setBrush(QColor("#16A34A" if not minimal else "#333333"))
        p.drawEllipse(QPointF(bx, by), br, br)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.4, s * 0.09), Qt.SolidLine, Qt.RoundCap))
        arm = br * 0.52
        p.drawLine(QPointF(bx - arm, by), QPointF(bx + arm, by))
        p.drawLine(QPointF(bx, by - arm), QPointF(bx, by + arm))
        p.end()
        icon.addPixmap(pm)
    return icon


def _render_fluent_html_story_icon(minimal: bool = False) -> QIcon:
    """Draw a crisp browser/story frame with a play triangle and </> badge for HTML story export."""
    icon = QIcon()
    stroke = QColor("#334155" if minimal else "#0F4C81")
    accent = QColor("#525252" if minimal else "#0078D4")
    play_col = QColor("#334155" if minimal else "#E11D64")
    for s in (16, 20, 24, 32, 48):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        # Browser card outline
        card_r = QRectF(s * 0.10, s * 0.14, s * 0.72, s * 0.62)
        p.setPen(QPen(stroke, max(1.1, s * 0.06)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(card_r, s * 0.08, s * 0.08)
        # Top window bar
        bar_r = QRectF(s * 0.10, s * 0.14, s * 0.72, s * 0.16)
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(bar_r, s * 0.07, s * 0.07)
        p.drawRect(QRectF(s * 0.10, s * 0.22, s * 0.72, s * 0.08))
        # Tiny window dots
        p.setBrush(QColor("#FFFFFF"))
        dr = max(0.8, s * 0.025)
        for dx in (0.19, 0.27, 0.35):
            p.drawEllipse(QPointF(s * dx, s * 0.22), dr, dr)
        # Center story play triangle
        p.setBrush(play_col)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.38, s * 0.39),
            QPointF(s * 0.38, s * 0.63),
            QPointF(s * 0.58, s * 0.51),
        ]))
        # Bottom-right </> code badge
        badge = QRectF(s * 0.46, s * 0.60, s * 0.46, s * 0.28)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.04)))
        p.setBrush(accent)
        p.drawRoundedRect(badge, s * 0.08, s * 0.08)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.1, s * 0.055), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        # '<' chevron
        p.drawLine(QPointF(s * 0.60, s * 0.68), QPointF(s * 0.53, s * 0.74))
        p.drawLine(QPointF(s * 0.53, s * 0.74), QPointF(s * 0.60, s * 0.80))
        # '/' slash
        p.drawLine(QPointF(s * 0.71, s * 0.66), QPointF(s * 0.67, s * 0.82))
        # '>' chevron
        p.drawLine(QPointF(s * 0.78, s * 0.68), QPointF(s * 0.85, s * 0.74))
        p.drawLine(QPointF(s * 0.85, s * 0.74), QPointF(s * 0.78, s * 0.80))
        p.end()
        icon.addPixmap(pm)
    return icon


def _render_fluent_motion_photo_icon(minimal: bool = False) -> QIcon:
    """Renders concentric live-photo rings (solid inner + dashed outer) for Fluent/Minimalist packs."""
    icon = QIcon()
    outer_col = QColor("#334155" if minimal else "#0078D4")
    inner_col = QColor("#525252" if minimal else "#D97706")
    for sz in (16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(sz)
        cx, cy = s * 0.50, s * 0.50
        p.setBrush(Qt.NoBrush)
        outer_pen = QPen(outer_col, max(1.1, s * 0.068), Qt.DashLine, Qt.RoundCap)
        outer_pen.setDashPattern([2.0, 2.0])
        p.setPen(outer_pen)
        p.drawEllipse(QPointF(cx, cy), s * 0.37, s * 0.37)
        p.setPen(QPen(inner_col, max(1.2, s * 0.075), Qt.SolidLine))
        p.drawEllipse(QPointF(cx, cy), s * 0.22, s * 0.22)
        p.setPen(Qt.NoPen)
        p.setBrush(inner_col)
        p.drawEllipse(QPointF(cx, cy), s * 0.09, s * 0.09)
        p.end()
        icon.addPixmap(pm)
    return icon


def _render_fluent_hdr_badge_icon(minimal: bool = False) -> QIcon:
    """Renders a crisp rounded HDR pill icon for Fluent/Minimalist packs."""
    from PySide6.QtGui import QFont

    icon = QIcon()
    fg = QColor("#1F2937" if minimal else "#92400E")
    bg = QColor("#F3F4F6" if minimal else "#FEF3C7")
    brd = QColor("#475569" if minimal else "#B45309")
    for sz in (16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(sz)
        pill = QRectF(s * 0.06, s * 0.24, s * 0.88, s * 0.52)
        p.setPen(QPen(brd, max(1.0, s * 0.055)))
        p.setBrush(bg)
        p.drawRoundedRect(pill, s * 0.14, s * 0.14)
        hf = QFont("Segoe UI")
        hf.setPixelSize(max(5, int(round(s * 0.30))))
        hf.setBold(True)
        p.setFont(hf)
        p.setPen(fg)
        p.drawText(pill, Qt.AlignCenter, "HDR")
        p.end()
        icon.addPixmap(pm)
    return icon


def _render_fluent_best_shots_icon(minimal: bool = False) -> QIcon:
    """Renders a framed landscape photo card with a gold 4-point sparkle badge."""
    import math as _math

    icon = QIcon()
    border_col = QColor("#334155" if minimal else "#0078D4")
    sky_col = QColor("#E2E8F0" if minimal else "#DBEAFE")
    mtn_back = QColor("#64748B" if minimal else "#0078D4")
    mtn_front = QColor("#475569" if minimal else "#0F766E")
    sun_col = QColor("#FDE68A" if not minimal else "#CBD5E1")
    for sz in (16, 20, 24, 32, 48):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(sz)
        card = QRectF(s * 0.09, s * 0.20, s * 0.72, s * 0.68)
        p.setPen(QPen(border_col, max(1.0, s * 0.058)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(card, max(1.2, s * 0.08), max(1.2, s * 0.08))
        inner = QRectF(s * 0.16, s * 0.27, s * 0.58, s * 0.46)
        p.save()
        p.setClipRect(inner)
        p.setPen(Qt.NoPen)
        p.setBrush(sky_col)
        p.drawRect(inner)
        p.setBrush(sun_col)
        p.drawEllipse(QPointF(s * 0.30, s * 0.39), s * 0.055, s * 0.055)
        p.setBrush(mtn_back)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.16, s * 0.73),
            QPointF(s * 0.37, s * 0.46),
            QPointF(s * 0.56, s * 0.73),
        ]))
        p.setBrush(mtn_front)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.35, s * 0.73),
            QPointF(s * 0.55, s * 0.50),
            QPointF(s * 0.74, s * 0.73),
        ]))
        p.restore()
        scx, scy, r_out, r_in = s * 0.77, s * 0.23, s * 0.22, s * 0.065
        sparkle = QPolygonF([
            QPointF(
                scx + (r_out if k % 2 == 0 else r_in) * _math.cos(-_math.pi / 2 + k * _math.pi / 4),
                scy + (r_out if k % 2 == 0 else r_in) * _math.sin(-_math.pi / 2 + k * _math.pi / 4),
            )
            for k in range(8)
        ])
        p.setPen(QPen(QColor("#B45309"), max(0.9, s * 0.045), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#F59E0B"))
        p.drawPolygon(sparkle)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FEF08A"))
        p.drawEllipse(QPointF(scx, scy), s * 0.04, s * 0.04)
        p.end()
        icon.addPixmap(pm)
    return icon


def get_icon(kind: str, size: int = 20, color_override: str | None = None) -> QIcon:
    """
    Returns a cached high-DPI QIcon for the given action/kind, tailored to the active icon theme.
    Falls back gracefully if an asset or vector font is missing.
    """
    key = (kind, _CURRENT_ICON_THEME, size)
    if key in _ICON_CACHE and color_override is None:
        return _ICON_CACHE[key]

    icon: QIcon | None = None

    # Check for direct PNG/SVG file asset in assets/icons/<theme>/ using cached directory listing
    assets_dir = get_icons_dir()
    theme_dir = assets_dir / _CURRENT_ICON_THEME
    theme_files = _get_theme_asset_files(theme_dir)
    if f"{kind}.png" in theme_files:
        icon = QIcon(str(theme_dir / f"{kind}.png"))
    elif f"{kind}.svg" in theme_files:
        icon = QIcon(str(theme_dir / f"{kind}.svg"))

    # Fluent Theme custom forward slash for boolean OR and lock_zoom badge
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind in ("boolean_or", "slash"):
        tint = color_override if color_override else ("#333333" if _CURRENT_ICON_THEME == "minimal" else "#0078D4")
        icon = _render_fluent_slash_icon(tint)
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "lock_zoom":
        tint = color_override if color_override else ("#333333" if _CURRENT_ICON_THEME == "minimal" else "#0078D4")
        icon = _render_fluent_lock_zoom_icon(tint)
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "save_smart_album":
        icon = _render_fluent_smart_album_icon(minimal=(_CURRENT_ICON_THEME == "minimal"))
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "export_html_story":
        icon = _render_fluent_html_story_icon(minimal=(_CURRENT_ICON_THEME == "minimal"))
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "motion_photo":
        icon = _render_fluent_motion_photo_icon(minimal=(_CURRENT_ICON_THEME == "minimal"))
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "hdr_badge":
        icon = _render_fluent_hdr_badge_icon(minimal=(_CURRENT_ICON_THEME == "minimal"))
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal") and kind == "best_shots":
        icon = _render_fluent_best_shots_icon(minimal=(_CURRENT_ICON_THEME == "minimal"))

    # Fluent Theme via QtAwesome
    if icon is None and _CURRENT_ICON_THEME in ("fluent", "minimal"):
        global _QTA_MODULE
        if _QTA_MODULE is None:
            try:
                import qtawesome as qta
                _QTA_MODULE = qta
            except Exception:
                _QTA_MODULE = False

        if _QTA_MODULE:
            try:
                glyph_spec = _FLUENT_MAP.get(kind)
                if glyph_spec is not None:
                    glyph_name, default_color = glyph_spec
                    tint = (
                        color_override
                        if color_override
                        else ("#333333" if _CURRENT_ICON_THEME == "minimal" else default_color)
                    )
                    icon = _QTA_MODULE.icon(glyph_name, color=tint)
            except Exception:
                icon = None

    # WLPG Classic Aero Theme (or fallback if fluent glyph wasn't found)
    if icon is None and _AERO_RENDERER is not None:
        try:
            icon = _AERO_RENDERER(kind, size)
        except Exception:
            icon = None

    if icon is None:
        icon = QIcon()

    if color_override is None:
        _ICON_CACHE[key] = icon
    return icon


from src.ui.wlpg_icons import (  # noqa: E402
    ARROW_DROPDOWN_PATH,
    _render_aero_raw,
    make_person_avatar_pixmap,
    make_rainbow_color_wheel_icon,
    make_symbol_icon,
)

set_aero_renderer(_render_aero_raw)


def make_wlpg_icon(kind: str, size: int = 20) -> QIcon:
    """Returns a High-DPI icon respecting the active icon theme (WLPG Aero, Fluent, Minimalist)."""
    return get_icon(kind, size)


__all__ = [
    "ARROW_DROPDOWN_PATH",
    "get_icon",
    "get_icon_theme",
    "make_person_avatar_pixmap",
    "make_rainbow_color_wheel_icon",
    "make_symbol_icon",
    "make_wlpg_icon",
    "set_aero_renderer",
    "set_icon_theme",
    "signals",
]
