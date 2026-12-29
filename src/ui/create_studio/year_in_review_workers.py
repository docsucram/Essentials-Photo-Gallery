"""
Background QRunnable workers and image/dialog helpers for Year in Review Studio.

Keeps all stats queries, slide renders, PNG/JPEG exports, MP4 video exports, and
offline HTML5 story exports off the GUI thread (setAutoDelete(False), QueuedConnection,
zero off-thread QPixmap, thread-local SQLite cleanup in finally:).
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from PIL import Image
from PySide6.QtCore import QObject, QRunnable, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QFont, QImage
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressDialog, QPushButton, QVBoxLayout, QWidget

from src.core.year_in_review import (
    YearInReviewReport,
    build_year_in_review,
    get_available_review_years,
    pick_default_review_year,
)
from src.imaging.year_in_review_renderer import (
    SlideImageResolver,
    export_review_slides,
    render_review_slide,
)
from src.ui.theme_tokens import get_theme_tokens

logger = logging.getLogger(__name__)


def _pil_to_qimage(img: Image.Image) -> QImage:
    """Convert a PIL Image to an owned RGB QImage (safe on worker threads; never creates QPixmap)."""
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return qimg.copy()


def _pil_rgba_to_qimage(img: Image.Image) -> QImage:
    """Convert a PIL Image to an owned RGBA8888 QImage (safe on worker threads; never creates QPixmap)."""
    rgba = img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return qimg.copy()


def _atomic_save_pil_image(img: Image.Image, target_path: Path) -> Path:
    """Write a PIL Image atomically via temp file + os.replace()."""
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    ext = target_path.suffix.lower()
    pil_fmt = "JPEG" if ext in (".jpg", ".jpeg") else "PNG"
    fd, tmp_name = tempfile.mkstemp(
        prefix=".epg_yir_",
        suffix=target_path.suffix or ".png",
        dir=str(target_path.parent),
    )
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


def _close_repo_thread_connections(repo: Any) -> None:
    """Safely close thread-local SQLite connections owned by a worker thread."""
    engine = getattr(repo, "engine", None)
    if engine is not None and hasattr(engine, "close_thread_connections"):
        try:
            engine.close_thread_connections()
        except Exception:
            pass


def _style_progress_dialog(prog: QProgressDialog, theme_name: str) -> None:
    """Style a modal progress dialog with ThemeTokens and dark titlebar support."""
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


def _format_file_size(path: Path) -> str:
    """Return a readable file size string (e.g. '14.2 MB')."""
    try:
        n = float(path.stat().st_size)
    except OSError:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return ""


def _reveal_in_file_manager(target: Path) -> None:
    """Open the file's containing folder and select it on Windows Explorer."""
    try:
        if os.name == "nt" and target.is_file():
            norm = os.path.normpath(str(target))
            subprocess.Popen(["explorer.exe", f"/select,{norm}"])
            return
    except Exception:
        pass
    folder = target.parent if target.is_file() else target
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class _ExportCompleteDialog(QDialog):
    """ThemeTokens-styled completion dialog offering one-click open or reveal."""

    def __init__(
        self,
        target_path: Path,
        *,
        heading: str,
        primary_label: str,
        is_folder: bool = False,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.target_path = Path(target_path)
        self.is_folder = bool(is_folder)
        self.setWindowTitle(heading)
        self.setMinimumWidth(390)
        self.setModal(True)

        tok = get_theme_tokens(theme_name)
        self.setStyleSheet(
            f"QDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
            f"QLabel[uiRole=\"muted\"] {{ color: {tok.text_secondary}; }}"
            f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 5px; padding: 6px 14px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            f"QPushButton[uiRole=\"primary_btn\"] {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border: 1px solid {tok.accent}; }}"
            f"QPushButton[uiRole=\"primary_btn\"]:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        lbl_head = QLabel(heading, self)
        lbl_head.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
        lay.addWidget(lbl_head)

        if self.is_folder:
            meta_txt = str(self.target_path)
        else:
            sz = _format_file_size(self.target_path)
            meta_txt = f"{self.target_path.name} ({sz})\n{self.target_path.parent}" if sz else f"{self.target_path.name}\n{self.target_path.parent}"
        lbl_meta = QLabel(meta_txt, self)
        lbl_meta.setProperty("uiRole", "muted")
        lbl_meta.setWordWrap(True)
        lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(lbl_meta)

        lay.addSpacing(4)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)

        self.btn_reveal: QPushButton | None = None
        if not self.is_folder:
            self.btn_reveal = QPushButton("Show in Folder", self)
            self.btn_reveal.clicked.connect(self._on_reveal)
            btn_row.addWidget(self.btn_reveal)

        self.btn_primary = QPushButton(primary_label, self)
        self.btn_primary.setProperty("uiRole", "primary_btn")
        self.btn_primary.setDefault(True)
        self.btn_primary.clicked.connect(self._on_open_primary)
        btn_row.addWidget(self.btn_primary)

        lay.addLayout(btn_row)
        try:
            from src.ui.win32_frame import apply_windows_dark_titlebar

            apply_windows_dark_titlebar(self, bool(tok.is_dark))
        except Exception:
            pass

    def _on_open_primary(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.target_path)))
        self.accept()

    def _on_reveal(self) -> None:
        _reveal_in_file_manager(self.target_path)


