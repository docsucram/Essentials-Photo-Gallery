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
