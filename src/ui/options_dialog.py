"""
Options and Preferences dialog for Essentials Photo Gallery.
Extends AppSettingsDialog (General, Face Recognition, Import, Save & Originals, Add-ons, Database)
and provides FaceRecognitionOptionsTab, ElidedPathField, and ScheduledBackupGroupBox.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository

logger = logging.getLogger(__name__)


class FaceRecognitionOptionsTab(QWidget):
    """
    Dedicated Face Recognition settings tab providing:
    - AI Engine status (InsightFace buffalo_l / buffalo_s ONNX, Execution Provider)
    - Detection confidence slider (50% - 90%, default 65%)
    - Suggestion match threshold slider (40% - 80%, default 52%)
    - Minimum face size slider (24px - 120px, default 40px)
    - Maintenance: Purge unconfirmed suggestions & re-scan, Fast recalculate signatures
    """

    match_threshold_changed = Signal(float)
    settings_changed = Signal()
    purge_rescan_requested = Signal()
    fast_rematch_requested = Signal()
    heal_faces_requested = Signal()
    rescan_unscanned_requested = Signal()

    def __init__(
        self,
        engine: DualDatabaseEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repo = CatalogRepository(engine) if engine is not None else None
        self._settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        self._face_dl_thread: Any = None
        self._face_models_installed: bool = False

        self._setup_ui()
        self._load_settings()

    def _setup_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(10)

        # 1. Engine Status Group
        status_group = QGroupBox("AI Recognition Engine Status", self)
        status_layout = QVBoxLayout(status_group)
        status_layout.setContentsMargins(12, 8, 12, 8)
        status_layout.setSpacing(6)

        self.lbl_status_badge = QLabel(self)
        self.lbl_status_badge.setWordWrap(True)
        self.lbl_hw_provider = QLabel(self)
        self.lbl_hw_provider.setWordWrap(True)

        status_layout.addWidget(self.lbl_status_badge)
        status_layout.addWidget(self.lbl_hw_provider)

        # Download / Reinstall / Uninstall action row
        face_btn_row = QHBoxLayout()
        self.btn_face_download = QPushButton("Download Face Models (~281 MB)", self)
        self.btn_face_download.setToolTip(
            "Downloads or repairs the offline AI models used to detect and recognize faces (InsightFace buffalo_l ONNX, ~281 MB)."
        )
        self.btn_face_uninstall = QPushButton("Uninstall Models", self)
        self.btn_face_uninstall.setToolTip(
            "Removes the cached face recognition models to free ~281 MB; your existing tagged people are kept."
        )
        self.btn_face_download.clicked.connect(self._on_face_download_clicked)
        self.btn_face_uninstall.clicked.connect(self._on_face_uninstall_clicked)
        face_btn_row.addWidget(self.btn_face_download)
        face_btn_row.addWidget(self.btn_face_uninstall)
        face_btn_row.addStretch(1)
        status_layout.addLayout(face_btn_row)

        # Technical details toggleable view
        self.btn_toggle_tech = QPushButton("▸ Show Technical Details", self)
        self.btn_toggle_tech.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_tech.setStyleSheet(
            "QPushButton { border: none; background: transparent; color: #2563EB; text-align: left; padding: 2px 0px; font-size: 8pt; }"
            "QPushButton:hover { text-decoration: underline; color: #1D4ED8; }"
        )
        self.lbl_tech_details = QLabel("", self)
        self.lbl_tech_details.setStyleSheet(
            "background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 3px; padding: 6px 8px; color: #475569; font-family: monospace; font-size: 8pt;"
        )
        self.lbl_tech_details.setVisible(False)

        def _toggle_tech():
            should_show = self.lbl_tech_details.isHidden()
            self.lbl_tech_details.setVisible(should_show)
            self.btn_toggle_tech.setText("▾ Hide Technical Details" if should_show else "▸ Show Technical Details")

        self.btn_toggle_tech.clicked.connect(_toggle_tech)
        status_layout.addWidget(self.btn_toggle_tech)
        status_layout.addWidget(self.lbl_tech_details)
        import os as _os
        if "PYTEST_CURRENT_TEST" in _os.environ:
            self._refresh_engine_status()
        else:
            self._start_engine_status_probe_async()

        main_layout.addWidget(status_group)

        # 2. Tuning Sliders Group
        tuning_group = QGroupBox("Face Detection && Matching Sensitivity", self)
        tuning_layout = QFormLayout(tuning_group)
        tuning_layout.setContentsMargins(12, 10, 12, 10)
        tuning_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        tuning_layout.setSpacing(8)

        # 1. Face Finder Sensitivity (Detection Confidence, 50% - 90%, default 65%)
        v_det = QVBoxLayout()
        v_det.setSpacing(2)
        h_box_det = QHBoxLayout()
        self.slider_confidence = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_confidence.setRange(50, 90)
        self.slider_confidence.setValue(65)
        self.slider_confidence.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider_confidence.setTickInterval(5)
        tip_det = (
            "Controls how certain the detector must be before marking a region as a face—raise it to reduce false alarms, or lower it to catch distant or side-profile faces (Face Finder Sensitivity / SCRFD threshold, default 65%)."
        )
        self.slider_confidence.setToolTip(tip_det)
        self.lbl_conf_val = QLabel("65%", self)
        self.lbl_conf_val.setFixedWidth(40)
        self.slider_confidence.valueChanged.connect(lambda v: self.lbl_conf_val.setText(f"{v}%"))
        h_box_det.addWidget(self.slider_confidence, 1)
        h_box_det.addWidget(self.lbl_conf_val)
        v_det.addLayout(h_box_det)
        self.lbl_det_hint = QLabel("Higher = fewer false faces; Lower = catches faint or profile faces", self)
        self.lbl_det_hint.setWordWrap(True)
        self.lbl_det_hint.setStyleSheet("color: #64748B; font-size: 8pt;")
        v_det.addWidget(self.lbl_det_hint)
        tuning_layout.addRow("Face Finder Sensitivity:", v_det)

        # 2. Match Strictness (Match Threshold, 40% - 80%, default 52%)
        v_match = QVBoxLayout()
        v_match.setSpacing(2)
        h_box_match = QHBoxLayout()
        self.slider_match = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_match.setRange(40, 80)
        self.slider_match.setValue(52)
        self.slider_match.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider_match.setTickInterval(5)
        tip_match = (
            "Controls how closely a face must match someone you've already named before Photo Gallery suggests them—raise it if lookalikes get mixed up (Name Matching Strictness / ArcFace cosine threshold, default 52%)."
        )
        self.slider_match.setToolTip(tip_match)
        self.lbl_match_val = QLabel("52%", self)
        self.lbl_match_val.setFixedWidth(40)
        self.slider_match.valueChanged.connect(self._on_match_slider_changed)
        h_box_match.addWidget(self.slider_match, 1)
        h_box_match.addWidget(self.lbl_match_val)
        v_match.addLayout(h_box_match)
        self.lbl_match_hint = QLabel("Higher = stricter (fewer wrong guesses); Lower = groups more faces automatically", self)
        self.lbl_match_hint.setWordWrap(True)
        self.lbl_match_hint.setStyleSheet("color: #64748B; font-size: 8pt;")
        v_match.addWidget(self.lbl_match_hint)
        tuning_layout.addRow("Match Strictness:", v_match)

        # 3. Minimum Face Size (24px - 120px, default 40px)
        v_size = QVBoxLayout()
        v_size.setSpacing(2)
        h_box_size = QHBoxLayout()
        self.slider_size = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_size.setRange(24, 120)
        self.slider_size.setValue(40)
        self.slider_size.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider_size.setTickInterval(10)
        tip_size = (
            "Ignores tiny background faces smaller than this width so crowd shots stay clutter-free, or lower it to catch distant faces (Minimum Face Size bounding box in pixels, default 40 px)."
        )
        self.slider_size.setToolTip(tip_size)
        self.lbl_size_val = QLabel("40 px", self)
        self.lbl_size_val.setFixedWidth(45)
        self.slider_size.valueChanged.connect(lambda v: self.lbl_size_val.setText(f"{v} px"))
        h_box_size.addWidget(self.slider_size, 1)
        h_box_size.addWidget(self.lbl_size_val)
        v_size.addLayout(h_box_size)
        self.lbl_size_hint = QLabel("Faces smaller than this size (in pixels) are ignored during scans", self)
        self.lbl_size_hint.setWordWrap(True)
        self.lbl_size_hint.setStyleSheet("color: #64748B; font-size: 8pt;")
        v_size.addWidget(self.lbl_size_hint)
        tuning_layout.addRow("Minimum Face Size:", v_size)

        h_reset_tuning = QHBoxLayout()
        h_reset_tuning.addStretch(1)
        self.btn_restore_face_defaults = QPushButton("Restore Default Sensitivity", self)
        self.btn_restore_face_defaults.setToolTip(
            "Resets all three face detection and matching sliders back to their balanced defaults (65% sensitivity, 52% match strictness, 40 px minimum size)."
        )
        self.btn_restore_face_defaults.clicked.connect(self._restore_default_sensitivity)
        h_reset_tuning.addWidget(self.btn_restore_face_defaults)
        tuning_layout.addRow("", h_reset_tuning)

        main_layout.addWidget(tuning_group)

        # 3. Maintenance Group
        maint_group = QGroupBox("Face Tagging Maintenance && Recovery", self)
        maint_layout = QVBoxLayout(maint_group)
        maint_layout.setContentsMargins(12, 8, 12, 10)
        maint_layout.setSpacing(8)

        self.lbl_maint_info = QLabel(
            "Manage face recognition data, re-match unnamed faces, or re-sync face tags from photo files:",
            self,
        )
        self.lbl_maint_info.setWordWrap(True)
        self.lbl_maint_info.setStyleSheet("font-size: 8.5pt; color: #55687D;")
        maint_layout.addWidget(self.lbl_maint_info)

        maint_grid = QGridLayout()
        maint_grid.setContentsMargins(0, 0, 0, 0)
        maint_grid.setHorizontalSpacing(8)
        maint_grid.setVerticalSpacing(6)
        maint_grid.setColumnStretch(0, 1)
        maint_grid.setColumnStretch(1, 1)

        self.btn_rescan_unscanned = QPushButton("Scan Unscanned Photos", self)
        self.btn_rescan_unscanned.setToolTip(
            "Queues photos that haven't been scanned yet or failed face embedding so missed people can be found; all confirmed tags are kept (checks missing or zero-face records)."
        )
        self.btn_rescan_unscanned.clicked.connect(self._on_rescan_unscanned_clicked)
        maint_grid.addWidget(self.btn_rescan_unscanned, 0, 0)

        self.btn_fast_rematch = QPushButton("Fast Re-Match People", self)
        self.btn_fast_rematch.setToolTip(
            "Instantly refreshes name suggestions using your latest confirmed faces—useful right after tagging several photos or adjusting Match Strictness (recalculates person centroids in under 1s)."
        )
        self.btn_fast_rematch.clicked.connect(self._on_fast_rematch_clicked)
        maint_grid.addWidget(self.btn_fast_rematch, 0, 1)

        self.btn_heal_faces = QPushButton("Re-import Face Boxes (XMP)", self)
        self.btn_heal_faces.setToolTip(
            "Re-reads face rectangles embedded inside your photo files to fix shifted, rotated, or missing face boxes without changing confirmed names (parses XMP-mwg-rs / Microsoft RegionInfo metadata)."
        )
        self.btn_heal_faces.clicked.connect(self._on_heal_faces_clicked)
        maint_grid.addWidget(self.btn_heal_faces, 1, 0)

        self.btn_purge_rescan = QPushButton("Purge Suggestions && Re-Scan", self)
        self.btn_purge_rescan.setToolTip(
            "Clears unconfirmed face guesses and re-scans photos from scratch to clean up noisy suggestions; confirmed people tags are always preserved (resets face_scan_version for unconfirmed faces)."
        )
        self.btn_purge_rescan.setStyleSheet(
            "QPushButton { color: #B91C1C; border: 1px solid #FCA5A5; background: #FEF2F2; "
            "border-radius: 3px; padding: 4px 10px; font-weight: 600; }"
            "QPushButton:hover { background: #FEE2E2; border-color: #EF4444; }"
        )
        self.btn_purge_rescan.clicked.connect(self._on_purge_rescan_clicked)
        maint_grid.addWidget(self.btn_purge_rescan, 1, 1)

        maint_layout.addLayout(maint_grid)
        main_layout.addWidget(maint_group)

        main_layout.addStretch(1)

    def _load_settings(self) -> None:
        conf = int(round(float(self._settings.value("face_min_score", 0.65)) * 100))
        match = int(round(float(self._settings.value("face_match_threshold", 0.52)) * 100))
        size = int(self._settings.value("face_min_size", 40))

        self.slider_confidence.setValue(max(50, min(90, conf)))
        self.slider_match.setValue(max(40, min(80, match)))
        self.slider_size.setValue(max(24, min(120, size)))

        self.lbl_conf_val.setText(f"{self.slider_confidence.value()}%")
        self.lbl_match_val.setText(f"{self.slider_match.value()}%")
        self.lbl_size_val.setText(f"{self.slider_size.value()} px")

    def save_settings(self) -> None:
        conf_float = self.slider_confidence.value() / 100.0
        match_float = self.slider_match.value() / 100.0
        size_int = self.slider_size.value()

        self._settings.setValue("face_min_score", conf_float)
        self._settings.setValue("face_match_threshold", match_float)
        self._settings.setValue("face_min_size", size_int)
        self._settings.sync()
        self.settings_changed.emit()

    def _restore_default_sensitivity(self) -> None:
        self.slider_confidence.setValue(65)
        self.slider_match.setValue(52)
        self.slider_size.setValue(40)
        self.save_settings()

    def _on_match_slider_changed(self, value: int) -> None:
        self.lbl_match_val.setText(f"{value}%")
        threshold = value / 100.0
        self._settings.setValue("face_match_threshold", threshold)
        self.match_threshold_changed.emit(threshold)

    def _on_fast_rematch_clicked(self) -> None:
        if not self.repo:
            QMessageBox.warning(self, "Fast Re-Match", "Database repository is unavailable.")
            return

        match_score = self.slider_match.value() / 100.0
        try:
            count = self.repo.recalculate_signatures_and_rematch(min_match_score=match_score)
            QMessageBox.information(
                self,
                "Signatures Recalculated",
                f"Successfully recalculated person centroids and updated {count} face suggestion(s).",
            )
            self.fast_rematch_requested.emit()
        except Exception as e:
            logger.exception("Fast rematch failed: %s", e)
            QMessageBox.critical(self, "Error", f"Failed to recalculate signatures: {e}")

    def _on_purge_rescan_clicked(self) -> None:
        if not self.repo:
            QMessageBox.warning(self, "Purge Suggestions", "Database repository is unavailable.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Purge & Re-Scan",
            "This will delete all unconfirmed face suggestions and reset scan progress on photos "
            "to re-scan them cleanly with the InsightFace anatomical filter.\n\n"
            "All confirmed people tags will be safely preserved 100%.\n\n"
            "Do you want to proceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                deleted_count = self.repo.purge_unconfirmed_suggestions()
                QMessageBox.information(
                    self,
                    "Purge Complete",
                    f"Purged {deleted_count} unconfirmed suggestions. "
                    f"Background detection will now re-scan photos cleanly.",
                )
                self.purge_rescan_requested.emit()
            except Exception as e:
                logger.exception("Purge suggestions failed: %s", e)
                QMessageBox.critical(self, "Error", f"Failed to purge suggestions: {e}")

    def _on_heal_faces_clicked(self) -> None:
        if not self.repo:
            QMessageBox.warning(self, "Re-import Face Boxes", "Database repository is unavailable.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Re-import Face Boxes",
            "This will scan your original photo files on disk, read their raw XMP face metadata, "
            "and correct any rotated, misplaced, or missing face boxes in the catalog.\n\n"
            "All confirmed people tags are 100% safely preserved.\n\n"
            "Do you want to proceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                count = self.repo.reparse_and_heal_face_regions_from_files()
                QMessageBox.information(
                    self,
                    "Face Tags Re-imported",
                    f"Successfully re-read and synced face boxes for {count} photo(s) from disk metadata.",
                )
                self.heal_faces_requested.emit()
            except Exception as e:
                logger.exception("Re-import face boxes failed: %s", e)
                QMessageBox.critical(self, "Error", f"Failed to re-import face boxes: {e}")

    def _on_rescan_unscanned_clicked(self) -> None:
        if not self.repo:
            QMessageBox.warning(self, "Scan Unscanned Photos", "Database repository is unavailable.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Scan Photos",
            "This will find all photos that have no faces or missing embeddings and queue them "
            "for background face detection.\n\n"
            "All existing confirmed people and tags are completely preserved.\n\n"
            "Do you want to proceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                count = self.repo.reset_unscanned_and_zero_face_media()
                QMessageBox.information(
                    self,
                    "Scan Queued",
                    f"Successfully queued {count:,} photo(s) for background face scanning.",
                )
                self.rescan_unscanned_requested.emit()
            except Exception as e:
                logger.exception("Scan unscanned photos failed: %s", e)
                QMessageBox.critical(self, "Error", f"Failed to queue photos: {e}")

    def _start_engine_status_probe_async(self) -> None:
        """Probe FaceEngine status off the GUI thread so Options never stalls on first open."""
        from PySide6.QtCore import QThread

        self.lbl_status_badge.setText("●  Engine Status: Checking...")
        self.lbl_hw_provider.setText("Hardware Processing: Detecting...")

        class _FaceProbeWorker(QThread):
            done = Signal(object, str)

            def run(self) -> None:
                try:
                    from src.core.face_engine import FaceEngine
                    st = FaceEngine.probe_status()
                    self.done.emit(st, "")
                except Exception as ex:
                    try:
                        self.done.emit(None, str(ex))
                    except RuntimeError:
                        pass

        worker = _FaceProbeWorker(self)
        self._face_probe_worker = worker
        worker.done.connect(self._apply_engine_status)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def stop_background_probes(self) -> None:
        w = getattr(self, "_face_probe_worker", None)
        if w is not None:
            try:
                if w.isRunning():
                    w.quit()
                    w.wait(1500)
            except RuntimeError:
                pass
            self._face_probe_worker = None

    def _refresh_engine_status(self) -> None:
        try:
            from src.core.face_engine import FaceEngine
            st = FaceEngine.probe_status()
            self._apply_engine_status(st, "")
        except Exception as ex:
            self._apply_engine_status(None, str(ex))

    def _apply_engine_status(self, st: dict[str, Any] | None, err: str = "") -> None:
        if err or st is None:
            self._face_models_installed = False
            self.lbl_status_badge.setText("●  Engine Status: Error Checking Status")
            self.lbl_status_badge.setStyleSheet("color: #DC2626; font-weight: bold; font-size: 9.5pt;")
            self.lbl_hw_provider.setText(err or "Unknown error")
            self.lbl_hw_provider.setStyleSheet("color: #EF4444; font-size: 8.5pt;")
            self.lbl_tech_details.setText(err or "Unknown error")
            self.btn_face_download.setText("Download Face Models (~281 MB)")
            self.btn_face_uninstall.setVisible(False)
            self.btn_face_uninstall.setEnabled(False)
            return
        installed = bool(st.get("available"))
        self._face_models_installed = installed
        if installed:
            m_name = str(st.get("model_name") or "buffalo_l")
            p_name = str(st.get("active_provider") or "CPUExecutionProvider")
            self.lbl_status_badge.setText("●  Engine Status: Ready (High Accuracy Model)")
            self.lbl_status_badge.setStyleSheet("color: #16A34A; font-weight: bold; font-size: 9.5pt;")
            hw_desc = "GPU Accelerated" if any(k in p_name for k in ("CUDA", "DirectML", "Tensorrt", "Dml")) else f"Standard CPU ({p_name})"
            self.lbl_hw_provider.setText(f"Hardware Processing: {hw_desc}")
            self.lbl_hw_provider.setStyleSheet("color: #475569; font-size: 8.5pt;")
            tech_text = (
                f"Model: InsightFace {m_name} ONNX\n"
                f"Architecture: ArcFace 512-D + SCRFD Landmark Geometry\n"
                f"Active Execution Provider: {p_name}"
            )
            self.btn_face_download.setText("Reinstall / Repair")
            self.btn_face_uninstall.setVisible(True)
            self.btn_face_uninstall.setEnabled(True)
        else:
            self.lbl_status_badge.setText("●  Engine Status: Not Downloaded / Offline")
            self.lbl_status_badge.setStyleSheet("color: #D97706; font-weight: bold; font-size: 9.5pt;")
            self.lbl_hw_provider.setText("Download the face models below, or they will download automatically on first scan.")
            self.lbl_hw_provider.setStyleSheet("color: #475569; font-size: 8.5pt;")
            tech_text = f"InsightFace models not yet cached in {st.get('models_root', '~/.insightface/models')}."
            self.btn_face_download.setText("Download Face Models (~281 MB)")
            self.btn_face_uninstall.setVisible(False)
            self.btn_face_uninstall.setEnabled(False)
        self.btn_face_download.setEnabled(bool(st.get("insightface_installed", True)))
        self.lbl_tech_details.setText(tech_text)
        owner = self.parent().window() if self.parent() is not None else None
        if owner is not None and hasattr(owner, "get_active_addon_download"):
            active_dl = owner.get_active_addon_download("face")
            if active_dl is not None:
                self._attach_face_dl_thread(active_dl)

    def apply_theme(self, is_dark: bool) -> None:
        """Apply light or dark styling to labels, technical details, and danger button."""
        muted = "#94A3B8" if is_dark else "#55687D"
        link_col = "#60A5FA" if is_dark else "#2563EB"
        link_hover = "#93C5FD" if is_dark else "#1D4ED8"
        if hasattr(self, "lbl_hw_provider"):
            self.lbl_hw_provider.setStyleSheet(f"color: {muted}; font-size: 8.5pt;")
        if hasattr(self, "btn_toggle_tech"):
            self.btn_toggle_tech.setStyleSheet(
                f"QPushButton {{ border: none; background: transparent; color: {link_col}; text-align: left; padding: 2px 0px; font-size: 8pt; }}"
                f"QPushButton:hover {{ text-decoration: underline; color: {link_hover}; }}"
            )
        if hasattr(self, "lbl_tech_details"):
            if is_dark:
                self.lbl_tech_details.setStyleSheet(
                    "background: #232832; border: 1px solid #3E4756; border-radius: 3px; padding: 6px 8px; color: #CBD5E1; font-family: monospace; font-size: 8pt;"
                )
            else:
                self.lbl_tech_details.setStyleSheet(
                    "background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 3px; padding: 6px 8px; color: #475569; font-family: monospace; font-size: 8pt;"
                )
        for lbl_attr in ("lbl_det_hint", "lbl_match_hint", "lbl_size_hint"):
            lbl = getattr(self, lbl_attr, None)
            if lbl is not None:
                lbl.setStyleSheet(f"color: {muted}; font-size: 8pt;")
        if hasattr(self, "lbl_maint_info"):
            self.lbl_maint_info.setStyleSheet(f"color: {muted}; font-size: 8.5pt;")
        if hasattr(self, "btn_purge_rescan"):
            self.btn_purge_rescan.setStyleSheet(
                "QPushButton { color: #FCA5A5; border: 1px solid #7F1D1D; background: #2D181B; "
                "border-radius: 3px; padding: 4px 10px; font-weight: 600; }"
                "QPushButton:hover { background: #451A20; border-color: #EF4444; }"
                if is_dark
                else "QPushButton { color: #B91C1C; border: 1px solid #FCA5A5; background: #FEF2F2; "
                "border-radius: 3px; padding: 4px 10px; font-weight: 600; }"
                "QPushButton:hover { background: #FEE2E2; border-color: #EF4444; }"
            )

    def _attach_face_dl_thread(self, worker: Any) -> None:
        self._face_dl_thread = worker
        self.btn_face_download.setEnabled(True)
        self.btn_face_download.setText("Cancel Download")
        self.btn_face_uninstall.setVisible(False)
        self.lbl_hw_provider.setText(getattr(worker, "last_status", "Downloading face models..."))

        def _on_prog(done: int, total: int) -> None:
            if not self.isVisible():
                return
            pct = f"{int(min(99, (done * 100) // total))}%" if total > 0 else f"{done // (1024 * 1024)} MB"
            self.lbl_hw_provider.setText(f"{getattr(worker, 'last_status', 'Downloading')} ({pct})")

        def _on_status(msg: str) -> None:
            if self.isVisible():
                self.lbl_hw_provider.setText(msg)

        def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
            self._face_dl_thread = None
            if not self.isVisible():
                return
            self._refresh_engine_status()
            owner = self.parent().window() if self.parent() is not None else None
            has_mw = owner is not None and hasattr(owner, "start_background_addon_download")
            if not ok and not cancelled and not has_mw:
                detail = f"\n\nDetails: {err_msg}" if err_msg else ""
                QMessageBox.warning(
                    self,
                    "Download Failed",
                    "Could not download or initialize InsightFace models. Check your internet connection and try again." + detail,
                )

        worker.progress.connect(_on_prog)
        worker.status_changed.connect(_on_status)
        worker.finished_result.connect(_on_done)

    def _on_face_download_clicked(self) -> None:
        from PySide6.QtWidgets import QApplication
        from src.workers.addon_download_worker import AddonDownloadThread

        active = getattr(self, "_face_dl_thread", None)
        if active is not None and active.isRunning():
            active.cancel()
            return

        force_reinstall = bool(self._face_models_installed)
        owner = self.parent().window() if self.parent() is not None else None
        if owner is not None and hasattr(owner, "start_background_addon_download"):
            worker = owner.start_background_addon_download("face", force_reinstall=force_reinstall)
        else:
            worker = AddonDownloadThread("face", QApplication.instance(), force_reinstall=force_reinstall)
            worker.finished.connect(worker.deleteLater)
            worker.start()
        self._attach_face_dl_thread(worker)

    def _on_face_uninstall_clicked(self) -> None:
        reply = QMessageBox.question(
            self,
            "Uninstall Face Models",
            "Remove cached InsightFace recognition models from this PC?\n\n"
            "Existing confirmed people and face tags in your catalog are kept, "
            "but new face scanning will pause until models are downloaded again.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            from src.core.face_engine import FaceEngine
            if FaceEngine.uninstall_models():
                QMessageBox.information(self, "Uninstalled", "InsightFace models removed.")
            self._refresh_engine_status()


def _resolve_dialog_tokens(widget: Any) -> Any:
    """Resolve ThemeTokens for a dialog or group box across all 4 themes."""
    from src.ui.theme_tokens import get_theme_tokens

    theme_name = getattr(widget, "_theme_name", None) or getattr(widget, "_theme", None)
    if not theme_name:
        theme_name = "dark" if bool(getattr(widget, "_is_dark", False)) else "wlpg_aero"
    return get_theme_tokens(theme_name)


class ElidedPathField(QLabel):
    """Read-only middle-elided path field that preserves the full path in its tooltip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import QSizePolicy

        self._full_path: str = ""
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(80)
        self.setMinimumHeight(24)

    def fullPath(self) -> str:
        return self._full_path

    def setCursorPosition(self, _pos: int) -> None:
        """No-op compatibility shim for callers that treated this field as QLineEdit."""

    def setText(self, text: str) -> None:
        self._full_path = str(text or "")
        self.setToolTip(self._full_path)
        self._update_elided_text()

    def _update_elided_text(self) -> None:
        avail = self.contentsRect().width()
        if avail <= 20:
            avail = max(120, self.width() - 16)
        elided = self.fontMetrics().elidedText(self._full_path, Qt.ElideMiddle, max(40, avail))
        super().setText(elided)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_elided_text()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._update_elided_text()

    def apply_theme(self, tok: Any) -> None:
        self.setStyleSheet(
            f"QLabel {{ background: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; "
            f"padding: 3px 8px; font-size: 8.5pt; }}"
            f"QLabel:disabled {{ color: {tok.text_secondary}; background: {tok.bg_card}; }}"
        )


