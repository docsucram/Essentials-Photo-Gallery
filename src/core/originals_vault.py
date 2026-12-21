"""
Centralized Original Images Backup Vault (Qt-free).

Single source of truth for all untouched-original photo backup storage, lookup,
move/rename synchronization, deletion, expiration pruning, and legacy
`.OriginalFiles` consolidation.
"""

from __future__ import annotations

import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable

ORIGINALS_STORAGE_MODE_KEY = "originals/storage_mode"
STORAGE_MODE_CENTRAL = "central"
STORAGE_MODE_PER_FOLDER = "per_folder"
VAULT_DIR_NAME = "Original Images"
LEGACY_DIR_NAME = ".OriginalFiles"
VAULT_PREFIX = "vault:"


def normalize_storage_mode(mode: str | None) -> str:
    """Normalize storage mode setting to 'central' or 'per_folder'."""
    if str(mode or "").strip().lower() == STORAGE_MODE_PER_FOLDER:
        return STORAGE_MODE_PER_FOLDER
    return STORAGE_MODE_CENTRAL


def resolve_db_dir_from_repo(repo: Any) -> Path | None:
    """Extract the active database directory from a CatalogRepository or DatabaseEngine."""
    if repo is None:
        return None
    engine = getattr(repo, "engine", repo)
    cat_path = getattr(engine, "catalog_path", None)
    if cat_path and str(cat_path) != ":memory:":
        return Path(cat_path).parent
    return None


def resolve_db_dir(db_dir: str | Path | None = None, repo: Any = None) -> Path:
    """Resolve the active database directory from explicit path, repo, or app default."""
    if db_dir is not None:
        return Path(db_dir)
    from_repo = resolve_db_dir_from_repo(repo)
    if from_repo is not None:
        return from_repo
    from src.utils.paths import get_default_db_dir

    return Path(get_default_db_dir())


def get_originals_vault_dir(db_dir: str | Path | None = None) -> Path:
    """Return `<active_db_dir>/Original Images` without creating it."""
    base = Path(db_dir) if db_dir is not None else resolve_db_dir()
    return base / VAULT_DIR_NAME


def is_vault_ref(stored_path: str | None) -> bool:
    """Return True if `stored_path` uses the portable `vault:` prefix."""
    return bool(stored_path and str(stored_path).startswith(VAULT_PREFIX))


def resolve_original_backup_path(
    stored_path: str | None,
    *,
    media_path: str | None = None,
    db_dir: str | Path | None = None,
) -> Path | None:
    """
    Resolve a stored `original_backup_path` (or legacy disk fallback) to a concrete Path:
    1. `vault:...` relative paths against `<active_db_dir>/Original Images`.
    2. Existing absolute paths stored in `media.original_backup_path`.
    3. Legacy `<photo_folder>/.OriginalFiles/<filename>` fallback when `stored_path`
       is empty and a legacy backup exists on disk.
    """
    raw = str(stored_path).strip() if stored_path else ""
    if raw.startswith(VAULT_PREFIX):
        rel = raw[len(VAULT_PREFIX) :].lstrip("/\\")
        if not rel:
            return None
        return get_originals_vault_dir(db_dir) / Path(rel)
    if raw:
        return Path(raw)
    if media_path:
        mp = Path(media_path)
        legacy = mp.parent / LEGACY_DIR_NAME / mp.name
        if legacy.exists():
            return legacy
    return None


