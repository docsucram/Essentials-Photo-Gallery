"""
Extracted WLPG-style Geotag Input widget with instant library/offline suggestions,
debounced Komoot Photon + Nominatim hybrid search with proximity bias, guaranteed
terminal status resolution, and fallback Map-Pick / Custom-Label actions (v0.27.0).
"""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QMetaObject, QPointF, QRectF, QStringListModel, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QCompleter, QLabel, QLineEdit, QWidget

from src.core.geotag_resolver import (
    resolve_location_query,
    search_places_offline,
    search_places_online_status,
)
from src.db.geotag_ops import get_library_home_centroid
from src.ui.icon_provider import make_wlpg_icon


def _make_cross_icon(size: int = 16) -> QIcon:
    """Creates a clean subtle 'x' icon matching DescriptiveTagRowWidget."""
    icon = QIcon()
    for mode, col in [(QIcon.Normal, "#4C4C4C"), (QIcon.Active, "#C50F1F"), (QIcon.Selected, "#C50F1F")]:
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(col), 1.25, Qt.SolidLine, Qt.RoundCap))
        m = size * 0.30
        p.drawLine(QPointF(m, m), QPointF(size - m, size - m))
        p.drawLine(QPointF(size - m, m), QPointF(m, size - m))
        p.end()
        icon.addPixmap(pm, mode)
    return icon


def _make_pin_icon(size: int = 16, color: str = "#0066CC") -> QIcon:
    """Creates a subtle map pin icon shown while editing a geotag."""
    icon = QIcon()
    for mode, col in [(QIcon.Normal, color), (QIcon.Active, "#004D99"), (QIcon.Selected, "#004D99")]:
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = size * 0.5
        top_y = size * 0.14
        r = size * 0.27
        tip_y = size * 0.88
        path = QPainterPath()
        path.moveTo(cx, tip_y)
        path.quadTo(cx - r * 1.15, size * 0.54, cx - r, top_y + r)
        path.arcTo(QRectF(cx - r, top_y, r * 2.0, r * 2.0), 180.0, -180.0)
        path.quadTo(cx + r * 1.15, size * 0.54, cx, tip_y)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(col)))
        p.drawPath(path)
        p.setBrush(QBrush(QColor("#FFFFFF")))
        p.drawEllipse(QPointF(cx, top_y + r), r * 0.42, r * 0.42)
        p.end()
        icon.addPixmap(pm, mode)
    return icon


