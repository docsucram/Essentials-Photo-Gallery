"""Shared helpers for opening privacy-safe GitHub bug reports and the local logs folder."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, QUrl, qVersion
from PySide6.QtGui import QDesktopServices

from src.utils.paths import get_app_data_dir, is_frozen
from src.version import APP_VERSION, build_bug_report_url


def get_logs_dir() -> Path:
    """Return the per-user application logs directory, creating it if missing."""
    logs_dir = get_app_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def get_installed_addons_flags() -> dict[str, bool]:
    """Check installed optional add-ons purely on disk without importing heavy AI modules or cv2."""
    app_data = get_app_data_dir()
    models_dir = app_data / "models"

    def _has_any_file(directory: Path, patterns: tuple[str, ...]) -> bool:
        try:
            return directory.is_dir() and any(
                p.is_file() for pat in patterns for p in directory.glob(pat)
            )
        except OSError:
            return False

    lama = (models_dir / "lama_fp32.onnx").is_file()
    depth = _has_any_file(models_dir, ("*depth*anything*.onnx", "depth_anything*.onnx"))
    ocr = _has_any_file(models_dir / "ocr", ("*det*.onnx",)) and _has_any_file(
        models_dir / "ocr", ("*rec*.onnx",)
    )
    semantic = _has_any_file(models_dir / "semantic", ("*.onnx",)) or any(
        _has_any_file(d, ("*.onnx",))
        for d in (models_dir / "mobileclip2_s2", models_dir / "mobileclip_s1")
    )
    exiftool = (app_data / "tools" / "exiftool" / "exiftool.exe").is_file()
    return {
        "ExifTool": exiftool,
        "LaMa Inpainting": lama,
        "Depth Model": depth,
        "RapidOCR": ocr,
        "Semantic Search": semantic,
    }


def _resolve_theme_names(parent: Any = None) -> tuple[str, str]:
    theme = str(getattr(parent, "current_theme", "") or "").strip()
    icon_theme = str(getattr(parent, "current_icon_theme", "") or "").strip()
    if not theme or not icon_theme:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        if not theme:
            theme = str(settings.value("theme", "wlpg_aero") or "wlpg_aero").strip()
        if not icon_theme:
            icon_theme = str(settings.value("icon_theme", "wlpg_aero") or "wlpg_aero").strip()
    return (theme, icon_theme)


def build_current_bug_report_url(parent: Any = None) -> str:
    """Build a pre-filled anonymous GitHub bug report URL for the running app session."""
    theme, icon_theme = _resolve_theme_names(parent)
    return build_bug_report_url(
        app_version=APP_VERSION,
        qt_version=str(qVersion() or ""),
        theme=theme,
        icon_theme=icon_theme,
        frozen=is_frozen(),
        addons=get_installed_addons_flags(),
    )


def open_bug_report(parent: Any = None) -> bool:
    """Open a pre-filled anonymous GitHub bug report in the default browser."""
    url = build_current_bug_report_url(parent)
    return bool(QDesktopServices.openUrl(QUrl(url)))


def open_logs_folder() -> bool:
    """Ensure the local logs folder exists and open it in the system file manager."""
    logs_dir = get_logs_dir()
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir))))
