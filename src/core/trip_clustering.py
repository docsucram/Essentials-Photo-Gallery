"""
Automatic Trip & Event Clustering for Essentials Photo Gallery (v0.22.0).

Pure-Python O(N) temporal + geographic clustering combining:
- Temporal gap detection (delta_t > 6 hours splits distinct events)
- Home-centroid estimation (most frequent 0.1-degree GPS cell / city)
- Multi-day travel continuity (consecutive away-from-home days within <= 36 hours
  stay grouped as a single Trip)
- City / country transitions for readable event & trip headings.

Zero Qt/UI imports so it stays strictly inside the core layer.
"""

from __future__ import annotations

import datetime
import math
from collections import Counter
from collections.abc import Sequence

EVENT_GAP_SECONDS: int = 6 * 3600       # 6 hours between distinct local events
TRIP_GAP_SECONDS: int = 36 * 3600       # 36 hours continuity for multi-day away-from-home trips
CITY_CHANGE_MIN_GAP_SECONDS: int = 3600 # 1 hour minimum gap before a city change splits an event
AWAY_FROM_HOME_KM: float = 50.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres between two WGS84 coordinates."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def estimate_home_location(
    rows: Sequence[tuple[int | None, float | None, float | None, str, str]],
) -> tuple[float | None, float | None, str, str]:
    """
    Estimate the library's home centroid `(lat, lon, city, country)` in O(N)
    using the most frequent ~11 km GPS grid cell and most frequent city.
    """
    cell_counts: Counter[tuple[int, int]] = Counter()
    cell_sums: dict[tuple[int, int], list[float]] = {}
    city_counts: Counter[str] = Counter()
    country_counts: Counter[str] = Counter()

    for _dt, lat, lon, city, country in rows:
        if lat is not None and lon is not None and (abs(lat) > 1e-5 or abs(lon) > 1e-5):
            key = (int(round(lat * 10.0)), int(round(lon * 10.0)))
            cell_counts[key] += 1
            acc = cell_sums.get(key)
            if acc is None:
                cell_sums[key] = [lat, lon, 1.0]
            else:
                acc[0] += lat
                acc[1] += lon
                acc[2] += 1.0
        c_clean = (city or "").strip()
        if c_clean:
            city_counts[c_clean] += 1
        co_clean = (country or "").strip()
        if co_clean:
            country_counts[co_clean] += 1

    home_lat: float | None = None
    home_lon: float | None = None
    if cell_counts:
        top_cell, _cnt = cell_counts.most_common(1)[0]
        s_lat, s_lon, n = cell_sums[top_cell]
        home_lat = s_lat / n
        home_lon = s_lon / n

    home_city = city_counts.most_common(1)[0][0] if city_counts else ""
    home_country = country_counts.most_common(1)[0][0] if country_counts else ""
    return home_lat, home_lon, home_city, home_country


def _is_away_from_home(
    lat: float | None,
    lon: float | None,
    city: str,
    country: str,
    home_lat: float | None,
    home_lon: float | None,
    home_city: str,
    home_country: str,
) -> bool:
    if lat is not None and lon is not None and home_lat is not None and home_lon is not None:
        if abs(lat) > 1e-5 or abs(lon) > 1e-5:
            return haversine_km(lat, lon, home_lat, home_lon) >= AWAY_FROM_HOME_KM
    c_clean = (city or "").strip().lower()
    if c_clean and home_city and c_clean != home_city.lower():
        return True
    co_clean = (country or "").strip().lower()
    if co_clean and home_country and co_clean != home_country.lower():
        return True
    return False


def _format_date_range(start_ts: int, end_ts: int) -> tuple[str, bool]:
    """Return `(formatted_range, is_multi_day)` in UTC."""
    from src.utils.runtime_helpers import EPOCH_UTC, safe_fromtimestamp

    d1 = safe_fromtimestamp(start_ts, utc=True) or EPOCH_UTC
    d2 = safe_fromtimestamp(end_ts, utc=True) or EPOCH_UTC
    if d1.date() == d2.date():
        return d1.strftime("%d %b %Y").lstrip("0"), False
    if d1.year == d2.year and d1.month == d2.month:
        return f"{d1.day}–{d2.day} {d1.strftime('%b %Y')}", True
    if d1.year == d2.year:
        return f"{d1.day} {d1.strftime('%b')} – {d2.day} {d2.strftime('%b %Y')}", True
    return f"{d1.day} {d1.strftime('%b %Y')} – {d2.day} {d2.strftime('%b %Y')}", True


