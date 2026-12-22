"""
Two-Tier Offline Gazetteer and Hybrid Photon/Nominatim Geotag Resolver (v0.27.0).

Provides:
- Lazy two-tier offline gazetteer (`assets/gazetteer/places.tsv.gz` from GeoNames cities500 +
  `assets/gazetteer/landmarks.tsv.gz` curated parks/reserves/beaches/castles/museums/airports,
  with fallback to built-in `BUILTIN_PLACES`).
- `cos(lat)`-weighted NumPy nearest-neighbor reverse geocoding + landmark radius matching.
- Instant (< 5 ms) library places + `saved_places` + offline gazetteer autocomplete.
- Hybrid online forward search via Komoot Photon (typo/fuzzy autocomplete with proximity bias)
  with OpenStreetMap Nominatim fallback and explicit status reporting (`ok`, `empty`, `offline`, `error`).
- On-demand online reverse geocoding with ~100 m SQLite grid caching.
"""

from __future__ import annotations

import gzip
import json
import logging
import math
import re
import sys
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from src.db.geotag_ops import (
    get_cached_reverse_grid,
    save_cached_reverse_grid,
    search_library_places,
)

logger = logging.getLogger(__name__)

_HAS_NUMPY: bool | None = None
np: Any = None


def _ensure_numpy() -> bool:
    global _HAS_NUMPY, np
    if _HAS_NUMPY is not None:
        return _HAS_NUMPY
    try:
        import numpy as _np

        np = _np
        _HAS_NUMPY = True
    except Exception:
        np = None
        _HAS_NUMPY = False
    return _HAS_NUMPY


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * 6371.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))


class _NumPyCoordTree:
    """Lightweight vectorized NumPy nearest-neighbor index with cos(lat) longitude scaling."""

    def __init__(self, coords: Any) -> None:
        _ensure_numpy()
        self.coords = np.asarray(coords, dtype=np.float64)

    def query(self, pt: Sequence[float], k: int = 1) -> tuple[float, int]:
        pt_lat = float(pt[0])
        pt_lon = float(pt[1])
        cos_lat = math.cos(math.radians(pt_lat))
        d_lat = self.coords[:, 0] - pt_lat
        d_lon = (self.coords[:, 1] - pt_lon) * cos_lat
        dist_sq = d_lat * d_lat + d_lon * d_lon
        idx = int(np.argmin(dist_sq))
        return float(math.sqrt(float(dist_sq[idx]))), idx


def _normalize_admin(
    name: str, admin2: str, admin1: str, country: str, cc: str
) -> tuple[str, str]:
    """
    Cleans raw FIPS/GeoNames administrative codes into human-readable regional names:
    - Normalizes UK subdivision codes: ENG -> England, SCT -> Scotland, WLS -> Wales, NIR -> Northern Ireland.
    - Resolves known administrative division codes (Canada, Australia, etc.).
    - Strips internal numeric codes (e.g. '01', '07', '39', '051') so raw database numbers never leak to UI.
    """
    a1 = (admin1 or "").strip()
    a2 = (admin2 or "").strip()
    cc_up = (cc or "").strip().upper()
    c_norm = (country or "").strip().lower()

    if cc_up == "GB" or c_norm in ("united kingdom", "great britain", "uk"):
        uk_map = {
            "ENG": "England",
            "SCT": "Scotland",
            "WLS": "Wales",
            "NIR": "Northern Ireland",
        }
        if a1.upper() in uk_map:
            a1 = uk_map[a1.upper()]
        if a2.upper() in uk_map:
            a2 = ""

    elif cc_up == "CA" or c_norm == "canada":
        ca_map = {
            "01": "Alberta", "02": "British Columbia", "03": "Manitoba",
            "04": "New Brunswick", "05": "Newfoundland and Labrador", "07": "Nova Scotia",
            "08": "Ontario", "09": "Prince Edward Island", "10": "Quebec",
            "11": "Saskatchewan", "12": "Yukon", "13": "Northwest Territories", "14": "Nunavut",
        }
        if a1 in ca_map:
            a1 = ca_map[a1]

    elif cc_up == "AU" or c_norm == "australia":
        au_map = {
            "01": "Australian Capital Territory", "02": "New South Wales",
            "03": "Northern Territory", "04": "Queensland", "05": "South Australia",
            "06": "Tasmania", "07": "Victoria", "08": "Western Australia",
        }
        if a1 in au_map:
            a1 = au_map[a1]

    if a1.isdigit():
        a1 = ""
    if a2.isdigit():
        a2 = ""
    if a2.lower() == a1.lower():
        a2 = ""

    return a2, a1


def _join_dedup_parts(*parts: str) -> str:
    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for p in parts:
        val = (p or "").strip()
        if not val:
            continue
        low = val.lower()
        if low in seen_lower:
            continue
        seen_lower.add(low)
        cleaned.append(val)
    return ", ".join(cleaned)


@dataclass(slots=True)
class PlaceRecord:
    name: str
    admin2: str
    admin1: str
    country: str
    cc: str
    lat: float
    lon: float
    city: str = ""
    sublocation: str = ""
    pop: int = 0

    def __post_init__(self) -> None:
        a2, a1 = _normalize_admin(self.name, self.admin2, self.admin1, self.country, self.cc)
        self.admin2 = a2
        self.admin1 = a1
        if not self.city:
            self.city = self.name

    @property
    def formatted_address(self) -> str:
        if self.sublocation and self.city and self.sublocation.lower() != self.city.lower():
            return _join_dedup_parts(self.sublocation, self.city, self.admin1, self.country)
        if self.city and self.city.lower() != self.name.lower():
            return _join_dedup_parts(self.name, self.city, self.admin1, self.country)
        return _join_dedup_parts(self.name, self.admin1, self.country)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sublocation": self.sublocation,
            "city": self.city or self.name,
            "admin2": self.admin2,
            "admin1": self.admin1,
            "state": self.admin1,
            "country": self.country,
            "cc": self.cc,
            "lat": self.lat,
            "lon": self.lon,
            "formatted_address": self.formatted_address,
        }