class ScheduledBackupGroupBox(QGroupBox):
    """
    Options → Database group box for Catalog Backups (manual + scheduled).
    Default OFF; supports frequency (Daily / Weekly / Monthly), rotation count
    (keep last N snapshots), and a custom backup folder with Reset to default.
    """

    def __init__(
        self,
        engine: Any | None = None,
        is_dark: bool = False,
        parent: QWidget | None = None,
        theme_name: str | None = None,
    ) -> None:
        super().__init__("Catalog Backups", parent)
        from pathlib import Path
        from PySide6.QtWidgets import QCheckBox, QComboBox, QSpinBox
        from src.core.scheduled_backup import load_scheduled_backup_config
        from src.utils.paths import get_default_db_dir

        self._engine = engine
        self._is_dark = bool(is_dark)
        self._theme_name = theme_name or ("dark" if self._is_dark else "wlpg_aero")
        self._settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        self._default_catalog_path = (
            Path(engine.catalog_path)
            if engine is not None and getattr(engine, "catalog_path", None)
            else get_default_db_dir() / "catalog.db"
        )
        cfg = load_scheduled_backup_config(self._settings)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.chk_enabled = QCheckBox("Enable automatic backups of catalog.db", self)
        self.chk_enabled.setChecked(cfg.enabled)
        self.chk_enabled.setToolTip(
            "Automatically saves rotated online snapshots of your catalog database (tags, ratings, albums, and people) in the background."
        )
        top_row.addWidget(self.chk_enabled)
        top_row.addStretch(1)
        self.btn_backup_now = QPushButton("Back Up Now...", self)
        self.btn_backup_now.setToolTip(
            "Saves a safe copy of your tags, ratings, albums, and face tags in case of drive failure (creates an online SQLite snapshot of catalog.db)."
        )
        top_row.addWidget(self.btn_backup_now)
        lay.addLayout(top_row)

        row_sched = QHBoxLayout()
        row_sched.setSpacing(8)
        self.lbl_freq = QLabel("Schedule:", self)
        self.cmb_frequency = QComboBox(self)
        self.cmb_frequency.addItem("Daily", "daily")
        self.cmb_frequency.addItem("Weekly", "weekly")
        self.cmb_frequency.addItem("Monthly", "monthly")
        f_idx = self.cmb_frequency.findData(cfg.frequency)
        if f_idx >= 0:
            self.cmb_frequency.setCurrentIndex(f_idx)
        row_sched.addWidget(self.lbl_freq)
        row_sched.addWidget(self.cmb_frequency, 1)

        self.lbl_keep = QLabel("Keep last:", self)
        self.spin_keep = QSpinBox(self)
        self.spin_keep.setRange(1, 20)
        self.spin_keep.setValue(cfg.keep_count)
        self.spin_keep.setSuffix(" backups")
        self.spin_keep.setToolTip("Older automatic snapshots beyond this count are pruned automatically.")
        row_sched.addWidget(self.lbl_keep)
        row_sched.addWidget(self.spin_keep)
        lay.addLayout(row_sched)

        row_dir = QHBoxLayout()
        row_dir.setSpacing(6)
        self.lbl_dir = QLabel("Backup folder:", self)
        self.txt_backup_dir = ElidedPathField(self)
        self._custom_dir: str = cfg.backup_dir
        self._sync_dir_text()
        self.btn_browse_dir = QPushButton("Browse...", self)
        self.btn_browse_dir.setFixedWidth(76)
        self.btn_browse_dir.setToolTip("Choose a folder (for example on a secondary drive or cloud folder) for automatic backups.")
        self.btn_browse_dir.clicked.connect(self._on_browse_dir)
        self.btn_reset_dir = QPushButton("Default", self)
        self.btn_reset_dir.setFixedWidth(64)
        self.btn_reset_dir.setToolTip("Reset automatic backup folder to the default Backups subfolder next to catalog.db.")
        self.btn_reset_dir.clicked.connect(self._on_reset_dir)
        row_dir.addWidget(self.lbl_dir)
        row_dir.addWidget(self.txt_backup_dir, 1)
        row_dir.addWidget(self.btn_browse_dir)
        row_dir.addWidget(self.btn_reset_dir)
        lay.addLayout(row_dir)

        import datetime
        if cfg.last_run_ts > 0:
            last_txt = datetime.datetime.fromtimestamp(cfg.last_run_ts).strftime("%Y-%m-%d %H:%M")
        else:
            last_txt = "Never"
        self.lbl_last_backup = QLabel(f"Last automatic backup: {last_txt}", self)
        lay.addWidget(self.lbl_last_backup)

        self.chk_enabled.toggled.connect(self._update_controls_enabled)
        self._update_controls_enabled(cfg.enabled)
        self.apply_theme(self._is_dark)

    def _sync_dir_text(self) -> None:
        from src.core.scheduled_backup import ScheduledBackupConfig, resolve_backup_dir
        eff = resolve_backup_dir(ScheduledBackupConfig(backup_dir=self._custom_dir), self._default_catalog_path)
        self.txt_backup_dir.setText(str(eff))

    def _update_controls_enabled(self, enabled: bool) -> None:
        on = bool(enabled)
        for w in (
            self.lbl_freq,
            self.cmb_frequency,
            self.lbl_keep,
            self.spin_keep,
            self.lbl_dir,
            self.txt_backup_dir,
            self.btn_browse_dir,
            self.btn_reset_dir,
        ):
            w.setEnabled(on)

    def _on_browse_dir(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Automatic Backup Folder", self.txt_backup_dir.fullPath()
        )
        if folder:
            self._custom_dir = folder
            self._sync_dir_text()

    def _on_reset_dir(self) -> None:
        self._custom_dir = ""
        self._sync_dir_text()

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        tok = _resolve_dialog_tokens(self)
        self.lbl_last_backup.setStyleSheet(f"font-size: 8.5pt; color: {tok.text_secondary};")
        self.txt_backup_dir.apply_theme(tok)

    def save_settings(self) -> None:
        from src.core.scheduled_backup import ScheduledBackupConfig, save_scheduled_backup_config
        cfg = ScheduledBackupConfig(
            enabled=self.chk_enabled.isChecked(),
            frequency=str(self.cmb_frequency.currentData() or "weekly"),
            keep_count=int(self.spin_keep.value()),
            backup_dir=self._custom_dir,
        )
        save_scheduled_backup_config(self._settings, cfg)


