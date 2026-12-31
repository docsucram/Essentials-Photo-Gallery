"""
AlbumsView — Visual Photo-Stack Directory for Static Albums and Smart Albums.
Mirrors the visual polish of Gallery Grid and People Directory with boxless
fanned photo stacks, built-in Smart Albums (Favourites, Picked, Rejected),
ThemeTokens styling, zoom scaling, async loading, and context menus.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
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
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.ui.icon_provider import make_wlpg_icon
from src.ui.smart_album_visibility import (
    BUILTIN_SMART_PREF_DEFS,
    load_builtin_smart_visibility_prefs,
    make_maintenance_glyph_pixmap,
    populate_maintenance_visibility_submenu,
    save_builtin_smart_visibility_prefs,
)
from src.ui.theme_tokens import get_theme_tokens, menu_stylesheet, scrollbar_qss

logger = logging.getLogger(__name__)

_BUILTIN_SMART_DEFS: tuple[tuple[int, str, str, str], ...] = (
    (-1, "favourites", "Favourites", "COALESCE(m.is_favourite, 0) = 1"),
    (-2, "picked", "Picked", "COALESCE(m.flag, 0) = 1"),
    (-3, "rejected", "Rejected", "COALESCE(m.is_rejected, 0) = 1"),
    (-5, "unflagged", "Unflagged", "COALESCE(m.flag, 0) = 0 AND COALESCE(m.is_rejected, 0) = 0"),
    (-4, "recently_added", "Recently Added", "COALESCE(m.added_at, m.mtime, 0) >= CAST(strftime('%s', 'now', '-30 days') AS INTEGER)"),
    (-6, "last_import", "Last Import", ""),
)

_MAINTENANCE_CARD_IDS: dict[str, int] = {
    "ungeotagged": -101,
    "missing_date": -102,
    "unrated": -103,
    "untagged": -104,
    "untagged_people": -105,
    "offline_missing": -106,
}


def _make_title_glyph_pixmap(kind: str, size: int = 13, *, color_hex: str = "#64748B") -> QPixmap:
    """Render a crisp 13 px glyph for built-in Smart Album or Library Maintenance card titles."""
    if kind == "smart":
        return make_wlpg_icon("star_filled", size).pixmap(size, size)
    if kind == "last_import":
        return make_wlpg_icon("import", size).pixmap(size, size)
    return make_maintenance_glyph_pixmap(kind, size, color_hex=color_hex)


def render_album_stack_pixmap(
    thumbs: list[QPixmap],
    is_smart: bool = False,
    is_dark: bool = False,
    width: int = 176,
    height: int = 136,
    *,
    theme_name: str | None = None,
) -> QPixmap:
    """
    Composite up to 3 thumbnails into a fanned photo-stack preview pixmap,
    scaling proportions cleanly to (width, height) and styled via ThemeTokens.
    """
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    pm = QPixmap(width, height)
    pm.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    scale_x = width / 176.0
    scale_y = height / 136.0
    scale = min(scale_x, scale_y)
    card_w = max(48, round(142 * scale_x))
    card_h = max(36, round(110 * scale_y))
    rad_outer = max(3, round(5 * scale))
    rad_inner = max(2, round(3 * scale))
    frame_pad = max(2, round(3 * scale))
    icon_sz = max(16, round(28 * scale))

    cx = width / 2.0
    cy = height / 2.0 + 1.0 * scale

    frame_bg = QColor(tok.bg_elevated)
    frame_border = QColor(tok.border_strong or tok.border_subtle)
    empty_fill = QColor(tok.bg_card)
    shadow_col = QColor(0, 0, 0, 60 if tok.is_dark else 36)

    def _draw_layer(
        angle_deg: float,
        dx: float,
        dy: float,
        img_pm: QPixmap | None,
        draw_placeholder_icon: bool = False,
    ) -> None:
        painter.save()
        painter.translate(cx + dx * scale, cy + dy * scale)
        painter.rotate(angle_deg)

        outer = QRect(-card_w // 2, -card_h // 2, card_w, card_h)
        sh_dx = max(1, round(2 * scale))
        sh_dy = max(2, round(3 * scale))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow_col)
        painter.drawRoundedRect(outer.adjusted(sh_dx, sh_dy, sh_dx, sh_dy), rad_outer, rad_outer)

        painter.setBrush(frame_bg)
        painter.setPen(QPen(frame_border, 1.0))
        painter.drawRoundedRect(outer, rad_outer, rad_outer)

        inner = outer.adjusted(frame_pad, frame_pad, -frame_pad, -frame_pad)
        clip = QPainterPath()
        clip.addRoundedRect(inner, rad_inner, rad_inner)
        painter.setClipPath(clip)

        if img_pm is not None and not img_pm.isNull():
            scaled = img_pm.scaled(
                inner.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = (scaled.width() - inner.width()) // 2
            sy = (scaled.height() - inner.height()) // 2
            painter.drawPixmap(inner.topLeft(), scaled, QRect(sx, sy, inner.width(), inner.height()))
        else:
            painter.fillRect(inner, empty_fill)
            if draw_placeholder_icon:
                ico = make_wlpg_icon("star_filled" if is_smart else "pictures_library", icon_sz)
                ico_pm = ico.pixmap(icon_sz, icon_sz)
                painter.drawPixmap(
                    inner.center().x() - icon_sz // 2,
                    inner.center().y() - icon_sz // 2,
                    ico_pm,
                )
        painter.restore()

    if len(thumbs) >= 3:
        _draw_layer(-5.0, -7.0, 2.0, thumbs[2])
        _draw_layer(4.5, 7.0, 1.0, thumbs[1])
        _draw_layer(0.0, 0.0, 0.0, thumbs[0])
    elif len(thumbs) == 2:
        _draw_layer(-4.5, -6.0, 1.0, thumbs[1])
        _draw_layer(1.5, 3.0, 0.0, thumbs[0])
    elif len(thumbs) == 1:
        _draw_layer(4.0, 5.0, 2.0, None)
        _draw_layer(-1.0, -2.0, 0.0, thumbs[0])
    else:
        _draw_layer(3.5, 5.0, 2.0, None)
        _draw_layer(-1.0, -2.0, 0.0, None, draw_placeholder_icon=True)

    painter.end()
    return pm


class _AlbumsDataSignals(QObject):
    """Signals emitted by _AlbumsDataWorker on completion."""

    # (generation, static_albums, smart_albums, all_blobs, backfill_tasks, maintenance_albums)
    data_ready = Signal(int, object, object, object, object, object)
    finished = Signal(int)


class _AlbumsDataWorker(QRunnable):
    """Background worker fetching album counts, preview IDs, and cached WebP blobs."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        generation: int,
        include_private: bool,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.generation = int(generation)
        self.include_private = bool(include_private)
        self.cancel_flag = cancel_flag
        self.signals = _AlbumsDataSignals()

    def _fetch_builtin_smart_albums(self, repo: CatalogRepository) -> list[dict[str, Any]]:
        conn = self.engine.catalog_conn()
        priv_clause = repo._private_folder_clause("f")
        base_where = (
            "COALESCE(m.is_missing, 0) = 0 "
            "AND m.live_companion_for_id IS NULL "
            "AND (m.stack_parent_id IS NULL OR m.stack_parent_id = m.id) "
            f"AND {priv_clause}"
        )
        out: list[dict[str, Any]] = []
        for neg_id, key, name, pred in _BUILTIN_SMART_DEFS:
            if self.cancel_flag.is_set():
                break
            if key == "last_import":
                li_ids = repo.get_latest_import_batch_media_ids(include_private=self.include_private)
                out.append(
                    {
                        "id": neg_id,
                        "name": name,
                        "builtin_key": key,
                        "item_count": len(li_ids),
                        "_cand_ids": li_ids[:20],
                    }
                )
                continue
            cnt_row = conn.execute(
                f"SELECT COUNT(*) FROM media m JOIN folders f ON f.id = m.folder_id WHERE {base_where} AND ({pred});"
            ).fetchone()
            order_col = (
                "COALESCE(m.added_at, m.mtime, 0) DESC, m.id DESC"
                if key == "recently_added"
                else "m.date_taken DESC, m.id DESC"
            )
            id_rows = conn.execute(
                f"""
                SELECT m.id FROM media m JOIN folders f ON f.id = m.folder_id
                WHERE {base_where} AND ({pred})
                ORDER BY {order_col} LIMIT 20;
                """
            ).fetchall()
            out.append(
                {
                    "id": neg_id,
                    "name": name,
                    "builtin_key": key,
                    "item_count": int((cnt_row[0] if cnt_row else 0) or 0),
                    "_cand_ids": [int(r["id"]) for r in id_rows],
                }
            )
        return out

    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            repo = CatalogRepository(self.engine)
            repo.set_include_private(self.include_private)
            thumb_repo = ThumbnailRepository(self.engine)

            static_albums: list[dict[str, Any]] = []
            try:
                static_albums = repo.get_albums_with_counts()
                for a in static_albums:
                    if self.cancel_flag.is_set():
                        return
                    a["_cand_ids"] = repo.get_album_preview_media_ids(int(a["id"]), limit=20)
            except Exception as exc:
                logger.debug("Failed to load static albums: %s", exc)
                static_albums = []

            smart_albums: list[dict[str, Any]] = []
            try:
                smart_albums.extend(self._fetch_builtin_smart_albums(repo))
            except Exception as exc:
                logger.debug("Failed to load built-in smart albums: %s", exc)

            try:
                user_smart = repo.get_smart_albums_with_counts()
                for s in user_smart:
                    if self.cancel_flag.is_set():
                        return
                    s["_cand_ids"] = repo.get_smart_album_preview_media_ids(
                        s.get("rules_dict") or s.get("rules_json") or {},
                        limit=20,
                        cover_media_id=None,
                    )
                smart_albums.extend(user_smart)
            except Exception as exc:
                logger.debug("Failed to load user smart albums: %s", exc)

            maintenance_albums: list[dict[str, Any]] = []
            try:
                for m in repo.get_library_maintenance_summaries():
                    mkey = str(m["key"])
                    maintenance_albums.append(
                        {
                            "id": _MAINTENANCE_CARD_IDS.get(mkey, -199),
                            "name": str(m["name"]),
                            "builtin_key": f"maintenance:{mkey}",
                            "maintenance_key": mkey,
                            "description": str(m.get("description") or ""),
                            "item_count": int(m.get("item_count") or 0),
                            "_cand_ids": [int(mid) for mid in (m.get("preview_media_ids") or ())],
                        }
                    )
            except Exception as exc:
                logger.debug("Failed to load library maintenance summaries: %s", exc)

            if self.cancel_flag.is_set():
                return

            all_cand_ids: list[int] = []
            for a in static_albums:
                all_cand_ids.extend(a.get("_cand_ids") or [])
            for s in smart_albums:
                all_cand_ids.extend(s.get("_cand_ids") or [])
            for m in maintenance_albums:
                all_cand_ids.extend(m.get("_cand_ids") or [])

            all_blobs = (
                thumb_repo.get_webp_blobs_batch(list(dict.fromkeys(all_cand_ids)))
                if all_cand_ids
                else {}
            )

            backfill_tasks: list[tuple[bool, int, int, list[int]]] = []
            for is_smart, album_list in ((False, static_albums), (True, smart_albums), (True, maintenance_albums)):
                for alb in album_list:
                    if alb.get("maintenance_key") == "offline_missing":
                        continue
                    cand_ids: list[int] = alb.get("_cand_ids") or []
                    cached_count = sum(1 for mid in cand_ids[:3] if mid in all_blobs)
                    uncached = [mid for mid in cand_ids if mid not in all_blobs]
                    needed = 3 - min(3, sum(1 for mid in cand_ids if mid in all_blobs))
                    if needed > 0 and uncached:
                        backfill_tasks.append((is_smart, int(alb["id"]), needed, uncached))
                    elif not is_smart and uncached and cached_count >= 0:
                        explicit_cover = alb.get("cover_media_id")
                        if explicit_cover is not None and int(explicit_cover) in uncached:
                            backfill_tasks.append((False, int(alb["id"]), 1, [int(explicit_cover)]))

            if not self.cancel_flag.is_set():
                try:
                    self.signals.data_ready.emit(
                        self.generation, static_albums, smart_albums, all_blobs, backfill_tasks, maintenance_albums
                    )
                except RuntimeError:
                    pass
        finally:
            self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