class _YearsOnlySignals(QObject):
    ready = Signal(int, list)  # (generation, list[int] years)
    failed = Signal(int, str)
    finished = Signal(int)


class _YearsOnlyWorker(QRunnable):
    """Lightweight worker that fetches available review years without building full stats."""

    def __init__(
        self,
        repo: Any,
        generation: int,
        *,
        include_private: bool,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.repo = repo
        self.generation = int(generation)
        self.include_private = bool(include_private)
        self.cancel_flag = cancel_flag
        self.signals = _YearsOnlySignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            years = get_available_review_years(self.repo, include_private=self.include_private)
            if not self.cancel_flag.is_set():
                try:
                    self.signals.ready.emit(self.generation, list(years))
                except RuntimeError:
                    pass
        except Exception as exc:
            logger.debug("YearInReview years worker failed: %s", exc)
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            _close_repo_thread_connections(self.repo)
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass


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
                    target_year = pick_default_review_year(years)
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
            _close_repo_thread_connections(self.repo)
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
        slide_offsets: dict[str, int] | None = None,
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
        self.slide_offsets = dict(slide_offsets or {})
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
                    int(self.slide_offsets.get(sid, 0)),
                )
                try:
                    self.signals.rendered.emit(self.generation, key, sid, qimg)
                except RuntimeError:
                    return
        except Exception as exc:
            logger.debug("Slide preview render failed: %s", exc)
        finally:
            _close_repo_thread_connections(self.repo)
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
            _close_repo_thread_connections(self.repo)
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
            _close_repo_thread_connections(self.repo)
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, sid: str) -> None:
        try:
            self.signals.progress.emit(self.generation, int(done), int(total), str(sid))
        except RuntimeError:
            pass


class _SlideVideoExportSignals(QObject):
    progress = Signal(int, int, int, str)  # (generation, done, total, slide_id)
    completed = Signal(int, str)           # (generation, output_path)
    cancelled = Signal(int)
    failed = Signal(int, str)
    finished = Signal(int)


class _SlideVideoExportWorker(QRunnable):
    """Exports checked Year in Review slides as an animated MP4 recap off-thread."""

    def __init__(
        self,
        generation: int,
        report: YearInReviewReport,
        repo: Any,
        output_path: Path,
        slide_ids: list[str],
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        music_path: Path | None = None,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.report = report
        self.repo = repo
        self.output_path = Path(output_path)
        self.slide_ids = list(slide_ids)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.music_path = Path(music_path) if music_path else None
        self.cancel_flag = cancel_flag
        self.signals = _SlideVideoExportSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                try:
                    self.signals.cancelled.emit(self.generation)
                except RuntimeError:
                    pass
                return
            from src.imaging.year_in_review_video import export_review_video

            out = export_review_video(
                self.report,
                self.output_path,
                repo=self.repo,
                aspect=self.aspect_id,
                palette=self.palette_id,
                privacy_mode=self.privacy_mode,
                slide_ids=self.slide_ids,
                music_path=self.music_path,
                progress_cb=lambda done, total, sid: self._emit_progress(done, total, sid),
                cancel_cb=self.cancel_flag.is_set,
            )
            if out is None or self.cancel_flag.is_set():
                try:
                    self.signals.cancelled.emit(self.generation)
                except RuntimeError:
                    pass
            else:
                try:
                    self.signals.completed.emit(self.generation, str(out))
                except RuntimeError:
                    pass
        except Exception as exc:
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            _close_repo_thread_connections(self.repo)
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, sid: str) -> None:
        try:
            self.signals.progress.emit(self.generation, int(done), int(total), str(sid))
        except RuntimeError:
            pass


class _SlideHtmlExportSignals(QObject):
    progress = Signal(int, int, int, str)  # (generation, done, total, slide_id)
    completed = Signal(int, str)           # (generation, output_path)
    cancelled = Signal(int)
    failed = Signal(int, str)
    finished = Signal(int)


