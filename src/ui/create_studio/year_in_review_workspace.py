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
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QRectF,
    QRunnable,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.year_in_review import (
    SlideSpec,
    YearInReviewReport,
    build_report_with_slide_overrides,
    build_slide_specs,
    pick_default_review_year,
    resolve_slide_gallery_target,
    slide_supports_photo_swap,
)
from src.imaging.year_in_review_renderer import (
    REVIEW_ASPECTS,
    REVIEW_PALETTES,
)
from src.ui.create_studio.base import CreateWorkspaceBase, RibbonActionSpec
from src.ui.create_studio.shared_widgets import StudioCardGroup, build_studio_panel_qss
from src.ui.create_studio.year_in_review_story_player import (
    YearInReviewFullscreenStoryDialog,
    YearInReviewStoryPlayer,
    make_story_hud_icon,
)
from src.ui.create_studio.year_in_review_workers import (
    _ExportCompleteDialog,
    _LiveStoryPreviewWorker,
    _ReviewStatsWorker,
    _SlideBatchExportWorker,
    _SlideHtmlExportWorker,
    _SlidePreviewWorker,
    _SlideSingleExportWorker,
    _SlideVideoExportWorker,
    _YearsOnlyWorker,
    _atomic_save_pil_image,
    _close_repo_thread_connections,
    _pil_to_qimage,
    _style_progress_dialog,
)


def _default_export_dir(kind: str) -> Path:
    """Return the remembered or native OS export folder (Videos, Music, or Pictures)."""
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            qs = QSettings("EssentialsPhotoGallery", "PhotoGallery")
            if kind == "music":
                saved = qs.value("year_in_review/last_music_dir", "")
            else:
                saved = qs.value(f"year_in_review/last_export_dir_{kind}", "") or qs.value(
                    "year_in_review/last_export_dir", ""
                )
            if saved:
                p = Path(str(saved))
                if p.is_dir():
                    return p
        except Exception:
            pass

    if kind == "video":
        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
        fallback = Path.home() / "Videos"
    elif kind == "music":
        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
        fallback = Path.home() / "Music"
    else:
        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        fallback = Path.home() / "Pictures"
    for cand in (Path(loc) if loc else None, fallback):
        if cand is not None and cand.is_dir():
            return cand
    return Path.home()


