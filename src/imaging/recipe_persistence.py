"""
Pure-Python, Qt-free, cv2-free Recipe Serialization & File Fingerprint Module.

Imports only standard library + `src.imaging.recipe_constants` so cold-boot
startup remains completely unaffected.
"""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from src.imaging.recipe_constants import PhotoAdjustmentRecipe

RECIPE_SCHEMA_VERSION = 1
RECIPE_ENGINE_VERSION = 1

_CURVE_FIELDS = frozenset({"curve_rgb", "curve_r", "curve_g", "curve_b"})
_LUT_PREFIXES = ("cube:", "lut:")


def _normalize_curve_for_json(pts: Any) -> list[list[float]]:
    if not pts:
        return [[0.0, 0.0], [1.0, 1.0]]
    return [[float(p[0]), float(p[1])] for p in pts]


def _restore_curve(pts: Any) -> list[tuple[float, float]]:
    if not isinstance(pts, (list, tuple)) or len(pts) < 2:
        return [(0.0, 0.0), (1.0, 1.0)]
    out: list[tuple[float, float]] = []
    for p in pts:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            out.append((float(p[0]), float(p[1])))
    return out if len(out) >= 2 else [(0.0, 0.0), (1.0, 1.0)]


def _normalize_region_edits_for_json(reg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, d in reg.items():
        if not isinstance(d, dict):
            continue
        sub: dict[str, Any] = {}
        for fk, fv in d.items():
            if fk in _CURVE_FIELDS:
                sub[fk] = _normalize_curve_for_json(fv)
            elif isinstance(fv, tuple):
                sub[fk] = list(fv)
            else:
                sub[fk] = fv
        out[str(k)] = sub
    return out


def _restore_region_edits(reg: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(reg, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, d in reg.items():
        if not isinstance(d, dict):
            continue
        sub: dict[str, Any] = {}
        for fk, fv in d.items():
            if fk in _CURVE_FIELDS:
                sub[fk] = _restore_curve(fv)
            else:
                sub[fk] = fv
        out[str(k)] = sub
    return out


def is_recipe_default(recipe: PhotoAdjustmentRecipe | None) -> bool:
    """Return True when `recipe` is None or all adjustment fields match defaults."""
    if recipe is None:
        return True
    return bool(recipe.is_default())


def serialize_recipe_envelope(
    recipe: PhotoAdjustmentRecipe,
    *,
    orig_face_rects: list[dict[str, Any]] | None = None,
) -> str:
    """
    Serialize all non-default fields of `PhotoAdjustmentRecipe` into a versioned
    compact JSON envelope (`schema_version`, `engine_version`, `recipe`, and optional
    `orig_face_rects`).
    """
    defaults = PhotoAdjustmentRecipe()
    rec_dict: dict[str, Any] = {}
    for f in fields(PhotoAdjustmentRecipe):
        name = f.name
        val = getattr(recipe, name)
        def_val = getattr(defaults, name)
        if name in _CURVE_FIELDS:
            norm_val = _normalize_curve_for_json(val)
            norm_def = _normalize_curve_for_json(def_val)
            if norm_val != norm_def:
                rec_dict[name] = norm_val
        elif name == "crop_rect":
            if val is not None:
                rec_dict[name] = [int(v) for v in val]
        elif name == "region_edits":
            if val:
                norm_reg = _normalize_region_edits_for_json(val)
                if norm_reg:
                    rec_dict[name] = norm_reg
        elif val != def_val:
            if isinstance(val, tuple):
                rec_dict[name] = list(val)
            else:
                rec_dict[name] = val

    envelope: dict[str, Any] = {
        "schema_version": RECIPE_SCHEMA_VERSION,
        "engine_version": RECIPE_ENGINE_VERSION,
        "recipe": rec_dict,
    }
    if orig_face_rects is not None:
        envelope["orig_face_rects"] = [dict(r) for r in orig_face_rects]

    return json.dumps(envelope, sort_keys=True, separators=(",", ":"))


def deserialize_recipe_envelope(
    raw_json: str | None,
) -> tuple[PhotoAdjustmentRecipe | None, dict[str, Any]]:
    """
    Deserialize a versioned recipe JSON envelope into `(PhotoAdjustmentRecipe, meta)`.
    Tolerates missing or unknown fields gracefully and falls back to `effect = "none"`
    with `meta["missing_lut"] = True` if a referenced `.cube` LUT file is missing.
    """
    if not raw_json or not str(raw_json).strip():
        return None, {}
    try:
        data = json.loads(raw_json)
    except Exception:
        return None, {}
    if not isinstance(data, dict):
        return None, {}

    raw_rec = data.get("recipe")
    if not isinstance(raw_rec, dict):
        return None, {}

    valid_fields = {f.name: f for f in fields(PhotoAdjustmentRecipe)}
    kwargs: dict[str, Any] = {}
    for k, v in raw_rec.items():
        if k not in valid_fields:
            continue
        if k in _CURVE_FIELDS:
            kwargs[k] = _restore_curve(v)
        elif k == "crop_rect":
            if isinstance(v, (list, tuple)) and len(v) == 4:
                kwargs[k] = (int(v[0]), int(v[1]), int(v[2]), int(v[3]))
            else:
                kwargs[k] = None
        elif k == "region_edits":
            kwargs[k] = _restore_region_edits(v)
        elif k in ("hsl_hue", "hsl_sat", "hsl_lum"):
            kwargs[k] = {str(hk): float(hv) for hk, hv in v.items()} if isinstance(v, dict) else {}
        elif k in ("virtual_lights", "selective_points"):
            kwargs[k] = [dict(item) for item in v if isinstance(item, dict)] if isinstance(v, list) else []
        elif k in ("straighten_ai_fill", "flip_h", "flip_v"):
            kwargs[k] = bool(v)
        elif k == "effect":
            kwargs[k] = str(v) if v is not None else "none"
        else:
            try:
                kwargs[k] = float(v)
            except (TypeError, ValueError):
                pass

    missing_lut = False
    eff = kwargs.get("effect", "none")
    if isinstance(eff, str):
        for prefix in _LUT_PREFIXES:
            if eff.startswith(prefix):
                lut_path = Path(eff[len(prefix) :])
                if not lut_path.is_file():
                    kwargs["effect"] = "none"
                    missing_lut = True
                break

    recipe = PhotoAdjustmentRecipe(**kwargs)
    meta: dict[str, Any] = {
        "schema_version": data.get("schema_version", RECIPE_SCHEMA_VERSION),
        "engine_version": data.get("engine_version", RECIPE_ENGINE_VERSION),
        "missing_lut": missing_lut,
    }
    if "orig_face_rects" in data and isinstance(data["orig_face_rects"], list):
        meta["orig_face_rects"] = [dict(r) for r in data["orig_face_rects"] if isinstance(r, dict)]
    return recipe, meta


def compute_file_sig(file_path: str | Path) -> str | None:
    """Return a compact `'mtime_ns:size'` fingerprint for `file_path`, or None if missing."""
    try:
        st = Path(file_path).stat()
        return f"{int(st.st_mtime_ns)}:{int(st.st_size)}"
    except OSError:
        return None


def file_sig_matches(file_path: str | Path, saved_sig: str | None) -> bool:
    """Return True if `file_path` exists and its fingerprint matches `saved_sig`."""
    if not saved_sig:
        return False
    cur = compute_file_sig(file_path)
    return cur is not None and cur == str(saved_sig)