from src.ui.dialogs import AppSettingsDialog


class OptionsDialog(AppSettingsDialog):
    """
    Main Essentials Photo Gallery Options / Preferences Dialog.
    Contains General, Face Recognition, Import, Originals, Edit, and Database tabs.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine | None = None,
        initial_tab: str = "general",
        parent: QWidget | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            engine=engine,
            initial_tab=initial_tab,
            parent=parent,
            **kwargs,
        )


FaceOptionsDialog = OptionsDialog


def run_refresh_offline_places(dialog: QWidget) -> None:
    """
    Confirm and run offline place-name re-matching across all geotagged catalog rows
    in a cancellable background worker thread, then refresh the Places nav tree.
    """
    engine = getattr(dialog, "engine", None)
    if engine is None:
        QMessageBox.information(dialog, "Refresh Place Names", "Database engine is unavailable.")
        return

    ans = QMessageBox.question(
        dialog,
        "Refresh Place Names (Offline)",
        "Re-match place names for all geotagged photos and videos using the built-in "
        "offline gazetteer (cities, towns, landmarks, and parks)?\n\n"
        "No network connection is used, and files on disk are not modified.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return

    from PySide6.QtCore import QEventLoop, QThread
    from PySide6.QtWidgets import QProgressDialog

    from src.core.geotag_resolver import refresh_offline_place_names

    class _RefreshPlacesWorker(QThread):
        progress = Signal(int, int, int)
        finished_ok = Signal(int, int, bool)
        failed = Signal(str)

        def run(self) -> None:
            try:
                scanned, updated = refresh_offline_place_names(
                    engine,
                    progress_cb=lambda d, t, u: self.progress.emit(int(d), int(t), int(u)),
                    cancel_check=self.isInterruptionRequested,
                )
                self.finished_ok.emit(int(scanned), int(updated), bool(self.isInterruptionRequested()))
            except Exception as exc:
                try:
                    self.failed.emit(str(exc))
                except RuntimeError:
                    pass
            finally:
                try:
                    engine.close_thread_connections()
                except Exception:
                    pass

    btn = getattr(dialog, "btn_refresh_places", None)
    if btn is not None:
        btn.setEnabled(False)

    progress_dlg = QProgressDialog(
        "Matching coordinates against the offline gazetteer...",
        "Cancel",
        0,
        0,
        dialog,
    )
    progress_dlg.setWindowTitle("Refresh Place Names")
    progress_dlg.setWindowModality(Qt.WindowModal)
    progress_dlg.setAutoClose(False)
    progress_dlg.setAutoReset(False)
    progress_dlg.setMinimumDuration(0)

    worker = _RefreshPlacesWorker(dialog)
    loop = QEventLoop(dialog)
    result: dict[str, Any] = {}

    def _on_progress(done: int, total: int, updated: int) -> None:
        if total > 0:
            if progress_dlg.maximum() != total:
                progress_dlg.setMaximum(total)
            progress_dlg.setValue(min(done, total))
            progress_dlg.setLabelText(
                f"Checked {done:,} / {total:,} geotagged items ({updated:,} updated)..."
            )

    def _on_ok(scanned: int, updated: int, cancelled: bool) -> None:
        result["scanned"] = scanned
        result["updated"] = updated
        result["cancelled"] = cancelled

    def _on_err(msg: str) -> None:
        result["error"] = msg

    worker.progress.connect(_on_progress)
    worker.finished_ok.connect(_on_ok)
    worker.failed.connect(_on_err)
    worker.finished.connect(loop.quit)
    progress_dlg.canceled.connect(worker.requestInterruption)

    try:
        progress_dlg.show()
        worker.start()
        loop.exec()
        worker.wait(5000)
    finally:
        progress_dlg.close()
        progress_dlg.deleteLater()
        if btn is not None:
            btn.setEnabled(True)

    if "error" in result:
        QMessageBox.warning(
            dialog,
            "Refresh Place Names",
            f"Could not refresh place names:\n{result['error']}",
        )
        return

    scanned = int(result.get("scanned", 0))
    updated = int(result.get("updated", 0))
    cancelled = bool(result.get("cancelled", False))

    lbl_status = getattr(dialog, "lbl_maint_status", None)
    if lbl_status is not None:
        lbl_status.setVisible(True)
        if cancelled:
            lbl_status.setText(
                f"Cancelled after checking {scanned:,} geotagged items ({updated:,} updated)."
            )
        else:
            lbl_status.setText(
                f"✓ Refreshed place names: {updated:,} updated across {scanned:,} geotagged items."
            )

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and updated > 0:
        if hasattr(owner, "refresh_navigation_and_autocomplete"):
            try:
                owner.refresh_navigation_and_autocomplete({"places"})
            except Exception:
                pass
        if (
            hasattr(owner, "get_active_target_ids")
            and hasattr(owner, "catalog_repo")
            and hasattr(owner, "right_tag_dock")
        ):
            try:
                active_ids = owner.get_active_target_ids()
                if active_ids:
                    summary = owner.catalog_repo.get_selection_summary(active_ids)
                    owner.right_tag_dock.bind_selection(active_ids, summary)
            except Exception:
                pass


def _create_addon_card(
    parent: QWidget,
    tok: Any,
    title: str,
    initial_status: str,
    description: str,
) -> tuple[QWidget, QVBoxLayout, QLabel, QLabel, QHBoxLayout]:
    """Create a uniform 3-row Add-on card (Header, Description, Actions) styled via ThemeTokens."""
    from PySide6.QtWidgets import QFrame

    card = QFrame(parent)
    card.setObjectName("addonCard")
    card.setStyleSheet(
        f"QFrame#addonCard {{ background: {tok.bg_card}; border: 1px solid {tok.border_subtle}; "
        f"border-radius: {tok.radius_md}px; }}"
    )
    v_card = QVBoxLayout(card)
    v_card.setContentsMargins(12, 10, 12, 10)
    v_card.setSpacing(6)

    hdr_row = QHBoxLayout()
    hdr_row.setSpacing(8)
    lbl_title = QLabel(title, card)
    lbl_title.setObjectName("addonCardTitle")
    lbl_title.setStyleSheet(
        f"font-weight: 700; font-size: 9.5pt; color: {tok.text_primary}; background: transparent; border: none;"
    )
    lbl_status = QLabel(initial_status, card)
    lbl_status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    lbl_status.setStyleSheet(
        f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
    )
    hdr_row.addWidget(lbl_title)
    hdr_row.addStretch(1)
    hdr_row.addWidget(lbl_status)
    v_card.addLayout(hdr_row)

    lbl_desc = QLabel(description, card)
    lbl_desc.setWordWrap(True)
    lbl_desc.setStyleSheet(
        f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
    )
    v_card.addWidget(lbl_desc)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    v_card.addLayout(btn_row)
    return card, v_card, lbl_status, lbl_desc, btn_row


def _update_face_addon_status_label(dialog: QWidget) -> None:
    """Refresh the Face Recognition status label to reflect installed + enabled state."""
    if not hasattr(dialog, "lbl_opt_face_status") or not bool(getattr(dialog, "_face_addon_installed", False)):
        return
    tok = _resolve_dialog_tokens(dialog)
    enabled = True
    if hasattr(dialog, "chk_opt_face_enabled"):
        enabled = bool(dialog.chk_opt_face_enabled.isChecked())
    elif hasattr(dialog, "chk_find_people"):
        enabled = bool(dialog.chk_find_people.isChecked())
    if enabled:
        dialog.lbl_opt_face_status.setText("Installed · 281 MB")
        dialog.lbl_opt_face_status.setStyleSheet(
            f"color: {tok.success}; font-size: 8.5pt; font-weight: 600; background: transparent; border: none;"
        )
    else:
        dialog.lbl_opt_face_status.setText("Installed · 281 MB (Disabled)")
        dialog.lbl_opt_face_status.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
        )


def build_face_addon_card(dialog: QWidget, parent: QWidget) -> QWidget:
    """Create the unified Face Recognition card inside Add-ons."""
    from PySide6.QtWidgets import QCheckBox

    tok = _resolve_dialog_tokens(dialog)
    card, v_face, lbl_status, lbl_desc, face_btn_row = _create_addon_card(
        parent,
        tok,
        "Face Recognition",
        "Checking...",
        "Detects faces and groups people offline in People Directory and Batch People Tag.",
    )
    dialog.lbl_face_addon_desc = lbl_desc
    dialog.lbl_opt_face_status = lbl_status

    init_face_enabled = (
        bool(dialog.chk_find_people.isChecked()) if hasattr(dialog, "chk_find_people") else True
    )
    dialog.chk_opt_face_enabled = QCheckBox(
        "Find and group people in photos when installed", card
    )
    dialog.chk_opt_face_enabled.setChecked(init_face_enabled)
    dialog.chk_opt_face_enabled.setToolTip(
        "Detects faces and groups people in the background; synced with Options → General → Find people in your photos."
    )

    def _on_addon_face_toggled(checked: bool) -> None:
        gen_chk = getattr(dialog, "chk_find_people", None)
        if gen_chk is not None and gen_chk.isChecked() != bool(checked):
            gen_chk.blockSignals(True)
            gen_chk.setChecked(bool(checked))
            gen_chk.blockSignals(False)
        _update_face_addon_status_label(dialog)

    dialog.chk_opt_face_enabled.toggled.connect(_on_addon_face_toggled)
    gen_chk = getattr(dialog, "chk_find_people", None)
    if gen_chk is not None:
        def _on_general_face_toggled(checked: bool) -> None:
            addon_chk = getattr(dialog, "chk_opt_face_enabled", None)
            if addon_chk is not None and addon_chk.isChecked() != bool(checked):
                addon_chk.blockSignals(True)
                addon_chk.setChecked(bool(checked))
                addon_chk.blockSignals(False)
            _update_face_addon_status_label(dialog)

        gen_chk.toggled.connect(_on_general_face_toggled)
    v_face.insertWidget(2, dialog.chk_opt_face_enabled)

    dialog.btn_opt_face_download = QPushButton("Download (~281 MB)", card)
    dialog.btn_opt_face_download.setToolTip(
        "Downloads InsightFace buffalo_l face detection and recognition models for offline people tagging (~281 MB)."
    )
    dialog.btn_opt_face_uninstall = QPushButton("Uninstall", card)
    dialog.btn_opt_face_uninstall.setToolTip(
        "Removes cached face recognition models from your PC (confirmed people tags are kept)."
    )
    dialog.btn_opt_face_download.clicked.connect(lambda: on_opt_face_download(dialog))
    dialog.btn_opt_face_uninstall.clicked.connect(lambda: on_opt_face_uninstall(dialog))
    face_btn_row.addWidget(dialog.btn_opt_face_download)
    face_btn_row.addWidget(dialog.btn_opt_face_uninstall)
    face_btn_row.addStretch(1)

    dialog._opt_face_dl_thread = None
    dialog._face_addon_installed = False
    return card


def probe_face_addon_status(res: dict[str, Any]) -> None:
    """Populate `res['face_st']` / `res['face_err']` for the Add-ons tab."""
    try:
        from src.core.face_engine import FaceEngine

        res["face_st"] = FaceEngine.probe_status()
    except Exception as exc:
        res["face_err"] = str(exc)


def apply_face_addon_status(dialog: QWidget, res: dict[str, Any]) -> None:
    """Update the Face Recognition add-on card from probe status dict."""
    if not hasattr(dialog, "lbl_opt_face_status"):
        return
    tok = _resolve_dialog_tokens(dialog)

    if "face_err" in res:
        dialog._face_addon_installed = False
        dialog.lbl_opt_face_status.setText("Unavailable")
        dialog.lbl_opt_face_status.setToolTip(f"Face Recognition status unavailable: {res['face_err']}")
        dialog.lbl_opt_face_status.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
        )
        dialog.btn_opt_face_uninstall.setVisible(False)
        dialog.btn_opt_face_uninstall.setEnabled(False)
        return

    face_st = res.get("face_st")
    if not isinstance(face_st, dict):
        return
    installed = bool(face_st.get("available", False))
    dialog._face_addon_installed = installed
    if installed:
        m_name = str(face_st.get("model_name") or "buffalo_l")
        p_name = str(face_st.get("active_provider") or "CPUExecutionProvider")
        enabled = True
        if hasattr(dialog, "chk_opt_face_enabled"):
            enabled = bool(dialog.chk_opt_face_enabled.isChecked())
        elif hasattr(dialog, "chk_find_people"):
            enabled = bool(dialog.chk_find_people.isChecked())
        state_txt = "Enabled" if enabled else "Disabled"
        dialog.lbl_opt_face_status.setToolTip(f"Model: {m_name}\nProvider: {p_name}\nState: {state_txt}")
        _update_face_addon_status_label(dialog)
        dialog.btn_opt_face_download.setText("Reinstall / Repair")
        dialog.btn_opt_face_uninstall.setVisible(True)
        dialog.btn_opt_face_uninstall.setEnabled(True)
    else:
        dialog.lbl_opt_face_status.setText("Not installed · ~281 MB")
        dialog.lbl_opt_face_status.setToolTip("Optional offline InsightFace (buffalo_l) model (~281 MB)")
        dialog.lbl_opt_face_status.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
        )
        dialog.btn_opt_face_download.setText("Download (~281 MB)")
        dialog.btn_opt_face_uninstall.setVisible(False)
        dialog.btn_opt_face_uninstall.setEnabled(False)
    dialog.btn_opt_face_download.setEnabled(bool(face_st.get("insightface_installed", True)))

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and hasattr(owner, "get_active_addon_download"):
        face_dl = owner.get_active_addon_download("face")
        if face_dl is not None and hasattr(dialog, "_attach_addon_dl_thread"):
            dialog._attach_addon_dl_thread(
                "face",
                face_dl,
                dialog.btn_opt_face_download,
                dialog.btn_opt_face_uninstall,
                dialog.lbl_opt_face_status,
            )


def on_opt_face_download(dialog: QWidget) -> None:
    """Download, repair, or cancel the InsightFace add-on from the unified Add-ons tab."""
    from PySide6.QtWidgets import QApplication
    from src.workers.addon_download_worker import AddonDownloadThread

    active = getattr(dialog, "_opt_face_dl_thread", None)
    if active is not None and active.isRunning():
        active.cancel()
        return

    force_reinstall = bool(getattr(dialog, "_face_addon_installed", False))
    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and hasattr(owner, "start_background_addon_download"):
        worker = owner.start_background_addon_download("face", force_reinstall=force_reinstall)
    else:
        worker = AddonDownloadThread("face", QApplication.instance(), force_reinstall=force_reinstall)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    if hasattr(dialog, "_attach_addon_dl_thread"):
        dialog._attach_addon_dl_thread(
            "face",
            worker,
            dialog.btn_opt_face_download,
            dialog.btn_opt_face_uninstall,
            dialog.lbl_opt_face_status,
        )
        if hasattr(dialog, "face_tab") and hasattr(dialog.face_tab, "_attach_face_dl_thread"):
            dialog.face_tab._attach_face_dl_thread(worker)


def on_opt_face_uninstall(dialog: QWidget) -> None:
    """Uninstall cached InsightFace models from the unified Add-ons tab."""
    reply = QMessageBox.question(
        dialog,
        "Uninstall Face Models",
        "Remove cached InsightFace recognition models from this PC?\n\n"
        "Existing confirmed people and face tags in your catalog are kept.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    from src.core.face_engine import FaceEngine

    if FaceEngine.uninstall_models():
        QMessageBox.information(dialog, "Uninstalled", "InsightFace models removed from AppData.")
    if hasattr(dialog, "_refresh_ai_downloads_tab"):
        dialog._refresh_ai_downloads_tab()
    if hasattr(dialog, "face_tab") and hasattr(dialog.face_tab, "_refresh_engine_status"):
        dialog.face_tab._refresh_engine_status()


def on_opt_exiftool_enabled_toggled(dialog: QWidget, checked: bool) -> None:
    """Persist ExifTool enable/disable state and update Scan button availability."""
    from src.core.exiftool_service import set_exiftool_enabled

    set_exiftool_enabled(bool(checked))
    if hasattr(dialog, "btn_opt_exiftool_scan"):
        dialog.btn_opt_exiftool_scan.setEnabled(
            bool(checked) and bool(getattr(dialog, "_exiftool_available", False))
        )
    if hasattr(dialog, "_refresh_ai_downloads_tab"):
        dialog._refresh_ai_downloads_tab()


def build_exiftool_addon_card(dialog: QWidget, parent: QWidget) -> QWidget:
    """Create the unified ExifTool card inside Add-ons."""
    from PySide6.QtWidgets import QCheckBox
    from src.core.exiftool_service import is_exiftool_enabled

    tok = _resolve_dialog_tokens(dialog)
    card, v_et, lbl_status, lbl_desc, et_btn_row = _create_addon_card(
        parent,
        tok,
        "ExifTool",
        "Checking...",
        "Reads lens models, camera film profiles, shutter count, video GPS, and full file metadata, and enables expanded in-file write-back.",
    )
    dialog.lbl_exiftool_addon_desc = lbl_desc
    dialog.lbl_opt_exiftool_status = lbl_status

    dialog.chk_opt_exiftool_enabled = QCheckBox("Use ExifTool when installed", card)
    dialog.chk_opt_exiftool_enabled.setChecked(is_exiftool_enabled())
    dialog.chk_opt_exiftool_enabled.setToolTip(
        "Uses ExifTool when installed or available on PATH; uncheck to use built-in metadata reading and writing without uninstalling."
    )
    dialog.chk_opt_exiftool_enabled.toggled.connect(
        lambda checked: on_opt_exiftool_enabled_toggled(dialog, checked)
    )
    v_et.insertWidget(2, dialog.chk_opt_exiftool_enabled)

    dialog.btn_opt_exiftool_download = QPushButton("Download (~8 MB)", card)
    dialog.btn_opt_exiftool_download.setToolTip(
        "Downloads the official Windows 64-bit ExifTool v13.x add-on into AppData."
    )
    dialog.btn_opt_exiftool_remove = QPushButton("Uninstall", card)
    dialog.btn_opt_exiftool_remove.setToolTip(
        "Removes the app-managed ExifTool add-on from AppData (or clears a custom path)."
    )
    dialog.btn_opt_exiftool_locate = QPushButton("Locate...", card)
    dialog.btn_opt_exiftool_locate.setToolTip(
        "Select an existing exiftool.exe on your PC."
    )
    dialog.btn_opt_exiftool_download.clicked.connect(lambda: on_opt_exiftool_download(dialog))
    dialog.btn_opt_exiftool_remove.clicked.connect(lambda: on_opt_exiftool_remove(dialog))
    dialog.btn_opt_exiftool_locate.clicked.connect(lambda: on_opt_exiftool_locate(dialog))
    et_btn_row.addWidget(dialog.btn_opt_exiftool_download)
    et_btn_row.addWidget(dialog.btn_opt_exiftool_remove)
    et_btn_row.addWidget(dialog.btn_opt_exiftool_locate)
    dialog.btn_opt_exiftool_scan = QPushButton("Scan existing library...", card)
    dialog.btn_opt_exiftool_scan.setToolTip(
        "Scans un-enriched camera RAWs, DSLR/mirrorless photos, and videos in the background for Lens, Film Profile, Shutter Count, and GPS/Timezone."
    )
    dialog.btn_opt_exiftool_scan.setVisible(False)
    dialog.btn_opt_exiftool_scan.clicked.connect(lambda: on_opt_exiftool_scan(dialog))
    et_btn_row.addWidget(dialog.btn_opt_exiftool_scan)
    et_btn_row.addStretch(1)

    dialog.lbl_opt_exiftool_scan_progress = QLabel("", card)
    dialog.lbl_opt_exiftool_scan_progress.setStyleSheet(
        f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
    )
    dialog.lbl_opt_exiftool_scan_progress.setVisible(False)
    v_et.addWidget(dialog.lbl_opt_exiftool_scan_progress)

    dialog._opt_exiftool_dl_thread = None
    dialog._exiftool_source = None
    return card


def probe_exiftool_addon_status(res: dict[str, Any]) -> None:
    """Populate `res['exiftool_st']` / `res['exiftool_err']` off the GUI thread."""
    try:
        from src.core.exiftool_service import (
            get_exiftool_service,
            get_exiftool_source,
            is_exiftool_enabled,
            resolve_exiftool_path,
        )

        path = resolve_exiftool_path()
        source = get_exiftool_source()
        version = get_exiftool_service().get_version() if path is not None else None
        res["exiftool_st"] = {
            "available": path is not None,
            "enabled": is_exiftool_enabled(),
            "source": source,
            "path": str(path) if path is not None else "",
            "version": version or "",
        }
    except Exception as exc:
        res["exiftool_err"] = str(exc)


def apply_exiftool_addon_status(dialog: QWidget, res: dict[str, Any]) -> None:
    """Update the ExifTool add-on card from probe status dict."""
    if not hasattr(dialog, "lbl_opt_exiftool_status"):
        return
    tok = _resolve_dialog_tokens(dialog)

    if "exiftool_err" in res:
        dialog._exiftool_source = None
        dialog.lbl_opt_exiftool_status.setText("Unavailable")
        dialog.lbl_opt_exiftool_status.setToolTip(f"ExifTool status unavailable: {res['exiftool_err']}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
        )
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)
        return

    st = res.get("exiftool_st")
    if not isinstance(st, dict):
        return

    avail = bool(st.get("available"))
    enabled = bool(st.get("enabled", True))
    source = st.get("source")
    ver = str(st.get("version") or "").strip()
    ver_tag = f"v{ver}" if ver else "v13.x"
    et_path = str(st.get("path") or "")
    dialog._exiftool_source = source
    dialog._exiftool_available = avail
    if hasattr(dialog, "chk_opt_exiftool_enabled"):
        dialog.chk_opt_exiftool_enabled.blockSignals(True)
        dialog.chk_opt_exiftool_enabled.setChecked(enabled)
        dialog.chk_opt_exiftool_enabled.blockSignals(False)

    installed_txt = f"Installed ({ver_tag})" if enabled else f"Installed ({ver_tag} · Disabled)"
    installed_style = (
        f"color: {tok.success}; font-size: 8.5pt; font-weight: 600; background: transparent; border: none;"
        if enabled
        else f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
    )

    if avail and source == "addon":
        dialog.lbl_opt_exiftool_status.setText(installed_txt)
        dialog.lbl_opt_exiftool_status.setToolTip(f"Managed app add-on\nPath: {et_path}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(installed_style)
        dialog.btn_opt_exiftool_download.setText("Reinstall / Repair")
        dialog.btn_opt_exiftool_remove.setText("Uninstall")
        dialog.btn_opt_exiftool_remove.setVisible(True)
        dialog.btn_opt_exiftool_remove.setEnabled(True)
    elif avail and source == "custom":
        dialog.lbl_opt_exiftool_status.setText(installed_txt)
        dialog.lbl_opt_exiftool_status.setToolTip(f"Custom exiftool.exe path:\n{et_path}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(installed_style)
        dialog.btn_opt_exiftool_download.setText("Download (~8 MB)")
        dialog.btn_opt_exiftool_remove.setText("Uninstall")
        dialog.btn_opt_exiftool_remove.setVisible(True)
        dialog.btn_opt_exiftool_remove.setEnabled(True)
    elif avail and source == "path":
        dialog.lbl_opt_exiftool_status.setText(installed_txt)
        dialog.lbl_opt_exiftool_status.setToolTip(f"Detected on system PATH:\n{et_path}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(installed_style)
        dialog.btn_opt_exiftool_download.setText("Download (~8 MB)")
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)
    else:
        dialog.lbl_opt_exiftool_status.setText("Not installed · ~8 MB")
        dialog.lbl_opt_exiftool_status.setToolTip("Optional local metadata engine (~8 MB)")
        dialog.lbl_opt_exiftool_status.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"
        )
        dialog.btn_opt_exiftool_download.setText("Download (~8 MB)")
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if hasattr(dialog, "btn_opt_exiftool_scan"):
        dialog.btn_opt_exiftool_scan.setVisible(avail)
        dialog.btn_opt_exiftool_scan.setEnabled(avail and enabled)
        from src.ui.exiftool_enrichment_helper import (
            get_library_exiftool_backfill_status,
            is_library_exiftool_backfill_running,
        )

        running = avail and owner is not None and is_library_exiftool_backfill_running(owner)
        dialog.btn_opt_exiftool_scan.setText(
            "Stop scan" if running else "Scan existing library..."
        )
        prog_txt = get_library_exiftool_backfill_status(owner) if running else ""
        dialog.lbl_opt_exiftool_scan_progress.setText(prog_txt)
        dialog.lbl_opt_exiftool_scan_progress.setVisible(bool(prog_txt))

    if owner is not None and hasattr(owner, "get_active_addon_download"):
        et_dl = owner.get_active_addon_download("exiftool")
        if et_dl is not None and hasattr(dialog, "_attach_addon_dl_thread"):
            dialog._attach_addon_dl_thread(
                "exiftool",
                et_dl,
                dialog.btn_opt_exiftool_download,
                dialog.btn_opt_exiftool_remove,
                dialog.lbl_opt_exiftool_status,
            )


def on_opt_exiftool_download(dialog: QWidget) -> None:
    """Download, repair, or cancel the ExifTool add-on from the unified Add-ons tab."""
    from PySide6.QtWidgets import QApplication
    from src.workers.addon_download_worker import AddonDownloadThread

    active = getattr(dialog, "_opt_exiftool_dl_thread", None)
    if active is not None and active.isRunning():
        active.cancel()
        return

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and hasattr(owner, "start_background_addon_download"):
        worker = owner.start_background_addon_download("exiftool")
    else:
        worker = AddonDownloadThread("exiftool", QApplication.instance())
        worker.finished.connect(worker.deleteLater)
        worker.start()

    if hasattr(dialog, "_attach_addon_dl_thread"):
        dialog._attach_addon_dl_thread(
            "exiftool",
            worker,
            dialog.btn_opt_exiftool_download,
            dialog.btn_opt_exiftool_remove,
            dialog.lbl_opt_exiftool_status,
        )


def on_opt_exiftool_locate(dialog: QWidget) -> None:
    """Prompt user to select a custom exiftool.exe path and save to QSettings."""
    from PySide6.QtWidgets import QFileDialog
    from src.core.exiftool_service import get_exiftool_service, set_custom_exiftool_path

    exe, _ = QFileDialog.getOpenFileName(
        dialog,
        "Locate exiftool.exe",
        "",
        "ExifTool Executable (exiftool.exe exiftool);;Executables (*.exe);;All Files (*)",
    )
    if exe:
        get_exiftool_service().shutdown()
        set_custom_exiftool_path(exe)
        if hasattr(dialog, "_refresh_ai_downloads_tab"):
            dialog._refresh_ai_downloads_tab()


def on_opt_exiftool_remove(dialog: QWidget) -> None:
    """Remove app-managed ExifTool add-on or clear custom ExifTool path."""
    from src.core.exiftool_service import (
        get_exiftool_service,
        set_custom_exiftool_path,
        uninstall_exiftool_addon,
    )

    source = getattr(dialog, "_exiftool_source", None)
    if source == "custom":
        get_exiftool_service().shutdown()
        set_custom_exiftool_path(None)
        if hasattr(dialog, "_refresh_ai_downloads_tab"):
            dialog._refresh_ai_downloads_tab()
        return

    reply = QMessageBox.question(
        dialog,
        "Remove ExifTool Add-on",
        "Remove the app-managed ExifTool add-on from AppData?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    if uninstall_exiftool_addon():
        QMessageBox.information(dialog, "Removed", "ExifTool add-on removed from AppData.")
    if hasattr(dialog, "_refresh_ai_downloads_tab"):
        dialog._refresh_ai_downloads_tab()


def on_opt_exiftool_scan(dialog: QWidget) -> None:
    """Start or stop the low-priority library ExifTool backfill scan from Options -> Add-ons."""
    from src.ui.exiftool_enrichment_helper import (
        is_library_exiftool_backfill_running,
        start_library_exiftool_backfill,
        stop_library_exiftool_backfill,
    )

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is None or not hasattr(owner, "engine"):
        return

    if is_library_exiftool_backfill_running(owner):
        stop_library_exiftool_backfill(owner)
        dialog.btn_opt_exiftool_scan.setText("Stopping...")
        dialog.btn_opt_exiftool_scan.setEnabled(False)
        return

    def _on_prog(msg: str) -> None:
        if dialog.isVisible() and hasattr(dialog, "lbl_opt_exiftool_scan_progress"):
            dialog.lbl_opt_exiftool_scan_progress.setText(msg)
            dialog.lbl_opt_exiftool_scan_progress.setVisible(True)

    def _on_done(count: int, cancelled: bool) -> None:
        if not dialog.isVisible():
            return
        dialog.btn_opt_exiftool_scan.setEnabled(True)
        dialog.btn_opt_exiftool_scan.setText("Scan existing library (RAWs, DSLR && videos)")
        if hasattr(dialog, "lbl_opt_exiftool_scan_progress"):
            done_msg = "Scan stopped." if cancelled else f"✓ Completed ({count:,} item(s) updated)"
            dialog.lbl_opt_exiftool_scan_progress.setText(done_msg)
            dialog.lbl_opt_exiftool_scan_progress.setVisible(True)

    dialog.btn_opt_exiftool_scan.setText("Stop scan")
    dialog.lbl_opt_exiftool_scan_progress.setText("Scanning extended metadata: preparing...")
    dialog.lbl_opt_exiftool_scan_progress.setVisible(True)
    start_library_exiftool_backfill(owner, on_progress=_on_prog, on_finished=_on_done)


def _db_footprint_bytes(engine: DualDatabaseEngine) -> int:
    from pathlib import Path

    total = 0
    for attr in ("catalog_path", "thumbnails_path"):
        p = getattr(engine, attr, None)
        if p:
            fp = Path(p)
            for candidate in (fp, fp.with_name(fp.name + "-wal"), fp.with_name(fp.name + "-shm")):
                try:
                    if candidate.exists():
                        total += candidate.stat().st_size
                except OSError:
                    pass
    return total


def run_optimize_databases(dialog: QWidget) -> None:
    """Compact face storage, vacuum, and analyze `catalog.db` & `thumbnails.db` immediately."""
    engine = getattr(dialog, "engine", None)
    lbl_status = getattr(dialog, "lbl_maint_status", None)
    if engine is None:
        dialog.compact_requested = True
        if lbl_status is not None:
            lbl_status.setVisible(True)
            lbl_status.setText("✓ Database optimization queued on close.")
        return

    ans = QMessageBox.question(
        dialog,
        "Optimize Databases",
        "Compact face embeddings to float16, clean ignored face crops, and vacuum "
        "catalog.db and thumbnails.db now?\n\n"
        "On large libraries this may take a few seconds.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return

    from PySide6.QtCore import QEventLoop, QThread
    from PySide6.QtWidgets import QProgressDialog

    class _CompactWorker(QThread):
        finished_ok = Signal(dict, int, int)
        failed = Signal(str)

        def run(self) -> None:
            try:
                before = _db_footprint_bytes(engine)
                stats = engine.compact_catalog() or {}
                engine.compact_thumbnails()
                after = _db_footprint_bytes(engine)
                self.finished_ok.emit(dict(stats), before, after)
            except Exception as exc:
                try:
                    self.failed.emit(str(exc))
                except RuntimeError:
                    pass
            finally:
                try:
                    engine.close_thread_connections()
                except Exception:
                    pass

    btn = getattr(dialog, "btn_compact_db", None)
    if btn is not None:
        btn.setEnabled(False)

    prog = QProgressDialog("Optimizing catalog and thumbnail databases...", None, 0, 0, dialog)
    prog.setWindowTitle("Optimize Databases")
    prog.setWindowModality(Qt.WindowModal)
    prog.setCancelButton(None)
    prog.setMinimumDuration(0)

    worker = _CompactWorker(dialog)
    loop = QEventLoop(dialog)
    out: dict[str, Any] = {}

    def _on_ok(stats: dict[str, Any], before: int, after: int) -> None:
        out["stats"] = stats
        out["saved_mb"] = max(0.0, (before - after) / (1024.0 * 1024.0))

    def _on_err(msg: str) -> None:
        out["error"] = msg

    worker.finished_ok.connect(_on_ok)
    worker.failed.connect(_on_err)
    worker.finished.connect(loop.quit)

    try:
        prog.show()
        worker.start()
        loop.exec()
        worker.wait(10000)
    finally:
        prog.close()
        prog.deleteLater()
        if btn is not None:
            btn.setEnabled(True)

    if "error" in out:
        QMessageBox.warning(dialog, "Optimize Databases", f"Optimization failed:\n{out['error']}")
        return

    dialog.compact_requested = False
    stats = out.get("stats", {})
    saved_mb = float(out.get("saved_mb", 0.0))
    details: list[str] = [f"{saved_mb:.1f} MB reclaimed"]
    emb_n = int(stats.get("embeddings_compacted", 0))
    ign_n = int(stats.get("ignored_cleaned", 0)) + int(stats.get("crops_deleted", 0))
    if emb_n > 0:
        details.append(f"{emb_n:,} face vectors compacted to float16")
    if ign_n > 0:
        details.append(f"{ign_n:,} ignored face items cleaned")
    if lbl_status is not None:
        lbl_status.setVisible(True)
        lbl_status.setText(f"✓ Databases optimized ({'; '.join(details)}).")
    if hasattr(dialog, "_refresh_db_stats"):
        dialog._refresh_db_stats()


class _ConsolidateSignals(QObject):
    finished = Signal(dict)
    failed = Signal(str)


class _ConsolidateOriginalsRunnable(QRunnable):
    """Module-level QRunnable for off-thread .OriginalFiles -> Original Images consolidation."""

    def __init__(self, engine: DualDatabaseEngine) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.signals = _ConsolidateSignals()

    def run(self) -> None:
        try:
            from src.core.originals_vault import consolidate_legacy_originals

            repo = CatalogRepository(self.engine)
            res = consolidate_legacy_originals(repo)
            self.signals.finished.emit(res)
        except Exception as exc:
            try:
                self.signals.failed.emit(str(exc))
            except RuntimeError:
                pass
        finally:
            if self.engine is not None:
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass


def build_originals_options_group(dialog: QWidget, parent: QWidget, retention_days: int) -> QGroupBox:
    """Build the 'Original photos' group box for Options -> Save & Originals."""
    from src.core.originals_vault import (
        ORIGINALS_STORAGE_MODE_KEY,
        STORAGE_MODE_PER_FOLDER,
        get_originals_vault_dir,
        normalize_storage_mode,
        resolve_db_dir_from_repo,
    )
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(
        getattr(dialog, "_theme_name", None)
        or ("dark" if getattr(dialog, "_is_dark", False) else "wlpg_aero")
    )
    vault_dir = get_originals_vault_dir(resolve_db_dir_from_repo(getattr(dialog, "engine", None)))
    cur_mode = normalize_storage_mode(
        str(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(ORIGINALS_STORAGE_MODE_KEY, "") or "")
    )

    orig_group = QGroupBox("Original photos", parent)
    orig_layout = QVBoxLayout(orig_group)
    orig_layout.setContentsMargins(12, 10, 12, 10)
    orig_layout.setSpacing(8)

    lbl_orig_desc = QLabel(
        "Edited photos keep untouched pre-edit copies so you can revert later.",
        orig_group,
    )
    lbl_orig_desc.setWordWrap(True)
    orig_layout.addWidget(lbl_orig_desc)

    lbl_loc_hdr = QLabel("Original Backup Location:", orig_group)
    lbl_loc_hdr.setStyleSheet("font-weight: 600;")
    orig_layout.addWidget(lbl_loc_hdr)

    dialog.rad_orig_central = QRadioButton(
        "Central folder alongside database (Recommended — keeps photo folders clean)",
        orig_group,
    )
    dialog.rad_orig_per_folder = QRadioButton(
        "Inside each photo folder (.OriginalFiles — portable with folders)",
        orig_group,
    )
    dialog.rad_orig_central.setChecked(cur_mode != STORAGE_MODE_PER_FOLDER)
    dialog.rad_orig_per_folder.setChecked(cur_mode == STORAGE_MODE_PER_FOLDER)
    orig_layout.addWidget(dialog.rad_orig_central)

    vault_row = QHBoxLayout()
    vault_row.setContentsMargins(22, 0, 0, 0)
    vault_row.setSpacing(8)
    dialog.lbl_vault_path = QLabel(str(vault_dir), orig_group)
    dialog.lbl_vault_path.setWordWrap(True)
    dialog.lbl_vault_path.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    vault_row.addWidget(dialog.lbl_vault_path, 1)
    dialog.btn_open_originals = QPushButton("Open Originals Folder", orig_group)
    dialog.btn_open_originals.setToolTip(
        "Opens the centralized Original Images folder where untouched pre-edit copies are kept."
    )
    dialog.btn_open_originals.clicked.connect(
        lambda: (
            vault_dir.mkdir(parents=True, exist_ok=True),
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(vault_dir))),
        )
    )
    vault_row.addWidget(dialog.btn_open_originals)
    orig_layout.addLayout(vault_row)
    orig_layout.addWidget(dialog.rad_orig_per_folder)

    h_ret_row = QHBoxLayout()
    h_ret_row.setSpacing(10)
    h_ret_row.addWidget(QLabel("Move originals to Recycle Bin after:", orig_group))
    dialog.cmb_retention = QComboBox(orig_group)
    dialog.cmb_retention.setMinimumWidth(160)
    for _rlbl, _rdays in (
        ("Never", 99999),
        ("One day", 1),
        ("One week", 7),
        ("One month", 30),
        ("Six months", 180),
        ("One year", 365),
    ):
        dialog.cmb_retention.addItem(_rlbl, _rdays)
    dialog.cmb_retention.setToolTip(
        "Automatically cleans up old pre-edit backups after this time to save drive space; choose 'Never' to keep revert originals indefinitely."
    )
    best_idx = 4
    for i in range(dialog.cmb_retention.count()):
        if dialog.cmb_retention.itemData(i) == retention_days:
            best_idx = i
            break
    dialog.cmb_retention.setCurrentIndex(best_idx)
    dialog.cmb_retention.currentIndexChanged.connect(dialog._on_retention_cmb_changed)
    h_ret_row.addWidget(dialog.cmb_retention)
    h_ret_row.addStretch(1)
    orig_layout.addLayout(h_ret_row)

    h_prune_row = QHBoxLayout()
    h_prune_row.setSpacing(10)
    dialog.btn_prune_backups = QPushButton("Clean Up Edit Originals", orig_group)
    dialog.btn_prune_backups.setToolTip(
        "Immediately removes expired pre-edit copies past your retention period (does not affect catalog backups)."
    )
    dialog.btn_prune_backups.clicked.connect(dialog._on_prune_clicked)
    h_prune_row.addWidget(dialog.btn_prune_backups)

    dialog.btn_consolidate_originals = QPushButton(
        "Consolidate .OriginalFiles into Central Folder...", orig_group
    )
    dialog.btn_consolidate_originals.setToolTip(
        "Moves older hidden .OriginalFiles backups from your photo folders into the central Original Images folder."
    )
    dialog.btn_consolidate_originals.setEnabled(getattr(dialog, "engine", None) is not None)
    dialog.btn_consolidate_originals.clicked.connect(lambda: run_consolidate_originals(dialog))
    h_prune_row.addWidget(dialog.btn_consolidate_originals)
    h_prune_row.addStretch(1)
    orig_layout.addLayout(h_prune_row)

    dialog.lbl_orig_status = QLabel("", orig_group)
    dialog.lbl_orig_status.setWordWrap(True)
    dialog.lbl_orig_status.setStyleSheet(f"color: {tok.accent}; font-weight: 600;")
    dialog.lbl_orig_status.setVisible(False)
    orig_layout.addWidget(dialog.lbl_orig_status)
    return orig_group


def run_consolidate_originals(dialog: QWidget) -> None:
    """Confirm and run off-thread consolidation of legacy .OriginalFiles into the central vault."""
    engine = getattr(dialog, "engine", None)
    if engine is None:
        return
    ans = QMessageBox.question(
        dialog,
        "Consolidate .OriginalFiles into Central Folder",
        "Move existing hidden .OriginalFiles backups from your cataloged photo folders into "
        "the central Original Images folder alongside your database?\n\n"
        "Empty .OriginalFiles folders will be removed automatically; any unrecognized files "
        "will be left untouched.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return

    btn = getattr(dialog, "btn_consolidate_originals", None)
    lbl = getattr(dialog, "lbl_orig_status", None)
    if btn is not None:
        btn.setEnabled(False)
    if lbl is not None:
        lbl.setVisible(True)
        lbl.setText("Consolidating legacy .OriginalFiles backups...")

    worker = _ConsolidateOriginalsRunnable(engine)
    dialog._consolidate_worker = worker

    def _on_done(res: dict) -> None:
        if btn is not None:
            btn.setEnabled(True)
        moved = int(res.get("moved", 0))
        dirs_removed = int(res.get("dirs_removed", 0))
        already = int(res.get("already_central", 0))
        summary = (
            f"Moved {moved:,} backup(s) into Original Images and removed {dirs_removed:,} "
            f"empty .OriginalFiles folder(s)."
        )
        if already > 0 and moved == 0:
            summary = f"All {already:,} backup(s) are already in Original Images (removed {dirs_removed:,} empty folder(s))."
        if lbl is not None:
            lbl.setVisible(True)
            lbl.setText(f"✓ {summary}")
        QMessageBox.information(dialog, "Consolidation Complete", summary)

    def _on_fail(err: str) -> None:
        if btn is not None:
            btn.setEnabled(True)
        if lbl is not None:
            lbl.setVisible(True)
            lbl.setText(f"Consolidation failed: {err}")
        QMessageBox.warning(dialog, "Consolidation Failed", err)

    worker.signals.finished.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    worker.signals.failed.connect(_on_fail, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(worker)


def run_prune_edit_originals(dialog: QWidget) -> None:
    """Clean expired pre-edit copies immediately across central and legacy backups."""
    from src.core.originals_vault import prune_expired_originals

    engine = getattr(dialog, "engine", None)
    lbl_status = getattr(dialog, "lbl_orig_status", None) or getattr(dialog, "lbl_maint_status", None)
    if engine is None:
        dialog.prune_backups_requested = True
        if lbl_status is not None:
            lbl_status.setVisible(True)
            lbl_status.setText("✓ Expired edit-original cleanup queued on close.")
        return

    days = int(dialog.retention_days()) if hasattr(dialog, "retention_days") else 180
    if days >= 99999:
        QMessageBox.information(
            dialog,
            "Clean Up Edit Originals",
            "Retention is currently set to 'Never', so no edit originals are marked expired.",
        )
        return

    ans = QMessageBox.question(
        dialog,
        "Clean Up Edit Originals",
        f"Delete pre-edit image copies older than {days} day(s)?\n\n"
        "This does not affect your edited photos or SQLite catalog backups.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return

    res = prune_expired_originals(CatalogRepository(engine), days)
    removed = int(res.get("pruned", 0))
    dialog.prune_backups_requested = False
    if lbl_status is not None:
        lbl_status.setVisible(True)
        if removed > 0:
            lbl_status.setText(f"✓ Removed {removed:,} expired edit original(s).")
        else:
            lbl_status.setText("✓ No expired edit originals found past your retention period.")


def run_backup_catalog_now(dialog: QWidget) -> None:
    """Run an online SQLite catalog snapshot immediately (falls back to queued flag when engine is None)."""
    import datetime
    from pathlib import Path
    from PySide6.QtWidgets import QFileDialog

    engine = getattr(dialog, "engine", None)
    lbl_status = getattr(dialog, "lbl_maint_status", None)
    if engine is None:
        dialog.backup_requested = True
        if lbl_status is not None:
            lbl_status.setVisible(True)
            lbl_status.setText("✓ Catalog backup queued on close.")
        return

    default_name = f"catalog_backup_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    dest_path, _ = QFileDialog.getSaveFileName(
        dialog,
        "Backup Catalog Database",
        str(Path.home() / "Documents" / default_name),
        "SQLite Database (*.db);;All Files (*)",
    )
    if not dest_path:
        return
    try:
        engine.backup_catalog(dest_path)
        dialog.backup_requested = False
        if lbl_status is not None:
            lbl_status.setVisible(True)
            lbl_status.setText(f"✓ Catalog backed up to {Path(dest_path).name}.")
    except Exception as exc:
        QMessageBox.critical(dialog, "Backup Error", f"Failed to create database backup:\n{exc}")


def run_rebuild_thumbnails_now(dialog: QWidget) -> None:
    """Clear preview thumbnail cache immediately so visible thumbnails regenerate sharply."""
    engine = getattr(dialog, "engine", None)
    lbl_status = getattr(dialog, "lbl_maint_status", None)
    if engine is None:
        dialog.rebuild_thumbs_requested = True
        if lbl_status is not None:
            lbl_status.setVisible(True)
            lbl_status.setText("✓ Thumbnail cache rebuild queued on close (regenerates preview thumbnails).")
        return

    ans = QMessageBox.question(
        dialog,
        "Rebuild Thumbnails",
        "Clear all cached preview thumbnails in thumbnails.db so they regenerate freshly?\n\n"
        "Your original photos and edits are never modified.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and hasattr(owner, "rebuild_thumbnail_cache"):
        owner.rebuild_thumbnail_cache()
    else:
        with engine.thumbnails_transaction() as conn:
            conn.execute("DELETE FROM thumbnails;")
    dialog.rebuild_thumbs_requested = False
    if lbl_status is not None:
        lbl_status.setVisible(True)
        lbl_status.setText("✓ Preview thumbnail cache cleared; regenerating visible thumbnails.")
    if hasattr(dialog, "_refresh_db_stats"):
        dialog._refresh_db_stats()


def run_fresh_start_extra_cleanup(main_win: Any) -> None:
    """
    Perform complete Fresh Start wipe on MainWindow:
    close semantic_repo before deleting semantic_vectors.db / catalog.db / thumbnails.db
    (while explicitly preserving the Original Images backup vault),
    clear QSettings (preserving db/custom_dir), remove settings/breadcrumb JSON files,
    and clear secondary view & delegate caches.
    """
    from pathlib import Path
    from PySide6.QtCore import QSettings

    sem_repo = getattr(main_win, "semantic_repo", None)
    if sem_repo is not None:
        try:
            sem_repo.close()
        except Exception:
            pass
        main_win.semantic_repo = None
    if hasattr(main_win, "_semantic_engine"):
        main_win._semantic_engine = None
    if hasattr(main_win, "subj_vecs"):
        main_win.subj_vecs = {}

    main_win.engine.reset_all_databases()

    from src.ui.app_state_helper import LEGACY_SETTINGS_STORES, get_app_settings

    settings = get_app_settings()
    custom_db = settings.value("db/custom_dir", None)
    custom_storage_db = settings.value("storage/custom_db_dir", None)
    settings.clear()
    if custom_db:
        settings.setValue("db/custom_dir", custom_db)
    if custom_storage_db:
        settings.setValue("storage/custom_db_dir", custom_storage_db)
    settings.sync()

    for org, app_name in LEGACY_SETTINGS_STORES:
        try:
            legacy_settings = QSettings(org, app_name)
            legacy_settings.clear()
            legacy_settings.sync()
        except Exception:
            pass

    try:
        from src.utils.paths import get_app_data_dir

        app_dir = Path(get_app_data_dir())
        for fname in ("settings.json", "scan_breadcrumb.json"):
            try:
                (app_dir / fname).unlink(missing_ok=True)
            except OSError:
                pass
    except Exception:
        pass

    delegate = getattr(main_win, "card_delegate", None)
    if delegate is not None and hasattr(delegate, "_scaled_pixmap_cache"):
        try:
            delegate._scaled_pixmap_cache.clear()
        except Exception:
            pass

    if getattr(main_win, "_people_directory_view", None) is not None:
        try:
            pv = main_win._people_directory_view
            pv._all_named_people = []
            pv._all_unnamed_clusters = []
            pv.refresh_directory(recluster_unnamed=False, force=True)
        except Exception:
            pass

    if getattr(main_win, "_batch_people_view", None) is not None:
        try:
            main_win._batch_people_view.refresh_suggestions(debounce=False)
        except Exception:
            pass

    dock = getattr(main_win, "right_tag_dock", None)
    if dock is not None and hasattr(dock, "bind_selection"):
        try:
            dock.bind_selection([], {})
        except Exception:
            pass


def make_theme_preview_icon(theme_key: str) -> Any:
    """Paint a crisp 2x-DPR 3-band mini window swatch icon using ThemeTokens."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(theme_key)
    w, h = 44, 30
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    radius = float(max(3, min(6, tok.radius_md)))
    outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
    clip = QPainterPath()
    clip.addRoundedRect(outer, radius, radius)
    p.setClipPath(clip)

    # Canvas background
    p.fillRect(QRectF(0, 0, w, h), QColor(tok.bg_surface))

    # Top chrome strip
    header_col = QColor(tok.bg_header or tok.bg_elevated)
    p.fillRect(QRectF(0, 0, w, 9.0), header_col)
    border_subtle = QColor(tok.border_subtle)
    p.setPen(QPen(border_subtle, 1.0))
    p.drawLine(0, 9, w, 9)

    # 3 tiny chrome dots on the left of the header strip
    dot_col = QColor(tok.border_strong or tok.border_subtle)
    p.setPen(Qt.NoPen)
    p.setBrush(dot_col)
    for dx in (4.5, 8.5, 12.5):
        p.drawEllipse(QRectF(dx, 3.8, 2.2, 2.2))

    # Left mini sidebar in canvas band
    p.fillRect(QRectF(0.5, 9.5, 11.5, h - 10.0), QColor(tok.bg_card))
    p.setPen(QPen(border_subtle, 1.0))
    p.drawLine(12, 9, 12, h)

    # Two small card tiles in canvas
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(tok.selection_bg))
    p.drawRoundedRect(QRectF(15.5, 12.0, 11.0, 6.5), 1.5, 1.5)
    p.setBrush(QColor(tok.bg_elevated))
    p.setPen(QPen(border_subtle, 0.7))
    p.drawRoundedRect(QRectF(28.5, 12.0, 11.5, 6.5), 1.5, 1.5)

    # Accent pill
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(tok.accent))
    p.drawRoundedRect(QRectF(15.5, 20.5, 16.0, 5.0), 2.5, 2.5)

    # Outer border
    p.setClipping(False)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(tok.border_strong or tok.border_subtle), 1.0))
    p.drawRoundedRect(outer, radius, radius)
    p.end()
    return QIcon(pm)


