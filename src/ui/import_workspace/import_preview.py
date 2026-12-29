"""
Spacebar Quick Preview Dialog (`src/ui/import_workspace/import_preview.py`).

Spacious, theme-aware (`ThemeTokens` + `apply_windows_dark_titlebar()`) modal preview
for rapid pre-import culling, rotation (`Ctrl+,` / `Ctrl+.`), star rating (`0-5`),
Pick/Reject flagging (`Z` / `X`), and stepping (`Left` / `Right`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap, QTransform
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.import_engine import ImportCandidate
from src.imaging.raw_fast_thumb import extract_tiff_embedded_jpeg
from src.ui.import_workspace.import_grid import _decode_qimage_from_bytes
from src.ui.theme_tokens import ThemeTokens, button_qss, dialog_base_qss, get_theme_tokens
from src.ui.win32_frame import apply_windows_dark_titlebar
from src.utils.paths import is_cloud_only_file
from src.utils.wpd_mtp import MtpDeviceSession


def _fmt_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024.0 * 1024.0):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes // 1024} KB"
    return f"{num_bytes} B"


class ImportQuickPreviewDialog(QDialog):
    """Spacious Quick Preview & culling modal for Import Workspace candidates."""

    candidate_updated = Signal(str)  # item_id

    def __init__(
        self,
        candidates: Sequence[ImportCandidate],
        initial_index: int = 0,
        *,
        theme_name: str = "wlpg_aero",
        cached_pixmap_fn: Callable[[str], QPixmap | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._candidates: list[ImportCandidate] = list(candidates)
        self._index: int = max(0, min(len(self._candidates) - 1, int(initial_index))) if self._candidates else 0
        self._cached_pixmap_fn = cached_pixmap_fn
        self._tokens: ThemeTokens = get_theme_tokens(theme_name)
        self._base_pixmap: QPixmap | None = None
        self._cloud_pending: bool = False
        self._cloud_retry_count: int = 0
        self._cloud_retry_timer = QTimer(self)
        self._cloud_retry_timer.setSingleShot(True)
        self._cloud_retry_timer.timeout.connect(self._retry_cloud_preview)

        self.setWindowTitle("Quick Preview")
        self.resize(960, 700)
        self.setMinimumSize(640, 480)
        self._build_ui()
        self.apply_theme_mode(self._tokens.name)
        self._load_current()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top info bar
        self.top_bar = QFrame(self)
        tlay = QHBoxLayout(self.top_bar)
        tlay.setContentsMargins(14, 10, 14, 10)
        tlay.setSpacing(10)

        self.lbl_filename = QLabel("", self.top_bar)
        self.lbl_filename.setStyleSheet("font-weight: 700; font-size: 10.5pt;")
        tlay.addWidget(self.lbl_filename)

        self.lbl_meta = QLabel("", self.top_bar)
        tlay.addWidget(self.lbl_meta)

        self.lbl_status_pill = QLabel("", self.top_bar)
        self.lbl_status_pill.setVisible(False)
        tlay.addWidget(self.lbl_status_pill)

        tlay.addStretch(1)

        self.lbl_index = QLabel("", self.top_bar)
        tlay.addWidget(self.lbl_index)
        root.addWidget(self.top_bar)

        # Canvas
        self.lbl_canvas = QLabel(self)
        self.lbl_canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self.lbl_canvas, 1)

        # Bottom HUD bar
        self.hud_bar = QFrame(self)
        hlay = QHBoxLayout(self.hud_bar)
        hlay.setContentsMargins(12, 8, 12, 8)
        hlay.setSpacing(6)

        self.chk_include = QCheckBox("Include in Import (C)", self.hud_bar)
        self.chk_include.toggled.connect(self._on_include_toggled)
        hlay.addWidget(self.chk_include)

        self.btn_rot_l = QPushButton("↺ Rotate", self.hud_bar)
        self.btn_rot_l.setToolTip("Rotate Left 90° (Ctrl+,)")
        self.btn_rot_l.clicked.connect(lambda: self._rotate(-90))
        hlay.addWidget(self.btn_rot_l)

        self.btn_rot_r = QPushButton("↻ Rotate", self.hud_bar)
        self.btn_rot_r.setToolTip("Rotate Right 90° (Ctrl+.)")
        self.btn_rot_r.clicked.connect(lambda: self._rotate(90))
        hlay.addWidget(self.btn_rot_r)

        self.btn_pick = QPushButton("⚑ Pick (Z)", self.hud_bar)
        self.btn_pick.setCheckable(True)
        self.btn_pick.clicked.connect(lambda: self._set_flag(1))
        hlay.addWidget(self.btn_pick)

        self.btn_reject = QPushButton("✕ Reject (X)", self.hud_bar)
        self.btn_reject.setCheckable(True)
        self.btn_reject.clicked.connect(lambda: self._set_flag(-1))
        hlay.addWidget(self.btn_reject)

        self._star_btns: list[QPushButton] = []
        for s in range(1, 6):
            sb = QPushButton(str(s), self.hud_bar)
            sb.setFixedSize(26, 26)
            sb.setToolTip(f"Rate {s} star{'s' if s > 1 else ''}")
            sb.clicked.connect(lambda _c=False, st=s: self._set_rating(st))
            self._star_btns.append(sb)
            hlay.addWidget(sb)

        hlay.addStretch(1)

        self.btn_prev = QPushButton("‹ Prev", self.hud_bar)
        self.btn_prev.clicked.connect(lambda: self._step(-1))
        hlay.addWidget(self.btn_prev)

        self.btn_next = QPushButton("Next ›", self.hud_bar)
        self.btn_next.clicked.connect(lambda: self._step(1))
        hlay.addWidget(self.btn_next)

        self.btn_close = QPushButton("Close", self.hud_bar)
        self.btn_close.clicked.connect(self.accept)
        hlay.addWidget(self.btn_close)

        root.addWidget(self.hud_bar)

    def current_candidate(self) -> ImportCandidate | None:
        if 0 <= self._index < len(self._candidates):
            return self._candidates[self._index]
        return None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        try:
            apply_windows_dark_titlebar(self, self._tokens.is_dark)
        except Exception:
            pass
        self._render_pixmap()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_pixmap()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Escape):
            self.accept()
            return
        if key == Qt.Key.Key_Left:
            self._step(-1)
            return
        if key == Qt.Key.Key_Right:
            self._step(1)
            return
        if key == Qt.Key.Key_C and not mods:
            self.chk_include.setChecked(not self.chk_include.isChecked())
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Comma:
            self._rotate(-90)
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Period:
            self._rotate(90)
            return
        if key == Qt.Key.Key_Z and not mods:
            self._set_flag(1)
            return
        if key == Qt.Key.Key_X and not mods:
            self._set_flag(-1)
            return
        if key == Qt.Key.Key_U and not mods:
            self._set_flag(0)
            return
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_5 and not mods:
            self._set_rating(key - Qt.Key.Key_0)
            return
        super().keyPressEvent(event)

    def _step(self, delta: int) -> None:
        if not self._candidates:
            return
        new_idx = max(0, min(len(self._candidates) - 1, self._index + delta))
        if new_idx != self._index:
            self._index = new_idx
            self._load_current()

    def _on_include_toggled(self, checked: bool) -> None:
        cand = self.current_candidate()
        if cand is None:
            return
        cand.selected = bool(checked)
        if cand.companion_item is not None:
            cand.companion_item.selected = cand.selected
        self.candidate_updated.emit(cand.item_id)

    def _rotate(self, delta_deg: int) -> None:
        cand = self.current_candidate()
        if cand is None or cand.is_video:
            return
        cand.rotation_deg = (int(cand.rotation_deg or 0) + int(delta_deg)) % 360
        if cand.companion_item is not None and not cand.companion_item.is_video:
            cand.companion_item.rotation_deg = cand.rotation_deg
        self._render_pixmap()
        self.candidate_updated.emit(cand.item_id)

    def _set_flag(self, flag: int) -> None:
        cand = self.current_candidate()
        if cand is None:
            return
        cand.flag = flag
        if flag == 1:
            cand.selected = True
        elif flag == -1:
            cand.selected = False
        if cand.companion_item is not None:
            cand.companion_item.flag = flag
            cand.companion_item.selected = cand.selected
        self._sync_hud()
        self.candidate_updated.emit(cand.item_id)

    def _set_rating(self, rating: int) -> None:
        cand = self.current_candidate()
        if cand is None:
            return
        r = max(0, min(5, int(rating)))
        cand.rating = r
        if cand.companion_item is not None:
            cand.companion_item.rating = r
        self._sync_hud()
        self.candidate_updated.emit(cand.item_id)

    def _load_current(self) -> None:
        cand = self.current_candidate()
        self._base_pixmap = None
        if cand is None:
            self.lbl_canvas.setText("No item selected")
            return

        dt_str = cand.date_taken.strftime("%d %b %Y · %H:%M") if cand.date_taken else ""
        self.lbl_filename.setText(cand.filename)
        self.lbl_meta.setText(f"{dt_str}  ·  {_fmt_size(cand.file_size)}")
        self.lbl_index.setText(f"{self._index + 1} of {len(self._candidates)}")

        pills: list[str] = []
        if cand.companion_item is not None:
            pills.append("RAW+JPG")
        elif cand.is_raw:
            pills.append("RAW")
        elif cand.is_video:
            pills.append("Video")
        if cand.dup_status == "imported_before":
            pills.append("Imported")
        elif cand.dup_status == "in_library_exact":
            pills.append("In library")
        elif cand.dup_status == "in_library_modified":
            pills.append("In library · edited")
        if pills:
            self.lbl_status_pill.setText(" · ".join(pills))
            self.lbl_status_pill.setVisible(True)
        else:
            self.lbl_status_pill.setVisible(False)

        self._base_pixmap = self._load_pixmap_for_candidate(cand)
        self._sync_hud()
        self._render_pixmap()

    def _retry_cloud_preview(self) -> None:
        cand = self.current_candidate()
        if cand is None or not cand.is_cloud_only:
            return
        self._base_pixmap = self._load_pixmap_for_candidate(cand)
        self._render_pixmap()

    def _load_pixmap_for_candidate(self, cand: ImportCandidate) -> QPixmap | None:
        self._cloud_pending = False
        if self._cloud_retry_timer.isActive():
            self._cloud_retry_timer.stop()
        if cand.is_video:
            return None
        if cand.mtp_device_id and cand.mtp_object_id:
            if self._cached_pixmap_fn is not None:
                pm = self._cached_pixmap_fn(cand.item_id)
                if pm is not None and not pm.isNull():
                    return pm
            try:
                with MtpDeviceSession(cand.mtp_device_id) as sess:
                    raw = sess.fetch_thumbnail(cand.mtp_object_id)
                if raw:
                    img = _decode_qimage_from_bytes(raw, 1280)
                    if img is not None and not img.isNull():
                        return QPixmap.fromImage(img)
            except Exception:
                return None
            return None

        if cand.is_cloud_only or is_cloud_only_file(cand.source_path):
            try:
                from src.utils.shell_thumbnail import get_shell_thumbnail_bgra_status

                res, status = get_shell_thumbnail_bgra_status(cand.source_path, size=512)
                if status == "pending":
                    self._cloud_pending = True
                    if self._cloud_retry_count < 3:
                        self._cloud_retry_count += 1
                        self._cloud_retry_timer.start(800)
                    return None
                if res is not None:
                    w, h, bgra = res
                    raw_img = QImage(bgra, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied)
                    if not raw_img.isNull():
                        self._cloud_retry_count = 0
                        return QPixmap.fromImage(raw_img.copy())
            except Exception:
                pass
            return None

        if cand.is_raw:
            try:
                raw_jpeg = extract_tiff_embedded_jpeg(cand.source_path, min_bytes=4096)
                if raw_jpeg:
                    img = _decode_qimage_from_bytes(raw_jpeg, 1600)
                    if img is not None and not img.isNull():
                        return QPixmap.fromImage(img)
            except Exception:
                pass

        try:
            reader = QImageReader(str(cand.source_path))
            reader.setAutoTransform(True)
            orig = reader.size()
            if orig.isValid() and max(orig.width(), orig.height()) > 1600:
                reader.setScaledSize(orig.scaled(1600, 1600, Qt.AspectRatioMode.KeepAspectRatio))
            img = reader.read()
            if not img.isNull():
                return QPixmap.fromImage(img)
        except Exception:
            pass
        return None

    def _render_pixmap(self) -> None:
        cand = self.current_candidate()
        if cand is None or self._base_pixmap is None or self._base_pixmap.isNull():
            if cand and self._cloud_pending:
                txt = "Loading cloud preview…"
            elif cand and cand.is_video:
                txt = "▶ Video Preview Unavailable"
            elif cand and cand.is_cloud_only:
                txt = "☁ Cloud-Only Placeholder"
            else:
                txt = "No preview available"
            self.lbl_canvas.setPixmap(QPixmap())
            self.lbl_canvas.setText(txt)
            return
        pm = self._base_pixmap
        rot = int(cand.rotation_deg or 0) % 360
        if rot != 0:
            pm = pm.transformed(QTransform().rotate(rot), Qt.TransformationMode.SmoothTransformation)
        target = self.lbl_canvas.size()
        if target.width() > 20 and target.height() > 20:
            pm = pm.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.lbl_canvas.setText("")
        self.lbl_canvas.setPixmap(pm)

    def _sync_hud(self) -> None:
        cand = self.current_candidate()
        if cand is None:
            return
        self.chk_include.blockSignals(True)
        self.chk_include.setChecked(bool(cand.selected))
        self.chk_include.blockSignals(False)
        self.btn_pick.setChecked(cand.flag == 1)
        self.btn_reject.setChecked(cand.flag == -1)
        can_rotate = not cand.is_video
        self.btn_rot_l.setEnabled(can_rotate)
        self.btn_rot_r.setEnabled(can_rotate)
        self.btn_rot_l.setToolTip(
            "Rotate Left 90° (Ctrl+,)" if can_rotate else "Rotation is not available for videos"
        )
        self.btn_rot_r.setToolTip(
            "Rotate Right 90° (Ctrl+.)" if can_rotate else "Rotation is not available for videos"
        )
        self.btn_prev.setEnabled(self._index > 0)
        self.btn_next.setEnabled(self._index + 1 < len(self._candidates))
        tok = self._tokens
        for idx, sb in enumerate(self._star_btns, start=1):
            active = idx <= int(cand.rating or 0)
            sb.setStyleSheet(
                f"QPushButton {{ background: {tok.accent if active else tok.bg_input}; "
                f"color: {'#FFFFFF' if active else tok.text_secondary}; "
                f"border: 1px solid {tok.accent if active else tok.border_subtle}; border-radius: 4px; font-weight: 700; }}"
            )

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tokens = get_theme_tokens(theme_name)
        tok = self._tokens
        self.setStyleSheet(dialog_base_qss(theme_name=tok.name))
        self.top_bar.setStyleSheet(
            f"QFrame {{ background: {tok.bg_header or tok.bg_elevated}; border-bottom: 1px solid {tok.border_subtle}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
        )
        self.lbl_meta.setStyleSheet(f"color: {tok.text_secondary}; font-size: 9pt;")
        self.lbl_index.setStyleSheet(f"color: {tok.text_secondary}; font-size: 9pt; font-weight: 600;")
        self.lbl_status_pill.setStyleSheet(
            f"background: {tok.selection_bg}; color: {tok.text_primary}; "
            f"border-radius: 4px; padding: 2px 7px; font-size: 8pt; font-weight: 600;"
        )
        self.lbl_canvas.setStyleSheet(f"background: {tok.bg_surface}; color: {tok.text_secondary}; font-size: 11pt;")
        self.hud_bar.setStyleSheet(
            f"QFrame {{ background: {tok.bg_header or tok.bg_elevated}; border-top: 1px solid {tok.border_subtle}; }}"
            f"QCheckBox {{ color: {tok.text_primary}; font-size: 8.5pt; }}"
        )
        for btn in (self.btn_rot_l, self.btn_rot_r, self.btn_pick, self.btn_reject, self.btn_prev, self.btn_next):
            btn.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_close.setStyleSheet(button_qss("primary", theme_name=tok.name, compact=True))
        self._sync_hud()