class _SlideHtmlExportWorker(QRunnable):
    """Exports checked Year in Review slides as a self-contained HTML5 story off-thread."""

    def __init__(
        self,
        generation: int,
        report: YearInReviewReport,
        repo: Any,
        output_path: Path,
        slide_ids: list[str],
        *,
        aspect_id: str,
        palette_id: str,
        privacy_mode: bool,
        music_path: Path | None = None,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.report = report
        self.repo = repo
        self.output_path = Path(output_path)
        self.slide_ids = list(slide_ids)
        self.aspect_id = aspect_id
        self.palette_id = palette_id
        self.privacy_mode = bool(privacy_mode)
        self.music_path = Path(music_path) if music_path else None
        self.cancel_flag = cancel_flag
        self.signals = _SlideHtmlExportSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                try:
                    self.signals.cancelled.emit(self.generation)
                except RuntimeError:
                    pass
                return
            from src.imaging.year_in_review_html import export_review_html

            out = export_review_html(
                self.report,
                self.output_path,
                repo=self.repo,
                aspect=self.aspect_id,
                palette=self.palette_id,
                privacy_mode=self.privacy_mode,
                slide_ids=self.slide_ids,
                music_path=self.music_path,
                progress_cb=lambda done, total, sid: self._emit_progress(done, total, sid),
                cancel_cb=self.cancel_flag.is_set,
            )
            if out is None or self.cancel_flag.is_set():
                try:
                    self.signals.cancelled.emit(self.generation)
                except RuntimeError:
                    pass
            else:
                try:
                    self.signals.completed.emit(self.generation, str(out))
                except RuntimeError:
                    pass
        except Exception as exc:
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            _close_repo_thread_connections(self.repo)
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, sid: str) -> None:
        try:
            self.signals.progress.emit(self.generation, int(done), int(total), str(sid))
        except RuntimeError:
            pass


class _LiveStoryPreviewSignals(QObject):
    progress = Signal(int, int, int, str)  # (generation, done, total, slide_id)
    ready = Signal(int, object)            # (generation, list[dict] scene payloads with QImages)
    failed = Signal(int, str)
    finished = Signal(int)


class _LiveStoryPreviewWorker(QRunnable):
    """Builds in-memory animated SlideScene QImage payloads for the native Qt story player."""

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
        music_path: Path | None = None,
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
        self.music_path = Path(music_path) if music_path else None
        self.cancel_flag = cancel_flag
        self.signals = _LiveStoryPreviewSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            from src.imaging.year_in_review_motion import build_slide_scene
            from src.imaging.year_in_review_renderer import REVIEW_PALETTES, SlideImageResolver
            from src.imaging.year_in_review_visuals import resolve_slide_palette
            from src.ui.create_studio.year_in_review_story_player import LIVE_STORY_MAX_DIM

            max_dim = LIVE_STORY_MAX_DIM.get(self.aspect_id, LIVE_STORY_MAX_DIM["widescreen"])
            base_palette = REVIEW_PALETTES.get(self.palette_id, REVIEW_PALETTES["vibrant_recap"])
            resolver = SlideImageResolver(self.repo, self.report)
            scenes: list[dict[str, Any]] = []
            total = len(self.slide_ids)

            for idx, sid in enumerate(self.slide_ids, 1):
                if self.cancel_flag.is_set():
                    return
                scene = build_slide_scene(
                    self.report,
                    sid,
                    resolver=resolver,
                    repo=self.repo,
                    palette_id=self.palette_id,
                    aspect_id=self.aspect_id,
                    target_size=max_dim,
                    privacy_mode=self.privacy_mode,
                )
                if self.cancel_flag.is_set():
                    return
                slide_pal = resolve_slide_palette(base_palette, sid)
                layers_out: list[dict[str, Any]] = []
                for ml in scene.layers:
                    layers_out.append(
                        {
                            "qimg": _pil_rgba_to_qimage(ml.image),
                            "x": float(ml.x),
                            "y": float(ml.y),
                            "w": float(ml.image.width),
                            "h": float(ml.image.height),
                            "enter_at_s": float(ml.enter_at_s),
                            "enter_dur_s": float(ml.enter_dur_s),
                            "motion_kind": str(ml.motion_kind),
                            "origin_x": float(ml.origin_x) if ml.origin_x is not None else None,
                            "origin_y": float(ml.origin_y) if ml.origin_y is not None else None,
                            "start_angle": float(ml.start_angle),
                        }
                    )
                scenes.append(
                    {
                        "id": str(sid),
                        "title": str(scene.title),
                        "w": int(scene.width),
                        "h": int(scene.height),
                        "duration_s": float(scene.duration_s),
                        "bg_qimg": _pil_to_qimage(scene.bg_rgb),
                        "amb1": str(slide_pal.get("grad_top") or slide_pal.get("bg") or "#1E293B"),
                        "amb2": str(slide_pal.get("accent") or slide_pal.get("grad_bot") or "#334155"),
                        "shake_at_s": float(scene.shake_at_s) if scene.shake_at_s is not None else None,
                        "layers": layers_out,
                    }
                )
                self._emit_progress(idx, total, sid)

            if self.cancel_flag.is_set():
                return
            try:
                self.signals.ready.emit(self.generation, scenes)
            except RuntimeError:
                pass
        except Exception as exc:
            logger.debug("Live story preview build failed: %s", exc)
            if not self.cancel_flag.is_set():
                try:
                    self.signals.failed.emit(self.generation, str(exc))
                except RuntimeError:
                    pass
        finally:
            _close_repo_thread_connections(self.repo)
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass

    def _emit_progress(self, done: int, total: int, sid: str) -> None:
        try:
            self.signals.progress.emit(self.generation, int(done), int(total), str(sid))
        except RuntimeError:
            pass