def _style_wizard_pill(pill: QLabel, tok: Any) -> None:
    """Style a Step 3 add-on pill badge according to its `pill_state` property and ThemeTokens."""
    state = str(pill.property("pill_state") or "muted")
    if state == "installed":
        if getattr(tok, "is_dark", False):
            bg, border, fg = "#142921", "#1E4635", "#4ADE80"
        else:
            bg, border, fg = "#DCFCE7", "#86EFAC", "#166534"
    elif state == "download":
        bg, border, fg = tok.accent, tok.accent_hover, tok.text_on_accent
    else:
        bg, border, fg = tok.bg_surface, tok.border_subtle, tok.text_secondary
    pill.setStyleSheet(
        f"background-color: {bg}; color: {fg}; "
        f"border: 1px solid {border}; border-radius: 9px; "
        f"padding: 2px 9px; font-family: 'Segoe UI'; font-size: 8pt; font-weight: 600;"
    )


def update_wizard_addons_theme(wizard: Any, tok: Any) -> None:
    """Update Step 3 add-on rows, scroll area, and right-side status pills to match ThemeTokens."""
    from PySide6.QtWidgets import QCheckBox
    from src.ui.theme_tokens import scrollbar_qss

    scroll = getattr(wizard, "_wizard_addon_scroll", None)
    if scroll is not None:
        scroll.setStyleSheet(
            "QScrollArea#WizardAddonsScroll { background: transparent; border: none; }"
            "QWidget#WizardAddonsContainer { background: transparent; }"
            + scrollbar_qss(theme_name=tok.name)
        )

    row_qss = (
        f"QFrame#WizardAddonRow {{ background-color: {tok.bg_card}; "
        f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; }}"
    )
    for row in getattr(wizard, "_wizard_addon_rows", ()):
        row.setStyleSheet(row_qss)

    chk_title_qss = (
        f"QCheckBox {{ font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; "
        f"color: {tok.text_primary}; background: transparent; }}"
        f"QCheckBox:disabled {{ color: {tok.text_secondary}; }}"
    )
    lbl_title_qss = (
        f"font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; "
        f"color: {tok.text_primary}; background: transparent; border: none;"
    )
    for tw in getattr(wizard, "_wizard_addon_titles", ()):
        if isinstance(tw, QCheckBox):
            tw.setStyleSheet(chk_title_qss)
        else:
            tw.setStyleSheet(lbl_title_qss)

    desc_qss = (
        f"font-family: 'Segoe UI'; font-size: 8.2pt; color: {tok.text_secondary}; "
        f"background: transparent; border: none;"
    )
    for desc in getattr(wizard, "_wizard_addon_descs", ()):
        desc.setStyleSheet(desc_qss)

    pills = getattr(wizard, "_wizard_addon_pills", None)
    if pills is not None:
        for pill in pills:
            _style_wizard_pill(pill, tok)
    else:
        for lbl in getattr(wizard, "_wizard_installed_labels", ()):
            _style_wizard_pill(lbl, tok)


