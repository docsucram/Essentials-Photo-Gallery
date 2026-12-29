"""
Non-destructive Recycle Bin deletion helpers shared across MainWindow,
DuplicateFinderView, and CompareMediaView (v0.41.0).

Guarantees:
- Never silently falls back to permanent `Path.unlink()` when `send2trash` is
  unavailable or raises an exception.
- Tracks explicit `(path, error)` failures for user-facing reporting.
- Also moves matching `.xmp`, `.dop`, `.pp3`, `.arp`, and `.gcd` sidecars
  and `Original Images` vault backups to the Recycle Bin when a primary photo is trashed.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Sequence

from src.core.originals_vault import delete_original_backup
from src.utils.sidecars import find_sidecar_companions

logger = logging.getLogger(__name__)


def load_send2trash() -> Callable[[str], Any] | None:
    """Lazily imports `send2trash.send2trash`, returning None if unavailable."""
    try:
        from send2trash import send2trash

        return send2trash
    except ImportError:
        return None


def trash_file_safe(
    path: Path | str,
    *,
    send2trash_fn: Callable[[str], Any] | None = None,
    retry_fn: Callable[[Callable[[], Any]], Any] | None = None,
) -> tuple[bool, str | None]:
    """
    Moves a single file to the OS Recycle Bin without ever calling `unlink()`.

    Returns `(ok, error_message)`:
    - `(True, None)` if the file was already missing on disk or successfully trashed.
    - `(False, reason)` if `send2trash` is unavailable or raised an exception.
    """
    p = Path(path)
    if not p.exists():
        return True, None
    trash_cb = send2trash_fn if send2trash_fn is not None else load_send2trash()
    if trash_cb is None:
        return False, "Recycle Bin helper (send2trash) is unavailable."
    try:
        if retry_fn is not None:
            retry_fn(lambda target=p: trash_cb(str(target)))
        else:
            trash_cb(str(p))
        return True, None
    except Exception as exc:
        logger.warning("send2trash failed for %s: %s", p, exc)
        return False, str(exc) or type(exc).__name__


def trash_sidecars_and_backup(
    fpath: Path | str,
    *,
    original_backup_path: str | None = None,
    db_dir: str | Path | None = None,
    send2trash_fn: Callable[[str], Any] | None = None,
) -> list[tuple[Path, str]]:
    """
    Best-effort moves an item's `Original Images` vault backup and matching
    external developer sidecars (`.xmp`, `.dop`, `.pp3`, `.arp`, `.gcd`) to
    the Recycle Bin. Never falls back to `unlink()`. Returns any `(path, error)` failures.
    """
    p = Path(fpath)
    failures: list[tuple[Path, str]] = []
    if original_backup_path or p.parent.exists():
        try:
            delete_original_backup(
                original_backup_path,
                media_path=str(p),
                db_dir=db_dir,
                use_trash=True,
            )
        except Exception as exc:
            logger.warning("Failed to trash original backup for %s: %s", p, exc)

    trash_cb = send2trash_fn if send2trash_fn is not None else load_send2trash()
    for sidecar_path, _kind in find_sidecar_companions(p):
        ok, err = trash_file_safe(sidecar_path, send2trash_fn=trash_cb)
        if not ok and err is not None:
            failures.append((sidecar_path, err))
    return failures


def format_trash_failure_summary(
    failures: Sequence[tuple[str | Path, str]],
    *,
    max_samples: int = 3,
) -> str:
    """Formats a concise user-facing summary of Recycle Bin deletion failures."""
    count = len(failures)
    if count <= 0:
        return ""
    noun = "file" if count == 1 else "files"
    lines = [
        f"{count} {noun} could not be moved to the Recycle Bin and were left untouched in your library:"
    ]
    for path, err in failures[:max_samples]:
        name = Path(path).name or str(path)
        lines.append(f"• {name}: {err}")
    if count > max_samples:
        lines.append(f"• …and {count - max_samples} more.")
    return "\n".join(lines)


def _resolve_parent_theme_name(parent: Any) -> str | None:
    if parent is None:
        return None
    for attr in ("_current_theme", "current_theme", "_theme_name"):
        val = getattr(parent, attr, None)
        if isinstance(val, str) and val:
            return val
    return None


def show_trash_failures_warning(
    parent: Any,
    failures: Sequence[tuple[str | Path, str]],
    *,
    title: str = "Could Not Move to Recycle Bin",
) -> None:
    """
    Displays a theme-aware warning dialog summarizing Recycle Bin failures.
    Safe when called with no active QApplication (logs a warning instead).
    """
    if not failures:
        return
    summary = format_trash_failure_summary(failures)
    logger.warning("%s: %s", title, summary.replace("\n", " | "))
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        if QApplication.instance() is None:
            return
        from src.ui.theme_tokens import dialog_base_qss, get_theme_tokens
        from src.ui.win32_frame import apply_windows_dark_titlebar

        theme_name = _resolve_parent_theme_name(parent)
        tok = get_theme_tokens(theme_name)
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(summary)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setStyleSheet(dialog_base_qss(is_dark=tok.is_dark, theme_name=tok.name))
        apply_windows_dark_titlebar(box, tok.is_dark)
        box.exec()
    except Exception as exc:
        logger.debug("Could not display trash failure dialog: %s", exc)