@dataclass(slots=True)
class LandmarkRecord:
    name: str
    fcode: str
    radius_km: float
    city: str
    admin1: str
    country: str
    cc: str
    lat: float
    lon: float

    def __post_init__(self) -> None:
        _, a1 = _normalize_admin(self.name, "", self.admin1, self.country, self.cc)
        self.admin1 = a1

    @property
    def formatted_address(self) -> str:
        return _join_dedup_parts(self.name, self.city, self.admin1, self.country)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sublocation": self.name,
            "city": self.city or self.name,
            "admin2": "",
            "admin1": self.admin1,
            "state": self.admin1,
            "country": self.country,
            "cc": self.cc,
            "lat": self.lat,
            "lon": self.lon,
            "formatted_address": self.formatted_address,
            "fcode": self.fcode,
            "radius_km": self.radius_km,
        }


_ISO_COUNTRY_NAMES_EN: dict[str, str] = {
    "AE": "United Arab Emirates",
    "AR": "Argentina",
    "AT": "Austria",
    "AU": "Australia",
    "BE": "Belgium",
    "BR": "Brazil",
    "CA": "Canada",
    "CH": "Switzerland",
    "CL": "Chile",
    "CN": "China",
    "CO": "Colombia",
    "CZ": "Czechia",
    "DE": "Germany",
    "DK": "Denmark",
    "EG": "Egypt",
    "ES": "Spain",
    "FI": "Finland",
    "FR": "France",
    "GB": "United Kingdom",
    "GR": "Greece",
    "HK": "Hong Kong",
    "HR": "Croatia",
    "HU": "Hungary",
    "ID": "Indonesia",
    "IE": "Ireland",
    "IL": "Israel",
    "IN": "India",
    "IS": "Iceland",
    "IT": "Italy",
    "JP": "Japan",
    "KH": "Cambodia",
    "KR": "South Korea",
    "LA": "Laos",
    "LK": "Sri Lanka",
    "MA": "Morocco",
    "MM": "Myanmar",
    "MX": "Mexico",
    "MY": "Malaysia",
    "NL": "Netherlands",
    "NO": "Norway",
    "NP": "Nepal",
    "NZ": "New Zealand",
    "PE": "Peru",
    "PH": "Philippines",
    "PL": "Poland",
    "PT": "Portugal",
    "RO": "Romania",
    "RU": "Russia",
    "SA": "Saudi Arabia",
    "SE": "Sweden",
    "SG": "Singapore",
    "TH": "Thailand",
    "TR": "Turkey",
    "TW": "Taiwan",
    "UA": "Ukraine",
    "US": "United States",
    "VN": "Vietnam",
    "ZA": "South Africa",
}


# ---------------------------------------------------------------------------
# Lazy Two-Tier Offline Gazetteer Storage (zero cold-boot import overhead)
# ---------------------------------------------------------------------------
_GAZETTEER_LOCK = threading.Lock()
_GAZETTEER_LOADED = False

# Real approximate populations for major cities whose BUILTIN_PLACES seed entries
# were written into places.tsv.gz with a placeholder population of 10000.
_MAJOR_CITY_POP_OVERRIDES: dict[tuple[str, str, str], int] = {
    ("london", "england", "GB"): 8982000,
    ("london", "ontario", "CA"): 422324,
    ("paris", "ile-de-france", "FR"): 2161000,
    ("tokyo", "tokyo", "JP"): 13960000,
    ("berlin", "state of berlin", "DE"): 3669000,
    ("rome", "lazio", "IT"): 2873000,
    ("madrid", "madrid", "ES"): 3223000,
    ("amsterdam", "north holland", "NL"): 872680,
    ("vienna", "vienna", "AT"): 1911000,
    ("dublin", "leinster", "IE"): 592713,
    ("moscow", "moscow", "RU"): 12678000,
    ("warsaw", "mazovia", "PL"): 1790658,
    ("geneva", "geneva", "CH"): 203856,
    ("sydney", "new south wales", "AU"): 5312000,
    ("manchester", "england", "GB"): 553230,
    ("liverpool", "england", "GB"): 498042,
    ("birmingham", "england", "GB"): 1141816,
    ("glasgow", "scotland", "GB"): 635640,
    ("edinburgh", "scotland", "GB"): 524930,
    ("belfast", "northern ireland", "GB"): 343542,
    ("york", "england", "GB"): 210618,
    ("cambridge", "england", "GB"): 145700,
    ("oxford", "england", "GB"): 162100,
}

# Tier 1 compact tuple: (name, admin2, admin1, country, cc, lat, lon, pop, name_low, a2_low, a1_low, co_low)
_TIER1_ROWS: list[tuple[str, str, str, str, str, float, float, int, str, str, str, str]] = []
_TIER1_TREE: _NumPyCoordTree | None = None

# Tier 2 compact tuple: (name, fcode, radius_km, city, admin1, country, cc, lat, lon, name_low, city_low, co_low)
_TIER2_ROWS: list[tuple[str, str, float, str, str, str, str, float, float, str, str, str]] = []
_TIER2_COORDS: Any = None
_TIER2_RADII: Any = None


def _resolve_gazetteer_dir() -> Path:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(str(getattr(sys, "_MEIPASS"))) / "assets" / "gazetteer")
    candidates.append(Path(__file__).resolve().parent.parent.parent / "assets" / "gazetteer")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[-1]


