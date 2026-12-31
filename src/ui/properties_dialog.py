"""
Two-tab Properties dialog (`General` + searchable read-only `All Metadata`).

Styled via `ThemeTokens` across all 4 themes (`wlpg_aero`, `modern`, `dark`,
`dark_modern`). Loads ExifTool or pure-Python metadata asynchronously so the
dialog opens instantaneously.
"""
from __future__ import annotations

import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.exiftool_service import ExifToolService, get_exiftool_service
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens
from src.utils.media_metadata import format_camera_display_name


def _format_file_size(size_bytes: float) -> str:
    val = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(val) < 1024.0 or unit == "TB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{int(size_bytes)} B"

_GROUP_DISPLAY_ORDER = (
    "Camera / MakerNotes",
    "MakerNotes",
    "EXIF",
    "XMP",
    "IPTC",
    "QuickTime",
    "Composite",
    "File",
)

_SHUTTER_PRIORITY_TAGS = ("ShutterCount", "ShutterCount2", "ImageCount", "ExposureCount")


def _normalize_group_name(group: str) -> str:
    if group == "MakerNotes":
        return "Camera / MakerNotes"
    return group


def _ordered_groups(grouped: dict[str, list[tuple[str, str]]]) -> list[tuple[str, list[tuple[str, str]]]]:
    normalized: dict[str, list[tuple[str, str]]] = {}
    for grp, items in grouped.items():
        gname = _normalize_group_name(grp)
        bucket = normalized.setdefault(gname, [])
        bucket.extend(items)

    # Surface ShutterCount cleanly near the top of its group when present
    for gname, items in normalized.items():
        items.sort(
            key=lambda kv: (
                0 if kv[0] in _SHUTTER_PRIORITY_TAGS else 1,
                _SHUTTER_PRIORITY_TAGS.index(kv[0]) if kv[0] in _SHUTTER_PRIORITY_TAGS else 0,
                kv[0].lower(),
            )
        )

    order_map = {name: idx for idx, name in enumerate(_GROUP_DISPLAY_ORDER)}
    return sorted(
        normalized.items(),
        key=lambda item: (order_map.get(item[0], len(_GROUP_DISPLAY_ORDER)), item[0].lower()),
    )


