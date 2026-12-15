"""
Integrated Create -> Year in Review Studio Workspace & Fullscreen Story Slideshow.

- Inherits CreateWorkspaceBase (center live slide preview, scrollable right inspector,
  bottom slide thumbnail strip, and contextual Ribbon actions).
- All stats queries, slide renders, and batch exports run off the GUI thread via
  module-level QRunnables (setAutoDelete(False), QueuedConnection, zero off-thread QPixmap).
- Styled across all 4 themes via ThemeTokens and build_studio_panel_qss().
"""
from __future__ import annotations

import logging
import os
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from PIL import Image
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.year_in_review import (
    SlideSpec,
    YearInReviewReport,
    build_slide_specs,
    build_year_in_review,
    get_available_review_years,
)
from src.imaging.year_in_review_renderer import (
    REVIEW_ASPECTS,
    REVIEW_PALETTES,
    SlideImageResolver,
    export_review_slides,
    render_review_slide,
)
from src.ui.create_studio.base import CreateWorkspaceBase, RibbonActionSpec
from src.ui.create_studio.shared_widgets import StudioCardGroup, build_studio_panel_qss
from src.ui.theme_tokens import get_theme_tokens

logger = logging.getLogger(__name__)


def _pil_to_qimage(img: Image.Image) -> QImage:
    """Convert a PIL Image to an owned QImage (safe on worker threads; never creates QPixmap)."""
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return qimg.copy()


