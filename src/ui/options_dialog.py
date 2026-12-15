"""
Options and Settings Dialog for PhotoGallery64.
Provides configuration tabs for General, Face Recognition, Import, Originals, Edit, and Database.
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
        self._settings = QSettings("PhotoGallery64", "PhotoGallery64")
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
                    self.done.emit(None, str(ex))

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


class ScheduledBackupGroupBox(QGroupBox):
    """
    Options → Database group box for Scheduled Automatic Catalog Backups (v0.22.0).
    Default OFF; supports frequency (Daily / Weekly / Monthly), rotation count
    (keep last N snapshots), and a custom backup folder with Reset to default.
    """

    def __init__(
        self,
        engine: Any | None = None,
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Automatic Catalog Backups", parent)
        from pathlib import Path
        from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QLineEdit, QSpinBox
        from src.core.scheduled_backup import load_scheduled_backup_config, resolve_backup_dir
        from src.utils.paths import get_default_db_dir

        self._engine = engine
        self._is_dark = bool(is_dark)
        self._settings = QSettings("PhotoGallery64", "PhotoGallery64")
        self._default_catalog_path = (
            Path(engine.catalog_path)
            if engine is not None and getattr(engine, "catalog_path", None)
            else get_default_db_dir() / "catalog.db"
        )
        cfg = load_scheduled_backup_config(self._settings)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        self.chk_enabled = QCheckBox("Enable scheduled automatic backups of catalog.db", self)
        self.chk_enabled.setChecked(cfg.enabled)
        self.chk_enabled.setToolTip(
            "Automatically saves rotated online snapshots of your catalog database (tags, ratings, albums, and people) in the background."
        )
        lay.addWidget(self.chk_enabled)

        row_sched = QHBoxLayout()
        row_sched.setSpacing(8)
        lbl_freq = QLabel("Schedule:", self)
        self.cmb_frequency = QComboBox(self)
        self.cmb_frequency.addItem("Daily", "daily")
        self.cmb_frequency.addItem("Weekly", "weekly")
        self.cmb_frequency.addItem("Monthly", "monthly")
        f_idx = self.cmb_frequency.findData(cfg.frequency)
        if f_idx >= 0:
            self.cmb_frequency.setCurrentIndex(f_idx)
        row_sched.addWidget(lbl_freq)
        row_sched.addWidget(self.cmb_frequency, 1)

        lbl_keep = QLabel("Keep last:", self)
        self.spin_keep = QSpinBox(self)
        self.spin_keep.setRange(1, 20)
        self.spin_keep.setValue(cfg.keep_count)
        self.spin_keep.setSuffix(" backups")
        self.spin_keep.setToolTip("Older automatic snapshots beyond this count are pruned automatically.")
        row_sched.addWidget(lbl_keep)
        row_sched.addWidget(self.spin_keep)
        lay.addLayout(row_sched)

        row_dir = QHBoxLayout()
        row_dir.setSpacing(6)
        lbl_dir = QLabel("Backup folder:", self)
        self.txt_backup_dir = QLineEdit(self)
        self.txt_backup_dir.setReadOnly(True)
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
        row_dir.addWidget(lbl_dir)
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
        self.txt_backup_dir.setToolTip(str(eff))
        self.txt_backup_dir.setCursorPosition(0)

    def _update_controls_enabled(self, enabled: bool) -> None:
        for w in (self.cmb_frequency, self.spin_keep, self.txt_backup_dir, self.btn_browse_dir, self.btn_reset_dir):
            w.setEnabled(bool(enabled))

    def _on_browse_dir(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Automatic Backup Folder", self.txt_backup_dir.text()
        )
        if folder:
            self._custom_dir = folder
            self._sync_dir_text()

    def _on_reset_dir(self) -> None:
        self._custom_dir = ""
        self._sync_dir_text()

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        muted = "#94A3B8" if self._is_dark else "#55687D"
        self.lbl_last_backup.setStyleSheet(f"font-size: 8.5pt; color: {muted};")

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
    Main PhotoGallery64 Options / Preferences Dialog.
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
                self.failed.emit(str(exc))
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


def build_face_addon_card(dialog: QWidget, parent: QWidget) -> QGroupBox:
    """Create the unified Face Recognition (InsightFace) card inside Add-ons."""
    is_dark = bool(getattr(dialog, "_is_dark", False))
    grp_face = QGroupBox("Face Recognition (InsightFace buffalo_l)", parent)
    v_face = QVBoxLayout(grp_face)
    v_face.setContentsMargins(12, 8, 12, 8)
    v_face.setSpacing(6)

    dialog.lbl_face_addon_desc = QLabel(
        "Detects faces and groups people automatically offline on your PC (InsightFace ONNX, ~281 MB).",
        grp_face,
    )
    dialog.lbl_face_addon_desc.setWordWrap(True)
    dialog.lbl_face_addon_desc.setStyleSheet(
        f"color: {'#94A3B8' if is_dark else '#55687D'}; font-size: 8.5pt;"
    )
    v_face.addWidget(dialog.lbl_face_addon_desc)

    dialog.lbl_opt_face_status = QLabel("Checking Face Recognition add-on...", grp_face)
    dialog.lbl_opt_face_status.setWordWrap(True)
    dialog.lbl_opt_face_status.setStyleSheet("font-weight: 600;")
    v_face.addWidget(dialog.lbl_opt_face_status)

    face_btn_row = QHBoxLayout()
    dialog.btn_opt_face_download = QPushButton("Download Face Models (~281 MB)", grp_face)
    dialog.btn_opt_face_download.setToolTip(
        "Downloads InsightFace buffalo_l face detection and recognition models for offline people tagging (~281 MB)."
    )
    dialog.btn_opt_face_uninstall = QPushButton("Uninstall", grp_face)
    dialog.btn_opt_face_uninstall.setToolTip(
        "Removes cached InsightFace models from your PC (confirmed people tags are kept)."
    )
    dialog.btn_opt_face_download.clicked.connect(lambda: on_opt_face_download(dialog))
    dialog.btn_opt_face_uninstall.clicked.connect(lambda: on_opt_face_uninstall(dialog))
    face_btn_row.addWidget(dialog.btn_opt_face_download)
    face_btn_row.addWidget(dialog.btn_opt_face_uninstall)
    face_btn_row.addStretch(1)
    v_face.addLayout(face_btn_row)

    dialog._opt_face_dl_thread = None
    dialog._face_addon_installed = False
    return grp_face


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
    is_dark = bool(getattr(dialog, "_is_dark", False))
    green_col = "#4ADE80" if is_dark else "#1B6E2D"
    muted_col = "#94A3B8" if is_dark else "#55687D"

    if "face_err" in res:
        dialog._face_addon_installed = False
        dialog.lbl_opt_face_status.setText(f"Face Recognition status unavailable: {res['face_err']}")
        dialog.lbl_opt_face_status.setStyleSheet(f"color: {muted_col}; font-size: 8.5pt;")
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
        dialog.lbl_opt_face_status.setText(
            f"InsightFace ({m_name}) Add-on: Installed ({p_name})"
        )
        dialog.lbl_opt_face_status.setStyleSheet(f"color: {green_col}; font-size: 8.5pt; font-weight: 600;")
        dialog.btn_opt_face_download.setText("Reinstall / Repair")
        dialog.btn_opt_face_uninstall.setVisible(True)
        dialog.btn_opt_face_uninstall.setEnabled(True)
    else:
        dialog.lbl_opt_face_status.setText(
            "InsightFace (buffalo_l) Add-on: Not installed (~281 MB optional download)"
        )
        dialog.lbl_opt_face_status.setStyleSheet(f"color: {muted_col}; font-size: 8.5pt;")
        dialog.btn_opt_face_download.setText("Download Face Models (~281 MB)")
        dialog.btn_opt_face_uninstall.setVisible(False)
        dialog.btn_opt_face_uninstall.setEnabled(False)
    dialog.btn_opt_face_download.setEnabled(bool(face_st.get("insightface_installed", True)))

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if hasattr(dialog, "btn_opt_exiftool_scan"):
        dialog.btn_opt_exiftool_scan.setVisible(installed)
        dialog.btn_opt_exiftool_scan.setEnabled(installed)
        from src.ui.exiftool_enrichment_helper import (
            get_library_exiftool_backfill_status,
            is_library_exiftool_backfill_running,
        )

        running = installed and owner is not None and is_library_exiftool_backfill_running(owner)
        dialog.btn_opt_exiftool_scan.setText(
            "Stop scan" if running else "Scan existing library (RAWs, DSLR && videos)"
        )
        prog_txt = get_library_exiftool_backfill_status(owner) if running else ""
        dialog.lbl_opt_exiftool_scan_progress.setText(prog_txt)
        dialog.lbl_opt_exiftool_scan_progress.setVisible(bool(prog_txt))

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


def build_exiftool_addon_card(dialog: QWidget, parent: QWidget) -> QGroupBox:
    """Create the unified ExifTool (Extended Metadata & MakerNotes) card inside Add-ons."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(getattr(dialog, "_theme_name", None) or ("dark" if getattr(dialog, "_is_dark", False) else "wlpg_aero"))
    grp_et = QGroupBox("ExifTool (Extended Metadata && MakerNotes)", parent)
    v_et = QVBoxLayout(grp_et)
    v_et.setContentsMargins(12, 8, 12, 8)
    v_et.setSpacing(6)

    dialog.lbl_exiftool_addon_desc = QLabel(
        "Optional local metadata engine for camera MakerNotes, LensID, Fujifilm/Canon/Nikon/Sony film profiles, ShutterCount, and full tag inspection (~8 MB).",
        grp_et,
    )
    dialog.lbl_exiftool_addon_desc.setWordWrap(True)
    dialog.lbl_exiftool_addon_desc.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    v_et.addWidget(dialog.lbl_exiftool_addon_desc)

    dialog.lbl_opt_exiftool_status = QLabel("Checking ExifTool add-on...", grp_et)
    dialog.lbl_opt_exiftool_status.setWordWrap(True)
    dialog.lbl_opt_exiftool_status.setStyleSheet("font-weight: 600;")
    v_et.addWidget(dialog.lbl_opt_exiftool_status)

    et_btn_row = QHBoxLayout()
    dialog.btn_opt_exiftool_download = QPushButton("Download && Install", grp_et)
    dialog.btn_opt_exiftool_download.setToolTip(
        "Downloads the official Windows 64-bit ExifTool v13.x add-on into AppData."
    )
    dialog.btn_opt_exiftool_locate = QPushButton("Locate exiftool.exe...", grp_et)
    dialog.btn_opt_exiftool_locate.setToolTip(
        "Select an existing exiftool.exe on your PC."
    )
    dialog.btn_opt_exiftool_remove = QPushButton("Remove", grp_et)
    dialog.btn_opt_exiftool_remove.setToolTip(
        "Removes the app-managed ExifTool add-on from AppData."
    )
    dialog.btn_opt_exiftool_download.clicked.connect(lambda: on_opt_exiftool_download(dialog))
    dialog.btn_opt_exiftool_locate.clicked.connect(lambda: on_opt_exiftool_locate(dialog))
    dialog.btn_opt_exiftool_remove.clicked.connect(lambda: on_opt_exiftool_remove(dialog))
    et_btn_row.addWidget(dialog.btn_opt_exiftool_download)
    et_btn_row.addWidget(dialog.btn_opt_exiftool_locate)
    et_btn_row.addWidget(dialog.btn_opt_exiftool_remove)
    dialog.btn_opt_exiftool_scan = QPushButton("Scan existing library (RAWs, DSLR && videos)", grp_et)
    dialog.btn_opt_exiftool_scan.setToolTip(
        "Scans un-enriched camera RAWs, DSLR/mirrorless photos, and videos in the background for Lens, Film Profile, Shutter Count, and GPS/Timezone."
    )
    dialog.btn_opt_exiftool_scan.setVisible(False)
    dialog.btn_opt_exiftool_scan.clicked.connect(lambda: on_opt_exiftool_scan(dialog))
    et_btn_row.addWidget(dialog.btn_opt_exiftool_scan)
    et_btn_row.addStretch(1)
    v_et.addLayout(et_btn_row)

    dialog.lbl_opt_exiftool_scan_progress = QLabel("", grp_et)
    dialog.lbl_opt_exiftool_scan_progress.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
    dialog.lbl_opt_exiftool_scan_progress.setVisible(False)
    v_et.addWidget(dialog.lbl_opt_exiftool_scan_progress)

    dialog._opt_exiftool_dl_thread = None
    dialog._exiftool_source = None
    return grp_et


