"""
Database helpers for fast geotag autocomplete, home-centroid proximity bias,
and ~100 m reverse-geocoding grid caching in catalog.db (v0.27.0).

Strictly non-UI: never imports PySide6.QtWidgets or src.ui.
"""

from __future__ import annotations

import threading
import time
import unicodedata
from collections import Counter
from typing import Any

_HOME_CENTROID_CACHE: dict[str, tuple[float, tuple[float, float] | None]] = {}
_HOME_CACHE_LOCK = threading.Lock()
_HOME_CACHE_TTL_SECONDS = 60.0


def _is_latin(text: str) -> bool:
    for ch in text or "":
        if ch.isalpha():
            if ord(ch) >= 0x0250 and "LATIN" not in unicodedata.name(ch, ""):
                return False
    return True


def _ensure_reverse_cache_table(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reverse_geocode_cache (
            grid_lat INTEGER NOT NULL,
            grid_lon INTEGER NOT NULL,
            name TEXT NOT NULL,
            city TEXT,
            admin1 TEXT,
            admin2 TEXT,
            country TEXT,
            cc TEXT,
            formatted_address TEXT NOT NULL,
            source TEXT DEFAULT 'online_rev',
            created_at REAL,
            PRIMARY KEY (grid_lat, grid_lon)
        );
        """
    )


def search_library_places(
    db_engine: Any,
    query: str,
    limit: int = 8,
    *,
    include_private: bool = False,
) -> list[dict[str, Any]]:
    """
    Return distinct place names/cities already used in `catalog.db` matching `query`
    in < 5 ms, ranked by prefix match then usage frequency.
    """
    clean = (query or "").strip()
    if db_engine is None or not clean:
        return []

    q_lower = clean.lower()
    query_is_latin = _is_latin(clean)
    escaped = clean.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like_pat = f"%{escaped}%"
    priv_sql = "" if include_private else "AND COALESCE(f.is_private, 0) = 0"
    results: list[tuple[int, int, dict[str, Any]]] = []
    seen_fmt: set[str] = set()

    try:
        conn = db_engine.catalog_conn()
        rows = conn.execute(
            f"""
            SELECT
                COALESCE(NULLIF(TRIM(m.location_name), ''), TRIM(m.location_city)) AS label,
                TRIM(COALESCE(m.location_city, '')) AS city,
                TRIM(COALESCE(m.location_state, '')) AS state,
                TRIM(COALESCE(m.location_country, '')) AS country,
                AVG(CASE WHEN ABS(m.lat) > 1e-5 OR ABS(m.lon) > 1e-5 THEN m.lat END) AS avg_lat,
                AVG(CASE WHEN ABS(m.lat) > 1e-5 OR ABS(m.lon) > 1e-5 THEN m.lon END) AS avg_lon,
                COUNT(*) AS cnt
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.is_missing = 0
              AND COALESCE(f.monitor_mode, 'always') != 'excluded'
              {priv_sql}
              AND (
                  m.location_name LIKE ? ESCAPE '\\'
                  OR m.location_city LIKE ? ESCAPE '\\'
              )
            GROUP BY label, city, state, country
            ORDER BY cnt DESC
            LIMIT 40;
            """,
            (like_pat, like_pat),
        ).fetchall()

        for r in rows:
            label = str(r["label"] or "").strip()
            if not label:
                continue
            if query_is_latin and not _is_latin(label):
                continue
            fmt_key = label.lower()
            if fmt_key in seen_fmt:
                continue
            seen_fmt.add(fmt_key)

            city = str(r["city"] or "").strip() or label.split(",")[0].strip()
            state = str(r["state"] or "").strip()
            country = str(r["country"] or "").strip()
            avg_lat = float(r["avg_lat"]) if r["avg_lat"] is not None else None
            avg_lon = float(r["avg_lon"]) if r["avg_lon"] is not None else None
            cnt = int(r["cnt"] or 0)

            l_low = label.lower()
            c_low = city.lower()
            if l_low == q_lower or c_low == q_lower:
                rank = 0
            elif l_low.startswith(q_lower) or c_low.startswith(q_lower):
                rank = 1
            else:
                rank = 2

            results.append(
                (
                    rank,
                    -cnt,
                    {
                        "name": label.split(",")[0].strip() or city,
                        "city": city,
                        "admin2": "",
                        "admin1": state,
                        "state": state,
                        "country": country,
                        "cc": "",
                        "lat": avg_lat,
                        "lon": avg_lon,
                        "formatted_address": label,
                        "source": "library",
                        "count": cnt,
                    },
                )
            )
    except Exception:
        return []

    results.sort(key=lambda x: (x[0], x[1], len(x[2]["formatted_address"])))
    return [item[2] for item in results[: max(1, int(limit))]]


def get_library_home_centroid(db_engine: Any) -> tuple[float, float] | None:
    """
    Compute (and cache for 60 s) the library's home `(lat, lon)` centroid using
    the most frequent ~11 km (0.1-degree) GPS grid cell in `media`.
    """
    if db_engine is None:
        return None
    cache_key = str(getattr(db_engine, "catalog_path", None) or id(db_engine))
    now = time.monotonic()

    if cache_key != ":memory:":
        with _HOME_CACHE_LOCK:
            cached = _HOME_CENTROID_CACHE.get(cache_key)
            if cached is not None and (now - cached[0]) < _HOME_CACHE_TTL_SECONDS:
                return cached[1]

    centroid: tuple[float, float] | None = None
    try:
        conn = db_engine.catalog_conn()
        rows = conn.execute(
            """
            SELECT m.lat, m.lon
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.is_missing = 0
              AND COALESCE(f.monitor_mode, 'always') != 'excluded'
              AND COALESCE(f.is_private, 0) = 0
              AND m.lat IS NOT NULL
              AND m.lon IS NOT NULL
              AND (ABS(m.lat) > 1e-5 OR ABS(m.lon) > 1e-5)
            LIMIT 10000;
            """
        ).fetchall()

        cell_counts: Counter[tuple[int, int]] = Counter()
        cell_sums: dict[tuple[int, int], list[float]] = {}
        for r in rows:
            lat = float(r[0])
            lon = float(r[1])
            key = (int(round(lat * 10.0)), int(round(lon * 10.0)))
            cell_counts[key] += 1
            acc = cell_sums.get(key)
            if acc is None:
                cell_sums[key] = [lat, lon, 1.0]
            else:
                acc[0] += lat
                acc[1] += lon
                acc[2] += 1.0

        if cell_counts:
            top_cell, _cnt = cell_counts.most_common(1)[0]
            s_lat, s_lon, n = cell_sums[top_cell]
            centroid = (s_lat / n, s_lon / n)
    except Exception:
        centroid = None

    if cache_key != ":memory:":
        with _HOME_CACHE_LOCK:
            _HOME_CENTROID_CACHE[cache_key] = (now, centroid)
    return centroid


def get_cached_reverse_grid(
    db_engine: Any,
    lat: float,
    lon: float,
) -> dict[str, Any] | None:
    """Look up a ~100 m grid cell (`round(lat, 3), round(lon, 3)`) in `reverse_geocode_cache`."""
    if db_engine is None:
        return None
    glat = int(round(float(lat) * 1000.0))
    glon = int(round(float(lon) * 1000.0))
    try:
        conn = db_engine.catalog_conn()
        row = conn.execute(
            """
            SELECT name, city, admin1, admin2, country, cc, formatted_address, source
            FROM reverse_geocode_cache
            WHERE grid_lat = ? AND grid_lon = ?
            LIMIT 1;
            """,
            (glat, glon),
        ).fetchone()
        if row is None:
            return None
        return {
            "name": str(row["name"] or ""),
            "city": str(row["city"] or ""),
            "admin1": str(row["admin1"] or ""),
            "state": str(row["admin1"] or ""),
            "admin2": str(row["admin2"] or ""),
            "country": str(row["country"] or ""),
            "cc": str(row["cc"] or ""),
            "lat": float(lat),
            "lon": float(lon),
            "formatted_address": str(row["formatted_address"] or ""),
            "source": str(row["source"] or "online_rev"),
        }
    except Exception:
        return None


def save_cached_reverse_grid(
    db_engine: Any,
    lat: float,
    lon: float,
    place: dict[str, Any],
) -> None:
    """Persist an online reverse-geocode result on a ~100 m grid cell in `catalog.db`."""
    if db_engine is None:
        return
    fmt = str(place.get("formatted_address") or "").strip()
    name = str(place.get("name") or fmt.split(",")[0].strip()).strip()
    if not fmt or not name:
        return
    glat = int(round(float(lat) * 1000.0))
    glon = int(round(float(lon) * 1000.0))
    try:
        with db_engine.write_lock:
            conn = db_engine.catalog_conn()
            _ensure_reverse_cache_table(conn)
            conn.execute(
                """
                INSERT OR REPLACE INTO reverse_geocode_cache (
                    grid_lat, grid_lon, name, city, admin1, admin2, country, cc, formatted_address, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    glat,
                    glon,
                    name,
                    str(place.get("city") or ""),
                    str(place.get("admin1") or place.get("state") or ""),
                    str(place.get("admin2") or ""),
                    str(place.get("country") or ""),
                    str(place.get("cc") or ""),
                    fmt,
                    str(place.get("source") or "online_rev"),
                    time.time(),
                ),
            )
            conn.commit()
    except Exception:
        pass


