"""
Build compact two-tier offline gazetteer assets for Essentials Photo Gallery (v0.27.0):
  1. assets/gazetteer/places.tsv.gz    - Tier 1 populated places (GeoNames cities500 + UK PPL/PPLX + BUILTIN_PLACES)
  2. assets/gazetteer/landmarks.tsv.gz - Tier 2 curated parks, reserves, beaches, castles, museums & airports

Run:
    python scripts/build_gazetteer.py
"""

from __future__ import annotations

import gzip
import io
import math
import re
import sys
import tempfile
import unicodedata
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.core.gazetteer_data import BUILTIN_PLACES

OUT_DIR = ROOT / "assets" / "gazetteer"
CACHE_DIR = Path(tempfile.gettempdir()) / "epg_geonames_cache"

LANDMARK_COUNTRIES = (
    "GB", "IE", "FR", "IT", "ES", "DE", "NL", "BE", "CH", "AT",
    "PT", "GR", "NO", "SE", "DK", "IS", "CA", "AU", "NZ", "JP",
    "SG", "TH", "AE",
)

LANDMARK_FCODES: dict[str, float] = {
    "PRK": 0.55,
    "RESN": 1.4,
    "RES": 1.2,
    "BCH": 0.5,
    "CSTL": 0.35,
    "PAL": 0.35,
    "MUS": 0.25,
    "AIRP": 1.4,
    "GDN": 0.45,
}

