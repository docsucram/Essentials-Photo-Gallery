"""
Offline Smart "Best Shots / Highlights" Scoring & Diversity Selection Engine.

Pure-Python, strictly Qt-free module that reads only existing ``catalog.db``
and ``thumbnails.db`` indexes (zero disk or OneDrive file reads) to rank
standout photos, suppress rapid bursts and near-duplicates, and spread
selections across distinct days or time buckets.
"""

from __future__ import annotations

import bisect
import datetime
import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.core.screenshot_detector import screenshot_doc_sql_clause


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """Scored media candidate used for burst deduplication and bucketed selection."""

    media_id: int
    score: float
    sharpness: float
    ts: float | None
    local_dt: datetime.datetime | None
    dhash: int | None = None
    is_video: bool = False


def normalize_ts_seconds(raw_ts: int | float | None) -> float | None:
    """Normalize a Unix timestamp (seconds or milliseconds) to float seconds."""
    if raw_ts is None:
        return None
    val = float(raw_ts)
    if val <= 0.0:
        return None
    if val > 100_000_000_000.0:
        val /= 1000.0
    return val


def ts_to_local_dt(raw_ts: int | float | None) -> datetime.datetime | None:
    """Convert a Unix timestamp (seconds or milliseconds) to local datetime."""
    sec = normalize_ts_seconds(raw_ts)
    if sec is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(sec)
    except (OSError, OverflowError, ValueError):
        return None


def iter_chunks(seq: Sequence[int], size: int = 900):
    """Yield bounded chunks for SQLite IN (...) parameter lists."""
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def resolve_best_shots_limit(limit_mode: str | int, pool_size: int) -> int:
    """Resolve ``limit_mode`` ('top_15', 'top_20', 'top_30', 'top_10_pct', or int) to a count."""
    if pool_size <= 0:
        return 0
    if isinstance(limit_mode, int) and not isinstance(limit_mode, bool):
        return max(0, limit_mode)
    mode = str(limit_mode or "top_20").strip().lower()
    if mode == "top_15":
        return 15
    if mode == "top_20":
        return 20
    if mode == "top_30":
        return 30
    if mode == "top_10_pct":
        return max(10, min(150, round(0.10 * pool_size)))
    if mode.isdigit():
        return max(0, int(mode))
    return 20


def _read_val(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, default)


def score_media_rows(
    rows: Sequence[Any],
    sharpness_by_id: Mapping[int, float],
    people_media_ids: set[int] | frozenset[int],
    dhash_by_id: Mapping[int, int] | None = None,
    *,
    normalize_sharpness: bool = True,
) -> list[ScoredCandidate]:
    """
    Compute weighted quality scores for pre-fetched media rows.

    Combines favourite status, star rating, picked flag, normalized Laplacian
    sharpness, confirmed face presence, geotag/location, caption, edit state,
    and camera EXIF presence.
    """
    if not rows:
        return []

    raw_sharpness: list[float] = []
    for row in rows:
        mid = int(_read_val(row, "id"))
        raw_sharpness.append(max(0.0, float(sharpness_by_id.get(mid, 0.0) or 0.0)))

    min_sh = min(raw_sharpness) if raw_sharpness else 0.0
    max_sh = max(raw_sharpness) if raw_sharpness else 0.0
    sh_span = max_sh - min_sh

    candidates: list[ScoredCandidate] = []
    for row, sh in zip(rows, raw_sharpness):
        mid = int(_read_val(row, "id"))
        is_fav = bool(_read_val(row, "is_favourite", 0))
        rating = max(0, int(_read_val(row, "rating", 0) or 0))
        flag = int(_read_val(row, "flag", 0) or 0)
        has_people = mid in people_media_ids
        lat = _read_val(row, "lat")
        lon = _read_val(row, "lon")
        city = str(_read_val(row, "city", "") or "").strip()
        country = str(_read_val(row, "country", "") or "").strip()
        has_place = (lat is not None and lon is not None) or bool(city or country)
        has_caption = bool(str(_read_val(row, "caption", "") or "").strip())
        is_edited = _read_val(row, "edited_at") is not None
        has_camera = bool(str(_read_val(row, "camera_model", "") or "").strip())
        is_video = bool(int(_read_val(row, "is_video", 0) or 0))

        if normalize_sharpness:
            if sh_span > 1e-9:
                sh_pts = ((sh - min_sh) / sh_span) * 25.0
            elif max_sh > 0.0:
                sh_pts = 25.0
            else:
                sh_pts = 0.0
        else:
            sh_pts = min(25.0, sh * 0.05)

        score = (
            (40.0 if is_fav else 0.0)
            + (float(rating) * 12.0)
            + (18.0 if flag == 1 else 0.0)
            + sh_pts
            + (10.0 if has_people else 0.0)
            + (6.0 if has_place else 0.0)
            + (5.0 if has_caption else 0.0)
            + (6.0 if is_edited else 0.0)
            + (4.0 if has_camera else 0.0)
        )

        local_dt = _read_val(row, "local_dt")
        eff_ts = normalize_ts_seconds(_read_val(row, "date_taken")) or normalize_ts_seconds(
            _read_val(row, "mtime")
        )
        if local_dt is None and eff_ts is not None:
            local_dt = ts_to_local_dt(eff_ts)

        dhash = dhash_by_id.get(mid) if dhash_by_id is not None else None
        candidates.append(
            ScoredCandidate(
                media_id=mid,
                score=float(score),
                sharpness=float(sh),
                ts=eff_ts,
                local_dt=local_dt,
                dhash=dhash,
                is_video=is_video,
            )
        )
    return candidates


