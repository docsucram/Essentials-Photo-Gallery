"""
Qt-Free Year in Review Dynamic Motion-Graphics Video (.mp4) Exporter.

Composites per-element animated ``SlideScene`` layers built by
``year_in_review_motion`` with beat-synced entrances (fanned cards, rising bars,
spring pops, headline mask reveals, heatmap wipes, one damped punch on
personality), subtle continuous camera push, linear-light blurred straddling
transitions, film progress bar, and H.264 encoding via FFmpeg (with optional
background soundtrack muxing and automatic ``cv2.VideoWriter`` fallback).

Strictly Qt-free; ``cv2`` is imported strictly function-local inside
``export_review_video()`` so cold boot never loads OpenCV.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np

from src.core.year_in_review import YearInReviewReport, build_slide_specs
from src.imaging.year_in_review_motion import MotionLayer, SlideScene, build_slide_scene
from src.imaging.year_in_review_renderer import SlideImageResolver

VIDEO_DIMENSIONS: dict[str, tuple[int, int]] = {
    "widescreen": (1280, 720),
    "portrait": (864, 1080),
    "story": (720, 1280),
}

_SRGB_TO_LIN_LUT: np.ndarray = (np.arange(256, dtype=np.float32) / 255.0) ** 2.2
_LIN_TO_SRGB_LUT: np.ndarray = np.rint(
    ((np.arange(4096, dtype=np.float32) / 4095.0) ** (1.0 / 2.2)) * 255.0
).astype(np.uint8)


def _smoothstep(t: float) -> float:
    """Hermite smoothstep easing clamped to [0, 1]."""
    c = max(0.0, min(1.0, float(t)))
    return c * c * (3.0 - 2.0 * c)


def _ease_out_cubic(t: float) -> float:
    c = max(0.0, min(1.0, float(t)))
    return 1.0 - (1.0 - c) ** 3


def _ease_out_back(t: float) -> float:
    c = max(0.0, min(1.0, float(t)))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((c - 1.0) ** 3) + c1 * ((c - 1.0) ** 2)


def linear_light_crossfade(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    alpha: float,
) -> np.ndarray:
    """
    Blend two uint8 frames in linear light using precomputed gamma-2.2 LUTs.

    Avoids the muddy darkened midpoint produced by blending raw sRGB values.
    """
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.0:
        return frame_a
    if a >= 1.0:
        return frame_b
    lin = (1.0 - a) * _SRGB_TO_LIN_LUT[frame_a] + a * _SRGB_TO_LIN_LUT[frame_b]
    idx = np.clip(np.rint(lin * 4095.0).astype(np.int32), 0, 4095)
    return _LIN_TO_SRGB_LUT[idx]


def _find_ffmpeg() -> str | None:
    """Locate an ffmpeg executable on PATH or via optional imageio-ffmpeg."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _alpha_blit(
    dst_bgr: np.ndarray,
    sprite_bgra: np.ndarray,
    x: int,
    y: int,
    *,
    opacity: float = 1.0,
) -> None:
    """ROI-clamped uint16 vectorized alpha composite of BGRA sprite onto BGR canvas."""
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.005:
        return
    dh, dw = dst_bgr.shape[:2]
    sh, sw = sprite_bgra.shape[:2]
    if sw <= 0 or sh <= 0:
        return

    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(dw, x + sw)
    y1 = min(dh, y + sh)
    if x1 <= x0 or y1 <= y0:
        return

    sx0 = x0 - x
    sy0 = y0 - y
    sx1 = sx0 + (x1 - x0)
    sy1 = sy0 + (y1 - y0)

    src_roi = sprite_bgra[sy0:sy1, sx0:sx1]
    dst_roi = dst_bgr[y0:y1, x0:x1]
    if op >= 0.995:
        alpha = src_roi[:, :, 3:4].astype(np.uint16)
    else:
        alpha = (src_roi[:, :, 3:4].astype(np.float32) * op).astype(np.uint16)
    inv_a = 255 - alpha
    blended = (src_roi[:, :, :3].astype(np.uint16) * alpha + dst_roi.astype(np.uint16) * inv_a) // 255
    dst_bgr[y0:y1, x0:x1] = blended.astype(np.uint8)