# Curated high-notoriety parks, landmarks, reserves & airports with calibrated radii (km)
# (name, fcode, radius_km, city, admin1, country, cc, lat, lon)
CURATED_LANDMARKS: list[tuple[str, str, float, str, str, str, str, float, float]] = [
    # UK Parks, Gardens & Landmarks
    ("Richmond Park", "PRK", 2.2, "Richmond", "England", "United Kingdom", "GB", 51.4427, -0.2837),
    ("Kew Gardens", "GDN", 1.0, "Richmond", "England", "United Kingdom", "GB", 51.4787, -0.2956),
    ("Bushy Park", "PRK", 1.0, "Teddington", "England", "United Kingdom", "GB", 51.4166, -0.3460),
    ("Hampton Court Palace", "PAL", 0.7, "East Molesey", "England", "United Kingdom", "GB", 51.4036, -0.3377),
    ("Hampton Court Park", "PRK", 1.1, "Kingston upon Thames", "England", "United Kingdom", "GB", 51.4056, -0.3205),
    ("Hyde Park", "PRK", 1.2, "London", "England", "United Kingdom", "GB", 51.5073, -0.1657),
    ("Kensington Gardens", "PRK", 0.8, "London", "England", "United Kingdom", "GB", 51.5070, -0.1792),
    ("Regent's Park", "PRK", 1.1, "London", "England", "United Kingdom", "GB", 51.5313, -0.1570),
    ("St James's Park", "PRK", 0.5, "London", "England", "United Kingdom", "GB", 51.5025, -0.1348),
    ("Green Park", "PRK", 0.4, "London", "England", "United Kingdom", "GB", 51.5040, -0.1438),
    ("Hampstead Heath", "PRK", 1.6, "London", "England", "United Kingdom", "GB", 51.5608, -0.1650),
    ("Greenwich Park", "PRK", 0.8, "Greenwich", "England", "United Kingdom", "GB", 51.4769, -0.0005),
    ("Battersea Park", "PRK", 0.7, "London", "England", "United Kingdom", "GB", 51.4793, -0.1565),
    ("Windsor Great Park", "PRK", 3.2, "Windsor", "England", "United Kingdom", "GB", 51.4419, -0.6144),
    ("Box Hill", "PRK", 1.8, "Dorking", "England", "United Kingdom", "GB", 51.2546, -0.3052),
    ("Wisley Gardens", "GDN", 0.8, "Woking", "England", "United Kingdom", "GB", 51.3133, -0.4742),
    ("Painshill Park", "PRK", 0.8, "Cobham", "England", "United Kingdom", "GB", 51.3312, -0.4202),
    ("Claremont Landscape Garden", "GDN", 0.6, "Esher", "England", "United Kingdom", "GB", 51.3572, -0.3700),
    ("Nonsuch Park", "PRK", 0.8, "Epsom", "England", "United Kingdom", "GB", 51.3585, -0.2335),
    ("Wimbledon Common", "PRK", 1.6, "Wimbledon", "England", "United Kingdom", "GB", 51.4342, -0.2323),
    ("Tower of London", "CSTL", 0.35, "London", "England", "United Kingdom", "GB", 51.5081, -0.0759),
    ("Buckingham Palace", "PAL", 0.35, "London", "England", "United Kingdom", "GB", 51.5014, -0.1419),
    ("British Museum", "MUS", 0.25, "London", "England", "United Kingdom", "GB", 51.5194, -0.1270),
    ("Natural History Museum", "MUS", 0.25, "London", "England", "United Kingdom", "GB", 51.4967, -0.1764),
    ("Heathrow Airport", "AIRP", 2.5, "London", "England", "United Kingdom", "GB", 51.4700, -0.4543),
    ("Gatwick Airport", "AIRP", 2.0, "Crawley", "England", "United Kingdom", "GB", 51.1537, -0.1821),
    ("Stonehenge", "MNMT", 0.8, "Salisbury", "England", "United Kingdom", "GB", 51.1789, -1.8262),
    ("Edinburgh Castle", "CSTL", 0.4, "Edinburgh", "Scotland", "United Kingdom", "GB", 55.9486, -3.1999),
    ("Arthur's Seat", "PRK", 1.2, "Edinburgh", "Scotland", "United Kingdom", "GB", 55.9441, -3.1618),
    # US & Canada Major Parks, Landmarks & Airports
    ("Central Park", "PRK", 1.8, "New York", "New York", "United States", "US", 40.7829, -73.9654),
    ("Prospect Park", "PRK", 1.1, "Brooklyn", "New York", "United States", "US", 40.6602, -73.9690),
    ("Statue of Liberty", "MNMT", 0.5, "New York", "New York", "United States", "US", 40.6892, -74.0445),
    ("Golden Gate Park", "PRK", 2.0, "San Francisco", "California", "United States", "US", 37.7694, -122.4862),
    ("Golden Gate Bridge", "MNMT", 1.0, "San Francisco", "California", "United States", "US", 37.8199, -122.4783),
    ("Yosemite Valley", "RESN", 6.0, "Yosemite Village", "California", "United States", "US", 37.7456, -119.5936),
    ("Yellowstone National Park", "RESN", 25.0, "West Yellowstone", "Wyoming", "United States", "US", 44.4280, -110.5885),
    ("Grand Canyon National Park", "RESN", 15.0, "Grand Canyon Village", "Arizona", "United States", "US", 36.1069, -112.1129),
    ("Zion National Park", "RESN", 10.0, "Springdale", "Utah", "United States", "US", 37.2982, -113.0263),
    ("Griffith Park", "PRK", 2.5, "Los Angeles", "California", "United States", "US", 34.1366, -118.2942),
    ("Disneyland", "PRK", 1.0, "Anaheim", "California", "United States", "US", 33.8121, -117.9190),
    ("Walt Disney World", "PRK", 4.5, "Orlando", "Florida", "United States", "US", 28.3852, -81.5639),
    ("National Mall", "PRK", 1.4, "Washington", "District of Columbia", "United States", "US", 38.8895, -77.0353),
    ("JFK Airport", "AIRP", 2.5, "New York", "New York", "United States", "US", 40.6413, -73.7781),
    ("LAX Airport", "AIRP", 2.2, "Los Angeles", "California", "United States", "US", 33.9416, -118.4085),
    ("San Francisco Airport", "AIRP", 2.2, "San Francisco", "California", "United States", "US", 37.6213, -122.3790),
    ("Stanley Park", "PRK", 1.8, "Vancouver", "British Columbia", "Canada", "CA", 49.3043, -123.1443),
    ("Banff National Park", "RESN", 15.0, "Banff", "Alberta", "Canada", "CA", 51.4968, -115.9281),
    # Global Icons
    ("Eiffel Tower", "MNMT", 0.45, "Paris", "Ile-de-France", "France", "FR", 48.8584, 2.2945),
    ("Louvre Museum", "MUS", 0.35, "Paris", "Ile-de-France", "France", "FR", 48.8606, 2.3376),
    ("Jardin du Luxembourg", "PRK", 0.55, "Paris", "Ile-de-France", "France", "FR", 48.8462, 2.3372),
    ("Palace of Versailles", "PAL", 1.4, "Versailles", "Ile-de-France", "France", "FR", 48.8049, 2.1204),
    ("Colosseum", "MNMT", 0.35, "Rome", "Lazio", "Italy", "IT", 41.8902, 12.4922),
    ("Vatican Museums", "MUS", 0.35, "Rome", "Lazio", "Italy", "IT", 41.9065, 12.4536),
    ("Park Guell", "PRK", 0.6, "Barcelona", "Catalonia", "Spain", "ES", 41.4145, 2.1527),
    ("Retiro Park", "PRK", 0.9, "Madrid", "Madrid", "Spain", "ES", 40.4153, -3.6845),
    ("Vondelpark", "PRK", 0.9, "Amsterdam", "North Holland", "Netherlands", "NL", 52.3579, 4.8686),
    ("Tiergarten", "PRK", 1.3, "Berlin", "Berlin", "Germany", "DE", 52.5145, 13.3501),
    ("English Garden", "PRK", 1.8, "Munich", "Bavaria", "Germany", "DE", 48.1642, 11.6056),
    ("Taj Mahal", "MNMT", 0.6, "Agra", "Uttar Pradesh", "India", "IN", 27.1751, 78.0421),
    ("Gardens by the Bay", "GDN", 0.8, "Singapore", "Singapore", "Singapore", "SG", 1.2816, 103.8636),
    ("Sydney Opera House", "MNMT", 0.35, "Sydney", "New South Wales", "Australia", "AU", -33.8568, 151.2153),
    ("Royal Botanic Garden Sydney", "GDN", 0.7, "Sydney", "New South Wales", "Australia", "AU", -33.8642, 151.2166),
    ("Bondi Beach", "BCH", 0.8, "Sydney", "New South Wales", "Australia", "AU", -33.8915, 151.2767),
    ("Shinjuku Gyoen", "GDN", 0.7, "Tokyo", "Tokyo", "Japan", "JP", 35.6852, 139.7101),
    ("Ueno Park", "PRK", 0.8, "Tokyo", "Tokyo", "Japan", "JP", 35.7140, 139.7741),
]