def _remember_export_dir(kind: str, directory: Path) -> None:
    """Persist the user's last chosen Year in Review export or music folder."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        p = Path(directory)
        if p.is_dir():
            qs = QSettings("EssentialsPhotoGallery", "PhotoGallery")
            if kind == "music":
                qs.setValue("year_in_review/last_music_dir", str(p))
            else:
                qs.setValue(f"year_in_review/last_export_dir_{kind}", str(p))
                qs.setValue("year_in_review/last_export_dir", str(p))
    except Exception:
        pass
from src.ui.theme_tokens import get_theme_tokens

logger = logging.getLogger(__name__)


def _palette_btn_style(pid: str, selected: bool) -> str:
    """Return palette swatch button stylesheet with gradient accents for flagship palettes."""
    pinfo = REVIEW_PALETTES[pid]
    if pid == "vibrant_recap":
        border_css = (
            "border: 2.5px solid qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #E11D64, stop:0.35 #F59E0B, stop:0.7 #0D9488, stop:1 #2563EB);"
            if selected
            else "border: 2px solid qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #F472B6, stop:0.5 #60A5FA, stop:1 #34D399);"
        )
        bg_css = (
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #FFE3EC, stop:0.5 #FFF4C4, stop:1 #D4F7EB);"
        )
        return (
            f"QPushButton {{ {bg_css} color: {pinfo['ink']}; {border_css} "
            f"border-radius: 6px; padding: 7px 6px; font-weight: 700; font-size: 8.5pt; }}"
        )
    if pid == "nocturne_aura":
        border_css = (
            "border: 2.5px solid qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #CDEB6E, stop:0.5 #7FA6FF, stop:1 #FF75B5);"
            if selected
            else "border: 2px solid qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #5A3DF2, stop:1 #C2457E);"
        )
        bg_css = (
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #14141B, stop:0.5 #1B1826, stop:1 #231622);"
        )
        return (
            f"QPushButton {{ {bg_css} color: {pinfo['ink']}; {border_css} "
            f"border-radius: 6px; padding: 7px 6px; font-weight: 700; font-size: 8.5pt; }}"
        )
    return (
        f"QPushButton {{ background-color: {pinfo['bg']}; color: {pinfo['ink']}; "
        f"border: 2px solid {pinfo['accent'] if selected else pinfo['border']}; "
        f"border-radius: 5px; padding: 6px 6px; font-weight: 600; font-size: 8.5pt; }}"
    )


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
        music_path: str | Path | None = None,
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

        self._music_path: Path | None = Path(music_path) if music_path else None
        self._music_player: Any = None
        self._audio_output: Any = None
        self._music_muted: bool = False

        self._qimg_cache: dict[str, QImage] = {}
        self._curr_pixmap: QPixmap = QPixmap()
        self._prev_pixmap: QPixmap = QPixmap()
        self._fade_alpha: float = 1.0
        self._gen: int = 0
        self._active_workers: dict[int, tuple[_SlidePreviewWorker, threading.Event]] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)

        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(380)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(self._on_fade_tick)

        self._slide_duration_ms: float = 5500.0
        self._slide_elapsed_ms: float = 0.0
        self._prev_slide_index: int = self.current_index
        self._prev_slide_progress: float = 0.0
        self._last_tick_mono: float = time.monotonic()

        self._story_tick_timer = QTimer(self)
        self._story_tick_timer.setInterval(33)
        self._story_tick_timer.timeout.connect(self._on_story_tick)
        self._auto_timer = self._story_tick_timer

        self._hud_hide_timer = QTimer(self)
        self._hud_hide_timer.setSingleShot(True)
        self._hud_hide_timer.setInterval(2600)
        self._hud_hide_timer.timeout.connect(self._hide_hud)

        self._build_hud()
        if self._music_path is not None and self._music_path.is_file():
            self._init_background_music(self._music_path)
        self._story_tick_timer.start()
        self._hud_hide_timer.start()
        self._load_current_slide(animate=False)

    def _init_background_music(self, path: Path) -> None:
        """Lazily import QtMultimedia and begin looping a local soundtrack file."""
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._audio_output = QAudioOutput(self)
            self._audio_output.setVolume(0.65)
            self._music_player = QMediaPlayer(self)
            self._music_player.setAudioOutput(self._audio_output)

            def _on_status(status: Any) -> None:
                if status == QMediaPlayer.MediaStatus.EndOfMedia and self._music_player is not None:
                    self._music_player.setPosition(0)
                    if not self.is_paused:
                        self._music_player.play()

            self._music_player.mediaStatusChanged.connect(_on_status)
            self._music_player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            self.btn_mute.show()
            self._music_player.play()
        except Exception as exc:
            logger.debug("Slideshow background music unavailable: %s", exc)
            self._music_player = None
            self._audio_output = None
            self.btn_mute.hide()

    def toggle_mute(self) -> None:
        if self._audio_output is None:
            return
        self._music_muted = not self._music_muted
        self._audio_output.setMuted(self._music_muted)
        self.btn_mute.setText("Unmute" if self._music_muted else "Mute")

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

        self.btn_mute = QPushButton("Mute", self.hud_bar)
        self.btn_mute.clicked.connect(self.toggle_mute)
        self.btn_mute.hide()
        h.addWidget(self.btn_mute)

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

    def _on_story_tick(self) -> None:
        if self.is_paused:
            return
        now = time.monotonic()
        dt_ms = max(0.0, min(250.0, (now - self._last_tick_mono) * 1000.0))
        self._last_tick_mono = now
        self._slide_elapsed_ms += dt_ms
        if self._slide_elapsed_ms >= self._slide_duration_ms:
            if len(self.slides) > 1:
                self.step(1)
                return
            self._slide_elapsed_ms = self._slide_duration_ms
            self._story_tick_timer.stop()
        self.update()

    def _on_auto_advance(self) -> None:
        if not self.is_paused and len(self.slides) > 1:
            self.step(1)

    def toggle_pause(self) -> None:
        self.is_paused = not self.is_paused
        self.btn_play_pause.setText("Play" if self.is_paused else "Pause")
        if self.is_paused:
            self._story_tick_timer.stop()
            if self._music_player is not None:
                try:
                    self._music_player.pause()
                except Exception:
                    pass
            self._show_hud()
        else:
            self._last_tick_mono = time.monotonic()
            self._story_tick_timer.start()
            if self._music_player is not None:
                try:
                    self._music_player.play()
                except Exception:
                    pass
            self._hud_hide_timer.start()

    def jump_to_slide(self, index: int) -> None:
        if not self.slides:
            return
        target = int(index) % len(self.slides)
        self._prev_slide_index = self.current_index
        self._prev_slide_progress = min(1.0, self._slide_elapsed_ms / max(1.0, self._slide_duration_ms))
        self.current_index = target
        self._slide_elapsed_ms = 0.0
        self._last_tick_mono = time.monotonic()
        if not self.is_paused:
            self._story_tick_timer.start()
        self._load_current_slide(animate=True)

    def step(self, delta: int) -> None:
        if not self.slides:
            return
        self.jump_to_slide(self.current_index + delta)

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
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        def _draw_ken_burns(pm: QPixmap, alpha: float, progress: float, slide_idx: int) -> None:
            if pm.isNull() or alpha <= 0.0:
                return
            pw, ph = float(pm.width()), float(pm.height())
            ww, wh = float(self.width()), float(self.height())
            if pw <= 0.0 or ph <= 0.0 or ww <= 0.0 or wh <= 0.0:
                return
            scale = min(ww / pw, wh / ph)
            dw, dh = pw * scale, ph * scale
            dst = QRectF((ww - dw) * 0.5, (wh - dh) * 0.5, dw, dh)

            t = max(0.0, min(1.0, float(progress)))
            zoom = 1.0 + 0.055 * t
            sw, sh = pw / zoom, ph / zoom
            max_x = max(0.0, pw - sw)
            max_y = max(0.0, ph - sh)
            d = slide_idx % 4
            if d == 0:
                fx, fy = t, 0.5
            elif d == 1:
                fx, fy = 1.0 - t, 0.5
            elif d == 2:
                fx, fy = 0.5, t
            else:
                fx, fy = 0.5, 1.0 - t
            src = QRectF(max_x * fx, max_y * fy, sw, sh)
            painter.setOpacity(alpha)
            painter.drawPixmap(dst, pm, src)

        cur_progress = min(1.0, self._slide_elapsed_ms / max(1.0, self._slide_duration_ms))
        if self._fade_alpha < 1.0 and not self._prev_pixmap.isNull():
            _draw_ken_burns(self._prev_pixmap, 1.0 - self._fade_alpha, self._prev_slide_progress, self._prev_slide_index)
        _draw_ken_burns(self._curr_pixmap, self._fade_alpha, cur_progress, self.current_index)

        # Top segmented Story progress bar
        n = len(self.slides)
        if n > 0:
            painter.setOpacity(1.0)
            margin_x = 20.0
            gap = 6.0
            bar_y = 14.0
            bar_h = 4.0
            avail = max(10.0, float(self.width()) - margin_x * 2.0 - gap * float(n - 1))
            seg_w = avail / float(n)
            painter.setPen(Qt.PenStyle.NoPen)
            for i in range(n):
                sx = margin_x + i * (seg_w + gap)
                rect = QRectF(sx, bar_y, seg_w, bar_h)
                if i < self.current_index:
                    painter.setBrush(QColor(255, 255, 255, 225))
                    painter.drawRoundedRect(rect, 2.0, 2.0)
                elif i == self.current_index:
                    painter.setBrush(QColor(255, 255, 255, 70))
                    painter.drawRoundedRect(rect, 2.0, 2.0)
                    fill_w = max(2.0, seg_w * cur_progress) if cur_progress > 0.0 else 0.0
                    if fill_w > 0.0:
                        painter.setBrush(QColor(255, 255, 255, 245))
                        painter.drawRoundedRect(QRectF(sx, bar_y, fill_w, bar_h), 2.0, 2.0)
                else:
                    painter.setBrush(QColor(255, 255, 255, 70))
                    painter.drawRoundedRect(rect, 2.0, 2.0)
        painter.end()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            if self.hud_bar.isVisible() and self.hud_bar.geometry().contains(pos):
                super().mousePressEvent(event)
                return
            if pos.y() <= 34 and self.slides:
                margin_x = 20.0
                avail = max(1.0, float(self.width()) - margin_x * 2.0)
                rel = max(0.0, min(0.9999, (float(pos.x()) - margin_x) / avail))
                seg_idx = int(rel * len(self.slides))
                self.jump_to_slide(seg_idx)
                event.accept()
                return
            if pos.x() < self.width() * 0.25:
                self.step(-1)
            else:
                self.step(1)
            event.accept()
            return
        super().mousePressEvent(event)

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
        self._story_tick_timer.stop()
        self._hud_hide_timer.stop()
        self._fade_anim.stop()
        if self._music_player is not None:
            try:
                from PySide6.QtCore import QUrl

                self._music_player.stop()
                self._music_player.setSource(QUrl())
            except Exception:
                pass
            self._music_player = None
        self._audio_output = None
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
        img_border = tok.accent if self._active else "transparent"
        bw = 2 if self._active else 1
        fg = tok.text_primary if self._checked else tok.text_secondary
        weight = "600" if self._active else "400"
        self.setStyleSheet("_SlideThumbTile { background: transparent; border: none; }")
        self.lbl_title.setStyleSheet(
            f"color: {fg}; font-weight: {weight}; background: transparent; border: none;"
        )
        self.lbl_img.setStyleSheet(
            f"background-color: {tok.bg_card}; border: {bw}px solid {img_border}; border-radius: 4px;"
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
    view_in_gallery_requested = Signal(dict)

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
        auto_start: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StudioCanvasRoot")
        self.repo = repo
        self.include_private = bool(include_private)
        self._has_started: bool = bool(auto_start)

        self._selected_year: int | None = int(initial_year) if initial_year is not None else None
        self._available_years: list[int] = []
        self._aspect_id: str = "widescreen"
        self._palette_id: str = "vibrant_recap"
        self._privacy_mode: bool = False
        self._exclude_docs: bool = True
        self._highlight_seed: int = 0
        self._music_path: Path | None = None

        self._report: YearInReviewReport | None = None
        self._slides: list[SlideSpec] = []
        self._checked_slides: dict[str, bool] = {}
        self._active_slide_id: str = "cover"

        self._preview_cache: OrderedDict[tuple[Any, ...], QImage] = OrderedDict()
        self._max_preview_cache = 48
        self._slide_offsets: dict[str, int] = {}

        self._stats_gen: int = 0
        self._render_gen: int = 0
        self._story_gen: int = 0
        self._export_gen: int = 0
        self._stats_workers: dict[int, tuple[QRunnable, threading.Event]] = {}
        self._render_workers: dict[int, tuple[_SlidePreviewWorker, threading.Event]] = {}
        self._story_workers: dict[int, tuple[_LiveStoryPreviewWorker, threading.Event]] = {}
        self._export_workers: dict[int, tuple[QRunnable, threading.Event]] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._active_slideshow: YearInReviewSlideshowDialog | None = None
        self._active_story_fs_dlg: YearInReviewFullscreenStoryDialog | None = None
        self._thumb_tiles: dict[str, _SlideThumbTile] = {}

        self._view_mode: str = "slides" if os.environ.get("PYTEST_CURRENT_TEST") else "story"
        self._story_loaded: bool = False
        self._story_html_dirty: bool = True
        self._story_rebuild_timer = QTimer(self)
        self._story_rebuild_timer.setSingleShot(True)
        self._story_rebuild_timer.setInterval(180)
        self._story_rebuild_timer.timeout.connect(self._rebuild_live_story)

        self._build_canvas_ui()
        self._build_inspector_ui()
        self._build_tray_ui()
        self.apply_theme_mode(self._theme_name)
        self._sync_mode_toggle_ui()

        if self._has_started:
            self._canvas_stack.setCurrentWidget(self._preview_page)
            self._start_stats_load(fetch_years=True)
        else:
            self._canvas_stack.setCurrentWidget(self._start_panel)
            self._start_years_load()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_canvas_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._canvas_stack = QStackedWidget(self)
        outer.addWidget(self._canvas_stack)

        # Page 0: Lightweight Year-Picker Start Stage (shown when auto_start=False)
        self._start_panel = QWidget(self._canvas_stack)
        sp_outer = QVBoxLayout(self._start_panel)
        sp_outer.setContentsMargins(24, 24, 24, 24)
        sp_outer.addStretch(1)

        self._start_card = QFrame(self._start_panel)
        self._start_card.setMaximumWidth(440)
        sc_lay = QVBoxLayout(self._start_card)
        sc_lay.setContentsMargins(32, 30, 32, 30)
        sc_lay.setSpacing(14)

        self._lbl_start_title = QLabel("Year in Review", self._start_card)
        self._lbl_start_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_start_title.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        sc_lay.addWidget(self._lbl_start_title)

        self._lbl_start_sub = QLabel(
            "Choose a year and style in the inspector, then build your recap story.",
            self._start_card,
        )
        self._lbl_start_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_start_sub.setWordWrap(True)
        sc_lay.addWidget(self._lbl_start_sub)

        self.cmb_start_year = QComboBox(self._start_card)
        self.cmb_start_year.setMinimumHeight(34)
        self.cmb_start_year.currentIndexChanged.connect(self._on_start_year_combo_changed)
        sc_lay.addWidget(self.cmb_start_year)

        self.btn_start_review = QPushButton("Build Recap", self._start_card)
        self.btn_start_review.setProperty("uiRole", "primary_btn")
        self.btn_start_review.setMinimumHeight(38)
        self.btn_start_review.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_review.clicked.connect(lambda: self.start_build(mode="story"))
        sc_lay.addWidget(self.btn_start_review)

        self.btn_start_slides_only = QPushButton("Browse Slides Only", self._start_card)
        self.btn_start_slides_only.setMinimumHeight(32)
        self.btn_start_slides_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_slides_only.clicked.connect(lambda: self.start_build(mode="slides"))
        sc_lay.addWidget(self.btn_start_slides_only)

        sp_outer.addWidget(self._start_card, 0, Qt.AlignmentFlag.AlignHCenter)
        sp_outer.addStretch(1)
        self._canvas_stack.addWidget(self._start_panel)

        # Page 1: Story-First Live Preview / Edit Slides Stage
        self._preview_page = QWidget(self._canvas_stack)
        v = QVBoxLayout(self._preview_page)
        v.setContentsMargins(16, 10, 16, 12)
        v.setSpacing(8)

        # Top mode switcher: Animated Story | Edit Slides
        mode_row = QHBoxLayout()
        mode_row.addStretch(1)
        self._mode_bar = QFrame(self._preview_page)
        self._mode_bar.setObjectName("StudioSegmentedBar")
        mb_lay = QHBoxLayout(self._mode_bar)
        mb_lay.setContentsMargins(2, 2, 2, 2)
        mb_lay.setSpacing(2)
        self._mode_btn_group = QButtonGroup(self._mode_bar)
        self._mode_btn_group.setExclusive(True)

        self.btn_mode_story = QPushButton("Animated Story", self._mode_bar)
        self.btn_mode_story.setCheckable(True)
        self.btn_mode_story.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_story.clicked.connect(lambda: self.set_view_mode("story"))
        self._mode_btn_group.addButton(self.btn_mode_story)
        mb_lay.addWidget(self.btn_mode_story)

        self.btn_mode_slides = QPushButton("Edit Slides", self._mode_bar)
        self.btn_mode_slides.setCheckable(True)
        self.btn_mode_slides.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_slides.clicked.connect(lambda: self.set_view_mode("slides"))
        self._mode_btn_group.addButton(self.btn_mode_slides)
        mb_lay.addWidget(self.btn_mode_slides)

        mode_row.addWidget(self._mode_bar)
        mode_row.addSpacing(8)
        self.btn_story_fullscreen = QPushButton("Fullscreen", self._preview_page)
        self.btn_story_fullscreen.setIconSize(QSize(14, 14))
        self.btn_story_fullscreen.setToolTip("Play from beginning in fullscreen (F)")
        self.btn_story_fullscreen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_story_fullscreen.clicked.connect(self.open_story_fullscreen)
        mode_row.addWidget(self.btn_story_fullscreen)
        mode_row.addStretch(1)
        v.addLayout(mode_row)

        self._stage_stack = QStackedWidget(self._preview_page)
        v.addWidget(self._stage_stack, 1)

        # Stage 0: Native Qt 60 FPS Cinema Story Player (zero Chromium, zero tearing)
        self._story_stage = QWidget(self._stage_stack)
        self._story_stage_lay = QVBoxLayout(self._story_stage)
        self._story_stage_lay.setContentsMargins(0, 0, 0, 0)
        self._story_stage_lay.setSpacing(8)
        self._lbl_story_status = QLabel("Preparing your animated story…", self._story_stage)
        self._lbl_story_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_story_status.setWordWrap(True)
        self._lbl_story_status.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self._story_stage_lay.addWidget(self._lbl_story_status, 1)
        self._story_player = YearInReviewStoryPlayer(self._story_stage)
        self._story_player.slide_changed.connect(self._on_story_player_slide_changed)
        self._story_player.fullscreen_requested.connect(self.open_story_fullscreen)
        self._story_player.hide()
        self._story_stage_lay.addWidget(self._story_player, 1)
        self._stage_stack.addWidget(self._story_stage)

        # Stage 1: Static Slide Editor / Inspector Preview
        self._slides_stage = QWidget(self._stage_stack)
        sv = QVBoxLayout(self._slides_stage)
        sv.setContentsMargins(4, 2, 4, 4)
        sv.setSpacing(8)

        # Clean borderless top slide indicator
        top_row = QHBoxLayout()
        top_row.addStretch(1)
        self.lbl_slide_pill = QLabel("Building your Year in Review…", self._slides_stage)
        self.lbl_slide_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_slide_pill.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        top_row.addWidget(self.lbl_slide_pill)
        top_row.addStretch(1)
        sv.addLayout(top_row)

        # Center frameless preview stage with circular ghost ‹ / › navigation arrows
        mid_row = QHBoxLayout()
        mid_row.setSpacing(14)

        self.btn_nav_prev = QPushButton("‹", self._slides_stage)
        self.btn_nav_prev.setFixedSize(36, 36)
        self.btn_nav_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_prev.setToolTip("Previous slide (Left Arrow)")
        self.btn_nav_prev.clicked.connect(lambda: self.step_slide(-1))
        mid_row.addWidget(self.btn_nav_prev, 0, Qt.AlignmentFlag.AlignVCenter)

        self.preview_frame = QFrame(self._slides_stage)
        self.preview_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        pf_lay = QVBoxLayout(self.preview_frame)
        pf_lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_preview = QLabel("Building your Year in Review…", self.preview_frame)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._preview_shadow = QGraphicsDropShadowEffect(self.lbl_preview)
        self._preview_shadow.setBlurRadius(28)
        self._preview_shadow.setOffset(0, 8)
        self._preview_shadow.setColor(QColor(0, 0, 0, 95))
        self.lbl_preview.setGraphicsEffect(self._preview_shadow)
        pf_lay.addWidget(self.lbl_preview)
        mid_row.addWidget(self.preview_frame, 1)

        self.btn_nav_next = QPushButton("›", self._slides_stage)
        self.btn_nav_next.setFixedSize(36, 36)
        self.btn_nav_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_next.setToolTip("Next slide (Right Arrow)")
        self.btn_nav_next.clicked.connect(lambda: self.step_slide(1))
        mid_row.addWidget(self.btn_nav_next, 0, Qt.AlignmentFlag.AlignVCenter)

        sv.addLayout(mid_row, 1)
        self._stage_stack.addWidget(self._slides_stage)
        self._canvas_stack.addWidget(self._preview_page)

    def _build_inspector_ui(self) -> None:
        self._inspector_root = QWidget()
        self._inspector_root.setObjectName("StudioInspectorRoot")
        lay = QVBoxLayout(self._inspector_root)
        lay.setContentsMargins(4, 2, 6, 12)
        lay.setSpacing(0)

        # 1. Scope & Format (Year + Segmented Aspect Toggle)
        grp_scope = StudioCardGroup("Scope & Format", self._inspector_root)
        self.cmb_year = QComboBox(grp_scope)
        self.cmb_year.currentIndexChanged.connect(self._on_year_combo_changed)
        grp_scope.body_layout.addWidget(self.cmb_year)

        seg_bar = QFrame(grp_scope)
        seg_bar.setObjectName("StudioSegmentedBar")
        aspect_row = QHBoxLayout(seg_bar)
        aspect_row.setContentsMargins(2, 2, 2, 2)
        aspect_row.setSpacing(2)
        self._aspect_group = QButtonGroup(seg_bar)
        self._aspect_group.setExclusive(True)
        self._aspect_btns: dict[str, QPushButton] = {}
        for aid, short_lbl in (
            ("widescreen", "16:9 Wide"),
            ("portrait", "4:5 Portrait"),
            ("story", "9:16 Story"),
        ):
            b = QPushButton(short_lbl, seg_bar)
            b.setCheckable(True)
            b.setChecked(aid == self._aspect_id)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=aid: self.set_aspect_ratio(k))
            self._aspect_group.addButton(b)
            self._aspect_btns[aid] = b
            aspect_row.addWidget(b)
        grp_scope.body_layout.addWidget(seg_bar)
        lay.addWidget(grp_scope)

        # 2. Theme Palette
        grp_pal = StudioCardGroup("Theme Palette", self._inspector_root)
        pal_grid = QGridLayout()
        pal_grid.setSpacing(6)
        self._palette_group = QButtonGroup(grp_pal)
        self._palette_group.setExclusive(True)
        self._palette_btns: dict[str, QPushButton] = {}
        ordered_pids = ["vibrant_recap", "nocturne_aura"] + [
            k for k in REVIEW_PALETTES if k not in ("vibrant_recap", "nocturne_aura")
        ]
        for idx, pid in enumerate(ordered_pids):
            if pid not in REVIEW_PALETTES:
                continue
            pinfo = REVIEW_PALETTES[pid]
            b = QPushButton(pinfo["name"], grp_pal)
            b.setCheckable(True)
            b.setChecked(pid == self._palette_id)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_palette_btn_style(pid, pid == self._palette_id))
            b.clicked.connect(lambda _c=False, k=pid: self.set_palette(k))
            self._palette_group.addButton(b)
            self._palette_btns[pid] = b
            pal_grid.addWidget(b, idx // 2, idx % 2)
        grp_pal.body_layout.addLayout(pal_grid)
        lay.addWidget(grp_pal)

        # 3. Options
        grp_opts = StudioCardGroup("Options", self._inspector_root)
        self.chk_privacy = QCheckBox("Hide names && places (Share safely)", grp_opts)
        self.chk_privacy.setChecked(self._privacy_mode)
        self.chk_privacy.toggled.connect(self.set_privacy_mode)
        grp_opts.body_layout.addWidget(self.chk_privacy)

        self.chk_exclude_docs = QCheckBox("Exclude screenshots && documents", grp_opts)
        self.chk_exclude_docs.setChecked(self._exclude_docs)
        self.chk_exclude_docs.toggled.connect(self.set_exclude_docs)
        grp_opts.body_layout.addWidget(self.chk_exclude_docs)

        photo_btn_row = QHBoxLayout()
        photo_btn_row.setSpacing(6)
        self.btn_swap_slide_photos = QPushButton("Swap Photos", grp_opts)
        self.btn_swap_slide_photos.setToolTip("Rotate candidate photos on the active slide only")
        self.btn_swap_slide_photos.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_swap_slide_photos.setEnabled(False)
        self.btn_swap_slide_photos.clicked.connect(self.swap_active_slide_photos)
        photo_btn_row.addWidget(self.btn_swap_slide_photos, 1)

        self.btn_reshuffle = QPushButton("Reshuffle", grp_opts)
        self.btn_reshuffle.setToolTip("Pick a fresh set of highlights across all slides")
        self.btn_reshuffle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reshuffle.clicked.connect(self.reshuffle_highlights)
        photo_btn_row.addWidget(self.btn_reshuffle, 1)
        grp_opts.body_layout.addLayout(photo_btn_row)

        music_row = QHBoxLayout()
        music_row.setSpacing(4)
        self.btn_choose_music = QPushButton("Background Music…", grp_opts)
        self.btn_choose_music.setToolTip(
            "Choose a local MP3/WAV/M4A soundtrack for Story preview, fullscreen, HTML export, and MP4 video"
        )
        self.btn_choose_music.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_choose_music.clicked.connect(self.choose_music)
        music_row.addWidget(self.btn_choose_music, 1)

        self.btn_clear_music = QPushButton("×", grp_opts)
        self.btn_clear_music.setFixedSize(26, 26)
        self.btn_clear_music.setToolTip("Remove background music")
        self.btn_clear_music.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_music.clicked.connect(self.clear_music)
        self.btn_clear_music.hide()
        music_row.addWidget(self.btn_clear_music)
        grp_opts.body_layout.addLayout(music_row)
        lay.addWidget(grp_opts)

        # 4. Slides Checklist
        grp_slides = StudioCardGroup("Slides", self._inspector_root, show_divider=False)
        grp_slides.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lst_slides = QListWidget(grp_slides)
        self.lst_slides.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lst_slides.setMinimumHeight(240)
        self.lst_slides.itemChanged.connect(self._on_slide_check_changed)
        self.lst_slides.itemClicked.connect(self._on_slide_list_clicked)
        grp_slides.body_layout.addWidget(self.lst_slides, 1)
        lay.addWidget(grp_slides, 1)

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
                label="Play\nFullscreen",
                icon_kind="slideshow",
                tooltip="Play fullscreen animated story or slideshow (F / Space)",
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
                action_id="export_video",
                label="Export Video\n(.mp4)…",
                icon_kind="videos_library",
                tooltip="Export checked slides as an animated MP4 recap video",
                group="Export",
            ),
            RibbonActionSpec(
                action_id="export_html",
                label="Export Story\n(.html)…",
                icon_kind="export_html_story",
                tooltip="Export checked slides as an offline interactive HTML5 story",
                group="Export",
            ),
            RibbonActionSpec(
                action_id="view_in_gallery",
                label="View in\nGallery",
                icon_kind="layout_grid",
                tooltip="Open this slide's photos in the Gallery grid",
                group="Album",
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
            "export_video": {"enabled": has_checked},
            "export_html": {"enabled": has_checked},
            "view_in_gallery": {"enabled": has_slides},
            "save_highlights_album": {"enabled": has_highlights},
        }

    def handle_ribbon_action(self, action_id: str) -> None:
        if action_id == "play_slideshow":
            self.play_slideshow()
        elif action_id == "export_slide":
            self.export_current_slide()
        elif action_id == "export_all_slides":
            self.export_all_slides()
        elif action_id == "export_video":
            self.export_video()
        elif action_id == "export_html":
            self.export_html()
        elif action_id == "view_in_gallery":
            self.view_active_slide_in_gallery()
        elif action_id == "save_highlights_album":
            self.save_highlights_album()
        else:
            super().handle_ribbon_action(action_id)

    def handle_key_press(self, event: QKeyEvent) -> bool:
        k = event.key()
        if not self._has_started:
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.start_build(mode="story")
                return True
            if k == Qt.Key.Key_Escape:
                self.cancelled.emit()
                return True
            return False
        if k == Qt.Key.Key_F:
            self.open_story_fullscreen()
            return True
        if self._view_mode == "story" and self._story_loaded and self._story_player.has_scenes():
            if k == Qt.Key.Key_Space:
                self._story_player.toggle_pause()
                return True
            if k == Qt.Key.Key_M:
                self._story_player.toggle_mute()
                return True
            if k == Qt.Key.Key_Left:
                self._story_player.step(-1)
                return True
            if k == Qt.Key.Key_Right:
                self._story_player.step(1)
                return True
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
        if tok.is_dark:
            stage_bg = "#12151C"
        elif self._theme_name == "modern":
            stage_bg = "#F0F3F8"
        else:
            stage_bg = "#E8EDF4"
        self.setStyleSheet(
            qss + f"\nQWidget#StudioCanvasRoot {{ background-color: {stage_bg}; }}"
        )
        self._inspector_root.setStyleSheet(qss)
        self._tray_root.setStyleSheet(qss)
        self.lbl_slide_pill.setStyleSheet(
            f"background: transparent; color: {tok.text_secondary}; border: none; padding: 2px 6px;"
        )
        self.preview_frame.setStyleSheet("QFrame { background: transparent; border: none; }")
        if hasattr(self, "_preview_shadow"):
            self._preview_shadow.setColor(QColor(0, 0, 0, 125 if tok.is_dark else 58))
        nav_qss = (
            f"QPushButton {{ background: transparent; color: {tok.text_secondary}; "
            f"border: 1px solid transparent; border-radius: 18px; font-size: 18pt; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; border-color: {tok.border_subtle}; }}"
            f"QPushButton:disabled {{ color: {tok.border_subtle}; }}"
        )
        self.btn_nav_prev.setStyleSheet(nav_qss)
        self.btn_nav_next.setStyleSheet(nav_qss)
        if hasattr(self, "_start_card"):
            self._start_card.setStyleSheet(
                f"QFrame {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; border-radius: 12px; }}"
            )
            self._lbl_start_title.setStyleSheet(f"color: {tok.text_primary}; background: transparent; border: none;")
            self._lbl_start_sub.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")
            self.btn_start_review.setStyleSheet(
                f"QPushButton {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
                f"border: 1px solid {tok.accent}; border-radius: 6px; padding: 8px 18px; font-weight: 600; font-size: 10pt; }}"
                f"QPushButton:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
            )
        if hasattr(self, "_lbl_story_status"):
            self._lbl_story_status.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")
        if hasattr(self, "btn_start_slides_only"):
            self.btn_start_slides_only.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {tok.text_secondary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 6px; padding: 6px 14px; font-weight: 500; font-size: 9pt; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; }}"
            )
        if hasattr(self, "btn_story_fullscreen"):
            self.btn_story_fullscreen.setIcon(make_story_hud_icon("fullscreen", tok.text_secondary, 14))
            self.btn_story_fullscreen.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {tok.text_secondary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 6px; padding: 4px 12px; font-weight: 600; font-size: 8.5pt; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; border-color: {tok.accent}; }}"
            )
        self._refresh_thumb_tile_styles()

    # ------------------------------------------------------------------
    # State & Controls
    # ------------------------------------------------------------------

    def get_checked_slide_ids(self) -> list[str]:
        return [sp.slide_id for sp in self._slides if self._checked_slides.get(sp.slide_id, True)]

    def _sync_mode_toggle_ui(self) -> None:
        if hasattr(self, "btn_mode_story"):
            self.btn_mode_story.blockSignals(True)
            self.btn_mode_story.setChecked(self._view_mode == "story")
            self.btn_mode_story.blockSignals(False)
        if hasattr(self, "btn_mode_slides"):
            self.btn_mode_slides.blockSignals(True)
            self.btn_mode_slides.setChecked(self._view_mode == "slides")
            self.btn_mode_slides.blockSignals(False)
        if hasattr(self, "_stage_stack"):
            self._stage_stack.setCurrentWidget(
                self._story_stage if self._view_mode == "story" else self._slides_stage
            )

    def _pause_embedded_story(self) -> None:
        if hasattr(self, "_story_player"):
            self._story_player.set_paused(True)

    @Slot(str)
    def _on_story_player_slide_changed(self, slide_id: str) -> None:
        if not slide_id or slide_id == self._active_slide_id:
            return
        if any(s.slide_id == slide_id for s in self._slides):
            self._active_slide_id = slide_id
            self._update_slide_pill()
            self._sync_swap_button_state()
            self._refresh_thumb_tile_styles()

    def _cancel_story_builds(self) -> None:
        self._story_gen += 1
        self._story_rebuild_timer.stop()
        for _w, flag in list(self._story_workers.values()):
            flag.set()

    def _mark_story_dirty(self, *, debounce: bool = True) -> None:
        self._story_html_dirty = True
        if self._view_mode == "story" and self._has_started and self._report is not None:
            if debounce:
                self._story_rebuild_timer.start()
            else:
                self._rebuild_live_story()

    def _rebuild_live_story(self) -> None:
        eff_report = self._effective_report()
        checked_ids = self.get_checked_slide_ids()
        if eff_report is None or not checked_ids:
            self._lbl_story_status.setText("Check at least one slide to preview the animated story.")
            self._lbl_story_status.show()
            self._story_player.hide()
            return

        self._cancel_story_builds()
        gen = self._story_gen
        flag = threading.Event()
        self._lbl_story_status.setText(f"Building animated story… 0 / {len(checked_ids)}")
        self._lbl_story_status.show()
        self._story_player.set_paused(True)
        self._story_player.hide()

        worker = _LiveStoryPreviewWorker(
            gen,
            eff_report,
            self.repo,
            checked_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            music_path=self._music_path,
            cancel_flag=flag,
        )
        worker.signals.progress.connect(self._on_live_story_progress, Qt.ConnectionType.QueuedConnection)
        worker.signals.ready.connect(self._on_live_story_ready, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(self._on_live_story_failed, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_live_story_finished, Qt.ConnectionType.QueuedConnection)
        self._story_workers[gen] = (worker, flag)
        self._pool.start(worker)

    @Slot(int, int, int, str)
    def _on_live_story_progress(self, generation: int, done: int, total: int, _sid: str) -> None:
        if generation != self._story_gen:
            return
        self._lbl_story_status.setText(f"Building animated story… {done} / {total}")

    @Slot(int, object)
    def _on_live_story_ready(self, generation: int, scenes: list[dict[str, Any]]) -> None:
        if generation != self._story_gen:
            return
        self._story_html_dirty = False
        yr_label = self._report.year_label if self._report is not None else "Year in Review"
        self._story_player.set_scenes(
            scenes,
            aspect_id=self._aspect_id,
            year_label=yr_label,
            start_index=0,
            auto_play=(self._view_mode == "story"),
        )
        self._story_player.set_music_path(self._music_path)
        self._story_loaded = True
        if self._view_mode == "story":
            self._lbl_story_status.hide()
            self._story_player.show()

    @Slot(int, str)
    def _on_live_story_failed(self, generation: int, err: str) -> None:
        if generation != self._story_gen:
            return
        self._lbl_story_status.setText(f"Could not build animated preview: {err}")
        self._lbl_story_status.show()

    @Slot(int)
    def _on_live_story_finished(self, generation: int) -> None:
        self._story_workers.pop(int(generation), None)

    def set_view_mode(self, mode: str) -> None:
        """Switch between native 60 FPS 'story' playback and fast 'slides' editor mode."""
        target = "story" if mode == "story" else "slides"
        self._view_mode = target
        self._sync_mode_toggle_ui()
        if target == "story":
            if self._report is not None and (self._story_html_dirty or not self._story_loaded):
                self._rebuild_live_story()
            elif self._story_loaded and self._story_player.has_scenes():
                self._lbl_story_status.hide()
                self._story_player.show()
        else:
            self._pause_embedded_story()
            if self._report is not None:
                self._display_or_render_active_slide()

    def set_aspect_ratio(self, aspect_id: str) -> None:
        if aspect_id not in REVIEW_ASPECTS or aspect_id == self._aspect_id:
            return
        self._aspect_id = aspect_id
        for k, b in self._aspect_btns.items():
            b.blockSignals(True)
            b.setChecked(k == aspect_id)
            b.blockSignals(False)
        self._render_active_and_strip()
        self._mark_story_dirty()

    def set_palette(self, palette_id: str) -> None:
        if palette_id not in REVIEW_PALETTES or palette_id == self._palette_id:
            return
        self._palette_id = palette_id
        for pid, b in self._palette_btns.items():
            b.blockSignals(True)
            b.setChecked(pid == palette_id)
            b.blockSignals(False)
            b.setStyleSheet(_palette_btn_style(pid, pid == palette_id))
        self._render_active_and_strip()
        self._mark_story_dirty()

    def set_privacy_mode(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._privacy_mode:
            return
        self._privacy_mode = val
        if self._report is not None:
            self._rebuild_slide_list(preserve_checks=True)
            self._render_active_and_strip()
            self._mark_story_dirty()

    def set_exclude_docs(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self._exclude_docs:
            return
        self._exclude_docs = val
        self._slide_offsets.clear()
        self._start_stats_load(fetch_years=False)

    def _effective_report(self) -> YearInReviewReport | None:
        if self._report is None:
            return None
        return build_report_with_slide_overrides(self._report, self._slide_offsets)

    def _sync_swap_button_state(self) -> None:
        if hasattr(self, "btn_swap_slide_photos"):
            self.btn_swap_slide_photos.setEnabled(
                slide_supports_photo_swap(self._report, self._active_slide_id)
            )

    def swap_active_slide_photos(self) -> bool:
        """Rotate candidate photos strictly for the active slide without re-querying SQLite."""
        sid = self._active_slide_id
        if not slide_supports_photo_swap(self._report, sid):
            return False
        self._slide_offsets[sid] = int(self._slide_offsets.get(sid, 0)) + 1
        self._queue_preview_render([sid])
        self._mark_story_dirty()
        return True

    def view_active_slide_in_gallery(self) -> dict[str, Any] | None:
        """Emit the active slide's Gallery filter descriptor for navigation."""
        target = resolve_slide_gallery_target(self._effective_report(), self._active_slide_id)
        if target is None:
            return None
        self.view_in_gallery_requested.emit(target)
        return target

    def choose_music(self) -> Path | None:
        """Open a file picker for an optional local background music track."""
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Background Music",
            str(self._music_path.parent) if self._music_path else str(_default_export_dir("music")),
            "Audio Files (*.mp3 *.wav *.flac *.m4a *.aac *.ogg);;All Files (*)",
        )
        if not chosen:
            return None
        _remember_export_dir("music", Path(chosen).parent)
        return self.set_music_path(chosen)

    def _sync_live_story_music(self) -> None:
        """Hot-swap or clear background music on the native story player in 0 ms."""
        if hasattr(self, "_story_player"):
            self._story_player.set_music_path(self._music_path)

    def set_music_path(self, path: str | Path | None) -> Path | None:
        """Set or clear the local soundtrack path used across Story preview, HTML, and MP4."""
        if not path:
            self.clear_music()
            return None
        p = Path(path)
        self._music_path = p
        if hasattr(self, "btn_choose_music"):
            label = p.name if len(p.name) <= 24 else f"{p.name[:21]}…"
            self.btn_choose_music.setText(label)
            self.btn_choose_music.setToolTip(str(p))
        if hasattr(self, "btn_clear_music"):
            self.btn_clear_music.show()
        self._sync_live_story_music()
        return p

    def clear_music(self) -> None:
        """Clear the selected background music track."""
        self._music_path = None
        if hasattr(self, "btn_choose_music"):
            self.btn_choose_music.setText("Background Music…")
            self.btn_choose_music.setToolTip(
                "Choose a local MP3/WAV/M4A soundtrack for Story preview, fullscreen, HTML export, and MP4 video"
            )
        if hasattr(self, "btn_clear_music"):
            self.btn_clear_music.hide()
        self._sync_live_story_music()

    def _update_start_button_label(self) -> None:
        if not hasattr(self, "btn_start_review"):
            return
        if self._selected_year is not None:
            self.btn_start_review.setText(f"Build {self._selected_year} Recap")
        else:
            self.btn_start_review.setText("Build All Time Recap")

    def _populate_year_combos(self, years: list[int], selected_year: int | None) -> None:
        self._available_years = list(years)
        for cmb in (self.cmb_year, getattr(self, "cmb_start_year", None)):
            if cmb is None:
                continue
            cmb.blockSignals(True)
            cmb.clear()
            for y in years:
                cmb.addItem(str(y), y)
            cmb.addItem("All Time", None)
            if selected_year is not None and selected_year in years:
                cmb.setCurrentIndex(years.index(selected_year))
            else:
                cmb.setCurrentIndex(cmb.count() - 1)
            cmb.blockSignals(False)
        self._selected_year = selected_year
        self._update_start_button_label()

    def _on_start_year_combo_changed(self, idx: int) -> None:
        if idx < 0 or self.cmb_start_year.count() == 0:
            return
        self._selected_year = self.cmb_start_year.currentData()
        self.cmb_year.blockSignals(True)
        if 0 <= idx < self.cmb_year.count():
            self.cmb_year.setCurrentIndex(idx)
        self.cmb_year.blockSignals(False)
        self._update_start_button_label()

    def start_build(self, mode: str | None = None) -> None:
        """Transition from the year-picker start screen and build the selected recap."""
        if mode is not None:
            self._view_mode = "story" if mode == "story" else "slides"
        self._has_started = True
        self._sync_mode_toggle_ui()
        self._canvas_stack.setCurrentWidget(self._preview_page)
        self._slide_offsets.clear()
        self._story_html_dirty = True
        self._start_stats_load(fetch_years=False)

    def _start_years_load(self) -> None:
        self._cancel_stats()
        gen = self._stats_gen
        flag = threading.Event()
        worker = _YearsOnlyWorker(
            self.repo,
            gen,
            include_private=self.include_private,
            cancel_flag=flag,
        )
        worker.signals.ready.connect(self._on_years_ready, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(self._on_stats_finished, Qt.ConnectionType.QueuedConnection)
        self._stats_workers[gen] = (worker, flag)
        self._pool.start(worker)

    @Slot(int, list)
    def _on_years_ready(self, generation: int, years: list[int]) -> None:
        if generation != self._stats_gen:
            return
        sel = self._selected_year
        if sel is None and years:
            sel = pick_default_review_year(years)
        self._populate_year_combos(years, sel)

    def reshuffle_highlights(self) -> None:
        self._highlight_seed += 1
        self._slide_offsets.clear()
        if not self._has_started:
            return
        self._start_stats_load(fetch_years=False)

    def _on_year_combo_changed(self, idx: int) -> None:
        if self.cmb_year.count() == 0:
            return
        self._selected_year = self.cmb_year.currentData()
        if hasattr(self, "cmb_start_year"):
            self.cmb_start_year.blockSignals(True)
            if 0 <= idx < self.cmb_start_year.count():
                self.cmb_start_year.setCurrentIndex(idx)
            self.cmb_start_year.blockSignals(False)
        self._update_start_button_label()
        self._slide_offsets.clear()
        if self._has_started:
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
        self._sync_swap_button_state()
        self._refresh_thumb_tile_styles()
        if self._view_mode == "story" and self._story_loaded and self._story_player.has_scenes():
            checked_ids = self.get_checked_slide_ids()
            if slide_id in checked_ids:
                self._story_player.go_to(checked_ids.index(slide_id), transition=True)
        else:
            self._display_or_render_active_slide()

    def _on_slide_check_changed(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid:
            self._checked_slides[str(sid)] = item.checkState() == Qt.CheckState.Checked
            self._refresh_thumb_tile_styles()
            self._mark_story_dirty()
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
            self._populate_year_combos(years, report.year)
        elif self.cmb_year.count() == 0:
            self._populate_year_combos([], None)

        self._report = report
        self._rebuild_slide_list(preserve_checks=True)
        self._sync_swap_button_state()
        self._render_active_and_strip()
        self._mark_story_dirty(debounce=False)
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
        return (
            yr,
            self._aspect_id,
            self._palette_id,
            self._privacy_mode,
            self._exclude_docs,
            self._highlight_seed,
            slide_id,
            int(self._slide_offsets.get(slide_id, 0)),
        )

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
        eff_report = self._effective_report()
        if eff_report is None or not slide_ids:
            return
        self._render_gen += 1
        gen = self._render_gen
        flag = threading.Event()
        worker = _SlidePreviewWorker(
            gen,
            eff_report,
            self.repo,
            slide_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            exclude_docs=self._exclude_docs,
            highlight_seed=self._highlight_seed,
            slide_offsets=self._slide_offsets,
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

    def open_story_fullscreen(self) -> None:
        """Open the native 60 FPS animated story fullscreen (0 ms shared QPixmap handoff)."""
        if self._story_loaded and self._story_player.has_scenes() and not self._story_html_dirty:
            self._pause_embedded_story()
            yr_label = self._report.year_label if self._report is not None else "Year in Review"
            dlg = YearInReviewFullscreenStoryDialog(
                self._story_player.prepared_scenes(),
                aspect_id=self._aspect_id,
                year_label=yr_label,
                start_index=0,
                music_path=self._music_path,
                parent=self,
            )
            self._active_story_fs_dlg = dlg
            dlg.showFullScreen()
            dlg.exec()
            last_idx = dlg.player.current_index()
            dlg.cleanup()
            self._active_story_fs_dlg = None
            if self._story_player.has_scenes():
                self._story_player.go_to(last_idx, transition=False)
                self._story_player.set_paused(True)
            return
        self.play_slideshow()

    def play_slideshow(self) -> None:
        self._pause_embedded_story()
        if (
            self._view_mode == "story"
            and self._story_loaded
            and self._story_player.has_scenes()
            and not self._story_html_dirty
        ):
            self.open_story_fullscreen()
            return
        eff_report = self._effective_report()
        if eff_report is None:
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
            eff_report,
            self.repo,
            checked_specs,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            start_index=0,
            music_path=self._music_path,
            parent=self,
        )
        self._active_slideshow = dlg
        dlg.showFullScreen()
        dlg.exec()
        dlg.cleanup()
        self._active_slideshow = None

    def _show_export_complete_dialog(
        self,
        target: Path,
        *,
        heading: str,
        primary_label: str,
        is_folder: bool = False,
    ) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        dlg = _ExportCompleteDialog(
            target,
            heading=heading,
            primary_label=primary_label,
            is_folder=is_folder,
            theme_name=self._theme_name,
            parent=self,
        )
        dlg.exec()

    def export_current_slide(self, target_path: str | Path | None = None, *, show_complete: bool = True) -> Path | None:
        eff_report = self._effective_report()
        if eff_report is None or not self._slides:
            return None
        yr_slug = eff_report.year_label.replace(" ", "_")
        default_name = f"{yr_slug}_{self._active_slide_id}.png"
        if target_path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Year in Review Slide",
                str(_default_export_dir("slide") / default_name),
                "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
            )
            if not chosen:
                return None
            out_path = Path(chosen)
            _remember_export_dir("slide", out_path.parent)
        else:
            out_path = Path(target_path)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideSingleExportWorker(
            gen,
            eff_report,
            self.repo,
            self._active_slide_id,
            out_path,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            cancel_flag=flag,
        )

        def _on_single_done(_g: int, p: str) -> None:
            p_obj = Path(p)
            self.status_message.emit(f"Exported slide: {p_obj.name}", 4500)
            if show_complete:
                self._show_export_complete_dialog(
                    p_obj,
                    heading="Slide Exported",
                    primary_label="Open Image",
                )

        worker.signals.completed.connect(_on_single_done, Qt.ConnectionType.QueuedConnection)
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
        eff_report = self._effective_report()
        if eff_report is None:
            return None
        checked_ids = self.get_checked_slide_ids()
        if not checked_ids:
            return None
        if output_dir is None:
            chosen = QFileDialog.getExistingDirectory(
                self,
                "Export Year in Review Slides",
                str(_default_export_dir("slides")),
            )
            if not chosen:
                return None
            out_dir = Path(chosen)
            _remember_export_dir("slides", out_dir)
        else:
            out_dir = Path(output_dir)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideBatchExportWorker(
            gen,
            eff_report,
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
            _style_progress_dialog(prog, self._theme_name)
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
            if show_progress:
                self._show_export_complete_dialog(
                    out_dir,
                    heading=f"Exported {len(written)} Slides",
                    primary_label="Open Folder",
                    is_folder=True,
                )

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

    def export_video(self, target_path: str | Path | None = None, *, show_progress: bool = True) -> Path | None:
        """Export checked Year in Review slides as an animated MP4 recap video off-thread."""
        eff_report = self._effective_report()
        if eff_report is None:
            return None
        checked_ids = self.get_checked_slide_ids()
        if not checked_ids:
            return None
        yr_slug = eff_report.year_label.replace(" ", "_")
        default_name = f"{yr_slug}_Year_in_Review.mp4"
        if target_path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Recap Video",
                str(_default_export_dir("video") / default_name),
                "MP4 Video (*.mp4)",
            )
            if not chosen:
                return None
            out_path = Path(chosen)
            if out_path.suffix.lower() != ".mp4":
                out_path = out_path.with_suffix(".mp4")
            _remember_export_dir("video", out_path.parent)
        else:
            out_path = Path(target_path)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideVideoExportWorker(
            gen,
            eff_report,
            self.repo,
            out_path,
            checked_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            music_path=self._music_path,
            cancel_flag=flag,
        )

        prog: QProgressDialog | None = None
        if show_progress:
            prog = QProgressDialog("Rendering video… 0%", "Cancel", 0, 100, self)
            prog.setWindowTitle("Export Recap Video")
            prog.setWindowModality(Qt.WindowModality.WindowModal)
            prog.setAutoClose(True)
            _style_progress_dialog(prog, self._theme_name)
            prog.canceled.connect(flag.set)
            prog.show()

        def _on_prog(g: int, done: int, total: int, sid: str) -> None:
            if prog is not None and g == gen:
                pct = int(round((done * 100.0) / max(1, total)))
                prog.setValue(max(0, min(100, pct)))
                prog.setLabelText(f"Rendering video… {pct}% ({sid})")

        def _on_done(g: int, written: str) -> None:
            if prog is not None and g == gen:
                prog.close()
            p_obj = Path(written)
            self.status_message.emit(f"Exported video: {p_obj.name}", 5000)
            if show_progress:
                self._show_export_complete_dialog(
                    p_obj,
                    heading=f"Your {eff_report.year_label} Recap Video is Ready",
                    primary_label="Watch Video",
                )

        def _on_cancel(g: int) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit("Video export cancelled", 3500)

        def _on_err(g: int, err: str) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit(f"Video export failed: {err}", 5000)

        worker.signals.progress.connect(_on_prog, Qt.ConnectionType.QueuedConnection)
        worker.signals.completed.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        worker.signals.cancelled.connect(_on_cancel, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(_on_err, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(
            lambda g: self._export_workers.pop(int(g), None),
            Qt.ConnectionType.QueuedConnection,
        )
        self._export_workers[gen] = (worker, flag)
        self._pool.start(worker)
        return out_path

    def export_html(self, target_path: str | Path | None = None, *, show_progress: bool = True) -> Path | None:
        """Export checked Year in Review slides as an offline interactive HTML5 story off-thread."""
        eff_report = self._effective_report()
        if eff_report is None:
            return None
        checked_ids = self.get_checked_slide_ids()
        if not checked_ids:
            return None
        yr_slug = eff_report.year_label.replace(" ", "_")
        default_name = f"{yr_slug}_Year_in_Review.html"
        if target_path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export Interactive Story",
                str(_default_export_dir("html") / default_name),
                "HTML Story (*.html)",
            )
            if not chosen:
                return None
            out_path = Path(chosen)
            if out_path.suffix.lower() != ".html":
                out_path = out_path.with_suffix(".html")
            _remember_export_dir("html", out_path.parent)
        else:
            out_path = Path(target_path)

        self._export_gen += 1
        gen = self._export_gen
        flag = threading.Event()
        worker = _SlideHtmlExportWorker(
            gen,
            eff_report,
            self.repo,
            out_path,
            checked_ids,
            aspect_id=self._aspect_id,
            palette_id=self._palette_id,
            privacy_mode=self._privacy_mode,
            music_path=self._music_path,
            cancel_flag=flag,
        )

        prog: QProgressDialog | None = None
        if show_progress:
            prog = QProgressDialog("Building interactive story…", "Cancel", 0, len(checked_ids), self)
            prog.setWindowTitle("Export Interactive Story")
            prog.setWindowModality(Qt.WindowModality.WindowModal)
            prog.setAutoClose(True)
            _style_progress_dialog(prog, self._theme_name)
            prog.canceled.connect(flag.set)
            prog.show()

        def _on_prog(g: int, done: int, total: int, sid: str) -> None:
            if prog is not None and g == gen:
                prog.setMaximum(max(1, total))
                prog.setValue(done)
                prog.setLabelText(f"Packed slide {done} of {total}: {sid}")

        def _on_done(g: int, written: str) -> None:
            if prog is not None and g == gen:
                prog.close()
            p_obj = Path(written)
            self.status_message.emit(f"Exported story: {p_obj.name}", 5000)
            if show_progress:
                self._show_export_complete_dialog(
                    p_obj,
                    heading=f"Your {eff_report.year_label} Interactive Story is Ready",
                    primary_label="Open in Browser",
                )

        def _on_cancel(g: int) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit("Story export cancelled", 3500)

        def _on_err(g: int, err: str) -> None:
            if prog is not None and g == gen:
                prog.close()
            self.status_message.emit(f"Story export failed: {err}", 5000)

        worker.signals.progress.connect(_on_prog, Qt.ConnectionType.QueuedConnection)
        worker.signals.completed.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        worker.signals.cancelled.connect(_on_cancel, Qt.ConnectionType.QueuedConnection)
        worker.signals.failed.connect(_on_err, Qt.ConnectionType.QueuedConnection)
        worker.signals.finished.connect(
            lambda g: self._export_workers.pop(int(g), None),
            Qt.ConnectionType.QueuedConnection,
        )
        self._export_workers[gen] = (worker, flag)
        self._pool.start(worker)
        return out_path

    def save_highlights_album(self) -> int | None:
        """Create a Static Album from the report's curated highlights with collision-safe naming."""
        eff_report = self._effective_report()
        if eff_report is None or not eff_report.highlights:
            return None
        base_name = f"{eff_report.year_label} Highlights"
        existing = {str(a["name"]).lower() for a in self.repo.get_albums_with_counts()}
        name = base_name
        suffix = 2
        while name.lower() in existing:
            name = f"{base_name} ({suffix})"
            suffix += 1

        mids = [int(h.media_id) for h in eff_report.highlights]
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
        self._pause_embedded_story()
        if self._active_story_fs_dlg is not None:
            try:
                self._active_story_fs_dlg.cleanup()
                self._active_story_fs_dlg.close()
            except Exception:
                pass
            self._active_story_fs_dlg = None
        if self._active_slideshow is not None:
            try:
                self._active_slideshow.close()
            except Exception:
                pass
            self._active_slideshow = None
        self._cancel_story_builds()
        self._cancel_stats()
        self._cancel_renders()
        for _w, flag in list(self._export_workers.values()):
            flag.set()
        self._pool.waitForDone(2000)
        if hasattr(self, "_story_player"):
            self._story_player.cleanup()
        self._story_workers.clear()
        self._stats_workers.clear()
        self._render_workers.clear()
        self._export_workers.clear()
        self._preview_cache.clear()