def _format_cluster_label(
    start_ts: int,
    end_ts: int,
    cities: Counter[str],
    countries: Counter[str],
    away_count: int,
    total_count: int,
) -> str:
    date_str, is_multi_day = _format_date_range(start_ts, end_ts)
    top_city = cities.most_common(1)[0][0] if cities else ""
    top_country = countries.most_common(1)[0][0] if countries else ""
    place = top_city or top_country
    is_trip = is_multi_day and (away_count > 0 and away_count >= max(1, total_count // 3))

    if is_trip:
        if place:
            return f"Trip to {place} — {date_str}"
        return f"Trip — {date_str}"
    if place:
        return f"{date_str} · {place}"
    return date_str


def cluster_media_rows_into_trips(
    rows: Sequence[tuple[int | None, float | None, float | None, str, str]],
) -> list[str]:
    """
    Cluster media rows `(eff_dt, gps_lat, gps_lon, location_city, location_country)`
    into readable Trip & Event group labels in O(N) time.

    Preserves the caller's exact row order (ascending or descending).
    """
    n = len(rows)
    if n == 0:
        return []

    home_lat, home_lon, home_city, home_country = estimate_home_location(rows)
    labels: list[str] = ["Unknown Date"] * n

    # Collect valid-timestamp row indices and process in chronological order
    dated_indices: list[int] = [i for i, r in enumerate(rows) if r[0] is not None and int(r[0]) > 0]
    if not dated_indices:
        return labels

    # Check if already sorted ascending or descending to avoid unnecessary O(N log N) work
    if len(dated_indices) >= 2:
        first_dt = int(rows[dated_indices[0]][0] or 0)
        last_dt = int(rows[dated_indices[-1]][0] or 0)
        if first_dt > last_dt:
            dated_indices.reverse()
        # Verify monotonic ascending; if mixed, sort stably by timestamp
        for k in range(1, len(dated_indices)):
            if int(rows[dated_indices[k]][0] or 0) < int(rows[dated_indices[k - 1]][0] or 0):
                dated_indices.sort(key=lambda idx: int(rows[idx][0] or 0))
                break

    # Build clusters in a single linear pass
    clusters: list[list[int]] = []
    cur_cluster: list[int] = []
    prev_ts: int = 0
    prev_away: bool = False
    prev_city: str = ""

    for idx in dated_indices:
        eff_dt, lat, lon, city, country = rows[idx]
        ts = int(eff_dt or 0)
        c_clean = (city or "").strip()
        away = _is_away_from_home(
            lat, lon, c_clean, country, home_lat, home_lon, home_city, home_country
        )

        if not cur_cluster:
            cur_cluster = [idx]
        else:
            gap = ts - prev_ts
            same_non_home_city = bool(c_clean and prev_city and c_clean.lower() == prev_city.lower() and away)
            city_changed = bool(c_clean and prev_city and c_clean.lower() != prev_city.lower())

            if (away and prev_away) or same_non_home_city:
                should_split = gap > TRIP_GAP_SECONDS
            else:
                should_split = (gap > EVENT_GAP_SECONDS) or (
                    city_changed and gap >= CITY_CHANGE_MIN_GAP_SECONDS
                )

            if should_split:
                clusters.append(cur_cluster)
                cur_cluster = [idx]
            else:
                cur_cluster.append(idx)

        prev_ts = ts
        prev_away = away
        if c_clean:
            prev_city = c_clean

    if cur_cluster:
        clusters.append(cur_cluster)

    # Format labels and disambiguate duplicate labels cleanly
    used_labels: Counter[str] = Counter()
    for cl in clusters:
        start_ts = int(rows[cl[0]][0] or 0)
        end_ts = int(rows[cl[-1]][0] or 0)
        cities: Counter[str] = Counter()
        countries: Counter[str] = Counter()
        away_cnt = 0
        for idx in cl:
            _dt, lat, lon, city, country = rows[idx]
            c_clean = (city or "").strip()
            co_clean = (country or "").strip()
            if c_clean:
                cities[c_clean] += 1
            if co_clean:
                countries[co_clean] += 1
            if _is_away_from_home(lat, lon, c_clean, co_clean, home_lat, home_lon, home_city, home_country):
                away_cnt += 1

        base_lbl = _format_cluster_label(start_ts, end_ts, cities, countries, away_cnt, len(cl))
        used_labels[base_lbl] += 1
        final_lbl = base_lbl if used_labels[base_lbl] == 1 else f"{base_lbl} ({used_labels[base_lbl]})"
        for idx in cl:
            labels[idx] = final_lbl

    return labels
