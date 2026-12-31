import datetime
import faulthandler
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from src.utils.paths import get_app_data_dir


_CRASH_TRACE_LOCK = threading.Lock()
_FAULT_LOG_HANDLE: Any = None
_ACTIVE_TRACE_PATHS: dict[int, tuple[str, str]] = {}  # thread_id -> (stage, file_path)
_STARTUP_T0 = time.perf_counter()
_STARTUP_STAGES: dict[str, float] = {}


def get_crash_trace_path(base_dir: Path | str | None = None) -> Path:
    root = Path(base_dir) if base_dir is not None else get_app_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    return root / "active_scan_trace.json"


def record_active_decode(stage: str, file_path: str | Path, base_dir: Path | str | None = None) -> None:
    """
    Writes a lightweight crash-recovery breadcrumb before risky native C-extension decodes
    (rawpy, OpenCV, pillow-heif, ONNX). If the process hard-crashes (SIGSEGV / Access Violation),
    the next startup can report the exact culprit file and offer to skip it.
    """
    if "PYTEST_CURRENT_TEST" in os.environ and base_dir is None:
        return
    tid = threading.get_ident()
    path_str = str(file_path)
    with _CRASH_TRACE_LOCK:
        _ACTIVE_TRACE_PATHS[tid] = (stage, path_str)
        try:
            trace_file = get_crash_trace_path(base_dir)
            payload = {
                "pid": os.getpid(),
                "stage": stage,
                "file_path": path_str,
                "timestamp": int(time.time()),
            }
            trace_file.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass


def clear_active_decode(base_dir: Path | str | None = None) -> None:
    """Clears the current thread's active decode breadcrumb once native decoding finishes safely."""
    if "PYTEST_CURRENT_TEST" in os.environ and base_dir is None:
        return
    tid = threading.get_ident()
    with _CRASH_TRACE_LOCK:
        _ACTIVE_TRACE_PATHS.pop(tid, None)
        if _ACTIVE_TRACE_PATHS:
            # Another worker thread still has an active decode; leave its entry recorded
            stage, path_str = next(iter(_ACTIVE_TRACE_PATHS.values()))
            try:
                trace_file = get_crash_trace_path(base_dir)
                trace_file.write_text(
                    json.dumps(
                        {
                            "pid": os.getpid(),
                            "stage": stage,
                            "file_path": path_str,
                            "timestamp": int(time.time()),
                        }
                    ),
                    encoding="utf-8",
                )
            except Exception:
                pass
            return
        try:
            trace_file = get_crash_trace_path(base_dir)
            if trace_file.exists():
                trace_file.unlink(missing_ok=True)
        except Exception:
            pass


