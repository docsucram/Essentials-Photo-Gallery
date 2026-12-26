"""
Face-overlay widgets, graphics items, popups, and face-tagging / adjustment
handlers extracted from src/ui/media_viewer.py for Essentials Photo Gallery.
"""

from __future__ import annotations

from PySide6.QtWidgets import QInputDialog
from src.ui.tag_someone_dialog import TagSomeoneDialog

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QGraphicsItem,
    QGraphicsOpacityEffect,
    QGraphicsRectItem,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.ui.icon_provider import make_person_avatar_pixmap, make_symbol_icon, make_wlpg_icon


class _InlineFaceNamePopup(QFrame):
    """
    Inline floating popup with QLineEdit + QCompleter directly below an unknown
    or suggested face on the canvas, allowing instant naming without moving the mouse.
    """

    name_committed = Signal(int, str)  # (face_id, person_name)
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("InlineFaceNamePopup")
        self.setFixedHeight(26)
        self.setMinimumWidth(165)
        self.setStyleSheet(
            """
            QFrame#InlineFaceNamePopup {
                background: #FFFFFF;
                border: 1.5px solid #2979CC;
                border-radius: 3px;
            }
            QLineEdit {
                background: transparent;
                border: none;
                font-family: 'Segoe UI';
                font-size: 9pt;
                color: #1E395B;
                padding: 1px 4px;
            }
            """
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 4, 1)
        layout.setSpacing(2)

        self.txt_name = QLineEdit(self)
        self.txt_name.setObjectName("InlineFaceNameInput")
        self.txt_name.setPlaceholderText("Who is this?")
        self.completer = QCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchContains)
        self.txt_name.setCompleter(self.completer)
        self.txt_name.returnPressed.connect(self._on_commit)
        self.completer.activated[str].connect(self._on_completer_activated)
        layout.addWidget(self.txt_name, 1)

        self.btn_done = QPushButton(self)
        self.btn_done.setIcon(make_symbol_icon("check", 14))
        self.btn_done.setFixedSize(20, 20)
        self.btn_done.setCursor(Qt.PointingHandCursor)
        self.btn_done.setToolTip("Save name (Enter)")
        self.btn_done.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
            "QPushButton:hover { background: #E8F5E9; border: 1px solid #A5D6A7; }"
            "QPushButton:pressed { background: #C8E6C9; }"
        )
        self.btn_done.clicked.connect(self._on_commit)
        layout.addWidget(self.btn_done)

        self.btn_cancel = QPushButton(self)
        self.btn_cancel.setIcon(make_symbol_icon("cross", 14))
        self.btn_cancel.setFixedSize(20, 20)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setToolTip("Cancel (Esc)")
        self.btn_cancel.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
            "QPushButton:hover { background: #FFEBEE; border: 1px solid #FFCDD2; }"
            "QPushButton:pressed { background: #FFCDD2; }"
        )
        self.btn_cancel.clicked.connect(self._on_cancel)
        layout.addWidget(self.btn_cancel)

        self.current_face_id: int | None = None
        self._target_badge: Any | None = None
        self._is_dark: bool = False
        self._theme_name: str | None = None
        self.set_dark_mode(False)
        self.hide()

    def set_dark_mode(self, is_dark: bool, theme_name: str | None = None) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        self._is_dark = bool(is_dark)
        if theme_name is not None:
            self._theme_name = theme_name
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        text_col = tok.text_primary
        bg_col = tok.bg_elevated if tok.is_dark else "#FFFFFF"
        border_col = tok.accent if tok.is_dark else "#2979CC"
        self.setStyleSheet(
            f"""
            QFrame#InlineFaceNamePopup {{
                background: {bg_col};
                border: 1.5px solid {border_col};
                border-radius: {tok.radius_sm}px;
            }}
            QLineEdit#InlineFaceNameInput,
            QLineEdit#InlineFaceNameInput:focus {{
                background: transparent;
                border: none;
                font-family: 'Segoe UI';
                font-size: 9pt;
                color: {text_col};
                selection-background-color: {tok.selection_bg};
                selection-color: {tok.selection_text};
                padding: 1px 4px;
            }}
            """
        )
        line_ss = (
            f"QLineEdit#InlineFaceNameInput, QLineEdit#InlineFaceNameInput:focus {{"
            f" background: transparent; border: none; font-family: 'Segoe UI';"
            f" font-size: 9pt; color: {text_col};"
            f" selection-background-color: {tok.selection_bg};"
            f" selection-color: {tok.selection_text}; padding: 1px 4px; }}"
        )
        self.txt_name.setStyleSheet(line_ss)
        pal = self.txt_name.palette()
        pal.setColor(QPalette.ColorRole.Text, QColor(text_col))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(text_col))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(tok.text_secondary))
        pal.setColor(QPalette.ColorRole.Base, QColor(bg_col))
        self.txt_name.setPalette(pal)

        if tok.is_dark:
            self.btn_done.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 2px; }}"
                f"QPushButton:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.success}; }}"
                f"QPushButton:pressed {{ background: {tok.selection_bg}; }}"
            )
            self.btn_cancel.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 2px; }}"
                f"QPushButton:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.danger}; }}"
                f"QPushButton:pressed {{ background: {tok.selection_bg}; }}"
            )
        else:
            self.btn_done.setStyleSheet(
                "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
                "QPushButton:hover { background: #E8F5E9; border: 1px solid #A5D6A7; }"
                "QPushButton:pressed { background: #C8E6C9; }"
            )
            self.btn_cancel.setStyleSheet(
                "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
                "QPushButton:hover { background: #FFEBEE; border: 1px solid #FFCDD2; }"
                "QPushButton:pressed { background: #FFCDD2; }"
            )

        popup_view = self.completer.popup()
        if popup_view is not None:
            popup_view.setStyleSheet(
                f"QAbstractItemView {{"
                f" background: {bg_col}; color: {text_col};"
                f" border: 1px solid {tok.border_subtle};"
                f" selection-background-color: {tok.selection_bg};"
                f" selection-color: {tok.selection_text}; }}"
            )

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._on_cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def set_people_list(self, names: list[str]) -> None:
        model = QStringListModel(names, self.completer)
        self.completer.setModel(model)

    def popup_at(
        self,
        face_id: int,
        pos_view: QPoint,
        initial_text: str = "",
        target_badge: Any | None = None,
        unlinked_names: list[str] | None = None,
    ) -> None:
        self.current_face_id = face_id
        self._target_badge = target_badge
        if self._target_badge is not None:
            self._target_badge.setVisible(False)
        self.txt_name.setText(initial_text)
        self.txt_name.selectAll()

        if hasattr(self, "_quick_btns"):
            for b in self._quick_btns:
                b.deleteLater()
        self._quick_btns = []

        cands = [c.strip() for c in (unlinked_names or []) if c and c.strip()]
        if cands:
            from src.ui.theme_tokens import get_theme_tokens

            tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
            q_bg = tok.bg_card if tok.is_dark else "#E8F4FD"
            q_bdr = tok.border_subtle if tok.is_dark else "#70A6E8"
            q_fg = tok.text_primary if tok.is_dark else "#104C8A"
            q_hover = tok.bg_hover if tok.is_dark else "#D0E8FC"
            q_hover_bdr = tok.accent if tok.is_dark else "#2979CC"
            for cand in cands[:2]:
                btn = QPushButton(f"Link {cand}", self)
                btn.setFixedHeight(20)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(f"Link detected face to tagged person '{cand}'")
                btn.setStyleSheet(
                    f"""
                    QPushButton {{
                        background: {q_bg};
                        border: 1px solid {q_bdr};
                        border-radius: 2px;
                        color: {q_fg};
                        font-family: 'Segoe UI';
                        font-size: 8pt;
                        font-weight: 600;
                        padding: 0 4px;
                    }}
                    QPushButton:hover {{
                        background: {q_hover};
                        border-color: {q_hover_bdr};
                    }}
                    """
                )
                btn.clicked.connect(lambda _, c=cand: self._on_quick_link(c))
                self.layout().insertWidget(self.layout().indexOf(self.btn_done), btn)
                self._quick_btns.append(btn)

        self.adjustSize()
        w = max(180, self.sizeHint().width())
        self.resize(w, 26)
        # Position popup directly centered over where the badge was
        self.move(pos_view.x() - w // 2, pos_view.y() - 13)
        self.show()
        self.raise_()
        self.txt_name.setFocus()

    def _on_quick_link(self, person_name: str) -> None:
        if person_name and self.current_face_id is not None:
            fid = self.current_face_id
            self.hide()
            self.name_committed.emit(fid, person_name)

    def _on_commit(self) -> None:
        name = self.txt_name.text().strip()
        if name and self.current_face_id is not None:
            fid = self.current_face_id
            self.hide()
            self.name_committed.emit(fid, name)
        else:
            self._on_cancel()

    def _on_completer_activated(self, text: str) -> None:
        if text.strip() and self.current_face_id is not None:
            fid = self.current_face_id
            self.hide()
            self.name_committed.emit(fid, text.strip())

    def _on_cancel(self) -> None:
        self.hide()
        if self._target_badge is not None:
            self._target_badge.setVisible(True)
            self._target_badge = None
        self.cancelled.emit()


class _FaceNameBadgeItem(QGraphicsItem):
    """
    Zoom-independent WLPG face name pill rendered directly below the bottom center
    of a face rectangle.
    Uses ItemIgnoresTransformations so the text is always a crisp 9.5pt Segoe UI pill
    regardless of photo resolution or zoom level.
    Supports confirmed faces, unconfirmed suggestions, and detected unknown faces.
    """

    def __init__(
        self,
        name: str,
        person_id: int | None = None,
        face_id: int | None = None,
        state: int = 1,
        is_suggestion: bool = False,
        is_unknown: bool = False,
        viewer: Any | None = None,
    ) -> None:
        super().__init__()
        self.name = str(name or "")
        self.person_id = person_id
        self.face_id = face_id
        self.state = int(state)
        self.is_suggestion = bool(is_suggestion)
        self.is_unknown = bool(is_unknown)
        self.viewer = viewer
        self.highlighted: bool = False
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        self.setZValue(15)
        self._font = QFont("Segoe UI", 10, QFont.DemiBold)
        fm = QFontMetrics(self._font)
        disp_txt = f"{self.name}?" if self.is_suggestion else self.name
        text_w = max(32, fm.horizontalAdvance(disp_txt))
        extra_w = 68 if self.is_suggestion else 22
        self._pill_w = float(text_w + extra_w)
        self._pill_h = float(max(24, fm.height() + 6))
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        self.sensor: Any | None = None

    def setText(self, text: str) -> None:
        self.prepareGeometryChange()
        self.name = str(text or "")
        fm = QFontMetrics(self._font)
        disp_txt = f"{self.name}?" if self.is_suggestion else self.name
        text_w = max(32, fm.horizontalAdvance(disp_txt))
        extra_w = 68 if self.is_suggestion else 22
        self._pill_w = float(text_w + extra_w)
        self._pill_h = float(max(24, fm.height() + 6))
        self.update()

    def text(self) -> str:
        return self.name

    def set_highlighted(self, highlighted: bool) -> None:
        if self.highlighted != highlighted:
            self.highlighted = highlighted
            self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-self._pill_w / 2.0 - 2.0, 2.0, self._pill_w + 4.0, self._pill_h + 6.0)

    def hoverEnterEvent(self, event) -> None:
        sensor = getattr(self, "sensor", None)
        if sensor is not None:
            if hasattr(sensor, "_leave_timer"):
                sensor._leave_timer.stop()
            for it in getattr(sensor, "related_items", []):
                it.setVisible(True)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        sensor = getattr(self, "sensor", None)
        if sensor is not None and hasattr(sensor, "_leave_timer"):
            sensor._leave_timer.start(250)
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.viewer is not None and self.face_id is not None:
            if self.is_unknown:
                event.accept()
                badge_center_scene = self.mapToScene(QPointF(0, self._pill_h * 0.5))
                vp_pos = self.viewer.graphics_view.mapFromScene(badge_center_scene)
                self.viewer.prompt_inline_name_face(self.face_id, vp_pos, initial_text="", target_badge=self)
                return
            elif self.is_suggestion:
                pos_x = event.pos().x()
                half_w = self._pill_w / 2.0
                if pos_x >= half_w - 28.0:
                    event.accept()
                    self.viewer.face_suggestion_rejected.emit(self.person_id or 0, self.face_id)
                    return
                elif pos_x >= half_w - 56.0:
                    event.accept()
                    self.viewer.face_suggestion_confirmed.emit(self.person_id or 0, self.face_id)
                    return
                else:
                    event.accept()
                    badge_center_scene = self.mapToScene(QPointF(0, self._pill_h * 0.5))
                    vp_pos = self.viewer.graphics_view.mapFromScene(badge_center_scene)
                    pname = self.name.split("?")[0].strip()
                    self.setVisible(False)
                    self.viewer.prompt_inline_name_face(self.face_id, vp_pos, initial_text=pname, target_badge=self)
                    return
            else:
                # Confirmed person tag: clicking allows directly editing or retagging the name
                event.accept()
                badge_center_scene = self.mapToScene(QPointF(0, self._pill_h * 0.5))
                vp_pos = self.viewer.graphics_view.mapFromScene(badge_center_scene)
                self.setVisible(False)
                self.viewer.prompt_inline_name_face(self.face_id, vp_pos, initial_text=self.name, target_badge=self)
                return
        super().mousePressEvent(event)

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        if not self.name:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(-self._pill_w / 2.0, 4.0, self._pill_w, self._pill_h)

        # Subtle drop shadow
        shadow_rect = rect.translated(0.0, 1.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 75))
        painter.drawRoundedRect(shadow_rect, 4.0, 4.0)

        # Pill background & border
        if self.highlighted:
            painter.setBrush(QColor("#D8EAFD"))
            painter.setPen(QPen(QColor("#2979CC"), 1.4))
        elif self.is_unknown:
            painter.setBrush(QColor("#FFFFFF"))
            pen = QPen(QColor("#70A6E8"), 1.2, Qt.DashLine)
            painter.setPen(pen)
        elif self.is_suggestion:
            painter.setBrush(QColor("#F0F8FF"))
            pen = QPen(QColor("#00B4D8"), 1.2, Qt.DashLine)
            painter.setPen(pen)
        else:
            painter.setBrush(QColor(238, 242, 247, 245))
            painter.setPen(QPen(QColor("#7A8A99"), 1.0))
        painter.drawRoundedRect(rect, 3.5, 3.5)

        painter.setFont(self._font)
        half_w = self._pill_w / 2.0
        if self.is_suggestion:
            # Draw suggestion name with question mark on the left, with full margin so '?' is never cut off
            disp_txt = f"{self.name}?" if not self.name.endswith("?") else self.name
            fm = QFontMetrics(self._font)
            text_w = fm.horizontalAdvance(disp_txt)
            text_rect = QRectF(-half_w + 10.0, 4.0, text_w + 16.0, self._pill_h)
            painter.setPen(QColor("#0B3D91"))
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, disp_txt)

            # Vector green checkmark icon
            btn_check_center = QPointF(half_w - 40.0, 4.0 + self._pill_h * 0.5)
            painter.setPen(QPen(QColor("#2E7D32"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLine(
                QPointF(btn_check_center.x() - 4.5, btn_check_center.y()),
                QPointF(btn_check_center.x() - 1.5, btn_check_center.y() + 3.5),
            )
            painter.drawLine(
                QPointF(btn_check_center.x() - 1.5, btn_check_center.y() + 3.5),
                QPointF(btn_check_center.x() + 4.5, btn_check_center.y() - 3.5),
            )

            # Vector red cross icon
            btn_cross_center = QPointF(half_w - 16.0, 4.0 + self._pill_h * 0.5)
            painter.setPen(QPen(QColor("#C50F1F"), 1.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(
                QPointF(btn_cross_center.x() - 3.5, btn_cross_center.y() - 3.5),
                QPointF(btn_cross_center.x() + 3.5, btn_cross_center.y() + 3.5),
            )
            painter.drawLine(
                QPointF(btn_cross_center.x() + 3.5, btn_cross_center.y() - 3.5),
                QPointF(btn_cross_center.x() - 3.5, btn_cross_center.y() + 3.5),
            )
        elif self.is_unknown:
            painter.setPen(QColor("#1A5FB4"))
            painter.drawText(rect, Qt.AlignCenter, self.name)
        else:
            painter.setPen(QColor("#111111"))
            painter.drawText(rect, Qt.AlignCenter, self.name)
        painter.restore()


class _FaceHoverRegionItem(QGraphicsRectItem):
    """Transparent sensor that detects mouse hover over a face region to reveal face boxes and badges."""

    def __init__(
        self,
        rect: QRectF,
        viewer: "SingleMediaViewer",
        related_items: list[QGraphicsItem],
        person_id: int | None,
        region_data: dict | None = None,
    ) -> None:
        super().__init__(rect)
        self.viewer = viewer
        self.related_items = related_items
        self.person_id = person_id
        self.region_data = region_data or {}
        self.related_badge: _FaceNameBadgeItem | None = None
        self._leave_timer = QTimer(self.viewer if isinstance(self.viewer, QWidget) else None)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.timeout.connect(self._do_leave_hide)
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.LeftButton | Qt.RightButton)
        self.setPen(QPen(Qt.NoPen))
        self.setBrush(QBrush(QColor(0, 0, 0, 1)))
        self.setZValue(3)

    def hoverEnterEvent(self, event) -> None:
        if hasattr(self.viewer, "is_in_edit_mode") and self.viewer.is_in_edit_mode():
            return
        if hasattr(self, "_leave_timer"):
            self._leave_timer.stop()
        popup = getattr(self.viewer, "_inline_name_popup", None)
        popup_fid = popup.current_face_id if (popup is not None and popup.isVisible()) else None
        for it in self.related_items:
            if isinstance(it, _FaceNameBadgeItem) and popup_fid is not None and it.face_id == popup_fid:
                continue
            it.setVisible(True)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._leave_timer.start(250)
        super().hoverLeaveEvent(event)

    def _do_leave_hide(self) -> None:
        fid = self.region_data.get("face_id") or self.region_data.get("region_id")
        is_highlighted = (
            (self.person_id is not None and getattr(self.viewer, "_highlighted_person_id", None) == self.person_id)
            or (fid is not None and getattr(self.viewer, "_highlighted_region_id", None) == fid)
        )
        if not is_highlighted:
            if self.related_badge is not None and self.related_badge.isUnderMouse():
                return
            if self.isUnderMouse():
                return
            for it in self.related_items:
                it.setVisible(False)

    def mousePressEvent(self, event) -> None:
        if hasattr(self.viewer, "is_in_edit_mode") and self.viewer.is_in_edit_mode():
            super().mousePressEvent(event)
            return
        if event.button() == Qt.LeftButton:
            reg = self.region_data
            fid = reg.get("face_id") or reg.get("region_id")
            pname = reg.get("person_name") or reg.get("name")
            st = reg.get("state", 1 if reg.get("person_id") else 0)
            if fid is not None and (st == 0 or not pname):
                event.accept()
                badge_item = next((it for it in self.related_items if isinstance(it, _FaceNameBadgeItem)), None)
                if badge_item is not None:
                    badge_center_scene = badge_item.mapToScene(QPointF(0, badge_item._pill_h * 0.5))
                    vp_pos = self.viewer.graphics_view.mapFromScene(badge_center_scene)
                    self.viewer.prompt_inline_name_face(fid, vp_pos, initial_text=pname or "", target_badge=badge_item)
                else:
                    r = self.rect()
                    bot_center = QPointF(r.center().x(), r.bottom())
                    vp_pos = self.viewer.graphics_view.mapFromScene(bot_center)
                    self.viewer.prompt_inline_name_face(fid, vp_pos, initial_text=pname or "")
                return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if hasattr(self.viewer, "is_in_edit_mode") and self.viewer.is_in_edit_mode():
            event.ignore()
            return
        event.accept()
        self.viewer.show_face_region_context_menu(
            event.screenPos(), self.region_data, self.person_id
        )


class _FaceAdjustToolbar(QFrame):
    """Floating Aero action pill shown when interactively adjusting a face bounding box."""

    saved = Signal()
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FaceAdjustToolbar")
        self._theme_name: str | None = None
        self._is_dark: bool = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        lbl = QLabel("Adjust face box:", self)
        layout.addWidget(lbl)

        btn_save = QPushButton("✓ Done", self)
        btn_save.setObjectName("AdjustSaveBtn")
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_save.setToolTip("Save new bounding box (Enter)")
        btn_save.clicked.connect(self.saved.emit)
        layout.addWidget(btn_save)

        btn_cancel = QPushButton("✕ Cancel", self)
        btn_cancel.setObjectName("AdjustCancelBtn")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setToolTip("Cancel adjustment (Esc)")
        btn_cancel.clicked.connect(self.cancelled.emit)
        layout.addWidget(btn_cancel)
        self.apply_theme_mode(is_dark=False)
        self.adjustSize()

    def apply_theme_mode(self, theme_name: str | None = None, *, is_dark: bool | None = None) -> None:
        from src.ui.media_viewer_theme import face_adjust_toolbar_qss
        from src.ui.theme_tokens import get_theme_tokens

        if theme_name is not None:
            self._theme_name = theme_name
        if is_dark is not None:
            self._is_dark = bool(is_dark)
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        self._is_dark = tok.is_dark
        self.setStyleSheet(face_adjust_toolbar_qss(tok))


class _FaceTagTargetBoxItem(QGraphicsItem):
    """
    Interactive WLPG manual face tagging box with thick white corner brackets
    for face region tagging.
    Can be dragged by its interior or resized by its corners/edges.
    """

    def __init__(
        self,
        rect: QRectF,
        image_bounds: QRectF,
        on_changed_callback=None,
        on_changed=None,
    ) -> None:
        super().__init__()
        self._rect = QRectF(rect)
        self._image_bounds = QRectF(image_bounds)
        self._on_changed = on_changed if on_changed is not None else on_changed_callback
        self._drag_mode: str | None = None
        self._drag_start_scene = QPointF()
        self._drag_start_rect = QRectF()
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setZValue(25)

    def rect(self) -> QRectF:
        return QRectF(self._rect)

    def setRect(self, rect: QRectF) -> None:
        self.prepareGeometryChange()
        self._rect = self._clamp_rect(rect)
        self.update()
        if self._on_changed is not None:
            self._on_changed()

    set_rect = setRect

    def _clamp_rect(self, r: QRectF) -> QRectF:
         r = r.normalized()
         ib = self._image_bounds
         if ib.isEmpty():
             return r
         min_sz = max(16.0, min(ib.width(), ib.height()) * 0.03)
         w = max(min_sz, min(r.width(), ib.width()))
         h = max(min_sz, min(r.height(), ib.height()))
         x = max(ib.left(), min(r.left(), ib.right() - w))
         y = max(ib.top(), min(r.top(), ib.bottom() - h))
         return QRectF(x, y, w, h)

    def boundingRect(self) -> QRectF:
        pad = 24.0
        return self._rect.adjusted(-pad, -pad, pad, pad)

    def _hit_mode(self, pos: QPointF) -> str | None:
        r = self._rect
        # Scale tolerance by view zoom so handles are easy to grab at any resolution
        tol = max(10.0, min(r.width(), r.height()) * 0.16)
        near_l = abs(pos.x() - r.left()) <= tol
        near_r = abs(pos.x() - r.right()) <= tol
        near_t = abs(pos.y() - r.top()) <= tol
        near_b = abs(pos.y() - r.bottom()) <= tol
        in_x = (r.left() - tol) <= pos.x() <= (r.right() + tol)
        in_y = (r.top() - tol) <= pos.y() <= (r.bottom() + tol)

        if near_t and near_l:
            return "tl"
        if near_t and near_r:
            return "tr"
        if near_b and near_l:
            return "bl"
        if near_b and near_r:
            return "br"
        if near_l and in_y:
            return "l"
        if near_r and in_y:
            return "r"
        if near_t and in_x:
            return "t"
        if near_b and in_x:
            return "b"
        if r.contains(pos):
            return "move"
        return None

    def hoverMoveEvent(self, event) -> None:
        mode = self._hit_mode(event.pos())
        cursors = {
            "tl": Qt.SizeFDiagCursor,
            "br": Qt.SizeFDiagCursor,
            "tr": Qt.SizeBDiagCursor,
            "bl": Qt.SizeBDiagCursor,
            "l": Qt.SizeHorCursor,
            "r": Qt.SizeHorCursor,
            "t": Qt.SizeVerCursor,
            "b": Qt.SizeVerCursor,
            "move": Qt.SizeAllCursor,
        }
        if mode in cursors:
            self.setCursor(cursors[mode])
        else:
            self.unsetCursor()
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            mode = self._hit_mode(event.pos())
            if mode is not None:
                self._drag_mode = mode
                self._drag_start_scene = event.scenePos()
                self._drag_start_rect = QRectF(self._rect)
                event.accept()
                return
        event.ignore()

    def mouseMoveEvent(self, event) -> None:
        if not self._drag_mode:
            super().mouseMoveEvent(event)
            return
        delta = event.scenePos() - self._drag_start_scene
        r = QRectF(self._drag_start_rect)
        min_sz = max(16.0, min(self._image_bounds.width(), self._image_bounds.height()) * 0.03)
        m = self._drag_mode
        if m == "move":
            r.translate(delta)
        else:
            if "l" in m:
                r.setLeft(min(r.right() - min_sz, r.left() + delta.x()))
            if "r" in m:
                r.setRight(max(r.left() + min_sz, r.right() + delta.x()))
            if "t" in m:
                r.setTop(min(r.bottom() - min_sz, r.top() + delta.y()))
            if "b" in m:
                r.setBottom(max(r.top() + min_sz, r.bottom() + delta.y()))
        self.setRect(r)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_mode:
            self._drag_mode = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        painter.save()
        r = self._rect

        # 1. Outer dark shadow border + crisp inner white border (cosmetic so thickness is zoom-invariant)
        shadow_pen = QPen(QColor(0, 0, 0, 165), 3.0)
        shadow_pen.setCosmetic(True)
        painter.setPen(shadow_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(r)

        thin_white = QPen(QColor(255, 255, 255, 210), 1.4)
        thin_white.setCosmetic(True)
        painter.setPen(thin_white)
        painter.drawRect(r)

        # 2. Thick white L-shaped corner brackets
        arm = max(6.0, min(r.width(), r.height()) * 0.22)
        path = QPainterPath()
        # Top-Left
        path.moveTo(r.left(), r.top() + arm)
        path.lineTo(r.left(), r.top())
        path.lineTo(r.left() + arm, r.top())
        # Top-Right
        path.moveTo(r.right() - arm, r.top())
        path.lineTo(r.right(), r.top())
        path.lineTo(r.right(), r.top() + arm)
        # Bottom-Left
        path.moveTo(r.left(), r.bottom() - arm)
        path.lineTo(r.left(), r.bottom())
        path.lineTo(r.left() + arm, r.bottom())
        # Bottom-Right
        path.moveTo(r.right() - arm, r.bottom())
        path.lineTo(r.right(), r.bottom())
        path.lineTo(r.right(), r.bottom() - arm)

        corner_shadow = QPen(QColor(0, 0, 0, 190), 5.5, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin)
        corner_shadow.setCosmetic(True)
        painter.setPen(corner_shadow)
        painter.drawPath(path)

        corner_white = QPen(QColor(255, 255, 255, 255), 3.5, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin)
        corner_white.setCosmetic(True)
        painter.setPen(corner_white)
        painter.drawPath(path)
        painter.restore()


class _PersonPopupRowButton(QPushButton):
    """Clickable row in the WLPG 'Tag someone' popup with 36x36 square face avatar and name."""

    person_clicked = Signal(str)

    def __init__(
        self,
        name: str,
        avatar_pixmap: QPixmap,
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
        is_dark: bool = False,
    ) -> None:
        super().__init__(parent)
        self.person_name = name
        self.setFixedHeight(42)
        self.setCursor(Qt.PointingHandCursor)
        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(4, 3, 6, 3)
        hbox.setSpacing(8)

        self.lbl_icon = QLabel(self)
        self.lbl_icon.setFixedSize(36, 36)
        self.lbl_icon.setPixmap(avatar_pixmap.scaled(36, 36, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        hbox.addWidget(self.lbl_icon)

        self.lbl_name = QLabel(name, self)
        hbox.addWidget(self.lbl_name, 1)
        self.apply_theme_mode(theme_name, is_dark=is_dark)
        self.clicked.connect(lambda: self.person_clicked.emit(self.person_name))

    def apply_theme_mode(self, theme_name: str | None = None, *, is_dark: bool | None = None) -> None:
        from src.ui.media_viewer_theme import person_popup_row_qss
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name, is_dark=bool(is_dark) if is_dark is not None else False)
        btn_qss, icon_qss, lbl_qss = person_popup_row_qss(tok)
        self.setStyleSheet(btn_qss)
        self.lbl_icon.setStyleSheet(icon_qss)
        self.lbl_name.setStyleSheet(lbl_qss)


class _TagSomeonePopup(QFrame):
    """
    Floating WLPG 'Tag someone' card anchored beside the active face target box
    for face region tagging.
    Displays:
    - 'Tag someone' blue title + '✕' close button
    - Search QLineEdit with magnifying glass icon
    - Scrollable list of existing people with 36x36 square face avatars + names
    """

    person_selected = Signal(str)
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TagSomeonePopup")
        self.setFixedSize(235, 280)
        self._theme_name: str | None = None
        self._is_dark: bool = False
        self._people_data: list[dict] = []
        self._opacity_fx = QGraphicsOpacityEffect(self)
        self._opacity_fx.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_fx)
        self._fade_anim: QPropertyAnimation | None = None

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(10, 8, 10, 10)
        vbox.setSpacing(6)

        # 1. Header row: "Tag someone" + close "✕"
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel("Tag someone", self)
        hdr.addWidget(self.lbl_title)
        hdr.addStretch(1)

        self.btn_close = QToolButton(self)
        self.btn_close.setText("✕")
        self.btn_close.setFixedSize(18, 18)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self.cancelled.emit)
        hdr.addWidget(self.btn_close)
        vbox.addLayout(hdr)

        # 2. Search input box with magnifying glass icon
        self._search_frame = QFrame(self)
        self._search_frame.setObjectName("TagSomeoneSearchFrame")
        self._search_frame.setFixedHeight(24)
        s_hbox = QHBoxLayout(self._search_frame)
        s_hbox.setContentsMargins(4, 1, 4, 1)
        s_hbox.setSpacing(4)

        self.txt_search = QLineEdit(self._search_frame)
        self.txt_search.setPlaceholderText("Type a name")
        self.txt_search.textChanged.connect(self._filter_list)
        self.txt_search.returnPressed.connect(self._on_return_pressed)
        s_hbox.addWidget(self.txt_search, 1)

        lbl_mag = QLabel(self._search_frame)
        lbl_mag.setFixedSize(16, 16)
        lbl_mag.setPixmap(make_wlpg_icon("text_search", 14).pixmap(14, 14))
        lbl_mag.setStyleSheet("border: none; background: transparent;")
        s_hbox.addWidget(lbl_mag)
        vbox.addWidget(self._search_frame)

        # 3. Scrollable People List
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_container = QWidget(self.scroll_area)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(2, 2, 2, 2)
        self.list_layout.setSpacing(1)
        self.list_layout.addStretch(1)
        self.scroll_area.setWidget(self.list_container)
        vbox.addWidget(self.scroll_area, 1)
        self.apply_theme_mode(is_dark=False)

    def apply_theme_mode(self, theme_name: str | None = None, *, is_dark: bool | None = None) -> None:
        from src.ui.media_viewer_theme import tag_someone_popup_qss
        from src.ui.theme_tokens import get_theme_tokens

        if theme_name is not None:
            self._theme_name = theme_name
        if is_dark is not None:
            self._is_dark = bool(is_dark)
        tok = get_theme_tokens(self._theme_name, is_dark=self._is_dark)
        self._is_dark = tok.is_dark
        styles = tag_someone_popup_qss(tok)
        self.setStyleSheet(styles["frame"])
        self.lbl_title.setStyleSheet(styles["title"])
        self.btn_close.setStyleSheet(styles["close"])
        self._search_frame.setStyleSheet(styles["search_frame"])
        self.txt_search.setStyleSheet(styles["search_input"])
        pal = self.txt_search.palette()
        pal.setColor(QPalette.ColorRole.Text, QColor(tok.text_primary))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(tok.text_primary))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(tok.text_secondary))
        pal.setColor(QPalette.ColorRole.Base, QColor(tok.bg_input))
        self.txt_search.setPalette(pal)
        self.scroll_area.setStyleSheet(styles["scroll"])
        self.list_container.setStyleSheet(styles["container"])
        for row_btn in self.list_container.findChildren(_PersonPopupRowButton):
            row_btn.apply_theme_mode(tok.name, is_dark=tok.is_dark)

    def populate_people(self, people_list: list[dict]) -> None:
        self._people_data = list(people_list)
        self.txt_search.clear()
        self._rebuild_rows("")

    populate = populate_people

    def focus_input(self) -> None:
        self.txt_search.setFocus(Qt.ActiveWindowFocusReason)
        self.txt_search.selectAll()
        QTimer.singleShot(0, lambda: (self.txt_search.setFocus(Qt.ActiveWindowFocusReason), self.txt_search.selectAll()))

    def showEvent(self, event: Any) -> None:
        if getattr(self, "_fade_anim", None) is not None:
            self._fade_anim.stop()
        if hasattr(self, "_opacity_fx"):
            self._opacity_fx.setOpacity(1.0)
        super().showEvent(event)

    def fade_out_and_hide(self) -> None:
        if not self.isVisible():
            return
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation

        if getattr(self, "_fade_anim", None) is not None:
            self._fade_anim.stop()
        anim = QPropertyAnimation(self._opacity_fx, b"opacity", self)
        anim.setDuration(140)
        anim.setStartValue(float(self._opacity_fx.opacity()))
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(self.hide)
        self._fade_anim = anim
        anim.start()

    def _filter_list(self, text: str) -> None:
        self._rebuild_rows(text.strip())

    def _rebuild_rows(self, query: str) -> None:
        from src.ui.people_autocomplete import rank_people_dicts

        while self.list_layout.count() > 0:
            item = self.list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        q_lower = query.lower()
        matched = rank_people_dicts(query, self._people_data)
        for p in matched:
            pname = str(p.get("name", ""))
            blob = p.get("thumbnail_blob")
            pix = make_person_avatar_pixmap(pname, blob, size=36)
            row_btn = _PersonPopupRowButton(
                pname, pix, self.list_container, theme_name=self._theme_name, is_dark=self._is_dark
            )
            row_btn.person_clicked.connect(self.person_selected.emit)
            self.list_layout.addWidget(row_btn)

        if query and not any(str(p.get("name", "")).lower() == q_lower for p in matched):
            pix_new = make_person_avatar_pixmap(query, None, size=36)
            row_new = _PersonPopupRowButton(
                query, pix_new, self.list_container, theme_name=self._theme_name, is_dark=self._is_dark
            )
            row_new.person_clicked.connect(self.person_selected.emit)
            self.list_layout.addWidget(row_new)

        self.list_layout.addStretch(1)

    def _on_return_pressed(self) -> None:
        text = self.txt_search.text().strip()
        if text:
            self.person_selected.emit(text)
            return
        # If search is empty and there is at least one person row, pick the first
        if self._people_data:
            first_name = str(self._people_data[0].get("name", "")).strip()
            if first_name:
                self.person_selected.emit(first_name)


def _clear_face_overlays(viewer: Any) -> None:
    if hasattr(viewer, "_inline_name_popup") and viewer._inline_name_popup is not None:
        viewer._inline_name_popup.hide()
    for item in viewer._face_overlay_items:
        if item.scene() is viewer.scene:
            viewer.scene.removeItem(item)
    viewer._face_overlay_items.clear()


def reload_faces(viewer: Any, highlight_new: bool = False) -> None:
    """Re-fetches and renders face regions from the database for the current media immediately."""
    if viewer.current_media_id is None:
        return
    mw = getattr(viewer, "main_window", None) or viewer.window()
    if not hasattr(mw, "catalog_repo"):
        return
    try:
        detail = mw.catalog_repo.get_media_detail(int(viewer.current_media_id))
        viewer.render_face_regions(detail.get("people", []))
        if highlight_new:
            viewer.temporarily_show_face_overlays(duration_ms=6000)
        if hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
            summary = mw.catalog_repo.get_selection_summary([int(viewer.current_media_id)])
            mw.right_tag_dock.bind_selection([int(viewer.current_media_id)], summary)
    except Exception:
        pass


def render_face_regions(viewer: Any, people_regions: list[dict]) -> None:
    """Draws normalized XMP MP:RegionInfo face rectangles and screen-space name badges on static images."""
    viewer._clear_face_overlays()
    viewer._current_people_regions = list(people_regions or [])
    if viewer.current_is_video or viewer.current_pil_image is None:
        return

    # Determine master dimensions
    if viewer.master_np_rgb is not None:
        mw = float(viewer.master_np_rgb.shape[1])
        mh = float(viewer.master_np_rgb.shape[0])
    else:
        mw = float(viewer.current_pil_image.size[0])
        mh = float(viewer.current_pil_image.size[1])

    crop_rect = getattr(viewer.current_recipe, "crop_rect", None)
    if crop_rect is not None:
        cl, ct, cr, cb = [float(v) for v in crop_rect]
        cw = max(1.0, cr - cl)
        ch = max(1.0, cb - ct)
    else:
        cl, ct = 0.0, 0.0
        cw, ch = mw, mh

    for reg in viewer._current_people_regions:
        rx = float(reg.get("rect_x") or 0.0)
        ry = float(reg.get("rect_y") or 0.0)
        rw = float(reg.get("rect_w") or 0.0)
        rh = float(reg.get("rect_h") or 0.0)
        if rw <= 0.0 or rh <= 0.0:
            continue

        # Convert normalized master coordinates to master pixels
        fx = rx * mw
        fy = ry * mh
        fw = rw * mw
        fh = rh * mh
        face_orig_area = fw * fh

        # Map to scene coordinates (offset by crop top-left)
        sx = fx - cl
        sy = fy - ct

        # Clip against visible scene area [0, cw] x [0, ch]
        ix1 = max(0.0, sx)
        iy1 = max(0.0, sy)
        ix2 = min(cw, sx + fw)
        iy2 = min(ch, sy + fh)

        if ix2 <= ix1 or iy2 <= iy1:
            # Completely outside cropped area
            continue

        visible_area = (ix2 - ix1) * (iy2 - iy1)
        if face_orig_area > 0 and (visible_area / face_orig_area) < 0.25:
            # Less than 25% of face is visible: omit face tag
            continue

        rect_scene = QRectF(ix1, iy1, ix2 - ix1, iy2 - iy1)

        pid = reg.get("person_id")
        fid = reg.get("face_id") or reg.get("region_id")
        st = int(reg.get("state", 1 if (pid and not reg.get("is_unconfirmed")) else 0))
        pname = str(reg.get("person_name") or reg.get("name") or "").strip()

        shadow_box = QGraphicsRectItem(rect_scene)
        shadow_pen = QPen(QColor(0, 0, 0, 165), 3.0)
        shadow_pen.setCosmetic(True)
        shadow_box.setPen(shadow_pen)
        shadow_box.setBrush(QBrush(Qt.transparent))
        shadow_box.setZValue(2)
        shadow_box.setData(0, pid)
        shadow_box.setData(1, fid)
        shadow_box.setData(3, st)
        shadow_box.setVisible(False)
        viewer.scene.addItem(shadow_box)
        viewer._face_overlay_items.append(shadow_box)

        box = QGraphicsRectItem(rect_scene)
        if st == 1:
            fg_pen = QPen(QColor("#FFFFFF"), 1.5, Qt.SolidLine)
        elif pname:
            fg_pen = QPen(QColor("#00B4D8"), 1.8, Qt.DashLine)
        else:
            fg_pen = QPen(QColor("#70A6E8"), 1.8, Qt.DashLine)
        fg_pen.setCosmetic(True)
        box.setPen(fg_pen)
        box.setBrush(QBrush(Qt.transparent))
        box.setZValue(2.5)
        box.setData(0, pid)
        box.setData(1, fid)
        box.setData(3, st)
        box.setVisible(False)
        viewer.scene.addItem(box)
        viewer._face_overlay_items.append(box)

        if st == 1:
            display_pill = pname
            is_sug = False
            is_unk = False
        elif pname:
            display_pill = pname
            is_sug = True
            is_unk = False
        else:
            display_pill = "Who is this?"
            is_sug = False
            is_unk = True

        badge = _FaceNameBadgeItem(
            display_pill,
            person_id=pid,
            face_id=fid,
            state=st,
            is_suggestion=is_sug,
            is_unknown=is_unk,
            viewer=viewer,
        )
        badge.setPos(rect_scene.center().x(), min(ch - 10.0, rect_scene.bottom()))
        badge.setData(0, pid)
        badge.setData(1, fid)
        badge.setData(3, st)
        badge.setVisible(False)
        viewer.scene.addItem(badge)
        viewer._face_overlay_items.append(badge)

        # Interactive hover sensor over face region
        related = [shadow_box, box, badge]
        sensor_rect = QRectF(rect_scene)
        sensor_rect.adjust(-8, -8, 8, max(46.0, rect_scene.height() * 0.35))
        sensor = _FaceHoverRegionItem(sensor_rect, viewer, related, pid, region_data=reg)
        sensor.setData(0, pid)
        sensor.setData(1, fid)
        sensor.setData(3, st)
        sensor.related_badge = badge
        badge.sensor = sensor
        viewer.scene.addItem(sensor)
        viewer._face_overlay_items.append(sensor)

    if viewer.is_in_edit_mode():
        viewer._update_face_overlays_visibility()


def prompt_inline_name_face(
    viewer,
    face_id: int,
    pos_view: QPoint,
    initial_text: str = "",
    target_badge: Any | None = None,
) -> None:
    """Opens the on-canvas inline QLineEdit popup with completer for naming an unknown/suggested face."""
    mw = getattr(viewer, "main_window", None) or viewer.window()
    repo = getattr(mw, "catalog_repo", None) or getattr(mw, "repo", None)
    names = []
    if repo and hasattr(repo, "get_people_list"):
        try:
            names = [str(r["name"]) for r in repo.get_people_list() if r.get("name")]
        except Exception:
            names = []

    # Boxless / unlinked person tags on current photo
    unlinked_names = [
        str(r.get("person_name") or r.get("name") or "").strip()
        for r in getattr(viewer, "_current_people_regions", [])
        if int(r.get("state") or 0) == 1
        and (float(r.get("rect_w") or 0.0) <= 0.005 or float(r.get("rect_h") or 0.0) <= 0.005)
        and (r.get("person_name") or r.get("name"))
    ]
    merged_names = list(unlinked_names) + [n for n in names if n not in unlinked_names]
    viewer._inline_name_popup.set_people_list(merged_names)
    viewer._inline_name_popup.popup_at(
        face_id, pos_view, initial_text, target_badge=target_badge, unlinked_names=unlinked_names
    )


def _on_inline_name_committed(viewer: Any, face_id: int, name: str) -> None:
    viewer.face_region_named.emit(face_id, name)


def highlight_face_region(viewer: Any, region_id: int | None) -> None:
    """Highlights a specific face box by its media_people.id (region_id) on the photo canvas."""
    if viewer.is_in_edit_mode():
        return
    viewer._highlighted_region_id = region_id
    for item in viewer._face_overlay_items:
        if isinstance(item, _FaceHoverRegionItem):
            continue
        item_fid = item.data(1)
        is_match = region_id is not None and item_fid == region_id
        if is_match:
            item.setVisible(True)
            if isinstance(item, QGraphicsRectItem) and item.zValue() > 2.2:
                p = QPen(QColor("#3399FF"), 2.5)
                p.setCosmetic(True)
                item.setPen(p)
            elif isinstance(item, _FaceNameBadgeItem):
                item.set_highlighted(True)
        else:
            if isinstance(item, QGraphicsRectItem) and item.zValue() > 2.2:
                st = item.data(3) if item.data(3) is not None else 1
                col = QColor("#FFFFFF") if st == 1 else (QColor("#00B4D8") if st == 0 and item.data(0) else QColor("#70A6E8"))
                style = Qt.SolidLine if st == 1 else Qt.DashLine
                p = QPen(col, 1.5, style)
                p.setCosmetic(True)
                item.setPen(p)
            elif isinstance(item, _FaceNameBadgeItem):
                item.set_highlighted(False)
            item.setVisible(False)


def highlight_person_face(viewer: Any, person_id: int | None) -> None:
    """Highlights a specific person's face box and name badge on the image when hovered in the right pane."""
    if viewer.is_in_edit_mode():
        return
    viewer._highlighted_person_id = person_id
    for item in viewer._face_overlay_items:
        if isinstance(item, _FaceHoverRegionItem):
            continue
        item_pid = item.data(0)
        is_match = person_id is not None and item_pid == person_id
        if is_match:
            item.setVisible(True)
            if isinstance(item, QGraphicsRectItem) and item.zValue() > 2.2:
                p = QPen(QColor("#3399FF"), 2.5)
                p.setCosmetic(True)
                item.setPen(p)
            elif isinstance(item, _FaceNameBadgeItem):
                item.set_highlighted(True)
        else:
            if isinstance(item, QGraphicsRectItem) and item.zValue() > 2.2:
                p = QPen(QColor("#FFFFFF"), 1.5)
                p.setCosmetic(True)
                item.setPen(p)
            elif isinstance(item, _FaceNameBadgeItem):
                item.set_highlighted(False)
            item.setVisible(False)


def start_face_tagging_mode(
    viewer,
    initial_rect: tuple[float, float, float, float] | None = None,
    replace_person_id: int | None = None,
    prefill_name: str | None = None,
) -> bool:
    """
    Enters WLPG interactive face tagging mode:
    - Displays a movable/resizable white L-bracket face target box on the photo
    - Displays the floating 'Tag someone' popup card with existing people list + search
    """
    if viewer.current_is_video or viewer.current_pil_image is None or viewer.current_media_id is None:
        return False

    if viewer.is_crop_mode:
        viewer.set_crop_mode(False)
    if viewer.is_retouch_mode:
        viewer.set_retouch_mode(False)
    if viewer.is_red_eye_mode:
        viewer.set_red_eye_mode(False)
    if getattr(viewer, "is_markup_mode", False):
        viewer.set_markup_mode(False)

    viewer.stop_face_tagging_mode()
    viewer.is_face_tag_mode = True
    viewer._face_tag_replace_person_id = replace_person_id

    w, h = viewer.current_pil_image.size
    img_rect = QRectF(0, 0, w, h)

    mw = getattr(viewer, "main_window", None) or viewer.window()
    repo = getattr(mw, "repo", None)

    norm_rect: tuple[float, float, float, float] | None = initial_rect
    if norm_rect is None and replace_person_id is not None:
        for reg in viewer._current_people_regions:
            if reg.get("person_id") == replace_person_id:
                rx = float(reg.get("rect_x") or 0.0)
                ry = float(reg.get("rect_y") or 0.0)
                rw = float(reg.get("rect_w") or 0.0)
                rh = float(reg.get("rect_h") or 0.0)
                if rw > 0.0 and rh > 0.0:
                    norm_rect = (rx, ry, rw, rh)
                    break

    if norm_rect is None and repo is not None and hasattr(repo, "get_untagged_faces_for_media"):
        untagged = repo.get_untagged_faces_for_media(int(viewer.current_media_id))
        if untagged:
            u0 = untagged[0]
            norm_rect = (
                float(u0.get("rect_x") or 0.38),
                float(u0.get("rect_y") or 0.30),
                float(u0.get("rect_w") or 0.22),
                float(u0.get("rect_h") or 0.22),
            )

    if norm_rect is not None:
        rx, ry, rw, rh = norm_rect
        target_scene_rect = QRectF(rx * w, ry * h, max(32.0, rw * w), max(32.0, rh * h))
    else:
        side = max(48.0, min(w, h) * 0.22)
        target_scene_rect = QRectF((w - side) * 0.5, (h - side) * 0.42, side, side)

    viewer._face_target_item = _FaceTagTargetBoxItem(
        target_scene_rect,
        img_rect,
        on_changed=viewer._position_tag_someone_popup,
    )
    viewer.scene.addItem(viewer._face_target_item)

    people_rows = []
    if repo is not None and hasattr(repo, "get_people_list"):
        try:
            people_rows = repo.get_people_list()
        except Exception:
            people_rows = []
    viewer._tag_someone_popup.populate(people_rows)
    if prefill_name:
        viewer._tag_someone_popup.txt_search.setText(prefill_name)
        viewer._tag_someone_popup.txt_search.selectAll()
    viewer._tag_someone_popup.show()
    viewer._tag_someone_popup.raise_()
    viewer._position_tag_someone_popup()
    viewer._tag_someone_popup.focus_input()
    return True


def start_face_tag_mode_for_person(
    viewer,
    person_id: int,
    person_name: str,
    initial_rect: QRectF | tuple[float, float, float, float] | None = None,
) -> bool:
    """Starts interactive face tagging mode pre-targeted to position/link a box for person_name."""
    return viewer.start_face_tagging_mode(
        initial_rect=initial_rect,
        replace_person_id=person_id,
        prefill_name=person_name,
    )


def stop_face_tagging_mode(viewer: Any) -> None:
    """Exits interactive WLPG face tagging mode and hides the 'Tag someone' popup."""
    viewer.is_face_tag_mode = False
    viewer._face_tag_replace_person_id = None
    if viewer._face_target_item is not None:
        if viewer._face_target_item.scene() is viewer.scene:
            viewer.scene.removeItem(viewer._face_target_item)
        viewer._face_target_item = None
    if hasattr(viewer, "_tag_someone_popup") and viewer._tag_someone_popup is not None:
        if hasattr(viewer._tag_someone_popup, "fade_out_and_hide"):
            viewer._tag_someone_popup.fade_out_and_hide()
        else:
            viewer._tag_someone_popup.hide()
    if getattr(viewer, "is_face_adjust_mode", False):
        viewer.stop_face_adjust_mode()


def _position_tag_someone_popup(viewer: Any) -> None:
    if not getattr(viewer, "is_face_tag_mode", False):
        return
    if viewer._face_target_item is None or not viewer._tag_someone_popup.isVisible():
        return
    r = viewer._face_target_item.rect()
    top_right_vp = viewer.graphics_view.mapFromScene(QPointF(r.right(), r.top()))
    top_left_vp = viewer.graphics_view.mapFromScene(QPointF(r.left(), r.top()))
    pw = viewer._tag_someone_popup.width()
    ph = viewer._tag_someone_popup.height()
    gw = viewer.graphics_view.width()
    gh = viewer.graphics_view.height()

    px = top_right_vp.x() + 10
    if px + pw > gw - 8:
        px = max(8, top_left_vp.x() - pw - 10)
    py = max(8, min(gh - ph - 8, top_right_vp.y()))
    viewer._tag_someone_popup.move(px, py)


def _on_tag_someone_selected(viewer: Any, person_name: str) -> None:
    if not person_name or not person_name.strip():
        return
    viewer.tag_selected_crop_as_face(person_name.strip())


def show_face_region_context_menu(
    viewer, screen_pos: QPoint, region_data: dict, person_id: int | None
) -> QMenu:
    """Context menu when right-clicking a face region in Single Image View."""
    menu = QMenu(viewer)
    menu.setFont(QFont("Segoe UI", 9))

    mw = getattr(viewer, "main_window", None) or viewer.window()
    face_id = region_data.get("face_id") or region_data.get("id") or 0
    if not face_id and viewer.current_media_id is not None and person_id is not None:
        if hasattr(mw, "catalog_repo"):
            row = mw.catalog_repo.engine.catalog_conn().execute(
                "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
                (int(viewer.current_media_id), int(person_id), int(person_id)),
            ).fetchone()
            if row:
                face_id = int(row["id"])

    is_unconfirmed = bool(region_data.get("is_unconfirmed"))
    person_name = str(region_data.get("person_name") or region_data.get("name") or "").strip()

    # Unknown face case:
    if not person_id and not person_name:
        act_tag = menu.addAction("Tag person...")
        bold = QFont(act_tag.font())
        bold.setBold(True)
        act_tag.setFont(bold)
        act_tag.triggered.connect(
            lambda: viewer.prompt_inline_name_face(face_id, viewer.graphics_view.mapFromGlobal(screen_pos), "")
        )
        act_adjust = menu.addAction("Adjust bounding box")
        act_adjust.triggered.connect(
            lambda: viewer.start_face_adjust_mode(region_data, face_id, person_id)
        )
        menu.addSeparator()
        act_ignore = menu.addAction("Ignore face")
        act_ignore.triggered.connect(
            lambda: viewer._on_face_region_dismiss(face_id)
        )
        act_not_face = menu.addAction("Not a face")
        act_not_face.triggered.connect(
            lambda: viewer._on_face_region_not_a_face(region_data, person_id, face_id)
        )
        _mw_ref = viewer.window()
        if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
            _mw_ref.ribbon._apply_menu_polish(menu)
        if not getattr(viewer, "_suppress_menu_exec", False):
            menu.exec(screen_pos)
        return menu

    # 1. Confirm (if unconfirmed suggestion)
    if is_unconfirmed and face_id and person_id:
        act_confirm = menu.addAction(f"Confirm '{person_name}'")
        bold = QFont(act_confirm.font())
        bold.setBold(True)
        act_confirm.setFont(bold)
        act_confirm.triggered.connect(
            lambda: mw._on_dock_person_confirm_requested(int(person_id), int(face_id))
        )

    # 2. Adjust bounding box
    act_adjust = menu.addAction("Adjust bounding box")
    act_adjust.triggered.connect(
        lambda: viewer.start_face_adjust_mode(region_data, face_id, person_id)
    )

    menu.addSeparator()

    # 3. Tag as someone else...
    act_retag = menu.addAction("Tag as someone else...")
    act_retag.triggered.connect(
        lambda: viewer._on_face_region_tag_as_someone_else(region_data, person_id, face_id, screen_pos)
    )

    # 4. Not this person (Remove tag)
    if person_id:
        act_not_person = menu.addAction("Not this person")
        act_not_person.triggered.connect(
            lambda: viewer._on_face_region_not_this_person(region_data, person_id, face_id)
        )

    # 5. Not a face (Delete region)
    act_not_face = menu.addAction("Not a face")
    act_not_face.triggered.connect(
        lambda: viewer._on_face_region_not_a_face(region_data, person_id, face_id)
    )

    # 6. Set as display picture
    if person_id:
        act_display_pic = menu.addAction("Set as display picture")
        act_display_pic.triggered.connect(
            lambda: viewer._on_face_region_set_display_pic(person_id, face_id)
        )

    if not getattr(viewer, "_suppress_menu_exec", False):
        menu.exec(screen_pos)
    _mw_ref = viewer.window()
    if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
        _mw_ref.ribbon._apply_menu_polish(menu)
    return menu


def start_face_adjust_mode(
    viewer,
    region_data: dict,
    face_id: int | None = None,
    person_id: int | None = None,
) -> bool:
    """Enters interactive bounding box adjustment mode for a face region."""
    if viewer.current_is_video or viewer.current_pil_image is None or viewer.current_media_id is None:
        return False

    if viewer.is_crop_mode:
        viewer.set_crop_mode(False)
    if viewer.is_retouch_mode:
        viewer.set_retouch_mode(False)
    if viewer.is_red_eye_mode:
        viewer.set_red_eye_mode(False)
    if getattr(viewer, "is_markup_mode", False):
        viewer.set_markup_mode(False)
    if viewer.is_face_tag_mode:
        viewer.stop_face_tagging_mode()

    viewer.stop_face_adjust_mode()
    viewer.is_face_adjust_mode = True
    viewer._adjusting_face_info = {
        "region": dict(region_data),
        "face_id": face_id,
        "person_id": person_id,
    }

    # Hide static face overlays while adjusting
    for it in viewer._face_overlay_items:
        it.setVisible(False)

    w, h = viewer.current_pil_image.size
    img_rect = QRectF(0, 0, w, h)
    rx = float(region_data.get("rect_x") or 0.0)
    ry = float(region_data.get("rect_y") or 0.0)
    rw = float(region_data.get("rect_w") or 0.2)
    rh = float(region_data.get("rect_h") or 0.2)
    target_scene_rect = QRectF(rx * w, ry * h, max(24.0, rw * w), max(24.0, rh * h))

    viewer._face_adjust_box_item = _FaceTagTargetBoxItem(
        target_scene_rect,
        img_rect,
        on_changed=viewer._position_adjust_toolbar,
    )
    viewer.scene.addItem(viewer._face_adjust_box_item)

    viewer._adjust_toolbar.show()
    viewer._adjust_toolbar.raise_()
    viewer._position_adjust_toolbar()
    return True


def stop_face_adjust_mode(viewer: Any) -> None:
    """Exits bounding box adjustment mode and restores face overlays."""
    viewer.is_face_adjust_mode = False
    viewer._adjusting_face_info = {}
    if hasattr(viewer, "_adjust_toolbar") and viewer._adjust_toolbar is not None:
        viewer._adjust_toolbar.hide()
    if hasattr(viewer, "_face_adjust_box_item") and viewer._face_adjust_box_item is not None:
        if viewer._face_adjust_box_item.scene() is viewer.scene:
            viewer.scene.removeItem(viewer._face_adjust_box_item)
        viewer._face_adjust_box_item = None
    for it in viewer._face_overlay_items:
        it.setVisible(False)

    # Reset mouse cursor and restore hover for item currently under cursor
    if hasattr(viewer, "graphics_view") and viewer.graphics_view is not None:
        viewer.graphics_view.viewport().unsetCursor()
        viewer.graphics_view.unsetCursor()
        try:
            from PySide6.QtGui import QCursor
            vp_pos = viewer.graphics_view.mapFromGlobal(QCursor.pos())
            if viewer.graphics_view.viewport().rect().contains(vp_pos):
                scene_pos = viewer.graphics_view.mapToScene(vp_pos)
                for it in viewer.scene.items(scene_pos):
                    if isinstance(it, _FaceHoverRegionItem):
                        for rel in it.related_items:
                            rel.setVisible(True)
                        break
        except Exception:
            pass


def save_face_adjust(viewer: Any) -> None:
    """Saves updated bounding box to catalog.db, updates face thumbnail, and re-renders."""
    if not getattr(viewer, "is_face_adjust_mode", False) or viewer._face_adjust_box_item is None:
        return
    if viewer.current_pil_image is None or viewer.current_media_id is None:
        viewer.stop_face_adjust_mode()
        return
    w, h = viewer.current_pil_image.size
    r = viewer._face_adjust_box_item.rect()
    norm_rect = (
        max(0.0, min(1.0, r.x() / w)),
        max(0.0, min(1.0, r.y() / h)),
        max(0.01, min(1.0, r.width() / w)),
        max(0.01, min(1.0, r.height() / h)),
    )
    face_info = getattr(viewer, "_adjusting_face_info", {})
    face_id = face_info.get("face_id") or 0
    person_id = face_info.get("person_id")
    mw = getattr(viewer, "main_window", None) or viewer.window()
    if hasattr(mw, "catalog_repo"):
        if not face_id and person_id:
            row = mw.catalog_repo.engine.catalog_conn().execute(
                "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
                (int(viewer.current_media_id), int(person_id), int(person_id)),
            ).fetchone()
            if row:
                face_id = int(row["id"])
        if face_id > 0:
            thumb_repo = getattr(mw, "thumb_repo", None)
            mw.catalog_repo.update_face_rect(face_id, norm_rect, thumb_repo=thumb_repo)
            mw.lbl_sync_status.setText("✓ Face bounding box updated")
        if hasattr(mw, "invalidate_face_crop_ui"):
            pids = [int(person_id)] if person_id else []
            mw.invalidate_face_crop_ui(media_id=int(viewer.current_media_id), person_ids=pids)
        mw.refresh_navigation_and_autocomplete()
    viewer.stop_face_adjust_mode()
    if hasattr(mw, "catalog_repo"):
        detail = mw.catalog_repo.get_media_detail(int(viewer.current_media_id))
        viewer.render_face_regions(detail.get("people", []))


def _position_adjust_toolbar(viewer: Any) -> None:
    if not getattr(viewer, "is_face_adjust_mode", False):
        return
    if (
        viewer._face_adjust_box_item is None
        or not hasattr(viewer, "_adjust_toolbar")
        or not viewer._adjust_toolbar.isVisible()
    ):
        return
    r = viewer._face_adjust_box_item.rect()
    bottom_center_vp = viewer.graphics_view.mapFromScene(QPointF(r.center().x(), r.bottom()))
    tw = viewer._adjust_toolbar.width()
    th = viewer._adjust_toolbar.height()
    gw = viewer.graphics_view.width()
    gh = viewer.graphics_view.height()

    px = int(bottom_center_vp.x() - tw / 2)
    px = max(8, min(gw - tw - 8, px))
    py = int(bottom_center_vp.y() + 8)
    if py + th > gh - 8:
        top_center_vp = viewer.graphics_view.mapFromScene(QPointF(r.center().x(), r.top()))
        py = max(8, int(top_center_vp.y() - th - 8))
    viewer._adjust_toolbar.move(px, py)

# Consolidated remaining face overlay & retagging handlers

def temporarily_show_face_overlays(self, duration_ms: int = 6000) -> None:
    """Reveals all face boxes and badges temporarily (e.g. after rescan or tag someone mode)."""
    if self.is_in_edit_mode():
        return
    for item in getattr(self, "_face_overlay_items", []):
        if not isinstance(item, _FaceHoverRegionItem):
            item.setVisible(True)
    if not hasattr(self, "_temp_faces_timer"):
        self._temp_faces_timer = QTimer(self)
        self._temp_faces_timer.setSingleShot(True)
        self._temp_faces_timer.timeout.connect(self._hide_temp_face_overlays)
    self._temp_faces_timer.start(duration_ms)


def _hide_temp_face_overlays(self) -> None:
    if self.is_in_edit_mode():
        return
    if getattr(self, "is_face_tag_mode", False) or getattr(self, "is_face_adjust_mode", False):
        return
    popup = getattr(self, "_inline_name_popup", None)
    if popup is not None and popup.isVisible():
        return
    for item in getattr(self, "_face_overlay_items", []):
        if not isinstance(item, _FaceHoverRegionItem):
            fid = item.data(1)
            pid = item.data(0)
            is_highlighted = (
                (pid is not None and getattr(self, "_highlighted_person_id", None) == pid)
                or (fid is not None and getattr(self, "_highlighted_region_id", None) == fid)
            )
            if not is_highlighted:
                item.setVisible(False)


def tag_selected_crop_as_face(self, person_name: str | None = None) -> bool:
    """
    Converts the current face target box (or drawn crop rectangle) on a static image
    into normalized [0..1] MP:RegionInfo coordinates and emits face_region_tagged.
    """
    if self.current_is_video or self.current_pil_image is None or self.current_media_id is None:
        return False

    rect: QRectF | None = None
    if self._face_target_item is not None:
        rect = self._face_target_item.rect()
    else:
        rect = self.scene.get_crop_rect()

    if rect is None or rect.width() < 4 or rect.height() < 4:
        return False

    w, h = self.current_pil_image.size
    if w <= 0 or h <= 0:
        return False

    if person_name is None:
        name, ok = QInputDialog.getText(self, "Tag a Person", "Enter person's name:")
        if not ok or not name.strip():
            return False
        person_name = name.strip()

    rx = max(0.0, min(1.0, rect.left() / w))
    ry = max(0.0, min(1.0, rect.top() / h))
    rw = max(0.0, min(1.0 - rx, rect.width() / w))
    rh = max(0.0, min(1.0 - ry, rect.height() / h))

    replace_pid = self._face_tag_replace_person_id
    self.stop_face_tagging_mode()
    self.scene.clear_crop_rect()

    if replace_pid is not None:
        mw = getattr(self, "main_window", None) or self.window()
        repo = getattr(mw, "repo", None)
        if repo is not None and hasattr(repo, "remove_person_from_media"):
            try:
                repo.remove_person_from_media(int(self.current_media_id), int(replace_pid))
            except Exception:
                pass

    self.face_region_tagged.emit(int(self.current_media_id), person_name, rx, ry, rw, rh)
    return True


def _on_face_region_dismiss(self, face_id: int) -> None:
    mw = getattr(self, "main_window", None) or self.window()
    if hasattr(mw, "_on_dismiss_face_requested"):
        mw._on_dismiss_face_requested(face_id)
    elif hasattr(mw, "catalog_repo") and self.current_media_id is not None:
        mw.catalog_repo.dismiss_face_region(face_id)
        detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
        self.render_face_regions(detail.get("face_regions") or detail.get("people", []))
    if hasattr(mw, "invalidate_face_crop_ui") and self.current_media_id is not None:
        mw.invalidate_face_crop_ui(media_id=int(self.current_media_id))


def _on_face_region_tag_as_someone_else(
    self,
    region_data: dict,
    person_id: int | None,
    face_id: int | None = None,
    screen_pos: QPoint | None = None,
) -> None:
    mw = getattr(self, "main_window", None) or self.window()
    if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
        return
    fid = int(face_id or region_data.get("face_id") or region_data.get("region_id") or 0)
    if not fid and person_id is not None:
        row = mw.catalog_repo.engine.catalog_conn().execute(
            "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
            (int(self.current_media_id), int(person_id), int(person_id)),
        ).fetchone()
        if row:
            fid = int(row["id"])

    people_rows = mw.catalog_repo.get_people_list()
    tagged_rows = mw.catalog_repo.engine.catalog_conn().execute(
        "SELECT DISTINCT person_id FROM media_people WHERE media_id = ? AND state = 1 AND person_id IS NOT NULL;",
        (int(self.current_media_id),),
    ).fetchall()
    already_tagged = {int(r["person_id"]) for r in tagged_rows if int(r["person_id"]) != int(person_id or 0)}
    new_name, new_pid = TagSomeoneDialog.prompt(
        people_rows, self, pos=screen_pos, title="Tag someone", already_tagged_ids=already_tagged
    )
    if not new_name or not new_name.strip():
        return
    new_name_clean = new_name.strip()
    if new_pid is None or new_pid < 0:
        new_pid = mw.catalog_repo.upsert_person(new_name_clean)
    rx = float(region_data.get("rect_x") or 0.0)
    ry = float(region_data.get("rect_y") or 0.0)
    rw = float(region_data.get("rect_w") or 0.0)
    rh = float(region_data.get("rect_h") or 0.0)
    rect = (rx, ry, rw, rh) if rw > 0 and rh > 0 else None
    if fid > 0:
        mw.catalog_repo.assign_person_to_face(fid, new_pid)
    else:
        if person_id:
            mw.catalog_repo.remove_person_tag(int(self.current_media_id), int(person_id))
        mw.catalog_repo.assign_person(int(self.current_media_id), new_name_clean, rect)
    if hasattr(mw, "invalidate_face_crop_ui"):
        affected_pids = [int(p) for p in (person_id, new_pid) if p is not None and int(p) > 0]
        mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=affected_pids)
    mw.refresh_navigation_and_autocomplete()
    detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
    self.render_face_regions(detail.get("people", []))
    summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
    mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
    mw.lbl_sync_status.setText(f"✓ Retagged face to '{new_name_clean}'")
    for it in getattr(self, "_face_overlay_items", []):
        if it.data(1) == fid:
            it.setVisible(True)


def _on_face_region_not_this_person(self, region_data: dict, person_id: int, face_id: int) -> None:
    mw = getattr(self, "main_window", None) or self.window()
    if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
        return
    fid = int(face_id or region_data.get("face_id") or region_data.get("region_id") or 0)
    if not fid and person_id is not None:
        row = mw.catalog_repo.engine.catalog_conn().execute(
            "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
            (int(self.current_media_id), int(person_id), int(person_id)),
        ).fetchone()
        if row:
            fid = int(row["id"])
    if fid > 0:
        mw.catalog_repo.unassign_face_person(fid, person_id)
    else:
        mw.catalog_repo.remove_person_tag(int(self.current_media_id), person_id)
    if hasattr(mw, "invalidate_face_crop_ui"):
        pids = [int(person_id)] if person_id else []
        mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=pids)
    mw.refresh_navigation_and_autocomplete()
    detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
    self.render_face_regions(detail.get("people", []))
    summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
    mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
    mw.lbl_sync_status.setText("✓ Removed person from face (box kept as 'Who is this?')")
    # Ensure the unassigned face box and 'Who is this?' badge stay visible:
    for it in getattr(self, "_face_overlay_items", []):
        if it.data(1) == fid:
            it.setVisible(True)