def _warp_blit_bgra(
    cv2_mod: Any,
    dst_bgr: np.ndarray,
    sprite_bgra: np.ndarray,
    dst_cx: float,
    dst_cy: float,
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    angle_deg: float = 0.0,
    opacity: float = 1.0,
) -> None:
    """
    Sub-pixel smooth affine transform + alpha composite of a BGRA sprite into a tight ROI.

    Eliminates the +/-1 px integer snapping wobble produced by resize + integer paste.
    """
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.005:
        return
    dh, dw = dst_bgr.shape[:2]
    sh, sw = sprite_bgra.shape[:2]
    if sw <= 0 or sh <= 0:
        return
    sx = max(0.01, float(scale_x))
    sy = max(0.01, float(scale_y))
    rad = math.radians(float(angle_deg))
    c = math.cos(rad)
    s = math.sin(rad)

    a00 = c * sx
    a01 = s * sy
    a10 = -s * sx
    a11 = c * sy

    half_w = (abs(a00) * sw + abs(a01) * sh) * 0.5 + 2.0
    half_h = (abs(a10) * sw + abs(a11) * sh) * 0.5 + 2.0
    x0 = max(0, int(math.floor(dst_cx - half_w)))
    y0 = max(0, int(math.floor(dst_cy - half_h)))
    x1 = min(dw, int(math.ceil(dst_cx + half_w)))
    y1 = min(dh, int(math.ceil(dst_cy + half_h)))
    if x1 <= x0 or y1 <= y0:
        return

    rw, rh = x1 - x0, y1 - y0
    scx, scy = sw * 0.5, sh * 0.5
    local_cx = float(dst_cx) - float(x0)
    local_cy = float(dst_cy) - float(y0)
    tx = local_cx - (a00 * scx + a01 * scy)
    ty = local_cy - (a10 * scx + a11 * scy)
    mat = np.array([[a00, a01, tx], [a10, a11, ty]], dtype=np.float32)
    warped = cv2_mod.warpAffine(
        sprite_bgra,
        mat,
        (rw, rh),
        flags=cv2_mod.INTER_LINEAR,
        borderMode=cv2_mod.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )

    dst_roi = dst_bgr[y0:y1, x0:x1]
    if op >= 0.995:
        alpha = warped[:, :, 3:4].astype(np.uint16)
    else:
        alpha = (warped[:, :, 3:4].astype(np.float32) * op).astype(np.uint16)
    inv_a = 255 - alpha
    blended = (warped[:, :, :3].astype(np.uint16) * alpha + dst_roi.astype(np.uint16) * inv_a) // 255
    dst_bgr[y0:y1, x0:x1] = blended.astype(np.uint8)


def _apply_camera_push(
    cv2_mod: Any,
    frame_bgr: np.ndarray,
    zoom: float,
    shift_x: float = 0.0,
    shift_y: float = 0.0,
) -> np.ndarray:
    """Apply sub-pixel smooth continuous camera push and optional damped punch offset."""
    fh, fw = frame_bgr.shape[:2]
    z = max(1.0, float(zoom))
    if z <= 1.0001 and abs(shift_x) < 0.05 and abs(shift_y) < 0.05:
        return frame_bgr
    mat = np.array(
        [
            [z, 0.0, (1.0 - z) * (fw * 0.5) - float(shift_x)],
            [0.0, z, (1.0 - z) * (fh * 0.5) - float(shift_y)],
        ],
        dtype=np.float32,
    )
    return cv2_mod.warpAffine(
        frame_bgr,
        mat,
        (fw, fh),
        flags=cv2_mod.INTER_LINEAR,
        borderMode=cv2_mod.BORDER_REPLICATE,
    )


