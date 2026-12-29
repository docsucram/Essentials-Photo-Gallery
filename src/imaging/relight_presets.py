"""Pure-Python Qt-free 3D Relight look presets and virtual light factory."""

from __future__ import annotations

from typing import Any


def make_default_virtual_light(**overrides: Any) -> dict[str, Any]:
    """Creates a normalized virtual 3D light descriptor for PhotoAdjustmentRecipe."""
    light: dict[str, Any] = {
        "enabled": True,
        "type": "point",
        "x": 0.25,
        "y": 0.25,
        "z": 0.25,
        "aim_x": 0.50,
        "aim_y": 0.50,
        "cone_angle": 40.0,
        "kelvin": 4500,
        "color": "",
        "intensity": 70.0,
        "softness": 45.0,
        "gloss": 30.0,
        "depth_from": 0.0,
        "depth_to": 1.0,
        "gobo": "none",
    }
    light.update(overrides)
    return light


RELIGHT_LOOK_PRESETS: list[dict[str, Any]] = [
    {
        "id": "warm_streetlamp",
        "name": "Warm Streetlamp",
        "preview_style": "warm_streetlamp",
        "preview_colors": ("#ff7e28", "#2d1a10"),
        "ambient_dim": 45.0,
        "lights": [
            make_default_virtual_light(
                type="spot", x=0.18, y=0.15, z=0.20, aim_x=0.52, aim_y=0.52,
                cone_angle=48.0, kelvin=2100, color="#ff7e28", intensity=85.0,
                softness=40.0, gloss=55.0, depth_from=0.0, depth_to=0.85,
            ),
        ],
    },
    {
        "id": "golden_rim",
        "name": "Golden Rim",
        "preview_style": "golden_rim",
        "preview_colors": ("#ffb85c", "#3a2b1c"),
        "ambient_dim": 20.0,
        "lights": [
            make_default_virtual_light(
                type="rim", x=0.84, y=0.18, z=0.75, aim_x=0.48, aim_y=0.45,
                kelvin=3200, color="#ffb85c", intensity=88.0, softness=45.0,
                gloss=40.0, depth_from=0.0, depth_to=0.70,
            ),
            make_default_virtual_light(
                type="point", x=0.22, y=0.35, z=0.15, kelvin=5200, color="",
                intensity=30.0, softness=75.0, gloss=15.0, depth_from=0.0, depth_to=0.55,
            ),
        ],
    },
    {
        "id": "studio_rembrandt",
        "name": "Rembrandt",
        "preview_style": "studio_rembrandt",
        "preview_colors": ("#ffe8d5", "#23252a"),
        "ambient_dim": 35.0,
        "lights": [
            make_default_virtual_light(
                type="spot", x=0.22, y=0.20, z=0.18, aim_x=0.52, aim_y=0.48,
                cone_angle=38.0, kelvin=4600, color="#ffe8d5", intensity=82.0,
                softness=55.0, gloss=28.0, depth_from=0.0, depth_to=0.65,
            ),
            make_default_virtual_light(
                type="point", x=0.80, y=0.55, z=0.30, kelvin=6200, color="",
                intensity=22.0, softness=85.0, gloss=5.0, depth_from=0.0, depth_to=0.70,
            ),
        ],
    },
    {
        "id": "dual_neon",
        "name": "Dual Neon",
        "preview_style": "dual_neon",
        "preview_colors": ("#00e5ff", "#ff2a9d"),
        "ambient_dim": 55.0,
        "lights": [
            make_default_virtual_light(
                type="rim", x=0.12, y=0.38, z=0.40, aim_x=0.50, aim_y=0.48,
                kelvin=6500, color="#00e5ff", intensity=88.0, softness=35.0,
                gloss=65.0, depth_from=0.0, depth_to=0.75,
            ),
            make_default_virtual_light(
                type="rim", x=0.88, y=0.36, z=0.45, aim_x=0.50, aim_y=0.48,
                kelvin=6500, color="#ff2a9d", intensity=88.0, softness=35.0,
                gloss=65.0, depth_from=0.0, depth_to=0.75,
            ),
        ],
    },
    {
        "id": "moonlit_backlight",
        "name": "Moonlit",
        "preview_style": "moonlit_backlight",
        "preview_colors": ("#9cc5ff", "#101a2e"),
        "ambient_dim": 50.0,
        "lights": [
            make_default_virtual_light(
                type="rim", x=0.55, y=0.10, z=0.85, aim_x=0.50, aim_y=0.52,
                kelvin=8800, color="#9cc5ff", intensity=90.0, softness=50.0,
                gloss=40.0, depth_from=0.0, depth_to=1.0,
            ),
        ],
    },
    {
        "id": "window_gobo",
        "name": "Window Gobo",
        "preview_style": "window_gobo",
        "preview_colors": ("#ffd296", "#2c2a29"),
        "ambient_dim": 40.0,
        "lights": [
            make_default_virtual_light(
                type="spot", x=0.14, y=0.16, z=0.22, aim_x=0.55, aim_y=0.55,
                cone_angle=52.0, kelvin=3800, color="#ffd296", intensity=90.0,
                softness=30.0, gloss=25.0, depth_from=0.0, depth_to=1.0,
                gobo="window",
            ),
        ],
    },
]