def probe_exiftool_addon_status(res: dict[str, Any]) -> None:
    """Populate `res['exiftool_st']` / `res['exiftool_err']` off the GUI thread."""
    try:
        from src.core.exiftool_service import (
            get_exiftool_service,
            get_exiftool_source,
            resolve_exiftool_path,
        )

        path = resolve_exiftool_path()
        source = get_exiftool_source()
        version = get_exiftool_service().get_version() if path is not None else None
        res["exiftool_st"] = {
            "available": path is not None,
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
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(getattr(dialog, "_theme_name", None) or ("dark" if getattr(dialog, "_is_dark", False) else "wlpg_aero"))

    if "exiftool_err" in res:
        dialog._exiftool_source = None
        dialog.lbl_opt_exiftool_status.setText(f"ExifTool status unavailable: {res['exiftool_err']}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)
        return

    st = res.get("exiftool_st")
    if not isinstance(st, dict):
        return

    avail = bool(st.get("available"))
    source = st.get("source")
    ver = str(st.get("version") or "").strip()
    ver_tag = f"v{ver}" if ver else "v13.x"
    dialog._exiftool_source = source

    if avail and source == "addon":
        dialog.lbl_opt_exiftool_status.setText(f"Installed ({ver_tag} — App Add-on)")
        dialog.lbl_opt_exiftool_status.setStyleSheet(f"color: {tok.success}; font-size: 8.5pt; font-weight: 600;")
        dialog.btn_opt_exiftool_download.setText("Reinstall / Repair")
        dialog.btn_opt_exiftool_remove.setText("Remove")
        dialog.btn_opt_exiftool_remove.setVisible(True)
        dialog.btn_opt_exiftool_remove.setEnabled(True)
    elif avail and source == "custom":
        dialog.lbl_opt_exiftool_status.setText(f"Custom path ({ver_tag}) — {st.get('path', '')}")
        dialog.lbl_opt_exiftool_status.setStyleSheet(f"color: {tok.success}; font-size: 8.5pt; font-weight: 600;")
        dialog.btn_opt_exiftool_download.setText("Download && Install")
        dialog.btn_opt_exiftool_remove.setText("Clear Custom")
        dialog.btn_opt_exiftool_remove.setVisible(True)
        dialog.btn_opt_exiftool_remove.setEnabled(True)
    elif avail and source == "path":
        dialog.lbl_opt_exiftool_status.setText(f"Detected on system PATH ({ver_tag})")
        dialog.lbl_opt_exiftool_status.setStyleSheet(f"color: {tok.success}; font-size: 8.5pt; font-weight: 600;")
        dialog.btn_opt_exiftool_download.setText("Download && Install")
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)
    else:
        dialog.lbl_opt_exiftool_status.setText("Not installed (Optional)")
        dialog.lbl_opt_exiftool_status.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
        dialog.btn_opt_exiftool_download.setText("Download && Install")
        dialog.btn_opt_exiftool_remove.setVisible(False)
        dialog.btn_opt_exiftool_remove.setEnabled(False)

    owner = dialog.parent().window() if dialog.parent() is not None else None
    if hasattr(dialog, "btn_opt_exiftool_scan"):
        dialog.btn_opt_exiftool_scan.setVisible(avail)
        dialog.btn_opt_exiftool_scan.setEnabled(avail)
        from src.ui.exiftool_enrichment_helper import (
            get_library_exiftool_backfill_status,
            is_library_exiftool_backfill_running,
        )

        running = avail and owner is not None and is_library_exiftool_backfill_running(owner)
        dialog.btn_opt_exiftool_scan.setText(
            "Stop scan" if running else "Scan existing library (RAWs, DSLR && videos)"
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
                self.failed.emit(str(exc))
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
            self.signals.failed.emit(str(exc))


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
        str(QSettings("PhotoGallery64", "PhotoGallery64").value(ORIGINALS_STORAGE_MODE_KEY, "") or "")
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

    settings = QSettings("PhotoGallery64", "PhotoGallery64")
    custom_db = settings.value("db/custom_dir", None)
    settings.clear()
    if custom_db:
        settings.setValue("db/custom_dir", custom_db)
    settings.sync()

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


def build_wizard_addons_page(
    wizard: QWidget,
    stack: QWidget,
    *,
    find_people_enabled: bool,
    face_installed: bool,
    semantic_installed: bool,
    lama_installed: bool,
) -> QWidget:
    """Build Step 3 (`3. Add-ons`) of FirstRunSetupWizard covering Face, Semantic Search, and LaMa."""
    from PySide6.QtWidgets import QCheckBox

    page3 = QWidget(stack)
    p3 = QVBoxLayout(page3)
    p3.setContentsMargins(4, 8, 4, 8)
    p3.setSpacing(8)

    lbl_p3 = QLabel("Optional Offline AI Add-ons (100% Local on This PC):", page3)
    lbl_p3.setObjectName("WizardSectionLabel")
    p3.addWidget(lbl_p3)

    # 1. Face Recognition
    wizard.chk_find_people = QCheckBox(
        "Find and group people in my photos (Face Recognition)", page3
    )
    wizard.chk_find_people.setChecked(bool(find_people_enabled))
    p3.addWidget(wizard.chk_find_people)

    wizard.chk_download_face_models = QCheckBox(
        "Download Face Recognition models now (~281 MB) in the background", page3
    )
    wizard.chk_download_face_models.setStyleSheet("padding-left: 20px;")
    wizard.chk_download_face_models.setChecked(bool(find_people_enabled) and not face_installed)
    wizard.chk_download_face_models.setVisible(not face_installed)
    wizard.chk_download_face_models.setEnabled(wizard.chk_find_people.isChecked())
    wizard.chk_find_people.toggled.connect(wizard.chk_download_face_models.setEnabled)
    p3.addWidget(wizard.chk_download_face_models)

    if face_installed:
        lbl_face_ok = QLabel("✓ Face recognition models are already installed on this PC.", page3)
        lbl_face_ok.setStyleSheet("color: #16A34A; font-size: 9pt; padding-left: 20px;")
        p3.addWidget(lbl_face_ok)

    # 2. Semantic Search & Subjects
    wizard.chk_download_semantic_models = QCheckBox(
        "Download Semantic Search & Subjects (~162 MB) for plain-English search", page3
    )
    wizard.chk_download_semantic_models.setChecked(False)
    wizard.chk_download_semantic_models.setVisible(not semantic_installed)
    p3.addWidget(wizard.chk_download_semantic_models)
    if semantic_installed:
        lbl_sem_ok = QLabel("✓ Semantic Search & Subjects models are already installed.", page3)
        lbl_sem_ok.setStyleSheet("color: #16A34A; font-size: 9pt;")
        p3.addWidget(lbl_sem_ok)

    # 3. AI Object Eraser & Expand (LaMa)
    wizard.chk_download_lama_model = QCheckBox(
        "Download AI Object Eraser & Expand (~208 MB) for cleaner inpainting", page3
    )
    wizard.chk_download_lama_model.setChecked(False)
    wizard.chk_download_lama_model.setVisible(not lama_installed)
    p3.addWidget(wizard.chk_download_lama_model)
    if lama_installed:
        lbl_lama_ok = QLabel("✓ AI Object Eraser (LaMa) model is already installed.", page3)
        lbl_lama_ok.setStyleSheet("color: #16A34A; font-size: 9pt;")
        p3.addWidget(lbl_lama_ok)

    lbl_addons_note = QLabel(
        "All models run offline and stay optional. You can also manage these add-ons and OCR engines anytime in Options -> Add-ons.",
        page3,
    )
    lbl_addons_note.setObjectName("WizardSub")
    lbl_addons_note.setWordWrap(True)
    p3.addWidget(lbl_addons_note)
    p3.addStretch(1)
    return page3