def _atomic_save_pil_image(img: Image.Image, target_path: Path) -> Path:
    """Write a PIL Image atomically via temp file + os.replace()."""
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    ext = target_path.suffix.lower()
    pil_fmt = "JPEG" if ext in (".jpg", ".jpeg") else "PNG"
    fd, tmp_name = tempfile.mkstemp(prefix=".epg_yir_", suffix=target_path.suffix or ".png", dir=str(target_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        save_kw: dict[str, Any] = {"quality": 92} if pil_fmt == "JPEG" else {"optimize": True}
        img.convert("RGB").save(tmp_path, format=pil_fmt, **save_kw)
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target_path


# ---------------------------------------------------------------------------
# Module-level background QRunnables (zero QPixmap off GUI thread)
# ---------------------------------------------------------------------------

class _ReviewStatsSignals(QObject):
    ready = Signal(int, object, list)   # (generation, YearInReviewReport, list[int] years)
    failed = Signal(int, str)
    finished = Signal(int)


class _ReviewStatsWorker(QRunnable):
    """Builds YearInReviewReport (and optional year list) on a background thread."""

    def __init__(
        self,
        repo: Any,
        generation: int,
        year: int | None,
        *,
        include_private: bool,
        exclude_docs_screenshots: bool,
        highlight_seed: int,
        fetch_years: bool,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.repo = repo
        self.generation = int(generation)
        self.year = year
        self.include_private = bool(include_private)
        self.exclude_docs_screenshots = bool(exclude_docs_screenshots)
        self.highlight_seed = int(highlight_seed)
        self.fetch_years = bool(fetch_years)
        self.cancel_flag = cancel_flag
        self.signals = _ReviewStatsSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            years: list[int] = []
            target_year = self.year
            if self.fetch_years:
                years = get_available_review_years(self.repo, include_private=self.include_private)
                if target_year is None and years:
                    target_year = years[0]
            if self.cancel_flag.is_set():
                return
            report = build_year_in_review(
                self.repo,
                year=target_year,
                include_private=self.include_private,
                exclude_docs_screenshots=self.exclude_docs_screenshots,
                highlight_seed=self.highlight_seed,
            )
            if not self.cancel_flag.is_set():
                try:
                    self.signals.ready.emit(self.generation, report, years)
                except RuntimeError:
                    pass
        except Exception as exc:
            logger.debug("YearInReview stats worker failed: %s", exc)
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


class _SlidePreviewSignals(QObject):
    rendered = Signal(int, tuple, str, object)  # (generation, cache_key, slide_id, QImage)
    finished = Signal(int)


class _SlidePreviewWorker(QRunnable):
    """Renders one or more preview slides into QImage off-thread."""

    def __init__(
        self,
        generation: int,
        report: YearInReviewReport,
        repo: Any,
        slide_ids: list[str],
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        exclude_docs: bool,
        highlight_seed: int,
        preview: bool = True,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.report = report
        self.repo = repo
        self.slide_ids = list(slide_ids)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.exclude_docs = bool(exclude_docs)
        self.highlight_seed = int(highlight_seed)
        self.preview = bool(preview)
        self.cancel_flag = cancel_flag
        self.signals = _SlidePreviewSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set() or not self.slide_ids:
                return
            resolver = SlideImageResolver(self.repo, self.report)
            for sid in self.slide_ids:
                if self.cancel_flag.is_set():
                    return
                pil_img = render_review_slide(
                    self.report,
                    sid,
                    resolver=resolver,
                    repo=self.repo,
                    palette_id=self.palette_id,
                    aspect_id=self.aspect_id,
                    preview=self.preview,
                    privacy_mode=self.privacy_mode,
                )
                if self.cancel_flag.is_set():
                    return
                qimg = _pil_to_qimage(pil_img)
                key = (
                    self.report.year,
                    self.aspect_id,
                    self.palette_id,
                    self.privacy_mode,
                    self.exclude_docs,
                    self.highlight_seed,
                    sid,
                )
                try:
                    self.signals.rendered.emit(self.generation, key, sid, qimg)
                except RuntimeError:
                    return
        except Exception as exc:
            logger.debug("Slide preview render failed: %s", exc)
        finally:
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


class _SlideSingleExportSignals(QObject):
    completed = Signal(int, str)
    failed = Signal(int, str)
    finished = Signal(int)


class _SlideSingleExportWorker(QRunnable):
    """Renders and atomically writes a single full-res slide off-thread."""

    def __init__(
        self,
        generation: int,
        report: YearInReviewReport,
        repo: Any,
        slide_id: str,
        target_path: Path,
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.report = report
        self.repo = repo
        self.slide_id = slide_id
        self.target_path = Path(target_path)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.cancel_flag = cancel_flag
        self.signals = _SlideSingleExportSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            img = render_review_slide(
                self.report,
                self.slide_id,
                repo=self.repo,
                palette_id=self.palette_id,
                aspect_id=self.aspect_id,
                preview=False,
                privacy_mode=self.privacy_mode,
            )
            if self.cancel_flag.is_set():
                return
            out = _atomic_save_pil_image(img, self.target_path)
            try:
                self.signals.completed.emit(self.generation, str(out))
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.signals.failed.emit(self.generation, str(exc))
            except RuntimeError:
                pass
        finally:
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


class _SlideBatchExportSignals(QObject):
    progress = Signal(int, int, int, str)  # (generation, done, total, slide_id)
    completed = Signal(int, list)          # (generation, list[str] paths)
    failed = Signal(int, str)
    finished = Signal(int)


class _SlideBatchExportWorker(QRunnable):
    """Exports checked Year in Review slides as numbered image files off-thread."""

    def __init__(
        self,
        generation: int,
        report: YearInReviewReport,
        repo: Any,
        output_dir: Path,
        slide_ids: list[str],
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.report = report
        self.repo = repo
        self.output_dir = Path(output_dir)
        self.slide_ids = list(slide_ids)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.cancel_flag = cancel_flag
        self.signals = _SlideBatchExportSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            written = export_review_slides(
                self.report,
                self.output_dir,
                repo=self.repo,
                aspect=self.aspect_id,
                palette=self.palette_id,
                privacy_mode=self.privacy_mode,
                slide_ids=self.slide_ids,
                file_format="png",
                progress_cb=lambda done, total, sid: self._emit_progress(done, total, sid),
                cancel_cb=self.cancel_flag.is_set,
            )
            if not self.cancel_flag.is_set():
                try:
                    self.signals.completed.emit(self.generation, written)
                except RuntimeError:
                    pass
        except Exception as exc:
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, sid: str) -> None:
        try:
            self.signals.progress.emit(self.generation, int(done), int(total), str(sid))
        except RuntimeError:
            pass


# ---------------------------------------------------------------------------
# Fullscreen Story Slideshow Dialog
# ---------------------------------------------------------------------------

class YearInReviewSlideshowDialog(QDialog):
    """Frameless fullscreen story slideshow with cross-fade, pre-rendering, and HUD."""

    def __init__(
        self,
        report: YearInReviewReport,
        repo: Any,
        slides: list[SlideSpec],
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        start_index: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setModal(True)
        self.setMouseTracking(True)

        self.report = report
        self.repo = repo
        self.slides = list(slides)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.current_index = max(0, min(len(self.slides) - 1, int(start_index))) if self.slides else 0
        self.is_paused: bool = False

        self._qimg_cache: dict[str, QImage] = {}
        self._curr_pixmap: QPixmap = QPixmap()
        self._prev_pixmap: QPixmap = QPixmap()
        self._fade_alpha: float = 1.0
        self._gen: int = 0
        self._active_workers: dict[int, tuple[_SlidePreviewWorker, threading.Event]] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)

        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(350)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(self._on_fade_tick)

        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(5500)
        self._auto_timer.timeout.connect(self._on_auto_advance)

        self._hud_hide_timer = QTimer(self)
        self._hud_hide_timer.setSingleShot(True)
        self._hud_hide_timer.setInterval(2600)
        self._hud_hide_timer.timeout.connect(self._hide_hud)

        self._build_hud()
        self._auto_timer.start()
        self._hud_hide_timer.start()
        self._load_current_slide(animate=False)

    def _build_hud(self) -> None:
        self.hud_bar = QFrame(self)
        self.hud_bar.setStyleSheet(
            "QFrame { background-color: rgba(15, 23, 42, 200); border: 1px solid rgba(148, 163, 184, 90); border-radius: 18px; }"
            "QLabel { color: #F8FAFC; background: transparent; border: none; font-family: 'Segoe UI'; font-size: 9.5pt; font-weight: 600; }"
            "QPushButton { background-color: rgba(30, 41, 59, 210); color: #F8FAFC; border: 1px solid rgba(148, 163, 184, 90); border-radius: 12px; padding: 4px 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #2563EB; border-color: #60A5FA; }"
        )
        h = QHBoxLayout(self.hud_bar)
        h.setContentsMargins(14, 6, 14, 6)
        h.setSpacing(10)

        self.btn_prev = QPushButton("‹ Prev", self.hud_bar)
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        h.addWidget(self.btn_prev)

        self.btn_play_pause = QPushButton("Pause", self.hud_bar)
        self.btn_play_pause.clicked.connect(self.toggle_pause)
        h.addWidget(self.btn_play_pause)

        self.btn_next = QPushButton("Next ›", self.hud_bar)
        self.btn_next.clicked.connect(lambda: self.step(1))
        h.addWidget(self.btn_next)

        self.lbl_hud_info = QLabel("", self.hud_bar)
        h.addWidget(self.lbl_hud_info)

        self.btn_close = QPushButton("Close (Esc)", self.hud_bar)
        self.btn_close.clicked.connect(self.close)
        h.addWidget(self.btn_close)

        self.hud_bar.adjustSize()

    def _position_hud(self) -> None:
        self.hud_bar.adjustSize()
        w = self.hud_bar.width()
        h = self.hud_bar.height()
        self.hud_bar.move(max(12, (self.width() - w) // 2), max(12, self.height() - h - 24))
        self.hud_bar.raise_()

    def _show_hud(self) -> None:
        self._position_hud()
        self.hud_bar.show()
        self._hud_hide_timer.start()

    def _hide_hud(self) -> None:
        if not self.is_paused:
            self.hud_bar.hide()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._position_hud()

    def mouseMoveEvent(self, event: Any) -> None:
        self._show_hud()
        super().mouseMoveEvent(event)

    def _on_fade_tick(self, val: Any) -> None:
        self._fade_alpha = float(val)
        self.update()

    def _on_auto_advance(self) -> None:
        if not self.is_paused and len(self.slides) > 1:
            self.step(1)

    def toggle_pause(self) -> None:
        self.is_paused = not self.is_paused
        self.btn_play_pause.setText("Play" if self.is_paused else "Pause")
        if self.is_paused:
            self._auto_timer.stop()
            self._show_hud()
        else:
            self._auto_timer.start()
            self._hud_hide_timer.start()

    def step(self, delta: int) -> None:
        if not self.slides:
            return
        self.current_index = (self.current_index + delta) % len(self.slides)
        if not self.is_paused:
            self._auto_timer.start()
        self._load_current_slide(animate=True)

    def _load_current_slide(self, *, animate: bool) -> None:
        if not self.slides:
            return
        spec = self.slides[self.current_index]
        self.lbl_hud_info.setText(f"{self.current_index + 1} / {len(self.slides)} — {spec.title}")
        self._position_hud()

        qimg = self._qimg_cache.get(spec.slide_id)
        if qimg is not None and not qimg.isNull():
            self._apply_slide_qimage(qimg, animate=animate)
            self._prefetch_next_slide()
        else:
            self._request_slides([spec.slide_id], prefetch_next=True, animate=animate)

    def _apply_slide_qimage(self, qimg: QImage, *, animate: bool) -> None:
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            return
        self._prev_pixmap = self._curr_pixmap
        self._curr_pixmap = pm
        if animate and not self._prev_pixmap.isNull():
            self._fade_anim.stop()
            self._fade_alpha = 0.0
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self._fade_alpha = 1.0
            self.update()

    def _prefetch_next_slide(self) -> None:
        if len(self.slides) <= 1:
            return
        nxt = self.slides[(self.current_index + 1) % len(self.slides)].slide_id
        if nxt not in self._qimg_cache:
            self._request_slides([nxt], prefetch_next=False, animate=False)

    def _request_slides(self, slide_ids: list[str], *, prefetch_next: bool, animate: bool) -> None:
        self._gen += 1
        gen = self._gen
        cancel_flag = threading.Event()
        worker = _SlidePreviewWorker(
            gen,
            self.report,
            self.repo,
            slide_ids,
            aspect_id=self.aspect_id,
            palette_id=self.palette_id,
            privacy_mode=self.privacy_mode,
            exclude_docs=self.report.exclude_docs_screenshots,
            highlight_seed=self.report.highlight_seed,
            preview=False,
            cancel_flag=cancel_flag,
        )
        worker.signals.rendered.connect(
            lambda g, _k, sid, qi, p_nxt=prefetch_next, anim=animate: self._on_slide_rendered(g, sid, qi, p_nxt, anim),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.finished.connect(
            self._on_worker_finished, Qt.ConnectionType.QueuedConnection
        )
        self._active_workers[gen] = (worker, cancel_flag)
        self._pool.start(worker)

    def _on_slide_rendered(
        self,
        generation: int,
        slide_id: str,
        qimg: QImage,
        prefetch_next: bool,
        animate: bool,
    ) -> None:
        self._qimg_cache[slide_id] = qimg
        if not self.slides:
            return
        cur_sid = self.slides[self.current_index].slide_id
        if slide_id == cur_sid:
            self._apply_slide_qimage(qimg, animate=animate)
            if prefetch_next:
                self._prefetch_next_slide()

    @Slot(int)
    def _on_worker_finished(self, generation: int) -> None:
        self._active_workers.pop(int(generation), None)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0B0E14"))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        def _draw_pm(pm: QPixmap, alpha: float) -> None:
            if pm.isNull() or alpha <= 0.0:
                return
            scaled = pm.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.setOpacity(alpha)
            painter.drawPixmap(x, y, scaled)

        if self._fade_alpha < 1.0 and not self._prev_pixmap.isNull():
            _draw_pm(self._prev_pixmap, 1.0 - self._fade_alpha)
        _draw_pm(self._curr_pixmap, self._fade_alpha)
        painter.end()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        k = event.key()
        if k == Qt.Key.Key_Escape:
            event.accept()
            self.close()
            return
        if k == Qt.Key.Key_Space:
            event.accept()
            self.toggle_pause()
            return
        if k == Qt.Key.Key_Right:
            event.accept()
            self.step(1)
            return
        if k == Qt.Key.Key_Left:
            event.accept()
            self.step(-1)
            return
        super().keyPressEvent(event)

    def cleanup(self) -> None:
        self._auto_timer.stop()
        self._hud_hide_timer.stop()
        self._fade_anim.stop()
        for _w, flag in list(self._active_workers.values()):
            flag.set()
        self._pool.waitForDone(1500)
        self._active_workers.clear()

    def closeEvent(self, event: Any) -> None:
        self.cleanup()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Bottom Thumbnail Strip Tile
# ---------------------------------------------------------------------------

class _SlideThumbTile(QFrame):
    """Clickable bottom-strip thumbnail for one Year in Review slide."""

    clicked = Signal(str)

    def __init__(self, slide_id: str, index_num: int, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slide_id = slide_id
        self._active = False
        self._checked = True
        self._theme_name = "wlpg_aero"
        self.setFixedSize(118, 86)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{index_num}. {title}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)

        self.lbl_img = QLabel(self)
        self.lbl_img.setFixedSize(108, 60)
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_img, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_title = QLabel(f"{index_num}. {title}", self)
        self.lbl_title.setFont(QFont("Segoe UI", 7))
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_title)
        self._update_style()

    def set_thumbnail_qimage(self, qimg: QImage | None) -> None:
        if qimg is None or qimg.isNull():
            self.lbl_img.clear()
            return
        pm = QPixmap.fromImage(qimg).scaled(
            self.lbl_img.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.lbl_img.setPixmap(pm)

    def set_state(self, *, active: bool, checked: bool, theme_name: str) -> None:
        self._active = active
        self._checked = checked
        self._theme_name = theme_name
        self._update_style()

    def _update_style(self) -> None:
        tok = get_theme_tokens(self._theme_name)
        border_col = tok.accent if self._active else tok.border_subtle
        bw = 2 if self._active else 1
        bg = tok.selection_bg if self._active else tok.bg_elevated
        fg = tok.text_primary if self._checked else tok.text_secondary
        self.setStyleSheet(
            f"_SlideThumbTile {{ background-color: {bg}; border: {bw}px solid {border_col}; border-radius: 5px; }}"
        )
        self.lbl_title.setStyleSheet(f"color: {fg}; background: transparent; border: none;")
        self.lbl_img.setStyleSheet(
            f"background-color: {tok.bg_card}; border-radius: 3px;"
            + ("opacity: 0.45;" if not self._checked else "")
        )

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.slide_id)
            event.accept()
            return
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Main Year in Review Create Studio Workspace
# ---------------------------------------------------------------------------

class YearInReviewWorkspace(CreateWorkspaceBase):
    """Integrated Create -> Year in Review Studio workspace."""

    albums_modified = Signal()

    workspace_id = "year_in_review"
    display_title = "Year in Review"
    tool_save_label = "Year in Review"
    include_default_save_button = False
    close_button_label = "Close"

    def __init__(
        self,
        repo: Any,
        *,
        include_private: bool = False,
        initial_year: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StudioCanvasRoot")
        self.repo = repo
        self.include_private = bool(include_private)

        self._selected_year: int | None = int(initial_year) if initial_year is not None else None
        self._available_years: list[int] = []
        self._aspect_id: str = "widescreen"
        self._palette_id: str = "editorial_light"
        self._privacy_mode: bool = False
        self._exclude_docs: bool = True
        self._highlight_seed: int = 0

        self._report: YearInReviewReport | None = None
        self._slides: list[SlideSpec] = []
        self._checked_slides: dict[str, bool] = {}
        self._active_slide_id: str = "cover"

        self._preview_cache: OrderedDict[tuple[Any, ...], QImage] = OrderedDict()
        self._max_preview_cache = 48

        self._stats_gen: int = 0
        self._render_gen: int = 0
        self._export_gen: int = 0
        self._stats_workers: dict[int, tuple[_ReviewStatsWorker, threading.Event]] = {}
        self._render_workers: dict[int, tuple[_SlidePreviewWorker, threading.Event]] = {}
        self._export_workers: dict[int, tuple[QRunnable, threading.Event]] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._active_slideshow: YearInReviewSlideshowDialog | None = None
        self._thumb_tiles: dict[str, _SlideThumbTile] = {}

        self._build_canvas_ui()
        self._build_inspector_ui()
        self._build_tray_ui()
        self.apply_theme_mode(self._theme_name)

        self._start_stats_load(fetch_years=True)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_canvas_ui(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(10)

        # Top slide indicator pill
        top_row = QHBoxLayout()
        top_row.addStretch(1)
        self.lbl_slide_pill = QLabel("Building your Year in Review…", self)
        self.lbl_slide_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_slide_pill.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        top_row.addWidget(self.lbl_slide_pill)
        top_row.addStretch(1)
        v.addLayout(top_row)

        # Center preview row with ‹ / › navigation arrows
        mid_row = QHBoxLayout()
        mid_row.setSpacing(10)

        self.btn_nav_prev = QPushButton("‹", self)
        self.btn_nav_prev.setFixedSize(36, 56)
        self.btn_nav_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_prev.setToolTip("Previous slide (Left Arrow)")
        self.btn_nav_prev.clicked.connect(lambda: self.step_slide(-1))
        mid_row.addWidget(self.btn_nav_prev, 0, Qt.AlignmentFlag.AlignVCenter)

        self.preview_frame = QFrame(self)
        self.preview_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        pf_lay = QVBoxLayout(self.preview_frame)
        pf_lay.setContentsMargins(8, 8, 8, 8)
        self.lbl_preview = QLabel("Building your Year in Review…", self.preview_frame)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        pf_lay.addWidget(self.lbl_preview)
        mid_row.addWidget(self.preview_frame, 1)

        self.btn_nav_next = QPushButton("›", self)
        self.btn_nav_next.setFixedSize(36, 56)
        self.btn_nav_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_next.setToolTip("Next slide (Right Arrow)")
        self.btn_nav_next.clicked.connect(lambda: self.step_slide(1))
        mid_row.addWidget(self.btn_nav_next, 0, Qt.AlignmentFlag.AlignVCenter)

        v.addLayout(mid_row, 1)

    def _build_inspector_ui(self) -> None:
        self._inspector_root = QWidget()
        self._inspector_root.setObjectName("StudioInspectorRoot")
        root_lay = QVBoxLayout(self._inspector_root)
        root_lay.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self._inspector_root)
        scroll.setObjectName("StudioInspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget(scroll)
        content.setObjectName("StudioInspectorScrollContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 8, 8, 12)
        lay.setSpacing(10)

        # 1. Year / Scope
        grp_year = StudioCardGroup("Year / Scope", content)
        self.cmb_year = QComboBox(grp_year)
        self.cmb_year.currentIndexChanged.connect(self._on_year_combo_changed)
        grp_year.body_layout.addWidget(self.cmb_year)
        lay.addWidget(grp_year)

        # 2. Aspect Ratio
        grp_aspect = StudioCardGroup("Aspect Ratio", content)
        aspect_row = QHBoxLayout()
        aspect_row.setSpacing(4)
        self._aspect_group = QButtonGroup(grp_aspect)
        self._aspect_group.setExclusive(True)
        self._aspect_btns: dict[str, QPushButton] = {}
        for aid, short_lbl in (
            ("widescreen", "16:9 Wide"),
            ("portrait", "4:5 Portrait"),
            ("story", "9:16 Story"),
        ):
            b = QPushButton(short_lbl, grp_aspect)
            b.setCheckable(True)
            b.setChecked(aid == self._aspect_id)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=aid: self.set_aspect_ratio(k))
            self._aspect_group.addButton(b)
            self._aspect_btns[aid] = b
            aspect_row.addWidget(b)
        grp_aspect.body_layout.addLayout(aspect_row)
        lay.addWidget(grp_aspect)

        # 3. Theme Palette
        grp_pal = StudioCardGroup("Theme Palette", content)
        pal_grid = QGridLayout()
        pal_grid.setSpacing(6)
        self._palette_group = QButtonGroup(grp_pal)
        self._palette_group.setExclusive(True)
        self._palette_btns: dict[str, QPushButton] = {}
        for idx, (pid, pinfo) in enumerate(REVIEW_PALETTES.items()):
            b = QPushButton(pinfo["name"], grp_pal)
            b.setCheckable(True)
            b.setChecked(pid == self._palette_id)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton {{ background-color: {pinfo['bg']}; color: {pinfo['ink']}; "
                f"border: 2px solid {pinfo['accent'] if pid == self._palette_id else pinfo['border']}; "
                f"border-radius: 5px; padding: 6px 6px; font-weight: 600; font-size: 8.5pt; }}"
            )
            b.clicked.connect(lambda _c=False, k=pid: self.set_palette(k))
            self._palette_group.addButton(b)
            self._palette_btns[pid] = b
            pal_grid.addWidget(b, idx // 2, idx % 2)
        grp_pal.body_layout.addLayout(pal_grid)
        lay.addWidget(grp_pal)

        # 4. Options
        grp_opts = StudioCardGroup("Options", content)
        self.chk_privacy = QCheckBox("Hide names & places (Share safely)", grp_opts)
        self.chk_privacy.setChecked(self._privacy_mode)
        self.chk_privacy.toggled.connect(self.set_privacy_mode)
        grp_opts.body_layout.addWidget(self.chk_privacy)

        self.chk_exclude_docs = QCheckBox("Exclude screenshots & documents", grp_opts)
        self.chk_exclude_docs.setChecked(self._exclude_docs)
        self.chk_exclude_docs.toggled.connect(self.set_exclude_docs)
        grp_opts.body_layout.addWidget(self.chk_exclude_docs)

        self.btn_reshuffle = QPushButton("Reshuffle Highlights", grp_opts)
        self.btn_reshuffle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reshuffle.clicked.connect(self.reshuffle_highlights)
        grp_opts.body_layout.addWidget(self.btn_reshuffle)
        lay.addWidget(grp_opts)

        # 5. Slides Checklist
        grp_slides = StudioCardGroup("Slides", content)
        grp_slides.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lst_slides = QListWidget(grp_slides)
        self.lst_slides.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lst_slides.setMinimumHeight(260)
        self.lst_slides.itemChanged.connect(self._on_slide_check_changed)
        self.lst_slides.itemClicked.connect(self._on_slide_list_clicked)
        grp_slides.body_layout.addWidget(self.lst_slides, 1)
        lay.addWidget(grp_slides, 1)

        scroll.setWidget(content)
        root_lay.addWidget(scroll)

    def _build_tray_ui(self) -> None:
        self._tray_root = QFrame()
        self._tray_root.setObjectName("StudioTrayRoot")
        outer = QHBoxLayout(self._tray_root)
        outer.setContentsMargins(6, 2, 6, 2)

        self._tray_scroll = QScrollArea(self._tray_root)
        self._tray_scroll.setObjectName("StudioTrayScroll")
        self._tray_scroll.setWidgetResizable(True)
        self._tray_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tray_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tray_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._tray_host = QWidget(self._tray_scroll)
        self._tray_host.setObjectName("StudioTrayHost")
        self._tray_lay = QHBoxLayout(self._tray_host)
        self._tray_lay.setContentsMargins(4, 2, 4, 2)
        self._tray_lay.setSpacing(8)
        self._tray_lay.addStretch(1)

        self._tray_scroll.setWidget(self._tray_host)
        outer.addWidget(self._tray_scroll)

    # ------------------------------------------------------------------
    # CreateWorkspaceBase Contract & Contextual Ribbon
    # ------------------------------------------------------------------

    def tray_title(self) -> str:
        if self._report is not None:
            n = len(self._slides)
            noun = "slide" if n == 1 else "slides"
            return f"{self._report.year_label} — {n} {noun}"
        return self.display_title

    def inspector_widget(self) -> QWidget | None:
        return self._inspector_root

    def bottom_tray_widget(self) -> QWidget | None:
        return self._tray_root

    def ribbon_actions(self) -> list[RibbonActionSpec]:
        return [
            RibbonActionSpec(
                action_id="play_slideshow",
                label="Play\nSlideshow",
                icon_kind="slideshow",
                tooltip="Play fullscreen story slideshow (Space)",
                group="Story",
            ),
            RibbonActionSpec(
                action_id="export_slide",
                label="Export\nSlide…",
                icon_kind="save",
                tooltip="Export active slide as PNG or JPEG",
                group="Export",
            ),
            RibbonActionSpec(
                action_id="export_all_slides",
                label="Export All\nSlides…",
                icon_kind="export_all_slides",
                tooltip="Export all checked slides as a numbered image series",
                group="Export",
            ),
            RibbonActionSpec(
                action_id="save_highlights_album",
                label="Save Highlights\nAlbum",
                icon_kind="save_highlights_album",
                tooltip="Create a Static Album from the curated highlights",
                group="Album",
            ),
        ]

    def ribbon_action_states(self) -> dict[str, dict[str, Any]]:
        has_slides = bool(self._slides)
        has_checked = bool(self.get_checked_slide_ids())
        has_highlights = bool(self._report and self._report.highlights)
        return {
            "play_slideshow": {"enabled": has_checked},
            "export_slide": {"enabled": has_slides},
            "export_all_slides": {"enabled": has_checked},
            "save_highlights_album": {"enabled": has_highlights},
        }

    def handle_ribbon_action(self, action_id: str) -> None:
        if action_id == "play_slideshow":
            self.play_slideshow()
        elif action_id == "export_slide":
            self.export_current_slide()
        elif action_id == "export_all_slides":
            self.export_all_slides()
        elif action_id == "save_highlights_album":
            self.save_highlights_album()
        else:
            super().handle_ribbon_action(action_id)

    def handle_key_press(self, event: QKeyEvent) -> bool:
        k = event.key()
        if k == Qt.Key.Key_Left:
            self.step_slide(-1)
            return True
        if k == Qt.Key.Key_Right:
            self.step_slide(1)
            return True
        if k == Qt.Key.Key_Space:
            self.play_slideshow()
            return True
        if k == Qt.Key.Key_Escape:
            self.cancelled.emit()
            return True
        return False

    def apply_theme_mode(self, theme_name: str) -> None:
        super().apply_theme_mode(theme_name)
        tok = get_theme_tokens(self._theme_name)
        qss = build_studio_panel_qss(self._theme_name)
        self.setStyleSheet(qss)
        self._inspector_root.setStyleSheet(qss)
        self._tray_root.setStyleSheet(qss)
        self.lbl_slide_pill.setStyleSheet(
            f"background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 12px; padding: 4px 14px;"
        )
        self.preview_frame.setStyleSheet(
            f"QFrame {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
        )
        nav_qss = (
            f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 6px; font-size: 18pt; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
        )
        self.btn_nav_prev.setStyleSheet(nav_qss)
        self.btn_nav_next.setStyleSheet(nav_qss)
        self._refresh_thumb_tile_styles()

    # ------------------------------------------------------------------
    # State & Controls
    # ------------------------------------------------------------------

    def get_checked_slide_ids(self) -> list[str]:
        return [sp.slide_id for sp in self._slides if self._checked_slides.get(sp.slide_id, True)]

    def set_aspect_ratio(self, aspect_id: str) -> None:
        if aspect_id not in REVIEW_ASPECTS or aspect_id == self._aspect_id:
            return
        self._aspect_id = aspect_id
        for k, b in self._aspect_btns.items():
            b.blockSignals(True)
            b.setChecked(k == aspect_id)
            b.blockSignals(False)
        self._render_active_and_strip()

    def set_palette(self, palette_id: str) -> None:
        if palette_id not in REVIEW_PALETTES or palette_id == self._palette_id:
            return
        self._palette_id = palette_id
        for pid, b in self._palette_btns.items():
            pinfo = REVIEW_PALETTES[pid]
            b.blockSignals(True)
            b.setChecked(pid == palette_id)
            b.blockSignals(False)
            b.setStyleSheet(
                f"QPushButton {{ background-color: {pinfo['bg']}; color: {pinfo['ink']}; "
                f"border: 2px solid {pinfo['accent'] if pid == palette_id else pinfo['border']}; "
                f"border-radius: 5px; padding: 6px 6px; font-weight: 600; font-size: 8.5pt; }}"
            )
        self._render_active_and_strip()

    def set_privacy_mode(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._privacy_mode:
            return
        self._privacy_mode = val
        if self._report is not None:
            self._rebuild_slide_list(preserve_checks=True)
            self._render_active_and_strip()

    def set_exclude_docs(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._exclude_docs:
            return
        self._exclude_docs = val
        self._start_stats_load(fetch_years=False)

    def reshuffle_highlights(self) -> None:
        self._highlight_seed += 1
        self._start_stats_load(fetch_years=False)

    def _on_year_combo_changed(self, _idx: int) -> None:
        if self.cmb_year.count() == 0:
            return
        self._selected_year = self.cmb_year.currentData()
        self._start_stats_load(fetch_years=False)

    def step_slide(self, delta: int) -> None:
        if not self._slides:
            return
        ids = [s.slide_id for s in self._slides]
        pos = ids.index(self._active_slide_id) if self._active_slide_id in ids else 0
        self.select_slide(ids[(pos + delta) % len(ids)])

    def select_slide(self, slide_id: str) -> None:
        if not any(s.slide_id == slide_id for s in self._slides):
            return
        self._active_slide_id = slide_id
        self._update_slide_pill()
        self._refresh_thumb_tile_styles()
        self._display_or_render_active_slide()

    def _on_slide_check_changed(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid:
            self._checked_slides[str(sid)] = item.checkState() == Qt.CheckState.Checked
            self._refresh_thumb_tile_styles()
            self.ribbon_state_changed.emit()

    def _on_slide_list_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid:
            self.select_slide(str(sid))

    # ------------------------------------------------------------------
    # Async Stats & Slide Rendering
    # ------------------------------------------------------------------

    def _cancel_stats(self) -> None:
        self._stats_gen += 1
        for _w, flag in list(self._stats_workers.values()):
            flag.set()

    def _cancel_renders(self) -> None:
        self._render_gen += 1
        for _w, flag in list(self._render_workers.values()):
            flag.set()

    def _start_stats_load(self, *, fetch_years: bool) -> None:
        self._cancel_stats()
        self._cancel_renders()
        gen = self._stats_gen
        self.lbl_slide_pill.setText("Building your Year in Review…")
        if self._report is None:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText("Building your Year in Review…")

        flag = threading.Event()
        worker = _ReviewStatsWorker(
            self.repo,
            gen,
            self._selected_year,
            include_private=self.include_private,
            exclude_docs_screenshots=self._exclude_docs,
            highlight_seed=self._highlight_seed,
            fetch_years=fetch_years,
            cancel_flag=flag,
        )
        worker.signals.ready.connect(self._on_stats_ready, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_stats_failed, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_stats_finished, Qt.ConnectionType.QueuedConnection)
        self._stats_workers[gen] = (worker, flag)
        self._pool.start(worker)

    @Slot(int, object, list)
    def _on_stats_ready(self, generation: int, report: YearInReviewReport, years: list[int]) -> None:
        if generation != self._stats_gen:
            return
        if years:
            self._available_years = list(years)
            self.cmb_year.blockSignals(True)
            self.cmb_year.clear()
            for y in years:
                self.cmb_year.addItem(str(y), y)
            self.cmb_year.addItem("All Time", None)
            if report.year is not None and report.year in years:
                self.cmb_year.setCurrentIndex(years.index(report.year))
            else:
                self.cmb_year.setCurrentIndex(self.cmb_year.count() - 1)
            self._selected_year = report.year
            self.cmb_year.blockSignals(False)
        elif self.cmb_year.count() == 0:
            self.cmb_year.blockSignals(True)
            self.cmb_year.addItem("All Time", None)
            self.cmb_year.blockSignals(False)

        self._report = report
        self._rebuild_slide_list(preserve_checks=True)
        self._render_active_and_strip()
        self.ribbon_state_changed.emit()

    @Slot(int, str)
    def _on_stats_failed(self, generation: int, err: str) -> None:
        if generation != self._stats_gen:
            return
        self.lbl_slide_pill.setText("Year in Review")
        self.lbl_preview.setText(f"Could not build Year in Review: {err}")

    @Slot(int)
    def _on_stats_finished(self, generation: int) -> None:
        self._stats_workers.pop(int(generation), None)

    def _rebuild_slide_list(self, *, preserve_checks: bool) -> None:
        if self._report is None:
            self._slides = []
        else:
            self._slides = build_slide_specs(self._report, privacy_mode=self._privacy_mode)

        self.lst_slides.blockSignals(True)
        self.lst_slides.clear()
        for idx, sp in enumerate(self._slides, 1):
            checked = self._checked_slides.get(sp.slide_id, True) if preserve_checks else True
            self._checked_slides[sp.slide_id] = checked
            item = QListWidgetItem(f"{idx}. {sp.title}", self.lst_slides)
            item.setData(Qt.ItemDataRole.UserRole, sp.slide_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.lst_slides.blockSignals(False)

        if self._slides:
            if not any(s.slide_id == self._active_slide_id for s in self._slides):
                self._active_slide_id = self._slides[0].slide_id
        self._rebuild_tray_tiles()
        self._update_slide_pill()
        self._update_tray_header()
        QTimer.singleShot(0, self._update_tray_header)

    def _update_tray_header(self) -> None:
        title = self.tray_title()
        p = self._tray_root.parentWidget()
        while p is not None:
            lbl = getattr(p, "lbl_title", None)
            if isinstance(lbl, QLabel):
                lbl.setText(title)
                cnt = getattr(p, "lbl_count", None)
                if isinstance(cnt, QLabel):
                    cnt.setText("")
                break
            p = p.parentWidget()

    def _rebuild_tray_tiles(self) -> None:
        for tile in self._thumb_tiles.values():
            self._tray_lay.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self._thumb_tiles.clear()
        # Remove trailing stretch
        while self._tray_lay.count():
            self._tray_lay.takeAt(0)

        for idx, sp in enumerate(self._slides, 1):
            tile = _SlideThumbTile(sp.slide_id, idx, sp.title, self._tray_host)
            tile.clicked.connect(self.select_slide)
            self._tray_lay.addWidget(tile)
            self._thumb_tiles[sp.slide_id] = tile
        self._tray_lay.addStretch(1)
        self._refresh_thumb_tile_styles()

    def _refresh_thumb_tile_styles(self) -> None:
        for sid, tile in self._thumb_tiles.items():
            tile.set_state(
                active=(sid == self._active_slide_id),
                checked=self._checked_slides.get(sid, True),
                theme_name=self._theme_name,
            )

    def _update_slide_pill(self) -> None:
        if self._report is None:
            return
        if not self._slides or self._report.total_items <= 0:
            self.lbl_slide_pill.setText(f"{self._report.year_label} — No visible photos found")
            self.btn_nav_prev.setEnabled(False)
            self.btn_nav_next.setEnabled(False)
            return
        ids = [s.slide_id for s in self._slides]
        pos = ids.index(self._active_slide_id) if self._active_slide_id in ids else 0
        spec = self._slides[pos]
        self.lbl_slide_pill.setText(f"Slide {pos + 1} of {len(self._slides)} — {spec.title}")
        has_multi = len(self._slides) > 1
        self.btn_nav_prev.setEnabled(has_multi)
        self.btn_nav_next.setEnabled(has_multi)

    def _cache_key(self, slide_id: str) -> tuple[Any, ...]:
        yr = self._report.year if self._report is not None else self._selected_year
        return (yr, self._aspect_id, self._palette_id, self._privacy_mode, self._exclude_docs, self._highlight_seed, slide_id)

    def _put_cached_qimage(self, key: tuple[Any, ...], qimg: QImage) -> None:
        self._preview_cache[key] = qimg
        self._preview_cache.move_to_end(key)
        while len(self._preview_cache) > self._max_preview_cache:
            self._preview_cache.popitem(last=False)

    def _render_active_and_strip(self) -> None:
        if self._report is None or self._report.total_items <= 0 or not self._slides:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText(
                "No visible photos match this year and filter.\nTry selecting 'All Time' or unchecking 'Exclude screenshots & documents'."
            )
            return

        self._display_or_render_active_slide()
        # Fill any cached strip tiles immediately and queue remaining strip slides
        uncached: list[str] = []
        for sp in self._slides:
            k = self._cache_key(sp.slide_id)
            qi = self._preview_cache.get(k)
            if qi is not None:
                tile = self._thumb_tiles.get(sp.slide_id)
                if tile is not None:
                    tile.set_thumbnail_qimage(qi)
            elif sp.slide_id != self._active_slide_id:
                uncached.append(sp.slide_id)
        if uncached:
            self._queue_preview_render(uncached)

    def _display_or_render_active_slide(self) -> None:
        if self._report is None or not self._slides:
            return
        key = self._cache_key(self._active_slide_id)
        qimg = self._preview_cache.get(key)
        if qimg is not None and not qimg.isNull():
            self._preview_cache.move_to_end(key)
            self._apply_preview_qimage(qimg)
            return
        self._queue_preview_render([self._active_slide_id])

    def _apply_preview_qimage(self, qimg: QImage) -> None:
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            return
        avail = self.lbl_preview.size()
        target_w = max(320, avail.width() - 8)
        target_h = max(200, avail.height() - 8)
        scaled = pm.scaled(QSize(target_w, target_h), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.lbl_preview.setText("")
        self.lbl_preview.setPixmap(scaled)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self._report is not None and self._slides:
            qimg = self._preview_cache.get(self._cache_key(self._active_slide_id))
            if qimg is not None:
                self._apply_preview_qimage(qimg)

    def _queue_preview_render(self, slide_ids: list[str]) -> None:
        if self._report is None or not slide_ids:
            return
        self._render_gen += 1
        gen = self._render_gen
        flag = threading.Event()
        worker = _SlidePreviewWorker(
            gen,
            self._report,
            self.repo,
            slide_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            exclude_docs=self._exclude_docs,
            highlight_seed=self._highlight_seed,
            preview=True,
            cancel_flag=flag,
        )
        worker.signals.rendered.connect(self._on_preview_rendered, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_preview_finished, Qt.ConnectionType.QueuedConnection)
        self._render_workers[gen] = (worker, flag)
        self._pool.start(worker)

    @Slot(int, tuple, str, object)
    def _on_preview_rendered(self, generation: int, cache_key: tuple[Any, ...], slide_id: str, qimg: QImage) -> None:
        if qimg is None or qimg.isNull():
            return
        self._put_cached_qimage(cache_key, qimg)
        if cache_key == self._cache_key(self._active_slide_id):
            self._apply_preview_qimage(qimg)
        tile = self._thumb_tiles.get(slide_id)
        if tile is not None and cache_key == self._cache_key(slide_id):
            tile.set_thumbnail_qimage(qimg)

    @Slot(int)
    def _on_preview_finished(self, generation: int) -> None:
        self._render_workers.pop(int(generation), None)

    # ------------------------------------------------------------------
    # Slideshow, Export & Save Highlights Album
    # ------------------------------------------------------------------

    def play_slideshow(self) -> None:
        if self._report is None:
            return
        checked_ids = set(self.get_checked_slide_ids())
        checked_specs = [sp for sp in self._slides if sp.slide_id in checked_ids]
        if not checked_specs:
            return
        start_idx = 0
        for i, sp in enumerate(checked_specs):
            if sp.slide_id == self._active_slide_id:
                start_idx = i
                break
        dlg = YearInReviewSlideshowDialog(
            self._report,
            self.repo,
            checked_specs,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            start_index=start_idx,
            parent=self,
        )
        self._active_slideshow = dlg
        dlg.showFullScreen()
        dlg.exec()
        dlg.cleanup()
        self._active_slideshow = None

    def export_current_slide(self, target_path: str | Path | None = None) -> Path | None:
        if self._report is None or not self._slides:
            return None
        yr_slug = self._report.year_label.replace(" ", "_")
        default_name = f"{yr_slug}_{self._active_slide_id}.png"
        if target_path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Year in Review Slide",
                str(Path.home() / default_name),
                "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
            )
            if not chosen:
                return None
            out_path = Path(chosen)
        else:
            out_path = Path(target_path)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideSingleExportWorker(
            gen,
            self._report,
            self.repo,
            self._active_slide_id,
            out_path,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            cancel_flag=flag,
        )
        worker.signals.completed.connect(
            lambda _g, p: self.status_message.emit(f"Exported slide: {Path(p).name}", 4500),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.failed.connect(
            lambda _g, err: self.status_message.emit(f"Export failed: {err}", 5000),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.finished.connect(
            lambda g: self._export_workers.pop(int(g), None),
            Qt.ConnectionType.QueuedConnection,
        )
        self._export_workers[gen] = (worker, flag)
        self._pool.start(worker)
        return out_path

    def export_all_slides(self, output_dir: str | Path | None = None, *, show_progress: bool = True) -> Path | None:
        if self._report is None:
            return None
        checked_ids = self.get_checked_slide_ids()
        if not checked_ids:
            return None
        if output_dir is None:
            chosen = QFileDialog.getExistingDirectory(self, "Export Year in Review Slides", str(Path.home()))
            if not chosen:
                return None
            out_dir = Path(chosen)
        else:
            out_dir = Path(output_dir)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideBatchExportWorker(
            gen,
            self._report,
            self.repo,
            out_dir,
            checked_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            cancel_flag=flag,
        )

        prog: QProgressDialog | None = None
        if show_progress:
            prog = QProgressDialog("Exporting Year in Review slides…", "Cancel", 0, len(checked_ids), self)
            prog.setWindowTitle("Export All Slides")
            prog.setWindowModality(Qt.WindowModality.WindowModal)
            prog.setAutoClose(True)
            prog.canceled.connect(flag.set)
            prog.show()

        def _on_prog(g: int, done: int, total: int, sid: str) -> None:
            if prog is not None and g == gen:
                prog.setMaximum(max(1, total))
                prog.setValue(done)
                prog.setLabelText(f"Exported {done} of {total}: {sid}")

        def _on_done(g: int, written: list[str]) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit(f"Exported {len(written)} slides to {out_dir}", 5000)

        def _on_err(g: int, err: str) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit(f"Batch export failed: {err}", 5000)

        worker.signals.progress.connect(_on_prog, Qt.ConnectionType.QueuedConnection)
        worker.signals.completed.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(_on_err, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(
            lambda g: self._export_workers.pop(int(g), None),
            Qt.ConnectionType.QueuedConnection,
        )
        self._export_workers[gen] = (worker, flag)
        self._pool.start(worker)
        return out_dir

    def save_highlights_album(self) -> int | None:
        """Create a Static Album from the report's curated highlights with collision-safe naming."""
        if self._report is None or not self._report.highlights:
            return None
        base_name = f"{self._report.year_label} Highlights"
        existing = {str(a["name"]).lower() for a in self.repo.get_albums_with_counts()}
        name = base_name
        suffix = 2
        while name.lower() in existing:
            name = f"{base_name} ({suffix})"
            suffix += 1

        mids = [int(h.media_id) for h in self._report.highlights]
        aid = self.repo.create_album(name, cover_media_id=mids[0])
        self.repo.add_media_to_album(aid, mids)
        self.repo.set_album_cover(aid, mids[0])
        self.albums_modified.emit()
        self.status_message.emit(f"Saved album '{name}' ({len(mids)} highlights)", 4500)
        return aid

    # ------------------------------------------------------------------
    # Lifecycle & Cleanup
    # ------------------------------------------------------------------

    def wait_for_workers(self, timeout_ms: int = 4000) -> bool:
        return bool(self._pool.waitForDone(timeout_ms))

    def cleanup(self) -> None:
        if self._active_slideshow is not None:
            try:
                self._active_slideshow.close()
            except Exception:
                pass
            self._active_slideshow = None
        self._cancel_stats()
        self._cancel_renders()
        for _w, flag in list(self._export_workers.values()):
            flag.set()
        self._pool.waitForDone(2000)
        self._stats_workers.clear()
        self._render_workers.clear()
        self._export_workers.clear()
        self._preview_cache.clear()
