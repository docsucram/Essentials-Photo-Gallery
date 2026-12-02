"""
Scheduled Automatic Catalog Backups for Essentials Photo Gallery (v0.22.0).

Optional, default-OFF automatic online SQLite snapshot rotation for `catalog.db`
with configurable frequency (daily / weekly / monthly), retention count (keep last N),
and custom destination folder (defaults to `<catalog_dir>/Backups`).

Zero QtWidgets imports so it remains strictly in the core layer.
"""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AUTO_BACKUP_ENABLED_KEY = "auto_backup_enabled"
AUTO_BACKUP_FREQ_KEY = "auto_backup_frequency"
AUTO_BACKUP_KEEP_KEY = "auto_backup_keep_count"
AUTO_BACKUP_DIR_KEY = "auto_backup_dir"
AUTO_BACKUP_LAST_RUN_KEY = "auto_backup_last_run"

BACKUP_PREFIX = "catalog_auto_"
BACKUP_SUFFIX = ".db"

FREQUENCY_INTERVAL_SECONDS: dict[str, int] = {
    "daily": 24 * 3600,
    "weekly": 7 * 24 * 3600,
    "monthly": 30 * 24 * 3600,
}


@dataclass
class ScheduledBackupConfig:
    enabled: bool = False
    frequency: str = "weekly"
    keep_count: int = 3
    backup_dir: str = ""
    last_run_ts: float = 0.0


def load_scheduled_backup_config(settings: Any) -> ScheduledBackupConfig:
    """Load scheduled backup settings from a QSettings-compatible object (default OFF)."""
    enabled = bool(settings.value(AUTO_BACKUP_ENABLED_KEY, False, type=bool))
    freq = str(settings.value(AUTO_BACKUP_FREQ_KEY, "weekly") or "weekly").lower()
    if freq not in FREQUENCY_INTERVAL_SECONDS:
        freq = "weekly"
    try:
        keep = int(settings.value(AUTO_BACKUP_KEEP_KEY, 3) or 3)
    except (TypeError, ValueError):
        keep = 3
    keep = max(1, min(20, keep))
    bdir = str(settings.value(AUTO_BACKUP_DIR_KEY, "") or "").strip()
    try:
        last_ts = float(settings.value(AUTO_BACKUP_LAST_RUN_KEY, 0.0) or 0.0)
    except (TypeError, ValueError):
        last_ts = 0.0
    return ScheduledBackupConfig(
        enabled=enabled,
        frequency=freq,
        keep_count=keep,
        backup_dir=bdir,
        last_run_ts=last_ts,
    )


def save_scheduled_backup_config(settings: Any, cfg: ScheduledBackupConfig) -> None:
    """Persist scheduled backup configuration to QSettings."""
    freq = cfg.frequency if cfg.frequency in FREQUENCY_INTERVAL_SECONDS else "weekly"
    keep = max(1, min(20, int(cfg.keep_count or 3)))
    settings.setValue(AUTO_BACKUP_ENABLED_KEY, bool(cfg.enabled))
    settings.setValue(AUTO_BACKUP_FREQ_KEY, freq)
    settings.setValue(AUTO_BACKUP_KEEP_KEY, keep)
    settings.setValue(AUTO_BACKUP_DIR_KEY, str(cfg.backup_dir or "").strip())


def resolve_backup_dir(cfg: ScheduledBackupConfig, catalog_path: Path) -> Path:
    """Return the effective backup directory, falling back to `<catalog_dir>/Backups`."""
    if cfg.backup_dir and cfg.backup_dir.strip():
        return Path(cfg.backup_dir.strip())
    return Path(catalog_path).parent / "Backups"


def is_backup_due(cfg: ScheduledBackupConfig, now_ts: float | None = None) -> bool:
    """Return True iff automatic backups are enabled and the configured interval has elapsed."""
    if not cfg.enabled:
        return False
    now = time.time() if now_ts is None else float(now_ts)
    interval = FREQUENCY_INTERVAL_SECONDS.get(cfg.frequency, FREQUENCY_INTERVAL_SECONDS["weekly"])
    if cfg.last_run_ts <= 0.0:
        return True
    return (now - cfg.last_run_ts) >= interval


def prune_old_backups(backup_dir: Path, keep_count: int) -> int:
    """Delete oldest `catalog_auto_*.db` snapshots beyond `keep_count`. Returns deleted count."""
    keep = max(1, int(keep_count))
    if not backup_dir.is_dir():
        return 0
    snaps = sorted(
        (p for p in backup_dir.iterdir() if p.is_file() and p.name.startswith(BACKUP_PREFIX) and p.name.endswith(BACKUP_SUFFIX)),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    removed = 0
    for stale in snaps[keep:]:
        try:
            stale.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def run_scheduled_backup(
    engine: Any,
    backup_dir: Path,
    *,
    keep_count: int = 3,
    now_dt: datetime.datetime | None = None,
) -> Path:
    """
    Create an online SQLite backup snapshot of `catalog.db` inside `backup_dir`
    and rotate old `catalog_auto_*.db` snapshots so at most `keep_count` remain.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts_dt = now_dt or datetime.datetime.now()
    fname = f"{BACKUP_PREFIX}{ts_dt.strftime('%Y%m%d_%H%M%S')}{BACKUP_SUFFIX}"
    dest = backup_dir / fname
    # Avoid collision if called twice in the same second (e.g. unit tests)
    suffix_idx = 1
    while dest.exists():
        dest = backup_dir / f"{BACKUP_PREFIX}{ts_dt.strftime('%Y%m%d_%H%M%S')}_{suffix_idx}{BACKUP_SUFFIX}"
        suffix_idx += 1
    engine.backup_catalog(dest)
    prune_old_backups(backup_dir, keep_count)
    return dest