class _AlbumStackCard(QFrame):
    """Boxless clickable album card displaying a fanned 3-photo stack, title, and count."""

    open_requested = Signal(int)
    builtin_open_requested = Signal(str)
    rename_requested = Signal(int, str)
    delete_requested = Signal(int, str)
    edit_rules_requested = Signal(int)
    set_cover_requested = Signal(int, str)
    open_folder_manager_requested = Signal()
    hide_builtin_requested = Signal(str)
    builtin_smart_albums_changed = Signal()

    def __init__(
        self,
        album_id: int,
        name: str,
        item_count: int,
        thumbs: list[QPixmap],
        is_smart: bool = False,
        is_dark: bool = False,
        *,
        builtin_key: str | None = None,
        description: str = "",
        theme_name: str | None = None,
        card_width: int = 194,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.album_id = album_id
        self.album_name = name
        self.item_count = item_count
        self.is_smart = is_smart
        self.builtin_key = builtin_key
        self._description = str(description or "")
        self._is_dark = is_dark
        self._theme_name = theme_name
        self._card_width = card_width
        self._thumbs: list[QPixmap] = list(thumbs)

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        cnt_lbl = f"{item_count:,} item{'s' if item_count != 1 else ''}"
        self.setToolTip(f"{name} ({cnt_lbl})\n{self._description}" if self._description else f"{name} ({cnt_lbl})")

        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(5)
        v.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.lbl_stack = QLabel(self)
        self.lbl_stack.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_stack.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        v.addWidget(self.lbl_stack, 0, Qt.AlignmentFlag.AlignHCenter)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(5)
        title_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_glyph = QLabel(self)
        self.lbl_glyph.setFixedSize(14, 14)
        self.lbl_glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_glyph.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        glyph_kind = builtin_key
        if glyph_kind is not None:
            tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
            self.lbl_glyph.setPixmap(_make_title_glyph_pixmap(glyph_kind, 13, color_hex=tok.text_secondary))
            title_row.addWidget(self.lbl_glyph)
        else:
            self.lbl_glyph.hide()

        self.lbl_name = QLabel(self)
        self.lbl_name.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        title_row.addWidget(self.lbl_name)
        v.addLayout(title_row)

        cnt_text = f"{item_count:,} item{'s' if item_count != 1 else ''}"
        self.lbl_count = QLabel(cnt_text, self)
        self.lbl_count.setFont(QFont("Segoe UI", 8))
        self.lbl_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        v.addWidget(self.lbl_count)

        self.set_card_width(card_width)
        self._apply_style()

    def set_card_width(self, card_width: int) -> None:
        self._card_width = max(AlbumsView.MIN_CARD_SIZE, min(AlbumsView.MAX_CARD_SIZE, int(card_width)))
        card_h = round(self._card_width * 204 / 194)
        stack_w = max(96, self._card_width - 18)
        stack_h = max(72, round(stack_w * 136 / 176))
        self.setFixedSize(self._card_width, card_h)
        self.lbl_stack.setFixedSize(stack_w, stack_h)

        fm = QFontMetrics(self.lbl_name.font())
        glyph_w = 19 if not self.lbl_glyph.isHidden() else 0
        max_text_w = max(60, self._card_width - 20 - glyph_w)
        self.lbl_name.setText(fm.elidedText(self.album_name, Qt.TextElideMode.ElideRight, max_text_w))
        self.update_thumbs(self._thumbs)

    def update_album_data(self, item_count: int, thumbs: list[QPixmap]) -> None:
        """Update item count label, tooltip, and 3-photo stack pixmap in place."""
        self.item_count = int(item_count)
        cnt_text = f"{self.item_count:,} item{'s' if self.item_count != 1 else ''}"
        self.lbl_count.setText(cnt_text)
        self.setToolTip(
            f"{self.album_name} ({cnt_text})\n{self._description}" if self._description else f"{self.album_name} ({cnt_text})"
        )
        self.update_thumbs(thumbs)

    def update_thumbs(self, thumbs: list[QPixmap]) -> None:
        """Re-render and update this card's 3-photo stack pixmap in place."""
        self._thumbs = list(thumbs)
        self.lbl_stack.setPixmap(
            render_album_stack_pixmap(
                self._thumbs,
                is_smart=self.is_smart or self.builtin_key is not None,
                is_dark=self._is_dark,
                width=self.lbl_stack.width(),
                height=self.lbl_stack.height(),
                theme_name=self._theme_name,
            )
        )

    def _apply_style(self) -> None:
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        hover_col = QColor(tok.bg_hover)
        hover_col.setAlpha(180 if tok.is_dark else 160)
        hover_rgba = f"rgba({hover_col.red()}, {hover_col.green()}, {hover_col.blue()}, {hover_col.alpha()})"
        self.setStyleSheet(
            "_AlbumStackCard { background-color: transparent; border: 1px solid transparent; border-radius: 8px; }"
            f"_AlbumStackCard:hover {{ background-color: {hover_rgba}; border: 1px solid {tok.border_subtle}; }}"
        )
        self.lbl_glyph.setStyleSheet("background: transparent; border: none;")
        self.lbl_name.setStyleSheet(f"color: {tok.text_primary}; background: transparent; border: none;")
        self.lbl_count.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self.builtin_key is not None:
                self.builtin_open_requested.emit(self.builtin_key)
            else:
                self.open_requested.emit(self.album_id)
            event.accept()
            return
        super().mousePressEvent(event)

    def _build_context_menu(self) -> tuple[QMenu, dict[str, Any]]:
        menu = QMenu(self)
        actions: dict[str, Any] = {}
        if self.builtin_key is not None:
            actions["open"] = menu.addAction(
                "Open" if self.builtin_key.startswith("maintenance:") else "Open Smart Album"
            )
            if self.builtin_key == "maintenance:offline_missing":
                actions["folder_manager"] = menu.addAction("Open Folder Manager…")
            elif self.builtin_key == "last_import":
                menu.addSeparator()
                actions["hide_builtin"] = menu.addAction("Hide Last Import")
            return menu, actions

        actions["open"] = menu.addAction("Open Album" if not self.is_smart else "Open Smart Album")
        if self.is_smart:
            actions["edit"] = menu.addAction("Edit Rules...")
        else:
            act_set_cover = menu.addAction("Set Album Cover...")
            act_set_cover.setEnabled(self.item_count > 0)
            actions["set_cover"] = act_set_cover
        actions["rename"] = menu.addAction("Rename Album..." if not self.is_smart else "Rename Smart Album...")
        menu.addSeparator()
        actions["delete"] = menu.addAction("Delete Album" if not self.is_smart else "Delete Smart Album")
        return menu, actions

    def contextMenuEvent(self, event: Any) -> None:
        menu, actions = self._build_context_menu()
        chosen = menu.exec(event.globalPos())
        if chosen is None:
            return
        if chosen == actions.get("open"):
            if self.builtin_key is not None:
                self.builtin_open_requested.emit(self.builtin_key)
            else:
                self.open_requested.emit(self.album_id)
        elif chosen == actions.get("edit"):
            self.edit_rules_requested.emit(self.album_id)
        elif chosen == actions.get("set_cover"):
            self.set_cover_requested.emit(self.album_id, self.album_name)
        elif chosen == actions.get("rename"):
            self.rename_requested.emit(self.album_id, self.album_name)
        elif chosen == actions.get("delete"):
            self.delete_requested.emit(self.album_id, self.album_name)
        elif chosen == actions.get("folder_manager"):
            self.open_folder_manager_requested.emit()
        elif chosen == actions.get("hide_builtin") and self.builtin_key is not None:
            self.hide_builtin_requested.emit(self.builtin_key)


class _CreateAlbumCard(QFrame):
    """Dashed '+ New Album' / '+ New Smart Album' tile shown only when a section is empty."""

    clicked = Signal()

    def __init__(
        self,
        label: str,
        is_dark: bool = False,
        *,
        theme_name: str | None = None,
        card_width: int = 194,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_dark = is_dark
        self._theme_name = theme_name
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        v = QVBoxLayout(self)
        v.setContentsMargins(12, 16, 12, 16)
        v.setSpacing(8)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_plus = QLabel("+", self)
        self.lbl_plus.setFont(QFont("Segoe UI", 26, QFont.Weight.Light))
        self.lbl_plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_plus.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        v.addWidget(self.lbl_plus)

        self.lbl_text = QLabel(label, self)
        self.lbl_text.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_text.setWordWrap(True)
        self.lbl_text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        v.addWidget(self.lbl_text)

        self.set_card_width(card_width)
        self._apply_style()

    def set_card_width(self, card_width: int) -> None:
        w = max(AlbumsView.MIN_CARD_SIZE, min(AlbumsView.MAX_CARD_SIZE, int(card_width)))
        self.setFixedSize(w, round(w * 204 / 194))

    def _apply_style(self) -> None:
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        self.setStyleSheet(
            f"_CreateAlbumCard {{ background-color: {tok.bg_card}; border: 2px dashed {tok.border_subtle}; border-radius: 8px; }}"
            f"_CreateAlbumCard:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
        )
        self.lbl_plus.setStyleSheet(f"color: {tok.accent}; background: transparent; border: none;")
        self.lbl_text.setStyleSheet(f"color: {tok.text_primary}; background: transparent; border: none;")

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class AlbumsView(QWidget):
    """
    Visual Albums & Smart Albums directory view with boxless stacked photo thumbnails,
    built-in Smart Albums, zoom slider & Ctrl+Wheel support, and async loading.
    """

    MIN_CARD_SIZE = 140
    MAX_CARD_SIZE = 364
    DEFAULT_CARD_SIZE = 194

    album_selected = Signal(int, str)          # (album_id, album_name)
    smart_album_selected = Signal(int, str)    # (smart_album_id, smart_album_name)
    builtin_smart_album_selected = Signal(str) # ("favourites" | "picked" | "rejected")
    data_loaded = Signal()
    card_size_changed = Signal(int)
    new_album_requested = Signal()
    rename_album_requested = Signal(int, str)
    delete_album_requested = Signal(int, str)
    set_album_cover_requested = Signal(int, str)
    new_smart_album_requested = Signal()
    edit_smart_album_requested = Signal(int)
    set_smart_album_cover_requested = Signal(int, str)
    rename_smart_album_requested = Signal(int, str)
    delete_smart_album_requested = Signal(int, str)
    open_folder_manager_requested = Signal()
    hide_builtin_requested = Signal(str)
    builtin_smart_albums_changed = Signal()

    def __init__(self, engine: DualDatabaseEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repo = CatalogRepository(engine)
        self.thumb_repo = ThumbnailRepository(engine)
        self._is_dark: bool = False
        self._theme_name: str | None = None
        self._section_filter: str = "all"
        self._static_albums: list[dict[str, Any]] = []
        self._smart_albums: list[dict[str, Any]] = []
        self._maintenance_albums: list[dict[str, Any]] = []
        self._static_cards: dict[int, _AlbumStackCard] = {}
        self._smart_cards: dict[int, _AlbumStackCard] = {}
        self._maintenance_cards: dict[int, _AlbumStackCard] = {}
        self._last_cols: int = 0
        self._last_rendered_query: str = ""
        self._load_generation: int = 0
        self._active_workers: dict[int, tuple[Any, threading.Event]] = {}
        self._active_data_workers: dict[int, tuple[Any, threading.Event]] = {}
        self._cover_pool = QThreadPool(self)
        self._cover_pool.setMaxThreadCount(1)

        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        try:
            raw_sz = int(settings.value("ui/albums_card_size", self.DEFAULT_CARD_SIZE))
        except (TypeError, ValueError):
            raw_sz = self.DEFAULT_CARD_SIZE
        self._card_size: int = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, raw_sz))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header_bar = QFrame(self)
        self.header_bar.setFixedHeight(54)
        h_hdr = QHBoxLayout(self.header_bar)
        h_hdr.setContentsMargins(20, 8, 20, 8)
        h_hdr.setSpacing(12)

        self.lbl_title = QLabel("Albums", self.header_bar)
        self.lbl_title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        h_hdr.addWidget(self.lbl_title)
        h_hdr.addStretch(1)

        self.txt_search = QLineEdit(self.header_bar)
        self.txt_search.setPlaceholderText("Search albums...")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedWidth(240)
        self.txt_search.setFixedHeight(30)
        self.txt_search.textChanged.connect(self._rebuild_grids)
        h_hdr.addWidget(self.txt_search)
        root.addWidget(self.header_bar)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.viewport().installEventFilter(self)

        self.scroll_content = QWidget(self.scroll_area)
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(24, 18, 24, 28)
        self.scroll_layout.setSpacing(22)

        sec_static_hdr = QHBoxLayout()
        sec_static_hdr.setSpacing(10)
        self.lbl_static_hdr = QLabel("My Albums", self.scroll_content)
        self.lbl_static_hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        sec_static_hdr.addWidget(self.lbl_static_hdr)

        self.btn_new_album = QPushButton("+ New Album", self.scroll_content)
        self.btn_new_album.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_album.setFixedHeight(26)
        self.btn_new_album.clicked.connect(self.new_album_requested.emit)
        sec_static_hdr.addWidget(self.btn_new_album)
        sec_static_hdr.addStretch(1)
        self.scroll_layout.addLayout(sec_static_hdr)

        self.static_grid_host = QWidget(self.scroll_content)
        self.static_grid = QGridLayout(self.static_grid_host)
        self.static_grid.setContentsMargins(0, 0, 0, 0)
        self.static_grid.setSpacing(14)
        self.static_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll_layout.addWidget(self.static_grid_host)

        sec_smart_hdr = QHBoxLayout()
        sec_smart_hdr.setSpacing(10)
        self.lbl_smart_hdr = QLabel("Smart Albums", self.scroll_content)
        self.lbl_smart_hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        sec_smart_hdr.addWidget(self.lbl_smart_hdr)

        self.btn_new_smart_album = QPushButton("+ New Smart Album", self.scroll_content)
        self.btn_new_smart_album.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_smart_album.setFixedHeight(26)
        self.btn_new_smart_album.clicked.connect(self.new_smart_album_requested.emit)
        sec_smart_hdr.addWidget(self.btn_new_smart_album)
        sec_smart_hdr.addStretch(1)
        self.scroll_layout.addLayout(sec_smart_hdr)

        self.smart_grid_host = QWidget(self.scroll_content)
        self.smart_grid = QGridLayout(self.smart_grid_host)
        self.smart_grid.setContentsMargins(0, 0, 0, 0)
        self.smart_grid.setSpacing(14)
        self.smart_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll_layout.addWidget(self.smart_grid_host)

        sec_maint_hdr = QHBoxLayout()
        sec_maint_hdr.setSpacing(10)
        self.lbl_maint_hdr = QLabel("Library Maintenance", self.scroll_content)
        self.lbl_maint_hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        sec_maint_hdr.addWidget(self.lbl_maint_hdr)
        sec_maint_hdr.addStretch(1)
        self.scroll_layout.addLayout(sec_maint_hdr)

        self.maint_grid_host = QWidget(self.scroll_content)
        self.maint_grid = QGridLayout(self.maint_grid_host)
        self.maint_grid.setContentsMargins(0, 0, 0, 0)
        self.maint_grid.setSpacing(14)
        self.maint_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll_layout.addWidget(self.maint_grid_host)

        self.scroll_layout.addStretch(1)
        self.scroll_area.setWidget(self.scroll_content)
        root.addWidget(self.scroll_area, 1)

        self._apply_theme()

    def card_size(self) -> int:
        return int(self._card_size)

    def set_card_size(self, size_px: int) -> None:
        clamped = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px)))
        changed = clamped != self._card_size
        self._card_size = clamped
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/albums_card_size", clamped)
        for grid in (self.static_grid, self.smart_grid, self.maint_grid):
            for i in range(grid.count()):
                w = grid.itemAt(i).widget()
                if isinstance(w, (_AlbumStackCard, _CreateAlbumCard)):
                    w.set_card_width(clamped)
        cols = self._compute_columns()
        if cols != self._last_cols:
            self._reflow_grids()
        else:
            for grid in (self.static_grid, self.smart_grid, self.maint_grid):
                grid.invalidate()
            if hasattr(self, "content_widget"):
                self.content_widget.adjustSize()
                self.content_widget.updateGeometry()
        if changed:
            self.card_size_changed.emit(clamped)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if obj is self.scroll_area.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                dy = event.angleDelta().y()
                if dy != 0:
                    step = 14 if dy > 0 else -14
                    self.set_card_size(self._card_size + step)
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def set_section_filter(self, section: str = "all") -> None:
        """Shows 'all' sections, only 'my' (My Albums), or only 'smart' (Smart Albums)."""
        sec = section if section in ("all", "my", "smart") else "all"
        self._section_filter = sec
        show_static = sec in ("all", "my")
        show_smart = sec in ("all", "smart")
        self.lbl_static_hdr.setVisible(show_static)
        self.btn_new_album.setVisible(show_static)
        self.static_grid_host.setVisible(show_static)
        self.lbl_smart_hdr.setVisible(show_smart)
        self.btn_new_smart_album.setVisible(show_smart)
        self.smart_grid_host.setVisible(show_smart)
        self.lbl_maint_hdr.setVisible(show_smart)
        self.maint_grid_host.setVisible(show_smart)
        if sec == "my":
            self.lbl_title.setText("My Albums")
        elif sec == "smart":
            self.lbl_title.setText("Smart Albums")
        else:
            self.lbl_title.setText("Albums")

    def section_filter(self) -> str:
        return self._section_filter

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self._is_dark = tok.is_dark
        self._apply_theme()
        self._rebuild_grids()

    def set_dark_mode(self, is_dark: bool) -> None:
        self._theme_name = "dark" if is_dark else "wlpg_aero"
        self._is_dark = bool(is_dark)
        self._apply_theme()
        self._rebuild_grids()

    def _apply_theme(self) -> None:
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        hdr_bg = tok.bg_header or tok.bg_elevated
        canvas_bg = tok.bg_surface
        pill_bg = tok.bg_card
        pill_fg = tok.accent
        pill_bdr = tok.border_subtle
        self.header_bar.setObjectName("AlbumsHeaderBar")
        self.lbl_title.setObjectName("AlbumsTitle")
        self.lbl_static_hdr.setObjectName("AlbumsSectionHdr")
        self.lbl_smart_hdr.setObjectName("AlbumsSectionHdr")
        self.lbl_maint_hdr.setObjectName("AlbumsSectionHdr")
        self.btn_new_album.setObjectName("AlbumsActionPill")
        self.btn_new_smart_album.setObjectName("AlbumsActionPill")
        self.scroll_content.setObjectName("AlbumsScrollContent")
        self.setStyleSheet(
            f"QFrame#AlbumsHeaderBar {{ background-color: {hdr_bg}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QLabel#AlbumsTitle {{ color: {tok.text_primary}; border: none; background: transparent; }}"
            f"QLabel#AlbumsSectionHdr {{ color: {tok.text_primary}; background: transparent; }}"
            f"QLineEdit {{ background-color: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 15px; padding: 0px 12px; font-size: 12px; }}"
            f"QLineEdit:focus {{ border-color: {tok.accent}; background-color: {tok.bg_elevated}; }}"
            f"QScrollArea {{ background-color: {canvas_bg}; border: none; }}"
            f"QWidget#AlbumsScrollContent {{ background-color: {canvas_bg}; }}"
            f"QPushButton#AlbumsActionPill {{ background-color: {pill_bg}; color: {pill_fg}; "
            f"border: 1px solid {pill_bdr}; border-radius: 13px; padding: 0px 12px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton#AlbumsActionPill:hover {{ background-color: {tok.accent}; color: {tok.text_on_accent}; border-color: {tok.accent}; }}"
        )
        self.scroll_area.setStyleSheet(
            f"QScrollArea {{ background-color: {canvas_bg}; border: none; }}"
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        )

    def _compute_columns(self) -> int:
        avail = max(240, self.scroll_area.viewport().width() - 48)
        step = self._card_size + 14
        return max(1, avail // step)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        cols = self._compute_columns()
        if cols != self._last_cols and (self._static_albums or self._smart_albums or self._maintenance_albums):
            self._reflow_grids()

    def _cancel_backfill(self) -> None:
        for _worker, flag in list(self._active_workers.values()):
            flag.set()
        for _worker, flag in list(self._active_data_workers.values()):
            flag.set()

    def closeEvent(self, event: Any) -> None:
        self._cancel_backfill()
        super().closeEvent(event)

    @staticmethod
    def _pixmaps_from_ordered_blobs(
        cand_ids: list[int],
        blobs_by_mid: dict[int, bytes],
        limit: int = 3,
    ) -> list[QPixmap]:
        pixmaps: list[QPixmap] = []
        for mid in cand_ids:
            if len(pixmaps) >= limit:
                break
            blob = blobs_by_mid.get(mid)
            if not blob:
                continue
            pm = QPixmap()
            if pm.loadFromData(blob) and not pm.isNull():
                pixmaps.append(pm)
        return pixmaps

    def _on_backfill_thumbs_ready(
        self,
        generation: int,
        is_smart: bool,
        album_id: int,
        items: list[tuple[int, bytes]],
    ) -> None:
        if generation != self._load_generation or not items:
            return
        albums = (
            self._smart_albums + self._maintenance_albums
            if is_smart
            else self._static_albums
        )
        target = next((a for a in albums if int(a["id"]) == int(album_id)), None)
        if target is None:
            return
        blobs_map: dict[int, bytes] = target.setdefault("_thumb_blobs", {})
        for mid, blob in items:
            if blob:
                blobs_map[int(mid)] = blob
        cand_ids: list[int] = target.get("_cand_ids") or []
        pixmaps = self._pixmaps_from_ordered_blobs(cand_ids, blobs_map, limit=3)
        target["_thumbs"] = pixmaps
        card = (
            self._smart_cards.get(int(album_id)) or self._maintenance_cards.get(int(album_id))
            if is_smart
            else self._static_cards.get(int(album_id))
        )
        if card is not None:
            card.update_thumbs(pixmaps)

    def _on_backfill_finished(self, generation: int) -> None:
        self._active_workers.pop(int(generation), None)

    def _on_data_finished(self, generation: int) -> None:
        self._active_data_workers.pop(int(generation), None)

    def _on_data_ready(
        self,
        generation: int,
        static_albums: list[dict[str, Any]],
        smart_albums: list[dict[str, Any]],
        all_blobs: dict[int, bytes],
        backfill_tasks: list[tuple[bool, int, int, list[int]]],
        maintenance_albums: list[dict[str, Any]] | None = None,
    ) -> None:
        if generation != self._load_generation:
            return
        self._static_albums = static_albums
        self._smart_albums = smart_albums
        self._maintenance_albums = list(maintenance_albums or ())

        for album_list in (self._static_albums, self._smart_albums, self._maintenance_albums):
            for alb in album_list:
                cand_ids: list[int] = [int(m) for m in (alb.get("_cand_ids") or ())]
                album_blobs: dict[int, bytes] = {
                    mid: all_blobs[mid] for mid in cand_ids if mid in all_blobs
                }
                alb["_thumb_blobs"] = album_blobs
                alb["_thumbs"] = self._pixmaps_from_ordered_blobs(cand_ids, album_blobs, limit=3)

        query = self.txt_search.text().strip().lower()
        filtered_static = [
            a for a in self._static_albums if not query or query in str(a.get("name", "")).lower()
        ]
        filtered_smart, filtered_maint = self._visible_smart_and_maint(query)
        has_existing_cards = bool(self._static_cards or self._smart_cards or self._maintenance_cards)
        current_static_sig = [(aid, card.album_name) for aid, card in self._static_cards.items()]
        current_smart_sig = [(sid, card.album_name) for sid, card in self._smart_cards.items()]
        current_maint_sig = [(mid, card.album_name) for mid, card in self._maintenance_cards.items()]
        new_static_sig = [(int(a["id"]), str(a["name"])) for a in filtered_static]
        new_smart_sig = [(int(s["id"]), str(s["name"])) for s in filtered_smart]
        new_maint_sig = [(int(m["id"]), str(m["name"])) for m in filtered_maint]

        if (
            has_existing_cards
            and query == self._last_rendered_query
            and current_static_sig == new_static_sig
            and current_smart_sig == new_smart_sig
            and current_maint_sig == new_maint_sig
        ):
            self.lbl_static_hdr.setText(f"My Albums ({len(filtered_static)})")
            self.lbl_smart_hdr.setText(f"Smart Albums ({len(filtered_smart)})")
            self.lbl_maint_hdr.setText(f"Library Maintenance ({len(filtered_maint)})")
            for alb in filtered_static:
                self._static_cards[int(alb["id"])].update_album_data(
                    int(alb.get("item_count") or 0), alb.get("_thumbs") or []
                )
            for salb in filtered_smart:
                self._smart_cards[int(salb["id"])].update_album_data(
                    int(salb.get("item_count") or 0), salb.get("_thumbs") or []
                )
            for malb in filtered_maint:
                self._maintenance_cards[int(malb["id"])].update_album_data(
                    int(malb.get("item_count") or 0), malb.get("_thumbs") or []
                )
        else:
            self._rebuild_grids()
        self.data_loaded.emit()

        if backfill_tasks:
            from src.workers.album_cover_worker import AlbumCoverBackfillWorker

            cancel_flag = threading.Event()
            worker = AlbumCoverBackfillWorker(self.engine, generation, backfill_tasks, cancel_flag)
            worker.signals.album_thumbs_ready.connect(
                self._on_backfill_thumbs_ready, Qt.ConnectionType.QueuedConnection
            )
            worker.signals.finished.connect(
                self._on_backfill_finished, Qt.ConnectionType.QueuedConnection
            )
            self._active_workers[generation] = (worker, cancel_flag)
            self._cover_pool.start(worker)

    def refresh(self) -> None:
        """Reload static, built-in smart, and user smart albums asynchronously."""
        self._cancel_backfill()
        self._load_generation += 1
        gen = self._load_generation

        cancel_flag = threading.Event()
        worker = _AlbumsDataWorker(
            self.engine,
            gen,
            bool(getattr(self.repo, "include_private", False)),
            cancel_flag,
        )
        worker.signals.data_ready.connect(
            self._on_data_ready, Qt.ConnectionType.QueuedConnection
        )
        worker.signals.finished.connect(
            self._on_data_finished, Qt.ConnectionType.QueuedConnection
        )
        self._active_data_workers[gen] = (worker, cancel_flag)
        self._cover_pool.start(worker)

    def _clear_grid(self, grid: QGridLayout) -> None:
        while grid.count() > 0:
            item = grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _reflow_grids(self) -> None:
        """Reposition existing card widgets across all grids without recreating them."""
        cols = self._compute_columns()
        self._last_cols = cols
        for grid in (self.static_grid, self.smart_grid, self.maint_grid):
            old_rows = grid.rowCount()
            old_cols = grid.columnCount()
            widgets: list[QWidget] = []
            while grid.count() > 0:
                item = grid.takeAt(0)
                w = item.widget()
                if w is not None:
                    widgets.append(w)
            for r in range(old_rows):
                grid.setRowMinimumHeight(r, 0)
                grid.setRowStretch(r, 0)
            for c in range(old_cols):
                grid.setColumnStretch(c, 0)
            for idx, w in enumerate(widgets):
                grid.addWidget(w, idx // cols, idx % cols)
            grid.invalidate()
        if hasattr(self, "content_widget"):
            self.content_widget.adjustSize()
            self.content_widget.updateGeometry()

    def _visible_smart_and_maint(self, query: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        prefs = load_builtin_smart_visibility_prefs()
        b_prefs: dict[str, bool] = prefs["builtins"]
        m_prefs: dict[str, bool] = prefs["maintenance"]
        vis_smart = [
            s for s in self._smart_albums
            if (s.get("builtin_key") is None or b_prefs.get(str(s.get("builtin_key")), True))
            and (s.get("builtin_key") != "last_import" or int(s.get("item_count") or 0) > 0)
            and (not query or query in str(s.get("name", "")).lower())
        ]
        vis_maint = [
            m for m in self._maintenance_albums
            if m_prefs.get(str(m.get("maintenance_key") or ""), True)
            and (not query or query in str(m.get("name", "")).lower())
        ]
        return vis_smart, vis_maint

    def _on_hide_builtin_card(self, bkey: str) -> None:
        save_builtin_smart_visibility_prefs(builtins={str(bkey): False})
        self._rebuild_grids()
        self.builtin_smart_albums_changed.emit()

    def _build_blank_context_menu(self) -> QMenu:
        """Build the ThemeTokens-styled context menu shown when right-clicking blank space."""
        from PySide6.QtGui import QAction
        from src.db.library_maintenance_ops import MAINTENANCE_KEYS

        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        m_style = menu_stylesheet(theme_name=tok.name, is_dark=tok.is_dark)
        menu = QMenu(self)
        menu.setStyleSheet(m_style)

        act_new = QAction("New Album…", menu)
        act_new.triggered.connect(self.new_album_requested.emit)
        menu.addAction(act_new)

        act_new_smart = QAction("New Smart Album…", menu)
        act_new_smart.triggered.connect(self.new_smart_album_requested.emit)
        menu.addAction(act_new_smart)

        menu.addSeparator()
        prefs = load_builtin_smart_visibility_prefs()
        b_prefs: dict[str, bool] = prefs["builtins"]
        m_prefs: dict[str, bool] = prefs["maintenance"]

        def _toggle_builtin(bkey: str, checked: bool) -> None:
            save_builtin_smart_visibility_prefs(builtins={bkey: checked})
            self._rebuild_grids()
            self.builtin_smart_albums_changed.emit()

        def _toggle_maint(mkey: str, checked: bool) -> None:
            save_builtin_smart_visibility_prefs(maintenance={mkey: checked})
            self._rebuild_grids()
            self.builtin_smart_albums_changed.emit()

        def _set_all_maint(val: bool) -> None:
            save_builtin_smart_visibility_prefs(maintenance={k: val for k in MAINTENANCE_KEYS})
            self._rebuild_grids()
            self.builtin_smart_albums_changed.emit()

        for bkey, _qkey, label, _default in BUILTIN_SMART_PREF_DEFS:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(bool(b_prefs.get(bkey, True)))
            act.toggled.connect(lambda checked, k=bkey: _toggle_builtin(k, checked))
            menu.addAction(act)

        populate_maintenance_visibility_submenu(
            menu,
            m_prefs,
            _toggle_maint,
            _set_all_maint,
            menu_style=m_style,
        )
        return menu

    def contextMenuEvent(self, event: Any) -> None:
        child = self.childAt(event.pos())
        w = child
        while w is not None and w is not self:
            if isinstance(w, (_AlbumStackCard, _CreateAlbumCard)):
                event.ignore()
                return
            w = w.parentWidget()
        menu = self._build_blank_context_menu()
        menu.exec(event.globalPos())
        event.accept()

    def _rebuild_grids(self) -> None:
        cols = self._compute_columns()
        self._last_cols = cols
        query = self.txt_search.text().strip().lower()
        self._last_rendered_query = query

        filtered_static = [
            a for a in self._static_albums if not query or query in str(a.get("name", "")).lower()
        ]
        filtered_smart, filtered_maint = self._visible_smart_and_maint(query)

        self.lbl_static_hdr.setText(f"My Albums ({len(filtered_static)})")
        self.lbl_smart_hdr.setText(f"Smart Albums ({len(filtered_smart)})")
        self.lbl_maint_hdr.setText(f"Library Maintenance ({len(filtered_maint)})")

        # 1. Static Albums grid
        self._static_cards.clear()
        self._clear_grid(self.static_grid)
        idx = 0
        for alb in filtered_static:
            aid = int(alb["id"])
            aname = str(alb["name"])
            cnt = int(alb.get("item_count") or 0)
            card = _AlbumStackCard(
                album_id=aid,
                name=aname,
                item_count=cnt,
                thumbs=alb.get("_thumbs") or [],
                is_smart=False,
                is_dark=self._is_dark,
                theme_name=self._theme_name,
                card_width=self._card_size,
                parent=self.static_grid_host,
            )
            card.open_requested.connect(lambda _aid, n=aname: self.album_selected.emit(_aid, n))
            card.set_cover_requested.connect(self.set_album_cover_requested.emit)
            card.rename_requested.connect(self.rename_album_requested.emit)
            card.delete_requested.connect(self.delete_album_requested.emit)
            self.static_grid.addWidget(card, idx // cols, idx % cols)
            self._static_cards[aid] = card
            idx += 1

        if not query and not filtered_static:
            create_static = _CreateAlbumCard(
                "New Album",
                is_dark=self._is_dark,
                theme_name=self._theme_name,
                card_width=self._card_size,
                parent=self.static_grid_host,
            )
            create_static.clicked.connect(self.new_album_requested.emit)
            self.static_grid.addWidget(create_static, idx // cols, idx % cols)

        # 2. Smart Albums grid (built-in Favourites / Picked / Rejected + user Smart Albums)
        self._smart_cards.clear()
        self._clear_grid(self.smart_grid)
        s_idx = 0
        for salb in filtered_smart:
            sid = int(salb["id"])
            sname = str(salb["name"])
            cnt = int(salb.get("item_count") or 0)
            bkey = salb.get("builtin_key")
            card = _AlbumStackCard(
                album_id=sid,
                name=sname,
                item_count=cnt,
                thumbs=salb.get("_thumbs") or [],
                is_smart=True,
                is_dark=self._is_dark,
                builtin_key=bkey,
                theme_name=self._theme_name,
                card_width=self._card_size,
                parent=self.smart_grid_host,
            )
            if bkey is not None:
                card.builtin_open_requested.connect(self.builtin_smart_album_selected.emit)
                card.hide_builtin_requested.connect(self._on_hide_builtin_card)
            else:
                card.open_requested.connect(lambda _sid, n=sname: self.smart_album_selected.emit(_sid, n))
                card.edit_rules_requested.connect(self.edit_smart_album_requested.emit)
                card.rename_requested.connect(self.rename_smart_album_requested.emit)
                card.delete_requested.connect(self.delete_smart_album_requested.emit)
            self.smart_grid.addWidget(card, s_idx // cols, s_idx % cols)
            self._smart_cards[sid] = card
            s_idx += 1

        if not query and not filtered_smart:
            create_smart = _CreateAlbumCard(
                "New Smart Album",
                is_dark=self._is_dark,
                theme_name=self._theme_name,
                card_width=self._card_size,
                parent=self.smart_grid_host,
            )
            create_smart.clicked.connect(self.new_smart_album_requested.emit)
            self.smart_grid.addWidget(create_smart, s_idx // cols, s_idx % cols)

        # 3. Library Maintenance grid (read-only built-in catalog health views)
        self._maintenance_cards.clear()
        self._clear_grid(self.maint_grid)
        for m_idx, malb in enumerate(filtered_maint):
            mid = int(malb["id"])
            mname = str(malb["name"])
            cnt = int(malb.get("item_count") or 0)
            bkey = str(malb.get("builtin_key") or f"maintenance:{malb.get('maintenance_key', '')}")
            card = _AlbumStackCard(
                album_id=mid,
                name=mname,
                item_count=cnt,
                thumbs=malb.get("_thumbs") or [],
                is_smart=True,
                is_dark=self._is_dark,
                builtin_key=bkey,
                description=str(malb.get("description") or ""),
                theme_name=self._theme_name,
                card_width=self._card_size,
                parent=self.maint_grid_host,
            )
            card.builtin_open_requested.connect(self.builtin_smart_album_selected.emit)
            card.open_folder_manager_requested.connect(self.open_folder_manager_requested.emit)
            self.maint_grid.addWidget(card, m_idx // cols, m_idx % cols)
            self._maintenance_cards[mid] = card
        show_maint = self._section_filter in ("all", "smart") and bool(filtered_maint)
        self.lbl_maint_hdr.setVisible(show_maint)
        self.maint_grid_host.setVisible(show_maint)