def _ensure_gazetteer_loaded() -> None:
    global _GAZETTEER_LOADED, _TIER1_ROWS, _TIER1_TREE, _TIER2_ROWS, _TIER2_COORDS, _TIER2_RADII
    if _GAZETTEER_LOADED:
        return
    with _GAZETTEER_LOCK:
        if _GAZETTEER_LOADED:
            return

        gaz_dir = _resolve_gazetteer_dir()
        places_gz = gaz_dir / "places.tsv.gz"
        landmarks_gz = gaz_dir / "landmarks.tsv.gz"

        t1: list[tuple[str, str, str, str, str, float, float, int, str, str, str, str]] = []
        if places_gz.is_file():
            try:
                with gzip.open(places_gz, "rt", encoding="utf-8") as fh:
                    for line in fh:
                        cols = line.rstrip("\r\n").split("\t")
                        if len(cols) < 7:
                            continue
                        nm, a2, a1, co, cc = cols[0], cols[1], cols[2], cols[3], cols[4]
                        lat = float(cols[5])
                        lon = float(cols[6])
                        pop = int(cols[7]) if len(cols) > 7 and cols[7] else 0
                        nm_low = nm.lower()
                        a1_low = a1.lower()
                        if pop == 10000:
                            override_pop = _MAJOR_CITY_POP_OVERRIDES.get((nm_low, a1_low, cc))
                            if override_pop is not None:
                                pop = override_pop
                        t1.append(
                            (
                                nm, a2, a1, co, cc, lat, lon, pop,
                                nm_low, a2.lower(), a1_low, co.lower(),
                            )
                        )
            except Exception as exc:
                logger.warning("Failed loading places.tsv.gz (%s), falling back to BUILTIN_PLACES", exc)
                t1 = []

        if not t1:
            from src.core.gazetteer_data import BUILTIN_PLACES

            for p in BUILTIN_PLACES:
                a2, a1 = _normalize_admin(p[0], p[1], p[2], p[3], p[4])
                nm, co, cc = str(p[0]), str(p[3]), str(p[4])
                t1.append(
                    (
                        nm, a2, a1, co, cc, float(p[5]), float(p[6]), 10000,
                        nm.lower(), a2.lower(), a1.lower(), co.lower(),
                    )
                )

        t2: list[tuple[str, str, float, str, str, str, str, float, float, str, str, str]] = []
        if landmarks_gz.is_file():
            try:
                with gzip.open(landmarks_gz, "rt", encoding="utf-8") as fh:
                    for line in fh:
                        cols = line.rstrip("\r\n").split("\t")
                        if len(cols) < 9:
                            continue
                        nm, fcode = cols[0], cols[1]
                        rad = float(cols[2])
                        city, a1, co, cc = cols[3], cols[4], cols[5], cols[6]
                        lat = float(cols[7])
                        lon = float(cols[8])
                        t2.append(
                            (
                                nm, fcode, rad, city, a1, co, cc, lat, lon,
                                nm.lower(), city.lower(), co.lower(),
                            )
                        )
            except Exception as exc:
                logger.warning("Failed loading landmarks.tsv.gz: %s", exc)
                t2 = []

        _TIER1_ROWS = t1
        _TIER2_ROWS = t2
        if _ensure_numpy() and np is not None:
            if t1:
                _TIER1_TREE = _NumPyCoordTree(np.array([[r[5], r[6]] for r in t1], dtype=np.float64))
            if t2:
                _TIER2_COORDS = np.array([[r[7], r[8]] for r in t2], dtype=np.float64)
                _TIER2_RADII = np.array([r[2] for r in t2], dtype=np.float64)

        _GAZETTEER_LOADED = True


def _row_to_place_record(r: tuple[Any, ...]) -> PlaceRecord:
    return PlaceRecord(
        name=r[0],
        admin2=r[1],
        admin1=r[2],
        country=r[3],
        cc=r[4],
        lat=r[5],
        lon=r[6],
        pop=r[7],
    )


def _row_to_landmark_record(r: tuple[Any, ...]) -> LandmarkRecord:
    return LandmarkRecord(
        name=r[0],
        fcode=r[1],
        radius_km=r[2],
        city=r[3],
        admin1=r[4],
        country=r[5],
        cc=r[6],
        lat=r[7],
        lon=r[8],
    )


def _ensure_kdtree() -> tuple[Any, list[PlaceRecord]]:
    """Compatibility helper returning the Tier 1 coord tree and PlaceRecord list."""
    _ensure_gazetteer_loaded()
    return _TIER1_TREE, [_row_to_place_record(r) for r in _TIER1_ROWS]


def _is_latin_text(text: str) -> bool:
    """Returns True when all alphabetic characters belong to Latin scripts."""
    for ch in text or "":
        if ch.isalpha():
            if ord(ch) >= 0x0250 and "LATIN" not in unicodedata.name(ch, ""):
                return False
    return True


def _extract_english_nominatim_place(
    item: dict[str, Any], query: str = ""
) -> PlaceRecord:
    """Builds an English-normalized PlaceRecord from a Nominatim search or reverse entry."""
    addr = item.get("address") or {}
    if not isinstance(addr, dict):
        addr = {}
    nd = item.get("namedetails") or {}
    if not isinstance(nd, dict):
        nd = {}

    query_clean = (query or "").strip()
    query_leaf = query_clean.split(",")[0].strip() if query_clean else ""
    prefer_latin = _is_latin_text(query_clean) if query_clean else True

    poi_candidates = [
        nd.get("name:en"),
        nd.get("int_name"),
        nd.get("name:latin"),
        addr.get("leisure"),
        addr.get("park"),
        addr.get("tourism"),
        addr.get("attraction"),
        addr.get("historic"),
        addr.get("road"),
        addr.get("neighbourhood"),
        addr.get("suburb"),
        item.get("name"),
    ]
    city_candidates = [
        addr.get("city"),
        addr.get("town"),
        addr.get("village"),
        addr.get("hamlet"),
        addr.get("suburb"),
        addr.get("municipality"),
        nd.get("name:en"),
        nd.get("int_name"),
        item.get("name"),
    ]

    def _pick_best(cands: list[Any], *, allow_non_latin_fallback: bool = False) -> str:
        cleaned = [str(c).strip() for c in cands if c and str(c).strip()]
        if prefer_latin:
            for c in cleaned:
                if _is_latin_text(c):
                    return c
            return cleaned[0] if (allow_non_latin_fallback and cleaned) else ""
        return cleaned[0] if cleaned else ""

    city = _pick_best(city_candidates)
    poi = _pick_best(poi_candidates)
    if not city:
        city = query_leaf or poi or _pick_best(city_candidates, allow_non_latin_fallback=True) or query_clean

    cc = str(addr.get("country_code") or "").strip().upper()
    raw_country = str(addr.get("country") or "").strip()
    if cc in _ISO_COUNTRY_NAMES_EN:
        country = _ISO_COUNTRY_NAMES_EN[cc]
    elif raw_country and (not prefer_latin or _is_latin_text(raw_country)):
        country = raw_country
    else:
        country = cc

    if (
        query_leaf
        and _is_latin_text(query_leaf)
        and country
        and city.lower() == country.lower()
        and query_leaf.lower() != country.lower()
    ):
        city = query_leaf

    admin2 = str(addr.get("county") or addr.get("state_district") or "").strip()
    admin1 = str(addr.get("state") or addr.get("region") or "").strip()
    if prefer_latin:
        if admin2 and not _is_latin_text(admin2):
            admin2 = ""
        if admin1 and not _is_latin_text(admin1):
            admin1 = ""

    # Preserve street/park POI name as sublocation/name when distinct from city
    if poi and poi.lower() != city.lower() and poi.lower() != country.lower():
        name = poi
        subloc = poi
    else:
        name = city or query_clean
        subloc = ""

    return PlaceRecord(
        name=name,
        admin2=admin2,
        admin1=admin1,
        country=country,
        cc=cc,
        lat=float(item["lat"]),
        lon=float(item["lon"]),
        city=city or name,
        sublocation=subloc,
    )


