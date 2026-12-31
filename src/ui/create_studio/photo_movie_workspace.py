"""Integrated Photo Movie / Motion Reel Workspace."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QIcon, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.imaging.photo_movie import (
    ASPECT_RATIOS,
    FIT_MODES,
    MOTION_STYLES,
    TITLE_CARD_DURATION_S,
    TRANSITION_STYLES,
    PhotoMovieClip,
    PhotoMovieConfig,
    PreparedMovieClip,
    active_clip_index_at_time,
    compute_movie_dimensions,
    prepare_movie_clip,
    render_timeline_frame_at_time,
    total_timeline_seconds,
)
from src.ui.create_studio.base import CreateWorkspaceBase, RibbonActionSpec
from src.ui.create_studio.shared_widgets import (
    AeroStudioSlider,
    StudioCardGroup,
    _cv2_to_qpixmap,
    build_studio_panel_qss,
    configure_studio_combobox,
    prompt_save_new_file,
    stop_qthread_safely,
)
from src.ui.create_studio.workers import PhotoMovieWorker
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import get_theme_tokens

_DURATION_OPTIONS = [
    ("2.5 seconds", 2.5),
    ("4 seconds", 4.0),
    ("6 seconds", 6.0),
    ("8 seconds", 8.0),
]

_RESOLUTION_OPTIONS = [
    ("Full HD (1920 px)", 1920),
    ("HD (1280 px)", 1280),
    ("Web Share (800 px)", 800),
]

_PREVIEW_LONG_EDGE = 640
_PLAY_INTERVAL_MS = 33
_SCRUB_MAX = 1000


def _fmt_time(seconds: float) -> str:
    s = max(0.0, float(seconds))
    mins = int(s // 60)
    rem = s - mins * 60
    return f"{mins}:{rem:04.1f}"


def _format_date_label(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    return text.split(" ")[0].replace(":", "-")[:10]


def _coerce_clips(
    source: Any,
    file_path: Path | Sequence[Path] | None = None,
) -> list[PhotoMovieClip]:
    """Normalize supported constructor inputs into ``list[PhotoMovieClip]`` without blocking I/O."""
    if isinstance(source, np.ndarray):
        fp = Path(file_path) if isinstance(file_path, (str, Path)) else None
        return [PhotoMovieClip(path=fp, image_bgr=source.copy())]

    clips: list[PhotoMovieClip] = []
    if isinstance(source, (list, tuple)):
        fp_list = list(file_path) if isinstance(file_path, (list, tuple)) else []
        for idx, item in enumerate(source):
            if isinstance(item, PhotoMovieClip):
                clips.append(item)
            elif isinstance(item, dict):
                p_raw = item.get("file_path") or item.get("path")
                fp = Path(p_raw) if p_raw else (Path(fp_list[idx]) if idx < len(fp_list) and fp_list[idx] else None)
                img = item.get("image_bgr")
                clips.append(
                    PhotoMovieClip(
                        path=fp,
                        image_bgr=img.copy() if isinstance(img, np.ndarray) else None,
                        date_label=_format_date_label(item.get("date_label") or item.get("date_taken")),
                        location_label=str(item.get("location_label") or item.get("location_name") or "").strip(),
                        caption=str(item.get("caption") or "").strip(),
                        focus_xy=item.get("focus_xy"),
                        face_boxes=item.get("face_boxes"),
                    )
                )
            elif isinstance(item, (str, Path)):
                clips.append(PhotoMovieClip(path=Path(item)))
            elif isinstance(item, np.ndarray) and item.size > 0:
                fp = Path(fp_list[idx]) if idx < len(fp_list) and fp_list[idx] else None
                clips.append(PhotoMovieClip(path=fp, image_bgr=item.copy()))
    return clips


class _MoviePrepSignals(QObject):
    finished = Signal(int, object, object, str)  # (gen, prepared_list, proxy_size, err_msg)


class _MoviePrepWorker(QRunnable):
    def __init__(
        self,
        gen: int,
        clips: list[PhotoMovieClip],
        aspect: str,
        fit_mode: str,
        show_captions: bool,
        signals: _MoviePrepSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._clips = clips
        self._aspect = aspect
        self._fit_mode = fit_mode
        self._show_captions = show_captions
        self._signals = signals

    def run(self) -> None:
        prepared: list[PreparedMovieClip] = []
        proxy_size = (640, 360)
        err = ""
        try:
            first_sz = (1920, 1080)
            for c in self._clips:
                if c.image_bgr is not None and c.image_bgr.size > 0:
                    first_sz = (c.image_bgr.shape[1], c.image_bgr.shape[0])
                    break
                if c.path is not None and c.path.is_file():
                    from src.utils.paths import is_cloud_only_file

                    if is_cloud_only_file(c.path):
                        continue
                    from PIL import Image, ImageOps

                    try:
                        with Image.open(str(c.path)) as im:
                            im = ImageOps.exif_transpose(im)
                            first_sz = im.size
                        break
                    except Exception:
                        continue
            proxy_size = compute_movie_dimensions(
                self._aspect, first_sz, max_long_edge=_PREVIEW_LONG_EDGE
            )
            for clip in self._clips:
                prepared.append(
                    prepare_movie_clip(
                        clip,
                        proxy_size,
                        fit_mode=self._fit_mode,
                        show_captions=self._show_captions,
                    )
                )
        except Exception as exc:
            err = str(exc)
        try:
            self._signals.finished.emit(self._gen, prepared, proxy_size, err)
        except RuntimeError:
            pass


class PhotoMovieWorkspace(CreateWorkspaceBase):
    """Full-window integrated Photo Movie / Motion Reel workspace."""

    workspace_id = "photo_movie"
    display_title = "Photo Movie"
    tool_save_label = "Photo Movie"

    def __init__(
        self,
        clips_or_image: np.ndarray | Sequence[Any],
        file_path: Path | Sequence[Path] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._clips: list[PhotoMovieClip] = _coerce_clips(clips_or_image, file_path)
        self.file_path: Path | None = next((c.path for c in self._clips if c.path is not None), None)
        self.output_dir = self.file_path.parent if self.file_path else Path.home()

        self._prepared_clips: list[PreparedMovieClip] = []
        self._proxy_size: tuple[int, int] = (640, 360)
        self._selected_clip_idx: int = 0
        self._playhead_s: float = 0.0
        self._playing: bool = True
        self._dirty: bool = False
        self._closed: bool = False

        self._worker: PhotoMovieWorker | None = None
        self._prep_gen: int = 0
        self._prep_worker: _MoviePrepWorker | None = None
        self._prep_signals = _MoviePrepSignals(self)
        self._prep_signals.finished.connect(
            self._on_prep_finished, Qt.ConnectionType.QueuedConnection
        )

        self._music_path: Path | None = None
        self._music_player: Any = None
        self._audio_output: Any = None

        self._play_timer = QTimer(self)
        self._play_timer.setInterval(_PLAY_INTERVAL_MS)
        self._play_timer.timeout.connect(self._on_play_tick)

        self._intensity_debounce_timer = QTimer(self)
        self._intensity_debounce_timer.setSingleShot(True)
        self._intensity_debounce_timer.setInterval(90)
        self._intensity_debounce_timer.timeout.connect(self._render_current_frame)

        self._reprep_timer = QTimer(self)
        self._reprep_timer.setSingleShot(True)
        self._reprep_timer.setInterval(90)
        self._reprep_timer.timeout.connect(self._start_proxy_prep)

        self._thumb_buttons: list[QPushButton] = []

        self._build_canvas_ui()
        self._build_inspector_ui()
        self._build_bottom_tray_ui()
        self.apply_theme_mode("wlpg_aero")
        self._update_res_summary()
        self.lbl_status.setText("Preparing movie clips…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self._start_proxy_prep()

    # ------------------------------------------------------------------
    # Workspace Contract
    # ------------------------------------------------------------------
    def inspector_widget(self) -> QWidget:
        return self._inspector_root

    def bottom_tray_widget(self) -> QWidget:
        return self._tray_root

    def tray_title(self) -> str:
        return "Storyboard & Timeline"

    def ribbon_actions(self) -> list[RibbonActionSpec]:
        return [
            RibbonActionSpec("toggle_play", "Pause", "pause", "Play or pause preview (Space)", group="Playback", large=True),
            RibbonActionSpec("add_photos", "Add\nPhotos…", "folder_open", "Add more photos to the movie", group="Movie", large=True),
            RibbonActionSpec("choose_music", "Music…", "slideshow", "Choose an optional background music track", group="Movie", large=True),
            RibbonActionSpec("reset_movie", "Reset", "revert", "Reset movie settings to defaults", group="Movie", large=True),
        ]

    def ribbon_action_states(self) -> dict[str, dict[str, Any]]:
        running = self._worker is not None and self._worker.isRunning()
        return {
            "create_ws_save": {"enabled": not running and len(self._clips) > 0, "text": "Export..."},
            "toggle_play": {
                "enabled": not running and len(self._prepared_clips) > 0,
                "text": "Pause" if self._playing else "Play",
                "icon_kind": "pause" if self._playing else "play",
            },
            "add_photos": {"enabled": not running},
            "choose_music": {"enabled": not running},
            "reset_movie": {"enabled": not running},
        }

    def handle_ribbon_action(self, action_id: str) -> None:
        if action_id == "toggle_play":
            self._toggle_playback()
        elif action_id == "add_photos":
            self._on_add_photos()
        elif action_id == "choose_music":
            self._on_choose_music()
        elif action_id == "reset_movie":
            self._reset_settings()
        else:
            super().handle_ribbon_action(action_id)

    def has_unsaved_changes(self) -> bool:
        return bool(self._dirty) and self.saved_file_path is None

    def save_result(self) -> Path | None:
        self._start_export()
        return self.saved_file_path

    def handle_key_press(self, event: QKeyEvent) -> bool:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._toggle_playback()
            return True
        if event.key() == Qt.Key.Key_Left:
            self._jump_to_clip(max(0, self._selected_clip_idx - 1))
            return True
        if event.key() == Qt.Key.Key_Right:
            self._jump_to_clip(min(len(self._clips) - 1, self._selected_clip_idx + 1))
            return True
        return False

    def apply_theme_mode(self, theme_name: str) -> None:
        super().apply_theme_mode(theme_name)
        tok = get_theme_tokens(self._theme_name)
        qss = build_studio_panel_qss(self._theme_name)
        self.setStyleSheet(qss)
        self._inspector_root.setStyleSheet(qss)
        self._tray_root.setStyleSheet(qss)
        canvas_bg = "#111318" if tok.is_dark else "#232730"
        self.lbl_preview.setStyleSheet(f"background-color: {canvas_bg}; border: none;")
        self.lbl_status.setStyleSheet(f"color: {tok.text_secondary}; font-size: 9pt; background: transparent;")
        self.lbl_res.setStyleSheet(f"color: {tok.text_secondary}; font-size: 9pt; background: transparent;")
        self.lbl_scrub_time.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;")
        self._refresh_storyboard_styles()

    def cleanup(self) -> None:
        self._closed = True
        self._prep_gen += 1
        self._play_timer.stop()
        self._intensity_debounce_timer.stop()
        self._reprep_timer.stop()
        self._teardown_music_player()
        stop_qthread_safely(self._worker, timeout_ms=3000)
        self._worker = None

    # ------------------------------------------------------------------
    # Config & Export Summary
    # ------------------------------------------------------------------
    def current_config(self) -> PhotoMovieConfig:
        aspect = str(self.cmb_aspect.currentData() or "widescreen")
        fit_mode = str(self.cmb_fit.currentData() or "fill")
        motion_style = str(self.cmb_motion.currentData() or "ken_burns")
        transition_style = str(self.cmb_transition.currentData() or "crossfade")
        dur_s = float(self.cmb_duration.currentData() or 4.0)
        max_edge = int(self.cmb_max_res.currentData() or 1920)
        fmt_idx = self.cmb_format.currentIndex()
        fps = 30 if fmt_idx == 0 else 15
        return PhotoMovieConfig(
            aspect=aspect,
            max_long_edge=max_edge,
            fps=fps,
            clip_duration_s=dur_s,
            transition_s=0.7,
            transition_style=transition_style,
            motion_style=motion_style,
            fit_mode=fit_mode,
            motion_intensity=self.sld_intensity.value() / 100.0,
            title_text=self.txt_title.text().strip(),
            show_captions=self.chk_captions.isChecked(),
            music_path=self._music_path,
        )

    def _update_res_summary(self) -> None:
        cfg = self.current_config()
        first_sz = (1920, 1080)
        if self._clips:
            c0 = self._clips[0]
            if c0.image_bgr is not None and c0.image_bgr.size > 0:
                first_sz = (c0.image_bgr.shape[1], c0.image_bgr.shape[0])
        ew, eh = compute_movie_dimensions(cfg.aspect, first_sz, max_long_edge=cfg.max_long_edge)
        total_s = total_timeline_seconds(len(self._clips), cfg)
        self.lbl_res.setText(f"Export: {ew} × {eh} @ {cfg.fps}fps · {total_s:.1f}s")
        self._update_scrub_labels()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_canvas_ui(self) -> None:
        self.setObjectName("StudioCanvasRoot")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.lbl_preview = QLabel(self)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumHeight(240)
        lay.addWidget(self.lbl_preview, 1)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setVisible(False)
        lay.addWidget(self.progress_bar)

        bottom_bar = QFrame(self)
        bottom_bar.setObjectName("StudioTrayRoot")
        b_lay = QHBoxLayout(bottom_bar)
        b_lay.setContentsMargins(10, 4, 10, 4)
        b_lay.setSpacing(10)

        self.lbl_status = QLabel("Photo Movie Preview", bottom_bar)
        b_lay.addWidget(self.lbl_status, 1)

        self.lbl_res = QLabel("", bottom_bar)
        b_lay.addWidget(self.lbl_res)
        lay.addWidget(bottom_bar)

    def _build_inspector_ui(self) -> None:
        self._inspector_root = QWidget()
        self._inspector_root.setObjectName("StudioInspectorRoot")
        self._inspector_root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        vbox = QVBoxLayout(self._inspector_root)
        vbox.setContentsMargins(4, 4, 4, 8)
        vbox.setSpacing(8)

        # 1. Style & Framing
        grp_style = StudioCardGroup("Style & Framing", self._inspector_root)
        grp_style.add_widget(QLabel("Aspect Ratio:", grp_style))
        self.cmb_aspect = configure_studio_combobox(QComboBox(grp_style))
        for key, (label, _rw, _rh) in ASPECT_RATIOS.items():
            self.cmb_aspect.addItem(label, key)
        self.cmb_aspect.currentIndexChanged.connect(self._on_reprep_setting_changed)
        grp_style.add_widget(self.cmb_aspect)

        grp_style.add_widget(QLabel("Photo Framing:", grp_style))
        self.cmb_fit = configure_studio_combobox(QComboBox(grp_style))
        for key, label in FIT_MODES.items():
            self.cmb_fit.addItem(label, key)
        self.cmb_fit.currentIndexChanged.connect(self._on_reprep_setting_changed)
        grp_style.add_widget(self.cmb_fit)

        grp_style.add_widget(QLabel("Motion Style:", grp_style))
        self.cmb_motion = configure_studio_combobox(QComboBox(grp_style))
        for key, label in MOTION_STYLES.items():
            self.cmb_motion.addItem(label, key)
        self.cmb_motion.currentIndexChanged.connect(self._on_live_setting_changed)
        grp_style.add_widget(self.cmb_motion)

        lbl_i_hdr = QHBoxLayout()
        lbl_i_hdr.addWidget(QLabel("Motion Strength:", grp_style))
        lbl_i_hdr.addStretch(1)
        self.lbl_intensity_val = QLabel("55%", grp_style)
        lbl_i_hdr.addWidget(self.lbl_intensity_val)
        grp_style.add_layout(lbl_i_hdr)

        self.sld_intensity = AeroStudioSlider(0, 100, 55, grp_style)
        self.sld_intensity.valueChanged.connect(self._on_intensity_changed)
        grp_style.add_widget(self.sld_intensity)

        grp_style.add_widget(QLabel("Transition:", grp_style))
        self.cmb_transition = configure_studio_combobox(QComboBox(grp_style))
        for key, label in TRANSITION_STYLES.items():
            self.cmb_transition.addItem(label, key)
        self.cmb_transition.currentIndexChanged.connect(self._on_live_setting_changed)
        grp_style.add_widget(self.cmb_transition)
        vbox.addWidget(grp_style)

        # 2. Titles & Soundtrack
        grp_titles = StudioCardGroup("Titles & Soundtrack", self._inspector_root)
        grp_titles.add_widget(QLabel("Opening Title (optional):", grp_titles))
        self.txt_title = QLineEdit(grp_titles)
        self.txt_title.setPlaceholderText("e.g. Summer in Cornwall")
        self.txt_title.textChanged.connect(self._on_title_changed)
        grp_titles.add_widget(self.txt_title)

        self.chk_captions = QCheckBox("Show date & place captions", grp_titles)
        self.chk_captions.setChecked(False)
        self.chk_captions.toggled.connect(self._on_reprep_setting_changed)
        grp_titles.add_widget(self.chk_captions)

        music_row = QHBoxLayout()
        music_row.setSpacing(4)
        self.btn_choose_music = QPushButton("Background Music…", grp_titles)
        self.btn_choose_music.setToolTip("Choose a local MP3, WAV, FLAC, M4A, or OGG soundtrack")
        self.btn_choose_music.clicked.connect(self._on_choose_music)
        music_row.addWidget(self.btn_choose_music, 1)

        self.btn_clear_music = QPushButton("×", grp_titles)
        self.btn_clear_music.setFixedSize(26, 26)
        self.btn_clear_music.setToolTip("Remove background music")
        self.btn_clear_music.clicked.connect(self._on_clear_music)
        self.btn_clear_music.setVisible(False)
        music_row.addWidget(self.btn_clear_music)
        grp_titles.add_layout(music_row)
        vbox.addWidget(grp_titles)

        # 3. Timing & Export
        grp_export = StudioCardGroup("Timing & Export", self._inspector_root)
        grp_export.add_widget(QLabel("Seconds per Photo:", grp_export))
        self.cmb_duration = configure_studio_combobox(QComboBox(grp_export))
        for label, secs in _DURATION_OPTIONS:
            self.cmb_duration.addItem(label, secs)
        self.cmb_duration.setCurrentIndex(1)
        self.cmb_duration.currentIndexChanged.connect(self._on_live_setting_changed)
        grp_export.add_widget(self.cmb_duration)

        grp_export.add_widget(QLabel("Format:", grp_export))
        self.cmb_format = configure_studio_combobox(QComboBox(grp_export))
        self.cmb_format.addItems(["MP4 Video (H.264)", "Animated GIF", "Animated WebP"])
        self.cmb_format.currentIndexChanged.connect(lambda _i: self._update_res_summary())
        grp_export.add_widget(self.cmb_format)

        grp_export.add_widget(QLabel("Max Resolution:", grp_export))
        self.cmb_max_res = configure_studio_combobox(QComboBox(grp_export))
        for label, val in _RESOLUTION_OPTIONS:
            self.cmb_max_res.addItem(label, val)
        self.cmb_max_res.currentIndexChanged.connect(lambda _i: self._update_res_summary())
        grp_export.add_widget(self.cmb_max_res)

        vbox.addWidget(grp_export)
        vbox.addStretch(1)

    def _build_bottom_tray_ui(self) -> None:
        self._tray_root = QFrame()
        self._tray_root.setObjectName("StudioTrayRoot")
        lay = QVBoxLayout(self._tray_root)
        lay.setContentsMargins(10, 4, 10, 6)
        lay.setSpacing(6)

        # Row 1: Storyboard strip + clip management buttons
        board_row = QHBoxLayout()
        board_row.setSpacing(6)

        self.storyboard_scroll = QScrollArea(self._tray_root)
        self.storyboard_scroll.setWidgetResizable(True)
        self.storyboard_scroll.setFixedHeight(58)
        self.storyboard_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.storyboard_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.storyboard_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._storyboard_inner = QWidget()
        self._storyboard_lay = QHBoxLayout(self._storyboard_inner)
        self._storyboard_lay.setContentsMargins(2, 2, 2, 2)
        self._storyboard_lay.setSpacing(6)
        self._storyboard_lay.addStretch(1)
        self.storyboard_scroll.setWidget(self._storyboard_inner)
        board_row.addWidget(self.storyboard_scroll, 1)

        self.btn_move_left = QPushButton("◀", self._tray_root)
        self.btn_move_left.setFixedSize(28, 28)
        self.btn_move_left.setToolTip("Move selected photo earlier")
        self.btn_move_left.clicked.connect(lambda: self.move_clip(self._selected_clip_idx, self._selected_clip_idx - 1))
        board_row.addWidget(self.btn_move_left)

        self.btn_move_right = QPushButton("▶", self._tray_root)
        self.btn_move_right.setFixedSize(28, 28)
        self.btn_move_right.setToolTip("Move selected photo later")
        self.btn_move_right.clicked.connect(lambda: self.move_clip(self._selected_clip_idx, self._selected_clip_idx + 1))
        board_row.addWidget(self.btn_move_right)

        self.btn_remove_clip = QPushButton("Remove", self._tray_root)
        self.btn_remove_clip.setFixedHeight(28)
        self.btn_remove_clip.setToolTip("Remove selected photo from the movie")
        self.btn_remove_clip.clicked.connect(lambda: self.remove_clip(self._selected_clip_idx))
        board_row.addWidget(self.btn_remove_clip)

        self.btn_add_photos = QPushButton("+ Add…", self._tray_root)
        self.btn_add_photos.setFixedHeight(28)
        self.btn_add_photos.setToolTip("Add more photos to the movie")
        self.btn_add_photos.clicked.connect(self._on_add_photos)
        board_row.addWidget(self.btn_add_photos)
        lay.addLayout(board_row)

        # Row 2: Play/Pause + timeline scrub slider
        scrub_row = QHBoxLayout()
        scrub_row.setSpacing(8)
        self.btn_play_pause = QPushButton("Pause", self._tray_root)
        self.btn_play_pause.setIcon(make_wlpg_icon("pause", 14))
        self.btn_play_pause.setFixedSize(82, 26)
        self.btn_play_pause.clicked.connect(self._toggle_playback)
        scrub_row.addWidget(self.btn_play_pause)

        self.sld_scrub = QSlider(Qt.Orientation.Horizontal, self._tray_root)
        self.sld_scrub.setRange(0, _SCRUB_MAX)
        self.sld_scrub.setValue(0)
        self.sld_scrub.sliderPressed.connect(self._on_scrub_pressed)
        self.sld_scrub.valueChanged.connect(self._on_scrub_moved)
        scrub_row.addWidget(self.sld_scrub, 1)

        self.lbl_scrub_time = QLabel("0:00.0 / 0:00.0", self._tray_root)
        self.lbl_scrub_time.setFixedWidth(98)
        scrub_row.addWidget(self.lbl_scrub_time)
        lay.addLayout(scrub_row)

    # ------------------------------------------------------------------
    # Async Proxy Preparation
    # ------------------------------------------------------------------
    def _start_proxy_prep(self) -> None:
        if self._closed or not self._clips:
            return
        self._prep_gen += 1
        cfg = self.current_config()
        worker = _MoviePrepWorker(
            gen=self._prep_gen,
            clips=list(self._clips),
            aspect=cfg.aspect,
            fit_mode=cfg.fit_mode,
            show_captions=cfg.show_captions,
            signals=self._prep_signals,
        )
        self._prep_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_prep_finished(self, gen: int, prepared: object, proxy_size: object, err_msg: str) -> None:
        if self._closed or gen != self._prep_gen:
            return
        self._prep_worker = None
        try:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setVisible(False)
            if err_msg or not isinstance(prepared, list) or not prepared:
                self.lbl_status.setText(f"Could not prepare clips: {err_msg}" if err_msg else "No valid clips loaded.")
                return
            self._prepared_clips = prepared
            if isinstance(proxy_size, tuple) and len(proxy_size) == 2:
                self._proxy_size = (int(proxy_size[0]), int(proxy_size[1]))
            total_s = total_timeline_seconds(len(self._prepared_clips), self.current_config())
            self._playhead_s = max(0.0, min(total_s, self._playhead_s))
            self._rebuild_storyboard_strip()
            self._update_res_summary()
            self._render_current_frame()
            count = len(self._prepared_clips)
            self.lbl_status.setText(
                f"Live preview · {count} photo{'s' if count != 1 else ''}"
            )
            if self._playing:
                self._play_timer.start(_PLAY_INTERVAL_MS)
            self.ribbon_state_changed.emit()
        except RuntimeError:
            pass

    # ------------------------------------------------------------------
    # Storyboard Controls
    # ------------------------------------------------------------------
    def _rebuild_storyboard_strip(self) -> None:
        while self._storyboard_lay.count():
            item = self._storyboard_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._thumb_buttons.clear()

        for idx, prep in enumerate(self._prepared_clips):
            btn = QPushButton(self._storyboard_inner)
            btn.setCheckable(True)
            btn.setFixedSize(72, 48)
            btn.setIconSize(QSize(66, 42))
            if prep.thumb_bgr is not None:
                btn.setIcon(QIcon(_cv2_to_qpixmap(prep.thumb_bgr)))
            btn.setToolTip(f"Clip {idx + 1}")
            btn.clicked.connect(lambda _c=False, i=idx: self._jump_to_clip(i))
            self._thumb_buttons.append(btn)
            self._storyboard_lay.addWidget(btn)
        self._storyboard_lay.addStretch(1)
        self._selected_clip_idx = max(0, min(len(self._thumb_buttons) - 1, self._selected_clip_idx))
        can_remove = len(self._clips) > 1
        self.btn_remove_clip.setEnabled(can_remove)
        self.btn_move_left.setEnabled(len(self._clips) > 1)
        self.btn_move_right.setEnabled(len(self._clips) > 1)
        self._refresh_storyboard_styles()

    def _refresh_storyboard_styles(self) -> None:
        tok = get_theme_tokens(self._theme_name)
        for idx, btn in enumerate(self._thumb_buttons):
            active = idx == self._selected_clip_idx
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.blockSignals(False)
            border = f"2px solid {tok.accent}" if active else f"1px solid {tok.border_subtle}"
            btn.setStyleSheet(
                f"QPushButton {{ border: {border}; border-radius: 4px; padding: 1px; background: {tok.bg_card}; }}"
            )

    def _jump_to_clip(self, idx: int) -> None:
        if not self._clips:
            return
        idx = max(0, min(len(self._clips) - 1, int(idx)))
        self._selected_clip_idx = idx
        cfg = self.current_config()
        trans = 0.0 if cfg.transition_style == "cut" else min(cfg.transition_s, cfg.clip_duration_s * 0.40)
        offset = max(0.0, TITLE_CARD_DURATION_S - trans) if cfg.title_text else 0.0
        self._playhead_s = offset + idx * max(0.1, cfg.clip_duration_s - trans) + 0.05
        self._refresh_storyboard_styles()
        self._update_scrub_labels()
        self._render_current_frame()

    def move_clip(self, from_idx: int, to_idx: int) -> bool:
        """Reorder a clip in the storyboard and sync the preview immediately."""
        n = len(self._clips)
        if n < 2 or not (0 <= from_idx < n) or not (0 <= to_idx < n) or from_idx == to_idx:
            return False
        clip = self._clips.pop(from_idx)
        self._clips.insert(to_idx, clip)
        if len(self._prepared_clips) == n:
            prep = self._prepared_clips.pop(from_idx)
            self._prepared_clips.insert(to_idx, prep)
        self._selected_clip_idx = to_idx
        self._dirty = True
        self._rebuild_storyboard_strip()
        self._render_current_frame()
        return True

    def remove_clip(self, idx: int) -> bool:
        """Remove a clip while always keeping at least one clip in the movie."""
        n = len(self._clips)
        if n <= 1 or not (0 <= idx < n):
            return False
        self._clips.pop(idx)
        if len(self._prepared_clips) == n:
            self._prepared_clips.pop(idx)
        self._selected_clip_idx = max(0, min(len(self._clips) - 1, idx))
        self._dirty = True
        self._rebuild_storyboard_strip()
        self._update_res_summary()
        self._render_current_frame()
        return True

    def _on_add_photos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Photos to Movie",
            str(self.output_dir),
            "Images (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.heic *.heif *.avif);;All Files (*)",
        )
        if not files:
            return
        for fp in files:
            self._clips.append(PhotoMovieClip(path=Path(fp)))
        self._dirty = True
        self._update_res_summary()
        self._start_proxy_prep()

    # ------------------------------------------------------------------
    # Settings Handlers & Music
    # ------------------------------------------------------------------
    def _on_reprep_setting_changed(self, _val: Any = None) -> None:
        self._dirty = True
        self._update_res_summary()
        self._reprep_timer.start()

    def _on_live_setting_changed(self, _val: Any = None) -> None:
        self._dirty = True
        self._update_res_summary()
        self._render_current_frame()

    def _on_title_changed(self, _text: str) -> None:
        self._dirty = True
        self._update_res_summary()
        self._intensity_debounce_timer.start()

    def _on_intensity_changed(self, val: int) -> None:
        self.lbl_intensity_val.setText(f"{val}%")
        self._dirty = True
        self._intensity_debounce_timer.start()

    def _reset_settings(self) -> None:
        self.cmb_aspect.setCurrentIndex(0)
        self.cmb_fit.setCurrentIndex(0)
        self.cmb_motion.setCurrentIndex(0)
        self.sld_intensity.setValue(55)
        self.cmb_transition.setCurrentIndex(0)
        self.cmb_duration.setCurrentIndex(1)
        self.chk_captions.setChecked(False)
        self.txt_title.clear()
        self._on_clear_music()
        self._dirty = True
        self._update_res_summary()
        self._reprep_timer.start()

    def _on_choose_music(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Background Music",
            str(self._music_path.parent) if self._music_path else str(Path.home() / "Music"),
            "Audio Files (*.mp3 *.wav *.flac *.m4a *.aac *.ogg);;All Files (*)",
        )
        if not chosen:
            return
        self._music_path = Path(chosen)
        name = self._music_path.name
        short = name if len(name) <= 22 else name[:19] + "…"
        self.btn_choose_music.setText(short)
        self.btn_choose_music.setToolTip(str(self._music_path))
        self.btn_clear_music.setVisible(True)
        self._dirty = True
        self._init_music_player(self._music_path)

    def _on_clear_music(self) -> None:
        self._music_path = None
        self.btn_choose_music.setText("Background Music…")
        self.btn_choose_music.setToolTip("Choose a local MP3, WAV, FLAC, M4A, or OGG soundtrack")
        self.btn_clear_music.setVisible(False)
        self._teardown_music_player()

    def _init_music_player(self, path: Path) -> None:
        self._teardown_music_player()
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._audio_output = QAudioOutput(self)
            self._audio_output.setVolume(0.6)
            self._music_player = QMediaPlayer(self)
            self._music_player.setAudioOutput(self._audio_output)
            self._music_player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            if self._playing:
                self._music_player.play()
        except Exception:
            self._music_player = None
            self._audio_output = None

    def _teardown_music_player(self) -> None:
        if self._music_player is not None:
            try:
                self._music_player.stop()
                self._music_player.setSource(QUrl())
            except Exception:
                pass
            self._music_player = None
        self._audio_output = None

    # ------------------------------------------------------------------
    # Playback & Preview Rendering
    # ------------------------------------------------------------------
    def _toggle_playback(self) -> None:
        self._playing = not self._playing
        if self._playing:
            if self._prepared_clips:
                self._play_timer.start(_PLAY_INTERVAL_MS)
            self.btn_play_pause.setText("Pause")
            self.btn_play_pause.setIcon(make_wlpg_icon("pause", 14))
            if self._music_player is not None:
                try:
                    self._music_player.play()
                except Exception:
                    pass
        else:
            self._play_timer.stop()
            self.btn_play_pause.setText("Play")
            self.btn_play_pause.setIcon(make_wlpg_icon("play", 14))
            if self._music_player is not None:
                try:
                    self._music_player.pause()
                except Exception:
                    pass
        self.ribbon_state_changed.emit()

    def _on_play_tick(self) -> None:
        if not self._prepared_clips:
            return
        cfg = self.current_config()
        total_s = total_timeline_seconds(len(self._prepared_clips), cfg)
        self._playhead_s += _PLAY_INTERVAL_MS / 1000.0
        if self._playhead_s >= total_s:
            self._playhead_s = 0.0
        new_active = active_clip_index_at_time(len(self._prepared_clips), self._playhead_s, cfg)
        if new_active != self._selected_clip_idx:
            self._selected_clip_idx = new_active
            self._refresh_storyboard_styles()
        self._update_scrub_labels()
        self._render_current_frame()

    def _on_scrub_pressed(self) -> None:
        if self._playing:
            self._toggle_playback()

    def _on_scrub_moved(self, val: int) -> None:
        if not self._prepared_clips:
            return
        cfg = self.current_config()
        total_s = total_timeline_seconds(len(self._prepared_clips), cfg)
        self._playhead_s = (float(val) / float(_SCRUB_MAX)) * total_s
        new_active = active_clip_index_at_time(len(self._prepared_clips), self._playhead_s, cfg)
        if new_active != self._selected_clip_idx:
            self._selected_clip_idx = new_active
            self._refresh_storyboard_styles()
        self.lbl_scrub_time.setText(f"{_fmt_time(self._playhead_s)} / {_fmt_time(total_s)}")
        self._render_current_frame()

    def _update_scrub_labels(self) -> None:
        cfg = self.current_config()
        total_s = total_timeline_seconds(max(len(self._prepared_clips), len(self._clips)), cfg)
        slider_pos = int(round((self._playhead_s / max(0.1, total_s)) * _SCRUB_MAX)) if total_s > 0 else 0
        self.sld_scrub.blockSignals(True)
        self.sld_scrub.setValue(max(0, min(_SCRUB_MAX, slider_pos)))
        self.sld_scrub.blockSignals(False)
        self.lbl_scrub_time.setText(f"{_fmt_time(self._playhead_s)} / {_fmt_time(total_s)}")

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self._prepared_clips:
            self._render_current_frame()

    def _render_current_frame(self) -> None:
        if not self._prepared_clips:
            return
        cfg = self.current_config()
        frame = render_timeline_frame_at_time(
            self._prepared_clips,
            self._playhead_s,
            self._proxy_size,
            cfg,
        )
        pm = _cv2_to_qpixmap(frame)
        avail = self.lbl_preview.size()
        if avail.width() > 60 and avail.height() > 60:
            scaled = pm.scaled(
                QSize(avail.width() - 12, avail.height() - 12),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_preview.setPixmap(scaled)
        else:
            self.lbl_preview.setPixmap(pm)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    def _start_export(self) -> None:
        if not self._clips:
            return
        fmt_idx = self.cmb_format.currentIndex()
        suffix = "photo_movie"
        if fmt_idx == 1:
            fmt = "gif"
            out_path = prompt_save_new_file(self, self.file_path, suffix, ".gif", "Animated GIF (*.gif)")
        elif fmt_idx == 2:
            fmt = "webp"
            out_path = prompt_save_new_file(self, self.file_path, suffix, ".webp", "Animated WebP (*.webp)")
        else:
            fmt = "mp4"
            out_path = prompt_save_new_file(self, self.file_path, suffix, ".mp4", "MP4 Video (*.mp4)")
        if not out_path:
            return

        self._play_timer.stop()
        if self._music_player is not None:
            try:
                self._music_player.pause()
            except Exception:
                pass

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.lbl_status.setText("Starting export…")

        cfg = self.current_config()
        self._worker = PhotoMovieWorker(
            clips=list(self._clips),
            out_path=out_path,
            config=cfg,
            fmt=fmt,
        )
        self._worker.progress.connect(self._on_export_progress, Qt.ConnectionType.QueuedConnection)
        self._worker.finished.connect(
            lambda ok, msg: self._on_export_finished(ok, msg, out_path),
            Qt.ConnectionType.QueuedConnection,
        )
        self.ribbon_state_changed.emit()
        self._worker.start()

    def _on_export_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(max(0, min(100, int(pct))))
        self.lbl_status.setText(str(msg))

    def _on_export_finished(self, ok: bool, msg: str, out_path: Path) -> None:
        self.progress_bar.setVisible(False)
        self._worker = None
        self.ribbon_state_changed.emit()
        if ok and out_path.exists():
            self.saved_file_path = out_path
            self._dirty = False
            self.lbl_status.setText(f"Saved: {out_path.name}")
            self.saved.emit(out_path)
        else:
            if msg and msg != "Cancelled":
                QMessageBox.critical(self, "Export Error", f"Could not export Photo Movie:\n{msg}")
            if self._playing and self._prepared_clips:
                self._play_timer.start(_PLAY_INTERVAL_MS)
