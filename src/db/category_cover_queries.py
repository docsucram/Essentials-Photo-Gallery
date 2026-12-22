"""
Qt-free and cv2-free category aggregation & cover-candidate queries for CategoryGridView.

Supports three browseable visual hierarchies:
- Places (Country -> State/County -> City)
- Cameras (Manufacturer -> Model)
- Subjects (All populated built-in & custom semantic concepts grouped by category)

All queries reuse timeline_queries visibility rules (is_missing = 0, no live companions,
stack heads only, excluded folders hidden, private folders hidden unless include_private=True)
and cover-ranking conventions.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from src.core.screenshot_detector import screenshot_doc_sql_clause

NO_CAMERA_LABEL = "No Camera Recorded"
NO_CAMERA_KEY = "__NO_CAMERA__"

_EFF_TS = "COALESCE(m.date_taken, m.mtime, 0)"

_UK_COUNTRY_NAMES = {"united kingdom", "gb", "uk"}
_UK_STATE_MAP = {
    "ENG": "England",
    "ENGLAND": "England",
    "WLS": "Wales",
    "WALES": "Wales",
    "SCT": "Scotland",
    "SCOTLAND": "Scotland",
    "NIR": "Northern Ireland",
    "NORTHERN IRELAND": "Northern Ireland",
}

# Ordered (substring_or_prefix_lower, canonical_brand) checks for EXIF camera_make.
_MAKE_RULES: tuple[tuple[str, str], ...] = (
    ("canon", "Canon"),
    ("nikon", "Nikon"),
    ("fujifilm", "Fujifilm"),
    ("fuji", "Fujifilm"),
    ("sony", "Sony"),
    ("apple", "Apple"),
    ("olympus", "OM System / Olympus"),
    ("om digital", "OM System / Olympus"),
    ("om system", "OM System / Olympus"),
    ("panasonic", "Panasonic"),
    ("lumix", "Panasonic"),
    ("leica", "Leica"),
    ("samsung", "Samsung"),
    ("google", "Google"),
    ("ricoh", "Ricoh / Pentax"),
    ("pentax", "Ricoh / Pentax"),
    ("hasselblad", "Hasselblad"),
    ("sigma", "Sigma"),
    ("gopro", "GoPro"),
    ("dji", "DJI"),
    ("oneplus", "OnePlus"),
    ("xiaomi", "Xiaomi"),
    ("redmi", "Xiaomi"),
    ("huawei", "Huawei"),
    ("honor", "Honor"),
    ("motorola", "Motorola"),
    ("nokia", "Nokia"),
    ("lg electronics", "LG"),
    ("htc", "HTC"),
    ("kodak", "Kodak"),
    ("casio", "Casio"),
    ("konica", "Konica Minolta"),
    ("minolta", "Konica Minolta"),
    ("epson", "Epson"),
    ("insta360", "Insta360"),
    ("oppo", "OPPO"),
    ("vivo", "vivo"),
    ("realme", "realme"),
    ("asus", "ASUS"),
    ("blackmagic", "Blackmagic Design"),
    ("phase one", "Phase One"),
)

# Model-prefix inference when EXIF camera_make is blank.
_MODEL_PREFIX_RULES: tuple[tuple[str, str], ...] = (
    ("iphone", "Apple"),
    ("ipad", "Apple"),
    ("pixel", "Google"),
    ("sm-", "Samsung"),
    ("galaxy", "Samsung"),
    ("gt-i", "Samsung"),
    ("eos", "Canon"),
    ("powershot", "Canon"),
    ("ixus", "Canon"),
    ("nikon", "Nikon"),
    ("coolpix", "Nikon"),
    ("x-t", "Fujifilm"),
    ("x-pro", "Fujifilm"),
    ("x-e", "Fujifilm"),
    ("x-h", "Fujifilm"),
    ("x-s", "Fujifilm"),
    ("x100", "Fujifilm"),
    ("gfx", "Fujifilm"),
    ("ilce-", "Sony"),
    ("ilca-", "Sony"),
    ("dsc-", "Sony"),
    ("nex-", "Sony"),
    ("dc-", "Panasonic"),
    ("dmc-", "Panasonic"),
    ("e-m", "OM System / Olympus"),
    ("om-1", "OM System / Olympus"),
    ("om-5", "OM System / Olympus"),
    ("tg-", "OM System / Olympus"),
    ("gr ii", "Ricoh / Pentax"),
    ("gr iii", "Ricoh / Pentax"),
    ("pentax", "Ricoh / Pentax"),
    ("hero", "GoPro"),
    ("mavic", "DJI"),
    ("fc", "DJI"),
    ("leica", "Leica"),
    ("q2", "Leica"),
    ("q3", "Leica"),
)


def _visibility_where(*, include_private: bool = False) -> str:
    """Shared catalog visibility predicate matching timeline_queries.py."""
    private_clause = "" if include_private else "AND COALESCE(f.is_private, 0) = 0\n"
    return (
        "m.is_missing = 0\n"
        "AND m.live_companion_for_id IS NULL\n"
        "AND (m.stack_parent_id IS NULL OR m.stack_parent_id = m.id)\n"
        "AND COALESCE(f.monitor_mode, 'always') != 'excluded'\n"
        f"{private_clause}"
    )


def _excluded_folder_ids(conn: Any, *, include_private: bool = False) -> list[int]:
    if include_private:
        rows = conn.execute(
            "SELECT id FROM folders WHERE COALESCE(monitor_mode, 'always') = 'excluded';"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM folders WHERE COALESCE(monitor_mode, 'always') = 'excluded' "
            "OR COALESCE(is_private, 0) != 0;"
        ).fetchall()
    return [int(r[0]) for r in rows if r[0] is not None]


def normalize_place_parts(
    country_raw: str | None,
    state_raw: str | None,
    city_raw: str | None,
) -> tuple[str, str, str]:
    """Normalizes (country, state, city) matching CatalogRepository.get_places_hierarchy()."""
    country = (country_raw or "").strip()
    state = (state_raw or "").strip()
    city = (city_raw or "").strip()
    if country.lower() in _UK_COUNTRY_NAMES:
        mapped = _UK_STATE_MAP.get(state.upper())
        if mapped:
            state = mapped
    if state.isdigit():
        state = ""
    return country, state, city


def normalize_camera_manufacturer(camera_make: str | None, camera_model: str | None) -> str:
    """Collapses EXIF make variants into clean brand names, or infers from model prefix."""
    make = (camera_make or "").strip()
    model = (camera_model or "").strip()
    if not make and not model:
        return NO_CAMERA_LABEL

    make_l = make.lower()
    if make_l:
        for token, canonical in _MAKE_RULES:
            if token in make_l:
                return canonical

    model_l = model.lower()
    if model_l:
        for token, canonical in _MAKE_RULES:
            if model_l.startswith(token):
                return canonical
        for prefix, canonical in _MODEL_PREFIX_RULES:
            if model_l.startswith(prefix):
                return canonical

    if make:
        first = make.split()[0].strip(",.")
        if first:
            return first if any(c.islower() for c in first) and not first.isupper() else first.title()
    first_m = model.split()[0].strip(",.") if model else ""
    return first_m.title() if first_m else NO_CAMERA_LABEL


def _normalized_cam_model(camera_make: str | None, camera_model: str | None) -> str:
    """Matches CatalogRepository.query_camera_counts() camera name normalization."""
    mk = (camera_make or "").strip()
    md = (camera_model or "").strip()
    if not mk and not md:
        return NO_CAMERA_KEY
    if mk and md and not md.lower().startswith(mk.lower()):
        return f"{mk} {md}"
    return md or mk


def _rank_cover_rows(
    conn: Any,
    bucket_rows: dict[str, list[tuple[Any, ...]]],
    *,
    per_bucket_limit: int,
) -> dict[str, list[int]]:
    """Applies exact screenshot demotion and non-rejected preference over small probe sets."""
    limit = max(1, int(per_bucket_limit))
    all_probe_ids: list[int] = []
    for rows in bucket_rows.values():
        for r in rows:
            if r[0] is not None:
                all_probe_ids.append(int(r[0]))

    scr_ids: set[int] = set()
    if all_probe_ids:
        scr_clause = screenshot_doc_sql_clause("m")
        unique_probe = list(dict.fromkeys(all_probe_ids))
        for i in range(0, len(unique_probe), 900):
            chunk = unique_probe[i : i + 900]
            ph = ",".join("?" for _ in chunk)
            for (mid,) in conn.execute(
                f"SELECT m.id FROM media m WHERE m.id IN ({ph}) AND ({scr_clause});",
                chunk,
            ).fetchall():
                scr_ids.add(int(mid))

    result: dict[str, list[int]] = {}
    for key, rows in bucket_rows.items():
        ranked = sorted(
            rows,
            key=lambda r: (
                int(r[1] or 0),
                1 if int(r[0]) in scr_ids else 0,
                int(r[3] or 0),
                -int(r[4] or 0),
                -int(r[5] or 0),
                -int(r[6] or 0),
                -(float(r[7] or 0) / 1000.0 if float(r[7] or 0) > 100000000000 else float(r[7] or 0)),
            ),
        )[:limit]
        items = [(int(r[0]), int(r[1] or 0)) for r in ranked if r[0] is not None]
        non_rej = [mid for mid, rej in items if rej == 0]
        result[key] = non_rej if non_rej else [mid for mid, _ in items]
    return result


def _cover_order_sql() -> str:
    return (
        "COALESCE(m.is_rejected, 0) ASC,\n"
        "CASE WHEN COALESCE(m.doc_override, 0) IN (1, 2) THEN 1 ELSE 0 END ASC,\n"
        "COALESCE(m.is_video, 0) ASC,\n"
        "COALESCE(m.is_favourite, 0) DESC,\n"
        "COALESCE(m.rating, 0) DESC,\n"
        "COALESCE(m.flag, 0) DESC,\n"
        f"{_EFF_TS} DESC"
    )


def _cover_select_cols() -> str:
    return (
        "m.id AS media_id, COALESCE(m.is_rejected, 0) AS is_rej, "
        "CASE WHEN COALESCE(m.doc_override, 0) IN (1, 2) THEN 1 ELSE 0 END AS is_doc_ovr, "
        "COALESCE(m.is_video, 0) AS is_vid, COALESCE(m.is_favourite, 0) AS is_fav, "
        "COALESCE(m.rating, 0) AS rating, COALESCE(m.flag, 0) AS flag, "
        f"{_EFF_TS} AS dt"
    )


# ---------------------------------------------------------------------------
# Places (Country -> State -> City)
# ---------------------------------------------------------------------------

def get_place_buckets(
    repo: Any,
    *,
    country: str | None = None,
    state: str | None = None,
    include_private: bool = False,
) -> list[dict[str, Any]]:
    """
    Aggregates visible geotagged media into place buckets:
    - country=None: Level 0 countries sorted by count DESC, name ASC.
    - country set, state=None: Level 1 states/counties (skips straight to cities if all states blank).
    - country & state set: Level 2 cities under (country, state).
    """
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    sql = (
        "SELECT m.location_country, m.location_state, m.location_city, COUNT(*) AS cnt "
        "FROM media m JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        "AND (COALESCE(TRIM(m.location_country), '') != '' "
        "OR COALESCE(TRIM(m.location_state), '') != '' "
        "OR COALESCE(TRIM(m.location_city), '') != '') "
        "GROUP BY m.location_country, m.location_state, m.location_city;"
    )
    rows = conn.execute(sql).fetchall()

    normalized_rows: list[tuple[str, str, str, int]] = []
    for c_raw, s_raw, ci_raw, cnt_raw in rows:
        c, s, ci = normalize_place_parts(c_raw, s_raw, ci_raw)
        if not c and not s and not ci:
            continue
        normalized_rows.append((c, s, ci, int(cnt_raw)))

    if country is None:
        counts: dict[str, int] = defaultdict(int)
        children: dict[str, set[str]] = defaultdict(set)
        for c, s, ci, cnt in normalized_rows:
            if not c:
                continue
            counts[c] += cnt
            child_name = s or ci
            if child_name:
                children[c].add(child_name)
        out = [
            {
                "key": c,
                "label": c,
                "count": cnt,
                "child_count": len(children.get(c, ())),
                "level": "country",
                "country": c,
                "state": "",
                "city": "",
            }
            for c, cnt in counts.items()
            if cnt > 0
        ]
        out.sort(key=lambda b: (-b["count"], b["label"].lower()))
        return out

    target_country = country.strip()
    country_rows = [r for r in normalized_rows if r[0].lower() == target_country.lower()]
    if not country_rows:
        return []

    if state is None:
        has_any_state = any(bool(s) for _c, s, _ci, _cnt in country_rows)
        if not has_any_state:
            city_counts: dict[str, int] = defaultdict(int)
            for _c, _s, ci, cnt in country_rows:
                if ci:
                    city_counts[ci] += cnt
            out = [
                {
                    "key": ci,
                    "label": ci,
                    "count": cnt,
                    "child_count": 0,
                    "level": "city",
                    "country": target_country,
                    "state": "",
                    "city": ci,
                }
                for ci, cnt in city_counts.items()
                if cnt > 0
            ]
            out.sort(key=lambda b: (-b["count"], b["label"].lower()))
            return out

        state_counts: dict[str, int] = defaultdict(int)
        state_cities: dict[str, set[str]] = defaultdict(set)
        for _c, s, ci, cnt in country_rows:
            key_s = s or "Other"
            state_counts[key_s] += cnt
            if ci:
                state_cities[key_s].add(ci)
        out = [
            {
                "key": s,
                "label": s,
                "count": cnt,
                "child_count": len(state_cities.get(s, ())),
                "level": "state",
                "country": target_country,
                "state": "" if s == "Other" else s,
                "city": "",
            }
            for s, cnt in state_counts.items()
            if cnt > 0
        ]
        out.sort(key=lambda b: (-b["count"], b["label"].lower()))
        return out

    target_state = state.strip()
    city_counts = defaultdict(int)
    for _c, s, ci, cnt in country_rows:
        match_state = (target_state == "" and s == "") or (s.lower() == target_state.lower())
        if match_state and ci:
            city_counts[ci] += cnt
    out = [
        {
            "key": ci,
            "label": ci,
            "count": cnt,
            "child_count": 0,
            "level": "city",
            "country": target_country,
            "state": target_state,
            "city": ci,
        }
        for ci, cnt in city_counts.items()
        if cnt > 0
    ]
    out.sort(key=lambda b: (-b["count"], b["label"].lower()))
    return out


def get_place_cover_candidates(
    repo: Any,
    buckets: Sequence[dict[str, Any]],
    *,
    country: str | None = None,
    state: str | None = None,
    per_bucket_limit: int = 8,
    include_private: bool = False,
) -> dict[str, list[int]]:
    """Returns ranked cover media_id candidates for each place bucket."""
    if not buckets:
        return {}
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    limit = max(1, int(per_bucket_limit))
    probe_limit = max(limit * 3, 24)
    bucket_keys = {str(b["key"]): b for b in buckets}

    # Fetch ranked candidate rows scoped by country (or globally for level 0)
    cols = _cover_select_cols()
    order_sql = _cover_order_sql()
    if country is None:
        rows = conn.execute(
            f"SELECT {cols}, m.location_country, m.location_state, m.location_city "
            f"FROM media m JOIN folders f ON m.folder_id = f.id "
            f"WHERE {where} AND COALESCE(TRIM(m.location_country), '') != '' "
            f"ORDER BY {order_sql};"
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT {cols}, m.location_country, m.location_state, m.location_city "
            f"FROM media m JOIN folders f ON m.folder_id = f.id "
            f"WHERE {where} AND LOWER(TRIM(COALESCE(m.location_country, ''))) = LOWER(?) "
            f"ORDER BY {order_sql};",
            (country.strip(),),
        ).fetchall()

    bucket_rows: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for r in rows:
        c, s, ci = normalize_place_parts(r[8], r[9], r[10])
        if country is None:
            bkey = c
        else:
            # Match bucket level dynamically (state or skipped-to-city)
            sample = next(iter(bucket_keys.values()))
            lvl = sample.get("level", "state")
            if lvl == "city":
                if state is not None and state.strip() and s.lower() != state.strip().lower():
                    continue
                if state == "" and s != "":
                    continue
                bkey = ci
            else:
                bkey = s or "Other"
        if bkey in bucket_keys and len(bucket_rows[bkey]) < probe_limit:
            bucket_rows[bkey].append(r[:8])

    return _rank_cover_rows(conn, bucket_rows, per_bucket_limit=limit)


# ---------------------------------------------------------------------------
# Cameras (Manufacturer -> Model)
# ---------------------------------------------------------------------------

def get_camera_buckets(
    repo: Any,
    *,
    manufacturer: str | None = None,
    include_private: bool = False,
) -> list[dict[str, Any]]:
    """
    Aggregates visible media into camera buckets:
    - manufacturer=None: Level 0 normalized manufacturers sorted by count DESC ('No Camera Recorded' last).
    - manufacturer set: Level 1 exact normalized camera models under that manufacturer.
    """
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    rows = conn.execute(
        "SELECT COALESCE(TRIM(m.camera_make), ''), COALESCE(TRIM(m.camera_model), ''), COUNT(*) AS cnt "
        "FROM media m JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        "GROUP BY LOWER(TRIM(COALESCE(m.camera_make, ''))), LOWER(TRIM(COALESCE(m.camera_model, '')));"
    ).fetchall()

    if manufacturer is None:
        mfr_counts: dict[str, int] = defaultdict(int)
        mfr_models: dict[str, dict[str, str]] = defaultdict(dict)  # lower -> display
        for mk, md, cnt_raw in rows:
            cnt = int(cnt_raw)
            mfr = normalize_camera_manufacturer(mk, md)
            norm_m = _normalized_cam_model(mk, md)
            mfr_counts[mfr] += cnt
            if norm_m != NO_CAMERA_KEY:
                mfr_models[mfr].setdefault(norm_m.lower(), norm_m)
        out = []
        for mfr, cnt in mfr_counts.items():
            if cnt <= 0:
                continue
            models_sorted = sorted(mfr_models.get(mfr, {}).values(), key=str.lower)
            if mfr == NO_CAMERA_LABEL:
                cam_models = [NO_CAMERA_KEY]
                child_cnt = 0
            else:
                cam_models = models_sorted
                child_cnt = len(models_sorted)
            out.append(
                {
                    "key": mfr,
                    "label": mfr,
                    "count": cnt,
                    "child_count": child_cnt,
                    "model_count": child_cnt,
                    "camera_models": cam_models,
                    "level": "manufacturer",
                    "manufacturer": mfr,
                }
            )
        out.sort(key=lambda b: (1 if b["key"] == NO_CAMERA_LABEL else 0, -b["count"], b["label"].lower()))
        return out

    target_mfr = manufacturer.strip()
    model_counts: dict[str, int] = defaultdict(int)
    model_display: dict[str, str] = {}
    for mk, md, cnt_raw in rows:
        mfr = normalize_camera_manufacturer(mk, md)
        if mfr.lower() != target_mfr.lower():
            continue
        norm_m = _normalized_cam_model(mk, md)
        lk = norm_m.lower()
        model_counts[lk] += int(cnt_raw)
        model_display.setdefault(lk, NO_CAMERA_LABEL if norm_m == NO_CAMERA_KEY else norm_m)

    out = [
        {
            "key": NO_CAMERA_KEY if model_display[lk] == NO_CAMERA_LABEL else model_display[lk],
            "label": model_display[lk],
            "count": cnt,
            "child_count": 0,
            "model_count": 0,
            "camera_models": [NO_CAMERA_KEY if model_display[lk] == NO_CAMERA_LABEL else model_display[lk]],
            "level": "model",
            "manufacturer": target_mfr,
        }
        for lk, cnt in model_counts.items()
        if cnt > 0
    ]
    out.sort(key=lambda b: (-b["count"], b["label"].lower()))
    return out


def get_camera_cover_candidates(
    repo: Any,
    buckets: Sequence[dict[str, Any]],
    *,
    manufacturer: str | None = None,
    per_bucket_limit: int = 8,
    include_private: bool = False,
) -> dict[str, list[int]]:
    """Returns ranked cover media_id candidates for each camera bucket."""
    if not buckets:
        return {}
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    limit = max(1, int(per_bucket_limit))
    probe_limit = max(limit * 3, 24)
    bucket_keys = {str(b["key"]) for b in buckets}

    cols = _cover_select_cols()
    order_sql = _cover_order_sql()
    rows = conn.execute(
        f"SELECT {cols}, COALESCE(TRIM(m.camera_make), ''), COALESCE(TRIM(m.camera_model), '') "
        f"FROM media m JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        f"ORDER BY {order_sql};"
    ).fetchall()

    # Map lowercase normalized camera model -> bucket key for level 1
    model_to_bucket: dict[str, str] = {}
    if manufacturer is not None:
        for b in buckets:
            for cm in b.get("camera_models") or ():
                model_to_bucket[str(cm).lower()] = str(b["key"])

    bucket_rows: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for r in rows:
        mk, md = r[8], r[9]
        if manufacturer is None:
            bkey = normalize_camera_manufacturer(mk, md)
        else:
            mfr = normalize_camera_manufacturer(mk, md)
            if mfr.lower() != manufacturer.strip().lower():
                continue
            norm_m = _normalized_cam_model(mk, md)
            bkey = model_to_bucket.get(norm_m.lower(), "")
        if bkey in bucket_keys and len(bucket_rows[bkey]) < probe_limit:
            bucket_rows[bkey].append(r[:8])

    return _rank_cover_rows(conn, bucket_rows, per_bucket_limit=limit)


# ---------------------------------------------------------------------------
# Subjects (All populated concepts grouped by category)
# ---------------------------------------------------------------------------

def get_subject_buckets_and_covers(
    repo: Any,
    semantic_repo: Any,
    semantic_engine: Any,
    *,
    per_subject_limit: int = 8,
    include_private: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, list[int]]]:
    """
    Evaluates all presets (100 built-in + custom) against cached semantic vectors in
    semantic_repo without triggering photo re-indexing. Returns (buckets, covers_by_key).
    Returns ([], {}) when semantic search is unavailable or unindexed.
    """
    if semantic_repo is None or semantic_engine is None:
        return [], {}
    try:
        if not semantic_engine.is_available() and semantic_repo.count_indexed() <= 0:
            return [], {}
    except Exception:
        return [], {}

    from src.core.subject_catalog import get_all_subject_presets

    presets = get_all_subject_presets()
    if not presets:
        return [], {}

    try:
        eff_ver = semantic_engine.active_model_ver()
        media_ids, mat = semantic_repo.load_matrix(model_ver=eff_ver)
    except Exception:
        return [], {}
    if mat is None or getattr(mat, "shape", (0,))[0] == 0:
        return [], {}

    try:
        subj_vecs = semantic_engine.ensure_subject_vectors(semantic_repo, model_ver=eff_ver) or {}
    except Exception:
        try:
            subj_vecs = semantic_repo.get_subject_vectors(model_ver=eff_ver) or {}
        except Exception:
            subj_vecs = {}
    if not subj_vecs:
        return [], {}

    # Load visibility & rejection lookup for indexed media_ids
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    vis_rows = conn.execute(
        "SELECT m.id, COALESCE(m.is_rejected, 0) FROM media m JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where};"
    ).fetchall()
    visible_rejected: dict[int, int] = {int(r[0]): int(r[1] or 0) for r in vis_rows}
    if not visible_rejected:
        return [], {}

    import numpy as np

    id_arr = np.asarray(media_ids, dtype=np.int64)
    vis_mask = np.fromiter((int(mid) in visible_rejected for mid in media_ids), dtype=bool, count=len(media_ids))
    if not bool(vis_mask.any()):
        return [], {}
    vis_ids = id_arr[vis_mask]
    vis_mat = mat[vis_mask]

    limit = max(1, int(per_subject_limit))
    # Preserve subject_catalog.py category order; put "Custom" last.
    cat_order: list[str] = []
    for p in presets:
        if p.category != "Custom" and p.category not in cat_order:
            cat_order.append(p.category)
    if any(p.category == "Custom" for p in presets):
        cat_order.append("Custom")
    cat_rank = {c: idx for idx, c in enumerate(cat_order)}

    buckets: list[dict[str, Any]] = []
    covers: dict[str, list[int]] = {}
    for p in presets:
        vec = subj_vecs.get(p.key)
        if vec is None:
            continue
        q = np.asarray(vec, dtype=np.float32).reshape(-1)
        if q.size != vis_mat.shape[1]:
            continue
        norm = float(np.linalg.norm(q))
        if norm <= 1e-8:
            continue
        q = q / norm
        scores = vis_mat @ q
        hit_idx = np.flatnonzero(scores >= float(p.threshold))
        cnt = int(hit_idx.size)
        if cnt <= 0:
            continue

        hit_scores = scores[hit_idx]
        # Top candidates sorted by semantic score DESC, preferring non-rejected
        top_k = min(cnt, max(limit * 3, 24))
        order = np.argsort(-hit_scores)[:top_k]
        non_rej: list[int] = []
        fallback: list[int] = []
        for pos in order:
            mid = int(vis_ids[hit_idx[pos]])
            fallback.append(mid)
            if visible_rejected.get(mid, 0) == 0:
                non_rej.append(mid)
        chosen = non_rej[:limit] if non_rej else fallback[:limit]
        covers[p.key] = chosen
        buckets.append(
            {
                "key": p.key,
                "label": p.label,
                "category": p.category,
                "count": cnt,
                "child_count": 0,
                "is_custom": bool(p.is_custom),
                "level": "subject",
            }
        )

    buckets.sort(key=lambda b: (cat_rank.get(b["category"], 999), -b["count"], b["label"].lower()))
    return buckets, covers