def build_wizard_addons_page(
    wizard: QWidget,
    stack: QWidget,
    *,
    find_people_enabled: bool,
    face_installed: bool,
    semantic_installed: bool,
    lama_installed: bool,
    depth_installed: bool | None = None,
    exiftool_installed: bool | None = None,
    insightface_installed: bool | None = None,
) -> QWidget:
    """Build Step 3 (`3. Add-ons`) of FirstRunSetupWizard with 5 symmetric toggle cards."""
    import importlib.util
    from PySide6.QtWidgets import QCheckBox, QFrame, QScrollArea, QSizePolicy

    if depth_installed is None:
        try:
            from src.imaging.relight_presets import find_depth_model_file

            depth_installed = find_depth_model_file() is not None
        except Exception:
            depth_installed = False
    if exiftool_installed is None:
        try:
            from src.core.exiftool_service import resolve_exiftool_path

            exiftool_installed = resolve_exiftool_path() is not None
        except Exception:
            exiftool_installed = False
    if insightface_installed is None:
        if face_installed:
            insightface_installed = True
        else:
            try:
                insightface_installed = importlib.util.find_spec("insightface") is not None
            except Exception:
                insightface_installed = False

    # Pure-disk / cv2-free persisted enabled states for installed add-ons
    try:
        from src.core.semantic_engine import is_semantic_enabled

        sem_enabled_init = is_semantic_enabled()
    except Exception:
        sem_enabled_init = True
    try:
        lama_enabled_init = bool(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
                "ai/lama_enabled", True, type=bool
            )
        )
    except Exception:
        lama_enabled_init = True
    try:
        from src.imaging.relight_presets import is_depth_model_enabled

        depth_enabled_init = is_depth_model_enabled()
    except Exception:
        depth_enabled_init = True
    try:
        from src.core.exiftool_service import is_exiftool_enabled

        exif_enabled_init = is_exiftool_enabled()
    except Exception:
        exif_enabled_init = True

    wizard._depth_model_installed = bool(depth_installed)
    wizard._exiftool_installed = bool(exiftool_installed)

    addon_rows: list[QFrame] = []
    addon_titles: list[QWidget] = []
    addon_descs: list[QLabel] = []
    addon_pills: list[QLabel] = []
    installed_labels: list[QLabel] = []
    wizard._wizard_addon_rows = addon_rows
    wizard._wizard_addon_titles = addon_titles
    wizard._wizard_addon_descs = addon_descs
    wizard._wizard_addon_pills = addon_pills
    wizard._wizard_installed_labels = installed_labels

    page3 = QWidget(stack)
    p3 = QVBoxLayout(page3)
    p3.setContentsMargins(4, 8, 4, 4)
    p3.setSpacing(8)

    lbl_p3 = QLabel("Optional Offline Add-ons (100% Local on This PC):", page3)
    lbl_p3.setObjectName("WizardSectionLabel")
    wizard.lbl_wizard_addons_heading = lbl_p3
    p3.addWidget(lbl_p3)

    scroll = QScrollArea(page3)
    scroll.setObjectName("WizardAddonsScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.viewport().setAutoFillBackground(False)
    wizard._wizard_addon_scroll = scroll

    container = QWidget(scroll)
    container.setObjectName("WizardAddonsContainer")
    rows_lay = QVBoxLayout(container)
    rows_lay.setContentsMargins(0, 0, 4, 0)
    rows_lay.setSpacing(6)

    def _add_addon_row(
        title: str,
        desc_text: str,
        size_mb: int,
        installed: bool,
        checked: bool,
        *,
        enabled: bool = True,
        tooltip: str = "",
    ) -> tuple[QCheckBox, QLabel]:
        row = QFrame(container)
        row.setObjectName("WizardAddonRow")
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(10, 7, 10, 7)
        row_lay.setSpacing(10)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(2)

        chk = QCheckBox(title, row)
        chk.setChecked(bool(checked))
        chk.setEnabled(bool(enabled))
        if tooltip:
            chk.setToolTip(tooltip)
        left_col.addWidget(chk)
        addon_titles.append(chk)

        lbl_desc = QLabel(desc_text, row)
        lbl_desc.setWordWrap(True)
        left_col.addWidget(lbl_desc)
        addon_descs.append(lbl_desc)

        row_lay.addLayout(left_col, 1)

        pill = QLabel(row)
        pill.setObjectName("WizardAddonPill")
        pill.setAlignment(Qt.AlignCenter)
        pill.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        if installed:
            pill.setText("Installed")
            pill.setProperty("pill_state", "installed")
            installed_labels.append(pill)
        else:
            def _sync_pill(is_checked: bool, p_lbl: QLabel = pill, mb: int = size_mb) -> None:
                if is_checked:
                    p_lbl.setText(f"Will download (~{mb} MB)")
                    p_lbl.setProperty("pill_state", "download")
                else:
                    p_lbl.setText(f"~{mb} MB")
                    p_lbl.setProperty("pill_state", "muted")
                _style_wizard_pill(p_lbl, _resolve_dialog_tokens(wizard))

            _sync_pill(bool(checked))
            chk.toggled.connect(_sync_pill)

        row_lay.addWidget(pill, 0, Qt.AlignRight | Qt.AlignVCenter)
        addon_pills.append(pill)

        rows_lay.addWidget(row)
        addon_rows.append(row)
        return chk, pill

    # 1. Face Recognition (~281 MB)
    can_use_face = bool(face_installed) or bool(insightface_installed)
    face_checked = bool(find_people_enabled) and can_use_face
    face_tip = (
        ""
        if can_use_face
        else "The insightface package is not installed in this environment, so face models cannot be downloaded."
    )
    face_desc = (
        "Detect and group people in your photos"
        if can_use_face
        else "Detect and group people in your photos (requires insightface package)"
    )
    face_chk, _ = _add_addon_row(
        "Face Recognition",
        face_desc,
        281,
        bool(face_installed),
        face_checked,
        enabled=can_use_face,
        tooltip=face_tip,
    )
    wizard.chk_find_people = face_chk
    wizard.chk_download_face_models = face_chk

    # 2. Visual Search & Subjects (~162 MB)
    sem_chk, _ = _add_addon_row(
        "Visual Search & Subjects",
        "Search photos by description and browse visual subjects",
        162,
        bool(semantic_installed),
        sem_enabled_init if semantic_installed else False,
    )
    wizard.chk_download_semantic_models = sem_chk

    # 3. AI Inpainting (LaMa) (~208 MB)
    lama_chk, _ = _add_addon_row(
        "AI Inpainting (LaMa)",
        "Neural object removal, straighten fill, and AI expand",
        208,
        bool(lama_installed),
        lama_enabled_init if lama_installed else False,
    )
    wizard.chk_download_lama_model = lama_chk

    # 4. Depth & Portrait Light (~99 MB)
    depth_chk, _ = _add_addon_row(
        "Depth & Portrait Light",
        "Portrait blur (bokeh), 3D relighting, and subject cutout",
        99,
        bool(depth_installed),
        depth_enabled_init if depth_installed else False,
    )
    wizard.chk_download_depth_model = depth_chk

    # 5. ExifTool (~8 MB)
    exif_chk, _ = _add_addon_row(
        "ExifTool",
        "Camera lenses, film profiles, video GPS, and extended metadata",
        8,
        bool(exiftool_installed),
        exif_enabled_init if exiftool_installed else False,
        tooltip="Adds lens details, film profiles, shutter count, video GPS, and broader in-file metadata write-back.",
    )
    wizard.chk_download_exiftool = exif_chk

    rows_lay.addStretch(1)
    scroll.setWidget(container)
    p3.addWidget(scroll, 1)

    lbl_addons_note = QLabel(
        "All add-ons run 100% offline and stay optional. You can also manage OCR engines or uninstall add-ons anytime in Options → Add-ons.",
        page3,
    )
    lbl_addons_note.setObjectName("WizardSub")
    lbl_addons_note.setWordWrap(True)
    p3.addWidget(lbl_addons_note)
    update_wizard_addons_theme(wizard, _resolve_dialog_tokens(wizard))
    return page3


def build_lama_addon_card(dialog: Any, parent: QWidget) -> QWidget:
    """Create the uniform AI Inpainting (LaMa) card inside Add-ons."""
    from PySide6.QtWidgets import QCheckBox

    tok = _resolve_dialog_tokens(dialog)
    card, v_lama, lbl_status, lbl_desc, lama_btn_row = _create_addon_card(
        parent,
        tok,
        "AI Inpainting (LaMa)",
        "Checking...",
        "Upgrades Object Eraser, Crop AI Expand, Straighten, and Panorama edge fill.",
    )
    dialog.lbl_lama_desc = lbl_desc
    dialog.lbl_opt_lama_status = lbl_status

    dialog.chk_opt_lama_enabled = QCheckBox("Use AI Inpainting (LaMa) when installed", card)
    dialog.chk_opt_lama_enabled.setToolTip(
        "Uses the high-quality LaMa model (lama_fp32.onnx) to fill erased areas; uncheck to switch back to the faster built-in filler without uninstalling."
    )
    dialog.chk_opt_lama_enabled.toggled.connect(dialog._on_opt_lama_enabled_toggled)
    # Insert checkbox above the action buttons row
    v_lama.insertWidget(2, dialog.chk_opt_lama_enabled)

    dialog.btn_opt_lama_download = QPushButton("Download (~208 MB)", card)
    dialog.btn_opt_lama_download.setToolTip(
        "Downloads the offline LaMa inpainting model (lama_fp32.onnx, ~208 MB)."
    )
    dialog.btn_opt_lama_uninstall = QPushButton("Uninstall", card)
    dialog.btn_opt_lama_uninstall.setToolTip(
        "Removes the downloaded AI fill model to free disk space; editing tools fall back to the built-in filler."
    )
    dialog.btn_opt_lama_download.clicked.connect(dialog._on_opt_lama_download)
    dialog.btn_opt_lama_uninstall.clicked.connect(dialog._on_opt_lama_uninstall)
    lama_btn_row.addWidget(dialog.btn_opt_lama_download)
    lama_btn_row.addWidget(dialog.btn_opt_lama_uninstall)
    lama_btn_row.addStretch(1)
    return card


def build_depth_addon_card(dialog: Any, parent: QWidget) -> QWidget:
    """Create the uniform AI Depth Map (Depth Anything V2) card inside Add-ons."""
    from PySide6.QtWidgets import QCheckBox

    tok = _resolve_dialog_tokens(dialog)
    card, v_depth, lbl_status, lbl_desc, depth_btn_row = _create_addon_card(
        parent,
        tok,
        "Depth & Portrait Light",
        "Checking...",
        "Upgrades Depth & Light 2.0 with true 3D surface lighting, occlusion shadows, realistic depth bokeh, atmospheric haze, and cleaner sky masks.",
    )
    dialog.lbl_depth_desc = lbl_desc
    dialog.lbl_opt_depth_status = lbl_status

    dialog.chk_opt_depth_enabled = QCheckBox("Use Depth & Portrait Light AI when installed", card)
    dialog.chk_opt_depth_enabled.setToolTip(
        "Uses the Depth Anything V2 Small model (depth_anything_v2_vits.onnx) for Depth & Light 2.0; uncheck to switch back to the fast built-in estimator without uninstalling."
    )
    dialog.chk_opt_depth_enabled.toggled.connect(
        lambda checked: on_opt_depth_enabled_toggled(dialog, checked)
    )
    v_depth.insertWidget(2, dialog.chk_opt_depth_enabled)

    dialog.btn_opt_depth_download = QPushButton("Download (~99 MB)", card)
    dialog.btn_opt_depth_download.setToolTip(
        "Downloads the offline Depth Anything V2 Small model (depth_anything_v2_vits.onnx, ~99 MB)."
    )
    dialog.btn_opt_depth_uninstall = QPushButton("Uninstall", card)
    dialog.btn_opt_depth_uninstall.setToolTip(
        "Removes the downloaded AI depth model to free disk space; Depth & Light 2.0 falls back to the built-in estimator."
    )
    dialog.btn_opt_depth_download.clicked.connect(lambda: on_opt_depth_download(dialog))
    dialog.btn_opt_depth_uninstall.clicked.connect(lambda: on_opt_depth_uninstall(dialog))
    depth_btn_row.addWidget(dialog.btn_opt_depth_download)
    depth_btn_row.addWidget(dialog.btn_opt_depth_uninstall)
    depth_btn_row.addStretch(1)
    return card


def probe_depth_addon_status(res: dict[str, Any]) -> None:
    """Populate `res['depth_st']` / `res['depth_err']` off the GUI thread (zero onnxruntime/cv2 import)."""
    try:
        from src.imaging.relight_presets import get_depth_model_status, is_depth_model_enabled

        res["depth_st"] = get_depth_model_status()
        res["depth_enabled"] = is_depth_model_enabled()
    except Exception as exc:
        res["depth_err"] = str(exc)


def apply_depth_addon_status(dialog: Any, res: dict[str, Any]) -> None:
    """Update the AI Depth Map add-on card from probe status dict."""
    if not hasattr(dialog, "lbl_opt_depth_status"):
        return
    tok = _resolve_dialog_tokens(dialog)
    green_style = f"color: {tok.success}; font-size: 8.5pt; font-weight: 600; background: transparent; border: none;"
    muted_style = f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; border: none;"

    if "depth_err" in res:
        dialog.lbl_opt_depth_status.setText("Unavailable")
        dialog.lbl_opt_depth_status.setToolTip(f"Status unavailable: {res['depth_err']}")
        dialog.lbl_opt_depth_status.setStyleSheet(muted_style)
        return
    if "depth_st" not in res:
        return
    st = res["depth_st"]
    enabled = bool(res.get("depth_enabled", st.get("enabled", True)))
    dialog.chk_opt_depth_enabled.blockSignals(True)
    dialog.chk_opt_depth_enabled.setChecked(enabled)
    dialog.chk_opt_depth_enabled.blockSignals(False)
    size_mb = float(st.get("size_mb", 99) or 99)
    if st.get("installed"):
        state_txt = "Enabled" if enabled else "Disabled (using built-in estimator)"
        dialog.lbl_opt_depth_status.setText(
            f"Installed · {size_mb:.0f} MB" if enabled else f"Installed · {size_mb:.0f} MB (Disabled)"
        )
        dialog.lbl_opt_depth_status.setToolTip(f"Model file: {st.get('filename')}\nState: {state_txt}")
        dialog.lbl_opt_depth_status.setStyleSheet(green_style if enabled else muted_style)
        dialog.btn_opt_depth_download.setText("Reinstall / Repair")
        dialog.btn_opt_depth_uninstall.setVisible(True)
        dialog.btn_opt_depth_uninstall.setEnabled(True)
    else:
        dialog.lbl_opt_depth_status.setText(f"Not installed · ~{size_mb:.0f} MB")
        dialog.lbl_opt_depth_status.setToolTip("Optional Depth Anything V2 Small ONNX model (depth_anything_v2_vits.onnx)")
        dialog.lbl_opt_depth_status.setStyleSheet(muted_style)
        dialog.btn_opt_depth_download.setText(f"Download (~{size_mb:.0f} MB)")
        dialog.btn_opt_depth_uninstall.setVisible(False)
        dialog.btn_opt_depth_uninstall.setEnabled(False)
    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None and hasattr(owner, "get_active_addon_download"):
        depth_dl = owner.get_active_addon_download("depth")
        if depth_dl is not None:
            dialog._attach_addon_dl_thread(
                "depth",
                depth_dl,
                dialog.btn_opt_depth_download,
                dialog.btn_opt_depth_uninstall,
                dialog.lbl_opt_depth_status,
            )


def on_opt_depth_enabled_toggled(dialog: Any, checked: bool) -> None:
    from src.imaging.relight_presets import set_depth_model_enabled

    set_depth_model_enabled(bool(checked))
    dialog._refresh_ai_downloads_tab()


def on_opt_depth_download(dialog: Any) -> None:
    dialog._start_or_cancel_opt_addon(
        "depth", dialog.btn_opt_depth_download, dialog.btn_opt_depth_uninstall, dialog.lbl_opt_depth_status
    )


def on_opt_depth_uninstall(dialog: Any) -> None:
    from src.imaging.creative_effects import uninstall_depth_model

    if uninstall_depth_model():
        QMessageBox.information(dialog, "Uninstalled", "AI Depth Map model removed from AppData.")
    dialog._refresh_ai_downloads_tab()


def build_ocr_addon_card(dialog: Any, parent: QWidget) -> QWidget:
    """Create the uniform Text Recognition (OCR) card with collapsible custom paths."""
    tok = _resolve_dialog_tokens(dialog)
    card, v_ocr, lbl_status, lbl_desc, rapid_dl_row = _create_addon_card(
        parent,
        tok,
        "Text Recognition (OCR)",
        "Checking...",
        "Reads printed text inside photos, signs, and receipts so you can search and copy it.",
    )
    dialog.lbl_ocr_desc = lbl_desc
    dialog.lbl_opt_ocr_status = lbl_status
    dialog.lbl_opt_rapid_status = lbl_status

    ocr_engine_row = QHBoxLayout()
    ocr_engine_row.setSpacing(8)
    lbl_eng = QLabel("Engine:", card)
    lbl_eng.setStyleSheet(f"color: {tok.text_primary}; background: transparent; border: none;")
    ocr_engine_row.addWidget(lbl_eng)
    dialog.cmb_opt_ocr_backend = QComboBox(card)
    dialog.cmb_opt_ocr_backend.addItem("Auto (Recommended)", "auto")
    dialog.cmb_opt_ocr_backend.addItem("Windows Native OCR (WinRT)", "windows_media_ocr")
    dialog.cmb_opt_ocr_backend.addItem("RapidOCR", "rapidocr")
    dialog.cmb_opt_ocr_backend.addItem("Tesseract OCR", "pytesseract")
    dialog.cmb_opt_ocr_backend.setToolTip(
        "Chooses which offline engine reads text inside photos; 'Auto' uses RapidOCR first if installed, then Windows Native OCR, then Tesseract."
    )
    dialog.cmb_opt_ocr_backend.currentIndexChanged.connect(dialog._on_opt_ocr_backend_changed)
    ocr_engine_row.addWidget(dialog.cmb_opt_ocr_backend, 1)
    dialog.btn_opt_rescan_ocr = QPushButton("Re-scan All OCR...", card)
    dialog.btn_opt_rescan_ocr.setToolTip(
        "Re-reads text across all OCR-enabled folders using the currently selected engine."
    )
    dialog.btn_opt_rescan_ocr.clicked.connect(dialog._on_opt_rescan_ocr)
    ocr_engine_row.addWidget(dialog.btn_opt_rescan_ocr)
    # Insert engine row above the action buttons row
    v_ocr.insertLayout(2, ocr_engine_row)

    dialog.btn_opt_rapid_download = QPushButton("Download (~15 MB)", card)
    dialog.btn_opt_rapid_download.setToolTip(
        "Downloads the lightweight offline RapidOCR text-recognition models (~15 MB)."
    )
    dialog.btn_opt_rapid_uninstall = QPushButton("Uninstall", card)
    dialog.btn_opt_rapid_uninstall.setToolTip(
        "Removes the RapidOCR model files from your PC."
    )
    dialog.btn_opt_rapid_download.clicked.connect(dialog._on_opt_rapid_download)
    dialog.btn_opt_rapid_uninstall.clicked.connect(dialog._on_opt_rapid_uninstall)
    rapid_dl_row.addWidget(dialog.btn_opt_rapid_download)
    rapid_dl_row.addWidget(dialog.btn_opt_rapid_uninstall)

    dialog.btn_opt_ocr_custom_paths = QPushButton("Custom paths ▸", card)
    dialog.btn_opt_ocr_custom_paths.setCheckable(True)
    dialog.btn_opt_ocr_custom_paths.setChecked(False)
    dialog.btn_opt_ocr_custom_paths.setFlat(True)
    dialog.btn_opt_ocr_custom_paths.setStyleSheet(
        f"QPushButton {{ color: {tok.accent}; font-size: 8.5pt; padding: 2px 6px; border: none; background: transparent; text-align: left; }}"
        f"QPushButton:hover {{ text-decoration: underline; }}"
    )
    rapid_dl_row.addWidget(dialog.btn_opt_ocr_custom_paths)
    rapid_dl_row.addStretch(1)

    custom_panel = QWidget(card)
    custom_panel.setObjectName(custom_panel.objectName() or 'OptionsDialog_custom_panel')
    custom_panel.setStyleSheet("QWidget#" + custom_panel.objectName() + " { " + ("background: transparent; border: none;") + " }")
    v_custom = QVBoxLayout(custom_panel)
    v_custom.setContentsMargins(0, 4, 0, 0)
    v_custom.setSpacing(6)

    rapid_row = QHBoxLayout()
    rapid_lbl = QLabel("RapidOCR Folder:", custom_panel)
    rapid_lbl.setMinimumWidth(105)
    rapid_lbl.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    rapid_row.addWidget(rapid_lbl)
    dialog.txt_opt_rapid_dir = ElidedPathField(custom_panel)
    dialog.txt_opt_rapid_dir.apply_theme(tok)
    dialog.txt_opt_rapid_dir.setText("Default (AppData)")
    dialog.btn_opt_browse_rapid = QPushButton("Browse...", custom_panel)
    dialog.btn_opt_browse_rapid.setToolTip(
        "Point Photo Gallery to an existing folder of RapidOCR model files instead of downloading them again."
    )
    dialog.btn_opt_reset_rapid = QPushButton("Reset", custom_panel)
    dialog.btn_opt_reset_rapid.setToolTip("Switches back to the default RapidOCR folder inside AppData.")
    dialog.btn_opt_browse_rapid.clicked.connect(dialog._on_opt_browse_rapidocr)
    dialog.btn_opt_reset_rapid.clicked.connect(dialog._on_opt_reset_rapidocr)
    rapid_row.addWidget(dialog.txt_opt_rapid_dir, 1)
    rapid_row.addWidget(dialog.btn_opt_browse_rapid)
    rapid_row.addWidget(dialog.btn_opt_reset_rapid)
    v_custom.addLayout(rapid_row)

    tess_row = QHBoxLayout()
    tess_lbl = QLabel("Tesseract (.exe):", custom_panel)
    tess_lbl.setMinimumWidth(105)
    tess_lbl.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    tess_row.addWidget(tess_lbl)
    dialog.txt_opt_tesseract_path = ElidedPathField(custom_panel)
    dialog.txt_opt_tesseract_path.apply_theme(tok)
    dialog.txt_opt_tesseract_path.setText("Not detected")
    dialog.btn_opt_browse_tess = QPushButton("Browse...", custom_panel)
    dialog.btn_opt_browse_tess.setToolTip("Manually locate tesseract.exe on your PC if installed in a custom folder.")
    dialog.btn_opt_detect_tess = QPushButton("Auto-Detect", custom_panel)
    dialog.btn_opt_detect_tess.setToolTip("Scans your PATH and Program Files folders to find tesseract.exe automatically.")
    dialog.btn_opt_browse_tess.clicked.connect(dialog._on_opt_browse_tesseract)
    dialog.btn_opt_detect_tess.clicked.connect(dialog._on_opt_detect_tesseract)
    tess_row.addWidget(dialog.txt_opt_tesseract_path, 1)
    tess_row.addWidget(dialog.btn_opt_browse_tess)
    tess_row.addWidget(dialog.btn_opt_detect_tess)
    v_custom.addLayout(tess_row)

    custom_panel.setVisible(False)
    dialog.ocr_custom_paths_panel = custom_panel

    def _toggle_custom_paths(checked: bool) -> None:
        custom_panel.setVisible(bool(checked))
        dialog.btn_opt_ocr_custom_paths.setText(
            "Custom paths ▾" if checked else "Custom paths ▸"
        )

    dialog.btn_opt_ocr_custom_paths.toggled.connect(_toggle_custom_paths)
    v_ocr.addWidget(custom_panel)
    return card


def on_opt_semantic_enabled_toggled(dialog: Any, checked: bool) -> None:
    """Persist Visual Search & Subjects enable/disable state and coordinate background indexing."""
    from src.core.semantic_engine import set_semantic_enabled

    set_semantic_enabled(bool(checked))
    owner = dialog.parent().window() if dialog.parent() is not None else None
    if owner is not None:
        if not checked:
            owner._deferred_semantic_start = False
            owner._pending_semantic_after_face = False
            flag = getattr(owner, "_semantic_cancel", None)
            if flag is not None:
                try:
                    flag.set()
                except Exception:
                    pass
            owner._active_semantic_worker = None
            owner._semantic_status_text = "Semantic AI: Idle"
            if hasattr(owner, "_update_worker_monitor"):
                try:
                    owner._update_worker_monitor()
                except Exception:
                    pass
            if hasattr(owner, "_refresh_subjects_nav_counts"):
                try:
                    owner._refresh_subjects_nav_counts()
                except Exception:
                    pass
        else:
            if hasattr(owner, "_refresh_subjects_nav_counts"):
                try:
                    owner._refresh_subjects_nav_counts()
                except Exception:
                    pass
            if hasattr(owner, "_update_worker_monitor"):
                try:
                    owner._update_worker_monitor()
                except Exception:
                    pass
            if hasattr(owner, "_start_semantic_worker"):
                try:
                    owner._start_semantic_worker(force=False)
                except Exception:
                    pass
    if hasattr(dialog, "_refresh_ai_downloads_tab"):
        dialog._refresh_ai_downloads_tab()


def build_semantic_addon_card(dialog: Any, parent: QWidget) -> QWidget:
    """Create the uniform Visual Search & Subjects card inside Add-ons."""
    from PySide6.QtWidgets import QCheckBox
    from src.core.semantic_engine import is_semantic_enabled

    tok = _resolve_dialog_tokens(dialog)
    card, v_sem, lbl_status, lbl_desc, sem_btn_row = _create_addon_card(
        parent,
        tok,
        "Visual Search & Subjects",
        "Checking...",
        "Lets you search photos in plain English (like 'dog on beach') and powers the Subjects section using cached thumbnails.",
    )
    dialog.lbl_sem_desc = lbl_desc
    dialog.lbl_opt_semantic_status = lbl_status

    dialog.chk_opt_semantic_enabled = QCheckBox(
        "Use Visual Search & Subjects when installed", card
    )
    dialog.chk_opt_semantic_enabled.setChecked(is_semantic_enabled())
    dialog.chk_opt_semantic_enabled.setToolTip(
        "Runs offline visual indexing and natural-language search when installed; uncheck to pause without deleting your index or models."
    )
    dialog.chk_opt_semantic_enabled.toggled.connect(
        lambda checked: on_opt_semantic_enabled_toggled(dialog, checked)
    )
    v_sem.insertWidget(2, dialog.chk_opt_semantic_enabled)

    dialog.btn_opt_semantic_download = QPushButton("Download (~162 MB)", card)
    dialog.btn_opt_semantic_download.setToolTip(
        "Downloads the offline MobileCLIP2-S2 model for plain-English search and the Subjects sidebar (~162 MB)."
    )
    dialog.btn_opt_semantic_uninstall = QPushButton("Uninstall", card)
    dialog.btn_opt_semantic_uninstall.setToolTip(
        "Removes the semantic AI search model from your PC."
    )
    dialog.btn_opt_semantic_download.clicked.connect(dialog._on_opt_semantic_download)
    dialog.btn_opt_semantic_uninstall.clicked.connect(dialog._on_opt_semantic_uninstall)
    sem_btn_row.addWidget(dialog.btn_opt_semantic_download)
    sem_btn_row.addWidget(dialog.btn_opt_semantic_uninstall)
    sem_btn_row.addStretch(1)
    return card


def build_addons_tab(dialog: Any) -> QWidget:
    """Build the unified scrollable Add-ons tab with consistent 3-row cards in canonical order."""
    from PySide6.QtWidgets import QFrame, QScrollArea

    tok = _resolve_dialog_tokens(dialog)
    tab_ai_scroll = QScrollArea()
    tab_ai_scroll.setFrameShape(QFrame.NoFrame)
    tab_ai_scroll.setWidgetResizable(True)
    tab_ai_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

    tab_ai = QWidget()
    tab_ai.setObjectName("addonsScrollContent")
    tab_ai.setStyleSheet("#addonsScrollContent { background: transparent; border: none; }")
    v_ai = QVBoxLayout(tab_ai)
    v_ai.setContentsMargins(14, 12, 14, 12)
    v_ai.setSpacing(10)

    dialog.lbl_ai_intro = QLabel(
        "Manage optional offline AI, text recognition (OCR), and metadata add-ons from one place. Everything runs locally on your PC and can be uninstalled anytime.",
        tab_ai,
    )
    dialog.lbl_ai_intro.setWordWrap(True)
    dialog.lbl_ai_intro.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    v_ai.addWidget(dialog.lbl_ai_intro)

    addon_cards = [
        build_face_addon_card(dialog, tab_ai),
        build_semantic_addon_card(dialog, tab_ai),
        build_lama_addon_card(dialog, tab_ai),
        build_depth_addon_card(dialog, tab_ai),
        build_ocr_addon_card(dialog, tab_ai),
        build_exiftool_addon_card(dialog, tab_ai),
    ]
    dialog._addon_cards = addon_cards
    for card in addon_cards:
        v_ai.addWidget(card)
    v_ai.addStretch(1)

    dialog._opt_lama_dl_thread = None
    dialog._opt_depth_dl_thread = None
    dialog._opt_rapid_dl_thread = None
    dialog._opt_semantic_dl_thread = None
    dialog._opt_exiftool_dl_thread = None
    dialog._refresh_ai_downloads_tab()

    tab_ai_scroll.setWidget(tab_ai)
    return tab_ai_scroll


def build_database_tab(dialog: Any) -> QWidget:
    """Build the polished Options → Database tab."""
    import datetime
    from PySide6.QtWidgets import QFrame
    from src.utils.paths import get_custom_db_dir

    tok = _resolve_dialog_tokens(dialog)
    tab_database = QWidget()
    v_db = QVBoxLayout(tab_database)
    v_db.setContentsMargins(14, 14, 14, 14)
    v_db.setSpacing(10)

    # Card 0: Catalog & Cache Statistics
    stats_group = QGroupBox("Catalog && Cache Statistics", tab_database)
    stats_layout = QVBoxLayout(stats_group)
    stats_layout.setContentsMargins(12, 10, 12, 10)
    stats_layout.setSpacing(4)
    dialog.lbl_db_stats = QLabel(stats_group)
    dialog.lbl_db_stats.setWordWrap(True)
    dialog.lbl_db_stats.setStyleSheet(f"color: {tok.text_primary}; font-size: 8.5pt;")
    stats_layout.addWidget(dialog.lbl_db_stats)
    v_db.addWidget(stats_group)

    # Card 1: Maintenance (clean 2x2 grid + subtle integrity status line)
    maint_frame = QGroupBox("Maintenance", tab_database)
    maint_layout = QVBoxLayout(maint_frame)
    maint_layout.setContentsMargins(12, 10, 12, 10)
    maint_layout.setSpacing(8)

    lbl_maint_desc = QLabel(
        "Keep your gallery fast, regenerate preview thumbnails, check for database issues, or refresh offline place names.",
        maint_frame,
    )
    lbl_maint_desc.setWordWrap(True)
    lbl_maint_desc.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    maint_layout.addWidget(lbl_maint_desc)

    maint_grid = QGridLayout()
    maint_grid.setContentsMargins(0, 0, 0, 0)
    maint_grid.setHorizontalSpacing(8)
    maint_grid.setVerticalSpacing(6)
    maint_grid.setColumnStretch(0, 1)
    maint_grid.setColumnStretch(1, 1)

    dialog.btn_compact_db = QPushButton("Optimize Databases", maint_frame)
    dialog.btn_compact_db.setMinimumHeight(30)
    dialog.btn_compact_db.setToolTip(
        "Shrinks database files and speeds up browsing and searches after big imports or deletions (runs SQLite VACUUM and ANALYZE on catalog.db and thumbnails.db)."
    )
    dialog.btn_compact_db.clicked.connect(dialog._on_compact_clicked)
    maint_grid.addWidget(dialog.btn_compact_db, 0, 0)

    dialog.btn_rebuild_thumbs = QPushButton("Rebuild Thumbnails", maint_frame)
    dialog.btn_rebuild_thumbs.setMinimumHeight(30)
    dialog.btn_rebuild_thumbs.setToolTip(
        "Regenerate all preview thumbnails to fix broken, blurry, or outdated thumbnails (rebuilds thumbnails.db)."
    )
    dialog.btn_rebuild_thumbs.clicked.connect(dialog._on_rebuild_thumbs_clicked)
    maint_grid.addWidget(dialog.btn_rebuild_thumbs, 0, 1)

    dialog.btn_check_integrity = QPushButton("Check Integrity", maint_frame)
    dialog.btn_check_integrity.setMinimumHeight(30)
    dialog.btn_check_integrity.setToolTip(
        "Checks that your photo catalog and thumbnail cache are healthy and free of file corruption, useful after a crash or power cut."
    )
    dialog.btn_check_integrity.clicked.connect(dialog._on_check_integrity_clicked)
    maint_grid.addWidget(dialog.btn_check_integrity, 1, 0)

    dialog.btn_refresh_places = QPushButton("Refresh Place Names (Offline)", maint_frame)
    dialog.btn_refresh_places.setMinimumHeight(30)
    dialog.btn_refresh_places.setToolTip(
        "Re-matches place names for already-indexed geotagged photos using the built-in offline gazetteer (towns, villages, landmarks, and parks)."
    )
    dialog.btn_refresh_places.clicked.connect(dialog._on_refresh_places_clicked)
    maint_grid.addWidget(dialog.btn_refresh_places, 1, 1)
    maint_layout.addLayout(maint_grid)

    last_chk_ts = int(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("db/last_thumb_quick_check_ts", 0) or 0)
    if last_chk_ts > 0:
        chk_dt = datetime.datetime.fromtimestamp(last_chk_ts).strftime("%Y-%m-%d %H:%M")
        init_chk_txt = f"Last integrity check: {chk_dt}"
    else:
        init_chk_txt = "Last integrity check: Never"
    dialog.lbl_integrity_badge = QLabel(init_chk_txt, maint_frame)
    dialog.lbl_integrity_badge.setStyleSheet(f"font-size: 8.5pt; color: {tok.text_secondary};")
    maint_layout.addWidget(dialog.lbl_integrity_badge)

    dialog.lbl_maint_status = QLabel("", maint_frame)
    dialog.lbl_maint_status.setWordWrap(True)
    dialog.lbl_maint_status.setStyleSheet(f"color: {tok.accent}; font-weight: 600;")
    dialog.lbl_maint_status.setVisible(False)
    maint_layout.addWidget(dialog.lbl_maint_status)
    v_db.addWidget(maint_frame)

    # Card 2: Catalog Backups (manual Back Up Now... + automatic scheduled backups)
    dialog.scheduled_backup_group = ScheduledBackupGroupBox(
        engine=dialog.engine,
        is_dark=dialog._is_dark,
        parent=tab_database,
        theme_name=getattr(dialog, "_theme_name", None),
    )
    dialog.btn_backup_catalog = dialog.scheduled_backup_group.btn_backup_now
    dialog.btn_backup_catalog.clicked.connect(dialog._on_backup_clicked)
    v_db.addWidget(dialog.scheduled_backup_group)

    # Card 3: Storage Location & Reset
    storage_frame = QGroupBox("Storage Location && Reset", tab_database)
    storage_v = QVBoxLayout(storage_frame)
    storage_v.setContentsMargins(12, 10, 12, 10)
    storage_v.setSpacing(8)

    loc_row = QHBoxLayout()
    loc_row.setSpacing(6)
    dialog.txt_db_location = ElidedPathField(storage_frame)
    dialog.txt_db_location.apply_theme(tok)
    loc_row.addWidget(dialog.txt_db_location, 1)

    dialog.btn_open_db_dir = QPushButton("Open", storage_frame)
    dialog.btn_open_db_dir.setToolTip(
        "Opens the database folder in File Explorer so you can inspect or manually back up the files."
    )
    dialog.btn_open_db_dir.clicked.connect(lambda: dialog._on_open_db_dir_link(""))
    loc_row.addWidget(dialog.btn_open_db_dir)

    dialog.btn_move_db_dir = QPushButton("Move Location...", storage_frame)
    dialog.btn_move_db_dir.setToolTip(
        "Moves your catalog and thumbnail cache to another drive or folder—useful if your C: drive is running low on space (restarts the app after copying)."
    )
    dialog.btn_move_db_dir.clicked.connect(lambda: dialog._on_relocate_db_clicked(use_default=False))
    loc_row.addWidget(dialog.btn_move_db_dir)

    dialog.btn_reset_db_dir = QPushButton("Default", storage_frame)
    dialog.btn_reset_db_dir.setToolTip(
        "Moves your catalog and thumbnail cache back to the default folder on this PC (restarts the app after copying)."
    )
    dialog.btn_reset_db_dir.setVisible(get_custom_db_dir() is not None)
    dialog.btn_reset_db_dir.clicked.connect(lambda: dialog._on_relocate_db_clicked(use_default=True))
    loc_row.addWidget(dialog.btn_reset_db_dir)
    storage_v.addLayout(loc_row)

    sep_danger = QFrame(storage_frame)
    sep_danger.setFrameShape(QFrame.HLine)
    sep_danger.setFrameShadow(QFrame.Sunken)
    storage_v.addWidget(sep_danger)

    danger_row = QHBoxLayout()
    danger_row.setSpacing(10)
    dialog.lbl_reset_hint = QLabel(
        "Clears catalog & cached thumbnails only — your photos and Original Images backups are never deleted.",
        storage_frame,
    )
    dialog.lbl_reset_hint.setWordWrap(True)
    dialog.lbl_reset_hint.setStyleSheet(f"font-size: 8.5pt; color: {tok.text_secondary};")
    danger_row.addWidget(dialog.lbl_reset_hint, 1)

    dialog.btn_fresh_start = QPushButton("Fresh Start...", storage_frame)
    dialog.btn_fresh_start.setStyleSheet(
        f"QPushButton {{ color: {tok.danger}; border: 1px solid {tok.danger}; background: {tok.bg_card}; "
        f"border-radius: {tok.radius_sm}px; padding: 5px 12px; font-weight: 600; }}"
        f"QPushButton:hover {{ background: {tok.danger_hover}; color: {tok.text_on_accent}; border-color: {tok.danger_hover}; }}"
    )
    dialog.btn_fresh_start.setToolTip(
        "Resets the gallery to an empty catalog so you can re-index from scratch; your actual photo files and Original Images backups are never deleted."
    )
    dialog.btn_fresh_start.clicked.connect(dialog._on_fresh_start_clicked)
    danger_row.addWidget(dialog.btn_fresh_start)
    storage_v.addLayout(danger_row)

    v_db.addWidget(storage_frame)
    dialog._refresh_db_stats()
    v_db.addStretch(1)
    return tab_database