def _draw_progress_bar(
    cv2_mod: Any,
    frame_bgr: np.ndarray,
    slide_idx: int,
    slide_progress: float,
    total_slides: int,
) -> None:
    """Paint a crisp translucent segmented film progress bar near the bottom edge."""
    if total_slides <= 0:
        return
    fh, fw = frame_bgr.shape[:2]
    bar_h = max(3, int(round(fh * 0.0045)))
    y1 = fh - max(10, int(round(fh * 0.015)))
    y0 = max(0, y1 - bar_h)
    margin = max(18, int(round(fw * 0.03)))
    gap = max(4, int(round(fw * 0.006)))
    avail = max(10, fw - margin * 2 - gap * (total_slides - 1))
    seg_w = avail / float(total_slides)

    overlay = frame_bgr[y0:y1, :].copy()
    for i in range(total_slides):
        sx0 = int(round(margin + i * (seg_w + gap)))
        sx1 = min(fw, int(round(sx0 + seg_w)))
        if sx1 <= sx0:
            continue
        if i < slide_idx:
            cv2_mod.rectangle(overlay, (sx0, 0), (sx1, bar_h), (255, 255, 255), -1)
        elif i == slide_idx:
            bg_roi = overlay[:, sx0:sx1]
            overlay[:, sx0:sx1] = np.clip(bg_roi.astype(np.uint16) * 68 // 100 + 82, 0, 255).astype(np.uint8)
            fill_x = sx0 + max(0, int(round((sx1 - sx0) * max(0.0, min(1.0, slide_progress)))))
            if fill_x > sx0:
                cv2_mod.rectangle(overlay, (sx0, 0), (fill_x, bar_h), (255, 255, 255), -1)
        else:
            bg_roi = overlay[:, sx0:sx1]
            overlay[:, sx0:sx1] = np.clip(bg_roi.astype(np.uint16) * 74 // 100 + 60, 0, 255).astype(np.uint8)
    frame_bgr[y0:y1, :] = overlay


class _PreparedScene:
    """Pre-converted BGR/BGRA numpy buffers for fast per-frame compositing."""

    def __init__(self, cv2_mod: Any, scene: SlideScene) -> None:
        self.scene = scene
        self.bg_bgr = cv2_mod.cvtColor(np.asarray(scene.bg_rgb, dtype=np.uint8), cv2_mod.COLOR_RGB2BGR)
        self.final_bgr = cv2_mod.cvtColor(np.asarray(scene.final_rgb, dtype=np.uint8), cv2_mod.COLOR_RGB2BGR)
        self.sprites: list[tuple[MotionLayer, np.ndarray]] = []
        max_settle = 0.0
        for ml in scene.layers:
            rgba = np.asarray(ml.image.convert("RGBA"), dtype=np.uint8)
            bgra = cv2_mod.cvtColor(rgba, cv2_mod.COLOR_RGBA2BGRA)
            self.sprites.append((ml, bgra))
            max_settle = max(max_settle, ml.enter_at_s + ml.enter_dur_s)
        self.last_settle_s = max_settle


def _composite_scene_frame(
    cv2_mod: Any,
    prep: _PreparedScene,
    local_t_s: float,
    *,
    zoom_base: float = 1.0,
) -> np.ndarray:
    """Render one animated frame of ``prep`` at ``local_t_s`` seconds."""
    scene = prep.scene
    progress = max(0.0, min(1.0, local_t_s / max(0.1, scene.duration_s)))
    zoom = zoom_base + 0.038 * progress

    # Damped camera punch (used once on personality slide) — float offsets for zero wobble
    sx, sy = 0.0, 0.0
    if scene.shake_at_s is not None:
        dt_sh = local_t_s - scene.shake_at_s
        if 0.0 <= dt_sh <= 0.30:
            decay = (1.0 - dt_sh / 0.30) ** 2
            amp = max(6.0, scene.width * 0.011) * decay
            sx = math.sin(dt_sh * 58.0) * amp
            sy = math.cos(dt_sh * 47.0) * amp * 0.6
            zoom += 0.012 * decay

    # Fast-path once all animations have finished settling
    if local_t_s > prep.last_settle_s + 0.04:
        return _apply_camera_push(cv2_mod, prep.final_bgr, zoom, sx, sy)

    frame = prep.bg_bgr.copy()
    fh, fw = frame.shape[:2]

    for ml, bgra in prep.sprites:
        if local_t_s < ml.enter_at_s:
            continue
        raw_p = (local_t_s - ml.enter_at_s) / max(0.05, ml.enter_dur_s)
        if raw_p >= 1.0:
            _alpha_blit(frame, bgra, ml.x, ml.y, opacity=1.0)
            continue

        sh, sw = bgra.shape[:2]
        kind = ml.motion_kind

        if kind == "rise_mask":
            p = _ease_out_cubic(raw_p)
            vis_h = max(1, int(round(sh * p)))
            dy = (1.0 - p) * sh * 0.40
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra[:vis_h, :],
                ml.x + sw * 0.5,
                ml.y + dy + vis_h * 0.5,
                opacity=min(1.0, raw_p * 2.2),
            )

        elif kind == "grow_up":
            p = _ease_out_cubic(raw_p)
            sy_cur = max(0.03, p)
            bottom_y = ml.y + sh
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                ml.x + sw * 0.5,
                bottom_y - (sh * sy_cur) * 0.5,
                scale_x=1.0,
                scale_y=sy_cur,
                opacity=min(1.0, raw_p * 2.5),
            )

        elif kind == "pop_spring":
            p_sc = 0.72 + 0.28 * _ease_out_back(raw_p)
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                ml.x + sw * 0.5,
                ml.y + sh * 0.5,
                scale_x=p_sc,
                scale_y=p_sc,
                opacity=min(1.0, raw_p * 2.8),
            )

        elif kind == "fan_card":
            p = _ease_out_back(raw_p)
            p_cl = max(0.0, min(1.0, raw_p))
            ox = ml.origin_x if ml.origin_x is not None else (fw - sw) * 0.5
            oy = ml.origin_y if ml.origin_y is not None else (fh - sh) * 0.5
            cur_cx = ox + (ml.x - ox) * p + sw * 0.5
            cur_cy = oy + (ml.y - oy) * p + sh * 0.5
            p_sc = 0.58 + 0.42 * min(1.06, p)
            ang = ml.start_angle * (1.0 - _ease_out_cubic(p_cl))
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                cur_cx,
                cur_cy,
                scale_x=p_sc,
                scale_y=p_sc,
                angle_deg=ang,
                opacity=min(1.0, raw_p * 2.6),
            )

        elif kind == "slide_up":
            p = _ease_out_cubic(raw_p)
            dy = (1.0 - p) * max(26.0, fh * 0.055)
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                ml.x + sw * 0.5,
                ml.y + sh * 0.5 + dy,
                opacity=min(1.0, raw_p * 2.0),
            )

        elif kind == "slide_right":
            p = _ease_out_cubic(raw_p)
            dx = -(1.0 - p) * max(40.0, fw * 0.07)
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                ml.x + sw * 0.5 + dx,
                ml.y + sh * 0.5,
                opacity=min(1.0, raw_p * 2.1),
            )

        elif kind == "slide_left":
            p = _ease_out_cubic(raw_p)
            dx = (1.0 - p) * max(40.0, fw * 0.07)
            _warp_blit_bgra(
                cv2_mod,
                frame,
                bgra,
                ml.x + sw * 0.5 + dx,
                ml.y + sh * 0.5,
                opacity=min(1.0, raw_p * 2.1),
            )

        elif kind == "wipe_right":
            p = _ease_out_cubic(raw_p)
            vis_w = max(1, int(round(sw * p)))
            _alpha_blit(frame, bgra[:, :vis_w], ml.x, ml.y, opacity=1.0)

        else:
            _alpha_blit(frame, bgra, ml.x, ml.y, opacity=_smoothstep(raw_p))

    return _apply_camera_push(cv2_mod, frame, zoom, sx, sy)