class _GeotagInput(QLineEdit):
    """
    WLPG-style Geotag input field featuring:
    - < 5 ms library place suggestions + offline two-tier gazetteer autocomplete
    - 450 ms debounced Komoot Photon + Nominatim search with photo/home proximity bias
    - Guaranteed terminal status states ('No matches found', 'Offline - cities only', 'Lookup failed')
    - Bottom fallback actions ('Pick "<query>" on Map...' and 'Use "<query>" as custom place name')
    - [x] clear action on hover and focus-only map pin action
    """

    place_selected = Signal(str, float, float)  # formatted_name, lat, lon
    custom_place_selected = Signal(str)  # custom place label without coordinates
    geotag_cleared = Signal()
    adjust_pin_requested = Signal()
    adjust_pin_with_query_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("InlineEdit")
        self.setPlaceholderText("Add geotag")
        self.lbl_status: QLabel | None = None
        self._db_engine: Any = None
        self._current_places: list[dict[str, Any]] = []
        self._bias_lat: float | None = None
        self._bias_lon: float | None = None
        self._search_gen: int = 0
        self._pending_online_search: tuple[int, str, list[dict[str, Any]], str] | None = None
        self._active_fallback_query: str = ""

        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completer.activated[str].connect(self._on_completer_activated)
        self.setCompleter(self._completer)

        popup = self._completer.popup()
        if popup is not None:
            popup.setStyleSheet("""
                QListView {
                    border: 1px solid #0066CC;
                    background-color: #FFFFFF;
                    color: #1E395B;
                    font-size: 11px;
                    padding: 2px;
                    outline: none;
                }
                QListView::item {
                    padding: 5px 8px;
                    border-radius: 2px;
                }
                QListView::item:hover {
                    background-color: #EBF3FB;
                    color: #0066CC;
                }
                QListView::item:selected {
                    background-color: #0066CC;
                    color: #FFFFFF;
                }
            """)

        self.act_pin = self.addAction(
            _make_pin_icon(16),
            QLineEdit.TrailingPosition,
        )
        self.act_pin.setToolTip("Adjust location on map...")
        self.act_pin.setVisible(False)
        self.act_pin.triggered.connect(self.adjust_pin_requested.emit)

        self.act_clear = self.addAction(
            _make_cross_icon(16),
            QLineEdit.TrailingPosition,
        )
        self.act_clear.setToolTip("Remove geotag")
        self.act_clear.setVisible(False)
        self.act_clear.triggered.connect(self.clear_geotag)

        self.textEdited.connect(self._on_text_edited)
        self.textChanged.connect(self._on_text_changed)

        self._online_timer = QTimer(self)
        self._online_timer.setSingleShot(True)
        self._online_timer.setInterval(450)
        self._online_timer.timeout.connect(self._trigger_online_search)

    @staticmethod
    def _pick_on_map_label(query: str) -> str:
        return f'📍 Pick "{query}" on Map...'

    @staticmethod
    def _use_custom_label(query: str) -> str:
        return f'🏷 Use "{query}" as custom place name'

    def set_bias_coords(self, lat: float | None, lon: float | None) -> None:
        if lat is not None and lon is not None:
            try:
                self._bias_lat = float(lat)
                self._bias_lon = float(lon)
                return
            except (TypeError, ValueError):
                pass
        self._bias_lat = None
        self._bias_lon = None

    def _effective_bias(self) -> tuple[float | None, float | None]:
        if self._bias_lat is not None and self._bias_lon is not None:
            return self._bias_lat, self._bias_lon
        if self._db_engine is not None:
            centroid = get_library_home_centroid(self._db_engine)
            if centroid is not None:
                return centroid
        return None, None

    def _set_status(self, text: str, *, tooltip: str = "") -> None:
        if self.lbl_status is None:
            return
        if text:
            self.lbl_status.setText(text)
            self.lbl_status.setToolTip(tooltip)
            self.lbl_status.setVisible(True)
        else:
            self.lbl_status.setText("")
            self.lbl_status.setToolTip("")
            self.lbl_status.setVisible(False)

    def _rebuild_dropdown_items(self, query: str, *, include_fallbacks: bool = False) -> list[str]:
        items = [str(p["formatted_address"]) for p in self._current_places if p.get("formatted_address")]
        clean = (query or "").strip()
        if include_fallbacks and clean:
            self._active_fallback_query = clean
            items.append(self._pick_on_map_label(clean))
            items.append(self._use_custom_label(clean))
        else:
            self._active_fallback_query = ""
        self._model.setStringList(items)
        return items

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setCursorPosition(0)
        self.setToolTip(text if text.strip() else "")

    def focusInEvent(self, event: Any) -> None:
        super().focusInEvent(event)
        self.act_pin.setVisible(True)

    def focusOutEvent(self, event: Any) -> None:
        super().focusOutEvent(event)
        self.act_pin.setVisible(False)
        self.setCursorPosition(0)

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        if bool(self.text().strip()):
            self.act_clear.setVisible(True)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.act_clear.setVisible(False)

    def _on_text_changed(self, text: str) -> None:
        if not text.strip():
            self.act_clear.setVisible(False)
        elif self.underMouse():
            self.act_clear.setVisible(True)

    def _on_text_edited(self, text: str) -> None:
        clean = text.strip()
        self._search_gen += 1
        self._online_timer.stop()

        if not clean:
            self._set_status("")
            self._current_places = []
            self._active_fallback_query = ""
            self._model.setStringList([])
            if self._completer.popup() is not None:
                self._completer.popup().hide()
            return

        bias_lat, bias_lon = self._effective_bias()
        places = search_places_offline(
            clean,
            limit=12,
            db_engine=self._db_engine,
            bias_lat=bias_lat,
            bias_lon=bias_lon,
        )
        self._current_places = places
        items = self._rebuild_dropdown_items(clean, include_fallbacks=False)

        if items:
            self._completer.complete()

        # Trigger debounced online Photon+Nominatim lookup when few local hits and >= 2 chars
        if len(places) < 4 and len(clean) >= 2:
            self._set_status("Searching...")
            self._online_timer.start(450)
        else:
            self._set_status("")

    def _trigger_online_search(self) -> None:
        query = self.text().strip()
        if len(query) < 2:
            self._set_status("")
            return

        gen = self._search_gen
        bias_lat, bias_lon = self._effective_bias()

        def _fetch() -> None:
            results: list[dict[str, Any]] = []
            status = "error"
            try:
                results, status = search_places_online_status(
                    query,
                    db_engine=self._db_engine,
                    timeout=4.0,
                    limit=6,
                    bias_lat=bias_lat,
                    bias_lon=bias_lon,
                )
            except Exception:
                results, status = [], "error"
            self._pending_online_search = (gen, query, results, status)
            QMetaObject.invokeMethod(self, "_finish_online_search", Qt.QueuedConnection)

        threading.Thread(target=_fetch, daemon=True).start()

    @Slot()
    def _finish_online_search(self) -> None:
        payload = getattr(self, "_pending_online_search", None)
        if not payload:
            return
        self._pending_online_search = None
        gen, query, results, status = payload

        # Discard stale responses if user kept typing or cleared input
        if gen != self._search_gen or self.text().strip().lower() != query.lower():
            return

        self._apply_online_results(query, results, status)

    def _apply_online_results(
        self,
        query: str,
        new_places: list[dict[str, Any]],
        status: str = "ok",
    ) -> None:
        existing_fmts = {str(p.get("formatted_address") or "").lower() for p in self._current_places}
        for p in new_places:
            fmt = str(p.get("formatted_address") or "").strip()
            if fmt and fmt.lower() not in existing_fmts:
                self._current_places.append(p)
                existing_fmts.add(fmt.lower())

        has_any = bool(self._current_places)
        if has_any:
            items = self._rebuild_dropdown_items(
                query, include_fallbacks=(not new_places)
            )
            if status == "offline":
                self._set_status("Offline — cities only")
            elif status == "error" and not new_places:
                self._set_status("Lookup failed — showing local")
            else:
                self._set_status("")
            if items and self.hasFocus():
                self._completer.complete()
        else:
            items = self._rebuild_dropdown_items(query, include_fallbacks=True)
            if status == "offline":
                self._set_status(
                    "Offline — cities only",
                    tooltip="No internet connection; click the pin icon or pick on map",
                )
            elif status == "error":
                self._set_status(
                    "Lookup failed",
                    tooltip="Online lookup failed; click the pin icon to pick on map",
                )
            else:
                self._set_status(
                    "No matches found",
                    tooltip="Try adding a town, or click the pin to pick on map",
                )
            if items and self.hasFocus():
                self._completer.complete()

    def _on_completer_activated(self, text: str) -> None:
        val = text.strip()
        self._search_gen += 1
        self._online_timer.stop()
        self._set_status("")

        q_fb = self._active_fallback_query or self.text().strip()
        if q_fb and val == self._pick_on_map_label(q_fb):
            self.setText(q_fb)
            self.adjust_pin_with_query_requested.emit(q_fb)
            return
        if q_fb and val == self._use_custom_label(q_fb):
            self.setText(q_fb)
            self.custom_place_selected.emit(q_fb)
            return

        matched = next(
            (p for p in self._current_places if str(p.get("formatted_address") or "").lower() == val.lower()),
            None,
        )
        if matched is not None:
            fmt = str(matched.get("formatted_address") or val)
            if matched.get("lat") is None or matched.get("lon") is None:
                self.setText(fmt)
                self.custom_place_selected.emit(fmt)
                return
            lat = float(matched["lat"])
            lon = float(matched["lon"])
            self.setText(fmt)
            self.place_selected.emit(fmt, lat, lon)
            return

        bias_lat, bias_lon = self._effective_bias()
        lat, lon, fmt = resolve_location_query(
            val,
            allow_network=False,
            db_engine=self._db_engine,
            bias_lat=bias_lat,
            bias_lon=bias_lon,
        )
        self.setText(fmt or val)
        if lat is not None and lon is not None:
            self.place_selected.emit(fmt or val, float(lat), float(lon))
        else:
            self.custom_place_selected.emit(fmt or val)

    def clear_geotag(self) -> None:
        self._search_gen += 1
        self._online_timer.stop()
        self.clear()
        self.act_clear.setVisible(False)
        self._set_status("")
        self.geotag_cleared.emit()

    def contextMenuEvent(self, event: Any) -> None:
        menu = self.createStandardContextMenu()
        coords = str(getattr(self, "_current_coords_str", "") or "").strip()
        if coords or self.text().strip():
            menu.addSeparator()
        if coords:
            act_copy_coords = menu.addAction(make_wlpg_icon("copy", 16), "Copy coordinates")
            act_copy_coords.triggered.connect(self._copy_coordinates)
        if self.text().strip():
            act_rm = menu.addAction(make_wlpg_icon("delete", 16), "Remove geotag")
            act_rm.triggered.connect(self.clear_geotag)
        mw_ref = self.window()
        if hasattr(mw_ref, "ribbon") and hasattr(mw_ref.ribbon, "_apply_menu_polish"):
            mw_ref.ribbon._apply_menu_polish(menu)
        menu.exec(event.globalPos())

    def _copy_coordinates(self) -> None:
        coords = str(getattr(self, "_current_coords_str", "") or "").strip()
        if not coords:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(coords)
        self._set_status("✓ Copied")
        QTimer.singleShot(
            1800,
            lambda: self._set_status("")
            if self.lbl_status is not None and self.lbl_status.text() == "✓ Copied"
            else None,
        )