def _on_face_region_not_a_face(self, region_data: dict, person_id: int | None, face_id: int) -> None:
    mw = getattr(self, "main_window", None) or self.window()
    if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
        return
    if face_id > 0:
        mw.catalog_repo.mark_not_a_face(face_id)
        if person_id:
            with mw.catalog_repo.engine.write_lock:
                conn = mw.catalog_repo.engine.catalog_conn()
                conn.execute(
                    """
                    UPDATE people
                    SET confirmed_count = (
                        SELECT COUNT(*) FROM media_people WHERE person_id = people.id AND state = 1
                    )
                    WHERE id = ?;
                    """,
                    (person_id,),
                )
                conn.commit()
    if hasattr(mw, "invalidate_face_crop_ui"):
        pids = [int(person_id)] if person_id else []
        mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=pids)
    mw.refresh_navigation_and_autocomplete()
    detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
    self.render_face_regions(detail.get("people", []))
    summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
    mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
    mw.lbl_sync_status.setText("✓ Marked region as 'Not a face'")


def _on_face_region_set_display_pic(self, person_id: int, face_id: int) -> None:
    mw = getattr(self, "main_window", None) or self.window()
    if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
        return
    mw._on_face_crop_set_display_pic(int(self.current_media_id), int(person_id), face_id=face_id)
