"""
Immich / Google Photos-Inspired People Directory View for PhotoGallery64.
Displays a rich, dense visual directory grid of all people in the catalog:
- Section 1: Named People (circular avatars, photo count, subtle '+N' suggestion badge)
- Section 2: People to Name with inline clickable 'Add a name' field & autocomplete suggestions
- Real-time search/filter bar, crisp solid context menus (Rename, Merge, Review suggestions, Cover face).
- Guaranteed pixel-perfect vertical column alignment between sections.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRunnable, QSettings, QSize, Qt, QThread, QThreadPool, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.ui.people_grid_canvas import PersonGridRecord, VirtualizedPeopleGridCanvas
from src.ui.person_header_bar import _AutoPopupLineEdit, make_circular_avatar
from src.ui.icon_provider import make_wlpg_icon

logger = logging.getLogger(__name__)


class MergePeopleDialog(QDialog):
    """
    Dialog allowing user to merge one person contact into another or rename.
    Supports typing with instant autocomplete suggestions and a visual candidate picker.
    """

    def __init__(
        self,
        source_person_name: str,
        candidates: list[dict[str, Any]],
        source_person_id: int | None = None,
        source_photo_count: int = 0,
        source_thumb_blob: bytes | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.source_person_name = source_person_name
        self.source_person_id = source_person_id
        self.source_photo_count = source_photo_count
        self.source_thumb_blob = source_thumb_blob
        self.candidates = candidates

        self.setWindowTitle(f"Merge '{source_person_name}'")
        self.setFixedSize(460, 480)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #FFFFFF;
                border-radius: 8px;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        # 1. Header with Source Info
        h_src = QHBoxLayout()
        h_src.setSpacing(12)

        lbl_src_av = QLabel(self)
        lbl_src_av.setFixedSize(48, 48)
        lbl_src_av.setPixmap(make_circular_avatar(source_thumb_blob, source_person_name, size=48))
        h_src.addWidget(lbl_src_av)

        v_src_txt = QVBoxLayout()
        v_src_txt.setSpacing(2)
        lbl_title = QLabel(f"Merge <b>{source_person_name}</b> into:", self)
        lbl_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #0F172A;")
        v_src_txt.addWidget(lbl_title)

        cnt_str = f"{source_photo_count} photo{'s' if source_photo_count != 1 else ''}"
        lbl_sub = QLabel(f"All photos ({cnt_str}) and face tags will be consolidated.", self)
        lbl_sub.setFont(QFont("Segoe UI", 9))
        lbl_sub.setStyleSheet("color: #64748B;")
        v_src_txt.addWidget(lbl_sub)
        h_src.addLayout(v_src_txt, 1)

        layout.addLayout(h_src)

        # 2. Searchable Name Input (single unified list below)
        lbl_prompt = QLabel("Type to filter contacts or enter a new name:", self)
        lbl_prompt.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl_prompt.setStyleSheet("color: #334155; margin-top: 4px;")
        layout.addWidget(lbl_prompt)

        self.txt_target = QLineEdit(self)
        self.txt_target.setPlaceholderText("Search contacts or type name...")
        self.txt_target.setFont(QFont("Segoe UI", 10))
        self.txt_target.setFixedHeight(34)
        self.txt_target.setStyleSheet(
            """
            QLineEdit {
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 8px;
                background-color: #F8FAFC;
                color: #0F172A;
            }
            QLineEdit:focus {
                border-color: #2563EB;
                background-color: #FFFFFF;
            }
            """
        )
        self.txt_target.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.txt_target)

        # 3. Candidate Unified Contact List with Avatars & Photo Counts
        self.list_candidates = QListWidget(self)
        self.list_candidates.setIconSize(QSize(28, 28))
        self.list_candidates.setStyleSheet(
            """
            QListWidget {
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                background-color: #FFFFFF;
                color: #0F172A;
            }
            QListWidget::item {
                padding: 5px 8px;
                border-bottom: 1px solid #F1F5F9;
                border-radius: 4px;
            }
            QListWidget::item:hover {
                background-color: #F1F5F9;
            }
            QListWidget::item:selected {
                background-color: #EFF6FF;
                color: #1D4ED8;
                border: 1px solid #BFDBFE;
                font-weight: bold;
            }
            """
        )
        self._populate_candidate_list(self.candidates)
        self.list_candidates.itemClicked.connect(self._on_list_item_clicked)
        layout.addWidget(self.list_candidates, 1)

        # 4. Status / Live Preview Label
        self.lbl_preview = QLabel(self)
        self.lbl_preview.setFont(QFont("Segoe UI", 9))
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setStyleSheet("color: #475569; padding: 2px;")
        layout.addWidget(self.lbl_preview)

        # 5. Buttons
        h_btn = QHBoxLayout()
        h_btn.setSpacing(8)
        h_btn.addStretch(1)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setFixedSize(80, 32)
        self.btn_cancel.setStyleSheet(
            """
            QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                color: #334155;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
            }
            """
        )
        self.btn_cancel.clicked.connect(self.reject)
        h_btn.addWidget(self.btn_cancel)

        self.btn_action = QPushButton("Merge", self)
        self.btn_action.setFixedSize(110, 32)
        self.btn_action.setStyleSheet(
            """
            QPushButton {
                background-color: #2563EB;
                border: none;
                border-radius: 6px;
                color: #FFFFFF;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
            QPushButton:disabled {
                background-color: #94A3B8;
                color: #E2E8F0;
            }
            """
        )
        self.btn_action.setEnabled(False)
        self.btn_action.clicked.connect(self.accept)
        h_btn.addWidget(self.btn_action)

        layout.addLayout(h_btn)

        # Initial state update
        self._update_preview()

    def _populate_candidate_list(self, items: list[dict[str, Any]]) -> None:
        self.list_candidates.clear()
        for c in items:
            cnt = c.get("photo_count", c.get("confirmed_count", 0))
            name = c.get("name", "")
            icon = QIcon(make_circular_avatar(c.get("thumbnail_blob"), name, size=28))
            item = QListWidgetItem(icon, f"  {name}   ({cnt} photo{'s' if cnt != 1 else ''})")
            item.setSizeHint(QSize(400, 38))
            item.setData(Qt.ItemDataRole.UserRole, c)
            self.list_candidates.addItem(item)

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        c = item.data(Qt.ItemDataRole.UserRole)
        if c:
            self.txt_target.blockSignals(True)
            self.txt_target.setText(c["name"])
            self.txt_target.blockSignals(False)
            self._update_preview()

    def _on_text_changed(self, text: str) -> None:
        query = text.strip().lower()
        matched_item = None
        for i in range(self.list_candidates.count()):
            itm = self.list_candidates.item(i)
            c = itm.data(Qt.ItemDataRole.UserRole)
            matches = not query or (c and query in c["name"].lower())
            itm.setHidden(not matches)
            if c and c["name"].lower() == query:
                matched_item = itm

        if matched_item:
            self.list_candidates.setCurrentItem(matched_item)
        else:
            self.list_candidates.clearSelection()

        self._update_preview()

    def _update_preview(self) -> None:
        txt = self.txt_target.text().strip()
        if not txt:
            self.lbl_preview.setText("Select a contact to merge into.")
            self.btn_action.setEnabled(False)
            self.btn_action.setText("Merge")
            return

        if txt.lower() == self.source_person_name.lower():
            self.lbl_preview.setText("<span style='color: #DC2626;'>Cannot merge a person into themselves.</span>")
            self.btn_action.setEnabled(False)
            return

        matched = next((c for c in self.candidates if c["name"].lower() == txt.lower()), None)
        if matched:
            cnt = matched.get("photo_count", matched.get("confirmed_count", 0))
            self.lbl_preview.setText(
                f"Consolidating <b>{self.source_person_name}</b> into <b>{matched['name']}</b> ({cnt} photos)."
            )
            self.btn_action.setText("Merge")
            self.btn_action.setEnabled(True)
        else:
            self.lbl_preview.setText(
                f"<b>'{txt}'</b> is a new name. This will rename <b>{self.source_person_name}</b>."
            )
            self.btn_action.setText("Rename")
            self.btn_action.setEnabled(True)

    def target_person_id(self) -> int | None:
        txt = self.txt_target.text().strip()
        matched = next((c for c in self.candidates if c["name"].lower() == txt.lower()), None)
        return matched["id"] if matched else None

    def target_person_name(self) -> str:
        return self.txt_target.text().strip()

    def is_rename(self) -> bool:
        return self.target_person_id() is None


_MergePeopleDialog = MergePeopleDialog  # Backward compatibility alias


class _MergeConfirmDialog(QDialog):
    """
    Visual comparison confirmation modal for merging people (Immich / Google Photos inspired).
    Shows the two face circular avatars side-by-side:
    'Are these the same person?'
    'These photos will be merged together into [Name]'
    [ No ]  [ Yes, Merge ]
    """

    def __init__(
        self,
        new_face_blob: bytes | None,
        existing_person_name: str,
        existing_thumb_blob: bytes | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Merge People")
        self.setFixedSize(380, 240)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #FFFFFF;
                border-radius: 12px;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 1. Avatars Row
        h_avatars = QHBoxLayout()
        h_avatars.setSpacing(16)
        h_avatars.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lbl_av1 = QLabel(self)
        lbl_av1.setFixedSize(72, 72)
        lbl_av1.setPixmap(make_circular_avatar(new_face_blob, "?", size=72))
        h_avatars.addWidget(lbl_av1)

        lbl_arrow = QLabel("➔", self)
        lbl_arrow.setStyleSheet("font-size: 16px; color: #94A3B8; font-weight: bold;")
        h_avatars.addWidget(lbl_arrow)

        lbl_av2 = QLabel(self)
        lbl_av2.setFixedSize(72, 72)
        lbl_av2.setPixmap(make_circular_avatar(existing_thumb_blob, existing_person_name, size=72))
        h_avatars.addWidget(lbl_av2)

        layout.addLayout(h_avatars)

        # 2. Text
        lbl_title = QLabel("Are these the same person?", self)
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_title.setStyleSheet("color: #0F172A;")
        layout.addWidget(lbl_title)

        lbl_desc = QLabel(f"These photos will be merged into <b>{existing_person_name}</b>.", self)
        lbl_desc.setFont(QFont("Segoe UI", 9))
        lbl_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_desc.setStyleSheet("color: #64748B;")
        lbl_desc.setWordWrap(True)
        layout.addWidget(lbl_desc)

        layout.addSpacing(4)

        # 3. Buttons (No / Yes, Merge)
        h_btn = QHBoxLayout()
        h_btn.setSpacing(10)
        h_btn.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_no = QPushButton("No", self)
        btn_no.setFixedSize(85, 32)
        btn_no.setStyleSheet(
            """
            QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 16px;
                color: #334155;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
            }
            """
        )
        btn_no.clicked.connect(self.reject)
        h_btn.addWidget(btn_no)

        btn_yes = QPushButton("Yes, Merge", self)
        btn_yes.setFixedSize(95, 32)
        btn_yes.setStyleSheet(
            """
            QPushButton {
                background-color: #2563EB;
                border: none;
                border-radius: 16px;
                color: #FFFFFF;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
            """
        )
        btn_yes.clicked.connect(self.accept)
        h_btn.addWidget(btn_yes)

        layout.addLayout(h_btn)


class _AvatarDecodeSignals(QObject):
    decoded = Signal(int, int, QImage)  # (gen_id, person_id, circular_qimage)


class _AvatarDecodeWorker(QRunnable):
    """Decodes and circular-crops a person's thumbnail blob off the GUI thread."""

    def __init__(
        self,
        gen_id: int,
        person_id: int,
        blob: bytes,
        size: int,
        signals: _AvatarDecodeSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen_id = gen_id
        self._person_id = person_id
        self._blob = blob
        self._size = size
        self._signals = signals

    def run(self) -> None:
        img = QImage()
        if self._blob:
            img.loadFromData(self._blob)
        if img.isNull():
            try:
                self._signals.decoded.emit(self._gen_id, self._person_id, QImage())
            except RuntimeError:
                pass
            return
        size = self._size
        scaled = img.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        result = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        result.fill(Qt.GlobalColor.transparent)
        p = QPainter(result)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addEllipse(0, 0, size, size)
        p.setClipPath(path)
        sx = (scaled.width() - size) // 2
        sy = (scaled.height() - size) // 2
        p.drawImage(0, 0, scaled, sx, sy, size, size)
        p.setClipping(False)
        p.setPen(QPen(QColor(0, 0, 0, 40), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(0, 0, size - 1, size - 1)
        p.end()
        try:
            self._signals.decoded.emit(self._gen_id, self._person_id, result)
        except RuntimeError:
            pass


class _UnnamedPersonCard(QFrame):
    """
    Immich-style avatar card for unnamed people with an inline 'Add a name' field.
    Provides autocomplete suggestions matching existing people.
    Left click on the avatar / card navigates to view the person's photos.
    """

    clicked = Signal(list, object)       # (face_ids, thumb_blob)
    named = Signal(str, list)            # (name, face_ids)
    ignore_requested = Signal(list)      # face_ids

    CARD_WIDTH = 162
    CARD_HEIGHT = 198

    def __init__(
        self,
        cluster_name: str,
        face_ids: list[int],
        face_count: int,
        thumb_blob: bytes | None,
        existing_names: list[str] | None = None,
        parent: QWidget | None = None,
        *,
        is_dark: bool = False,
        avatar_size: int = 120,
        existing_people_counts: list[tuple[str, int]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.cluster_name = cluster_name
        self.face_ids = face_ids
        self.face_count = face_count
        self.thumb_blob = thumb_blob
        self._existing_names: list[str] = list(existing_names) if existing_names else []
        self._existing_people_counts: list[tuple[str, int]] = (
            list(existing_people_counts)
            if existing_people_counts
            else [(n, 0) for n in self._existing_names]
        )
        self._completer_installed: bool = False
        self._avatar_size: int = max(72, min(180, int(avatar_size)))

        card_w = self._avatar_size + 42
        card_h = self._avatar_size + 78
        self.setFixedSize(card_w, card_h)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("UnnamedPersonCard")
        hover_bg = "#242A36" if is_dark else "#F1F5F9"
        self.setStyleSheet(
            f"""
            #UnnamedPersonCard {{
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 12px;
            }}
            #UnnamedPersonCard:hover {{
                background-color: {hover_bg};
            }}
            """
        )

        v_layout = QVBoxLayout(self)
        v_layout.setContentsMargins(6, 8, 6, 8)
        v_layout.setSpacing(4)
        v_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 1. Avatar (circular face photo decoded at 180x180 and scaled smoothly)
        self.lbl_avatar = QLabel(self)
        self.lbl_avatar.setFixedSize(self._avatar_size, self._avatar_size)
        self.lbl_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._base_avatar_pixmap = make_circular_avatar(thumb_blob, "?", size=180)
        self.lbl_avatar.setPixmap(
            self._base_avatar_pixmap.scaled(
                self._avatar_size,
                self._avatar_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        v_layout.addWidget(self.lbl_avatar, 0, Qt.AlignmentFlag.AlignCenter)

        # 2. Inline "Add a name" input (Immich pill style with lazy autocomplete on focus)
        self.txt_name = _AutoPopupLineEdit(self)
        self.txt_name.setPlaceholderText("Add a name")
        self.txt_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_name.setFont(QFont("Segoe UI", 9))
        self.txt_name.setFixedWidth(max(90, card_w - 16))
        if is_dark:
            self.txt_name.setStyleSheet(
                """
                QLineEdit {
                    border: 1px solid #333A45;
                    border-radius: 11px;
                    padding: 2px 6px;
                    background-color: #14171B;
                    color: #E2E8F0;
                }
                QLineEdit:hover {
                    border-color: #475569;
                }
                QLineEdit:focus {
                    border-color: #3B82F6;
                    background-color: #1B1E24;
                    font-weight: bold;
                }
                """
            )
        else:
            self.txt_name.setStyleSheet(
                """
                QLineEdit {
                    border: 1px solid #E2E8F0;
                    border-radius: 11px;
                    padding: 2px 6px;
                    background-color: #FFFFFF;
                    color: #0F172A;
                }
                QLineEdit:hover {
                    border-color: #94A3B8;
                }
                QLineEdit:focus {
                    border-color: #2563EB;
                    background-color: #FFFFFF;
                    font-weight: bold;
                }
                """
            )

        if self._existing_people_counts or self._existing_names:
            self.txt_name.installEventFilter(self)

        self.txt_name.returnPressed.connect(self._on_name_entered)
        v_layout.addWidget(self.txt_name)

        # 3. Photo count label
        cnt_str = f"{face_count} photo{'s' if face_count != 1 else ''}"
        self.lbl_count = QLabel(cnt_str, self)
        self.lbl_count.setFont(QFont("Segoe UI", 8))
        self.lbl_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_count.setStyleSheet("color: #94A3B8;")
        v_layout.addWidget(self.lbl_count)

    def set_card_size(self, avatar_size: int) -> None:
        sz = max(72, min(180, int(avatar_size)))
        if sz == self._avatar_size:
            return
        self._avatar_size = sz
        card_w = sz + 42
        card_h = sz + 78
        self.setFixedSize(card_w, card_h)
        self.lbl_avatar.setFixedSize(sz, sz)
        self.lbl_avatar.setPixmap(
            self._base_avatar_pixmap.scaled(
                sz,
                sz,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.txt_name.setFixedWidth(max(90, card_w - 16))

    def _ensure_completer(self) -> None:
        if self._completer_installed or not (self._existing_people_counts or self._existing_names):
            return
        self._completer_installed = True
        from src.ui.people_autocomplete import RankedPeopleCompleter

        completer = RankedPeopleCompleter(self)
        completer.set_people_with_counts(self._existing_people_counts)
        completer.attach_to_line_edit(self.txt_name)
        completer.activated.connect(self._on_completer_activated)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.txt_name and event.type() in (
            QEvent.Type.FocusIn,
            QEvent.Type.MouseButtonPress,
        ):
            self._ensure_completer()
        return super().eventFilter(obj, event)

    def _on_completer_activated(self, text: str) -> None:
        self.txt_name.setText(text)
        self._on_name_entered()

    def _on_name_entered(self) -> None:
        name = self.txt_name.text().strip()
        if name:
            self.named.emit(name, self.face_ids)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if not self.txt_name.underMouse():
                self.clicked.emit(self.face_ids, self.thumb_blob)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px;
                color: #0F172A;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
            }
            QMenu::item {
                padding: 6px 20px 6px 12px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #F1F5F9;
                color: #0F172A;
            }
            QMenu::separator {
                height: 1px;
                background-color: #E2E8F0;
                margin: 4px 6px;
            }
            """
        )
        act_view = menu.addAction("View photos")
        act_name = menu.addAction("Add name...")
        menu.addSeparator()
        act_ignore = menu.addAction("Hide this person (don't show again)")

        chosen = menu.exec(event.globalPos())
        if chosen == act_view:
            self.clicked.emit(self.face_ids, self.thumb_blob)
        elif chosen == act_name:
            self.txt_name.setFocus()
            self.txt_name.selectAll()
        elif chosen == act_ignore:
            self.ignore_requested.emit(self.face_ids)


_UnnamedClusterCard = _UnnamedPersonCard  # Backward compatibility alias


class _UnnamedClusterSignals(QObject):
    clusters_ready = Signal(int, list)
    finished = Signal(int)


class _UnnamedClusterWorker(QRunnable):
    """Background worker that computes unnamed face clusters and representative crops off the GUI thread."""

    def __init__(
        self,
        repo: CatalogRepository,
        gen_id: int,
        signals: _UnnamedClusterSignals,
        thumb_repo: ThumbnailRepository | None = None,
        min_confidence: float = 0.52,
        cancel_flag: Any = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.repo = repo
        self.gen_id = gen_id
        self.signals = signals
        self.thumb_repo = thumb_repo
        self.min_confidence = float(min_confidence)
        self.cancel_flag = cancel_flag

    def run(self) -> None:
        try:
            if self.cancel_flag is not None and getattr(self.cancel_flag, "is_set", False):
                return
            clusters = self.repo.get_unnamed_face_clusters(
                min_confidence=self.min_confidence,
                cancel_flag=self.cancel_flag,
            )
            if self.cancel_flag is not None and getattr(self.cancel_flag, "is_set", False):
                return
            if clusters and self.thumb_repo is not None:
                rep_fids = [
                    int(c["representative_face_id"])
                    for c in clusters
                    if c.get("representative_face_id")
                ]
                thumbs = self.thumb_repo.get_face_thumbnails_batch(rep_fids) if rep_fids else {}
                for c in clusters:
                    rep_fid = c.get("representative_face_id")
                    c["thumb_blob"] = thumbs.get(int(rep_fid)) if rep_fid else None
            self.signals.clusters_ready.emit(self.gen_id, clusters)
        except Exception:
            pass
        finally:
            import threading
            if threading.current_thread() is not threading.main_thread():
                self.repo.engine.close_thread_connections()
            try:
                self.signals.finished.emit(self.gen_id)
            except RuntimeError:
                pass


class PeopleDirectoryView(QWidget):
    """
    Main People Directory visual directory view (Immich / Google Photos inspired).
    Displays Section 1 (Named People) and Section 2 (People to Name).
    """

    MIN_CARD_SIZE = 72
    MAX_CARD_SIZE = 180
    DEFAULT_CARD_SIZE = 120

    person_selected = Signal(int)              # Navigates to person's photo timeline
    person_suggestions_requested = Signal(int) # Opens BatchPeopleView filtered to person_id
    unnamed_selected = Signal(list, object)    # (face_ids, thumb_blob)
    review_suggestions_requested = Signal()     # Opens BatchPeopleView
    card_size_changed = Signal(int)
    data_loaded = Signal()
    directory_updated = Signal()
    face_models_downloaded = Signal()

    def __init__(
        self,
        engine: DualDatabaseEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repo = CatalogRepository(engine)
        self.thumb_repo = ThumbnailRepository(engine)
        self._all_named_people: list[dict[str, Any]] = []
        self._all_unnamed_clusters: list[dict[str, Any]] = []
        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        self._sort_mode: str = str(
            settings.value("people/directory_sort", "count_desc")
            or "count_desc"
        )
        try:
            raw_sz = int(settings.value("ui/people_card_size", self.DEFAULT_CARD_SIZE))
        except Exception:
            raw_sz = self.DEFAULT_CARD_SIZE
        self._card_size: int = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, raw_sz))
        self._cluster_gen_id: int = 0
        self._named_cache_ts: float = 0.0
        self._unnamed_cache_ts: float = 0.0
        self._directory_dirty: bool = True
        self._has_loaded_once: bool = False
        self._loading_named: bool = False
        self._face_notice_dismissed: bool = False
        self._face_dl_thread: QThread | None = None
        self._cluster_pool = QThreadPool(self)
        self._cluster_pool.setMaxThreadCount(1)
        self._cluster_cancel: Any = None
        self._inflight_cluster_workers: dict[int, _UnnamedClusterWorker] = {}
        self._cluster_signals = _UnnamedClusterSignals(self)
        self._cluster_signals.clusters_ready.connect(self._on_unnamed_clusters_ready)
        self._cluster_signals.finished.connect(self._on_cluster_worker_finished)

        self._avatar_cache: dict[int, QPixmap] = {}
        self._avatar_decoding: set[int] = set()
        self._avatar_gen: int = 0
        self._avatar_pool = QThreadPool(self)
        self._avatar_pool.setMaxThreadCount(2)
        self._avatar_signals = _AvatarDecodeSignals(self)
        self._avatar_signals.decoded.connect(self._on_avatar_decoded)

        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("PeopleDirectoryView")
        self.setStyleSheet("#PeopleDirectoryView { background-color: #FFFFFF; }")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ---------------------------------------------------------------------
        # 1. Header Toolbar
        # ---------------------------------------------------------------------
        self.header_bar = QFrame(self)
        header_bar = self.header_bar
        header_bar.setObjectName("PeopleHeaderBar")
        header_bar.setFixedHeight(56)
        h_layout = QHBoxLayout(header_bar)
        h_layout.setContentsMargins(20, 8, 20, 8)
        h_layout.setSpacing(14)

        # Title & Count
        self.lbl_title = QLabel("People", header_bar)
        self.lbl_title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        h_layout.addWidget(self.lbl_title)

        self.lbl_total_count = QLabel("(0)", header_bar)
        self.lbl_total_count.setFont(QFont("Segoe UI", 12))
        h_layout.addWidget(self.lbl_total_count)

        h_layout.addSpacing(16)

        # Search Bar
        self.txt_search = QLineEdit(header_bar)
        self.txt_search.setPlaceholderText("🔍 Search people...")
        self.txt_search.setFixedWidth(240)
        self.txt_search.textChanged.connect(self._filter_cards)
        h_layout.addWidget(self.txt_search)

        self.lbl_sort = QLabel("Sort:", header_bar)
        self.lbl_sort.setObjectName("PeopleMuted")
        h_layout.addWidget(self.lbl_sort)

        self.cmb_sort = QComboBox(header_bar)
        self.cmb_sort.setObjectName("cmbPeopleSort")
        self.cmb_sort.setMinimumWidth(145)
        for label, key in (
            ("Most photos", "count_desc"),
            ("Fewest photos", "count_asc"),
            ("Name (A-Z)", "name_asc"),
            ("Name (Z-A)", "name_desc"),
            ("Most suggestions", "suggestions_desc"),
        ):
            self.cmb_sort.addItem(label, key)
        sort_idx = self.cmb_sort.findData(self._sort_mode)
        if sort_idx >= 0:
            self.cmb_sort.setCurrentIndex(sort_idx)
        else:
            self._sort_mode = "count_desc"
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        h_layout.addWidget(self.cmb_sort)

        h_layout.addStretch(1)

        # Batch Review Suggestions Button
        self.btn_review_suggestions = QPushButton("Review Face Suggestions", header_bar)
        self.btn_review_suggestions.setObjectName("btnReviewSuggestions")
        self.btn_review_suggestions.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_review_suggestions.setIcon(make_wlpg_icon("batch_people", 16))
        self.btn_review_suggestions.setIconSize(QSize(16, 16))
        self.btn_review_suggestions.setStyleSheet(
            """
            QPushButton#btnReviewSuggestions {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2E79BA, stop:1 #1E5C94);
                border: 1px solid #184E80;
                border-radius: 4px;
                color: #FFFFFF;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 600;
                padding: 5px 14px;
            }
            QPushButton#btnReviewSuggestions:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3D8CCD, stop:1 #256BA6);
                border-color: #1F5F9E;
            }
            QPushButton#btnReviewSuggestions:pressed {
                background: #184E80;
            }
            """
        )
        self.btn_review_suggestions.clicked.connect(self.review_suggestions_requested.emit)
        h_layout.addWidget(self.btn_review_suggestions)

        # Refresh Button
        self.btn_refresh = QPushButton("Refresh", header_bar)
        self.btn_refresh.setObjectName("btnRefreshDirectory")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setIcon(make_wlpg_icon("refresh", 14))
        self.btn_refresh.setIconSize(QSize(14, 14))
        self.btn_refresh.setStyleSheet(
            """
            QPushButton#btnRefreshDirectory {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                color: #334155;
                font-family: 'Segoe UI';
                font-size: 9pt;
                padding: 5px 12px;
            }
            QPushButton#btnRefreshDirectory:hover {
                background-color: #F8FAFC;
                border-color: #94A3B8;
                color: #1E293B;
            }
            """
        )
        self.btn_refresh.clicked.connect(lambda: self.refresh_directory(force=True))
        h_layout.addWidget(self.btn_refresh)

        main_layout.addWidget(header_bar)

        # ---------------------------------------------------------------------
        # 1b. Subtle Face Model Missing Notice Banner
        # ---------------------------------------------------------------------
        self.face_model_banner = QFrame(self)
        self.face_model_banner.setObjectName("PeopleFaceModelBanner")
        banner_layout = QHBoxLayout(self.face_model_banner)
        banner_layout.setContentsMargins(20, 7, 20, 7)
        banner_layout.setSpacing(10)

        self.lbl_face_model_notice = QLabel(
            "Face recognition models (~281 MB) are not downloaded yet — "
            "new photos won't be scanned for faces until installed.",
            self.face_model_banner,
        )
        self.lbl_face_model_notice.setFont(QFont("Segoe UI", 9))
        self.lbl_face_model_notice.setWordWrap(True)
        banner_layout.addWidget(self.lbl_face_model_notice, 1)

        self.btn_download_face_models = QPushButton("Download && Scan (~281 MB)", self.face_model_banner)
        self.btn_download_face_models.setObjectName("btnDownloadFaceModels")
        self.btn_download_face_models.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_download_face_models.clicked.connect(self._on_download_face_models_clicked)
        banner_layout.addWidget(self.btn_download_face_models)

        self.btn_dismiss_face_notice = QPushButton("✕", self.face_model_banner)
        self.btn_dismiss_face_notice.setFixedSize(22, 22)
        self.btn_dismiss_face_notice.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dismiss_face_notice.setToolTip("Dismiss")
        self.btn_dismiss_face_notice.clicked.connect(self._dismiss_face_model_banner)
        banner_layout.addWidget(self.btn_dismiss_face_notice)

        self.face_model_banner.setVisible(False)
        self._apply_face_banner_theme(is_dark=False)
        main_layout.addWidget(self.face_model_banner)

        # ---------------------------------------------------------------------
        # 2. Scrollable Directory Area (with minimalist vertical scrollbar)
        # ---------------------------------------------------------------------
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.viewport().installEventFilter(self)
        from src.ui.theme_tokens import scrollbar_qss
        self.scroll_area.setStyleSheet(
            "QScrollArea { background-color: transparent; border: none; }\n"
            + scrollbar_qss(is_dark=False)
        )

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background-color: transparent;")
        self.content_layout = QVBoxLayout(self.scroll_content)
        self.content_layout.setContentsMargins(20, 16, 20, 20)
        self.content_layout.setSpacing(22)
        self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Section 1: Named People
        self.sec1_container = QWidget(self.scroll_content)
        self.sec1_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        v_sec1 = QVBoxLayout(self.sec1_container)
        v_sec1.setContentsMargins(0, 0, 0, 0)
        v_sec1.setSpacing(10)

        self.lbl_sec1_title = QLabel("Named People", self.sec1_container)
        self.lbl_sec1_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.lbl_sec1_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        v_sec1.addWidget(self.lbl_sec1_title)

        self.named_canvas = VirtualizedPeopleGridCanvas(self.sec1_container)
        self.named_canvas.set_avatar_size(self._card_size)
        self.named_canvas.person_selected.connect(self.person_selected.emit)
        self.named_canvas.person_suggestions_requested.connect(self.person_suggestions_requested.emit)
        self.named_canvas.person_context_menu_requested.connect(self._on_named_context_menu)
        self.named_canvas.person_merge_requested.connect(self._on_drag_merge_person)
        v_sec1.addWidget(self.named_canvas)

        self.sec1_container.hide()
        self.content_layout.addWidget(self.sec1_container, 0, Qt.AlignmentFlag.AlignTop)

        # Section 2: People to Name ("Add a name")
        self.sec2_container = QWidget(self.scroll_content)
        self.sec2_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        v_sec2 = QVBoxLayout(self.sec2_container)
        v_sec2.setContentsMargins(0, 0, 0, 0)
        v_sec2.setSpacing(10)

        self.lbl_sec2_title = QLabel("People to Name", self.sec2_container)
        self.lbl_sec2_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.lbl_sec2_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        v_sec2.addWidget(self.lbl_sec2_title)

        self.unnamed_grid_container = QWidget(self.sec2_container)
        self.unnamed_grid_container.setStyleSheet("background-color: transparent;")
        self.unnamed_grid_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.grid_unnamed = QGridLayout(self.unnamed_grid_container)
        self.grid_unnamed.setContentsMargins(0, 0, 0, 0)
        self.grid_unnamed.setHorizontalSpacing(10)
        self.grid_unnamed.setVerticalSpacing(10)
        self.grid_unnamed.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        v_sec2.addWidget(self.unnamed_grid_container)

        self.sec2_container.hide()
        self.content_layout.addWidget(self.sec2_container, 0, Qt.AlignmentFlag.AlignTop)

        # Loading Placeholder Label (shown while background fetch is in flight)
        self.lbl_loading = QLabel("Loading people...", self.scroll_content)
        self.lbl_loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_loading.hide()
        self.content_layout.addWidget(self.lbl_loading)

        # Empty State Label
        self.lbl_empty = QLabel("No people found in your photo library.\n\nTag faces in photos or enable face detection in Options.", self.scroll_content)
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.hide()
        self.content_layout.addWidget(self.lbl_empty)

        self.content_layout.addStretch(1)
        self.scroll_area.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll_area, 1)
        self.set_dark_mode(False)

    def visible_named_people_count(self) -> int:
        return sum(
            1
            for p in self._all_named_people
            if (int(p.get("photo_count") or 0) > 0 or int(p.get("suggestion_count") or 0) > 0)
        )

    def card_size(self) -> int:
        return int(self._card_size)

    def set_card_size(self, size_px: int) -> None:
        clamped = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px)))
        changed = clamped != self._card_size
        self._card_size = clamped
        QSettings("PhotoGallery64", "PhotoGallery64").setValue("ui/people_card_size", clamped)
        self.named_canvas.set_avatar_size(clamped)
        self._sync_sec1_height()

        cols = self._calc_cols()
        if cols != getattr(self, "_last_rendered_cols", -1):
            self._render_unnamed_grid()
            self._last_rendered_cols = cols
        else:
            card_w = clamped + 42
            card_h = clamped + 78
            for i in range(self.grid_unnamed.count()):
                item = self.grid_unnamed.itemAt(i)
                w = item.widget() if item is not None else None
                if isinstance(w, _UnnamedPersonCard):
                    w.set_card_size(clamped)
            if self.grid_unnamed.count() > 0:
                v_sp = max(0, self.grid_unnamed.verticalSpacing())
                grid_h = self._compute_grid_height(self.grid_unnamed.count(), cols, card_h, v_sp)
                self.unnamed_grid_container.setFixedHeight(grid_h)
                title_h = max(self.lbl_sec2_title.sizeHint().height(), self.lbl_sec2_title.minimumHeight())
                self.sec2_container.setFixedHeight(title_h + 10 + grid_h)
                total_rows = (self.grid_unnamed.count() + cols - 1) // cols
                for r in range(total_rows):
                    self.grid_unnamed.setRowMinimumHeight(r, card_h)
                for c in range(cols):
                    self.grid_unnamed.setColumnMinimumWidth(c, card_w)

        if changed:
            self.card_size_changed.emit(clamped)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if obj is self.scroll_area.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                dy = event.angleDelta().y()
                if dy != 0:
                    step = 12 if dy > 0 else -12
                    self.set_card_size(self._card_size + step)
                event.accept()
                return True
        return super().eventFilter(obj, event)

    # -------------------------------------------------------------------------
    # Directory Data Refresh & Rendering
    # -------------------------------------------------------------------------
    def mark_dirty(self) -> None:
        """Marks the directory stale so the next visit reloads fresh data from the DB."""
        self._directory_dirty = True
        self._named_cache_ts = 0.0
        self._unnamed_cache_ts = 0.0
        self._avatar_gen += 1
        self._avatar_cache.clear()
        self._avatar_decoding.clear()
        self._avatar_pool.clear()

    def invalidate_cache(self) -> None:
        """Backward-compatible alias for mark_dirty()."""
        self.mark_dirty()

    def refresh_directory(self, recluster_unnamed: bool = True, *, force: bool = False) -> None:
        """Fetches named people off the GUI thread (zero UI freeze) and computes unnamed clusters in background."""
        import os
        import time

        self._update_face_model_banner()

        if not force and not self._directory_dirty and self._has_loaded_once:
            if self._loading_named:
                return
            if self._calc_cols() != getattr(self, "_last_rendered_cols", -1):
                self._render_grids()
            return

        now = time.monotonic()
        try:
            min_conf = float(QSettings("PhotoGallery64", "PhotoGallery64").value("face_match_threshold", 0.52))
        except Exception:
            min_conf = 0.52

        unnamed_cache_fresh = (
            not force
            and not self._directory_dirty
            and self._unnamed_cache_ts > 0.0
        )

        # In interactive GUI mode, run the heavy SQL query off the GUI thread so People view opens instantly
        if self.isVisible() and "PYTEST_CURRENT_TEST" not in os.environ:
            self._named_load_gen = int(getattr(self, "_named_load_gen", 0)) + 1
            gen = self._named_load_gen
            self._loading_named = True
            if not self._all_named_people:
                self.lbl_total_count.setText("(loading…)")
                self.sec1_container.setVisible(False)
                self.sec2_container.setVisible(False)
            self._update_empty_state()

            class _NamedLoadSig(QObject):
                done = Signal(int, object)

            class _NamedLoadWorker(QRunnable):
                def __init__(self, repo_obj: Any, conf_val: float, gen_id: int, sig_obj: _NamedLoadSig) -> None:
                    super().__init__()
                    self.setAutoDelete(False)
                    self._repo = repo_obj
                    self._conf = conf_val
                    self._gen = gen_id
                    self._sig = sig_obj

                def run(self) -> None:
                    try:
                        rows = self._repo.get_named_people_directory_data(min_confidence=self._conf)
                    except Exception:
                        rows = []
                    self._sig.done.emit(self._gen, rows)

            if not hasattr(self, "_named_load_workers"):
                self._named_load_workers: set[Any] = set()
            sig = _NamedLoadSig(self)
            worker = _NamedLoadWorker(self.repo, min_conf, gen, sig)
            self._named_load_workers.add(worker)

            def _on_named_loaded(
                done_gen: int,
                rows: Any,
                w: Any = worker,
                s: Any = sig,
                rc: bool = recluster_unnamed,
                ucf: bool = unnamed_cache_fresh,
                mc: float = min_conf,
            ) -> None:
                self._named_load_workers.discard(w)
                try:
                    s.deleteLater()
                except RuntimeError:
                    pass
                if done_gen != getattr(self, "_named_load_gen", 0):
                    return
                self._loading_named = False
                self._directory_dirty = False
                self._has_loaded_once = True
                self._all_named_people = list(rows or [])
                self._named_cache_ts = time.monotonic()
                self._finish_refresh_directory(
                    min_conf=mc,
                    named_cache_fresh=False,
                    recluster_unnamed=rc,
                    unnamed_cache_fresh=ucf,
                )

            sig.done.connect(_on_named_loaded)
            QThreadPool.globalInstance().start(worker)
            return

        self._loading_named = False
        self._directory_dirty = False
        self._has_loaded_once = True
        self._all_named_people = self.repo.get_named_people_directory_data(min_confidence=min_conf)
        self._named_cache_ts = now
        self._finish_refresh_directory(
            min_conf=min_conf,
            named_cache_fresh=False,
            recluster_unnamed=recluster_unnamed,
            unnamed_cache_fresh=unnamed_cache_fresh,
        )

    def _finish_refresh_directory(
        self,
        *,
        min_conf: float,
        named_cache_fresh: bool,
        recluster_unnamed: bool,
        unnamed_cache_fresh: bool,
    ) -> None:
        total_cnt = self.visible_named_people_count()
        self.lbl_total_count.setText(f"({total_cnt:,})")

        # Update Review suggestions button badge & styling
        total_suggestions = sum(p.get("suggestion_count", 0) for p in self._all_named_people)
        if total_suggestions > 0:
            self.btn_review_suggestions.setText(f"Review Suggestions ({total_suggestions})")
            self.btn_review_suggestions.setIcon(make_wlpg_icon("batch_people", 16))
            self.btn_review_suggestions.setStyleSheet(
                """
                QPushButton#btnReviewSuggestions {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2E79BA, stop:1 #1E5C94);
                    border: 1px solid #184E80;
                    border-radius: 4px;
                    color: #FFFFFF;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    font-weight: 600;
                    padding: 5px 14px;
                }
                QPushButton#btnReviewSuggestions:hover {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3D8CCD, stop:1 #256BA6);
                    border-color: #1F5F9E;
                }
                QPushButton#btnReviewSuggestions:pressed {
                    background: #184E80;
                }
                """
            )
        else:
            self.btn_review_suggestions.setText("Review Face Suggestions")
            self.btn_review_suggestions.setIcon(make_wlpg_icon("batch_people", 16))
            self.btn_review_suggestions.setStyleSheet(
                """
                QPushButton#btnReviewSuggestions {
                    background-color: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    border-radius: 4px;
                    color: #475569;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    font-weight: normal;
                    padding: 5px 14px;
                }
                QPushButton#btnReviewSuggestions:hover {
                    background-color: #F8FAFC;
                    border-color: #94A3B8;
                    color: #1E293B;
                }
                """
            )

        # Update Section 1 immediately; Section 2 either stays as-is or updates once worker finishes
        if not named_cache_fresh:
            self._render_named_grid()
        cache_fresh = unnamed_cache_fresh
        if not recluster_unnamed or cache_fresh:
            if not named_cache_fresh:
                self._render_unnamed_grid()
        self._update_empty_state()
        self.data_loaded.emit()

        if recluster_unnamed and not cache_fresh:
            if self._cluster_cancel is not None:
                try:
                    self._cluster_cancel.set()
                except Exception:
                    pass
            from src.utils.runtime_helpers import CancellationFlag
            cflag = CancellationFlag()
            self._cluster_cancel = cflag
            self._cluster_gen_id += 1
            gen_id = self._cluster_gen_id
            worker = _UnnamedClusterWorker(
                self.repo,
                gen_id,
                self._cluster_signals,
                thumb_repo=self.thumb_repo,
                min_confidence=min_conf,
                cancel_flag=cflag,
            )
            self._inflight_cluster_workers[gen_id] = worker
            self._cluster_pool.clear()
            self._cluster_pool.start(worker)

    def _on_cluster_worker_finished(self, gen_id: int) -> None:
        self._inflight_cluster_workers.pop(gen_id, None)

    def _on_unnamed_clusters_ready(self, gen_id: int, clusters: list[dict[str, Any]]) -> None:
        if gen_id != self._cluster_gen_id:
            return
        import time
        self._unnamed_cache_ts = time.monotonic()
        self._all_unnamed_clusters = clusters
        self._render_unnamed_grid()
        self._update_empty_state()

    def reload_directory(self) -> None:
        """Forces a full reload from the database."""
        self.mark_dirty()
        self.refresh_directory(force=True)

    @staticmethod
    def _compute_grid_height(item_count: int, cols: int, card_height: int, v_spacing: int) -> int:
        if item_count <= 0 or cols <= 0:
            return 0
        rows = (item_count + cols - 1) // cols
        return rows * card_height + max(0, rows - 1) * v_spacing

    def _calc_cols(self) -> int:
        # Dynamic column calculation (card width + spacing)
        # Always subtract 10px to account for vertical scrollbar and prevent horizontal scrollbar triggering
        vw = self.scroll_area.viewport().width() if self.scroll_area.viewport().width() > 100 else self.width()
        avail_w = max(200, vw - 10)
        step_x = self._card_size + 42 + 12
        return max(2, (avail_w - 40) // step_x)

    def _update_empty_state(self) -> None:
        if getattr(self, "_loading_named", False):
            self.lbl_empty.setVisible(False)
            if hasattr(self, "lbl_loading"):
                self.lbl_loading.setVisible(not bool(self._all_named_people))
            return
        if hasattr(self, "lbl_loading"):
            self.lbl_loading.setVisible(False)
        search_filter = self.txt_search.text().strip().lower()
        has_named = any(
            not search_filter or search_filter in p["name"].lower()
            for p in self._all_named_people
        )
        has_any = bool(has_named or (self._all_unnamed_clusters and not search_filter))
        self.lbl_empty.setVisible(not has_any)

    def _render_grids(self) -> None:
        self._render_named_grid()
        self._render_unnamed_grid()
        self._update_empty_state()

    def _on_sort_changed(self, _idx: int = -1) -> None:
        key = str(self.cmb_sort.currentData() or "count_desc")
        self._sort_mode = key
        QSettings("PhotoGallery64", "PhotoGallery64").setValue("people/directory_sort", key)
        self._render_named_grid()

    def _sort_named_people(self, people: list[dict[str, Any]]) -> list[dict[str, Any]]:
        mode = getattr(self, "_sort_mode", "count_desc")
        if mode == "count_asc":
            return sorted(people, key=lambda p: (int(p.get("photo_count") or 0), str(p.get("name") or "").lower()))
        if mode == "name_asc":
            return sorted(people, key=lambda p: (str(p.get("name") or "").lower(), -int(p.get("photo_count") or 0)))
        if mode == "name_desc":
            return sorted(people, key=lambda p: (str(p.get("name") or "").lower(), int(p.get("photo_count") or 0)), reverse=True)
        if mode == "suggestions_desc":
            return sorted(
                people,
                key=lambda p: (-int(p.get("suggestion_count") or 0), -int(p.get("photo_count") or 0), str(p.get("name") or "").lower()),
            )
        return sorted(people, key=lambda p: (-int(p.get("photo_count") or 0), str(p.get("name") or "").lower()))

    def _sync_sec1_height(self) -> None:
        if not self.sec1_container.isVisible() or self.named_canvas.count() == 0:
            self.sec1_container.setFixedHeight(0)
            return
        title_h = max(self.lbl_sec1_title.sizeHint().height(), self.lbl_sec1_title.minimumHeight())
        self.sec1_container.setFixedHeight(title_h + 10 + self.named_canvas.height())

    def _queue_avatar_decodes(self, people: list[dict[str, Any]]) -> None:
        if not hasattr(self, "_inflight_avatar_workers"):
            self._inflight_avatar_workers: dict[tuple[int, int], QRunnable] = {}
        gen = self._avatar_gen
        size = VirtualizedPeopleGridCanvas.MAX_AVATAR_SIZE
        for p in people:
            pid = int(p["id"])
            if pid in self._avatar_cache or pid in self._avatar_decoding:
                continue
            blob = p.get("thumbnail_blob")
            if not blob:
                continue
            self._avatar_decoding.add(pid)
            worker = _AvatarDecodeWorker(gen, pid, bytes(blob), size, self._avatar_signals)
            self._inflight_avatar_workers[(gen, pid)] = worker
            self._avatar_pool.start(worker)

    def _on_avatar_decoded(self, gen_id: int, person_id: int, img: QImage) -> None:
        if hasattr(self, "_inflight_avatar_workers"):
            self._inflight_avatar_workers.pop((gen_id, person_id), None)
        if gen_id != self._avatar_gen:
            return
        self._avatar_decoding.discard(person_id)
        if img.isNull():
            return
        pm = QPixmap.fromImage(img)
        self._avatar_cache[person_id] = pm
        self.named_canvas.set_avatar_pixmap(person_id, pm)

    def _render_named_grid(self) -> None:
        search_filter = self.txt_search.text().strip().lower()
        cols = self._calc_cols()
        self._last_rendered_cols = cols

        filtered_named = self._sort_named_people([
            p for p in self._all_named_people
            if (int(p.get("photo_count") or 0) > 0 or int(p.get("suggestion_count") or 0) > 0)
            and (not search_filter or search_filter in p["name"].lower())
        ])
        self.lbl_sec1_title.setText(f"Named People ({len(filtered_named)})")
        self.sec1_container.setVisible(bool(filtered_named))

        if filtered_named:
            vw = self.scroll_area.viewport().width() if self.scroll_area.viewport().width() > 100 else self.width()
            target_w = max(200, vw - 50)
            if self.named_canvas.width() < 200 and target_w > self.named_canvas.width():
                self.named_canvas.resize(target_w, self.named_canvas.height())
            records = [
                PersonGridRecord(
                    person_id=int(p["id"]),
                    name=str(p["name"]),
                    photo_count=int(p.get("photo_count") or 0),
                    pending_count=int(p.get("suggestion_count") or 0),
                    cover_face_id=p.get("cover_face_id"),
                    avatar_pixmap=self._avatar_cache.get(int(p["id"])),
                    thumbnail_blob=p.get("thumbnail_blob"),
                )
                for p in filtered_named
            ]
            self.named_canvas.set_people(records)
            self._sync_sec1_height()
            self._queue_avatar_decodes(filtered_named)
        else:
            self.named_canvas.set_people([])
            self.sec1_container.setFixedHeight(0)

    def _render_unnamed_grid(self) -> None:
        search_filter = self.txt_search.text().strip().lower()
        cols = self._calc_cols()
        self._last_rendered_cols = cols
        self._unnamed_render_gen = getattr(self, "_unnamed_render_gen", 0) + 1
        render_gen = self._unnamed_render_gen

        self.sec2_container.setUpdatesEnabled(False)
        self.unnamed_grid_container.setUpdatesEnabled(False)
        try:
            self._clear_layout(self.grid_unnamed)

            clusters = list(self._all_unnamed_clusters) if (self._all_unnamed_clusters and not search_filter) else []
            self.sec2_container.setVisible(bool(clusters))
            if clusters:
                self.lbl_sec2_title.setText(f"People to Name ({len(clusters)})")
                existing_names = [p["name"] for p in self._all_named_people if p.get("name")]
                existing_people_counts = [
                    (str(p["name"]), int(p.get("photo_count") or 0))
                    for p in self._all_named_people
                    if p.get("name")
                ]

                # Batch-fetch any missing representative blobs once instead of querying per-card
                missing_rep_fids = [
                    int(c["representative_face_id"])
                    for c in clusters
                    if c.get("representative_face_id") and "thumb_blob" not in c and self.thumb_repo
                ]
                fallback_thumbs = (
                    self.thumb_repo.get_face_thumbnails_batch(missing_rep_fids)
                    if missing_rep_fids and self.thumb_repo
                    else {}
                )

                card_w = self._card_size + 42
                card_h = self._card_size + 78
                total_rows = (len(clusters) + cols - 1) // cols
                v_sp = max(0, self.grid_unnamed.verticalSpacing())
                grid_h = self._compute_grid_height(
                    len(clusters), cols, card_h, v_sp
                )
                self.unnamed_grid_container.setFixedHeight(grid_h)
                title_h = max(self.lbl_sec2_title.sizeHint().height(), self.lbl_sec2_title.minimumHeight())
                self.sec2_container.setFixedHeight(title_h + 10 + grid_h)
                for r in range(total_rows):
                    self.grid_unnamed.setRowMinimumHeight(r, card_h)
                for c in range(cols):
                    self.grid_unnamed.setColumnMinimumWidth(c, card_w)

                initial_batch = 36
                self._append_unnamed_cards_batch(
                    clusters,
                    start_idx=0,
                    batch_size=initial_batch,
                    cols=cols,
                    existing_names=existing_names,
                    existing_people_counts=existing_people_counts,
                    fallback_thumbs=fallback_thumbs,
                )
                if len(clusters) > initial_batch:
                    QTimer.singleShot(
                        15,
                        lambda: self._continue_unnamed_cards_batch(
                            render_gen,
                            clusters,
                            initial_batch,
                            cols,
                            existing_names,
                            existing_people_counts,
                            fallback_thumbs,
                        ),
                    )
            else:
                self.unnamed_grid_container.setFixedHeight(0)
                self.sec2_container.setFixedHeight(0)
        finally:
            self.unnamed_grid_container.setUpdatesEnabled(True)
            self.sec2_container.setUpdatesEnabled(True)

    def _append_unnamed_cards_batch(
        self,
        clusters: list[dict[str, Any]],
        *,
        start_idx: int,
        batch_size: int,
        cols: int,
        existing_names: list[str],
        existing_people_counts: list[tuple[str, int]] | None = None,
        fallback_thumbs: dict[int, bytes],
    ) -> int:
        is_dark = bool(getattr(self, "_is_dark", False))
        end_idx = min(len(clusters), start_idx + batch_size)
        for idx in range(start_idx, end_idx):
            c = clusters[idx]
            rep_fid = c.get("representative_face_id")
            if "thumb_blob" in c:
                thumb_blob = c["thumb_blob"]
            elif rep_fid:
                thumb_blob = fallback_thumbs.get(int(rep_fid))
                c["thumb_blob"] = thumb_blob
            else:
                thumb_blob = None

            card_names = list(existing_names)
            card_counts = list(existing_people_counts or [])
            sugg_nm = c.get("suggested_person_name")
            if sugg_nm and sugg_nm in card_names:
                card_names.remove(sugg_nm)
                card_names.insert(0, sugg_nm)
            elif sugg_nm:
                card_names.insert(0, sugg_nm)
            if sugg_nm and not any(n == sugg_nm for n, _ in card_counts):
                card_counts.insert(0, (sugg_nm, 0))

            card_u = _UnnamedPersonCard(
                cluster_name=c["cluster_name"],
                face_ids=c["face_ids"],
                face_count=c["face_count"],
                thumb_blob=thumb_blob,
                existing_names=card_names,
                parent=self.unnamed_grid_container,
                is_dark=is_dark,
                avatar_size=self._card_size,
                existing_people_counts=card_counts,
            )
            card_u.clicked.connect(lambda fids, tb: self.unnamed_selected.emit(fids, tb))
            card_u.named.connect(self._on_name_cluster)
            card_u.ignore_requested.connect(self._on_ignore_cluster_faces)
            row = idx // cols
            col = idx % cols
            self.grid_unnamed.addWidget(
                card_u,
                row,
                col,
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            )
        return end_idx

    def _continue_unnamed_cards_batch(
        self,
        render_gen: int,
        clusters: list[dict[str, Any]],
        start_idx: int,
        cols: int,
        existing_names: list[str],
        existing_people_counts: list[tuple[str, int]],
        fallback_thumbs: dict[int, bytes],
    ) -> None:
        if render_gen != getattr(self, "_unnamed_render_gen", 0):
            return
        self.unnamed_grid_container.setUpdatesEnabled(False)
        try:
            next_idx = self._append_unnamed_cards_batch(
                clusters,
                start_idx=start_idx,
                batch_size=24,
                cols=cols,
                existing_names=existing_names,
                existing_people_counts=existing_people_counts,
                fallback_thumbs=fallback_thumbs,
            )
        finally:
            self.unnamed_grid_container.setUpdatesEnabled(True)
        if next_idx < len(clusters):
            QTimer.singleShot(
                15,
                lambda: self._continue_unnamed_cards_batch(
                    render_gen,
                    clusters,
                    next_idx,
                    cols,
                    existing_names,
                    existing_people_counts,
                    fallback_thumbs,
                ),
            )

    def _clear_layout(self, layout: QGridLayout) -> None:
        while layout.count() > 0:
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for r in range(layout.rowCount()):
            layout.setRowMinimumHeight(r, 0)
        for c in range(layout.columnCount()):
            layout.setColumnMinimumWidth(c, 0)

    def _filter_cards(self, text: str) -> None:
        self._render_grids()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if getattr(self, "_loading_named", False) or not getattr(self, "_has_loaded_once", False):
            return
        self._sync_sec1_height()
        if self._calc_cols() != getattr(self, "_last_rendered_cols", -1):
            self._render_unnamed_grid()
            self._last_rendered_cols = self._calc_cols()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        pending_dark = getattr(self, "_pending_dark_mode", None)
        if pending_dark is not None:
            pending_theme = getattr(self, "_pending_theme_mode", None)
            self._pending_dark_mode = None
            self._pending_theme_mode = None
            if pending_theme:
                self._theme_name = pending_theme
            self.set_dark_mode(pending_dark)

    def apply_theme_mode(self, theme_name: str) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self.set_dark_mode(tok.is_dark)

    def set_dark_mode(self, is_dark: bool) -> None:
        """Applies theme styling to PeopleDirectoryView from ThemeTokens."""
        if not self.isVisible():
            self._pending_dark_mode = bool(is_dark)
            self._pending_theme_mode = getattr(self, "_theme_name", None)
            return
        self._pending_dark_mode = None
        self._pending_theme_mode = None
        from src.ui.theme_tokens import button_qss, get_theme_tokens, scrollbar_qss

        self._is_dark = bool(is_dark)
        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=self._is_dark)
        canvas_bg = "#121417" if tok.is_dark else tok.bg_elevated
        hdr_bg = tok.bg_surface if tok.is_dark else tok.bg_elevated
        if hasattr(self, "header_bar"):
            self.header_bar.setObjectName("PeopleHeaderBar")
        self.lbl_title.setObjectName("PeopleTitle")
        self.lbl_total_count.setObjectName("PeopleMuted")
        self.lbl_sec1_title.setObjectName("PeopleSectionTitle")
        self.lbl_sec2_title.setObjectName("PeopleSectionTitle")
        self.lbl_loading.setObjectName("PeopleLoadingLabel")
        self.lbl_empty.setObjectName("PeopleEmptyLabel")
        self.setStyleSheet(
            f"#PeopleDirectoryView {{ background-color: {canvas_bg}; }}"
            f"QWidget#PeopleHeaderBar, QFrame#PeopleHeaderBar {{ background-color: {hdr_bg}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QLabel#PeopleTitle, QLabel#PeopleSectionTitle {{ color: {tok.text_primary}; background: transparent; }}"
            f"QLabel#PeopleMuted {{ color: {tok.text_secondary}; background: transparent; }}"
            f"QLabel#PeopleEmptyLabel, QLabel#PeopleLoadingLabel {{ color: {tok.text_secondary}; font-size: 14px; margin-top: 60px; background: transparent; }}"
            f"QLineEdit {{ border: 1px solid {tok.border_subtle}; border-radius: 16px; padding: 5px 12px; "
            f"background: {tok.bg_input}; color: {tok.text_primary}; }}"
            f"QLineEdit:focus {{ border-color: {tok.accent}; background: {tok.bg_elevated}; }}"
            f"QComboBox#cmbPeopleSort {{ border: 1px solid {tok.border_subtle}; border-radius: 6px; padding: 4px 10px; "
            f"background: {tok.bg_input}; color: {tok.text_primary}; font-size: 9pt; }}"
            f"QComboBox#cmbPeopleSort:hover {{ border-color: {tok.accent}; }}"
            f"QComboBox#cmbPeopleSort QAbstractItemView {{ background: {tok.bg_elevated}; color: {tok.text_primary}; "
            f"selection-background-color: {tok.accent}; selection-color: #FFFFFF; }}"
        )
        self.btn_refresh.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.scroll_area.setStyleSheet(
            "QScrollArea { background-color: transparent; border: none; }\n"
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        )
        self._apply_face_banner_theme(is_dark=tok.is_dark)
        self.named_canvas.apply_theme(tok)
        if self.isVisible() and not getattr(self, "_loading_named", False) and getattr(self, "_has_loaded_once", False):
            self._render_unnamed_grid()

    def _apply_face_banner_theme(self, is_dark: bool) -> None:
        """Styles the amber face-model notice banner from ThemeTokens."""
        if not hasattr(self, "face_model_banner"):
            return
        from src.ui.theme_tokens import banner_qss

        bg_btn = "#423514" if is_dark else "#FEF3C7"
        bg_btn_h = "#57441A" if is_dark else "#FDE68A"
        fg = "#FDE68A" if is_dark else "#78350F"
        bdr = "#B45309" if is_dark else "#F59E0B"
        self.face_model_banner.setStyleSheet(
            banner_qss(is_dark=is_dark, kind="warning")
            + f"QPushButton#btnDownloadFaceModels {{ background-color: {bg_btn}; border: 1px solid {bdr}; "
            f"border-radius: 4px; color: {fg}; font-family: 'Segoe UI'; font-size: 8.5pt; "
            f"font-weight: 600; padding: 3px 10px; }}"
            f"QPushButton#btnDownloadFaceModels:hover {{ background-color: {bg_btn_h}; border-color: #D97706; }}"
            f"QPushButton {{ background: transparent; border: none; color: {fg}; font-weight: bold; }}"
            f"QPushButton:hover {{ background-color: {bg_btn}; border-radius: 3px; }}"
        )

    def _dismiss_face_model_banner(self) -> None:
        self._face_notice_dismissed = True
        if hasattr(self, "face_model_banner"):
            self.face_model_banner.setVisible(False)

    def _update_face_model_banner(self) -> None:
        """Shows a subtle yellow notice when face models are missing and InsightFace is available."""
        if not hasattr(self, "face_model_banner"):
            return
        if self._face_dl_thread is not None and self._face_dl_thread.isRunning():
            self.face_model_banner.setVisible(True)
            return
        owner = self.window()
        if owner is not None and hasattr(owner, "get_active_addon_download"):
            active_dl = owner.get_active_addon_download("face")
            if active_dl is not None:
                self.face_model_banner.setVisible(True)
                self._attach_face_dl_thread(active_dl)
                return
        if self._face_notice_dismissed:
            self.face_model_banner.setVisible(False)
            return
        try:
            from src.core.face_engine import FaceEngine

            probe = FaceEngine.probe_status()
            available = bool(probe.get("available", False))
            backend_ok = bool(probe.get("insightface_installed", False))
        except Exception:
            available = True
            backend_ok = False
        self.face_model_banner.setVisible((not available) and backend_ok)

    def _attach_face_dl_thread(self, worker: Any) -> None:
        self._face_dl_thread = worker
        self.btn_download_face_models.setEnabled(True)
        self.btn_download_face_models.setText("Cancel Download")
        self.lbl_face_model_notice.setText(
            f"{getattr(worker, 'last_status', 'Downloading face recognition models...')} — you can keep browsing"
        )

        def _on_prog(done: int, total: int) -> None:
            pct = f"{int(min(99, (done * 100) // total))}%" if total > 0 else f"{done // (1024 * 1024)} MB"
            self.lbl_face_model_notice.setText(
                f"{getattr(worker, 'last_status', 'Downloading face models')} ({pct}) — you can keep browsing"
            )

        def _on_status(msg: str) -> None:
            self.lbl_face_model_notice.setText(f"{msg} — you can keep browsing")

        def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
            self._face_dl_thread = None
            self.btn_download_face_models.setEnabled(True)
            self.btn_download_face_models.setText("Download && Scan (~281 MB)")
            if ok:
                self.face_model_banner.setVisible(False)
                self.face_models_downloaded.emit()
                return
            self.lbl_face_model_notice.setText(
                "Face recognition models (~281 MB) are not downloaded yet — "
                "new photos won't be scanned for faces until installed."
            )
            owner = self.window()
            has_mw = owner is not None and hasattr(owner, "start_background_addon_download")
            if not cancelled and not has_mw:
                detail = f"\n\nDetails: {err_msg}" if err_msg else ""
                QMessageBox.warning(
                    self,
                    "Download Failed",
                    "Could not download or initialize InsightFace models. Check your internet connection and try again." + detail,
                )

        worker.progress.connect(_on_prog)
        worker.status_changed.connect(_on_status)
        worker.finished_result.connect(_on_done)

    def _on_download_face_models_clicked(self) -> None:
        """Downloads InsightFace buffalo_l models on a background thread and triggers scanning."""
        active = getattr(self, "_face_dl_thread", None)
        if active is not None and active.isRunning():
            active.cancel()
            return
        from src.workers.addon_download_worker import AddonDownloadThread

        owner = self.window()
        if owner is not None and hasattr(owner, "start_background_addon_download"):
            worker = owner.start_background_addon_download("face", force_reinstall=False)
        else:
            worker = AddonDownloadThread("face", self, force_reinstall=False)
            worker.start()
        self._attach_face_dl_thread(worker)

    # -------------------------------------------------------------------------
    # Actions: Name Cluster, Rename, Merge, Review Suggestions
    # -------------------------------------------------------------------------
    def _on_name_cluster(self, name: str, face_ids: list[int]) -> None:
        clean_name = name.strip()
        if not clean_name or not face_ids:
            return

        # Check if clean_name matches an existing person (case-insensitive)
        matched_person = None
        for p in self._all_named_people:
            if p["name"].lower() == clean_name.lower():
                matched_person = p
                break

        if matched_person is not None:
            # Show Immich merge confirmation dialog
            new_thumb = self.thumb_repo.get_face_thumbnail(face_ids[0]) if face_ids else None
            dlg = _MergeConfirmDialog(
                new_face_blob=new_thumb,
                existing_person_name=matched_person["name"],
                existing_thumb_blob=matched_person.get("thumbnail_blob"),
                parent=self,
            )
            if dlg.exec() != QDialog.Accepted:
                return
            p_id = matched_person["id"]
        else:
            p_id = self.repo.upsert_person(clean_name)

        self.repo.confirm_faces(face_ids, p_id)

        # Update centroid / sub-centroids
        self.repo.recalculate_person_centroid(p_id)

        # Set cover face if person has none
        try:
            if matched_person is None or not matched_person.get("thumbnail_blob"):
                thumb = self.thumb_repo.get_face_thumbnail(face_ids[0]) if (self.thumb_repo and face_ids) else None
                if thumb:
                    self.repo.set_person_thumbnail_blob(p_id, thumb)
        except Exception:
            pass

        self._prune_unnamed_cluster_faces(face_ids)
        self.refresh_directory(recluster_unnamed=False, force=True)
        self.directory_updated.emit()

    def _prune_unnamed_cluster_faces(self, face_ids: list[int]) -> None:
        """Removes confirmed/ignored face_ids from cached unnamed clusters in memory."""
        if not face_ids or not self._all_unnamed_clusters:
            return
        fid_set = set(face_ids)
        updated: list[dict[str, Any]] = []
        for c in self._all_unnamed_clusters:
            remaining = [fid for fid in c["face_ids"] if fid not in fid_set]
            if len(remaining) >= 3:
                c_copy = dict(c)
                c_copy["face_ids"] = remaining
                c_copy["face_count"] = len(remaining)
                if c_copy.get("representative_face_id") in fid_set:
                    c_copy["representative_face_id"] = remaining[0]
                    c_copy.pop("thumb_blob", None)
                updated.append(c_copy)
        self._all_unnamed_clusters = updated

    def _emit_directory_updated_debounced(self) -> None:
        """Debounces Left Nav People tree refreshes so rapid merges/renames never stall the GUI."""
        timer = getattr(self, "_dir_update_debounce_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.directory_updated.emit)
            self._dir_update_debounce_timer = timer
        timer.start(250)

    def _remove_unnamed_cards_for_faces(self, face_ids: list[int]) -> None:
        """Removes dismissed unnamed cluster card(s) in-place without rebuilding the full directory."""
        fid_set = {int(f) for f in face_ids}
        if not fid_set:
            return
        removed = False
        for i in range(self.grid_unnamed.count() - 1, -1, -1):
            item = self.grid_unnamed.itemAt(i)
            w = item.widget() if item is not None else None
            if w is None:
                continue
            w_fids = {int(f) for f in getattr(w, "face_ids", ())}
            if w_fids & fid_set:
                self.grid_unnamed.takeAt(i)
                w.setParent(None)
                w.deleteLater()
                removed = True
        rem_cnt = len(self._all_unnamed_clusters)
        self.sec2_container.setVisible(rem_cnt > 0)
        if rem_cnt > 0:
            self.lbl_sec2_title.setText(f"People to Name ({rem_cnt})")
        if removed:
            self.sec2_container.update()

    def _apply_merge_in_place(self, src_id: int, dst_id: int) -> None:
        """Removes the merged source person card and updates the target person's count in-place."""
        src_p = next((p for p in self._all_named_people if int(p["id"]) == int(src_id)), None)
        dst_p = next((p for p in self._all_named_people if int(p["id"]) == int(dst_id)), None)
        self._all_named_people = [p for p in self._all_named_people if int(p["id"]) != int(src_id)]
        self._avatar_cache.pop(int(src_id), None)
        if dst_p is not None and src_p is not None:
            dst_p["photo_count"] = int(dst_p.get("photo_count") or 0) + int(src_p.get("photo_count") or 0)
            dst_p["suggestion_count"] = int(dst_p.get("suggestion_count") or 0) + int(src_p.get("suggestion_count") or 0)
        self.named_canvas.remove_person(int(src_id))
        if dst_p is not None:
            self.named_canvas.update_person(
                int(dst_id),
                photo_count=int(dst_p.get("photo_count") or 0),
                pending_count=int(dst_p.get("suggestion_count") or 0),
            )
        self._sync_sec1_height()
        if hasattr(self, "lbl_sec1_title"):
            self.lbl_sec1_title.setText(f"Named People ({self.named_canvas.count()})")
        if hasattr(self, "lbl_total_count"):
            self.lbl_total_count.setText(f"({self.visible_named_people_count():,})")
        self.sec1_container.update()

    def _on_named_context_menu(self, person_id: int, global_pos: QPoint) -> None:
        rec = self.named_canvas.record_for_id(person_id)
        if rec is None:
            return
        from src.ui.theme_tokens import menu_stylesheet

        menu = QMenu(self)
        menu.setStyleSheet(
            menu_stylesheet(
                theme_name=getattr(self, "_theme_name", None),
                is_dark=bool(getattr(self, "_is_dark", False)),
            )
        )
        act_open = menu.addAction(f"Open {rec.name}'s photos")
        act_rename = menu.addAction("Rename person...")
        act_merge = menu.addAction("Merge with another person...")
        act_review = menu.addAction(f"Review suggestions ({rec.pending_count})")
        menu.addSeparator()
        act_cover = menu.addAction("Set as cover face")

        chosen = menu.exec(global_pos)
        if chosen == act_open:
            self.person_selected.emit(person_id)
        elif chosen == act_rename:
            self._on_rename_person(person_id, rec.name)
        elif chosen == act_merge:
            self._on_merge_person(person_id, rec.name)
        elif chosen == act_review:
            self._on_review_person(person_id)
        elif chosen == act_cover:
            self._on_set_cover_face(person_id)

    def _on_drag_merge_person(self, src_id: int, dst_id: int) -> None:
        if src_id == dst_id:
            return
        try:
            self.repo.merge_people(src_id, dst_id)
            self._apply_merge_in_place(src_id, dst_id)
            self._emit_directory_updated_debounced()
        except Exception as e:
            QMessageBox.warning(self, "Merge Failed", f"Could not merge people: {e}")

    def _on_ignore_cluster_faces(self, face_ids: list[int]) -> None:
        self.repo.ignore_face(face_ids)
        self._prune_unnamed_cluster_faces(face_ids)
        self._remove_unnamed_cards_for_faces(face_ids)

    def _on_rename_person(self, person_id: int, current_name: str) -> None:
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(
            self, "Rename Person", "Enter new name for person:", QLineEdit.Normal, current_name
        )
        if ok and new_name.strip() and new_name.strip() != current_name:
            try:
                self.repo.rename_person(person_id, new_name.strip())
                self.refresh_directory(recluster_unnamed=False, force=True)
                self.directory_updated.emit()
            except Exception as e:
                QMessageBox.warning(self, "Rename Failed", f"Could not rename person: {e}")

    def _on_merge_person(self, person_id: int, source_name: str) -> None:
        candidates = [p for p in self._all_named_people if p["id"] != person_id]
        if not candidates:
            QMessageBox.information(self, "Merge Person", "No other people available to merge into.")
            return

        src_info = next((p for p in self._all_named_people if p["id"] == person_id), None)
        src_thumb = src_info.get("thumbnail_blob") if src_info else None
        src_cnt = src_info.get("photo_count", 0) if src_info else 0

        dlg = MergePeopleDialog(
            source_person_name=source_name,
            candidates=candidates,
            source_person_id=person_id,
            source_photo_count=src_cnt,
            source_thumb_blob=src_thumb,
            parent=self,
        )
        if dlg.exec() == QDialog.Accepted:
            if dlg.is_rename():
                new_name = dlg.target_person_name()
                try:
                    self.repo.rename_person(person_id, new_name)
                    self.refresh_directory(recluster_unnamed=False, force=True)
                    self.directory_updated.emit()
                except Exception as e:
                    QMessageBox.warning(self, "Rename Failed", f"Could not rename person: {e}")
            else:
                dst_id = dlg.target_person_id()
                if dst_id is not None:
                    try:
                        self.repo.merge_people(person_id, dst_id, recalculate_centroid=False)
                        self._apply_merge_in_place(person_id, dst_id)
                        self._emit_directory_updated_debounced()
                        self._schedule_centroid_recalculation(int(dst_id))
                    except Exception as e:
                        QMessageBox.warning(self, "Merge Failed", f"Could not merge people: {e}")

    def _schedule_centroid_recalculation(self, person_id: int) -> None:
        """Recalculates merged person centroids off the GUI thread."""
        engine = self.repo.engine

        class _CentroidWorker(QRunnable):
            def run(self) -> None:
                try:
                    from src.db.repository import CatalogRepository

                    CatalogRepository(engine).recalculate_person_centroid(person_id)
                except Exception:
                    logging.getLogger(__name__).debug(
                        "Background centroid recalculation failed for person %s",
                        person_id,
                        exc_info=True,
                    )
                finally:
                    try:
                        engine.close_thread_connections()
                    except Exception:
                        pass

        QThreadPool.globalInstance().start(_CentroidWorker())

    def _on_review_person(self, person_id: int) -> None:
        self.person_suggestions_requested.emit(person_id)

    def _on_set_cover_face(self, person_id: int) -> None:
        self.person_selected.emit(person_id)