_NOISE_SUBSTRINGS = (
    "historical",
    "hotel",
    "apartments",
    "inn ",
    "hostel",
    "memorial hospital",
    "road",
    "street",
    "avenue",
    "lane",
    "car park",
    "parking",
    "the royal parks",
)


def _is_latin(text: str) -> bool:
    for ch in text or "":
        if ch.isalpha():
            if ord(ch) >= 0x0250 and "LATIN" not in unicodedata.name(ch, ""):
                return False
    return True


def _download_cached(filename: str) -> bytes:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    target = CACHE_DIR / filename
    if target.is_file() and target.stat().st_size > 0:
        return target.read_bytes()
    url = f"https://download.geonames.org/export/dump/{filename}"
    print(f"Downloading {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "PhotoGallery64/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    target.write_bytes(data)
    return data


def _normalize_admin(admin2: str, admin1: str, country: str, cc: str) -> tuple[str, str]:
    a1 = (admin1 or "").strip()
    a2 = (admin2 or "").strip()
    cc_up = (cc or "").strip().upper()
    c_norm = (country or "").strip().lower()
    if cc_up == "GB" or c_norm in ("united kingdom", "great britain", "uk"):
        uk_map = {"ENG": "England", "SCT": "Scotland", "WLS": "Wales", "NIR": "Northern Ireland"}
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


def _parse_countries() -> dict[str, str]:
    raw = _download_cached("countryInfo.txt").decode("utf-8", errors="replace")
    countries: dict[str, str] = {}
    for line in raw.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) >= 5:
            cc = cols[0].strip().upper()
            name = cols[4].strip()
            if cc and name:
                countries[cc] = name
    countries["GB"] = "United Kingdom"
    countries["US"] = "United States"
    return countries


def _parse_admin1() -> dict[str, str]:
    raw = _download_cached("admin1CodesASCII.txt").decode("utf-8", errors="replace")
    out: dict[str, str] = {}
    for line in raw.splitlines():
        cols = line.split("\t")
        if len(cols) >= 3:
            out[cols[0].strip()] = (cols[2].strip() or cols[1].strip())
    return out


