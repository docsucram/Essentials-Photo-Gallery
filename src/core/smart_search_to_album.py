"""
Pure-Python converter from ParsedSearchQuery to SmartAlbumDialog rule dicts (v0.30.0).

Zero Qt / UI imports. Maps parsed people, excluded people, places, excluded places,
date/year/relative ranges, ratings, flags, favourites, media types, file size MB
bounds, literal phrases, and visual queries into valid `compile_smart_album_where()`
rule payloads.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.core.query_parser import ParsedSearchQuery
from src.utils.runtime_helpers import safe_fromtimestamp


def _ts_to_ymd(ts: int) -> str:
    dt = safe_fromtimestamp(int(ts), utc=True)
    return dt.strftime("%Y-%m-%d") if dt is not None else ""


def _fmt_mb(num_bytes: int) -> str:
    mb = float(num_bytes) / float(1024 * 1024)
    if abs(mb - round(mb)) < 1e-4:
        return str(int(round(mb)))
    return f"{mb:.2f}".rstrip("0").rstrip(".")


def _suggest_album_name(parsed: ParsedSearchQuery, raw_text: str) -> str:
    cleaned = " ".join((raw_text or parsed.raw_text or "").strip().split())
    if not cleaned:
        return "Smart Search Album"
    if len(cleaned) <= 48:
        return cleaned
    return cleaned[:45].rstrip() + "..."


def parsed_query_to_smart_album_rules(
    parsed: ParsedSearchQuery,
    raw_text: str = "",
) -> tuple[str, dict[str, Any]]:
    """
    Convert a `ParsedSearchQuery` into `(suggested_name, rules_dict)` compatible
    with `SmartAlbumDialog` and `compile_smart_album_where()`.
    """
    rules: list[dict[str, Any]] = []

    # 1. People, Places, Folders, and Tags from tokens (preserving display names & negation)
    seen_people: set[tuple[str, str]] = set()
    seen_places: set[tuple[str, str]] = set()
    seen_folders: set[tuple[str, str]] = set()
    seen_tags: set[tuple[str, str]] = set()
    for tok in parsed.tokens:
        if tok.kind == "dismissed":
            continue
        if tok.kind == "person" and isinstance(tok.value, tuple) and len(tok.value) >= 2:
            op = "excludes" if tok.negated else "includes"
            pname = str(tok.value[1])
            if (op, pname) not in seen_people:
                seen_people.add((op, pname))
                rules.append({"field": "people", "op": op, "value": pname})
        elif tok.kind == "place":
            op = "not_contains" if tok.negated else "contains"
            pl_name = str(tok.display)
            if (op, pl_name) not in seen_places:
                seen_places.add((op, pl_name))
                rules.append({"field": "place", "op": op, "value": pl_name})
        elif tok.kind == "folder" and isinstance(tok.value, tuple) and len(tok.value) >= 2:
            mode, fval = str(tok.value[0]), str(tok.value[1])
            if tok.negated:
                op = "not_equals" if mode == "exact" else "not_contains"
            else:
                op = "equals" if mode == "exact" else "contains"
            if (op, fval) not in seen_folders:
                seen_folders.add((op, fval))
                rules.append({"field": "folder", "op": op, "value": fval})
        elif tok.kind == "tag" and isinstance(tok.value, tuple) and len(tok.value) >= 2:
            op = "excludes" if tok.negated else "includes"
            tname = str(tok.value[1])
            if (op, tname) not in seen_tags:
                seen_tags.add((op, tname))
                rules.append({"field": "tag", "op": op, "value": tname})

    # 2. Dates (year / month / date_from..date_to)
    if parsed.date_year is not None:
        rules.append({"field": "year", "op": "eq", "value": str(parsed.date_year)})
    if parsed.date_month is not None:
        rules.append({"field": "month", "op": "eq", "value": str(parsed.date_month)})
    if parsed.date_from is not None and parsed.date_to is not None:
        d1 = _ts_to_ymd(parsed.date_from)
        d2 = _ts_to_ymd(parsed.date_to)
        if d1 == d2:
            rules.append({"field": "date_taken", "op": "eq", "value": d1})
        else:
            rules.append({"field": "date_taken", "op": "between", "value": f"{d1}..{d2}"})
    elif parsed.date_from is not None:
        rules.append({"field": "date_taken", "op": "gte", "value": _ts_to_ymd(parsed.date_from)})
    elif parsed.date_to is not None:
        rules.append({"field": "date_taken", "op": "lte", "value": _ts_to_ymd(parsed.date_to)})
    for s_md, e_md in getattr(parsed, "month_day_ranges", ()) or ():
        m1, m2 = int(str(s_md).split("-")[0]), int(str(e_md).split("-")[0])
        if m1 == m2:
            rules.append({"field": "month", "op": "eq", "value": str(m1)})

    # 3. Ratings
    if parsed.ratings:
        r_sorted = sorted(set(int(r) for r in parsed.ratings if 0 <= int(r) <= 5))
        if len(r_sorted) == 1:
            rules.append({"field": "rating", "op": "eq", "value": r_sorted[0]})
        elif r_sorted and r_sorted == list(range(r_sorted[0], r_sorted[-1] + 1)):
            lo_r, hi_r = r_sorted[0], r_sorted[-1]
            if hi_r == 5:
                rules.append({"field": "rating", "op": "gte", "value": lo_r})
            elif lo_r == 0:
                rules.append({"field": "rating", "op": "lte", "value": hi_r})
            else:
                rules.append({"field": "rating", "op": "gte", "value": lo_r})
                rules.append({"field": "rating", "op": "lte", "value": hi_r})
        elif r_sorted:
            for rv in range(0, 6):
                if rv not in r_sorted:
                    rules.append({"field": "rating", "op": "neq", "value": rv})
    for er in parsed.exclude_ratings:
        rules.append({"field": "rating", "op": "neq", "value": int(er)})

    # 4. Flags & Favourites
    if parsed.flag_filter == 1:
        rules.append({"field": "flag", "op": "is_flagged", "value": ""})
    elif parsed.flag_filter == -1:
        rules.append({"field": "rejected", "op": "is_rejected", "value": ""})
    elif parsed.flag_filter == 0:
        rules.append({"field": "flag", "op": "is_unflagged", "value": ""})
    for ef in parsed.exclude_flags:
        if int(ef) == -1:
            rules.append({"field": "rejected", "op": "is_not_rejected", "value": ""})

    if parsed.favourites_only:
        rules.append({"field": "favourite", "op": "is_favourite", "value": ""})
    if parsed.exclude_favourites:
        rules.append({"field": "favourite", "op": "is_not_favourite", "value": ""})

    # 5. Media Types & Orientation
    if parsed.media_type:
        rules.append({"field": "media_type", "op": "is", "value": parsed.media_type})
    for emt in parsed.exclude_media_types:
        rules.append({"field": "media_type", "op": "is_not", "value": emt})
    if parsed.orientation_filter in ("landscape", "portrait", "square"):
        rules.append({"field": "orientation", "op": "is", "value": parsed.orientation_filter})
    for eori in parsed.exclude_orientations:
        if eori in ("landscape", "portrait", "square"):
            rules.append({"field": "orientation", "op": "is_not", "value": eori})
    if getattr(parsed, "has_faces", False):
        rules.append({"field": "face_count", "op": "gte", "value": "1"})
    if getattr(parsed, "exclude_has_faces", False):
        rules.append({"field": "face_count", "op": "lte", "value": "0"})

    # 6. File Size (MB)
    if parsed.min_size_bytes is not None and parsed.max_size_bytes is not None:
        rules.append(
            {
                "field": "file_size_mb",
                "op": "between",
                "value": f"{_fmt_mb(parsed.min_size_bytes)}-{_fmt_mb(parsed.max_size_bytes)}",
            }
        )
    elif parsed.min_size_bytes is not None:
        rules.append({"field": "file_size_mb", "op": "gte", "value": _fmt_mb(parsed.min_size_bytes)})
    elif parsed.max_size_bytes is not None:
        rules.append({"field": "file_size_mb", "op": "lte", "value": _fmt_mb(parsed.max_size_bytes)})

    # 7. Exact Literal Phrases
    for ph in parsed.literal_phrases:
        rules.append({"field": "caption_filename", "op": "contains", "value": ph})
    for eph in parsed.exclude_literal_phrases:
        rules.append({"field": "caption_filename", "op": "not_contains", "value": eph})

    # 7b. Lens, Film / Profile & Camera
    for lm in parsed.lens_models:
        if lm.strip():
            rules.append({"field": "lens_model", "op": "equals", "value": lm.strip()})
    for elm in parsed.exclude_lens_models:
        if elm.strip():
            rules.append({"field": "lens_model", "op": "not_contains", "value": elm.strip()})
    for fm in parsed.film_modes:
        if fm.strip():
            rules.append({"field": "film_mode", "op": "equals", "value": fm.strip()})
    for efm in parsed.exclude_film_modes:
        if efm.strip():
            rules.append({"field": "film_mode", "op": "not_contains", "value": efm.strip()})
    for cm in getattr(parsed, "camera_models", ()) or ():
        if cm.strip():
            rules.append({"field": "camera", "op": "contains", "value": cm.strip()})
    for ecm in getattr(parsed, "exclude_camera_models", ()) or ():
        if ecm.strip():
            rules.append({"field": "camera", "op": "not_contains", "value": ecm.strip()})

    # 7c. EXIF & Megapixel numeric bounds
    for field_name, lo_v, hi_v in (
        ("iso", getattr(parsed, "min_iso", None), getattr(parsed, "max_iso", None)),
        ("aperture", getattr(parsed, "min_aperture", None), getattr(parsed, "max_aperture", None)),
        ("focal_length", getattr(parsed, "min_focal_mm", None), getattr(parsed, "max_focal_mm", None)),
        ("megapixels", getattr(parsed, "min_megapixels", None), getattr(parsed, "max_megapixels", None)),
    ):
        if lo_v is not None and hi_v is not None:
            if abs(float(lo_v) - float(hi_v)) < 1e-6:
                rules.append({"field": field_name, "op": "eq", "value": f"{lo_v:g}"})
            else:
                rules.append({"field": field_name, "op": "between", "value": f"{lo_v:g}-{hi_v:g}"})
        elif lo_v is not None:
            rules.append({"field": field_name, "op": "gte", "value": f"{lo_v:g}"})
        elif hi_v is not None:
            rules.append({"field": field_name, "op": "lte", "value": f"{hi_v:g}"})

    # 8. Visual Semantic Subject (+ Negative Visual Exclusions)
    vq = (parsed.visual_query or "").strip()
    if vq:
        rules.append({"field": "semantic_subject", "op": "matches", "value": vq})
    for evq in parsed.exclude_visual_queries:
        if evq.strip():
            rules.append({"field": "semantic_subject", "op": "not_matches", "value": evq.strip()})

    return _suggest_album_name(parsed, raw_text), {"match_mode": "all", "rules": rules}