def _open_ffmpeg_writer(
    ffmpeg_exe: str,
    tmp_path: Path,
    w: int,
    h: int,
    fps: int,
    total_dur_s: float,
    music_path: Path | None,
) -> subprocess.Popen[bytes]:
    cmd: list[str] = [
        ffmpeg_exe,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "-",
    ]
    has_audio = music_path is not None and music_path.is_file()
    if has_audio:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_path.resolve())])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
        ]
    )
    if has_audio:
        fade_st = max(0.0, total_dur_s - 1.5)
        cmd.extend(
            [
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-af",
                f"afade=t=out:st={fade_st:.2f}:d=1.5",
                "-shortest",
            ]
        )
    cmd.append(str(tmp_path))
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def export_review_video(
    report: YearInReviewReport,
    output_path: str | Path,
    *,
    repo: Any | None = None,
    aspect: str = "widescreen",
    palette: str = "vibrant_recap",
    privacy_mode: bool = False,
    slide_ids: list[str] | None = None,
    fps: int = 30,
    slide_duration_sec: float | None = None,
    transition_sec: float = 0.50,
    music_path: str | Path | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> Path | None:
    """
    Export active Year in Review slides as a dynamic motion-graphics MP4 recap.

    Uses FFmpeg H.264 (+ optional AAC soundtrack mux) when available, falling back
    automatically to OpenCV ``VideoWriter`` (``avc1`` / ``mp4v``). Returns the written
    ``Path`` on success, or ``None`` if cancelled.
    """
    import cv2

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    target_w, target_h = VIDEO_DIMENSIONS.get(aspect, VIDEO_DIMENSIONS["widescreen"])
    eff_fps = max(1, int(fps))
    trans_frames = max(0, int(round(eff_fps * max(0.0, float(transition_sec)))))
    open_fade_frames = max(0, int(round(eff_fps * 0.55)))
    close_fade_frames = max(0, int(round(eff_fps * 0.95)))

    active_ids = (
        list(slide_ids)
        if slide_ids is not None
        else [sp.slide_id for sp in build_slide_specs(report, privacy_mode=privacy_mode)]
    )
    if not active_ids:
        raise ValueError("No slides selected for video export.")

    fd, tmp_name = tempfile.mkstemp(prefix=".epg_yir_vid_", suffix=".mp4", dir=str(out_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    ff_proc: subprocess.Popen[bytes] | None = None
    cv_writer: Any = None
    cancelled = False
    completed = False
    resolver = SlideImageResolver(repo, report)
    black_frame = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    black_frame[:, :] = (12, 10, 8)  # subtle cinema charcoal #080A0C in BGR

    try:
        # Build all motion scenes once before encoding frames
        prepared: list[_PreparedScene] = []
        hold_counts: list[int] = []
        for sid in active_ids:
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                return None
            scene = build_slide_scene(
                report,
                sid,
                resolver=resolver,
                repo=repo,
                palette_id=palette,
                aspect_id=aspect,
                target_size=(target_w, target_h),
                privacy_mode=privacy_mode,
                base_duration_s=slide_duration_sec,
            )
            prep = _PreparedScene(cv2, scene)
            prepared.append(prep)
            hold_counts.append(max(1, int(round(eff_fps * scene.duration_s))))

        total_frames = sum(hold_counts) + max(0, len(prepared) - 1) * trans_frames
        total_dur_s = total_frames / float(eff_fps)

        # Prefer FFmpeg H.264 (+ optional audio); fall back to OpenCV VideoWriter
        music_p = Path(music_path) if music_path else None
        ffmpeg_exe = _find_ffmpeg()
        if ffmpeg_exe is not None:
            try:
                ff_proc = _open_ffmpeg_writer(
                    ffmpeg_exe,
                    tmp_path,
                    target_w,
                    target_h,
                    eff_fps,
                    total_dur_s,
                    music_p,
                )
            except Exception:
                ff_proc = None

        if ff_proc is None:
            for codec in ("avc1", "mp4v"):
                fourcc = cv2.VideoWriter_fourcc(*codec)
                cand = cv2.VideoWriter(str(tmp_path), fourcc, float(eff_fps), (target_w, target_h))
                if cand.isOpened():
                    cv_writer = cand
                    break
                cand.release()
            if cv_writer is None:
                raise RuntimeError("Could not initialize MP4 video encoder (ffmpeg/avc1/mp4v).")

        def _emit_frame(bgr: np.ndarray) -> None:
            if ff_proc is not None and ff_proc.stdin is not None:
                ff_proc.stdin.write(bgr.tobytes())
            elif cv_writer is not None:
                cv_writer.write(bgr)

        done = 0
        n_slides = len(prepared)
        for s_idx, (prep, hold_n) in enumerate(zip(prepared, hold_counts)):
            sid = prep.scene.slide_id
            for f_i in range(hold_n):
                if cancel_cb is not None and cancel_cb():
                    cancelled = True
                    return None
                local_t = f_i / float(eff_fps)
                frame = _composite_scene_frame(cv2, prep, local_t)

                # Opening fade from cinema charcoal on slide 0
                if s_idx == 0 and open_fade_frames > 0 and f_i < open_fade_frames:
                    a_open = _smoothstep((f_i + 1) / float(open_fade_frames + 1))
                    frame = linear_light_crossfade(black_frame, frame, a_open)

                # Closing fade to cinema charcoal on final slide
                if s_idx == n_slides - 1 and close_fade_frames > 0:
                    rem = hold_n - 1 - f_i
                    if rem < close_fade_frames:
                        a_close = _smoothstep(rem / float(close_fade_frames))
                        frame = linear_light_crossfade(black_frame, frame, a_close)

                _draw_progress_bar(cv2, frame, s_idx, (f_i + 1) / float(max(1, hold_n)), n_slides)
                _emit_frame(frame)
                done += 1
                if progress_cb is not None and (done == 1 or done % 5 == 0 or done == total_frames):
                    progress_cb(done, total_frames, sid)

            # Straddling linear-light blurred exit push into incoming slide backdrop
            if trans_frames > 0 and s_idx + 1 < n_slides:
                nxt_prep = prepared[s_idx + 1]
                nxt_sid = nxt_prep.scene.slide_id
                base_out_t = hold_n / float(eff_fps)
                for t_i in range(trans_frames):
                    if cancel_cb is not None and cancel_cb():
                        cancelled = True
                        return None
                    raw_a = (t_i + 1) / float(trans_frames + 1)
                    eased_a = _smoothstep(raw_a)
                    f_a = _composite_scene_frame(
                        cv2,
                        prep,
                        base_out_t + t_i / float(eff_fps),
                        zoom_base=1.0 + 0.055 * eased_a,
                    )
                    # Dissolve outgoing slide cleanly into pure incoming backdrop (zero text-on-text collisions)
                    if eased_a > 0.12:
                        k = 3 + 2 * int(eased_a * 3.0)
                        f_a = cv2.GaussianBlur(f_a, (k, k), 0)
                    blend = linear_light_crossfade(f_a, nxt_prep.bg_bgr, eased_a)
                    _draw_progress_bar(cv2, blend, s_idx, 1.0, n_slides)
                    _emit_frame(blend)
                    done += 1
                    if progress_cb is not None and (done % 5 == 0 or done == total_frames):
                        progress_cb(done, total_frames, nxt_sid)

        if ff_proc is not None:
            if ff_proc.stdin is not None:
                ff_proc.stdin.close()
            rc = ff_proc.wait(timeout=180)
            ff_proc = None
            if rc != 0:
                raise RuntimeError(f"FFmpeg exited with status {rc}.")
        if cv_writer is not None:
            cv_writer.release()
            cv_writer = None

        if cancel_cb is not None and cancel_cb():
            cancelled = True
            return None
        os.replace(tmp_path, out_path)
        completed = True
        return out_path
    finally:
        if ff_proc is not None:
            try:
                if ff_proc.stdin is not None and not ff_proc.stdin.closed:
                    ff_proc.stdin.close()
                ff_proc.kill()
                ff_proc.wait(timeout=5)
            except Exception:
                pass
        if cv_writer is not None:
            try:
                cv_writer.release()
            except Exception:
                pass
        if (cancelled or not completed) and tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
