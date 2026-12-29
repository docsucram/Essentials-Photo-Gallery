"""
Qt-free, cv2-free Export Presets Store for Essentials Photo Gallery.

Defines built-in one-click export presets and persists user-saved presets in
`<get_app_data_dir()>/export_presets.json` using atomic temp-file writes
(`os.replace`). Also provides one-time migration from legacy QSettings entries.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from src.utils.export_metadata import (
    EXPORT_META_FILE_ONLY,
    EXPORT_META_STRIP_ALL,
    normalize_export_metadata_mode,
)
from src.utils.paths import get_app_data_dir

ExportMode = Literal["long_edge", "exact", "percent"]
ExportFormat = Literal["same", "jpeg", "webp", "png"]

_PRESET_FILENAME = "export_presets.json"
_STORE_VERSION = 1

_VALID_MODES = frozenset({"long_edge", "exact", "percent"})
_VALID_FORMATS = frozenset({"same", "jpeg", "webp", "png"})


@dataclass(frozen=True, slots=True)
class ExportPreset:
    """Immutable export preset describing resize, format, metadata, and naming settings."""

    id: str
    name: str
    is_builtin: bool
    resize_enabled: bool
    mode: ExportMode = "long_edge"
    max_dim: int = 1920
    target_w: int = 1024
    target_h: int = 768
    percent: int = 50
    lock_aspect: bool = True
    center_crop: bool = False
    no_upscale: bool = True
    out_format: ExportFormat = "same"
    quality: int = 90
    strip_metadata: bool = False
    metadata_mode: str = EXPORT_META_FILE_ONLY
    include_people_metadata: bool = False
    naming_pattern: str = "auto"
    dest_folder: str = ""
    naming_case: str = "keep"
    naming_spaces: str = "keep"
    naming_find: str = ""
    naming_replace: str = ""
    naming_seq_start: int = 1
    naming_seq_digits: int = 3
    zip_output: bool = False

    def __post_init__(self) -> None:
        raw_mode = self.metadata_mode
        if raw_mode == EXPORT_META_FILE_ONLY and self.strip_metadata:
            norm_mode = EXPORT_META_STRIP_ALL
        else:
            norm_mode = normalize_export_metadata_mode(
                raw_mode, strip_metadata=self.strip_metadata
            )
        object.__setattr__(self, "metadata_mode", norm_mode)
        object.__setattr__(self, "strip_metadata", norm_mode == EXPORT_META_STRIP_ALL)
        object.__setattr__(self, "include_people_metadata", bool(self.include_people_metadata))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this preset to a plain JSON-compatible dictionary."""
        return asdict(self)


BUILTIN_EXPORT_PRESETS: tuple[ExportPreset, ...] = (
    ExportPreset(
        id="original",
        name="Original Size (No Resize)",
        is_builtin=True,
        resize_enabled=False,
        mode="long_edge",
        max_dim=1920,
        target_w=1024,
        target_h=768,
        percent=100,
        lock_aspect=True,
        center_crop=False,
        no_upscale=True,
        out_format="same",
        quality=90,
        strip_metadata=False,
        metadata_mode=EXPORT_META_FILE_ONLY,
        include_people_metadata=False,
        naming_pattern="auto",
        dest_folder="",
    ),
    ExportPreset(
        id="web_sharing",
        name="Web & Sharing (1920 px JPEG, No GPS)",
        is_builtin=True,
        resize_enabled=True,
        mode="long_edge",
        max_dim=1920,
        target_w=1920,
        target_h=1080,
        percent=100,
        lock_aspect=True,
        center_crop=False,
        no_upscale=True,
        out_format="jpeg",
        quality=85,
        strip_metadata=True,
        metadata_mode=EXPORT_META_STRIP_ALL,
        include_people_metadata=False,
        naming_pattern="{stem}_web",
        dest_folder="",
    ),
    ExportPreset(
        id="email",
        name="Email & Messaging (1024 px JPEG, No GPS)",
        is_builtin=True,
        resize_enabled=True,
        mode="long_edge",
        max_dim=1024,
        target_w=1024,
        target_h=768,
        percent=100,
        lock_aspect=True,
        center_crop=False,
        no_upscale=True,
        out_format="jpeg",
        quality=82,
        strip_metadata=True,
        metadata_mode=EXPORT_META_STRIP_ALL,
        include_people_metadata=False,
        naming_pattern="{stem}_1024px",
        dest_folder="",
    ),
    ExportPreset(
        id="full_res_jpeg",
        name="Full-Res JPEG (92%)",
        is_builtin=True,
        resize_enabled=False,
        mode="long_edge",
        max_dim=1920,
        target_w=1024,
        target_h=768,
        percent=100,
        lock_aspect=True,
        center_crop=False,
        no_upscale=True,
        out_format="jpeg",
        quality=92,
        strip_metadata=False,
        metadata_mode=EXPORT_META_FILE_ONLY,
        include_people_metadata=False,
        naming_pattern="{stem}_export",
        dest_folder="",
    ),
)

_BUILTIN_IDS = frozenset(p.id for p in BUILTIN_EXPORT_PRESETS)