def _parse_admin2() -> dict[str, str]:
    raw = _download_cached("admin2Codes.txt").decode("utf-8", errors="replace")
    out: dict[str, str] = {}
    for line in raw.splitlines():
        cols = line.split("\t")
        if len(cols) >= 3:
            out[cols[0].strip()] = (cols[2].strip() or cols[1].strip())
    return out


def _clean_field(s: str) -> str:
    return re.sub(r"[\t\r\n]+", " ", (s or "")).strip()


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * 6371.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    countries = _parse_countries()
    admin1_map = _parse_admin1()
    admin2_map = _parse_admin2()

    places: list[tuple[str, str, str, str, str, float, float, int]] = []
    place_idx_by_key: dict[tuple[str, str, int, int], int] = {}

    def _add_place(name: str, a2: str, a1: str, country: str, cc: str, lat: float, lon: float, pop: int) -> None:
        nm = _clean_field(name)
        if not nm or not _is_latin(nm):
            return
        a2_n, a1_n = _normalize_admin(_clean_field(a2), _clean_field(a1), _clean_field(country), cc)
        key = (nm.lower(), cc.upper(), int(round(lat * 20)), int(round(lon * 20)))
        existing_idx = place_idx_by_key.get(key)
        if existing_idx is not None:
            cur = places[existing_idx]
            if int(pop) > cur[7]:
                places[existing_idx] = (cur[0], cur[1], cur[2], cur[3], cur[4], cur[5], cur[6], int(pop))
            return
        place_idx_by_key[key] = len(places)
        places.append((nm, a2_n, a1_n, _clean_field(country), cc.upper(), lat, lon, int(pop)))

    # 1. Seed BUILTIN_PLACES first (ensures UK villages like Claygate keep curated metadata)
    for row in BUILTIN_PLACES:
        _add_place(row[0], row[1], row[2], row[3], row[4], float(row[5]), float(row[6]), 10000)

    # 2. Load GeoNames cities500.zip
    c500_bytes = _download_cached("cities500.zip")
    with zipfile.ZipFile(io.BytesIO(c500_bytes)) as zf:
        c500_txt = zf.read("cities500.txt").decode("utf-8", errors="replace")

    for line in c500_txt.splitlines():
        cols = line.split("\t")
        if len(cols) < 15:
            continue
        raw_name = cols[1].strip()
        ascii_name = cols[2].strip()
        name = raw_name if (raw_name and _is_latin(raw_name)) else ascii_name
        if not name or not _is_latin(name):
            continue
        lat = float(cols[4])
        lon = float(cols[5])
        cc = cols[8].strip().upper()
        country = countries.get(cc, cc)
        a1_code = cols[10].strip()
        a2_code = cols[11].strip()
        a1 = admin1_map.get(f"{cc}.{a1_code}", a1_code)
        a2 = admin2_map.get(f"{cc}.{a1_code}.{a2_code}", a2_code) if a2_code else ""
        try:
            pop = int(cols[14] or 0)
        except ValueError:
            pop = 0
        _add_place(name, a2, a1, country, cc, lat, lon, pop)

    # 3. Extract UK villages/suburbs (PPL/PPLX/PPLA*) + Tier 2 Landmarks from country dumps
    raw_landmarks: list[tuple[str, str, float, str, str, str, str, float, float]] = []
    seen_lm_keys: set[tuple[str, str, int, int]] = set()

    for lm in CURATED_LANDMARKS:
        name, fcode, rad, city, a1, country, cc, lat, lon = lm
        key = (name.lower(), cc.upper(), int(round(lat * 20)), int(round(lon * 20)))
        seen_lm_keys.add(key)
        raw_landmarks.append(lm)

    # Index London/major cities quickly per country for landmark -> parent city lookup
    places_by_cc: dict[str, list[tuple[str, str, str, float, float, int]]] = {}

    def _index_country_places() -> None:
        places_by_cc.clear()
        for nm, _a2, a1, co, cc, lat, lon, pop in places:
            places_by_cc.setdefault(cc, []).append((nm, a1, co, lat, lon, pop))

    for cc in LANDMARK_COUNTRIES:
        zbytes = _download_cached(f"{cc}.zip")
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            txt = zf.read(f"{cc}.txt").decode("utf-8", errors="replace")
        for line in txt.splitlines():
            cols = line.split("\t")
            if len(cols) < 15:
                continue
            fclass = cols[6].strip()
            fcode = cols[7].strip()
            raw_name = cols[1].strip()
            ascii_name = cols[2].strip()
            name = raw_name if (raw_name and _is_latin(raw_name)) else ascii_name
            if not name or not _is_latin(name):
                continue
            lat = float(cols[4])
            lon = float(cols[5])
            a1_code = cols[10].strip()
            a2_code = cols[11].strip()
            a1 = admin1_map.get(f"{cc}.{a1_code}", a1_code)
            a2 = admin2_map.get(f"{cc}.{a1_code}.{a2_code}", a2_code) if a2_code else ""
            country = countries.get(cc, cc)
            try:
                pop = int(cols[14] or 0)
            except ValueError:
                pop = 0

            # Include GB populated places (suburbs/villages like Ham, Claygate, Petersham)
            if cc == "GB" and fclass == "P" and fcode in ("PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC", "PPLX"):
                _add_place(name, a2, a1, country, cc, lat, lon, pop)

            if fcode in LANDMARK_FCODES:
                nm_low = name.lower()
                if any(bad in nm_low for bad in _NOISE_SUBSTRINGS):
                    continue
                if len(name) < 3 or name.isdigit():
                    continue
                key = (nm_low, cc, int(round(lat * 20)), int(round(lon * 20)))
                if key in seen_lm_keys:
                    continue
                seen_lm_keys.add(key)
                rad = LANDMARK_FCODES[fcode]
                if fcode == "PRK" and any(w in nm_low for w in ("national park", "country park", "royal park", "heath", "forest")):
                    rad = 1.6
                if fcode == "AIRP" and "international" in nm_low:
                    rad = 2.2
                _a2_n, a1_n = _normalize_admin(a2, a1, country, cc)
                raw_landmarks.append((_clean_field(name), fcode, rad, "", _clean_field(a1_n), _clean_field(country), cc, lat, lon))

    # Sort Tier 1 places by population desc
    places.sort(key=lambda r: (-r[7], r[0]))
    _index_country_places()

    # Fill missing city for Tier 2 landmarks using nearest Tier 1 place in same country
    final_landmarks: list[tuple[str, str, float, str, str, str, str, float, float]] = []
    for name, fcode, rad, city, a1, country, cc, lat, lon in raw_landmarks:
        resolved_city = _clean_field(city)
        if not resolved_city:
            cands = places_by_cc.get(cc) or []
            best_nm = ""
            best_d = 1e9
            cos_lat = math.cos(math.radians(lat))
            for p_nm, _pa1, _pco, plat, plon, ppop in cands:
                d_la = plat - lat
                d_lo = (plon - lon) * cos_lat
                d2 = d_la * d_la + d_lo * d_lo
                # Slight preference for real towns/cities (pop >= 5000) within 15 km
                if d2 < 0.02 and ppop >= 5000:
                    d2 *= 0.65
                if d2 < best_d:
                    best_d = d2
                    best_nm = p_nm
            resolved_city = best_nm
        final_landmarks.append((name, fcode, rad, resolved_city, a1, country, cc, lat, lon))

    # Write places.tsv.gz
    places_path = OUT_DIR / "places.tsv.gz"
    with gzip.open(places_path, "wt", encoding="utf-8", newline="\n") as f:
        for nm, a2, a1, co, cc, lat, lon, pop in places:
            f.write(f"{nm}\t{a2}\t{a1}\t{co}\t{cc}\t{lat:.4f}\t{lon:.4f}\t{pop}\n")

    # Write landmarks.tsv.gz
    lm_path = OUT_DIR / "landmarks.tsv.gz"
    with gzip.open(lm_path, "wt", encoding="utf-8", newline="\n") as f:
        for nm, fcode, rad, city, a1, co, cc, lat, lon in final_landmarks:
            f.write(f"{nm}\t{fcode}\t{rad:.2f}\t{city}\t{a1}\t{co}\t{cc}\t{lat:.4f}\t{lon:.4f}\n")

    print(
        f"Wrote {len(places):,} places -> {places_path} ({places_path.stat().st_size / (1024*1024):.2f} MB)"
    )
    print(
        f"Wrote {len(final_landmarks):,} landmarks -> {lm_path} ({lm_path.stat().st_size / (1024*1024):.2f} MB)"
    )


if __name__ == "__main__":
    main()
