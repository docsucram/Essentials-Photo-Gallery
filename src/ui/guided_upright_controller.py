"""
UI controller bridging `CropScene` 4-line Guided Upright drawing and `SingleMediaViewer`
live perspective preview updates.
"""

from __future__ import annotations

from typing import Any

from src.imaging.guided_upright import (
    solve_guided_upright,
    transform_lines_with_geometry,
)


def reset_guided_upright_state(mv: Any, *, deactivate: bool = False) -> None:
    """Clears stored guided source lines and optionally exits guided mode."""
    mv._guided_source_lines = []
    mv._guided_applied_params = (0.0, 0.0, 0.0)
    if hasattr(mv, "scene"):
        if deactivate:
            mv.scene.set_guided_upright_mode(False)
        else:
            mv.scene.clear_guided_upright_lines(emit_signal=False)


def toggle_guided_upright_mode(mv: Any, enabled: bool) -> None:
    """Enables or disables 4-line Guided Upright drawing mode inside Crop."""
    if not getattr(mv, "is_crop_mode", False):
        return
    en = bool(enabled)
    if en and hasattr(mv, "btn_crop_straighten_line") and mv.btn_crop_straighten_line.isChecked():
        mv.btn_crop_straighten_line.blockSignals(True)
        mv.btn_crop_straighten_line.setChecked(False)
        mv.btn_crop_straighten_line.blockSignals(False)
    mv._guided_source_lines = []
    mv._guided_applied_params = (
        float(getattr(mv.scene, "crop_rotation_deg", 0.0)),
        float(getattr(mv, "_crop_perspective_v", 0.0)),
        float(getattr(mv, "_crop_perspective_h", 0.0)),
    )
    mv.scene.set_guided_upright_mode(en)
    if en:
        mv._show_status(
            "Guided Upright: drag 2-4 vertical or horizontal lines along edges (right-click removes last line)",
            4500,
        )
    else:
        mv._show_status("Guided Upright closed", 1800)
    mv.crop_ui_state_changed.emit()


def on_guided_upright_lines_changed(mv: Any, raw_lines: list[Any]) -> None:
    """Re-solves `(deg, pv, ph)` whenever the user draws or undoes a guide line."""
    if not getattr(mv, "is_crop_mode", False) or getattr(mv, "master_np_rgb", None) is None:
        return
    mh, mw = mv.master_np_rgb.shape[:2]
    src_lines = list(getattr(mv, "_guided_source_lines", []))
    prev_deg, prev_pv, prev_ph = getattr(
        mv,
        "_guided_applied_params",
        (
            float(getattr(mv.scene, "crop_rotation_deg", 0.0)),
            float(getattr(mv, "_crop_perspective_v", 0.0)),
            float(getattr(mv, "_crop_perspective_h", 0.0)),
        ),
    )

    if len(raw_lines) == 0:
        src_lines = []
    elif len(raw_lines) < len(src_lines):
        src_lines = src_lines[: len(raw_lines)]
    else:
        newest = raw_lines[-1]
        mapped_newest = transform_lines_with_geometry(
            mw,
            mh,
            [newest],
            prev_deg,
            prev_pv,
            prev_ph,
            inverse=True,
        )[0]
        if len(src_lines) >= 4:
            src_lines.pop(0)
        src_lines.append(mapped_newest)

    mv._guided_source_lines = src_lines

    if len(src_lines) >= 2:
        deg, pv, ph = solve_guided_upright(mw, mh, src_lines)
        clamp_box = True
    else:
        deg, pv, ph = 0.0, 0.0, 0.0
        clamp_box = False

    mv._sync_crop_straighten_ui(deg)
    mv.scene.set_straighten_deg(deg)
    mv._crop_perspective_v = pv
    mv._crop_perspective_h = ph
    mv._guided_applied_params = (deg, pv, ph)
    mv._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=clamp_box)

    if src_lines:
        disp_lines = transform_lines_with_geometry(
            mw, mh, src_lines, deg, pv, ph, inverse=False
        )
        mv.scene.set_guided_display_lines(disp_lines)

    mv._update_crop_apply_button_text()
    mv.crop_ui_state_changed.emit()

    if len(src_lines) == 1:
        mv._show_status("Guided Upright (1/4 lines): draw at least 1 more line", 3000)
    elif len(src_lines) >= 2:
        mv._show_status(
            f"Guided Upright ({len(src_lines)}/4 lines): {deg:+.1f} deg, V {pv:+.0f}, H {ph:+.0f} (Enter to apply)",
            3500,
        )
