"""
Integrated Create Studio workspace for exporting offline, zero-CDN HTML photo galleries.

Provides a fast native Qt live preview (no QWebEngineView), background thumbnail decoding,
drag/button reordering with Cover selection, ThemeTokens styling across all 4 app themes,
temporary browser previewing, and cancellable atomic Folder / ZIP / Single-HTML export.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QObject,
    QPoint,
    QRectF,
    QRunnable,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDrag,
    QFont,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QMimeData

from src.imaging.web_gallery import (
    WEB_GALLERY_THEME_META,
    WebGalleryConfig,
    WebGalleryPhoto,
    compute_date_span_label,
    decode_upright_srgb_pil,
    export_web_gallery,
    sanitize_gallery_stem,
    suggest_gallery_title,
)
from src.ui.create_studio.base import CreateWorkspaceBase, RibbonActionSpec
from src.ui.create_studio.shared_widgets import (
    StudioCardGroup,
    _HorizontalWheelScrollArea,
    build_studio_panel_qss,
    configure_studio_combobox,
)
from src.ui.theme_tokens import get_theme_tokens, scrollbar_qss
from src.utils.paths import is_cloud_only_stat

logger = logging.getLogger(__name__)

_LARGE_SINGLE_HTML_THRESHOLD = 40
_PREVIEW_THUMB_EDGE = 520
_DRAG_MIME_TYPE = "application/x-epg-webgallery-idx"


def _default_export_dir() -> Path:
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            saved = str(
                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
                    "web_gallery/last_export_dir", ""
                )
                or ""
            ).strip()
            if saved:
                p = Path(saved)
                if p.is_dir():
                    return p
        except Exception:
            pass
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
    for cand in (Path(loc) if loc else None, Path.home() / "Pictures"):
        if cand is not None and cand.is_dir():
            return cand
    return Path.home()


def _remember_export_dir(directory: Path) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        p = Path(directory)
        if p.is_dir():
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(
                "web_gallery/last_export_dir", str(p)
            )
    except Exception:
        pass


def _pil_to_qimage(img: Any) -> QImage:
    """Convert an RGB PIL Image into an owned QImage safe to emit from worker threads."""
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    raw = rgb.tobytes("raw", "RGB")
    return QImage(raw, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()


def _format_size(path: Path) -> str:
    try:
        n = float(path.stat().st_size)
    except OSError:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return ""


def _reveal_path(target: Path) -> None:
    try:
        if os.name == "nt":
            norm = os.path.normpath(str(target))
            if target.is_file():
                subprocess.Popen(["explorer.exe", f"/select,{norm}"])
                return
            subprocess.Popen(["explorer.exe", norm])
            return
    except Exception:
        pass
    folder = target.parent if target.is_file() else target
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def _style_progress_dialog(prog: QProgressDialog, theme_name: str) -> None:
    tok = get_theme_tokens(theme_name)
    prog.setStyleSheet(
        f"QProgressDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
        f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
        f"QProgressBar {{ background-color: {tok.bg_input}; border: 1px solid {tok.border_subtle}; border-radius: 4px; text-align: center; color: {tok.text_primary}; }}"
        f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
        f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 5px 14px; }}"
        f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
    )
    try:
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(prog, bool(tok.is_dark))
    except Exception:
        pass


class _WebGalleryCompleteDialog(QDialog):
    """ThemeTokens-styled completion dialog offering Open in Browser and Show in Folder."""

    def __init__(
        self,
        output_path: Path,
        *,
        export_format: str,
        exported_count: int,
        skipped_count: int,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.output_path = Path(output_path)
        self.export_format = str(export_format)
        self.setWindowTitle("Web Gallery Exported")
        self.setMinimumWidth(420)
        self.setModal(True)

        tok = get_theme_tokens(theme_name)
        self.setStyleSheet(
            f"QDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
            f'QLabel[uiRole="muted"] {{ color: {tok.text_secondary}; }}'
            f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 5px; padding: 6px 14px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            f'QPushButton[uiRole="primary_btn"] {{ background-color: {tok.accent}; color: {tok.text_on_accent}; '
            f"border: 1px solid {tok.accent}; }}"
            f'QPushButton[uiRole="primary_btn"]:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}'
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        noun = "photo" if exported_count == 1 else "photos"
        heading = f"Exported {exported_count} {noun}"
        if skipped_count > 0:
            heading += f" ({skipped_count} skipped)"
        lbl_head = QLabel(heading, self)
        lbl_head.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
        lay.addWidget(lbl_head)

        if self.export_format == "folder":
            meta_txt = str(self.output_path)
        else:
            sz = _format_size(self.output_path)
            meta_txt = (
                f"{self.output_path.name} ({sz})\n{self.output_path.parent}"
                if sz
                else f"{self.output_path.name}\n{self.output_path.parent}"
            )
        lbl_meta = QLabel(meta_txt, self)
        lbl_meta.setProperty("uiRole", "muted")
        lbl_meta.setWordWrap(True)
        lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(lbl_meta)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        row.addWidget(self.btn_close)

        self.btn_reveal = QPushButton("Show in Folder", self)
        self.btn_reveal.clicked.connect(lambda: _reveal_path(self.output_path))
        row.addWidget(self.btn_reveal)

        primary_label = "Open Folder" if self.export_format == "zip" else "Open in Browser"
        self.btn_open = QPushButton(primary_label, self)
        self.btn_open.setProperty("uiRole", "primary_btn")
        self.btn_open.setDefault(True)
        self.btn_open.clicked.connect(self._on_open_primary)
        row.addWidget(self.btn_open)
        lay.addLayout(row)

        try:
            from src.ui.win32_frame import apply_windows_dark_titlebar

            apply_windows_dark_titlebar(self, bool(tok.is_dark))
        except Exception:
            pass

    def _on_open_primary(self) -> None:
        if self.export_format == "folder":
            target = self.output_path / "index.html"
        elif self.export_format == "zip":
            target = self.output_path.parent
        else:
            target = self.output_path
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self.accept()


# ---------------------------------------------------------------------------
# Background QRunnable Workers
# ---------------------------------------------------------------------------


class _ThumbSignals(QObject):
    thumb_ready = Signal(int, str, object)  # (generation, path_key, QImage)
    finished = Signal(int)


class _WebGalleryThumbWorker(QRunnable):
    """Decodes upright preview thumbnails off the GUI thread (cloud-placeholder safe)."""

    def __init__(
        self,
        generation: int,
        paths: list[Path],
        cancel_flag: threading.Event,
        signals: _ThumbSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._generation = int(generation)
        self._paths = list(paths)
        self._cancel_flag = cancel_flag
        self._signals = signals

    @Slot()
    def run(self) -> None:
        from PIL import Image

        try:
            for src in self._paths:
                if self._cancel_flag.is_set():
                    break
                key = str(src)
                try:
                    st = os.stat(src, follow_symlinks=False)
                    if is_cloud_only_stat(st):
                        continue
                    im = decode_upright_srgb_pil(src)
                    w, h = im.size
                    if max(w, h) > _PREVIEW_THUMB_EDGE:
                        scale = _PREVIEW_THUMB_EDGE / float(max(w, h))
                        im = im.resize(
                            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                            Image.Resampling.LANCZOS,
                        )
                    qimg = _pil_to_qimage(im)
                    if self._cancel_flag.is_set():
                        break
                    self._signals.thumb_ready.emit(self._generation, key, qimg)
                except RuntimeError:
                    break
                except Exception:
                    continue
        finally:
            try:
                self._signals.finished.emit(self._generation)
            except RuntimeError:
                pass


class _ExportSignals(QObject):
    progress = Signal(int, int, int, str)  # (generation, done, total, msg)
    completed = Signal(int, str, int, int)  # (generation, out_path, exported, skipped)
    cancelled = Signal(int)
    failed = Signal(int, str)
    finished = Signal(int)


class _WebGalleryExportWorker(QRunnable):
    """Exports an offline HTML gallery off the GUI thread with cooperative cancellation."""

    def __init__(
        self,
        generation: int,
        photos: list[WebGalleryPhoto],
        output_path: Path,
        config: WebGalleryConfig,
        cancel_flag: threading.Event,
        signals: _ExportSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._generation = int(generation)
        self._photos = list(photos)
        self._output_path = Path(output_path)
        self._config = config
        self._cancel_flag = cancel_flag
        self._signals = signals

    @Slot()
    def run(self) -> None:
        stats: dict[str, int] = {}
        try:
            if self._cancel_flag.is_set():
                try:
                    self._signals.cancelled.emit(self._generation)
                except RuntimeError:
                    pass
                return
            out = export_web_gallery(
                self._photos,
                self._output_path,
                self._config,
                progress_cb=self._emit_progress,
                cancel_cb=self._cancel_flag.is_set,
                stats=stats,
            )
            if out is None or self._cancel_flag.is_set():
                try:
                    self._signals.cancelled.emit(self._generation)
                except RuntimeError:
                    pass
            else:
                try:
                    self._signals.completed.emit(
                        self._generation,
                        str(out),
                        int(stats.get("exported_count", 0)),
                        int(stats.get("skipped_count", 0)),
                    )
                except RuntimeError:
                    pass
        except Exception as exc:
            if not self._cancel_flag.is_set():
                try:
                    self._signals.failed.emit(self._generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            try:
                self._signals.finished.emit(self._generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, msg: str) -> None:
        try:
            self._signals.progress.emit(self._generation, int(done), int(total), str(msg))
        except RuntimeError:
            pass


# ---------------------------------------------------------------------------
# Live Native Qt Preview Canvas (Zero QWebEngineView)
# ---------------------------------------------------------------------------


class _WebGalleryPreviewCanvas(QWidget):
    """Lightweight QPainter live preview mirroring the exported HTML gallery."""

    photo_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._photos: list[WebGalleryPhoto] = []
        self._config = WebGalleryConfig(title="Photo Gallery")
        self._pixmaps: dict[str, QPixmap] = {}
        self._selected_index: int = 0
        self._card_rects: list[tuple[int, QRectF]] = []
        self._viewport_width: int = 900
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_state(
        self,
        photos: Sequence[WebGalleryPhoto],
        config: WebGalleryConfig,
        pixmaps: dict[str, QPixmap],
        selected_index: int,
    ) -> None:
        self._photos = list(photos)
        self._config = config
        self._pixmaps = pixmaps
        self._selected_index = int(selected_index)
        self._recompute_height()
        self.update()

    def set_viewport_width(self, width: int) -> None:
        w = max(360, int(width))
        if w != self._viewport_width:
            self._viewport_width = w
            self._recompute_height()
            self.update()

    def _photo_aspect(self, idx: int) -> float:
        p = self._photos[idx]
        pm = self._pixmaps.get(str(p.source_path))
        if pm is not None and not pm.isNull() and pm.height() > 0:
            return max(0.5, min(2.4, pm.width() / float(pm.height())))
        if p.width > 0 and p.height > 0:
            return max(0.5, min(2.4, p.width / float(p.height)))
        return 1.33

    def _photo_text_lines(self, p: WebGalleryPhoto) -> tuple[str, str]:
        cap = p.caption.strip() if self._config.show_captions else ""
        parts: list[str] = []
        if self._config.show_dates and p.date_label:
            parts.append(p.date_label.strip())
        if self._config.show_locations and p.location_label:
            parts.append(p.location_label.strip())
        if self._config.show_camera and p.camera_label:
            parts.append(p.camera_label.strip())
        return cap, " · ".join(x for x in parts if x)

    def _text_block_height(self, p: WebGalleryPhoto) -> float:
        cap, meta = self._photo_text_lines(p)
        if not cap and not meta:
            return 0.0
        h = 12.0
        if cap:
            h += 16.0
        if meta:
            h += 14.0
        return h

    def _compute_layout(self, total_w: float) -> tuple[list[tuple[int, QRectF, float]], float]:
        """Compute card rects ``(idx, full_card_rect, img_height)`` and total canvas height."""
        pad_x = max(18.0, min(42.0, total_w * 0.04))
        content_w = max(240.0, total_w - pad_x * 2.0)
        hero_h = max(175.0, min(275.0, total_w * 0.27))
        y_start = hero_h + 22.0

        if not self._photos:
            return [], y_start + 160.0

        layout = self._config.layout
        gap = 12.0 if content_w >= 540 else 9.0
        cards: list[tuple[int, QRectF, float]] = []

        if layout == "grid":
            cols = max(1, min(4, int((content_w + gap) // 215)))
            card_w = (content_w - gap * (cols - 1)) / cols
            img_h = card_w * 0.75
            y = y_start
            for row_start in range(0, len(self._photos), cols):
                row_slice = self._photos[row_start : row_start + cols]
                row_txt_h = max(self._text_block_height(p) for p in row_slice)
                row_h = img_h + row_txt_h
                for c_i, _p in enumerate(row_slice):
                    idx = row_start + c_i
                    x = pad_x + c_i * (card_w + gap)
                    cards.append((idx, QRectF(x, y, card_w, row_h), img_h))
                y += row_h + gap
            return cards, y + 36.0

        if layout == "mosaic":
            target_h = 165.0 if content_w < 680 else 195.0
            rows: list[tuple[list[tuple[int, float]], float, bool]] = []
            cur: list[tuple[int, float]] = []
            r_sum = 0.0
            for idx in range(len(self._photos)):
                ar = self._photo_aspect(idx)
                cur.append((idx, ar))
                r_sum += ar
                est_h = (content_w - gap * (len(cur) - 1)) / r_sum
                if est_h <= target_h:
                    rows.append((cur, r_sum, True))
                    cur = []
                    r_sum = 0.0
            if cur:
                rows.append((cur, r_sum, False))

            y = y_start
            for entries, ratio_sum, is_full in rows:
                avail = content_w - gap * (len(entries) - 1)
                row_img_h = max(100.0, min(target_h * 1.45, avail / ratio_sum)) if is_full else target_h
                row_txt_h = max(self._text_block_height(self._photos[i]) for i, _ in entries)
                x = pad_x
                for j, (idx, ar) in enumerate(entries):
                    cw = row_img_h * ar
                    if is_full and j == len(entries) - 1:
                        cw = max(40.0, (pad_x + content_w) - x)
                    cards.append((idx, QRectF(x, y, cw, row_img_h + row_txt_h), row_img_h))
                    x += cw + gap
                y += row_img_h + row_txt_h + gap
            return cards, y + 36.0

        # Default: balanced masonry waterfall
        cols = 4 if content_w >= 1040 else (3 if content_w >= 640 else (2 if content_w >= 380 else 1))
        card_w = (content_w - gap * (cols - 1)) / cols
        col_ys = [y_start] * cols
        for idx, photo in enumerate(self._photos):
            col = min(range(cols), key=lambda c: col_ys[c])
            ar = self._photo_aspect(idx)
            img_h = max(80.0, min(420.0, card_w / ar))
            txt_h = self._text_block_height(photo)
            ch = img_h + txt_h
            x = pad_x + col * (card_w + gap)
            cards.append((idx, QRectF(x, col_ys[col], card_w, ch), img_h))
            col_ys[col] += ch + gap
        return cards, max(col_ys) + 36.0

    def _recompute_height(self) -> None:
        _, total_h = self._compute_layout(float(self._viewport_width))
        self.setMinimumHeight(max(360, int(round(total_h))))
        self.setMaximumHeight(max(360, int(round(total_h))))

    def _draw_cover_pixmap(self, painter: QPainter, rect: QRectF, pm: QPixmap) -> None:
        if pm.isNull() or pm.width() <= 0 or pm.height() <= 0:
            return
        scale = max(rect.width() / pm.width(), rect.height() / pm.height())
        sw = rect.width() / scale
        sh = rect.height() / scale
        sx = (pm.width() - sw) * 0.5
        sy = (pm.height() - sh) * 0.35
        painter.drawPixmap(rect, pm, QRectF(sx, sy, sw, sh))

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        pal = WEB_GALLERY_THEME_META.get(self._config.theme, WEB_GALLERY_THEME_META["clean_light"])
        bg = QColor(pal["bg"])
        surface = QColor(pal["surface"])
        ink = QColor(pal["text"])
        muted = QColor(pal["muted"])
        border = QColor(pal["border"])
        accent = QColor(pal["accent"])

        w = float(self.width())
        h = float(self.height())
        painter.fillRect(QRectF(0, 0, w, h), bg)

        pad_x = max(18.0, min(42.0, w * 0.04))
        hero_h = max(175.0, min(275.0, w * 0.27))
        hero_rect = QRectF(0, 0, w, hero_h)

        # Hero Banner
        painter.fillRect(hero_rect, QColor("#151922"))
        if self._photos:
            cidx = max(0, min(len(self._photos) - 1, int(self._config.cover_index)))
            cover_pm = self._pixmaps.get(str(self._photos[cidx].source_path))
            if cover_pm is not None and not cover_pm.isNull():
                self._draw_cover_pixmap(painter, hero_rect, cover_pm)

        scrim = QLinearGradient(0, 0, 0, hero_h)
        scrim.setColorAt(0.0, QColor(10, 12, 18, 72))
        scrim.setColorAt(0.45, QColor(10, 12, 18, 48))
        scrim.setColorAt(1.0, QColor(10, 12, 18, 205))
        painter.fillRect(hero_rect, scrim)

        # Subtle reader toggle badge preview
        pill_rect = QRectF(w - 86.0, 14.0, 68.0, 24.0)
        painter.setPen(QPen(QColor(255, 255, 255, 78), 1.0))
        painter.setBrush(QColor(15, 17, 21, 130))
        painter.drawRoundedRect(pill_rect, 12.0, 12.0)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        toggle_txt = "Light" if self._config.theme == "dark_studio" else "Dark"
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, toggle_txt)

        # Hero typography
        text_w = max(180.0, w - pad_x * 2.0)
        title_txt = self._config.title.strip() or "Photo Gallery"
        title_font = QFont("Segoe UI", 22, QFont.Weight.Bold)
        painter.setFont(title_font)
        fm_t = QFontMetrics(title_font)
        title_elided = fm_t.elidedText(title_txt, Qt.TextElideMode.ElideRight, int(text_w))

        stats_parts: list[str] = []
        span = compute_date_span_label(self._photos)
        if span:
            stats_parts.append(span)
        n = len(self._photos)
        stats_parts.append("1 photo" if n == 1 else f"{n} photos")
        stats_txt = " · ".join(stats_parts)

        cur_y = hero_h - 24.0
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Medium))
        painter.setPen(QColor(255, 255, 255, 210))
        painter.drawText(QRectF(pad_x, cur_y - 16.0, text_w, 18.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, stats_txt)
        cur_y -= 24.0

        sub_txt = self._config.subtitle.strip()
        if sub_txt:
            sub_font = QFont("Segoe UI", 10)
            painter.setFont(sub_font)
            sub_elided = QFontMetrics(sub_font).elidedText(sub_txt, Qt.TextElideMode.ElideRight, int(text_w))
            painter.setPen(QColor(255, 255, 255, 230))
            painter.drawText(QRectF(pad_x, cur_y - 18.0, text_w, 20.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub_elided)
            cur_y -= 24.0

        painter.setFont(title_font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(QRectF(pad_x, cur_y - 32.0, text_w, 36.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title_elided)

        if not self._photos:
            painter.setPen(muted)
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(QRectF(pad_x, hero_h + 24.0, w - pad_x * 2.0, 120.0), Qt.AlignmentFlag.AlignCenter, "Add photos below to preview your web gallery.")
            self._card_rects = []
            painter.end()
            return

        # Cards
        layout_cards, _ = self._compute_layout(w)
        self._card_rects = [(idx, rect) for idx, rect, _ in layout_cards]
        cap_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        meta_font = QFont("Segoe UI", 8)
        fm_cap = QFontMetrics(cap_font)
        fm_meta = QFontMetrics(meta_font)

        for idx, rect, img_h in layout_cards:
            photo = self._photos[idx]
            clip = QPainterPath()
            clip.addRoundedRect(rect, 8.0, 8.0)

            painter.save()
            painter.setClipPath(clip)
            painter.fillRect(rect, surface)

            img_rect = QRectF(rect.x(), rect.y(), rect.width(), img_h)
            pm = self._pixmaps.get(str(photo.source_path))
            if pm is not None and not pm.isNull():
                self._draw_cover_pixmap(painter, img_rect, pm)
            else:
                painter.fillRect(img_rect, border)
                painter.setPen(muted)
                painter.setFont(meta_font)
                painter.drawText(img_rect, Qt.AlignmentFlag.AlignCenter, "Loading…")

            cap, meta = self._photo_text_lines(photo)
            if cap or meta:
                ty = img_rect.bottom() + 6.0
                tw = max(20.0, rect.width() - 18.0)
                if cap:
                    painter.setPen(ink)
                    painter.setFont(cap_font)
                    painter.drawText(
                        QRectF(rect.x() + 9.0, ty, tw, 15.0),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        fm_cap.elidedText(cap, Qt.TextElideMode.ElideRight, int(tw)),
                    )
                    ty += 16.0
                if meta:
                    painter.setPen(muted)
                    painter.setFont(meta_font)
                    painter.drawText(
                        QRectF(rect.x() + 9.0, ty, tw, 13.0),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        fm_meta.elidedText(meta, Qt.TextElideMode.ElideRight, int(tw)),
                    )
            painter.restore()

            is_sel = idx == self._selected_index
            pen = QPen(accent if is_sel else border, 2.0 if is_sel else 1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)

        painter.end()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for idx, rect in self._card_rects:
                if rect.contains(pos):
                    self.photo_clicked.emit(idx)
                    event.accept()
                    return
        super().mousePressEvent(event)


class _WebGalleryPreviewScroll(QScrollArea):
    """Scroll container that propagates viewport width to _WebGalleryPreviewCanvas."""

    def __init__(self, canvas: _WebGalleryPreviewCanvas, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self.setObjectName("WebGalleryPreviewScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(canvas)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        vp = self.viewport()
        if vp is not None:
            self._canvas.set_viewport_width(vp.width())


# ---------------------------------------------------------------------------
# Bottom Tray Photo Card (Click + Drag-Reorder + Cover ★ Badge)
# ---------------------------------------------------------------------------


class _TrayPhotoCard(QFrame):
    clicked = Signal(int)
    reordered = Signal(int, int)

    def __init__(
        self,
        index: int,
        pixmap: QPixmap | None,
        *,
        is_selected: bool,
        is_cover: bool,
        theme_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.index = int(index)
        self._pixmap = pixmap
        self._is_selected = bool(is_selected)
        self._is_cover = bool(is_cover)
        self._theme_name = theme_name
        self._drag_start: QPoint | None = None
        self.setFixedSize(76, 56)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        tok = get_theme_tokens(self._theme_name)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        clip = QPainterPath()
        clip.addRoundedRect(rect, 6.0, 6.0)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor(tok.bg_input))
        if self._pixmap is not None and not self._pixmap.isNull():
            pm = self._pixmap
            scale = max(rect.width() / pm.width(), rect.height() / pm.height())
            sw = rect.width() / scale
            sh = rect.height() / scale
            sx = (pm.width() - sw) * 0.5
            sy = (pm.height() - sh) * 0.4
            painter.drawPixmap(rect, pm, QRectF(sx, sy, sw, sh))
        else:
            painter.setPen(QColor(tok.text_secondary))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self.index + 1))

        if self._is_cover:
            badge_rect = QRectF(4.0, 4.0, 52.0, 16.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 210))
            painter.drawRoundedRect(badge_rect, 4.0, 4.0)
            painter.setPen(QColor("#FCD34D"))
            painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "Cover ★")
        painter.restore()

        painter.setPen(QPen(QColor(tok.accent if self._is_selected else tok.border_subtle), 2.0 if self._is_selected else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 6.0, 6.0)
        painter.end()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.pos()
            self.clicked.emit(self.index)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_start is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            if (event.pos() - self._drag_start).manhattanLength() >= 10:
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(_DRAG_MIME_TYPE, str(self.index).encode("ascii"))
                drag.setMimeData(mime)
                self._drag_start = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event: Any) -> None:
        if event.mimeData().hasFormat(_DRAG_MIME_TYPE):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: Any) -> None:
        if event.mimeData().hasFormat(_DRAG_MIME_TYPE):
            try:
                src_idx = int(bytes(event.mimeData().data(_DRAG_MIME_TYPE)).decode("ascii"))
            except (ValueError, UnicodeDecodeError):
                event.ignore()
                return
            if src_idx != self.index:
                self.reordered.emit(src_idx, self.index)
            event.acceptProposedAction()
            return
        event.ignore()


# ---------------------------------------------------------------------------
# Main Create Studio Workspace
# ---------------------------------------------------------------------------


class WebGalleryWorkspace(CreateWorkspaceBase):
    """Integrated Create Studio workspace for exporting offline HTML photo galleries."""

    workspace_id = "web_gallery"
    display_title = "Web Gallery"
    studio_title = "Web Gallery"
    tool_save_label = "Web Gallery"
    include_default_save_button = False
    close_button_label = "Close"

    def __init__(
        self,
        photos: Sequence[WebGalleryPhoto],
        *,
        initial_title: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._photos: list[WebGalleryPhoto] = list(photos)
        self._selected_index: int = 0
        self._cover_index: int = 0
        self._pixmaps: dict[str, QPixmap] = {}
        self._preview_temp_dirs: list[Path] = []
        self._tray_cards: list[_TrayPhotoCard] = []

        self._closed: bool = False
        self._busy: bool = False
        self._thumb_gen: int = 0
        self._thumb_cancel = threading.Event()
        self._thumb_worker: _WebGalleryThumbWorker | None = None
        self._thumb_signals = _ThumbSignals(self)
        self._thumb_signals.thumb_ready.connect(
            self._on_thumb_ready, Qt.ConnectionType.QueuedConnection
        )
        self._thumb_signals.finished.connect(
            self._on_thumb_finished, Qt.ConnectionType.QueuedConnection
        )

        self._export_gen: int = 0
        self._export_cancel = threading.Event()
        self._export_worker: _WebGalleryExportWorker | None = None
        self._export_progress: QProgressDialog | None = None
        self._export_is_preview: bool = False
        self._export_preview_dir: Path | None = None
        self._export_format_in_flight: str = "folder"
        self._export_signals = _ExportSignals(self)
        self._export_signals.progress.connect(
            self._on_export_progress, Qt.ConnectionType.QueuedConnection
        )
        self._export_signals.completed.connect(
            self._on_export_completed, Qt.ConnectionType.QueuedConnection
        )
        self._export_signals.cancelled.connect(
            self._on_export_cancelled, Qt.ConnectionType.QueuedConnection
        )
        self._export_signals.failed.connect(
            self._on_export_failed, Qt.ConnectionType.QueuedConnection
        )
        self._export_signals.finished.connect(
            self._on_export_finished, Qt.ConnectionType.QueuedConnection
        )

        self._default_title = suggest_gallery_title(self._photos, initial_title=initial_title)

        self._build_canvas_ui()
        self.build_inspector()
        self.build_tray_widget()
        self.apply_theme_mode("wlpg_aero")
        self._refresh_tip_visibility()
        self._rebuild_tray_cards()
        self._refresh_preview()
        self._kick_thumb_loader()

    # ------------------------------------------------------------------
    # CreateWorkspaceBase Contract
    # ------------------------------------------------------------------
    def inspector_widget(self) -> QWidget | None:
        return self._inspector_root

    def bottom_tray_widget(self) -> QWidget | None:
        return self._tray_root

    def tray_title(self) -> str:
        n = len(self._photos)
        return f"Web Gallery Photos ({n})"

    def ribbon_actions(self) -> list[RibbonActionSpec]:
        return [
            RibbonActionSpec(
                action_id="preview_browser",
                label="Preview in\nBrowser",
                icon_kind="export_html_story",
                tooltip="Build a quick temporary preview and open it in your web browser.",
                group="Preview",
                large=True,
            ),
            RibbonActionSpec(
                action_id="export_gallery",
                label="Export\nGallery…",
                icon_kind="save",
                tooltip="Export an offline HTML photo gallery as a Folder, ZIP archive, or Single HTML file.",
                group="Export",
                large=True,
            ),
        ]

    def ribbon_action_states(self) -> dict[str, dict[str, Any]]:
        can_run = bool(self._photos) and not self._busy
        return {
            "preview_browser": {"enabled": can_run},
            "export_gallery": {"enabled": can_run},
        }

    def handle_ribbon_action(self, action_id: str) -> None:
        if action_id == "preview_browser":
            self.preview_in_browser()
        elif action_id == "export_gallery":
            self.export_gallery()
        else:
            super().handle_ribbon_action(action_id)

    def current_config(self) -> WebGalleryConfig:
        title = self.txt_title.text().strip() or self._default_title or "Photo Gallery"
        return WebGalleryConfig(
            title=title,
            subtitle=self.txt_subtitle.text().strip(),
            cover_index=max(0, min(max(0, len(self._photos) - 1), self._cover_index)),
            theme=str(self.cmb_theme.currentData() or "clean_light"),
            layout=str(self.cmb_layout.currentData() or "masonry"),
            export_format=str(self.cmb_format.currentData() or "folder"),
            max_edge=int(self.cmb_max_edge.currentData() or 1600),
            jpeg_quality=86,
            show_captions=self.chk_show_captions.isChecked(),
            show_dates=self.chk_show_dates.isChecked(),
            show_locations=self.chk_show_locations.isChecked(),
            show_camera=self.chk_show_camera.isChecked(),
        )

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_canvas_ui(self) -> None:
        self.setObjectName("StudioCanvasRoot")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._preview_canvas = _WebGalleryPreviewCanvas(self)
        self._preview_canvas.photo_clicked.connect(self.select_photo)
        self._preview_scroll = _WebGalleryPreviewScroll(self._preview_canvas, self)
        lay.addWidget(self._preview_scroll, 1)

    def build_inspector(self) -> QWidget:
        self._inspector_root = QWidget()
        self._inspector_root.setObjectName("StudioInspectorRoot")
        self._inspector_root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root_lay = QVBoxLayout(self._inspector_root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        scroll = QScrollArea(self._inspector_root)
        scroll.setObjectName("StudioInspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("StudioInspectorScrollContent")
        vbox = QVBoxLayout(content)
        vbox.setContentsMargins(10, 8, 10, 12)
        vbox.setSpacing(4)

        # 1. Gallery Details
        grp_details = StudioCardGroup("Gallery Details", content)
        grp_details.add_widget(QLabel("Title:", grp_details))
        self.txt_title = QLineEdit(self._default_title, grp_details)
        self.txt_title.setPlaceholderText("Photo Gallery")
        self.txt_title.textChanged.connect(self._on_config_changed)
        grp_details.add_widget(self.txt_title)

        grp_details.add_widget(QLabel("Subtitle:", grp_details))
        self.txt_subtitle = QLineEdit(grp_details)
        self.txt_subtitle.setPlaceholderText("Optional short description")
        self.txt_subtitle.textChanged.connect(self._on_config_changed)
        grp_details.add_widget(self.txt_subtitle)

        self.chk_show_captions = QCheckBox("Show captions", grp_details)
        self.chk_show_captions.setChecked(True)
        self.chk_show_captions.toggled.connect(self._on_config_changed)
        grp_details.add_widget(self.chk_show_captions)

        self.chk_show_dates = QCheckBox("Show dates", grp_details)
        self.chk_show_dates.setChecked(True)
        self.chk_show_dates.toggled.connect(self._on_config_changed)
        grp_details.add_widget(self.chk_show_dates)

        self.chk_show_locations = QCheckBox("Show locations", grp_details)
        self.chk_show_locations.setChecked(True)
        self.chk_show_locations.toggled.connect(self._on_config_changed)
        grp_details.add_widget(self.chk_show_locations)

        self.chk_show_camera = QCheckBox("Show camera info", grp_details)
        self.chk_show_camera.setChecked(False)
        self.chk_show_camera.toggled.connect(self._on_config_changed)
        grp_details.add_widget(self.chk_show_camera)
        vbox.addWidget(grp_details)

        # 2. Theme & Layout
        grp_style = StudioCardGroup("Theme & Layout", content)
        grp_style.add_widget(QLabel("Theme:", grp_style))
        self.cmb_theme = configure_studio_combobox(QComboBox(grp_style))
        self.cmb_theme.addItem("Clean Light", "clean_light")
        self.cmb_theme.addItem("Warm Paper", "warm_paper")
        self.cmb_theme.addItem("Dark Studio", "dark_studio")
        self.cmb_theme.currentIndexChanged.connect(self._on_config_changed)
        grp_style.add_widget(self.cmb_theme)

        grp_style.add_widget(QLabel("Layout:", grp_style))
        self.cmb_layout = configure_studio_combobox(QComboBox(grp_style))
        self.cmb_layout.addItem("Masonry", "masonry")
        self.cmb_layout.addItem("Mosaic (Justified)", "mosaic")
        self.cmb_layout.addItem("Uniform Grid", "grid")
        self.cmb_layout.currentIndexChanged.connect(self._on_config_changed)
        grp_style.add_widget(self.cmb_layout)
        vbox.addWidget(grp_style)

        # 3. Export Settings
        grp_export = StudioCardGroup("Export Settings", content, show_divider=False)
        grp_export.add_widget(QLabel("Format:", grp_export))
        self.cmb_format = configure_studio_combobox(QComboBox(grp_export))
        self.cmb_format.addItem("Web Folder (index.html + images)", "folder")
        self.cmb_format.addItem("ZIP Archive (.zip)", "zip")
        self.cmb_format.addItem("Single HTML File (.html)", "single_html")
        self.cmb_format.currentIndexChanged.connect(self._on_format_changed)
        grp_export.add_widget(self.cmb_format)

        self.lbl_single_html_tip = QLabel(
            "Tip: For large galleries, Web Folder or ZIP loads faster and creates smaller files.",
            grp_export,
        )
        self.lbl_single_html_tip.setProperty("uiRole", "muted")
        self.lbl_single_html_tip.setWordWrap(True)
        self.lbl_single_html_tip.setVisible(False)
        grp_export.add_widget(self.lbl_single_html_tip)

        grp_export.add_widget(QLabel("Photo Size:", grp_export))
        self.cmb_max_edge = configure_studio_combobox(QComboBox(grp_export))
        self.cmb_max_edge.addItem("1200 px (Compact)", 1200)
        self.cmb_max_edge.addItem("1600 px (Sharing)", 1600)
        self.cmb_max_edge.addItem("2400 px (HD)", 2400)
        self.cmb_max_edge.setCurrentIndex(1)
        self.cmb_max_edge.currentIndexChanged.connect(self._on_config_changed)
        grp_export.add_widget(self.cmb_max_edge)
        vbox.addWidget(grp_export)

        vbox.addStretch(1)
        scroll.setWidget(content)
        root_lay.addWidget(scroll, 1)
        return self._inspector_root

    def build_tray_widget(self) -> QWidget:
        self._tray_root = QFrame()
        self._tray_root.setObjectName("StudioTrayRoot")
        self._tray_root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._tray_root.setFixedHeight(78)

        lay = QHBoxLayout(self._tray_root)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)

        self._tray_scroll = _HorizontalWheelScrollArea(self._tray_root)
        self._tray_scroll.setObjectName("StudioTrayScroll")
        self._tray_scroll.setWidgetResizable(True)
        self._tray_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tray_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tray_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._tray_host = QWidget()
        self._tray_host.setObjectName("StudioTrayHost")
        self._tray_hbox = QHBoxLayout(self._tray_host)
        self._tray_hbox.setContentsMargins(2, 2, 2, 2)
        self._tray_hbox.setSpacing(6)
        self._tray_hbox.addStretch(1)
        self._tray_scroll.setWidget(self._tray_host)
        lay.addWidget(self._tray_scroll, 1)

        self.btn_move_left = QPushButton("◀", self._tray_root)
        self.btn_move_left.setFixedSize(28, 28)
        self.btn_move_left.setToolTip("Move selected photo earlier")
        self.btn_move_left.clicked.connect(
            lambda: self.move_photo(self._selected_index, self._selected_index - 1)
        )
        lay.addWidget(self.btn_move_left)

        self.btn_move_right = QPushButton("▶", self._tray_root)
        self.btn_move_right.setFixedSize(28, 28)
        self.btn_move_right.setToolTip("Move selected photo later")
        self.btn_move_right.clicked.connect(
            lambda: self.move_photo(self._selected_index, self._selected_index + 1)
        )
        lay.addWidget(self.btn_move_right)

        self.btn_set_cover = QPushButton("Set as Cover", self._tray_root)
        self.btn_set_cover.setFixedHeight(28)
        self.btn_set_cover.setToolTip("Use the selected photo as the gallery cover banner")
        self.btn_set_cover.clicked.connect(lambda: self.set_cover_index(self._selected_index))
        lay.addWidget(self.btn_set_cover)

        self.btn_remove = QPushButton("Remove", self._tray_root)
        self.btn_remove.setFixedHeight(28)
        self.btn_remove.setToolTip("Remove the selected photo from this gallery")
        self.btn_remove.clicked.connect(lambda: self.remove_photo(self._selected_index))
        lay.addWidget(self.btn_remove)

        self.btn_add_photos = QPushButton("+ Add Photos…", self._tray_root)
        self.btn_add_photos.setFixedHeight(28)
        self.btn_add_photos.setToolTip("Add more local photos to this gallery")
        self.btn_add_photos.clicked.connect(self._on_add_photos_clicked)
        lay.addWidget(self.btn_add_photos)
        return self._tray_root

    # ------------------------------------------------------------------
    # Theme Styling (Strictly Scoped Across All 4 Themes)
    # ------------------------------------------------------------------
    def apply_theme_mode(self, theme_name: str) -> None:
        super().apply_theme_mode(theme_name)
        tok = get_theme_tokens(self._theme_name)
        extra_input = f"""
            QWidget#StudioInspectorRoot QLineEdit {{
                background-color: {tok.bg_input};
                color: {tok.text_primary};
                border: 1px solid {tok.border_subtle};
                border-radius: 4px;
                padding: 4px 8px;
                min-height: 22px;
            }}
            QWidget#StudioInspectorRoot QLineEdit:focus {{
                border-color: {tok.accent};
            }}
        """
        panel_qss = build_studio_panel_qss(self._theme_name) + extra_input
        self._inspector_root.setStyleSheet(panel_qss)
        self._tray_root.setStyleSheet(panel_qss)
        self.setStyleSheet(
            f"QWidget#StudioCanvasRoot {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            f"QScrollArea#WebGalleryPreviewScroll {{ background-color: {tok.bg_surface}; border: none; }}"
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark)
        )
        self._rebuild_tray_cards()
        self._preview_canvas.update()

    # ------------------------------------------------------------------
    # Photo Management & Live Preview
    # ------------------------------------------------------------------
    def select_photo(self, index: int) -> None:
        if not self._photos:
            self._selected_index = 0
            return
        self._selected_index = max(0, min(len(self._photos) - 1, int(index)))
        self._sync_tray_selection()
        self._refresh_preview()

    def set_cover_index(self, index: int) -> None:
        if not self._photos:
            return
        self._cover_index = max(0, min(len(self._photos) - 1, int(index)))
        self._rebuild_tray_cards()
        self._refresh_preview()

    def move_photo(self, src_idx: int, dst_idx: int) -> None:
        n = len(self._photos)
        if n <= 1 or src_idx == dst_idx or not (0 <= src_idx < n) or not (0 <= dst_idx < n):
            return
        item = self._photos.pop(src_idx)
        self._photos.insert(dst_idx, item)
        if self._cover_index == src_idx:
            self._cover_index = dst_idx
        elif src_idx < self._cover_index <= dst_idx:
            self._cover_index -= 1
        elif dst_idx <= self._cover_index < src_idx:
            self._cover_index += 1
        self._selected_index = dst_idx
        self._rebuild_tray_cards()
        self._refresh_preview()

    def remove_photo(self, index: int) -> None:
        if not self._photos or not (0 <= index < len(self._photos)):
            return
        self._photos.pop(index)
        if not self._photos:
            self._selected_index = 0
            self._cover_index = 0
        else:
            if self._cover_index == index:
                self._cover_index = 0
            elif self._cover_index > index:
                self._cover_index -= 1
            self._selected_index = min(self._selected_index, len(self._photos) - 1)
        self._refresh_tip_visibility()
        self._rebuild_tray_cards()
        self._refresh_preview()
        self.ribbon_state_changed.emit()

    def add_photos_from_paths(self, paths: Sequence[Path | str]) -> int:
        existing = {str(p.source_path) for p in self._photos}
        added = 0
        new_paths: list[Path] = []
        for raw in paths:
            p = Path(raw)
            if str(p) in existing:
                continue
            existing.add(str(p))
            self._photos.append(
                WebGalleryPhoto(
                    media_id=None,
                    source_path=p,
                    filename=p.name,
                )
            )
            new_paths.append(p)
            added += 1
        if added:
            self._refresh_tip_visibility()
            self._rebuild_tray_cards()
            self._refresh_preview()
            self._kick_thumb_loader(new_paths)
            self.ribbon_state_changed.emit()
        return added

    def _on_add_photos_clicked(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Photos to Web Gallery",
            str(_default_export_dir()),
            "Images (*.jpg *.jpeg *.png *.webp *.heic *.heif *.avif *.jxl *.tif *.tiff *.bmp *.gif *.dng *.cr2 *.cr3 *.nef *.arw *.raf *.orf *.rw2);;All Files (*.*)",
        )
        if files:
            self.add_photos_from_paths(files)

    def _refresh_tip_visibility(self) -> None:
        fmt = str(self.cmb_format.currentData() or "folder")
        show_tip = fmt == "single_html" and len(self._photos) > _LARGE_SINGLE_HTML_THRESHOLD
        self.lbl_single_html_tip.setVisible(show_tip)

    def _on_format_changed(self, _index: int = 0) -> None:
        self._refresh_tip_visibility()
        self._on_config_changed()

    def _on_config_changed(self, *_args: Any) -> None:
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        has_photos = bool(self._photos)
        self.btn_move_left.setEnabled(has_photos and self._selected_index > 0)
        self.btn_move_right.setEnabled(has_photos and self._selected_index < len(self._photos) - 1)
        self.btn_set_cover.setEnabled(has_photos and self._selected_index != self._cover_index)
        self.btn_remove.setEnabled(has_photos)
        self._preview_canvas.set_state(
            self._photos,
            self.current_config(),
            self._pixmaps,
            self._selected_index,
        )

    def _sync_tray_selection(self) -> None:
        self._rebuild_tray_cards()

    def _rebuild_tray_cards(self) -> None:
        while self._tray_hbox.count():
            item = self._tray_hbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._tray_cards.clear()

        for idx, photo in enumerate(self._photos):
            pm = self._pixmaps.get(str(photo.source_path))
            card = _TrayPhotoCard(
                idx,
                pm,
                is_selected=(idx == self._selected_index),
                is_cover=(idx == self._cover_index),
                theme_name=self._theme_name,
                parent=self._tray_host,
            )
            card.setToolTip(photo.caption or photo.filename)
            card.clicked.connect(self.select_photo)
            card.reordered.connect(self.move_photo)
            self._tray_cards.append(card)
            self._tray_hbox.addWidget(card)
        self._tray_hbox.addStretch(1)

    # ------------------------------------------------------------------
    # Background Thumbnail Decoding
    # ------------------------------------------------------------------
    def _kick_thumb_loader(self, subset: list[Path] | None = None) -> None:
        if self._closed:
            return
        pending = (
            [p for p in subset if str(p) not in self._pixmaps]
            if subset is not None
            else [p.source_path for p in self._photos if str(p.source_path) not in self._pixmaps]
        )
        if not pending:
            return
        self._thumb_gen += 1
        self._thumb_cancel = threading.Event()
        worker = _WebGalleryThumbWorker(
            self._thumb_gen, pending, self._thumb_cancel, self._thumb_signals
        )
        self._thumb_worker = worker
        QThreadPool.globalInstance().start(worker)

    @Slot(int, str, object)
    def _on_thumb_ready(self, gen: int, path_key: str, qimg: object) -> None:
        if self._closed or gen != self._thumb_gen or not isinstance(qimg, QImage):
            return
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            return
        self._pixmaps[path_key] = pm
        for idx, photo in enumerate(self._photos):
            if str(photo.source_path) == path_key and idx < len(self._tray_cards):
                card = self._tray_cards[idx]
                card._pixmap = pm
                card.update()
        self._preview_canvas.update()

    @Slot(int)
    def _on_thumb_finished(self, gen: int) -> None:
        if gen == self._thumb_gen:
            self._thumb_worker = None

    # ------------------------------------------------------------------
    # Preview in Browser & Atomic Export
    # ------------------------------------------------------------------
    def preview_in_browser(self) -> None:
        if self._busy or not self._photos:
            return
        cfg = self.current_config()
        stage_root = Path(tempfile.mkdtemp(prefix="epg_webgal_preview_"))
        self._preview_temp_dirs.append(stage_root)
        preview_cfg = WebGalleryConfig(
            title=cfg.title,
            subtitle=cfg.subtitle,
            cover_index=cfg.cover_index,
            theme=cfg.theme,
            layout=cfg.layout,
            export_format="folder",
            max_edge=min(cfg.max_edge, 1200),
            jpeg_quality=82,
            show_captions=cfg.show_captions,
            show_dates=cfg.show_dates,
            show_locations=cfg.show_locations,
            show_camera=cfg.show_camera,
        )
        self._start_export_worker(
            output_path=stage_root / "gallery",
            config=preview_cfg,
            is_preview=True,
            preview_root=stage_root,
        )

    def export_gallery(self) -> None:
        if self._busy or not self._photos:
            return
        cfg = self.current_config()
        default_dir = _default_export_dir()
        stem = sanitize_gallery_stem(cfg.title)

        if cfg.export_format == "folder":
            chosen = QFileDialog.getExistingDirectory(
                self,
                "Choose Folder for Web Gallery",
                str(default_dir),
            )
            if not chosen:
                return
            parent_dir = Path(chosen)
            _remember_export_dir(parent_dir)
            out_path = parent_dir / stem
        elif cfg.export_format == "zip":
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Web Gallery as ZIP",
                str(default_dir / f"{stem}.zip"),
                "ZIP Archive (*.zip);;All Files (*.*)",
            )
            if not chosen:
                return
            out_path = Path(chosen)
            if out_path.suffix.lower() != ".zip":
                out_path = out_path.with_suffix(".zip")
            _remember_export_dir(out_path.parent)
        else:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Web Gallery as Single HTML File",
                str(default_dir / f"{stem}.html"),
                "HTML File (*.html *.htm);;All Files (*.*)",
            )
            if not chosen:
                return
            out_path = Path(chosen)
            if out_path.suffix.lower() not in (".html", ".htm"):
                out_path = out_path.with_suffix(".html")
            _remember_export_dir(out_path.parent)

        self._start_export_worker(
            output_path=out_path,
            config=cfg,
            is_preview=False,
            preview_root=None,
        )

    def _start_export_worker(
        self,
        *,
        output_path: Path,
        config: WebGalleryConfig,
        is_preview: bool,
        preview_root: Path | None,
    ) -> None:
        self._busy = True
        self._export_gen += 1
        self._export_cancel = threading.Event()
        self._export_is_preview = bool(is_preview)
        self._export_preview_dir = preview_root
        self._export_format_in_flight = config.export_format
        self.ribbon_state_changed.emit()

        label = "Building browser preview…" if is_preview else "Exporting Web Gallery…"
        prog = QProgressDialog(label, "Cancel", 0, max(1, len(self._photos)), self)
        prog.setWindowTitle("Web Gallery")
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(0)
        prog.setAutoClose(False)
        prog.setAutoReset(False)
        prog.canceled.connect(self._export_cancel.set)
        _style_progress_dialog(prog, self._theme_name)
        prog.show()
        self._export_progress = prog

        worker = _WebGalleryExportWorker(
            self._export_gen,
            list(self._photos),
            output_path,
            config,
            self._export_cancel,
            self._export_signals,
        )
        self._export_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _close_progress_dialog(self) -> None:
        prog = self._export_progress
        self._export_progress = None
        if prog is not None:
            try:
                prog.canceled.disconnect()
            except Exception:
                pass
            prog.close()
            prog.deleteLater()

    @Slot(int, int, int, str)
    def _on_export_progress(self, gen: int, done: int, total: int, msg: str) -> None:
        if self._closed or gen != self._export_gen:
            return
        if self._export_progress is not None:
            self._export_progress.setMaximum(max(1, total))
            self._export_progress.setValue(min(done, max(1, total)))
            if msg:
                self._export_progress.setLabelText(msg)

    @Slot(int, str, int, int)
    def _on_export_completed(self, gen: int, out_str: str, exported: int, skipped: int) -> None:
        if self._closed or gen != self._export_gen:
            return
        self._close_progress_dialog()
        out_path = Path(out_str)
        if self._export_is_preview:
            index_file = out_path / "index.html"
            if index_file.is_file():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(index_file)))
            self.status_message.emit(f"Opened Web Gallery preview ({exported} photos).", 4000)
            return

        dlg = _WebGalleryCompleteDialog(
            out_path,
            export_format=self._export_format_in_flight,
            exported_count=exported,
            skipped_count=skipped,
            theme_name=self._theme_name,
            parent=self,
        )
        dlg.exec()
        self.status_message.emit(f"Exported Web Gallery: {out_path.name}", 5000)

    @Slot(int)
    def _on_export_cancelled(self, gen: int) -> None:
        if gen != self._export_gen:
            return
        self._close_progress_dialog()
        if self._export_preview_dir is not None and self._export_preview_dir.exists():
            shutil.rmtree(self._export_preview_dir, ignore_errors=True)
            if self._export_preview_dir in self._preview_temp_dirs:
                self._preview_temp_dirs.remove(self._export_preview_dir)
        self.status_message.emit("Web Gallery export cancelled.", 3000)

    @Slot(int, str)
    def _on_export_failed(self, gen: int, err: str) -> None:
        if self._closed or gen != self._export_gen:
            return
        self._close_progress_dialog()
        if self._export_preview_dir is not None and self._export_preview_dir.exists():
            shutil.rmtree(self._export_preview_dir, ignore_errors=True)
            if self._export_preview_dir in self._preview_temp_dirs:
                self._preview_temp_dirs.remove(self._export_preview_dir)
        QMessageBox.warning(self, "Web Gallery", f"Could not export web gallery:\n{err}")

    @Slot(int)
    def _on_export_finished(self, gen: int) -> None:
        if gen == self._export_gen:
            self._busy = False
            self._export_worker = None
            self._export_preview_dir = None
            self._close_progress_dialog()
            self.ribbon_state_changed.emit()

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    def cleanup(self) -> None:
        self._closed = True
        self._thumb_cancel.set()
        self._export_cancel.set()
        self._close_progress_dialog()
        for tmp_dir in list(self._preview_temp_dirs):
            try:
                if tmp_dir.exists():
                    shutil.rmtree(tmp_dir, ignore_errors=True)
            except Exception:
                pass
        self._preview_temp_dirs.clear()
        super().cleanup()