def _resolve_presets_path(presets_path: Path | str | None = None) -> Path:
    if presets_path is not None:
        return Path(presets_path)
    return get_app_data_dir() / _PRESET_FILENAME


def _slugify_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    base = slug[:32] if slug else "preset"
    if base in _BUILTIN_IDS:
        base = f"user_{base}"
    return base


def _coerce_int(value: Any, default: int, minimum: int = 1, maximum: int = 99999) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, n))


def _preset_from_dict(item: dict[str, Any], *, force_user: bool = True) -> ExportPreset | None:
    name = str(item.get("name") or "").strip()
    if not name:
        return None
    raw_id = str(item.get("id") or "").strip()
    if not raw_id or (force_user and raw_id in _BUILTIN_IDS):
        raw_id = f"{_slugify_id(name)}_{uuid.uuid4().hex[:6]}"
    mode_val = str(item.get("mode") or "long_edge").lower()
    mode: ExportMode = mode_val if mode_val in _VALID_MODES else "long_edge"  # type: ignore[assignment]
    fmt_val = str(item.get("out_format") or "same").lower()
    out_format: ExportFormat = fmt_val if fmt_val in _VALID_FORMATS else "same"  # type: ignore[assignment]
    max_dim = _coerce_int(item.get("max_dim", item.get("dim", 1920)), 1920)
    target_w = _coerce_int(item.get("target_w", item.get("w", 1024)), 1024)
    target_h = _coerce_int(item.get("target_h", item.get("h", 768)), 768)
    percent = _coerce_int(item.get("percent", 50), 50, minimum=1, maximum=100)
    quality = _coerce_int(item.get("quality", 90), 90, minimum=1, maximum=100)
    naming_pattern = str(item.get("naming_pattern") or "auto").strip() or "auto"
    dest_folder = str(item.get("dest_folder") or "").strip()
    naming_case = str(item.get("naming_case") or "keep").strip() or "keep"
    naming_spaces = str(item.get("naming_spaces") or "keep").strip() or "keep"
    naming_find = str(item.get("naming_find") or "")
    naming_replace = str(item.get("naming_replace") or "")
    naming_seq_start = _coerce_int(item.get("naming_seq_start", 1), 1, minimum=0, maximum=999999)
    naming_seq_digits = _coerce_int(item.get("naming_seq_digits", 3), 3, minimum=1, maximum=8)
    raw_meta_mode = item.get("metadata_mode")
    raw_strip = bool(item.get("strip_metadata", False))
    meta_mode = normalize_export_metadata_mode(
        raw_meta_mode if raw_meta_mode is not None else None,
        strip_metadata=raw_strip,
    )
    return ExportPreset(
        id=raw_id,
        name=name,
        is_builtin=False if force_user else bool(item.get("is_builtin", False)),
        resize_enabled=bool(item.get("resize_enabled", True)),
        mode=mode,
        max_dim=max_dim,
        target_w=target_w,
        target_h=target_h,
        percent=percent,
        lock_aspect=bool(item.get("lock_aspect", True)),
        center_crop=bool(item.get("center_crop", False)),
        no_upscale=bool(item.get("no_upscale", True)),
        out_format=out_format,
        quality=quality,
        strip_metadata=(meta_mode == EXPORT_META_STRIP_ALL),
        metadata_mode=meta_mode,
        include_people_metadata=bool(item.get("include_people_metadata", False)),
        naming_pattern=naming_pattern,
        dest_folder=dest_folder,
        naming_case=naming_case,
        naming_spaces=naming_spaces,
        naming_find=naming_find,
        naming_replace=naming_replace,
        naming_seq_start=naming_seq_start,
        naming_seq_digits=naming_seq_digits,
        zip_output=bool(item.get("zip_output", False)),
    )


