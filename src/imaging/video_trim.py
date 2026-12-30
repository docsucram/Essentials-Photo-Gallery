"""
Qt-Free, cv2-Free Lossless Video Trim Engine.

Provides shared FFmpeg discovery, pure timeline formatting and output-path
helpers, FFmpeg stream-copy command construction, and atomic non-destructive
trim execution with cooperative cancellation and OneDrive cloud-only safety.
"""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from src.utils.paths import is_cloud_only_stat

MIN_TRIM_SPAN_MS = 250

_FASTSTART_EXTS = frozenset({".mp4", ".mov", ".m4v"})
_KNOWN_VIDEO_EXTS = frozenset(
    {
        ".mp4",
        ".mov",
        ".m4v",
        ".mkv",
        ".avi",
        ".webm",
        ".wmv",
        ".mts",
        ".m2ts",
        ".ts",
        ".3gp",
        ".flv",
        ".mpg",
        ".mpeg",
        ".ogv",
    }
)


class VideoTrimCancelled(RuntimeError):
    """Raised when a running lossless video trim is cancelled cooperatively."""


def find_ffmpeg_executable() -> str | None:
    """Locate an FFmpeg executable (bundled frozen binary, PATH, or imageio-ffmpeg)."""
    exe_names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)
    if getattr(sys, "frozen", False):
        search_roots: list[Path] = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            search_roots.append(Path(meipass))
        search_roots.append(Path(sys.executable).resolve().parent)
        for root in search_roots:
            for name in exe_names:
                cand = root / name
                if cand.is_file():
                    return str(cand)

    exe = shutil.which("ffmpeg")
    if exe:
        return exe

    try:
        import imageio_ffmpeg  # type: ignore

        found = imageio_ffmpeg.get_ffmpeg_exe()
        if found and Path(found).is_file():
            return str(found)
    except Exception:
        pass
    return None


def format_trim_time(ms: int) -> str:
    """Format milliseconds as ``MM:SS.d`` under 1 hour or ``H:MM:SS.d`` at 1 hour+."""
    total_tenths = int(round(max(0, int(ms)) / 100.0))
    total_sec, tenths = divmod(total_tenths, 10)
    total_min, secs = divmod(total_sec, 60)
    hours, mins = divmod(total_min, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}.{tenths}"
    return f"{mins:02d}:{secs:02d}.{tenths}"


def format_trim_duration(span_ms: int) -> str:
    """Format a clip length cleanly as ``14.5 s`` under 1 minute or ``MM:SS.d`` above."""
    clamped = max(0, int(span_ms))
    if clamped < 60_000:
        return f"{clamped / 1000.0:.1f} s"
    return format_trim_time(clamped)


def build_trim_output_path(
    src_path: Path | str,
    output_dir: Path | str | None = None,
) -> Path:
    """Return a collision-safe ``<stem>_trimmed<ext>`` path preserving known video containers."""
    src = Path(src_path)
    out_dir = Path(output_dir) if output_dir is not None else src.parent
    ext = src.suffix if src.suffix.lower() in _KNOWN_VIDEO_EXTS else ".mp4"
    cand = out_dir / f"{src.stem}_trimmed{ext}"
    idx = 2
    while cand.exists():
        cand = out_dir / f"{src.stem}_trimmed_{idx}{ext}"
        idx += 1
    return cand


def _validate_trim_range(start_ms: int, end_ms: int) -> tuple[int, int]:
    start = int(start_ms)
    end = int(end_ms)
    if start < 0:
        raise ValueError("Trim start time cannot be negative.")
    if end <= start:
        raise ValueError("Trim end time must be greater than start time.")
    if (end - start) < MIN_TRIM_SPAN_MS:
        raise ValueError(f"Trim clip must be at least {MIN_TRIM_SPAN_MS} ms long.")
    return start, end


def _paths_refer_to_same_file(path_a: Path, path_b: Path) -> bool:
    norm_a = os.path.normcase(os.path.abspath(str(path_a)))
    norm_b = os.path.normcase(os.path.abspath(str(path_b)))
    if norm_a == norm_b:
        return True
    try:
        return path_a.resolve(strict=False) == path_b.resolve(strict=False)
    except OSError:
        return False


