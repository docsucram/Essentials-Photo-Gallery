"""
Qt-free, cv2-free Custom User Edit Presets Store.

Persists reusable photo adjustment presets in `<get_app_data_dir()>/edit_presets.json`
using atomic temp-file writes (`os.replace`). Imports only stdlib + lightweight
recipe constants/persistence modules so cold-boot `sys.modules` stays clean.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from src.imaging.recipe_constants import PhotoAdjustmentRecipe
from src.imaging.recipe_persistence import (
    deserialize_recipe_envelope,
    serialize_recipe_envelope,
)
from src.utils.paths import get_app_data_dir

_PRESET_FILENAME = "edit_presets.json"
_STORE_VERSION = 1

_GEOMETRY_AND_LOCAL_FIELDS = frozenset(
    {
        "crop_rect",
        "straighten_deg",
        "straighten_ai_fill",
        "perspective_v",
        "perspective_h",
        "flip_h",
        "flip_v",
        "selective_points",
    }
)


@dataclass
class UserEditPreset:
    """Reusable user-saved adjustment preset."""

    id: str
    name: str
    recipe_json: str
    created_at: int


def _resolve_presets_path(presets_path: Path | str | None = None) -> Path:
    if presets_path is not None:
        return Path(presets_path)
    return get_app_data_dir() / _PRESET_FILENAME


def _clone_value(val: Any) -> Any:
    if isinstance(val, list):
        return [
            tuple(item) if isinstance(item, tuple) else dict(item) if isinstance(item, dict) else item
            for item in val
        ]
    if isinstance(val, dict):
        return {k: _clone_value(v) for k, v in val.items()}
    return val


def sanitize_recipe_for_preset(recipe: PhotoAdjustmentRecipe) -> PhotoAdjustmentRecipe:
    """Copy ``recipe`` and reset photo-specific geometry/local fields to defaults."""
    out = recipe.copy()
    out.crop_rect = None
    out.straighten_deg = 0.0
    out.straighten_ai_fill = False
    out.perspective_v = 0.0
    out.perspective_h = 0.0
    out.flip_h = False
    out.flip_v = False
    out.selective_points = []

    if out.region_edits:
        cleaned_regions: dict[str, dict[str, Any]] = {}
        for reg_name, reg_data in out.region_edits.items():
            if not isinstance(reg_data, dict):
                continue
            sub = {k: _clone_value(v) for k, v in reg_data.items() if k != "mask_strokes"}
            if sub:
                cleaned_regions[str(reg_name)] = sub
        out.region_edits = cleaned_regions
    return out


def apply_preset_to_recipe(
    target: PhotoAdjustmentRecipe,
    preset_recipe: PhotoAdjustmentRecipe,
) -> PhotoAdjustmentRecipe:
    """Apply tone, colour, detail, look/LUT, curve, HSL, grain, and glow fields from
    ``preset_recipe`` onto a copy of ``target``, preserving ``target``'s geometry and
    selective control points.
    """
    out = target.copy()
    sanitized = sanitize_recipe_for_preset(preset_recipe)

    for f in fields(PhotoAdjustmentRecipe):
        name = f.name
        if name in _GEOMETRY_AND_LOCAL_FIELDS:
            continue
        if name == "region_edits":
            # Preserve any photo-specific brush mask_strokes on target regions
            merged_regions: dict[str, dict[str, Any]] = {}
            target_regions = out.region_edits if isinstance(out.region_edits, dict) else {}
            for reg_name, reg_data in (sanitized.region_edits or {}).items():
                if not isinstance(reg_data, dict):
                    continue
                sub = _clone_value(reg_data)
                existing = target_regions.get(reg_name)
                if isinstance(existing, dict) and "mask_strokes" in existing:
                    sub["mask_strokes"] = _clone_value(existing["mask_strokes"])
                merged_regions[str(reg_name)] = sub
            for reg_name, reg_data in target_regions.items():
                if reg_name not in merged_regions and isinstance(reg_data, dict) and "mask_strokes" in reg_data:
                    merged_regions[str(reg_name)] = {"mask_strokes": _clone_value(reg_data["mask_strokes"])}
            out.region_edits = merged_regions
            continue
        setattr(out, name, _clone_value(getattr(sanitized, name)))

    return out


def _write_presets_atomic(path: Path, presets: list[UserEditPreset]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": _STORE_VERSION,
        "presets": [
            {
                "id": p.id,
                "name": p.name,
                "recipe_json": p.recipe_json,
                "created_at": int(p.created_at),
            }
            for p in presets
        ],
    }
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    tmp_path = path.parent / f".__presets_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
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


def load_user_presets(presets_path: Path | str | None = None) -> list[UserEditPreset]:
    """Load saved user edit presets from disk (returns empty list if missing or unreadable)."""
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
    out: list[UserEditPreset] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        rjson = str(item.get("recipe_json") or "").strip()
        if not pid or not name or not rjson:
            continue
        try:
            created_at = int(item.get("created_at") or 0)
        except (TypeError, ValueError):
            created_at = 0
        out.append(UserEditPreset(id=pid, name=name, recipe_json=rjson, created_at=created_at))
    return out


def save_user_preset(
    name: str,
    recipe: PhotoAdjustmentRecipe,
    *,
    overwrite_id: str | None = None,
    presets_path: Path | str | None = None,
) -> UserEditPreset:
    """Save a sanitized recipe as a reusable preset, optionally overwriting an existing ID."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Preset name cannot be empty")
    path = _resolve_presets_path(presets_path)
    presets = load_user_presets(path)
    sanitized = sanitize_recipe_for_preset(recipe)
    recipe_json = serialize_recipe_envelope(sanitized)
    now_ts = int(time.time())

    if overwrite_id:
        for idx, existing in enumerate(presets):
            if existing.id == overwrite_id:
                updated = UserEditPreset(
                    id=existing.id,
                    name=clean_name,
                    recipe_json=recipe_json,
                    created_at=now_ts,
                )
                presets[idx] = updated
                _write_presets_atomic(path, presets)
                return updated

    new_preset = UserEditPreset(
        id=uuid.uuid4().hex[:12],
        name=clean_name,
        recipe_json=recipe_json,
        created_at=now_ts,
    )
    presets.append(new_preset)
    _write_presets_atomic(path, presets)
    return new_preset