def _atomic_copy2(src: Path, dst: Path) -> None:
    """Copy `src` to `dst` via a same-directory temp file + `os.replace`."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".__tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}_{dst.name}"
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _cleanup_empty_backup_parent(parent: Path, vault_dir: Path | None = None) -> bool:
    """Remove `parent` only if it is an empty `.OriginalFiles` or `YYYY-MM` vault subfolder."""
    try:
        if not parent.is_dir():
            return False
        if any(parent.iterdir()):
            return False
        is_legacy = parent.name == LEGACY_DIR_NAME
        is_vault_sub = vault_dir is not None and parent.parent.resolve() == vault_dir.resolve()
        if is_legacy or is_vault_sub:
            parent.rmdir()
            return True
    except OSError:
        pass
    return False


def stash_original_before_edit(
    media_path: str | Path,
    *,
    media_id: int | None,
    existing_backup_path: str | None = None,
    storage_mode: str = STORAGE_MODE_CENTRAL,
    db_dir: str | Path | None = None,
    now_ts: float | None = None,
) -> str:
    """
    Stash a byte-identical copy of `media_path` before destructive/pixel editing.
    Never overwrites an already-existing untouched backup.
    Returns the value to store in `media.original_backup_path` (`vault:YYYY-MM/<id>_<name>`
    in central mode, or absolute `<folder>/.OriginalFiles/<name>` in per_folder mode).
    """
    src = Path(media_path)
    existing_resolved = resolve_original_backup_path(
        existing_backup_path, media_path=str(src), db_dir=db_dir
    )
    if existing_resolved is not None and existing_resolved.is_file():
        return str(existing_backup_path) if existing_backup_path else str(existing_resolved)

    mode = normalize_storage_mode(storage_mode)
    if mode == STORAGE_MODE_PER_FOLDER:
        dst = src.parent / LEGACY_DIR_NAME / src.name
        stored_value = str(dst)
    else:
        ts = time.time() if now_ts is None else float(now_ts)
        ym = time.strftime("%Y-%m", time.localtime(ts))
        id_prefix = str(int(media_id)) if media_id is not None else "0"
        rel_name = f"{id_prefix}_{src.name}"
        dst = get_originals_vault_dir(db_dir) / ym / rel_name
        stored_value = f"{VAULT_PREFIX}{ym}/{rel_name}"

    if dst.is_file():
        return stored_value
    if src.is_file():
        _atomic_copy2(src, dst)
    return stored_value


def delete_original_backup(
    stored_path: str | None,
    *,
    media_path: str | None = None,
    db_dir: str | Path | None = None,
    use_trash: bool = False,
) -> bool:
    """
    Safely delete an original backup (central or legacy) and clean up an empty
    `.OriginalFiles` or empty `YYYY-MM` subfolder. Returns True if a file was removed.
    """
    vault_dir = get_originals_vault_dir(db_dir)
    candidates: list[Path] = []
    primary = resolve_original_backup_path(stored_path, media_path=media_path, db_dir=db_dir)
    if primary is not None:
        candidates.append(primary)
    if media_path:
        mp = Path(media_path)
        legacy = mp.parent / LEGACY_DIR_NAME / mp.name
        if legacy not in candidates:
            candidates.append(legacy)

    trash_fn: Callable[[str], Any] | None = None
    if use_trash:
        try:
            from send2trash import send2trash

            trash_fn = send2trash
        except Exception:
            trash_fn = None

    deleted = False
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            if trash_fn is not None:
                trash_fn(str(cand))
            elif use_trash:
                # Never fall back to permanent unlink() when caller requested Recycle Bin.
                continue
            else:
                cand.unlink()
            deleted = True
            _cleanup_empty_backup_parent(cand.parent, vault_dir=vault_dir)
        except Exception:
            pass
    return deleted


def sync_backup_after_move_or_rename(
    stored_path: str | None,
    old_media_path: str | Path,
    new_media_path: str | Path,
    *,
    db_dir: str | Path | None = None,
) -> str | None:
    """
    Keep backup references valid after a photo is moved or renamed:
    - For `vault:...` central backups, leaves the vault file untouched (zero disk churn).
    - For legacy `.OriginalFiles` backups, moves/renames the sidecar cleanly.
    """
    if is_vault_ref(stored_path):
        return stored_path

    old_mp = Path(old_media_path)
    new_mp = Path(new_media_path)
    src_backup = resolve_original_backup_path(
        stored_path, media_path=str(old_mp), db_dir=db_dir
    )
    if src_backup is None or not src_backup.is_file():
        return stored_path

    dst_backup = new_mp.parent / LEGACY_DIR_NAME / new_mp.name
    try:
        if src_backup.resolve() == dst_backup.resolve():
            return str(dst_backup)
    except OSError:
        pass

    dst_backup.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src_backup, dst_backup)
    except OSError:
        _atomic_copy2(src_backup, dst_backup)
        try:
            src_backup.unlink()
        except OSError:
            pass
    _cleanup_empty_backup_parent(src_backup.parent, vault_dir=None)
    return str(dst_backup)


def prune_expired_originals(
    repo: Any,
    retention_days: int,
    *,
    db_dir: str | Path | None = None,
    now_epoch: int | None = None,
) -> dict[str, int]:
    """
    Prune expired backups (when `0 < retention_days < 99999`) across both central
    `Original Images` and any remaining legacy `.OriginalFiles` folders, clearing
    `original_backup_path = NULL` on pruned rows.
    """
    if retention_days <= 0 or retention_days >= 99999:
        return {"pruned": 0, "bytes_freed": 0, "dirs_removed": 0}

    eff_db_dir = resolve_db_dir(db_dir, repo)
    vault_dir = get_originals_vault_dir(eff_db_dir)
    expired_paths = repo.prune_expired_backups(
        retention_days=retention_days, now_epoch=now_epoch
    )

    pruned = 0
    bytes_freed = 0
    dirs_removed = 0
    for p_str in expired_paths:
        resolved = resolve_original_backup_path(p_str, db_dir=eff_db_dir)
        if resolved is None or not resolved.is_file():
            continue
        try:
            sz = int(resolved.stat().st_size)
            resolved.unlink()
            pruned += 1
            bytes_freed += sz
            if _cleanup_empty_backup_parent(resolved.parent, vault_dir=vault_dir):
                dirs_removed += 1
        except OSError:
            pass

    return {"pruned": pruned, "bytes_freed": bytes_freed, "dirs_removed": dirs_removed}


def consolidate_legacy_originals(
    repo: Any,
    *,
    db_dir: str | Path | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> dict[str, int]:
    """
    Migrate existing `.OriginalFiles` backups for cataloged media into the central
    `<active_db_dir>/Original Images/YYYY-MM/<media_id>_<filename>` vault, update
    `media.original_backup_path` to `vault:...`, and remove `.OriginalFiles` folders
    only when completely empty afterward.
    """
    eff_db_dir = resolve_db_dir(db_dir, repo)
    vault_dir = get_originals_vault_dir(eff_db_dir)

    conn = repo.engine.catalog_conn()
    rows = conn.execute(
        """
        SELECT m.id, m.filename, m.original_backup_path, m.edited_at, f.path AS folder_path
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE COALESCE(m.is_missing, 0) = 0;
        """
    ).fetchall()
    folder_rows = conn.execute("SELECT path FROM folders;").fetchall()

    moved = 0
    already_central = 0
    skipped = 0
    dirs_removed = 0
    bytes_moved = 0

    touched_legacy_dirs: set[Path] = set()
    for fr in folder_rows:
        fp = fr["path"]
        if fp:
            ld = Path(fp) / LEGACY_DIR_NAME
            if ld.is_dir():
                touched_legacy_dirs.add(ld)

    total = len(rows)
    db_updates: list[tuple[str, int]] = []

    for idx, row in enumerate(rows):
        if cancel_cb is not None and cancel_cb():
            break
        mid = int(row["id"])
        fname = str(row["filename"])
        stored = row["original_backup_path"]
        folder_p = str(row["folder_path"])

        if progress_cb is not None:
            progress_cb(idx + 1, total, fname)

        if is_vault_ref(stored):
            already_central += 1
            continue

        cand = (
            Path(str(stored))
            if stored
            else (Path(folder_p) / LEGACY_DIR_NAME / fname)
        )
        if not cand.is_file():
            if stored:
                skipped += 1
            continue

        if cand.parent.name == LEGACY_DIR_NAME:
            touched_legacy_dirs.add(cand.parent)

        edited_at = row["edited_at"]
        try:
            ts = float(edited_at) if edited_at else float(cand.stat().st_mtime)
        except OSError:
            ts = time.time()
        ym = time.strftime("%Y-%m", time.localtime(ts))
        rel_name = f"{mid}_{fname}"
        dst = vault_dir / ym / rel_name
        vault_ref = f"{VAULT_PREFIX}{ym}/{rel_name}"

        try:
            src_size = int(cand.stat().st_size)
            if not dst.is_file():
                _atomic_copy2(cand, dst)
            if dst.stat().st_size != src_size:
                skipped += 1
                continue
            cand.unlink()
            db_updates.append((vault_ref, mid))
            moved += 1
            bytes_moved += src_size
        except OSError:
            skipped += 1

    if db_updates:
        with repo.engine.write_lock:
            wconn = repo.engine.catalog_conn()
            wconn.executemany(
                "UPDATE media SET original_backup_path = ? WHERE id = ?;",
                db_updates,
            )
            wconn.commit()

    for ldir in sorted(touched_legacy_dirs):
        if _cleanup_empty_backup_parent(ldir, vault_dir=None):
            dirs_removed += 1

    return {
        "moved": moved,
        "already_central": already_central,
        "skipped": skipped,
        "dirs_removed": dirs_removed,
        "bytes_moved": bytes_moved,
    }
