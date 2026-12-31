"""
PhotoGallery64 — Modern 64-Bit Python / PySide6 Clone of Windows Live Photo Gallery.
Application entrypoint initializing High-DPI Qt rendering, DualDatabaseEngine
(db/catalog.db + db/thumbnails.db), and PhotoGalleryMainWindow.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from src.utils.scan_logger import (
    flush_startup_timings_log,
    install_global_crash_logger,
    record_startup_timing,
)

record_startup_timing("main_entered")

# Keep Qt OpenGL off discrete NVIDIA OpenGL drivers (avoids Optimus/Overlay popup)
# while giving QtWebEngine hardware-accelerated Direct3D 11 (ANGLE) compositing like WebView2.
os.environ.setdefault("QT_OPENGL", "software")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "loglevel;quiet")
os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg*=false")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--use-angle=d3d11 --enable-gpu-rasterization --log-level=3",
)

from PySide6.QtCore import QEvent, QLoggingCategory, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from src.db.connection import DualDatabaseEngine
from src.ui.main_window import PhotoGalleryMainWindow
from src.ui.theme_tokens import install_universal_tooltip_filter
from src.utils.paths import (
    get_custom_db_dir,
    get_default_db_dir,
    get_resource_path,
    is_volume_offline,
    migrate_legacy_appdata_if_needed,
    set_custom_db_dir,
)

record_startup_timing("imports_done")


def _register_gallery_map_scheme_fast() -> None:
    """Registers `gallerythumb://` without importing QtWebEngineWidgets/urllib at startup."""
    if os.environ.get("GALLERY_NO_WEBENGINE") == "1" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    try:
        from PySide6.QtWebEngineCore import QWebEngineUrlScheme

        scheme = QWebEngineUrlScheme(b"gallerythumb")
        scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
        scheme.setFlags(
            QWebEngineUrlScheme.Flag.SecureScheme
            | QWebEngineUrlScheme.Flag.LocalAccessAllowed
            | QWebEngineUrlScheme.Flag.CorsEnabled
            | QWebEngineUrlScheme.Flag.FetchApiAllowed
        )
        QWebEngineUrlScheme.registerScheme(scheme)
    except Exception:
        pass


def create_app(argv: list[str] | None = None, *, defer_startup_hooks: bool = False) -> QApplication:
    existing = QApplication.instance()
    if existing is not None and isinstance(existing, QApplication):
        return existing
    QLoggingCategory.setFilterRules(
        "qt.gui.imageio.jpeg.warning=false\n"
        "qt.gui.imageio.warning=false\n"
        "qt.imageformats.tiff=false\n"
        "qt.imageformats.*.warning=false\n"
    )
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    _register_gallery_map_scheme_fast()
    if not defer_startup_hooks:
        from src.imaging.image_loader import register_nextgen_codecs

        register_nextgen_codecs()
    app = QApplication(argv if argv is not None else sys.argv)
    from src.version import APP_MUTEX_NAME, APP_NAME, APP_VERSION

    app.setApplicationName("Essentials Photo Gallery")
    app.setOrganizationName("EssentialsPhotoGallery")
    app.setApplicationVersion(APP_VERSION)
    if "PYTEST_CURRENT_TEST" not in os.environ:
        try:
            from src.ui.app_state_helper import migrate_legacy_qsettings_if_needed

            migrate_legacy_qsettings_if_needed()
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            import ctypes
            app._instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX_NAME)
        except Exception:
            pass
    ico_path = get_resource_path("resources/icons/essentials_photo_gallery.ico")
    if not ico_path.exists():
        ico_path = get_resource_path("resources/icons/photogallery_live.ico")
    if ico_path.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(ico_path)))
    from src.ui.theme_tokens import get_theme_tokens, sync_app_tooltip_chrome

    init_theme = "wlpg_aero"
    if "PYTEST_CURRENT_TEST" not in os.environ:
        try:
            from src.ui.app_state_helper import get_app_settings

            saved_t = get_app_settings().value("theme", type=str)
            if saved_t:
                init_theme = str(saved_t)
        except Exception:
            pass
    tok = get_theme_tokens(init_theme)
    app._active_theme_name = tok.name
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(tok.bg_elevated))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(tok.text_primary))
    app.setPalette(palette)
    # Apply popup/tooltip chrome stylesheet before widgets are constructed so
    # MainWindow.apply_theme() skips a costly full-tree QApplication.setStyleSheet().
    sync_app_tooltip_chrome(app, tok)
    if not defer_startup_hooks:
        install_universal_tooltip_filter(app)
    return app


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Essentials Photo Gallery — Windows Live Photo Gallery 64-Bit Clone"
    )
    parser.add_argument(
        "file_path",
        nargs="?",
        type=Path,
        default=None,
        help="Optional initial image or video file path (e.g. from Explorer 'Open with...')",
    )
    parser.add_argument(
        "--db-dir",
        type=Path,
        default=None,
        help="Directory for catalog.db and thumbnails.db (defaults to %%LOCALAPPDATA%%/EssentialsPhotoGallery/db or local db/)",
    )
    parser.add_argument(
        "--scan-folder",
        type=Path,
        default=None,
        help="Optional initial folder path to scan on startup",
    )
    parser.add_argument(
        "--theme",
        choices=["wlpg_aero", "modern", "dark", "dark_modern"],
        default=None,
        help="Initial visual stylesheet theme",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    migrate_legacy_appdata_if_needed()
    install_global_crash_logger()

    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    app = create_app(argv, defer_startup_hooks=True)
    record_startup_timing("qapp_created")
    from src.ui.single_instance import SingleInstanceServer, try_handoff_to_running_instance

    if try_handoff_to_running_instance(args.file_path):
        return 0
    if args.db_dir is not None:
        db_dir = args.db_dir
    else:
        custom_dir = get_custom_db_dir()
        while custom_dir is not None and (is_volume_offline(custom_dir) or not custom_dir.exists()):
            from PySide6.QtWidgets import QFileDialog, QMessageBox

            box = QMessageBox()
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Database Drive Unavailable")
            box.setText(f"Your custom database location is currently unavailable:\n{custom_dir}")
            box.setInformativeText(
                "Please reconnect the drive containing your catalog & thumbnail cache, choose another folder, "
                "or temporarily switch back to the default AppData location.\n\n"
                "(Essentials Photo Gallery will not overwrite or create an empty database on a missing drive.)"
            )
            btn_retry = box.addButton("Retry", QMessageBox.AcceptRole)
            btn_choose = box.addButton("Choose Folder...", QMessageBox.ActionRole)
            btn_default = box.addButton("Use Default Location", QMessageBox.ResetRole)
            btn_exit = box.addButton("Exit", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_retry:
                continue
            elif clicked is btn_choose:
                picked = QFileDialog.getExistingDirectory(None, "Select Database & Cache Folder")
                if picked:
                    set_custom_db_dir(Path(picked))
                    custom_dir = Path(picked)
                    continue
            elif clicked is btn_default:
                set_custom_db_dir(None)
                custom_dir = None
                break
            elif clicked is btn_exit:
                return 0
        db_dir = get_default_db_dir()
    db_dir.mkdir(parents=True, exist_ok=True)

    engine = DualDatabaseEngine(
        catalog_path=db_dir / "catalog.db",
        thumbnails_path=db_dir / "thumbnails.db",
    )
    record_startup_timing("db_engine_ready")

    window = PhotoGalleryMainWindow(
        engine=engine,
        start_xmp_daemon=True,
        defer_initial_load=(args.file_path is None),
    )
    single_server = SingleInstanceServer(app)
    single_server.external_request_received.connect(window.handle_external_instance_request)
    if single_server.start():
        app.aboutToQuit.connect(single_server.close)
        window._single_instance_server = single_server
    if args.theme:
        window.apply_theme(args.theme)
    window.show()
    app.processEvents()
    record_startup_timing("window_shown")
    if args.file_path is not None:
        flush_startup_timings_log(
            theme=getattr(window, "current_theme", ""),
            icon_pack=getattr(window, "current_icon_theme", ""),
            catalog_db_path=engine.catalog_path,
        )
    from src.imaging.image_loader import register_nextgen_codecs

    register_nextgen_codecs()
    install_universal_tooltip_filter(app)

    # If a file was passed via Explorer 'Open with...' or CLI positional argument
    if args.file_path is not None and args.file_path.exists():
        if args.file_path.is_file():
            window.open_file_on_startup(args.file_path)
        elif args.file_path.is_dir():
            window.scan_folder(args.file_path, include_subfolders=True)
    elif args.scan_folder is not None and args.scan_folder.exists():
        window.scan_folder(args.scan_folder, include_subfolders=True)

    from src.utils.freeze_watchdog import install_freeze_watchdog

    install_freeze_watchdog(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
