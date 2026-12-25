"""
Qt-free, cv2-free Filename Template & Naming Engine for Essentials Photo Gallery.

Shared by Batch Rename (`F2`) and Export to expand categorized metadata tokens,
apply clean-up transforms in deterministic order, validate Windows filenames, and
persist reusable batch rename presets atomically in ``rename_presets.json``.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.utils.paths import get_app_data_dir
from src.utils.runtime_helpers import safe_fromtimestamp

_PRESET_FILENAME = "rename_presets.json"
_STORE_VERSION = 1

_WINDOWS_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_FORBIDDEN_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_EMPTY_SENTINEL = "\x00EPG_EMPTY\x00"
_COLLAPSE_SEPS = ("_", "-", " ")

_VALID_SEQ_STYLES = frozenset({"numbers", "letters_upper", "letters_lower"})
_VALID_INSERT_MODES = frozenset({"none", "prefix", "suffix", "at_pos"})
_VALID_REMOVE_MODES = frozenset({"none", "first_n", "last_n", "range"})
_VALID_SPACE_MODES = frozenset({"keep", "underscore", "hyphen", "remove", "collapse"})
_VALID_CASE_MODES = frozenset({"keep", "lower", "upper", "title", "sentence"})
_VALID_EXT_CASE_MODES = frozenset({"keep", "lower", "upper"})


@dataclass(frozen=True, slots=True)
class NamingRuleSet:
    """Immutable rule set controlling template expansion and filename clean-up transforms."""

    template: str = "{name}"
    seq_start: int = 1
    seq_digits: int = 3
    seq_style: str = "numbers"  # "numbers" | "letters_upper" | "letters_lower"
    reset_seq_per_folder: bool = False
    find_text: str = ""
    replace_text: str = ""
    find_case_sensitive: bool = False
    find_regex: bool = False
    insert_text: str = ""
    insert_mode: str = "none"  # "none" | "prefix" | "suffix" | "at_pos"
    insert_pos: int = 0
    remove_mode: str = "none"  # "none" | "first_n" | "last_n" | "range"
    remove_start: int = 0
    remove_count: int = 0
    strip_chars: str = ""
    space_mode: str = "keep"  # "keep" | "underscore" | "hyphen" | "remove" | "collapse"
    case_mode: str = "keep"  # "keep" | "lower" | "upper" | "title" | "sentence"
    ext_case_mode: str = "keep"  # "keep" | "lower" | "upper"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this rule set to a plain JSON-compatible dictionary."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RenamePreset:
    """Immutable batch rename preset pairing a display name with a ``NamingRuleSet``."""

    id: str
    name: str
    is_builtin: bool
    rules: NamingRuleSet

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "is_builtin": self.is_builtin,
            "rules": self.rules.to_dict(),
        }


# Categorized token catalog consumed by the shared metadata insertion menu.
# Each entry is (category_label, tuple_of_(friendly_label, token_str, export_only)).
METADATA_TOKEN_GROUPS: tuple[tuple[str, tuple[tuple[str, str, bool], ...]], ...] = (
    (
        "File & Sequence",
        (
            ("Original Name", "{name}", False),
            ("Parent Folder", "{folder}", False),
            ("Sequence Number (001)", "{seq}", False),
            ("Sequence Letters (A, B, C)", "{seq_alpha}", False),
            ("File Extension (no dot)", "{ext}", False),
            ("Export Size Tag (1920px)", "{size}", True),
            ("Width (px)", "{w}", False),
            ("Height (px)", "{h}", False),
        ),
    ),
    (
        "Date & Time",
        (
            ("Date (YYYYMMDD)", "{date}", False),
            ("Date ISO (YYYY-MM-DD)", "{date_iso}", False),
            ("Year (2026)", "{YYYY}", False),
            ("Year 2-digit (26)", "{YY}", False),
            ("Month (04)", "{MM}", False),
            ("Month Short (Apr)", "{MMM}", False),
            ("Month Full (April)", "{MMMM}", False),
            ("Day (09)", "{DD}", False),
            ("Hour (14)", "{hours}", False),
            ("Minute (30)", "{mins}", False),
            ("Second (05)", "{secs}", False),
            ("Time (HHMMSS)", "{time}", False),
        ),
    ),
    (
        "Camera & EXIF",
        (
            ("Camera Model", "{camera}", False),
            ("Camera Make", "{make}", False),
            ("Lens Model", "{lens}", False),
            ("ISO (ISO400)", "{iso}", False),
            ("Focal Length (50mm)", "{focal}", False),
            ("Focal 35mm Equiv (50mm)", "{focal35}", False),
            ("Aperture (f2.8)", "{aperture}", False),
            ("Shutter Speed (1-250s)", "{shutter}", False),
            ("Film Mode", "{film}", False),
            ("Rating (1–5)", "{rating}", False),
        ),
    ),
    (
        "Location & Context",
        (
            ("City", "{city}", False),
            ("State / Region", "{state}", False),
            ("Country", "{country}", False),
            ("Location Name", "{location}", False),
            ("Author / Creator", "{author}", False),
        ),
    ),
)

BUILTIN_RENAME_PRESETS: tuple[RenamePreset, ...] = (
    RenamePreset(
        id="orig_seq",
        name="Original Name + Sequence",
        is_builtin=True,
        rules=NamingRuleSet(template="{name}_{seq}", seq_start=1, seq_digits=3),
    ),
    RenamePreset(
        id="date_seq",
        name="Date + Sequence",
        is_builtin=True,
        rules=NamingRuleSet(template="{date}_{seq}", seq_start=1, seq_digits=3),
    ),
    RenamePreset(
        id="date_folder_seq",
        name="Date + Folder + Sequence",
        is_builtin=True,
        rules=NamingRuleSet(template="{date}_{folder}_{seq}", seq_start=1, seq_digits=3),
    ),
    RenamePreset(
        id="date_time_burst",
        name="Date + Time (Burst-Safe)",
        is_builtin=True,
        rules=NamingRuleSet(template="{date}_{time}_{seq}", seq_start=1, seq_digits=2),
    ),
    RenamePreset(
        id="camera_date_seq",
        name="Camera + Date + Sequence",
        is_builtin=True,
        rules=NamingRuleSet(template="{camera}_{date}_{seq}", seq_start=1, seq_digits=3),
    ),
    RenamePreset(
        id="cleanup_spaces_lower",
        name="Clean Up Spaces & Lowercase",
        is_builtin=True,
        rules=NamingRuleSet(
            template="{name}",
            space_mode="underscore",
            case_mode="lower",
            ext_case_mode="lower",
        ),
    ),
)

_BUILTIN_IDS = frozenset(p.id for p in BUILTIN_RENAME_PRESETS)


def validate_windows_filename(filename: str) -> str | None:
    """Return an error string if ``filename`` is invalid on Windows, or ``None`` if valid."""
    if not filename or not filename.strip():
        return "Filename cannot be empty."
    if filename.endswith((" ", ".")):
        return "Filename cannot end with a space or period."
    if _FORBIDDEN_CHARS_RE.search(filename):
        return 'Filename contains invalid characters (\\ / : * ? " < > |).'
    stem = filename.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_STEMS:
        return f"'{stem}' is a reserved Windows device name."
    if len(filename) > 255:
        return "Filename exceeds 255 characters."
    return None


def sanitize_token_value(val: str) -> str:
    """Replace Windows-forbidden characters in a metadata token value."""
    cleaned = _FORBIDDEN_CHARS_RE.sub("_", (val or "").strip())
    return cleaned.rstrip(" .")


def _index_to_alpha(index: int, *, uppercase: bool = True) -> str:
    """Convert a 1-based (or >=0) integer index into spreadsheet-style letters (A, B, ..., Z, AA)."""
    n = max(1, int(index))
    chars: list[str] = []
    base = ord("A") if uppercase else ord("a")
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(base + rem))
    return "".join(reversed(chars))


def _format_focal(value: Any) -> str:
    if value is None or value == "" or value == 0:
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return sanitize_token_value(str(value))
    if f <= 0:
        return ""
    if abs(f - round(f)) < 0.05:
        return f"{int(round(f))}mm"
    return f"{f:.1f}mm"


def _format_aperture(value: Any) -> str:
    if value is None or value == "" or value == 0:
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        s = str(value).strip().lstrip("fF/")
        return f"f{sanitize_token_value(s)}" if s else ""
    if f <= 0:
        return ""
    if abs(f - round(f)) < 0.05:
        return f"f{int(round(f))}"
    return f"f{f:.1f}"


def _format_shutter(value: Any) -> str:
    """Format exposure time into a filesystem-safe string like ``1-250s`` or ``0.5s``."""
    if value is None or value == "" or value == 0:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return ""
        if "/" in raw:
            parts = raw.rstrip("sS").split("/", 1)
            return sanitize_token_value(f"{parts[0].strip()}-{parts[1].strip()}s")
        try:
            sec = float(raw.rstrip("sS"))
        except ValueError:
            return sanitize_token_value(raw)
    else:
        try:
            sec = float(value)
        except (TypeError, ValueError):
            return ""
    if sec <= 0:
        return ""
    if sec < 1.0:
        denom = max(1, int(round(1.0 / sec)))
        return f"1-{denom}s"
    if abs(sec - round(sec)) < 0.05:
        return f"{int(round(sec))}s"
    return f"{sec:.1f}s"


def _format_iso(value: Any) -> str:
    if value is None or value == "" or value == 0:
        return ""
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        s = str(value).strip()
        if not s:
            return ""
        return sanitize_token_value(s if s.upper().startswith("ISO") else f"ISO{s}")
    return f"ISO{n}" if n > 0 else ""


def _resolve_datetime(meta: dict[str, Any]) -> Any:
    ts = meta.get("date_taken") or meta.get("mtime") or 0
    if not ts:
        return None
    try:
        return safe_fromtimestamp(float(ts))
    except (TypeError, ValueError):
        return None


def _build_token_map(
    meta: dict[str, Any],
    *,
    seq_index: int = 0,
    rules: NamingRuleSet,
    size_tag: str = "",
    out_w: int = 0,
    out_h: int = 0,
) -> dict[str, str]:
    filename = str(meta.get("filename") or "")
    folder_path = str(meta.get("folder_path") or "")
    stem = str(meta.get("stem") or (Path(filename).stem if filename else ""))
    ext = str(meta.get("ext") or (Path(filename).suffix if filename else "")).lstrip(".")
    folder_name = str(meta.get("folder_name") or (Path(folder_path).name if folder_path else ""))

    digits = max(1, min(8, int(rules.seq_digits)))
    num_val = max(0, int(rules.seq_start)) + int(seq_index)
    seq_num_str = f"{num_val:0{digits}d}"
    seq_alpha_upper = _index_to_alpha(num_val, uppercase=True)
    seq_alpha_lower = _index_to_alpha(num_val, uppercase=False)
    if rules.seq_style == "letters_upper":
        seq_str = seq_alpha_upper
    elif rules.seq_style == "letters_lower":
        seq_str = seq_alpha_lower
    else:
        seq_str = seq_num_str

    w_val = out_w if out_w > 0 else int(meta.get("width") or 0)
    h_val = out_h if out_h > 0 else int(meta.get("height") or 0)

    dt = _resolve_datetime(meta)
    if dt is not None:
        date_str = dt.strftime("%Y%m%d")
        date_iso = dt.strftime("%Y-%m-%d")
        yyyy = dt.strftime("%Y")
        yy = dt.strftime("%y")
        mm = dt.strftime("%m")
        mmm = dt.strftime("%b")
        mmmm = dt.strftime("%B")
        dd = dt.strftime("%d")
        hours = dt.strftime("%H")
        mins = dt.strftime("%M")
        secs = dt.strftime("%S")
        time_str = dt.strftime("%H%M%S")
    else:
        date_str = date_iso = yyyy = yy = mm = mmm = mmmm = dd = ""
        hours = mins = secs = time_str = ""

    camera = sanitize_token_value(str(meta.get("camera_model") or meta.get("model") or ""))
    make = sanitize_token_value(str(meta.get("camera_make") or meta.get("make") or ""))
    lens = sanitize_token_value(str(meta.get("lens_model") or meta.get("lens") or ""))
    iso = _format_iso(meta.get("iso"))
    focal = _format_focal(meta.get("focal_length"))
    focal35 = _format_focal(meta.get("focal_length_35mm") or meta.get("focal_length"))
    aperture = _format_aperture(meta.get("f_number") or meta.get("aperture"))
    shutter = _format_shutter(meta.get("exposure_time") or meta.get("shutter_speed"))
    film = sanitize_token_value(str(meta.get("film_mode") or ""))
    rating_raw = meta.get("rating")
    try:
        rating_int = int(rating_raw) if rating_raw is not None else 0
    except (TypeError, ValueError):
        rating_int = 0
    rating = str(rating_int) if rating_int > 0 else ""

    city = sanitize_token_value(str(meta.get("location_city") or meta.get("city") or ""))
    state = sanitize_token_value(str(meta.get("location_state") or meta.get("state") or ""))
    country = sanitize_token_value(str(meta.get("location_country") or meta.get("country") or ""))
    location = sanitize_token_value(str(meta.get("location_name") or meta.get("location") or ""))
    author = sanitize_token_value(str(meta.get("author") or ""))

    return {
        "name": stem,
        "stem": stem,
        "folder": sanitize_token_value(folder_name),
        "seq": seq_str,
        "num": seq_str,
        "seq_alpha": seq_alpha_upper,
        "ext": ext,
        "size": sanitize_token_value(size_tag) if size_tag else "",
        "w": str(w_val) if w_val > 0 else "",
        "h": str(h_val) if h_val > 0 else "",
        "date": date_str,
        "date_iso": date_iso,
        "YYYY": yyyy,
        "YY": yy,
        "MM": mm,
        "MMM": mmm,
        "MMMM": mmmm,
        "DD": dd,
        "hours": hours,
        "mins": mins,
        "secs": secs,
        "time": time_str,
        "camera": camera,
        "make": make,
        "lens": lens,
        "iso": iso,
        "focal": focal,
        "focal35": focal35,
        "aperture": aperture,
        "shutter": shutter,
        "film": film,
        "rating": rating,
        "city": city,
        "state": state,
        "country": country,
        "location": location,
        "author": author,
    }


def _expand_template_smart(template: str, token_map: dict[str, str]) -> str:
    """Expand ``{token}`` placeholders and collapse separators orphaned by empty tokens."""
    had_empty = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal had_empty
        key = match.group(1)
        if key not in token_map:
            return match.group(0)
        val = token_map[key]
        if val == "":
            had_empty = True
            return _EMPTY_SENTINEL
        return val

    expanded = _TOKEN_RE.sub(_replace, template)
    if not had_empty:
        return expanded

    # Collapse doubled identical separators directly adjacent to empty tokens.
    for sep in _COLLAPSE_SEPS:
        esc = re.escape(sep)
        # e.g. "_<EMPTY>_" or "__<EMPTY>_" -> "_"
        expanded = re.sub(
            rf"{esc}(?:{_EMPTY_SENTINEL}|{esc})+{esc}",
            sep,
            expanded,
        )
        # Orphaned leading separators before/after empty tokens at start of string.
        expanded = re.sub(
            rf"^(?:{_EMPTY_SENTINEL})+{esc}+",
            "",
            expanded,
        )
        # Orphaned trailing separators before/after empty tokens at end of string.
        expanded = re.sub(
            rf"{esc}+(?:{_EMPTY_SENTINEL})+$",
            "",
            expanded,
        )

    return expanded.replace(_EMPTY_SENTINEL, "")


def validate_rule_regex(rules: NamingRuleSet) -> str | None:
    """Return an error string if ``rules.find_regex`` is enabled with an invalid pattern."""
    if rules.find_regex and rules.find_text:
        try:
            re.compile(rules.find_text, 0 if rules.find_case_sensitive else re.IGNORECASE)
        except re.error as exc:
            return f"Invalid regular expression: {exc}"
    return None


def _apply_find_replace(text: str, rules: NamingRuleSet) -> str:
    if not rules.find_text:
        return text
    if rules.find_regex:
        flags = 0 if rules.find_case_sensitive else re.IGNORECASE
        try:
            return re.sub(rules.find_text, rules.replace_text, text, flags=flags)
        except re.error:
            return text
    if rules.find_case_sensitive:
        return text.replace(rules.find_text, rules.replace_text)
    pattern = re.compile(re.escape(rules.find_text), re.IGNORECASE)
    return pattern.sub(lambda _m: rules.replace_text, text)


def _apply_insert(text: str, rules: NamingRuleSet) -> str:
    if not rules.insert_text or rules.insert_mode == "none":
        return text
    if rules.insert_mode == "prefix":
        return f"{rules.insert_text}{text}"
    if rules.insert_mode == "suffix":
        return f"{text}{rules.insert_text}"
    if rules.insert_mode == "at_pos":
        pos = max(0, min(len(text), int(rules.insert_pos)))
        return f"{text[:pos]}{rules.insert_text}{text[pos:]}"
    return text


def _apply_remove(text: str, rules: NamingRuleSet) -> str:
    count = max(0, int(rules.remove_count))
    if count <= 0 or rules.remove_mode == "none":
        return text
    if rules.remove_mode == "first_n":
        return text[count:]
    if rules.remove_mode == "last_n":
        return text[:-count] if count < len(text) else ""
    if rules.remove_mode == "range":
        start = max(0, int(rules.remove_start))
        return f"{text[:start]}{text[start + count:]}"
    return text


def _apply_space_mode(text: str, space_mode: str) -> str:
    if space_mode == "underscore":
        return re.sub(r" +", "_", text)
    if space_mode == "hyphen":
        return re.sub(r" +", "-", text)
    if space_mode == "remove":
        return text.replace(" ", "")
    if space_mode == "collapse":
        return re.sub(r" +", " ", text)
    return text


def _apply_case_mode(text: str, case_mode: str) -> str:
    if case_mode == "lower":
        return text.lower()
    if case_mode == "upper":
        return text.upper()
    if case_mode == "title":
        return text.title()
    if case_mode == "sentence":
        if not text:
            return text
        lowered = text.lower()
        return lowered[0].upper() + lowered[1:]
    return text


def _apply_ext_case(ext: str, ext_case_mode: str) -> str:
    if ext_case_mode == "lower":
        return ext.lower()
    if ext_case_mode == "upper":
        return ext.upper()
    return ext


def render_filename_stem(
    meta: dict[str, Any],
    rules: NamingRuleSet,
    *,
    seq_index: int = 0,
    size_tag: str = "",
    out_w: int = 0,
    out_h: int = 0,
    sanitize_forbidden: bool = False,
) -> str:
    """
    Render a filename stem using ``rules`` in deterministic order:
    Template expansion -> Find & Replace -> Insert -> Remove -> Strip chars ->
    Space mode -> Case mode -> optional forbidden-char sanitization.
    """
    template = (rules.template or "").strip() or "{name}"
    token_map = _build_token_map(
        meta,
        seq_index=seq_index,
        rules=rules,
        size_tag=size_tag,
        out_w=out_w,
        out_h=out_h,
    )
    out = _expand_template_smart(template, token_map)
    out = _apply_find_replace(out, rules)
    out = _apply_insert(out, rules)
    out = _apply_remove(out, rules)
    if rules.strip_chars:
        out = out.strip(rules.strip_chars)
    out = _apply_space_mode(out, rules.space_mode)
    out = _apply_case_mode(out, rules.case_mode)
    out = out.strip()
    if sanitize_forbidden:
        out = sanitize_token_value(out)
    return out


def render_filename(
    meta: dict[str, Any],
    rules: NamingRuleSet,
    *,
    seq_index: int = 0,
    ext_override: str | None = None,
    size_tag: str = "",
    out_w: int = 0,
    out_h: int = 0,
    sanitize_forbidden: bool = False,
) -> str:
    """Render a complete filename including extension with ``ext_case_mode`` applied."""
    stem = render_filename_stem(
        meta,
        rules,
        seq_index=seq_index,
        size_tag=size_tag,
        out_w=out_w,
        out_h=out_h,
        sanitize_forbidden=sanitize_forbidden,
    )
    raw_ext = ext_override if ext_override is not None else Path(str(meta.get("filename") or "")).suffix
    if raw_ext and not raw_ext.startswith("."):
        raw_ext = f".{raw_ext}"
    ext_out = _apply_ext_case(raw_ext, rules.ext_case_mode)
    return f"{stem}{ext_out}"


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


def _coerce_int(value: Any, default: int, minimum: int = 0, maximum: int = 999999) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, n))


def _rules_from_dict(raw: dict[str, Any]) -> NamingRuleSet:
    seq_style = str(raw.get("seq_style") or "numbers")
    insert_mode = str(raw.get("insert_mode") or "none")
    remove_mode = str(raw.get("remove_mode") or "none")
    space_mode = str(raw.get("space_mode") or "keep")
    case_mode = str(raw.get("case_mode") or "keep")
    ext_case_mode = str(raw.get("ext_case_mode") or "keep")
    return NamingRuleSet(
        template=str(raw.get("template") or "{name}"),
        seq_start=_coerce_int(raw.get("seq_start", 1), 1, minimum=0, maximum=999999),
        seq_digits=_coerce_int(raw.get("seq_digits", 3), 3, minimum=1, maximum=8),
        seq_style=seq_style if seq_style in _VALID_SEQ_STYLES else "numbers",
        reset_seq_per_folder=bool(raw.get("reset_seq_per_folder", False)),
        find_text=str(raw.get("find_text") or ""),
        replace_text=str(raw.get("replace_text") or ""),
        find_case_sensitive=bool(raw.get("find_case_sensitive", False)),
        find_regex=bool(raw.get("find_regex", False)),
        insert_text=str(raw.get("insert_text") or ""),
        insert_mode=insert_mode if insert_mode in _VALID_INSERT_MODES else "none",
        insert_pos=_coerce_int(raw.get("insert_pos", 0), 0, minimum=0, maximum=9999),
        remove_mode=remove_mode if remove_mode in _VALID_REMOVE_MODES else "none",
        remove_start=_coerce_int(raw.get("remove_start", 0), 0, minimum=0, maximum=9999),
        remove_count=_coerce_int(raw.get("remove_count", 0), 0, minimum=0, maximum=9999),
        strip_chars=str(raw.get("strip_chars") or ""),
        space_mode=space_mode if space_mode in _VALID_SPACE_MODES else "keep",
        case_mode=case_mode if case_mode in _VALID_CASE_MODES else "keep",
        ext_case_mode=ext_case_mode if ext_case_mode in _VALID_EXT_CASE_MODES else "keep",
    )


def _preset_from_dict(item: dict[str, Any], *, force_user: bool = True) -> RenamePreset | None:
    name = str(item.get("name") or "").strip()
    if not name:
        return None
    raw_id = str(item.get("id") or "").strip()
    if not raw_id or (force_user and raw_id in _BUILTIN_IDS):
        raw_id = f"{_slugify_id(name)}_{uuid.uuid4().hex[:6]}"
    raw_rules = item.get("rules") if isinstance(item.get("rules"), dict) else item
    return RenamePreset(
        id=raw_id,
        name=name,
        is_builtin=False if force_user else bool(item.get("is_builtin", False)),
        rules=_rules_from_dict(raw_rules),
    )


def _write_presets_atomic(path: Path, presets: list[RenamePreset]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": _STORE_VERSION,
        "presets": [p.to_dict() for p in presets],
    }
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    tmp_path = path.parent / f".__rename_presets_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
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


def load_user_rename_presets(presets_path: Path | str | None = None) -> list[RenamePreset]:
    """Load saved user batch rename presets from disk."""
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
    out: list[RenamePreset] = []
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


def save_user_rename_preset(
    name: str,
    rules: NamingRuleSet,
    *,
    preset_id: str = "",
    presets_path: Path | str | None = None,
) -> RenamePreset:
    """Persist a user batch rename preset atomically, replacing any entry with the same ID or name."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Preset name cannot be empty")
    path = _resolve_presets_path(presets_path)
    presets = load_user_rename_presets(path)

    raw_id = str(preset_id or "").strip()
    if not raw_id or raw_id in _BUILTIN_IDS:
        existing_by_name = next((p for p in presets if p.name.lower() == clean_name.lower()), None)
        raw_id = (
            existing_by_name.id
            if existing_by_name is not None
            else f"{_slugify_id(clean_name)}_{uuid.uuid4().hex[:6]}"
        )

    saved = RenamePreset(id=raw_id, name=clean_name, is_builtin=False, rules=rules)

    updated = False
    new_list: list[RenamePreset] = []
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


def delete_user_rename_preset(
    preset_id: str,
    *,
    presets_path: Path | str | None = None,
) -> bool:
    """Delete a user batch rename preset by ID. Built-in presets cannot be deleted."""
    if not preset_id or preset_id in _BUILTIN_IDS:
        return False
    path = _resolve_presets_path(presets_path)
    presets = load_user_rename_presets(path)
    remaining = [p for p in presets if p.id != preset_id]
    if len(remaining) == len(presets):
        return False
    _write_presets_atomic(path, remaining)
    return True


def get_all_rename_presets(presets_path: Path | str | None = None) -> list[RenamePreset]:
    """Return built-in batch rename presets followed by all saved user presets."""
    return [*BUILTIN_RENAME_PRESETS, *load_user_rename_presets(presets_path)]