def _extract_photon_feature(feature: dict[str, Any], query: str = "") -> PlaceRecord | None:
    """Builds an English-normalized PlaceRecord from a Komoot Photon GeoJSON feature."""
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    try:
        lon = float(coords[0])
        lat = float(coords[1])
    except (TypeError, ValueError):
        return None

    props = feature.get("properties") or {}
    if not isinstance(props, dict):
        return None

    prefer_latin = _is_latin_text(query) if query else True
    cc = str(props.get("countrycode") or "").strip().upper()
    raw_country = str(props.get("country") or "").strip()
    country = _ISO_COUNTRY_NAMES_EN.get(cc, raw_country if (not prefer_latin or _is_latin_text(raw_country)) else cc)

    admin1 = str(props.get("state") or "").strip()
    admin2 = str(props.get("county") or "").strip()
    if prefer_latin:
        if admin1 and not _is_latin_text(admin1):
            admin1 = ""
        if admin2 and not _is_latin_text(admin2):
            admin2 = ""

    city_raw = (
        props.get("city")
        or props.get("town")
        or props.get("village")
        or props.get("locality")
        or props.get("district")
        or props.get("county")
        or ""
    )
    city = str(city_raw or "").strip()
    street = str(props.get("street") or "").strip()
    housenumber = str(props.get("housenumber") or "").strip()
    prop_name = str(props.get("name") or "").strip()
    district = str(props.get("district") or props.get("locality") or "").strip()

    leaf = prop_name or (f"{housenumber} {street}".strip() if street and housenumber else street) or district or city
    if prefer_latin and leaf and not _is_latin_text(leaf):
        return None

    if not city:
        city = district or leaf
    if prefer_latin and city and not _is_latin_text(city):
        city = leaf

    # e.g. "Hare Lane, Claygate, England, United Kingdom" (district="Claygate" when city="Elmbridge")
    if district and district.lower() != leaf.lower() and district.lower() != city.lower():
        # Prefer human-friendly village/suburb (like Claygate) as city when Photon puts borough in city
        if props.get("locality") or props.get("district"):
            city = district

    subloc = leaf if (leaf and city and leaf.lower() != city.lower()) else ""
    return PlaceRecord(
        name=leaf or city,
        admin2=admin2,
        admin1=admin1,
        country=country,
        cc=cc,
        lat=lat,
        lon=lon,
        city=city or leaf,
        sublocation=subloc,
    )


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """Parses decimal lat/lon or DMS coordinates into a float tuple (lat, lon)."""
    clean = text.strip()
    if not clean:
        return None

    m_dec = re.match(
        r"^([+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*,\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?$",
        clean,
    )
    if m_dec:
        try:
            lat = float(m_dec.group(1))
            lon = float(m_dec.group(2))
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                return lat, lon
        except ValueError:
            pass

    m_compass = re.match(
        r"^(\d{1,2}(?:\.\d+)?)\s*°?\s*([NSns])\s*[,; ]\s*(\d{1,3}(?:\.\d+)?)\s*°?\s*([EWew])$",
        clean,
    )
    if m_compass:
        try:
            lat = float(m_compass.group(1)) * (-1.0 if m_compass.group(2).upper() == "S" else 1.0)
            lon = float(m_compass.group(3)) * (-1.0 if m_compass.group(4).upper() == "W" else 1.0)
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                return lat, lon
        except ValueError:
            pass

    dms_regex = (
        r"^(\d{1,2})[°\s]+(\d{1,2})['\s]+(\d{1,2}(?:\.\d+)?)\"?\s*([NSns])"
        r"[,;\s]+"
        r"(\d{1,3})[°\s]+(\d{1,2})['\s]+(\d{1,2}(?:\.\d+)?)\"?\s*([EWew])$"
    )
    m_dms = re.match(dms_regex, clean)
    if m_dms:
        try:
            d_lat = float(m_dms.group(1)) + float(m_dms.group(2)) / 60.0 + float(m_dms.group(3)) / 3600.0
            if m_dms.group(4).upper() == "S":
                d_lat = -d_lat
            d_lon = float(m_dms.group(5)) + float(m_dms.group(6)) / 60.0 + float(m_dms.group(7)) / 3600.0
            if m_dms.group(8).upper() == "W":
                d_lon = -d_lon
            if -90.0 <= d_lat <= 90.0 and -180.0 <= d_lon <= 180.0:
                return d_lat, d_lon
        except ValueError:
            pass

    return None