def rename_user_preset(
    preset_id: str,
    new_name: str,
    *,
    presets_path: Path | str | None = None,
) -> bool:
    """Rename a saved preset by ID. Returns True if found and updated."""
    clean_name = str(new_name or "").strip()
    if not preset_id or not clean_name:
        return False
    path = _resolve_presets_path(presets_path)
    presets = load_user_presets(path)
    for preset in presets:
        if preset.id == preset_id:
            preset.name = clean_name
            _write_presets_atomic(path, presets)
            return True
    return False


def delete_user_preset(
    preset_id: str,
    *,
    presets_path: Path | str | None = None,
) -> bool:
    """Delete a saved preset by ID. Returns True if found and removed."""
    if not preset_id:
        return False
    path = _resolve_presets_path(presets_path)
    presets = load_user_presets(path)
    remaining = [p for p in presets if p.id != preset_id]
    if len(remaining) == len(presets):
        return False
    _write_presets_atomic(path, remaining)
    return True


def get_user_preset_recipe(
    preset_id: str,
    *,
    presets_path: Path | str | None = None,
) -> PhotoAdjustmentRecipe | None:
    """Deserialize and return the ``PhotoAdjustmentRecipe`` for ``preset_id``, or None."""
    if not preset_id:
        return None
    for preset in load_user_presets(presets_path):
        if preset.id == preset_id:
            rec, _meta = deserialize_recipe_envelope(preset.recipe_json)
            return rec
    return None
