"""
Lazy, thread-safe ExifTool v13.x `-stay_open` service and optional add-on manager.

Zero-boot-cost design:
- `resolve_exiftool_path()` and `is_available()` never spawn a subprocess.
- The persistent `exiftool -stay_open True` process starts lazily on the first
  background metadata read and auto-shuts down after 180 seconds of inactivity.
- Cloud-only OneDrive placeholders (`is_cloud_only_stat`) are skipped before
  invoking ExifTool.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from src.utils.paths import get_app_data_dir, is_cloud_only_stat

logger = logging.getLogger(__name__)

EXIFTOOL_CUSTOM_PATH_KEY = "exiftool/custom_path"
IDLE_SHUTDOWN_SECONDS = 180.0
DEFAULT_COMMAND_TIMEOUT = 8.0

EXIFTOOL_WRITABLE_EXTS: frozenset[str] = frozenset(
    {
        ".heic",
        ".heif",
        ".avif",
        ".jxl",
        ".tif",
        ".tiff",
        ".dng",
        ".mp4",
        ".mov",
        ".m4v",
    }
)

_ENTHUSIAST_TAGS = (
    "-LensID",
    "-LensModel",
    "-Lens",
    "-FocalLengthIn35mmFormat",
    "-FilmMode",
    "-PictureStyle",
    "-CreativeStyle",
    "-PictureControlName",
    "-Saturation",
    "-ShutterCount",
    "-ImageCount",
    "-ExposureCount",
    "-ShutterCount2",
)

_BINARY_VALUE_PREFIX = "(Binary data"
_NUMERIC_ONLY_RE = re.compile(r"^[\d\s.\-/,xX]+$")
_FLOAT_PREFIX_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def get_addon_exiftool_dir() -> Path:
    """Return the app-managed add-on directory `<app_data>/tools/exiftool`."""
    return get_app_data_dir() / "tools" / "exiftool"


def get_addon_exiftool_exe() -> Path:
    """Return the expected app-managed `exiftool.exe` path."""
    return get_addon_exiftool_dir() / "exiftool.exe"


EXIFTOOL_ENABLED_KEY = "exiftool/enabled"


def is_exiftool_enabled() -> bool:
    """Return True if the user has enabled ExifTool integration (default True)."""
    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        return bool(s.value(EXIFTOOL_ENABLED_KEY, True, type=bool))
    except Exception:
        return True


def set_exiftool_enabled(enabled: bool) -> None:
    """Enable or disable ExifTool without removing the executable."""
    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        s.setValue(EXIFTOOL_ENABLED_KEY, bool(enabled))
        s.sync()
    except Exception:
        pass
    if not enabled:
        try:
            get_exiftool_service().shutdown()
        except Exception:
            pass


def get_custom_exiftool_path() -> str:
    """Read the user-configured custom ExifTool executable path from QSettings."""
    try:
        from PySide6.QtCore import QSettings

        raw = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(EXIFTOOL_CUSTOM_PATH_KEY, "")
        return str(raw or "").strip()
    except Exception:
        return ""


_UNSET = object()
_CACHED_EXIFTOOL_PATH: Any = _UNSET


def invalidate_exiftool_path_cache() -> None:
    """Clears the cached resolved ExifTool path and version string."""
    global _CACHED_EXIFTOOL_PATH
    _CACHED_EXIFTOOL_PATH = _UNSET
    svc = _SERVICE_INSTANCE
    if svc is not None:
        svc._version_cache = None


def set_custom_exiftool_path(path: Path | str | None) -> None:
    """Persist or clear `exiftool/custom_path` in QSettings."""
    from PySide6.QtCore import QSettings

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    if path is None or not str(path).strip():
        settings.remove(EXIFTOOL_CUSTOM_PATH_KEY)
    else:
        settings.setValue(EXIFTOOL_CUSTOM_PATH_KEY, str(Path(path)))
    settings.sync()
    invalidate_exiftool_path_cache()


def resolve_exiftool_path() -> Path | None:
    """
    Resolve ExifTool executable path without spawning any subprocess:
      1. Explicit `QSettings("exiftool/custom_path")` (if valid file).
      2. App-managed add-on `<app_data>/tools/exiftool/exiftool.exe`.
      3. System `PATH` via `shutil.which("exiftool")`.
    Cached in memory until invalidated by set/download/uninstall.
    """
    global _CACHED_EXIFTOOL_PATH
    if _CACHED_EXIFTOOL_PATH is not _UNSET:
        return _CACHED_EXIFTOOL_PATH

    resolved: Path | None = None
    custom_raw = get_custom_exiftool_path()
    if custom_raw:
        p = Path(custom_raw)
        try:
            if p.is_file():
                resolved = p
        except OSError:
            pass

    if resolved is None:
        addon_exe = get_addon_exiftool_exe()
        try:
            if addon_exe.is_file():
                resolved = addon_exe
        except OSError:
            pass

    if resolved is None:
        which_hit = shutil.which("exiftool")
        if which_hit:
            p = Path(which_hit)
            try:
                if p.is_file():
                    resolved = p
            except OSError:
                pass

    _CACHED_EXIFTOOL_PATH = resolved
    return resolved


def get_exiftool_source() -> str | None:
    """
    Return the active ExifTool install source without spawning a subprocess:
    `"custom"`, `"addon"`, `"path"`, or `None`.
    """
    custom_raw = get_custom_exiftool_path()
    if custom_raw:
        try:
            if Path(custom_raw).is_file():
                return "custom"
        except OSError:
            pass

    try:
        if get_addon_exiftool_exe().is_file():
            return "addon"
    except OSError:
        pass

    which_hit = shutil.which("exiftool")
    if which_hit:
        try:
            if Path(which_hit).is_file():
                return "path"
        except OSError:
            pass

    return None


def _is_cloud_or_missing(filepath: Path | str) -> bool:
    """Return True if file does not exist or is a Windows cloud-only placeholder."""
    p = Path(filepath)
    try:
        st = os.stat(p, follow_symlinks=False)
    except OSError:
        return True
    if is_cloud_only_stat(st):
        return True
    return not p.is_file()


def _strip_group(key: str) -> str:
    return key.split(":", 1)[1] if ":" in key else key


def _format_tag_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, (list, tuple)):
        parts = [str(x).strip() for x in val if x is not None and str(x).strip()]
        return ", ".join(parts)
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False)
    return str(val).strip()


def _pick_lens_model(raw: dict[str, Any]) -> str | None:
    """Prefer human-readable `LensID` over blank or numeric-only `LensModel`."""
    vals: dict[str, str] = {}
    for k, v in raw.items():
        short = _strip_group(k)
        txt = _format_tag_value(v)
        if txt and txt.lower() not in ("unknown", "none", "-", "n/a"):
            vals[short] = txt

    lens_id = vals.get("LensID", "")
    lens_model = vals.get("LensModel", "")
    lens_generic = vals.get("Lens", "")

    if lens_id and not lens_id.lower().startswith("unknown") and not _NUMERIC_ONLY_RE.match(lens_id):
        return lens_id
    if lens_model and not _NUMERIC_ONLY_RE.match(lens_model):
        return lens_model
    if lens_generic and not _NUMERIC_ONLY_RE.match(lens_generic):
        return lens_generic
    return lens_id or lens_model or lens_generic or None


def _parse_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    m = _FLOAT_PREFIX_RE.search(str(val))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _parse_int(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float):
        return int(val)
    s = str(val).strip()
    if not s:
        return None
    m = re.search(r"\d+", s)
    if not m:
        return None
    try:
        return int(m.group(0))
    except ValueError:
        return None


def _pick_film_mode(raw: dict[str, Any]) -> str | None:
    vals: dict[str, str] = {}
    for k, v in raw.items():
        short = _strip_group(k)
        txt = _format_tag_value(v)
        if txt and txt.lower() not in ("none", "-", "n/a", "off", "0"):
            vals[short] = txt
    for key in ("FilmMode", "PictureStyle", "CreativeStyle", "PictureControlName"):
        if key in vals:
            return vals[key]
    sat = vals.get("Saturation", "")
    if sat and any(tok in sat.lower() for tok in ("acros", "b&w", "monochrome")):
        return sat
    return None


def _pick_shutter_count(raw: dict[str, Any]) -> int | None:
    vals: dict[str, Any] = {}
    for k, v in raw.items():
        vals[_strip_group(k)] = v
    for key in ("ShutterCount", "ImageCount", "ExposureCount", "ShutterCount2"):
        if key in vals:
            parsed = _parse_int(vals[key])
            if parsed is not None and parsed >= 0:
                return parsed
    return None


class ExifToolService:
    """Thread-safe lazy ExifTool `-stay_open` service with 180s idle auto-shutdown."""

    def __init__(
        self,
        idle_seconds: float = IDLE_SHUTDOWN_SECONDS,
        command_timeout: float = DEFAULT_COMMAND_TIMEOUT,
    ) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._proc_exe: Path | None = None
        self._cmd_seq = 0
        self._idle_seconds = float(idle_seconds)
        self._command_timeout = float(command_timeout)
        self._idle_timer: threading.Timer | None = None
        self._stdout_queue: queue.Queue[bytes | None] | None = None
        self._reader_thread: threading.Thread | None = None
        self._version_cache: tuple[str, int, str] | None = None

    @staticmethod
    def resolve_exiftool_path() -> Path | None:
        return resolve_exiftool_path()

    @staticmethod
    def is_available() -> bool:
        if not is_exiftool_enabled():
            return False
        return resolve_exiftool_path() is not None

    def _cancel_idle_timer_locked(self) -> None:
        if self._idle_timer is not None:
            try:
                self._idle_timer.cancel()
            except Exception:
                pass
            self._idle_timer = None

    def _arm_idle_timer_locked(self) -> None:
        self._cancel_idle_timer_locked()
        if self._idle_seconds <= 0:
            return
        timer = threading.Timer(self._idle_seconds, self.shutdown)
        timer.daemon = True
        timer.name = "ExifToolIdleShutdown"
        timer.start()
        self._idle_timer = timer

    def _ensure_process_locked(self, exe: Path) -> subprocess.Popen[bytes]:
        if (
            self._proc is not None
            and self._proc.poll() is None
            and self._proc_exe == exe
        ):
            return self._proc

        self._terminate_process_locked()

        cmd = [
            str(exe),
            "-stay_open",
            "True",
            "-@",
            "-",
            "-common_args",
            "-charset",
            "filename=utf8",
            "-charset",
            "iptc=utf8",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            creationflags=creationflags,
        )
        out_queue: queue.Queue[bytes | None] = queue.Queue()

        def _pump_stdout(stream: Any, q: queue.Queue[bytes | None]) -> None:
            try:
                while True:
                    line = stream.readline()
                    if not line:
                        break
                    q.put(line)
            except Exception:
                pass
            finally:
                q.put(None)

        reader = threading.Thread(
            target=_pump_stdout,
            args=(proc.stdout, out_queue),
            daemon=True,
            name="ExifToolStdoutReader",
        )
        reader.start()

        self._proc = proc
        self._proc_exe = exe
        self._stdout_queue = out_queue
        self._reader_thread = reader
        return self._proc

    def _terminate_process_locked(self) -> None:
        self._cancel_idle_timer_locked()
        proc = self._proc
        self._proc = None
        self._proc_exe = None
        self._stdout_queue = None
        self._reader_thread = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if proc.stdin is not None:
                    try:
                        proc.stdin.write(b"-stay_open\nFalse\n")
                        proc.stdin.flush()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        finally:
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def shutdown(self) -> None:
        """Cleanly stop the persistent ExifTool process if running."""
        with self._lock:
            self._terminate_process_locked()

    def _execute_locked(
        self,
        exe: Path,
        args: list[str],
        timeout: float | None = None,
    ) -> str:
        """Send a UTF-8 command block with numeric `-execute<seq>` and read until `{ready<seq>}`."""
        eff_timeout = self._command_timeout if timeout is None else float(timeout)
        last_exc: Exception | None = None
        for attempt in range(2):
            proc = self._ensure_process_locked(exe)
            out_q = self._stdout_queue
            self._cmd_seq += 1
            seq = self._cmd_seq
            sentinel = f"{{ready{seq}}}".encode("utf-8")

            payload_lines = [*args, f"-execute{seq}"]
            payload = ("\n".join(payload_lines) + "\n").encode("utf-8")

            try:
                assert proc.stdin is not None
                assert out_q is not None
                proc.stdin.write(payload)
                proc.stdin.flush()

                chunks: list[bytes] = []
                while True:
                    try:
                        line = out_q.get(timeout=eff_timeout)
                    except queue.Empty as exc:
                        raise TimeoutError(
                            f"ExifTool timed out after {eff_timeout:.1f}s waiting for {sentinel.decode()}"
                        ) from exc
                    if line is None:
                        raise EOFError("ExifTool process exited unexpectedly")
                    if line.strip() == sentinel or sentinel in line:
                        before = line.split(sentinel, 1)[0]
                        if before:
                            chunks.append(before)
                        break
                    chunks.append(line)

                self._arm_idle_timer_locked()
                return b"".join(chunks).decode("utf-8", errors="replace")
            except TimeoutError as exc:
                logger.warning("ExifTool command timed out: %s", exc)
                self._terminate_process_locked()
                raise
            except Exception as exc:
                last_exc = exc
                logger.debug("ExifTool execute attempt %d failed: %s", attempt + 1, exc)
                self._terminate_process_locked()

        if last_exc is not None:
            raise last_exc
        return ""

    def run_command(self, args: list[str]) -> str:
        """Execute an arbitrary ExifTool argument list via the lazy `-stay_open` daemon."""
        exe = self.resolve_exiftool_path()
        if exe is None:
            raise FileNotFoundError("ExifTool executable not found")
        with self._lock:
            return self._execute_locked(exe, args)

    def get_version(self) -> str | None:
        """
        Return the ExifTool version string (cached by executable path & mtime).
        Intended to be called off the GUI thread (e.g. Options Add-ons probe).
        """
        exe = self.resolve_exiftool_path()
        if exe is None:
            return None
        try:
            mtime_ns = exe.stat().st_mtime_ns
        except OSError:
            return None

        cached = self._version_cache
        if cached is not None and cached[0] == str(exe) and cached[1] == mtime_ns:
            return cached[2]

        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            out = subprocess.check_output(
                [str(exe), "-ver"],
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                timeout=5.0,
            )
            ver = out.decode("utf-8", errors="replace").strip()
            if ver:
                self._version_cache = (str(exe), mtime_ns, ver)
                return ver
        except Exception as exc:
            logger.debug("ExifTool -ver probe failed: %s", exc)
        return None

    def read_enthusiast_summary(self, filepath: Path | str) -> dict[str, Any] | None:
        """
        Single fast JSON call (`-j -G1 -s`) fetching targeted enthusiast tags.
        Returns normalized keys (`lens_model`, `focal_length_35mm`, `film_mode`,
        `shutter_count`) or `None` if unavailable / cloud-only.
        """
        if _is_cloud_or_missing(filepath):
            return None
        exe = self.resolve_exiftool_path()
        if exe is None:
            return None

        args = ["-j", "-G1", "-s", *_ENTHUSIAST_TAGS, str(filepath)]
        try:
            with self._lock:
                raw_text = self._execute_locked(exe, args)
        except Exception as exc:
            logger.debug("read_enthusiast_summary failed for %s: %s", filepath, exc)
            return None

        if not raw_text.strip():
            return None
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
            return None

        row = parsed[0]
        fl35_raw = next(
            (v for k, v in row.items() if _strip_group(k) == "FocalLengthIn35mmFormat"),
            None,
        )
        return {
            "lens_model": _pick_lens_model(row),
            "focal_length_35mm": _parse_float(fl35_raw),
            "film_mode": _pick_film_mode(row),
            "shutter_count": _pick_shutter_count(row),
        }

    def read_all_metadata(self, filepath: Path | str) -> dict[str, list[tuple[str, str]]]:
        """
        Single `-j -G1 -s` call grouping all non-binary tags by group
        (`EXIF`, `MakerNotes`, `XMP`, `IPTC`, `QuickTime`, `Composite`, `File`, etc.).
        Returns `{}` for cloud-only or unavailable files.
        """
        if _is_cloud_or_missing(filepath):
            return {}
        exe = self.resolve_exiftool_path()
        if exe is None:
            return {}

        args = ["-j", "-G1", "-s", str(filepath)]
        try:
            with self._lock:
                raw_text = self._execute_locked(exe, args)
        except Exception as exc:
            logger.debug("read_all_metadata failed for %s: %s", filepath, exc)
            return {}

        if not raw_text.strip():
            return {}
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            return {}
        if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
            return {}

        grouped: dict[str, list[tuple[str, str]]] = {}
        for full_key, raw_val in parsed[0].items():
            if full_key == "SourceFile":
                continue
            val_str = _format_tag_value(raw_val)
            if not val_str or val_str.startswith(_BINARY_VALUE_PREFIX):
                continue
            if ":" in full_key:
                group, tag_name = full_key.split(":", 1)
            else:
                group, tag_name = "Other", full_key
            grouped.setdefault(group, []).append((tag_name, val_str))

        return grouped

    def read_video_metadata(self, filepath: Path | str) -> dict[str, Any] | None:
        """
        Read timezone-aware creation date and decimal GPS coordinates from a video
        using `-j -G1 -s -n`. Preserves camera local wall-clock time as naive UTC
        calendar seconds matching `media_metadata.py`.
        """
        if _is_cloud_or_missing(filepath):
            return None
        exe = self.resolve_exiftool_path()
        if exe is None:
            return None

        args = [
            "-j",
            "-G1",
            "-s",
            "-n",
            "-Keys:CreationDate",
            "-QuickTime:CreationDate",
            "-QuickTime:CreateDate",
            "-Composite:GPSLatitude",
            "-Composite:GPSLongitude",
            "-QuickTime:GPSCoordinates",
            "-QuickTime:Make",
            "-QuickTime:Model",
            "-Keys:Make",
            "-Keys:Model",
            "-UserData:Make",
            "-UserData:Model",
            "-EXIF:Make",
            "-EXIF:Model",
            "-QuickTime:AndroidManufacturer",
            "-QuickTime:AndroidModel",
            str(filepath),
        ]
        try:
            with self._lock:
                raw_text = self._execute_locked(exe, args)
        except Exception as exc:
            logger.debug("read_video_metadata failed for %s: %s", filepath, exc)
            return None

        if not raw_text.strip():
            return None
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
            return None

        row = parsed[0]
        date_taken: int | None = None
        for key in ("Keys:CreationDate", "QuickTime:CreationDate", "QuickTime:CreateDate"):
            raw_dt = row.get(key)
            if raw_dt:
                ts = _parse_local_capture_timestamp(str(raw_dt))
                if ts is not None:
                    date_taken = ts
                    break

        lat = _parse_float(row.get("Composite:GPSLatitude"))
        lon = _parse_float(row.get("Composite:GPSLongitude"))
        if (lat is None or lon is None) and row.get("QuickTime:GPSCoordinates"):
            coords = re.findall(r"[-+]?\d+(?:\.\d+)?", str(row["QuickTime:GPSCoordinates"]))
            if len(coords) >= 2:
                try:
                    lat = float(coords[0])
                    lon = float(coords[1])
                except ValueError:
                    pass

        if lat is not None and (lat == 0.0 and lon == 0.0):
            lat = None
            lon = None

        camera_make: str | None = None
        for key in (
            "QuickTime:Make",
            "Keys:Make",
            "UserData:Make",
            "EXIF:Make",
            "QuickTime:AndroidManufacturer",
        ):
            val = str(row.get(key) or "").strip()
            if val:
                camera_make = val
                break

        camera_model: str | None = None
        for key in (
            "QuickTime:Model",
            "Keys:Model",
            "UserData:Model",
            "EXIF:Model",
            "QuickTime:AndroidModel",
        ):
            val = str(row.get(key) or "").strip()
            if val:
                camera_model = val
                break

        return {
            "date_taken": date_taken,
            "lat": lat,
            "lon": lon,
            "camera_make": camera_make,
            "camera_model": camera_model,
        }

    def write_metadata(
        self,
        filepath: str | Path,
        metadata: dict[str, Any],
        *,
        preserve_mtime: bool = False,
        is_video: bool = False,
    ) -> bool:
        """
        Safely embed metadata in-file via ExifTool `-stay_open` with `-overwrite_original`.
        Skips cloud-only OneDrive placeholders. Never creates `.xmp` sidecars.
        """
        if _is_cloud_or_missing(filepath):
            return False
        exe = self.resolve_exiftool_path()
        if exe is None:
            return False

        p = Path(filepath)
        suffix = p.suffix.lower()
        video_flag = bool(is_video) or suffix in {".mp4", ".mov", ".m4v"}

        args: list[str] = ["-overwrite_original"]
        if preserve_mtime:
            args.append("-P")

        # Ratings (write -1 for Rejected when unrated, clear when un-rejected and rating == 0)
        raw_rating = int(metadata.get("rating") or 0)
        is_rejected = bool(metadata.get("is_rejected")) or raw_rating == -1
        rating = max(0, min(5, raw_rating)) if raw_rating > 0 else 0
        if rating > 0:
            pct = {1: 1, 2: 25, 3: 50, 4: 75, 5: 99}.get(rating, 0)
            args.append(f"-XMP-xmp:Rating={rating}")
            args.append(f"-XMP-microsoft:RatingPercent={pct}")
            if video_flag:
                args.append(f"-QuickTime:Rating={rating}")
        elif is_rejected:
            args.append("-XMP-xmp:Rating=-1")
            args.append("-XMP-microsoft:RatingPercent=")
            if video_flag:
                args.append("-QuickTime:Rating=")
        else:
            args.append("-XMP-xmp:Rating=")
            args.append("-XMP-microsoft:RatingPercent=")
            if video_flag:
                args.append("-QuickTime:Rating=")

        # Caption (write to dc:Description only; never overwrite an existing distinct dc:Title)
        if "caption" in metadata:
            cap = str(metadata.get("caption") or "").strip()
            args.append(f"-XMP-dc:Description={cap}")

        # Author
        author = str(metadata.get("author") or "").strip()
        if author:
            args.append(f"-XMP-dc:Creator={author}")

        # Hierarchical Tags
        args.extend(
            [
                "-XMP-dc:Subject=",
                "-XMP-lr:HierarchicalSubject=",
                "-XMP-digiKam:TagsList=",
                "-XMP-microsoft:LastKeywordXMP=",
            ]
        )
        hier_list: list[str] = []
        raw_hier = metadata.get("hierarchical_tags")
        if isinstance(raw_hier, list):
            for h in raw_hier:
                hs = str(h or "").strip()
                if hs:
                    hier_list.append(hs)
        if not hier_list:
            for t in metadata.get("tags") or ():
                if isinstance(t, dict):
                    fp_tag = str(t.get("full_path") or t.get("name") or "").strip()
                else:
                    fp_tag = str(t or "").strip()
                if fp_tag:
                    hier_list.append(fp_tag)

        seen_leaves: set[str] = set()
        for path_str in hier_list:
            parts = [seg.strip() for seg in path_str.replace("|", "/").split("/") if seg.strip()]
            if not parts:
                continue
            leaf = parts[-1]
            if leaf.lower() not in seen_leaves:
                seen_leaves.add(leaf.lower())
                args.append(f"-XMP-dc:Subject+={leaf}")
            pipe_path = "|".join(parts)
            slash_path = "/".join(parts)
            args.append(f"-XMP-lr:HierarchicalSubject+={pipe_path}")
            args.append(f"-XMP-digiKam:TagsList+={slash_path}")
            args.append(f"-XMP-microsoft:LastKeywordXMP+={slash_path}")

        # GPS & Location
        lat = metadata.get("lat")
        lon = metadata.get("lon")
        if lat is not None and lon is not None:
            lat_f = float(lat)
            lon_f = float(lon)
            if video_flag:
                args.append(f"-QuickTime:GPSCoordinates={lat_f}, {lon_f}")
                args.append(f"-XMP:GPSLatitude={lat_f}")
                args.append(f"-XMP:GPSLongitude={lon_f}")
            else:
                args.append(f"-EXIF:GPSLatitude={abs(lat_f)}")
                args.append(f"-EXIF:GPSLatitudeRef={'N' if lat_f >= 0 else 'S'}")
                args.append(f"-EXIF:GPSLongitude={abs(lon_f)}")
                args.append(f"-EXIF:GPSLongitudeRef={'E' if lon_f >= 0 else 'W'}")
                args.append(f"-XMP:GPSLatitude={lat_f}")
                args.append(f"-XMP:GPSLongitude={lon_f}")

        for loc_key, xmp_tag in (
            ("location_city", "XMP-photoshop:City"),
            ("location_state", "XMP-photoshop:State"),
            ("location_country", "XMP-photoshop:Country"),
        ):
            loc_val = str(metadata.get(loc_key) or "").strip()
            if loc_val:
                args.append(f"-{xmp_tag}={loc_val}")

        # Date Taken (only if explicitly changed)
        if metadata.get("date_taken_changed") and metadata.get("date_taken"):
            from src.utils.runtime_helpers import safe_fromtimestamp

            dt = safe_fromtimestamp(int(metadata["date_taken"]), utc=True)
            if dt is not None:
                dt_str = dt.strftime("%Y:%m:%d %H:%M:%S")
                args.append(f"-EXIF:DateTimeOriginal={dt_str}")
                args.append(f"-XMP:CreateDate={dt_str}")
                if video_flag:
                    args.append(f"-QuickTime:CreateDate={dt_str}")

        # Confirmed People (still images only, state = 1)
        if not video_flag and "people" in metadata:
            confirmed = [
                p
                for p in (metadata.get("people") or ())
                if int(p.get("state", 1)) == 1
                and not p.get("is_unconfirmed")
                and str(p.get("person_name") or p.get("name") or "").strip()
            ]
            if confirmed:
                args.extend(
                    [
                        "-XMP-mwg-rs:RegionName=",
                        "-XMP-mwg-rs:RegionType=",
                        "-XMP-mwg-rs:RegionAreaX=",
                        "-XMP-mwg-rs:RegionAreaY=",
                        "-XMP-mwg-rs:RegionAreaW=",
                        "-XMP-mwg-rs:RegionAreaH=",
                        "-XMP-mwg-rs:RegionAreaUnit=",
                    ]
                )
                disp_w = int(metadata.get("width") or 0)
                disp_h = int(metadata.get("height") or 0)
                if disp_w > 0 and disp_h > 0:
                    args.append(f"-XMP-mwg-rs:RegionAppliedToDimensionsW={disp_w}")
                    args.append(f"-XMP-mwg-rs:RegionAppliedToDimensionsH={disp_h}")
                    args.append("-XMP-mwg-rs:RegionAppliedToDimensionsUnit=pixel")
                for p in confirmed:
                    pname = str(p.get("person_name") or p.get("name") or "").strip()
                    if "rect" in p and isinstance(p["rect"], (tuple, list)) and len(p["rect"]) == 4:
                        rx, ry, rw, rh = (float(v) for v in p["rect"])
                    else:
                        rx = float(p.get("rect_x") or 0.0)
                        ry = float(p.get("rect_y") or 0.0)
                        rw = float(p.get("rect_w") or 0.0)
                        rh = float(p.get("rect_h") or 0.0)
                    cx = rx + rw * 0.5
                    cy = ry + rh * 0.5
                    args.append(f"-XMP-mwg-rs:RegionName+={pname}")
                    args.append("-XMP-mwg-rs:RegionType+=Face")
                    args.append(f"-XMP-mwg-rs:RegionAreaX+={cx:.6f}")
                    args.append(f"-XMP-mwg-rs:RegionAreaY+={cy:.6f}")
                    args.append(f"-XMP-mwg-rs:RegionAreaW+={rw:.6f}")
                    args.append(f"-XMP-mwg-rs:RegionAreaH+={rh:.6f}")
                    args.append("-XMP-mwg-rs:RegionAreaUnit+=normalized")
            else:
                args.append("-XMP-mwg-rs:RegionInfo=")

        args.append(str(p))
        try:
            with self._lock:
                out = self._execute_locked(exe, args)
        except Exception as exc:
            logger.warning("ExifTool write_metadata failed for %s: %s", filepath, exc)
            return False

        if "Error:" in out or "0 image files updated" in out:
            logger.warning("ExifTool write_metadata reported error for %s: %s", filepath, out.strip())
            return False
        return "image files updated" in out or "1 files updated" in out


def _parse_local_capture_timestamp(raw_str: str) -> int | None:
    """
    Parse an ISO/ExifTool timestamp (e.g. '2025:06:14 19:30:00+02:00') preserving
    the camera's local wall-clock time as naive UTC calendar seconds.
    """
    from datetime import datetime, timezone

    s = raw_str.strip()
    if not s or s.startswith("0000"):
        return None
    m = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})[T\s](\d{2}):(\d{2}):(\d{2})", s)
    if not m:
        return None
    try:
        y, mo, d, hh, mm, ss = (int(g) for g in m.groups())
        if y < 1970:
            return None
        return int(datetime(y, mo, d, hh, mm, ss, tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: ExifToolService | None = None


def get_exiftool_service() -> ExifToolService:
    """Return the process-wide singleton `ExifToolService`."""
    global _SERVICE_INSTANCE
    if _SERVICE_INSTANCE is None:
        with _SERVICE_LOCK:
            if _SERVICE_INSTANCE is None:
                _SERVICE_INSTANCE = ExifToolService()
    return _SERVICE_INSTANCE


_EXIFTOOL_USER_AGENT = "EssentialsPhotoGallery/0.29 (Windows)"
_PINNED_EXIFTOOL_VERSION = "13.68"
_PINNED_EXIFTOOL_SHA256 = "5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf"


def _extract_sha256_for_filename(text: str, filename: str) -> str | None:
    """Extract 64-hex SHA-256 for `filename` from OpenSSL (`SHA256(f) = hex`) or sha256sum (`hex  f`) text."""
    escaped = re.escape(filename)
    m = re.search(rf"SHA256\(\s*{escaped}\s*\)\s*=\s*([0-9a-fA-F]{{64}})", text)
    if m:
        return m.group(1).lower()
    m = re.search(rf"([0-9a-fA-F]{{64}})\s+\*?{escaped}\b", text)
    if m:
        return m.group(1).lower()
    return None


def resolve_latest_exiftool_release(timeout: float = 10.0) -> tuple[str, str, str | None]:
    """
    Resolve the latest ExifTool Windows 64-bit release `(version, download_url, expected_sha256)`.
    Falls back to pinned `13.68` + known SHA-256 if `exiftool.org/ver.txt` is unreachable.
    """
    version = ""
    try:
        req = urllib.request.Request(
            "https://exiftool.org/ver.txt",
            headers={"User-Agent": _EXIFTOOL_USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read(64).decode("utf-8", errors="ignore").strip()
            m = re.search(r"\d+\.\d+", txt)
            if m:
                version = m.group(0)
    except Exception:
        pass

    if not version:
        v = _PINNED_EXIFTOOL_VERSION
        return (
            v,
            f"https://sourceforge.net/projects/exiftool/files/exiftool-{v}_64.zip/download",
            _PINNED_EXIFTOOL_SHA256,
        )

    filename = f"exiftool-{version}_64.zip"
    download_url = f"https://sourceforge.net/projects/exiftool/files/{filename}/download"
    expected_sha256: str | None = None

    for checksum_url in (
        "https://exiftool.org/checksums.txt",
        f"https://sourceforge.net/projects/exiftool/files/checksums-{version}.txt/download",
    ):
        try:
            req = urllib.request.Request(
                checksum_url,
                headers={"User-Agent": _EXIFTOOL_USER_AGENT},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(262_144).decode("utf-8", errors="ignore")
                sha = _extract_sha256_for_filename(body, filename)
                if sha:
                    expected_sha256 = sha
                    break
        except Exception:
            continue

    if expected_sha256 is None and version == _PINNED_EXIFTOOL_VERSION:
        expected_sha256 = _PINNED_EXIFTOOL_SHA256

    return version, download_url, expected_sha256


def download_exiftool_addon(
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
    status_cb: Callable[[str], None] | None = None,
    error_out: dict[str, str] | None = None,
) -> Path | None:
    """
    Download and atomically install the official Windows 64-bit ExifTool v13.x
    add-on into `<app_data>/tools/exiftool/exiftool.exe` (with `exiftool_files/`).
    """
    from src.utils.downloader import download_file_resumable

    invalidate_exiftool_path_cache()

    target_dir = get_addon_exiftool_dir()
    tools_root = target_dir.parent
    tools_root.mkdir(parents=True, exist_ok=True)
    zip_dest = tools_root / "exiftool_addon.zip"

    try:
        if status_cb:
            status_cb("Checking latest ExifTool v13.x release...")
        version, url, expected_sha256 = resolve_latest_exiftool_release()

        if status_cb:
            status_cb(f"Downloading ExifTool v{version} (64-bit)...")
        download_file_resumable(
            url,
            zip_dest,
            expected_sha256=expected_sha256,
            min_bytes=100_000,
            progress_cb=progress_cb,
            status_cb=status_cb,
            cancel_cb=cancel_cb,
            user_agent=_EXIFTOOL_USER_AGENT,
        )

        if cancel_cb and cancel_cb():
            if error_out is not None:
                error_out["cancelled"] = "1"
            return None

        if not zipfile.is_zipfile(zip_dest):
            raise ValueError("Downloaded ExifTool archive is not a valid ZIP file")

        if status_cb:
            status_cb("Extracting ExifTool...")

        get_exiftool_service().shutdown()

        staging_dir = Path(tempfile.mkdtemp(prefix="exiftool_stage_", dir=str(tools_root)))
        try:
            with zipfile.ZipFile(zip_dest, "r") as zf:
                zf.extractall(staging_dir)

            # Locate exiftool(-k).exe or exiftool.exe inside staging_dir
            exe_src: Path | None = None
            for cand_name in ("exiftool(-k).exe", "exiftool.exe"):
                hits = list(staging_dir.rglob(cand_name))
                if hits:
                    exe_src = hits[0]
                    break
            if exe_src is None:
                raise FileNotFoundError("exiftool.exe not found inside downloaded archive")

            src_root = exe_src.parent
            staged_out = staging_dir / "ready"
            staged_out.mkdir(parents=True, exist_ok=True)
            shutil.copy2(exe_src, staged_out / "exiftool.exe")

            files_src = src_root / "exiftool_files"
            if files_src.is_dir():
                shutil.copytree(files_src, staged_out / "exiftool_files", dirs_exist_ok=True)

            backup_dir = tools_root / "exiftool_old"
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
            if target_dir.exists():
                target_dir.replace(backup_dir)
            staged_out.replace(target_dir)
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

        try:
            zip_dest.unlink(missing_ok=True)
        except OSError:
            pass

        invalidate_exiftool_path_cache()
        final_exe = get_addon_exiftool_exe()
        return final_exe if final_exe.is_file() else None
    except InterruptedError:
        if error_out is not None:
            error_out["cancelled"] = "1"
        return None
    except Exception as exc:
        logger.warning("ExifTool add-on download failed: %s", exc)
        if error_out is not None:
            error_out["message"] = str(exc)
        return None


def uninstall_exiftool_addon() -> bool:
    """Remove the app-managed `<app_data>/tools/exiftool/` installation."""
    get_exiftool_service().shutdown()
    invalidate_exiftool_path_cache()
    target_dir = get_addon_exiftool_dir()
    if not target_dir.exists():
        return False
    try:
        shutil.rmtree(target_dir)
        return True
    except Exception as exc:
        logger.warning("Failed to remove ExifTool add-on: %s", exc)
        return False


def update_exiftool_enrichment_db(
    engine: Any,
    media_id: int,
    lens_model: str | None = None,
    focal_length_35mm: float | None = None,
    film_mode: str | None = None,
    shutter_count: int | None = None,
    *,
    date_taken: int | None = None,
    lat: float | None = None,
    lon: float | None = None,
    location_name: str | None = None,
    location_country: str | None = None,
    location_state: str | None = None,
    location_city: str | None = None,
    camera_make: str | None = None,
    camera_model: str | None = None,
) -> None:
    """
    Persist ExifTool enthusiast/video enrichment fields for a single media row.
    Updates only non-null enriched fields (preserving existing non-empty
    lens_model unless the new LensID is richer/non-numeric), sets
    exiftool_enriched = 1, and NEVER sets metadata_dirty = 1.
    """
    conn = engine.catalog_conn()
    row = conn.execute(
        "SELECT lens_model, focal_length_35mm, film_mode, shutter_count, lat, lon, location_name, camera_make, camera_model FROM media WHERE id = ?;",
        (int(media_id),),
    ).fetchone()
    if row is None:
        return

    updates: list[str] = ["exiftool_enriched = 1"]
    params: list[Any] = []

    new_lens = str(lens_model).strip() if lens_model else ""
    if new_lens:
        old_lens = str(row["lens_model"] or "").strip()
        old_is_numeric = bool(old_lens and _NUMERIC_ONLY_RE.match(old_lens))
        new_is_non_numeric = not bool(_NUMERIC_ONLY_RE.match(new_lens))
        if not old_lens or (new_is_non_numeric and (old_is_numeric or len(new_lens) > len(old_lens))):
            updates.append("lens_model = ?")
            params.append(new_lens)

    if focal_length_35mm is not None:
        updates.append("focal_length_35mm = ?")
        params.append(float(focal_length_35mm))

    new_film = str(film_mode).strip() if film_mode else ""
    if new_film:
        updates.append("film_mode = ?")
        params.append(new_film)

    if shutter_count is not None:
        updates.append("shutter_count = ?")
        params.append(int(shutter_count))

    if date_taken is not None:
        updates.append("date_taken = ?")
        params.append(int(date_taken))

    if lat is not None and lon is not None and (row["lat"] is None or row["lon"] is None):
        updates.append("lat = ?")
        params.append(float(lat))
        updates.append("lon = ?")
        params.append(float(lon))

    if location_name and not str(row["location_name"] or "").strip():
        updates.append("location_name = ?")
        params.append(str(location_name).strip())
        if location_country:
            updates.append("location_country = ?")
            params.append(str(location_country).strip())
        if location_state:
            updates.append("location_state = ?")
            params.append(str(location_state).strip())
        if location_city:
            updates.append("location_city = ?")
            params.append(str(location_city).strip())

    new_make = str(camera_make).strip() if camera_make else ""
    if new_make and not str(row["camera_make"] or "").strip():
        updates.append("camera_make = ?")
        params.append(new_make)

    new_model = str(camera_model).strip() if camera_model else ""
    if new_model and not str(row["camera_model"] or "").strip():
        updates.append("camera_model = ?")
        params.append(new_model)

    params.append(int(media_id))
    with engine.write_lock:
        conn.execute(f"UPDATE media SET {', '.join(updates)} WHERE id = ?;", params)
        conn.commit()