def search_places_offline(
    query: str,
    limit: int = 12,
    db_engine: Any = None,
    *,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> list[dict[str, Any]]:
    """
    Fast multi-source local matching:
    1. Distinct places already tagged in `catalog.db` (`media` table, < 5 ms).
    2. Persistent `saved_places` discoveries in `catalog.db`.
    3. Two-tier offline gazetteer (Tier 2 landmarks + Tier 1 cities500/UK settlements),
       with gentle proximity bias when `(bias_lat, bias_lon)` is available.
    """
    clean = query.strip()
    if not clean:
        return []

    _ensure_gazetteer_loaded()

    q_lower = clean.lower()
    q_leaf = q_lower.split(",")[0].strip()
    query_is_latin = _is_latin_text(clean)
    has_bias = bias_lat is not None and bias_lon is not None
    cos_bias = math.cos(math.radians(float(bias_lat))) if has_bias else 1.0

    def _prox_penalty(lat: float | None, lon: float | None) -> float:
        if not has_bias or lat is None or lon is None:
            return 0.0
        d_la = float(lat) - float(bias_lat)  # type: ignore[arg-type]
        d_lo = (float(lon) - float(bias_lon)) * cos_bias  # type: ignore[arg-type]
        # Scale gently: nearby (within ~50 km) gets ~0, far away gets up to +1.8 tier penalty
        return min(1.8, math.sqrt(d_la * d_la + d_lo * d_lo) * 0.15)

    # Sort key: (tier_score, pop_or_prox_rank, len_name, name)
    matches: list[tuple[float, float, int, dict[str, Any]]] = []
    seen_addresses: set[str] = set()

    # 1. Existing library places in catalog.db (instant top suggestions)
    if db_engine is not None:
        lib_hits = search_library_places(db_engine, clean, limit=min(6, limit))
        for item in lib_hits:
            fmt = str(item.get("formatted_address") or "").strip()
            if not fmt or fmt.lower() in seen_addresses:
                continue
            seen_addresses.add(fmt.lower())
            nm_low = str(item.get("name") or "").lower()
            tier = -1.0 if nm_low.startswith(q_leaf) else 1.5
            matches.append((tier, -float(item.get("count") or 0), len(fmt), item))

    # 2. Cached discoveries in saved_places
    if db_engine is not None:
        try:
            conn = db_engine.catalog_conn()
            like_pat = f"%{clean}%"
            rows = conn.execute(
                """
                SELECT name, admin2, admin1, country, cc, lat, lon, formatted_address
                FROM saved_places
                WHERE name LIKE ? OR formatted_address LIKE ?
                LIMIT 20;
                """,
                (like_pat, like_pat),
            ).fetchall()
            for r in rows:
                rec = PlaceRecord(
                    name=str(r["name"]),
                    admin2=str(r["admin2"] or ""),
                    admin1=str(r["admin1"] or ""),
                    country=str(r["country"] or ""),
                    cc=str(r["cc"] or ""),
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                )
                fmt_raw = str(r["formatted_address"] or "").strip() or rec.formatted_address
                if query_is_latin and (not _is_latin_text(rec.name) or not _is_latin_text(fmt_raw)):
                    continue
                if fmt_raw.lower() in seen_addresses:
                    continue
                seen_addresses.add(fmt_raw.lower())
                d = rec.to_dict()
                d["formatted_address"] = fmt_raw
                tier = 0.0 if rec.name.lower().startswith(q_leaf) else 4.0
                matches.append((tier + _prox_penalty(rec.lat, rec.lon), 0.0, len(rec.name), d))
        except Exception:
            pass

    # 3. Tier 2 Landmarks & Parks
    for r in _TIER2_ROWS:
        name_low, city_low, co_low = r[9], r[10], r[11]
        if q_leaf == name_low:
            base = 0.2
        elif name_low.startswith(q_leaf):
            base = 1.2
        elif q_leaf in name_low:
            base = 3.2
        elif city_low and q_leaf in city_low and ("," in q_lower or len(q_leaf) >= 4):
            base = 6.5
        elif co_low and q_leaf in co_low:
            base = 8.5
        else:
            continue
        lm = _row_to_landmark_record(r)
        fmt = lm.formatted_address
        if fmt.lower() in seen_addresses:
            continue
        seen_addresses.add(fmt.lower())
        matches.append((base + _prox_penalty(lm.lat, lm.lon), 0.0, len(lm.name), lm.to_dict()))

    # 4. Tier 1 Populated Places (cities500 + UK villages/suburbs)
    # Use a bounded heap/list scan so 270k rows still finish in ~10-20ms
    comma_parts = [p.strip().lower() for p in q_lower.split(",") if p.strip()]
    leaf_q = comma_parts[0] if comma_parts else q_lower
    tail_q = comma_parts[1] if len(comma_parts) > 1 else ""

    t1_cands: list[tuple[float, float, int, tuple[Any, ...]]] = []
    for r in _TIER1_ROWS:
        name_low, a2_low, a1_low, co_low = r[8], r[9], r[10], r[11]
        if name_low == leaf_q:
            base = 0.0
        elif name_low.startswith(leaf_q):
            base = 1.0
        elif leaf_q in name_low:
            base = 3.0
        elif not tail_q and a2_low and leaf_q in a2_low:
            base = 5.5
        elif not tail_q and a1_low and leaf_q in a1_low:
            base = 6.5
        elif not tail_q and co_low and leaf_q in co_low:
            base = 8.0
        else:
            continue

        if tail_q:
            if not (
                tail_q in a2_low
                or tail_q in a1_low
                or tail_q in co_low
                or tail_q == r[4].lower()
            ):
                continue

        pop = r[7]
        prox = _prox_penalty(r[5], r[6])
        pop_rank = -math.log10(max(10, pop)) * 0.25
        t1_cands.append((base + prox, pop_rank, len(r[0]), r))

    t1_cands.sort(key=lambda x: (x[0], x[1], x[2], x[3][0]))
    for score, pop_rank, nm_len, r in t1_cands[: max(limit * 2, 24)]:
        rec = _row_to_place_record(r)
        fmt = rec.formatted_address
        if fmt.lower() in seen_addresses:
            continue
        seen_addresses.add(fmt.lower())
        matches.append((score, pop_rank, nm_len, rec.to_dict()))

    matches.sort(key=lambda item: (item[0], item[1], item[2], str(item[3].get("name") or "")))
    return [m[3] for m in matches[:limit]]


def save_place_to_db(db_engine: Any, place_dict: dict[str, Any]) -> None:
    """Caches a newly discovered place into catalog.db's saved_places table."""
    if db_engine is None:
        return
    name = str(place_dict.get("name") or "").strip()
    if not name:
        return
    lat = float(place_dict.get("lat") or 0.0)
    lon = float(place_dict.get("lon") or 0.0)
    fmt = str(place_dict.get("formatted_address") or f"{name}")
    source = str(place_dict.get("source") or "nominatim")

    try:
        import time

        with db_engine.write_lock:
            conn = db_engine.catalog_conn()
            conn.execute(
                """
                INSERT OR IGNORE INTO saved_places (
                    name, admin2, admin1, country, cc, lat, lon, formatted_address, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    name,
                    str(place_dict.get("admin2") or ""),
                    str(place_dict.get("admin1") or ""),
                    str(place_dict.get("country") or ""),
                    str(place_dict.get("cc") or ""),
                    lat,
                    lon,
                    fmt,
                    source,
                    time.time(),
                ),
            )
            conn.commit()
    except Exception as exc:
        logger.debug("Could not cache saved_place: %s", exc)


def _query_photon_forward(
    query: str,
    *,
    timeout: float = 4.0,
    limit: int = 6,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> tuple[list[dict[str, Any]], str]:
    params: dict[str, str] = {
        "q": query,
        "limit": str(limit),
        "lang": "en",
    }
    if bias_lat is not None and bias_lon is not None:
        params["lat"] = f"{float(bias_lat):.5f}"
        params["lon"] = f"{float(bias_lon):.5f}"
    url = "https://photon.komoot.io/api/?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "EssentialsPhotoGallery/1.0 (Desktop Gallery Geotagger)",
            "Accept-Language": "en",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                return [], "error"
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.debug("Photon forward search network/timeout for %s: %s", query, exc)
        return [], "offline"
    except Exception as exc:
        logger.debug("Photon forward search error for %s: %s", query, exc)
        return [], "error"

    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        return [], "error"

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for feat in payload["features"]:
        if not isinstance(feat, dict):
            continue
        rec = _extract_photon_feature(feat, query)
        if rec is None:
            continue
        p_dict = rec.to_dict()
        p_dict["source"] = "photon"
        fmt_key = p_dict["formatted_address"].lower()
        if fmt_key not in seen:
            seen.add(fmt_key)
            results.append(p_dict)
    return results, ("ok" if results else "empty")


def _query_nominatim_forward(
    query: str,
    *,
    timeout: float = 4.0,
    limit: int = 6,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> tuple[list[dict[str, Any]], str]:
    params: dict[str, str] = {
        "format": "jsonv2",
        "addressdetails": "1",
        "namedetails": "1",
        "accept-language": "en",
        "limit": str(limit),
        "q": query,
    }
    if bias_lat is not None and bias_lon is not None:
        # Soft ~50 km viewbox bias without bounded=1 so global places still match
        d_lat = 0.45
        d_lon = 0.65
        params["viewbox"] = (
            f"{float(bias_lon) - d_lon:.4f},{float(bias_lat) + d_lat:.4f},"
            f"{float(bias_lon) + d_lon:.4f},{float(bias_lat) - d_lat:.4f}"
        )
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "EssentialsPhotoGallery/1.0 (Desktop Gallery Geotagger)",
            "Accept-Language": "en",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                return [], "error"
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.debug("Nominatim forward search network/timeout for %s: %s", query, exc)
        return [], "offline"
    except Exception as exc:
        logger.debug("Nominatim forward search error for %s: %s", query, exc)
        return [], "error"

    if not isinstance(payload, list):
        return [], "error"

    results: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            rec = _extract_english_nominatim_place(item, query)
        except (KeyError, TypeError, ValueError):
            continue
        p_dict = rec.to_dict()
        p_dict["source"] = "nominatim"
        results.append(p_dict)
    return results, ("ok" if results else "empty")


def search_places_online_status(
    query: str,
    db_engine: Any = None,
    timeout: float = 4.0,
    limit: int = 6,
    *,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """
    Hybrid online forward search:
    1. Queries Komoot Photon (typo/fuzzy type-ahead autocomplete with optional lat/lon bias).
    2. Falls back to OpenStreetMap Nominatim when Photon returns empty or fails.
    3. Caches hits into `saved_places` and returns `(results, status)` where `status` is
       `'ok'`, `'empty'`, `'offline'`, or `'error'`.
    """
    clean = query.strip()
    if not clean or len(clean) < 2:
        return [], "empty"

    p_res, p_status = _query_photon_forward(
        clean, timeout=timeout, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon
    )
    if p_res:
        if db_engine is not None:
            for item in p_res:
                save_place_to_db(db_engine, item)
        return p_res, "ok"

    n_res, n_status = _query_nominatim_forward(
        clean, timeout=timeout, limit=limit, bias_lat=bias_lat, bias_lon=bias_lon
    )
    if n_res:
        if db_engine is not None:
            for item in n_res:
                save_place_to_db(db_engine, item)
        return n_res, "ok"

    if p_status == "empty" or n_status == "empty":
        return [], "empty"
    if p_status == "offline" or n_status == "offline":
        return [], "offline"
    return [], "error"


def search_places_online(
    query: str,
    db_engine: Any = None,
    timeout: float = 4.0,
    limit: int = 6,
    *,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> list[dict[str, Any]]:
    """
    Queries Photon (with Nominatim fallback) for streets, POIs, postcodes, and towns,
    and caches discovered places permanently into catalog.db's saved_places table.
    """
    results, _status = search_places_online_status(
        query,
        db_engine=db_engine,
        timeout=timeout,
        limit=limit,
        bias_lat=bias_lat,
        bias_lon=bias_lon,
    )
    return results


def reverse_geocode(
    lat: float,
    lon: float,
    db_engine: Any = None,
) -> dict[str, Any]:
    """
    Two-tier offline reverse geocoding:
    1. Check ~100 m SQLite online reverse-geocode grid cache if `db_engine` is provided.
    2. Check Tier 2 Landmarks & Parks (`landmarks.tsv.gz`): if `(lat, lon)` falls inside a
       landmark's radius, return `sublocation = landmark.name`, `city = landmark.city`,
       `formatted_address = "<Landmark>, <City>, <State>, <Country>"`.
    3. Check `saved_places` within ~1.5 km.
    4. Query Tier 1 `cities500` + UK settlements via `cos(lat)`-scaled `_NumPyCoordTree`.
    """
    f_lat = float(lat)
    f_lon = float(lon)
    cos_lat = math.cos(math.radians(f_lat))

    # 1. Check ~100 m SQLite reverse cache
    if db_engine is not None:
        cached = get_cached_reverse_grid(db_engine, f_lat, f_lon)
        if cached is not None:
            return cached

    _ensure_gazetteer_loaded()

    # 2. Check Tier 2 Landmarks & Parks radius containment
    if _TIER2_ROWS:
        best_lm_idx = -1
        best_lm_score = 1e9
        if _ensure_numpy() and np is not None and _TIER2_COORDS is not None and len(_TIER2_COORDS) > 0:
            # Fast bounding-box prefilter (~0.3 deg) before exact haversine
            d_la = np.abs(_TIER2_COORDS[:, 0] - f_lat)
            d_lo = np.abs(_TIER2_COORDS[:, 1] - f_lon) * max(0.2, abs(cos_lat))
            cand_indices = np.where((d_la <= 0.35) & (d_lo <= 0.35))[0]
            for idx in cand_indices:
                r = _TIER2_ROWS[int(idx)]
                dist_km = _haversine_km(f_lat, f_lon, r[7], r[8])
                rad_km = r[2]
                if dist_km <= rad_km:
                    # Prefer tighter/more specific landmarks, then normalized distance ratio
                    score = (dist_km / max(0.1, rad_km)) + (rad_km * 0.05)
                    if score < best_lm_score:
                        best_lm_score = score
                        best_lm_idx = int(idx)
        else:
            for idx, r in enumerate(_TIER2_ROWS):
                if abs(r[7] - f_lat) > 0.35 or abs(r[8] - f_lon) * max(0.2, abs(cos_lat)) > 0.35:
                    continue
                dist_km = _haversine_km(f_lat, f_lon, r[7], r[8])
                if dist_km <= r[2]:
                    score = (dist_km / max(0.1, r[2])) + (r[2] * 0.05)
                    if score < best_lm_score:
                        best_lm_score = score
                        best_lm_idx = idx

        if best_lm_idx >= 0:
            return _row_to_landmark_record(_TIER2_ROWS[best_lm_idx]).to_dict()

    # 3. Check saved_places table for closest cached discovery (within ~1.5 km, cos(lat)-scaled)
    if db_engine is not None:
        try:
            conn = db_engine.catalog_conn()
            cos_sq = cos_lat * cos_lat
            rows = conn.execute(
                """
                SELECT name, admin2, admin1, country, cc, lat, lon, formatted_address
                FROM saved_places
                ORDER BY ((lat - ?) * (lat - ?) + (lon - ?) * (lon - ?) * ?) ASC
                LIMIT 1;
                """,
                (f_lat, f_lat, f_lon, f_lon, cos_sq),
            ).fetchall()
            if rows:
                r = rows[0]
                if _haversine_km(f_lat, f_lon, float(r["lat"]), float(r["lon"])) <= 1.5:
                    rec = PlaceRecord(
                        name=str(r["name"]),
                        admin2=str(r["admin2"] or ""),
                        admin1=str(r["admin1"] or ""),
                        country=str(r["country"] or ""),
                        cc=str(r["cc"] or ""),
                        lat=float(r["lat"]),
                        lon=float(r["lon"]),
                    )
                    out = rec.to_dict()
                    if r["formatted_address"]:
                        out["formatted_address"] = str(r["formatted_address"])
                    return out
        except Exception:
            pass

    # 4. Fast vectorized NumPy nearest neighbor on Tier 1 places (cos(lat)-scaled)
    if _TIER1_TREE is not None and _ensure_numpy() and _TIER1_ROWS:
        _dist, idx = _TIER1_TREE.query([f_lat, f_lon], k=1)
        if 0 <= idx < len(_TIER1_ROWS):
            return _row_to_place_record(_TIER1_ROWS[idx]).to_dict()

    # 5. Pure Python cos(lat)-scaled distance fallback
    if _TIER1_ROWS:
        best_r = _TIER1_ROWS[0]
        best_dist = 1e9
        for r in _TIER1_ROWS:
            d_lat = r[5] - f_lat
            d_lon = (r[6] - f_lon) * cos_lat
            d = d_lat * d_lat + d_lon * d_lon
            if d < best_dist:
                best_dist = d
                best_r = r
        return _row_to_place_record(best_r).to_dict()

    return PlaceRecord("Unknown", "", "", "", "", f_lat, f_lon).to_dict()


def reverse_geocode_online(
    lat: float,
    lon: float,
    db_engine: Any = None,
    timeout: float = 4.0,
) -> tuple[dict[str, Any] | None, str]:
    """
    On-demand online reverse geocoding for exact park, landmark, or neighbourhood refinement.
    Checks ~100 m SQLite grid cache first (`status == 'cached'`), then queries Komoot Photon
    reverse with OpenStreetMap Nominatim fallback. Returns `(place_dict | None, status)` where
    `status` is `'cached'`, `'ok'`, `'empty'`, `'offline'`, or `'error'`.
    """
    f_lat = float(lat)
    f_lon = float(lon)
    if db_engine is not None:
        cached = get_cached_reverse_grid(db_engine, f_lat, f_lon)
        if cached is not None:
            return cached, "cached"

    # 1. Komoot Photon reverse
    p_status = "error"
    p_url = f"https://photon.komoot.io/reverse?lat={f_lat:.6f}&lon={f_lon:.6f}&lang=en"
    try:
        req = urllib.request.Request(
            p_url,
            headers={
                "User-Agent": "EssentialsPhotoGallery/1.0 (Desktop Gallery Geotagger)",
                "Accept-Language": "en",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                feats = payload.get("features") if isinstance(payload, dict) else None
                if isinstance(feats, list) and feats:
                    rec = _extract_photon_feature(feats[0])
                    if rec is not None:
                        p_dict = rec.to_dict()
                        p_dict["source"] = "photon_rev"
                        if db_engine is not None:
                            save_cached_reverse_grid(db_engine, f_lat, f_lon, p_dict)
                        return p_dict, "ok"
                p_status = "empty"
    except (urllib.error.URLError, TimeoutError, OSError):
        p_status = "offline"
    except Exception:
        p_status = "error"

    # 2. Nominatim reverse fallback
    n_status = "error"
    n_url = (
        f"https://nominatim.openstreetmap.org/reverse"
        f"?format=jsonv2&addressdetails=1&namedetails=1&accept-language=en&zoom=16"
        f"&lat={f_lat:.6f}&lon={f_lon:.6f}"
    )
    try:
        req = urllib.request.Request(
            n_url,
            headers={
                "User-Agent": "EssentialsPhotoGallery/1.0 (Desktop Gallery Geotagger)",
                "Accept-Language": "en",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                if isinstance(payload, dict) and payload.get("lat") is not None:
                    rec = _extract_english_nominatim_place(payload)
                    p_dict = rec.to_dict()
                    p_dict["source"] = "nominatim_rev"
                    if db_engine is not None:
                        save_cached_reverse_grid(db_engine, f_lat, f_lon, p_dict)
                    return p_dict, "ok"
                n_status = "empty"
    except (urllib.error.URLError, TimeoutError, OSError):
        n_status = "offline"
    except Exception:
        n_status = "error"

    if p_status == "empty" or n_status == "empty":
        return None, "empty"
    if p_status == "offline" or n_status == "offline":
        return None, "offline"
    return None, "error"


def resolve_location_hierarchy(
    lat: float | None,
    lon: float | None,
    location_name: str | None = None,
    *,
    db_engine: Any = None,
    cache: dict[tuple[float, float], tuple[str | None, str | None, str | None, str | None]] | None = None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """
    Resolve `(country, state, city, formatted_address)` from `(lat, lon)` via offline
    `reverse_geocode()`, keeping Left Nav Places tidy (`Country -> State -> City`) while
    preserving sublocation/landmark labels (`Richmond Park, Richmond, England, United Kingdom`)
    in `formatted_address`.
    """
    country: str = ""
    state: str = ""
    city: str = ""
    fmt: str = str(location_name or "").strip()

    if lat is not None and lon is not None:
        try:
            f_lat = float(lat)
            f_lon = float(lon)
            cache_key = (round(f_lat, 3), round(f_lon, 3))
            cached_val = cache.get(cache_key) if cache is not None else None
            if cached_val is not None:
                c_co, c_st, c_ct, c_fm = cached_val
                return (c_co, c_st, c_ct, fmt or c_fm)
            rev = reverse_geocode(f_lat, f_lon, db_engine=db_engine)
            if rev:
                country = str(rev.get("country") or "").strip()
                raw_state = str(rev.get("state") or rev.get("admin1") or "").strip()
                city = str(rev.get("city") or rev.get("name") or "").strip()
                _, state = _normalize_admin(city, "", raw_state, country, str(rev.get("cc") or ""))
                if not fmt:
                    fmt = str(rev.get("formatted_address") or "").strip()
            if cache is not None:
                cache[cache_key] = (country or None, state or None, city or None, fmt or None)
        except Exception:
            pass

    if not country and not state and not city and fmt:
        parts = [p.strip() for p in fmt.split(",") if p.strip()]
        if len(parts) >= 4:
            # Sublocation, City, State, Country
            city = parts[1]
            country = parts[-1]
            _, state = _normalize_admin(city, "", parts[-2], country, "")
        elif len(parts) == 3:
            city = parts[0]
            country = parts[-1]
            _, state = _normalize_admin(city, "", parts[-2], country, "")
        elif len(parts) == 2:
            city = parts[0]
            country = parts[1]
        elif len(parts) == 1:
            country = parts[0]

    return (
        country or None,
        state or None,
        city or None,
        fmt or None,
    )


def refresh_offline_place_names(
    db_engine: Any,
    *,
    progress_cb: Any = None,
    cancel_check: Any = None,
    batch_size: int = 1000,
) -> tuple[int, int]:
    """
    Re-resolve place names for all active geotagged `media` rows using the offline
    two-tier gazetteer (`cities500` + landmarks/parks) and cached SQLite grid entries.
    """
    from src.db.geotag_ops import refresh_offline_place_names as _db_refresh_offline_place_names

    return _db_refresh_offline_place_names(
        db_engine,
        resolver_fn=resolve_location_hierarchy,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
        batch_size=batch_size,
    )


def resolve_location_query(
    query: str,
    allow_network: bool = True,
    db_engine: Any = None,
    *,
    bias_lat: float | None = None,
    bias_lon: float | None = None,
) -> tuple[float | None, float | None, str]:
    """
    Main entry point for resolving user geotag queries across Essentials Photo Gallery.
    Returns (lat, lon, formatted_address).
    """
    clean = query.strip()
    if not clean:
        return None, None, ""

    # 1. Explicit coordinate check
    coords = parse_coordinates(clean)
    if coords is not None:
        lat, lon = coords
        rev = reverse_geocode(lat, lon, db_engine=db_engine)
        label = rev["formatted_address"] if rev else f"{lat:.4f}°, {lon:.4f}°"
        return lat, lon, label

    # 2. Offline library places + saved_places + two-tier gazetteer
    offline_matches = search_places_offline(
        clean, limit=1, db_engine=db_engine, bias_lat=bias_lat, bias_lon=bias_lon
    )
    if offline_matches:
        top = offline_matches[0]
        return top["lat"], top["lon"], top["formatted_address"]

    # 3. Optional online Photon + Nominatim fallback
    if allow_network:
        online_matches = search_places_online(
            clean,
            db_engine=db_engine,
            timeout=2.5,
            limit=1,
            bias_lat=bias_lat,
            bias_lon=bias_lon,
        )
        if online_matches:
            top = online_matches[0]
            return top["lat"], top["lon"], top["formatted_address"]

    # 4. Fallback: preserve location name string without coordinates
    return None, None, clean