def _norm_place_part(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def refresh_offline_place_names(
    db_engine: Any,
    *,
    resolver_fn: Any,
    progress_cb: Any = None,
    cancel_check: Any = None,
    batch_size: int = 1000,
) -> tuple[int, int]:
    """
    Re-resolve `(location_country, location_state, location_city, location_name)` for
    all active geotagged `media` rows using `resolver_fn` (offline two-tier gazetteer +
    cached grid entries in `catalog.db`) without network calls or disk file writes.

    Returns `(scanned_count, updated_count)`.
    """
    if db_engine is None or resolver_fn is None:
        return 0, 0

    conn = db_engine.catalog_conn()
    rows = conn.execute(
        """
        SELECT id, lat, lon, location_country, location_state, location_city, location_name
        FROM media
        WHERE is_missing = 0
          AND lat IS NOT NULL
          AND lon IS NOT NULL
          AND (ABS(lat) > 1e-5 OR ABS(lon) > 1e-5);
        """
    ).fetchall()

    total = len(rows)
    if total == 0:
        if progress_cb is not None:
            progress_cb(0, 0, 0)
        return 0, 0

    coord_cache: dict[tuple[float, float], tuple[str | None, str | None, str | None, str | None]] = {}
    pending_updates: list[tuple[str | None, str | None, str | None, str | None, int]] = []
    scanned = 0
    updated = 0
    step = max(1, int(batch_size))

    def _flush_batch(batch: list[tuple[str | None, str | None, str | None, str | None, int]]) -> int:
        if not batch:
            return 0
        with db_engine.write_lock:
            w_conn = db_engine.catalog_conn()
            w_conn.executemany(
                """
                UPDATE media
                SET location_country = ?,
                    location_state = ?,
                    location_city = ?,
                    location_name = ?
                WHERE id = ?;
                """,
                batch,
            )
            w_conn.commit()
        return len(batch)

    for idx, row in enumerate(rows, start=1):
        if cancel_check is not None and cancel_check():
            break
        scanned = idx
        new_country, new_state, new_city, new_fmt = resolver_fn(
            row["lat"],
            row["lon"],
            None,
            db_engine=db_engine,
            cache=coord_cache,
        )
        norm_new = (
            _norm_place_part(new_country),
            _norm_place_part(new_state),
            _norm_place_part(new_city),
            _norm_place_part(new_fmt),
        )
        if any(norm_new):
            norm_old = (
                _norm_place_part(row["location_country"]),
                _norm_place_part(row["location_state"]),
                _norm_place_part(row["location_city"]),
                _norm_place_part(row["location_name"]),
            )
            if norm_new != norm_old:
                pending_updates.append((*norm_new, int(row["id"])))
                if len(pending_updates) >= step:
                    updated += _flush_batch(pending_updates)
                    pending_updates.clear()

        if progress_cb is not None and (idx % 250 == 0 or idx == total):
            progress_cb(idx, total, updated + len(pending_updates))

    if pending_updates:
        updated += _flush_batch(pending_updates)
        pending_updates.clear()

    if progress_cb is not None:
        progress_cb(scanned, total, updated)
    return scanned, updated