def read_stale_crash_trace(base_dir: Path | str | None = None) -> dict[str, Any] | None:
    """
    Returns crash-trace metadata if a previous run terminated unexpectedly mid-decode
    (different PID than the current process), or None if clean.
    """
    try:
        trace_file = get_crash_trace_path(base_dir)
        if not trace_file.is_file():
            return None
        data = json.loads(trace_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("file_path"):
            return None
        if int(data.get("pid") or -1) == os.getpid():
            return None
        return data
    except Exception:
        return None


def clear_stale_crash_trace(base_dir: Path | str | None = None) -> None:
    """Removes any stale crash-recovery trace file after prompting or recovery."""
    try:
        trace_file = get_crash_trace_path(base_dir)
        if trace_file.exists():
            trace_file.unlink(missing_ok=True)
    except Exception:
        pass


def mark_startup_stage(stage: str) -> float:
    """Records and returns elapsed milliseconds since process start for a named startup stage."""
    elapsed_ms = round((time.perf_counter() - _STARTUP_T0) * 1000.0, 2)
    if stage not in _STARTUP_STAGES:
        _STARTUP_STAGES[stage] = elapsed_ms
    return _STARTUP_STAGES[stage]


def record_startup_timing(stage: str) -> float:
    """Zero-overhead alias that records elapsed milliseconds from process start for `stage`."""
    return mark_startup_stage(stage)


def get_startup_timings() -> dict[str, float]:
    """Returns a copy of recorded startup stage timestamps (in ms)."""
    return dict(_STARTUP_STAGES)


def flush_startup_timings_log(
    *,
    theme: str = "",
    icon_pack: str = "",
    catalog_db_path: Path | str | None = None,
    log_dir: Path | str | None = None,
) -> None:
    """Writes a compact startup timing table to logs/startup_timings.log (keeps last 10 runs)."""
    if "PYTEST_CURRENT_TEST" in os.environ and log_dir is None:
        return
    try:
        target_dir = Path(log_dir) if log_dir is not None else _get_log_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        log_file = target_dir / "startup_timings.log"

        mode = "frozen" if getattr(sys, "frozen", False) else "dev"
        db_size_str = "n/a"
        if catalog_db_path is not None:
            try:
                p = Path(catalog_db_path)
                if p.is_file():
                    db_size_str = f"{p.stat().st_size / (1024.0 * 1024.0):.2f} MB"
            except OSError:
                pass

        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        stages = list(_STARTUP_STAGES.items())
        total_ms = stages[-1][1] if stages else 0.0
        header = (
            f"=== Startup Run {ts} | mode={mode} | theme={theme or 'unknown'} "
            f"| icons={icon_pack or 'unknown'} | catalog_db={db_size_str} | total={total_ms:.2f} ms ==="
        )
        lines = [
            header,
            f"{'Stage':<30} {'Elapsed (ms)':>14} {'Delta (ms)':>12}",
            "-" * 58,
        ]
        prev_ms = 0.0
        for stage, elapsed_ms in stages:
            delta_ms = max(0.0, elapsed_ms - prev_ms)
            lines.append(f"{stage:<30} {elapsed_ms:>14.2f} {delta_ms:>12.2f}")
            prev_ms = elapsed_ms
        lines.append("")
        new_block = "\n".join(lines) + "\n"

        existing_blocks: list[str] = []
        if log_file.is_file():
            content = log_file.read_text(encoding="utf-8", errors="replace")
            marker = "=== Startup Run "
            parts = content.split(marker)
            existing_blocks = [marker + part for part in parts[1:] if part.strip()]
        kept = (existing_blocks + [new_block])[-10:]
        log_file.write_text("".join(kept), encoding="utf-8")
    except Exception:
        pass


def _get_log_dir() -> Path:
    """Returns a writable directory for application logs."""
    local_logs = Path("logs")
    try:
        local_logs.mkdir(parents=True, exist_ok=True)
        t = local_logs / ".w"
        t.touch()
        t.unlink()
        return local_logs
    except (PermissionError, OSError):
        p = get_app_data_dir() / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p


def log_scan_error(
    worker_name: str,
    file_path: str | Path,
    error: Exception | str,
    *,
    log_dir: Path | str | None = None,
) -> None:
    """
    Appends broken or corrupted media file details to logs/scan_errors.log.
    No-op under pytest unless an explicit `log_dir` is provided.
    Safe against I/O exceptions and creates the logs directory if it does not exist.
    """
    if "PYTEST_CURRENT_TEST" in os.environ and log_dir is None:
        return
    try:
        target_dir = Path(log_dir) if log_dir is not None else _get_log_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        log_file = target_dir / "scan_errors.log"
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{worker_name}] Error processing '{file_path}': {error}\n")
    except Exception:
        pass


def install_global_crash_logger(log_dir: Path | str | None = None) -> None:
    """
    Installs a sys.excepthook crash handler that logs uncaught exceptions
    and full tracebacks to logs/crash.log without terminating the GUI thread.
    """
    target_dir = Path(log_dir) if log_dir else _get_log_dir()
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    crash_file = target_dir / "crash.log"

    if "PYTEST_CURRENT_TEST" not in os.environ:
        global _FAULT_LOG_HANDLE
        try:
            _FAULT_LOG_HANDLE = open(crash_file, "a", encoding="utf-8")
            faulthandler.enable(file=_FAULT_LOG_HANDLE, all_threads=True)
        except Exception:
            pass

    def _crash_handler(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        entry = f"[{ts}] UNCAUGHT EXCEPTION:\n{tb_text}\n{'=' * 70}\n"
        try:
            with open(crash_file, "a", encoding="utf-8") as f:
                f.write(entry)
        except Exception:
            pass
        sys.stderr.write(entry)
        sys.stderr.flush()

    sys.excepthook = _crash_handler