def build_ffmpeg_trim_command(
    ffmpeg_exe: str,
    src_path: Path | str,
    out_path: Path | str,
    start_ms: int,
    end_ms: int,
) -> list[str]:
    """Build a fast stream-copy FFmpeg trim command without re-encoding."""
    start, end = _validate_trim_range(start_ms, end_ms)
    src = Path(src_path)
    dst = Path(out_path)
    cmd = [
        str(ffmpeg_exe),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start / 1000.0:.3f}",
        "-i",
        str(src),
        "-t",
        f"{(end - start) / 1000.0:.3f}",
        "-map",
        "0:v?",
        "-map",
        "0:a?",
        "-c",
        "copy",
        "-map_metadata",
        "0",
        "-avoid_negative_ts",
        "make_zero",
    ]
    if dst.suffix.lower() in _FASTSTART_EXTS:
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(dst))
    return cmd


def _terminate_process(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=1.5)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=1.0)
    except Exception:
        pass


def trim_video_lossless(
    src_path: Path | str,
    output_path: Path | str,
    start_ms: int,
    end_ms: int,
    *,
    ffmpeg_exe: str | None = None,
    cancel_cb: Callable[[], bool] | None = None,
    poll_interval_s: float = 0.05,
) -> Path:
    """
    Losslessly stream-copy ``[start_ms, end_ms]`` from ``src_path`` to ``output_path``.

    Writes to a sibling temporary file inside ``output_path.parent`` and commits
    atomically via ``os.replace()``. Never overwrites ``src_path`` and refuses
    to touch cloud-only placeholder files.
    """
    start, end = _validate_trim_range(start_ms, end_ms)
    src = Path(src_path)
    dst = Path(output_path)

    if _paths_refer_to_same_file(src, dst):
        raise ValueError("Output path cannot overwrite the original video file.")

    try:
        st = os.stat(src)
    except OSError as exc:
        raise FileNotFoundError(f"Source video could not be accessed: {src}") from exc

    if not stat.S_ISREG(st.st_mode):
        raise FileNotFoundError(f"Source video is not a regular file: {src}")

    if is_cloud_only_stat(st):
        raise RuntimeError(
            "This video is stored online only. Download it locally before trimming."
        )

    if cancel_cb is not None and cancel_cb():
        raise VideoTrimCancelled("Video trim cancelled.")

    exe = ffmpeg_exe or find_ffmpeg_executable()
    if not exe:
        raise RuntimeError(
            "FFmpeg was not found. Install FFmpeg or add it to PATH to save lossless trimmed videos."
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    ext = dst.suffix if dst.suffix else ".mp4"
    tmp_path = dst.parent / f"{dst.stem}.epg_trim_{secrets.token_hex(6)}{ext}"
    cmd = build_ffmpeg_trim_command(exe, src, tmp_path, start, end)

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc: subprocess.Popen[bytes] | None = None
    stderr_bytes = b""
    poll_s = max(0.01, float(poll_interval_s))

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        while True:
            if cancel_cb is not None and cancel_cb():
                _terminate_process(proc)
                raise VideoTrimCancelled("Video trim cancelled.")
            try:
                _stdout, stderr_bytes = proc.communicate(timeout=poll_s)
                break
            except subprocess.TimeoutExpired:
                continue

        if proc.returncode != 0:
            err_text = stderr_bytes.decode("utf-8", errors="replace").strip()
            if len(err_text) > 400:
                err_text = err_text[-400:]
            detail = f": {err_text}" if err_text else "."
            raise RuntimeError(f"FFmpeg failed to trim video (exit {proc.returncode}){detail}")

        if not tmp_path.is_file() or tmp_path.stat().st_size <= 0:
            raise RuntimeError("FFmpeg produced an empty output file.")

        os.replace(tmp_path, dst)
        return dst
    except VideoTrimCancelled:
        raise
    except RuntimeError:
        raise
    except OSError as exc:
        raise RuntimeError(f"Failed to trim video: {exc}") from exc
    finally:
        if proc is not None and proc.poll() is None:
            _terminate_process(proc)
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