def _read_python_fallback_metadata(filepath: Path, detail: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """Pure-Python EXIF/XMP/file fallback when ExifTool is not installed."""
    grouped: dict[str, list[tuple[str, str]]] = {}
    file_rows: list[tuple[str, str]] = [
        ("FileName", str(detail.get("filename") or filepath.name)),
        ("Directory", str(detail.get("folder_path") or filepath.parent)),
    ]
    try:
        st = os.stat(filepath, follow_symlinks=False)
        file_rows.append(("FileSize", _format_file_size(float(st.st_size))))
        file_rows.append(("FileModifyDate", datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    except OSError:
        if detail.get("size") is not None:
            file_rows.append(("FileSize", _format_file_size(float(detail["size"]))))
    if detail.get("width") and detail.get("height"):
        file_rows.append(("ImageSize", f"{detail['width']} x {detail['height']}"))
    grouped["File"] = file_rows

    exif_rows: list[tuple[str, str]] = []
    for label, key in (
        ("Make", "camera_make"),
        ("Model", "camera_model"),
        ("LensModel", "lens_model"),
        ("ExposureTime", "exposure_time"),
        ("FNumber", "f_number"),
        ("FocalLength", "focal_length"),
        ("FocalLengthIn35mmFormat", "focal_length_35mm"),
        ("ISO", "iso"),
    ):
        val = detail.get(key)
        if val not in (None, ""):
            exif_rows.append((label, str(val)))

    # Best-effort Pillow EXIF read for additional tags
    if not bool(detail.get("is_video")) and filepath.is_file():
        from src.utils.paths import is_cloud_only_file

        if not is_cloud_only_file(filepath):
            try:
                from PIL import ExifTags, Image

                seen = {k for k, _ in exif_rows}
                with Image.open(filepath) as img:
                    exif = img.getexif()
                    if exif:
                        for tag_id, val in exif.items():
                            name = str(ExifTags.TAGS.get(tag_id, tag_id))
                            if name in seen or isinstance(val, bytes):
                                continue
                            txt = str(val).strip()
                            if txt:
                                exif_rows.append((name, txt))
                                seen.add(name)
            except Exception:
                pass

    if exif_rows:
        grouped["EXIF"] = exif_rows

    xmp_rows: list[tuple[str, str]] = []
    if detail.get("rating"):
        xmp_rows.append(("Rating", str(detail["rating"])))
    if detail.get("caption"):
        xmp_rows.append(("Description", str(detail["caption"])))
    if detail.get("author"):
        xmp_rows.append(("Creator", str(detail["author"])))
    tags = detail.get("tags") or []
    if tags:
        tag_names = ", ".join(str(t.get("name") or "") for t in tags if t.get("name"))
        if tag_names:
            xmp_rows.append(("Subject", tag_names))
    if xmp_rows:
        grouped["XMP"] = xmp_rows

    return grouped


class _MetadataLoadWorker(QThread):
    loaded = Signal(dict, bool)  # grouped_metadata, used_exiftool

    def __init__(self, filepath: Path, detail: dict[str, Any], parent: QDialog | None = None) -> None:
        super().__init__(parent)
        self.filepath = Path(filepath)
        self.detail = dict(detail)

    def run(self) -> None:
        data: dict[str, list[tuple[str, str]]] = {}
        used_exiftool = False
        try:
            if ExifToolService.is_available():
                et_data = get_exiftool_service().read_all_metadata(self.filepath)
                if et_data:
                    data = et_data
                    used_exiftool = True
            if not data:
                data = _read_python_fallback_metadata(self.filepath, self.detail)
        except Exception:
            try:
                data = _read_python_fallback_metadata(self.filepath, self.detail)
            except Exception:
                data = {}
        finally:
            try:
                self.loaded.emit(data, used_exiftool)
            except RuntimeError:
                pass


class PropertiesDialog(QDialog):
    """Two-tab Properties dialog with General summary and searchable All Metadata."""

    open_addons_requested = Signal()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(self, bool(self._theme_tokens.is_dark))

    def __init__(
        self,
        filepath: Path | str,
        detail: dict[str, Any],
        *,
        theme_name: str = "wlpg_aero",
        on_open_addons: Callable[[], None] | None = None,
        parent: QWidget | None = None,
        defer_async_load: bool = False,
    ) -> None:
        super().__init__(parent)
        self.filepath = Path(filepath)
        self.detail = dict(detail)
        self._theme_tokens: ThemeTokens = get_theme_tokens(theme_name)
        self._on_open_addons = on_open_addons
        self._metadata_loaded = False
        self._raw_grouped: dict[str, list[tuple[str, str]]] = {}
        self._load_worker: _MetadataLoadWorker | None = None

        fname = str(detail.get("filename") or self.filepath.name)
        self.setWindowTitle(f"{fname} Properties")
        self.resize(560, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        self.tab_widget = QTabWidget(self)
        root.addWidget(self.tab_widget, 1)

        self._build_general_tab()
        self._build_all_metadata_tab()

        # Footer buttons
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)

        self.btn_copy_all = QPushButton("Copy All", self)
        self.btn_copy_all.clicked.connect(self._copy_all_metadata)
        self.btn_copy_all.setVisible(False)
        btn_row.addWidget(self.btn_copy_all)

        if sys.platform == "win32":
            self.btn_win_props = QPushButton("Windows Properties...", self)
            self.btn_win_props.clicked.connect(self._open_native_windows_properties)
            btn_row.addWidget(self.btn_win_props)

        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        self._apply_theme()

        if not defer_async_load:
            self.start_metadata_load()

    def _build_general_tab(self) -> None:
        scroll = QScrollArea(self)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        page = QWidget(scroll)
        form = QFormLayout(page)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(6)
        form.setLabelAlignment(Qt.AlignLeft)

        d = self.detail
        fname = str(d.get("filename") or self.filepath.name)
        folder = str(d.get("folder_path") or self.filepath.parent)
        size_val = d.get("size")
        size_txt = _format_file_size(float(size_val)) if size_val is not None else "-"
        w, h = d.get("width"), d.get("height")
        dim_txt = f"{w} × {h}" if (w and h) else "-"

        dt_ts = d.get("date_taken") or d.get("mtime")
        if dt_ts is not None and dt_ts != 0:
            from src.utils.runtime_helpers import safe_fromtimestamp
            _dt = safe_fromtimestamp(int(dt_ts))
            dt_txt = _dt.strftime("%Y-%m-%d %H:%M:%S") if _dt is not None else "-"
        else:
            dt_txt = "-"

        cam_txt = format_camera_display_name(
            str(d.get("camera_make") or ""),
            str(d.get("camera_model") or ""),
        )

        rows: list[tuple[str, str]] = [
            ("Filename:", fname),
            ("Folder:", folder),
            ("Size:", size_txt),
            ("Dimensions:", dim_txt),
            ("Date taken:", dt_txt),
        ]
        if cam_txt:
            rows.append(("Camera:", cam_txt))
        lens_txt = str(d.get("lens_model") or "").strip()
        if lens_txt:
            rows.append(("Lens:", lens_txt))
        film_txt = str(d.get("film_mode") or "").strip()
        if film_txt:
            rows.append(("Film / Profile:", film_txt))
        shutter_cnt = d.get("shutter_count")
        if shutter_cnt is not None:
            rows.append(("Shutter Count:", f"{int(shutter_cnt):,}"))
        if d.get("exposure_time"):
            rows.append(("Exposure:", str(d["exposure_time"])))
        if d.get("f_number"):
            rows.append(("Aperture:", f"f/{float(d['f_number']):.1f}"))
        if d.get("focal_length"):
            fl_txt = f"{float(d['focal_length']):g} mm"
            if d.get("focal_length_35mm"):
                fl_txt += f" ({float(d['focal_length_35mm']):g} mm eq.)"
            rows.append(("Focal length:", fl_txt))
        if d.get("iso"):
            rows.append(("ISO:", str(d["iso"])))
        if d.get("rating"):
            rows.append(("Rating:", f"{int(d['rating'])} / 5"))

        for label_txt, val_txt in rows:
            lbl_k = QLabel(label_txt, page)
            lbl_k.setObjectName("PropKeyLabel")
            lbl_v = QLabel(val_txt, page)
            lbl_v.setObjectName("PropValLabel")
            lbl_v.setWordWrap(True)
            lbl_v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(lbl_k, lbl_v)

        scroll.setWidget(page)
        self.tab_general = scroll
        self.tab_widget.addTab(scroll, "General")

    def _build_all_metadata_tab(self) -> None:
        tab = QWidget(self)
        vbox = QVBoxLayout(tab)
        vbox.setContentsMargins(10, 10, 10, 10)
        vbox.setSpacing(8)

        self.banner_exiftool = QFrame(tab)
        self.banner_exiftool.setObjectName("ExifToolBanner")
        b_hbox = QHBoxLayout(self.banner_exiftool)
        b_hbox.setContentsMargins(10, 6, 10, 6)
        b_hbox.setSpacing(8)
        self.lbl_exiftool_banner = QLabel(
            "Showing basic metadata. Install ExifTool in <b>Options → Add-ons</b> for full MakerNotes, Lens, and Video tags.",
            self.banner_exiftool,
        )
        self.lbl_exiftool_banner.setWordWrap(True)
        self.btn_open_addons = QPushButton("Open Add-ons...", self.banner_exiftool)
        self.btn_open_addons.clicked.connect(self._on_open_addons_clicked)
        b_hbox.addWidget(self.lbl_exiftool_banner, 1)
        b_hbox.addWidget(self.btn_open_addons)
        self.banner_exiftool.setVisible(False)
        vbox.addWidget(self.banner_exiftool)

        self.txt_filter = QLineEdit(tab)
        self.txt_filter.setPlaceholderText("Filter tags or values...")
        self.txt_filter.setClearButtonEnabled(True)
        self.txt_filter.textChanged.connect(self.filter_metadata)
        vbox.addWidget(self.txt_filter)

        self.lbl_loading = QLabel("Loading metadata...", tab)
        self.lbl_loading.setAlignment(Qt.AlignCenter)
        vbox.addWidget(self.lbl_loading)

        self.tree_metadata = QTreeWidget(tab)
        self.tree_metadata.setColumnCount(2)
        self.tree_metadata.setHeaderLabels(["Tag", "Value"])
        self.tree_metadata.setAlternatingRowColors(True)
        self.tree_metadata.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree_metadata.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree_metadata.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree_metadata.customContextMenuRequested.connect(self._show_tree_context_menu)
        self.tree_metadata.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree_metadata.header().setSectionResizeMode(1, QHeaderView.Stretch)
        vbox.addWidget(self.tree_metadata, 1)

        self.tab_all_metadata = tab
        self.tab_widget.addTab(tab, "All Metadata")

    def _on_tab_changed(self, idx: int) -> None:
        is_meta = self.tab_widget.widget(idx) is self.tab_all_metadata
        self.btn_copy_all.setVisible(is_meta)
        if is_meta and not self._metadata_loaded and self._load_worker is None:
            self.start_metadata_load()

    def start_metadata_load(self) -> None:
        if self._load_worker is not None:
            return
        self.lbl_loading.setVisible(True)
        worker = _MetadataLoadWorker(self.filepath, self.detail, self)
        self._load_worker = worker
        worker.loaded.connect(self._on_metadata_loaded)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_metadata_loaded(self, grouped: dict[str, list[tuple[str, str]]], used_exiftool: bool) -> None:
        self._load_worker = None
        self._metadata_loaded = True
        self.lbl_loading.setVisible(False)
        self.set_metadata(grouped, exiftool_available=used_exiftool)

    def set_metadata(
        self,
        grouped: dict[str, list[tuple[str, str]]],
        *,
        exiftool_available: bool = True,
    ) -> None:
        """Populate the `All Metadata` tree (also usable directly in tests)."""
        self._raw_grouped = dict(grouped)
        self._metadata_loaded = True
        self.lbl_loading.setVisible(False)
        self.banner_exiftool.setVisible(not exiftool_available)

        self.tree_metadata.clear()
        for grp_name, items in _ordered_groups(grouped):
            grp_item = QTreeWidgetItem([grp_name, ""])
            font = grp_item.font(0)
            font.setBold(True)
            grp_item.setFont(0, font)
            for tag, val in items:
                child = QTreeWidgetItem([str(tag), str(val)])
                grp_item.addChild(child)
            self.tree_metadata.addTopLevelItem(grp_item)
            grp_item.setExpanded(True)

        q = self.txt_filter.text().strip()
        if q:
            self.filter_metadata(q)

    def filter_metadata(self, query: str) -> None:
        """Filter groups and tag rows live by tag name or value."""
        needle = query.strip().lower()
        for i in range(self.tree_metadata.topLevelItemCount()):
            grp_item = self.tree_metadata.topLevelItem(i)
            grp_matches = needle in grp_item.text(0).lower() if needle else True
            any_child_visible = False
            for j in range(grp_item.childCount()):
                child = grp_item.child(j)
                if not needle or grp_matches:
                    show = True
                else:
                    show = (
                        needle in child.text(0).lower()
                        or needle in child.text(1).lower()
                    )
                child.setHidden(not show)
                if show:
                    any_child_visible = True
            grp_item.setHidden(not any_child_visible)
            if any_child_visible and needle:
                grp_item.setExpanded(True)

    def _show_tree_context_menu(self, pos: Any) -> None:
        item = self.tree_metadata.itemAt(pos)
        if item is None or item.childCount() > 0:
            return
        menu = QMenu(self)
        act_val = QAction("Copy Value", menu)
        act_kv = QAction("Copy Tag = Value", menu)
        act_val.triggered.connect(lambda: QApplication.clipboard().setText(item.text(1)))
        act_kv.triggered.connect(lambda: QApplication.clipboard().setText(f"{item.text(0)} = {item.text(1)}"))
        menu.addAction(act_val)
        menu.addAction(act_kv)
        menu.exec(self.tree_metadata.viewport().mapToGlobal(pos))

    def _copy_all_metadata(self) -> None:
        lines: list[str] = []
        for i in range(self.tree_metadata.topLevelItemCount()):
            grp = self.tree_metadata.topLevelItem(i)
            if grp.isHidden():
                continue
            lines.append(f"[{grp.text(0)}]")
            for j in range(grp.childCount()):
                ch = grp.child(j)
                if not ch.isHidden():
                    lines.append(f"{ch.text(0)} = {ch.text(1)}")
            lines.append("")
        QApplication.clipboard().setText("\n".join(lines).strip())

    def _on_open_addons_clicked(self) -> None:
        self.open_addons_requested.emit()
        if callable(self._on_open_addons):
            self._on_open_addons()

    def _open_native_windows_properties(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            norm = os.path.normpath(str(self.filepath.resolve()))
            hwnd = int(self.winId()) if hasattr(self, "winId") else 0
            shell32 = ctypes.windll.shell32
            SHOP_FILEPATH = 0x00000002
            res = shell32.SHObjectProperties(hwnd, SHOP_FILEPATH, norm, "Details")
            if not res and hwnd:
                shell32.SHObjectProperties(0, SHOP_FILEPATH, norm, "Details")
        except Exception:
            pass

    def _apply_theme(self) -> None:
        t = self._theme_tokens
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {t.bg_surface};
                color: {t.text_primary};
            }}
            QTabWidget::pane {{
                border: 1px solid {t.border_subtle};
                background-color: {t.bg_elevated};
                border-radius: {t.radius_sm}px;
            }}
            QTabBar::tab {{
                background-color: {t.bg_card};
                color: {t.text_secondary};
                border: 1px solid {t.border_subtle};
                padding: 5px 14px;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background-color: {t.bg_elevated};
                color: {t.text_primary};
                font-weight: 600;
            }}
            QLabel#PropKeyLabel {{
                color: {t.text_secondary};
                font-size: 9pt;
            }}
            QLabel#PropValLabel {{
                color: {t.text_primary};
                font-size: 9pt;
            }}
            QLineEdit {{
                background-color: {t.bg_input};
                color: {t.text_primary};
                border: 1px solid {t.border_subtle};
                border-radius: {t.radius_sm}px;
                padding: 4px 8px;
            }}
            QTreeWidget {{
                background-color: {t.bg_elevated};
                alternate-background-color: {t.bg_card};
                color: {t.text_primary};
                border: 1px solid {t.border_subtle};
            }}
            QHeaderView::section {{
                background-color: {t.bg_card};
                color: {t.text_secondary};
                border: 1px solid {t.border_subtle};
                padding: 4px 6px;
            }}
            QFrame#ExifToolBanner {{
                background-color: {t.banner_info_bg or t.bg_card};
                border: 1px solid {t.banner_info_border or t.border_subtle};
                border-radius: {t.radius_sm}px;
            }}
            QPushButton {{
                background-color: {t.bg_card};
                color: {t.text_primary};
                border: 1px solid {t.border_subtle};
                border-radius: {t.radius_sm}px;
                padding: 5px 12px;
            }}
            QPushButton:hover {{
                background-color: {t.bg_hover};
                border-color: {t.accent};
            }}
            """
        )

    def closeEvent(self, event: Any) -> None:
        if self._load_worker is not None and self._load_worker.isRunning():
            self._load_worker.wait(500)
        super().closeEvent(event)