_MIH_SHIFTS: tuple[int, ...] = (0, 11, 22, 33, 44, 54)
_MIH_WIDTHS: tuple[int, ...] = (11, 11, 11, 11, 10, 10)
_MIH_MASKS: tuple[int, ...] = tuple((1 << w) - 1 for w in _MIH_WIDTHS)
_MIH_FLIPS: tuple[tuple[int, ...], ...] = tuple(
    tuple([0] + [1 << b for b in range(w)]) for w in _MIH_WIDTHS
)


def _dedupe_bursts_and_near_dups(
    candidates: list[ScoredCandidate],
    *,
    burst_window_sec: float,
    dhash_hamming_thresh: int,
    max_keepers: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[ScoredCandidate]:
    """Keep only the highest-scoring sharpest keeper per temporal burst or near-duplicate cluster."""
    if not candidates:
        return []
    if burst_window_sec <= 0.0 and dhash_hamming_thresh < 0:
        return list(candidates)

    ordered = sorted(candidates, key=lambda c: (-c.score, -c.sharpness, c.media_id))
    keepers: list[ScoredCandidate] = []
    kept_ts: list[float] = []
    use_mih = 0 <= dhash_hamming_thresh <= 10
    bands: list[dict[int, list[int]]] = [{} for _ in range(6)] if use_mih else []
    kept_dhashes: list[int] = []

    for idx_c, cand in enumerate(ordered):
        if cancel_check is not None and (idx_c & 255) == 0 and cancel_check():
            return []
        if max_keepers is not None and len(keepers) >= max_keepers:
            break
        ts = cand.ts
        if burst_window_sec > 0.0 and ts is not None and kept_ts:
            pos = bisect.bisect_left(kept_ts, ts - burst_window_sec)
            if pos < len(kept_ts) and kept_ts[pos] <= ts + burst_window_sec:
                continue

        dh = cand.dhash
        is_dup = False
        if dhash_hamming_thresh >= 0 and dh is not None:
            if use_mih:
                for b_idx in range(6):
                    base = (dh >> _MIH_SHIFTS[b_idx]) & _MIH_MASKS[b_idx]
                    b_dict = bands[b_idx]
                    for fl in _MIH_FLIPS[b_idx]:
                        bucket = b_dict.get(base ^ fl)
                        if bucket:
                            for k_dh in bucket:
                                if (dh ^ k_dh).bit_count() <= dhash_hamming_thresh:
                                    is_dup = True
                                    break
                            if is_dup:
                                break
                    if is_dup:
                        break
            else:
                for k_dh in kept_dhashes:
                    if (dh ^ k_dh).bit_count() <= dhash_hamming_thresh:
                        is_dup = True
                        break
        if not is_dup:
            keepers.append(cand)
            if burst_window_sec > 0.0 and ts is not None:
                bisect.insort(kept_ts, ts)
            if dhash_hamming_thresh >= 0 and dh is not None:
                if use_mih:
                    for b_idx in range(6):
                        base = (dh >> _MIH_SHIFTS[b_idx]) & _MIH_MASKS[b_idx]
                        bands[b_idx].setdefault(base, []).append(dh)
                else:
                    kept_dhashes.append(dh)
    return keepers


def select_diverse_keepers(
    candidates: list[ScoredCandidate],
    *,
    max_items: int,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    bucket_by: str = "day",
    cancel_check: Callable[[], bool] | None = None,
) -> list[ScoredCandidate]:
    """
    Deduplicate bursts/near-duplicates and spread top keepers across time buckets
    via deterministic round-robin selection.
    """
    if not candidates or max_items <= 0:
        return []

    # Fast path for large pools: pre-dedupe within each day bucket up to the
    # round-robin per-day ceiling before running global dHash deduplication.
    pre_candidates = candidates
    if bucket_by != "month_then_day" and len(candidates) > max(2000, max_items * 8):
        raw_day_groups: dict[tuple[int, int, int], list[ScoredCandidate]] = defaultdict(list)
        for c in candidates:
            dt = c.local_dt
            dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
            raw_day_groups[dkey].append(c)
        n_days = max(1, len(raw_day_groups))
        per_day_cap = max(3, (max_items + n_days - 1) // n_days + 2)
        trimmed: list[ScoredCandidate] = []
        for dkey in sorted(raw_day_groups.keys()):
            if cancel_check is not None and cancel_check():
                return []
            day_keepers = _dedupe_bursts_and_near_dups(
                raw_day_groups[dkey],
                burst_window_sec=burst_window_sec,
                dhash_hamming_thresh=dhash_hamming_thresh,
                max_keepers=per_day_cap,
                cancel_check=cancel_check,
            )
            trimmed.extend(day_keepers)
        pre_candidates = trimmed

    keepers = _dedupe_bursts_and_near_dups(
        pre_candidates,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        cancel_check=cancel_check,
    )
    if not keepers:
        return []

    buckets: dict[tuple[int, int, int], list[ScoredCandidate]] = defaultdict(list)
    if bucket_by == "month_then_day":
        month_buckets: dict[tuple[int, int], list[ScoredCandidate]] = defaultdict(list)
        for c in keepers:
            dt = c.local_dt
            mkey = (dt.year, dt.month) if dt is not None else (0, 0)
            month_buckets[mkey].append(c)
        if len(month_buckets) == 1:
            for c in keepers:
                dt = c.local_dt
                dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
                buckets[dkey].append(c)
        else:
            for (yr, mo), items in month_buckets.items():
                buckets[(yr, mo, 0)] = items
    else:
        for c in keepers:
            dt = c.local_dt
            dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
            buckets[dkey].append(c)

    ordered_keys = sorted(buckets.keys())
    ranked_buckets: list[list[ScoredCandidate]] = []
    for k in ordered_keys:
        items = sorted(buckets[k], key=lambda c: (-c.score, -c.sharpness, c.media_id))
        if seed > 0 and len(items) > 1:
            top_n = items[: min(len(items), 4)]
            rest = items[min(len(items), 4) :]
            rng = random.Random(seed * 1009 + hash(k))
            rng.shuffle(top_n)
            items = top_n + rest
        ranked_buckets.append(items)

    selected: list[ScoredCandidate] = []
    used_ids: set[int] = set()
    round_idx = 0
    while len(selected) < max_items:
        added_any = False
        for b in ranked_buckets:
            if round_idx < len(b):
                cand = b[round_idx]
                if cand.media_id not in used_ids:
                    used_ids.add(cand.media_id)
                    selected.append(cand)
                    added_any = True
                    if len(selected) >= max_items:
                        break
        if not added_any:
            break
        round_idx += 1

    return selected


def _fetch_catalog_candidates(
    repo: Any,
    media_ids: list[int],
    *,
    exclude_docs_screenshots: bool,
    cancel_check: Callable[[], bool] | None = None,
) -> list[Any]:
    conn = repo.engine.catalog_conn()
    doc_clause = (
        f" AND {screenshot_doc_sql_clause('m', include=False, mode='all')}"
        if exclude_docs_screenshots
        else ""
    )
    rows: list[Any] = []
    for chunk in iter_chunks(media_ids, 900):
        if cancel_check is not None and cancel_check():
            return []
        ph = ",".join("?" for _ in chunk)
        fetched = conn.execute(
            f"""
            SELECT m.id, m.is_video, m.is_favourite, m.rating, m.flag, m.is_rejected,
                   m.date_taken, m.mtime, m.lat, m.lon,
                   m.location_city AS city, m.location_country AS country,
                   m.caption, m.edited_at, m.camera_model
            FROM media m
            WHERE m.id IN ({ph})
              AND COALESCE(m.is_missing, 0) = 0
              AND COALESCE(m.is_rejected, 0) = 0
              {doc_clause};
            """,
            chunk,
        ).fetchall()
        rows.extend(fetched)
    return rows


def _fetch_confirmed_people_ids(
    repo: Any,
    media_ids: list[int],
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> set[int]:
    if not media_ids:
        return set()
    conn = repo.engine.catalog_conn()
    result: set[int] = set()
    for chunk in iter_chunks(media_ids, 900):
        if cancel_check is not None and cancel_check():
            return set()
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT DISTINCT media_id FROM media_people WHERE media_id IN ({ph}) AND COALESCE(state, 0) = 1;",
            chunk,
        ).fetchall()
        for r in rows:
            result.add(int(r[0]))
    return result


def _fetch_signatures(
    repo: Any,
    media_ids: list[int],
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[dict[int, float], dict[int, int]]:
    sharpness: dict[int, float] = {}
    dhashes: dict[int, int] = {}
    if not media_ids:
        return sharpness, dhashes
    try:
        tconn = repo.engine.thumbnails_conn()
        for chunk in iter_chunks(media_ids, 900):
            if cancel_check is not None and cancel_check():
                return {}, {}
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"SELECT media_id, COALESCE(sharpness, 0.0), dhash64 "
                f"FROM media_signatures WHERE media_id IN ({ph});",
                chunk,
            ).fetchall()
            for mid, sh, dh in rows:
                mid_i = int(mid)
                sharpness[mid_i] = float(sh or 0.0)
                if dh is not None:
                    dhashes[mid_i] = int(dh) & 0xFFFFFFFFFFFFFFFF
    except Exception:
        pass
    return sharpness, dhashes


def score_and_select_best_shots_pool(
    repo: Any,
    media_ids: Sequence[int],
    *,
    exclude_docs_screenshots: bool = True,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    max_pool_items: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[int]:
    """
    Score, burst-deduplicate, and time-spread the Best Shots pool
    (up to ``max_pool_items`` or all eligible keepers) so callers can re-slice
    different density limits without re-querying SQLite.
    """
    unique_ids = list(dict.fromkeys(int(mid) for mid in media_ids if mid is not None))
    if not unique_ids:
        return []

    rows = _fetch_catalog_candidates(
        repo,
        unique_ids,
        exclude_docs_screenshots=exclude_docs_screenshots,
        cancel_check=cancel_check,
    )
    if not rows or (cancel_check is not None and cancel_check()):
        return []

    still_rows = [r for r in rows if not bool(int(_read_val(r, "is_video", 0) or 0))]
    pool_rows = still_rows if still_rows else rows
    pool_ids = [int(_read_val(r, "id")) for r in pool_rows]

    people_ids = _fetch_confirmed_people_ids(repo, pool_ids, cancel_check=cancel_check)
    if cancel_check is not None and cancel_check():
        return []
    sharpness_by_id, dhash_by_id = _fetch_signatures(repo, pool_ids, cancel_check=cancel_check)
    if cancel_check is not None and cancel_check():
        return []

    candidates = score_media_rows(
        pool_rows,
        sharpness_by_id,
        people_ids,
        dhash_by_id,
        normalize_sharpness=True,
    )
    target_max = (
        max(1, int(max_pool_items))
        if max_pool_items is not None
        else len(candidates)
    )
    selected = select_diverse_keepers(
        candidates,
        max_items=target_max,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        seed=seed,
        bucket_by="day",
        cancel_check=cancel_check,
    )
    return [c.media_id for c in selected]


def score_and_select_best_shots(
    repo: Any,
    media_ids: Sequence[int],
    *,
    limit_mode: str = "top_20",
    exclude_docs_screenshots: bool = True,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
) -> list[int]:
    """
    Score, burst-deduplicate, and time-spread ``media_ids`` using only indexed
    ``catalog.db`` and ``thumbnails.db`` metadata, returning the top ``limit_mode`` IDs.
    """
    ordered_keepers = score_and_select_best_shots_pool(
        repo,
        media_ids,
        exclude_docs_screenshots=exclude_docs_screenshots,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        seed=seed,
    )
    if not ordered_keepers:
        return []
    limit = resolve_best_shots_limit(limit_mode, len(ordered_keepers))
    return ordered_keepers[:limit]