# Compact 1-click quick presets for the Depth & Light split-button menu (Qt-free, cv2-free).
QUICK_DEPTH_LIGHT_PRESETS: dict[str, tuple[str, dict[str, float]]] = {
    "bokeh_subtle": ("Subtle Portrait Blur", {"depth_blur": 32.0, "bokeh_glow": 12.0}),
    "bokeh_medium": ("Medium Portrait Blur", {"depth_blur": 58.0, "bokeh_glow": 22.0}),
    "bokeh_strong": ("Strong Portrait Blur", {"depth_blur": 82.0, "bokeh_glow": 32.0}),
    "haze_cool": ("Cool Mist", {"depth_haze": 38.0, "depth_haze_warmth": -28.0}),
    "haze_golden": ("Golden Haze", {"depth_haze": 42.0, "depth_haze_warmth": 45.0}),
}

# Pure-stdlib/disk-only depth add-on status helpers (Qt-free and cv2-free at import time).
DEPTH_MODEL_FILENAMES: tuple[str, ...] = (
    "depth_anything_v2_vits.onnx",
    "depth_anything_v2.onnx",
    "midas_v21_small_256.onnx",
)
DEPTH_MODEL_FILENAME = "depth_anything_v2_vits.onnx"
DEPTH_MODEL_SIZE_MB = 99


def _default_depth_model_search_dirs() -> list[Any]:
    import os
    from pathlib import Path

    dirs: list[Path] = []
    try:
        from src.utils.paths import get_bundle_dir

        b = get_bundle_dir() / "models"
        if b not in dirs:
            dirs.append(b)
    except Exception:
        pass
    try:
        from src.utils.paths import get_app_data_dir

        a = get_app_data_dir() / "models"
        if a not in dirs:
            dirs.append(a)
    except Exception:
        pass
    dirs.append(Path("models").resolve())
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        dirs.append(Path(local_app_data) / "EssentialsPhotoGallery" / "models")
        dirs.append(Path(local_app_data) / "WindowsMediaGallery" / "models")
    dirs.append(Path(__file__).resolve().parent.parent.parent / "models")
    return dirs


def find_depth_model_file() -> Any:
    """Locate an installed monocular depth ONNX model without importing cv2 or onnxruntime."""
    for d in _default_depth_model_search_dirs():
        for fn in DEPTH_MODEL_FILENAMES:
            cand = d / fn
            if cand.is_file():
                return cand
    return None


def is_depth_model_enabled() -> bool:
    """Return True if the user has enabled the AI depth map model (default True)."""
    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        return bool(s.value("ai/depth_model_enabled", True, type=bool))
    except Exception:
        return True


def set_depth_model_enabled(enabled: bool) -> None:
    """Enable or disable the AI depth map model without uninstalling it."""
    import sys

    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        s.setValue("ai/depth_model_enabled", bool(enabled))
    except Exception:
        pass
    ce_mod = sys.modules.get("src.imaging.creative_effects")
    engine = getattr(ce_mod, "_SHARED_DEPTH_ENGINE", None) if ce_mod is not None else None
    if engine is not None:
        engine.clear_cache()


def get_depth_model_status() -> dict[str, Any]:
    """Return installation status of the optional Depth Anything V2 ONNX model without importing cv2."""
    import sys

    ce_mod = sys.modules.get("src.imaging.creative_effects")
    engine = getattr(ce_mod, "_SHARED_DEPTH_ENGINE", None) if ce_mod is not None else None
    if engine is not None:
        model_path = engine._find_model_file(DEPTH_MODEL_FILENAMES)
    elif ce_mod is not None and hasattr(ce_mod, "DepthAndMatteEngine"):
        model_path = ce_mod.DepthAndMatteEngine.find_depth_model_file()
    else:
        model_path = find_depth_model_file()
    enabled = is_depth_model_enabled()
    loaded = bool(engine is not None and engine._depth_session is not None)
    if model_path is not None and model_path.is_file():
        size_mb = round(model_path.stat().st_size / (1024 * 1024), 1)
        return {
            "installed": True,
            "enabled": enabled,
            "loaded": loaded,
            "path": model_path,
            "filename": model_path.name,
            "size_mb": size_mb,
        }
    return {
        "installed": False,
        "enabled": enabled,
        "loaded": False,
        "path": None,
        "filename": DEPTH_MODEL_FILENAME,
        "size_mb": DEPTH_MODEL_SIZE_MB,
    }