def _write_presets_atomic(path: Path, presets: list[ExportPreset]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": _STORE_VERSION,
        "presets": [p.to_dict() for p in presets],
    }
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    tmp_path = path.parent / f".__export_presets_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_text(raw, encoding="utf-8")
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def load_user_export_presets(presets_path: Path | str | None = None) -> list[ExportPreset]:
    """Load saved user export presets from disk (returns empty list if missing or unreadable)."""
    path = _resolve_presets_path(presets_path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw_list = data.get("presets") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    if not isinstance(raw_list, list):
        return []
    out: list[ExportPreset] = []
    seen_ids: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        preset = _preset_from_dict(item, force_user=True)
        if preset is None or preset.id in seen_ids:
            continue
        seen_ids.add(preset.id)
        out.append(preset)
    return out


def save_user_export_preset(
    preset: ExportPreset,
    *,
    presets_path: Path | str | None = None,
) -> ExportPreset:
    """Persist a user export preset atomically, replacing any existing entry with the same ID or name."""
    clean_name = str(preset.name or "").strip()
    if not clean_name:
        raise ValueError("Preset name cannot be empty")
    path = _resolve_presets_path(presets_path)
    presets = load_user_export_presets(path)

    raw_id = str(preset.id or "").strip()
    if not raw_id or raw_id in _BUILTIN_IDS:
        existing_by_name = next((p for p in presets if p.name.lower() == clean_name.lower()), None)
        raw_id = existing_by_name.id if existing_by_name is not None else f"{_slugify_id(clean_name)}_{uuid.uuid4().hex[:6]}"

    eff_meta_mode = normalize_export_metadata_mode(
        getattr(preset, "metadata_mode", None),
        strip_metadata=bool(preset.strip_metadata),
    )
    saved = ExportPreset(
        id=raw_id,
        name=clean_name,
        is_builtin=False,
        resize_enabled=bool(preset.resize_enabled),
        mode=preset.mode if preset.mode in _VALID_MODES else "long_edge",
        max_dim=_coerce_int(preset.max_dim, 1920),
        target_w=_coerce_int(preset.target_w, 1024),
        target_h=_coerce_int(preset.target_h, 768),
        percent=_coerce_int(preset.percent, 50, minimum=1, maximum=100),
        lock_aspect=bool(preset.lock_aspect),
        center_crop=bool(preset.center_crop),
        no_upscale=bool(preset.no_upscale),
        out_format=preset.out_format if preset.out_format in _VALID_FORMATS else "same",
        quality=_coerce_int(preset.quality, 90, minimum=1, maximum=100),
        strip_metadata=(eff_meta_mode == EXPORT_META_STRIP_ALL),
        metadata_mode=eff_meta_mode,
        include_people_metadata=bool(getattr(preset, "include_people_metadata", False)),
        naming_pattern=str(preset.naming_pattern or "auto").strip() or "auto",
        dest_folder=str(preset.dest_folder or "").strip(),
        naming_case=str(getattr(preset, "naming_case", "keep") or "keep"),
        naming_spaces=str(getattr(preset, "naming_spaces", "keep") or "keep"),
        naming_find=str(getattr(preset, "naming_find", "") or ""),
        naming_replace=str(getattr(preset, "naming_replace", "") or ""),
        naming_seq_start=_coerce_int(getattr(preset, "naming_seq_start", 1), 1, minimum=0, maximum=999999),
        naming_seq_digits=_coerce_int(getattr(preset, "naming_seq_digits", 3), 3, minimum=1, maximum=8),
        zip_output=bool(getattr(preset, "zip_output", False)),
    )

    updated = False
    new_list: list[ExportPreset] = []
    for existing in presets:
        if existing.id == saved.id or existing.name.lower() == saved.name.lower():
            if not updated:
                new_list.append(saved)
                updated = True
            continue
        new_list.append(existing)
    if not updated:
        new_list.append(saved)

    _write_presets_atomic(path, new_list)
    return saved


def delete_user_export_preset(
    preset_id: str,
    *,
    presets_path: Path | str | None = None,
) -> bool:
    """Delete a user export preset by ID. Built-in presets cannot be deleted."""
    if not preset_id or preset_id in _BUILTIN_IDS:
        return False
    path = _resolve_presets_path(presets_path)
    presets = load_user_export_presets(path)
    remaining = [p for p in presets if p.id != preset_id]
    if len(remaining) == len(presets):
        return False
    _write_presets_atomic(path, remaining)
    return True


def get_all_export_presets(presets_path: Path | str | None = None) -> list[ExportPreset]:
    """Return built-in export presets followed by all saved user export presets."""
    return [*BUILTIN_EXPORT_PRESETS, *load_user_export_presets(presets_path)]


def get_export_preset(
    preset_id: str,
    presets_path: Path | str | None = None,
) -> ExportPreset | None:
    """Find a built-in or user export preset by ID."""
    if not preset_id:
        return None
    for preset in get_all_export_presets(presets_path):
        if preset.id == preset_id:
            return preset
    return None


def migrate_legacy_qsettings_presets(
    legacy_items: Any,
    *,
    presets_path: Path | str | None = None,
) -> int:
    """Migrate legacy QSettings ``resize/custom_presets`` entries into ``export_presets.json``.

    Accepts either a JSON string or an iterable of dicts. Existing user presets with the
    same name are preserved. Returns the count of newly migrated presets.
    """
    if not legacy_items:
        return 0
    if isinstance(legacy_items, str):
        try:
            parsed = json.loads(legacy_items)
        except Exception:
            return 0
    else:
        try:
            parsed = list(legacy_items)
        except Exception:
            return 0
    if not isinstance(parsed, list):
        return 0

    path = _resolve_presets_path(presets_path)
    existing = load_user_export_presets(path)
    existing_names = {p.name.lower() for p in existing}
    existing_ids = {p.id for p in existing}
    migrated: list[ExportPreset] = []

    for item in parsed:
        if not isinstance(item, dict):
            continue
        preset = _preset_from_dict(item, force_user=True)
        if preset is None:
            continue
        if preset.name.lower() in existing_names or preset.id in existing_ids:
            continue
        existing_names.add(preset.name.lower())
        existing_ids.add(preset.id)
        migrated.append(preset)

    if migrated:
        _write_presets_atomic(path, [*existing, *migrated])
    return len(migrated)
