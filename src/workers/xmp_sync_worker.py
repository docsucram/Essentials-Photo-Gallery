"""
Background XMP & EXIF Metadata Synchronization Daemon (src/workers/xmp_sync_worker.py).
Drains `metadata_dirty = 1` rows from catalog.db and writes WLPG-compliant XMP
(lr:hierarchicalSubject, MicrosoftPhoto:LastKeywordXMP, dc:subject, xmp:Rating,
dc:description, exif:DateTimeOriginal, tiff:Orientation, and static-image MP:RegionInfo)
losslessly without re-encoding image pixel data.
"""

from __future__ import annotations

import datetime
import io
import logging
import os
import stat
import struct
import threading
import time
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from PySide6.QtCore import QObject, QRunnable, QSettings, QThreadPool, QTimer, Signal

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, _epoch_to_datetime_utc
from src.utils.paths import is_cloud_only_file, is_cloud_only_stat

logger = logging.getLogger(__name__)

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
EXIF_HEADER = b"Exif\x00\x00"

# XML Namespaces used by WLPG / Adobe Lightroom / MWG / Microsoft Photo / digiKam
NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "lr": "http://ns.adobe.com/lightroom/1.0/",
    "MicrosoftPhoto": "http://ns.microsoft.com/photo/1.0/",
    "MP": "http://ns.microsoft.com/photo/1.2/",
    "MPRI": "http://ns.microsoft.com/photo/1.2/t/RegionInfo#",
    "MPReg": "http://ns.microsoft.com/photo/1.2/t/Region#",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
    "Iptc4xmpCore": "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
    "mwg-rs": "http://www.metadataworkinggroup.com/schemas/regions/",
    "stDim": "http://ns.adobe.com/xap/1.0/sType/Dimensions#",
    "stArea": "http://ns.adobe.com/xmp/sType/Area#",
    "digiKam": "http://www.digikam.org/ns/1.0/",
}

for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)

from src.imaging.image_loader import RAW_DOT_EXT_SET as _LOADER_RAW_EXT_SET

JPEG_EXT_SET: frozenset[str] = frozenset({".jpg", ".jpeg", ".jfif"})
PNG_EXT_SET: frozenset[str] = frozenset({".png"})
WEBP_EXT_SET: frozenset[str] = frozenset({".webp"})
# Formats that receive lossless in-file XMP embedding (zero sidecars)
EMBEDDED_EXT_SET: frozenset[str] = JPEG_EXT_SET | PNG_EXT_SET | WEBP_EXT_SET
RAW_EXT_SET: frozenset[str] = frozenset(
    _LOADER_RAW_EXT_SET
    | {
        ".dng", ".raf", ".cr2", ".cr3", ".crw", ".nef", ".arw", ".orf", ".ori",
        ".rw2", ".rwl", ".pef", ".srw", ".3fr", ".iiq", ".kdc", ".mrw", ".nrw",
        ".sr2", ".srf", ".x3f", ".gpr",
    }
)
CATALOG_ONLY_EXT_SET: frozenset[str] = frozenset(
    {
        ".bmp", ".gif", ".heic", ".heif", ".avif", ".jxl", ".jxr", ".wdp", ".hdp",
        ".tif", ".tiff", ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".wmv",
        ".flv", ".webm", ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg",
        ".asf", ".mod",
    }
)
METADATA_WRITE_RAW_SIDECARS_KEY = "metadata/write_raw_sidecars"


def get_write_raw_sidecars_enabled() -> bool:
    """Returns whether opt-in .xmp sidecar creation for Camera RAW files is enabled (default False)."""
    try:
        return bool(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
                METADATA_WRITE_RAW_SIDECARS_KEY, False, type=bool
            )
        )
    except Exception:
        return False


def is_writable_media_ext(
    ext_or_filename: str,
    *,
    allow_raw_sidecars: bool = False,
    exiftool_available: bool | None = None,
) -> bool:
    """Returns True if the extension is eligible for disk metadata write-back under WLPG policy."""
    raw = str(ext_or_filename or "").strip().lower()
    if not raw:
        return False
    if "." in raw:
        suffix = "." + raw.rsplit(".", 1)[-1]
    else:
        suffix = "." + raw
    if suffix in EMBEDDED_EXT_SET:
        return True
    from src.core.exiftool_service import EXIFTOOL_WRITABLE_EXTS, ExifToolService

    et_avail = ExifToolService.is_available() if exiftool_available is None else bool(exiftool_available)
    if et_avail and suffix in EXIFTOOL_WRITABLE_EXTS:
        return True
    if suffix in RAW_EXT_SET:
        return bool(allow_raw_sidecars)
    return False


def _is_video_file_locked(file_path: Path, active_viewer_video_path: Path | str | None = None) -> bool:
    """Return True if a video file is currently open in the viewer or locked on disk."""
    if active_viewer_video_path:
        try:
            if os.path.normcase(os.path.normpath(str(file_path))) == os.path.normcase(
                os.path.normpath(str(active_viewer_video_path))
            ):
                return True
        except Exception:
            pass
    try:
        with open(file_path, "r+b"):
            return False
    except (PermissionError, OSError):
        return True


def has_writable_user_metadata(media_detail: dict[str, Any]) -> bool:
    """Returns True only if at least one user-authored metadata field is non-empty.

    Prevents creating brand-new empty boilerplate .xmp sidecars containing only default
    Rating=0 / Orientation=1 and empty RDF containers.
    """
    if int(media_detail.get("rating") or 0) > 0:
        return True
    if bool(media_detail.get("is_rejected")) or int(media_detail.get("rating") or 0) == -1:
        return True
    if str(media_detail.get("caption") or "").strip():
        return True
    if str(media_detail.get("author") or "").strip():
        return True
    if str(media_detail.get("location_name") or "").strip():
        return True
    if media_detail.get("lat") is not None and media_detail.get("lon") is not None:
        return True
    raw_tags = media_detail.get("tags")
    if isinstance(raw_tags, list) and len(raw_tags) > 0:
        return True
    hier_tags = media_detail.get("hierarchical_tags")
    if isinstance(hier_tags, list) and len(hier_tags) > 0:
        return True
    if not bool(media_detail.get("is_video")):
        for p in media_detail.get("people") or ():
            if not p.get("is_unconfirmed") and str(p.get("name") or "").strip():
                return True
    return False


def _rating_to_microsoft_percent(rating: int) -> int:
    mapping = {0: 0, 1: 1, 2: 25, 3: 50, 4: 75, 5: 99}
    return mapping.get(int(rating), 0)


_RECENTLY_WRITTEN: dict[str, tuple[int, int, float]] = {}  # normpath -> (size, mtime, write_timestamp)
_RECENTLY_WRITTEN_LOCK = threading.Lock()
_CONFLICT_SKIPPED: dict[int, tuple[int, int]] = {}  # media_id -> (disk_mtime_int, disk_size)
_CONFLICT_SKIPPED_LOCK = threading.Lock()
_TRANSIENT_FAILURE_COUNTS: dict[int, int] = {}  # media_id -> consecutive transient failure count
_TRANSIENT_FAILURE_LOCK = threading.Lock()
_MAX_TRANSIENT_RETRIES = 3
_EXTERNAL_MTIME_TOLERANCE_SECS = 2.0


def get_conflict_skipped_entries() -> dict[int, tuple[int, int]]:
    """Returns a snapshot of media IDs skipped this session due to external file modification."""
    with _CONFLICT_SKIPPED_LOCK:
        return dict(_CONFLICT_SKIPPED)


def clear_conflict_skipped_entries() -> None:
    """Clears the in-session external-modification conflict cache."""
    with _CONFLICT_SKIPPED_LOCK:
        _CONFLICT_SKIPPED.clear()
    with _TRANSIENT_FAILURE_LOCK:
        _TRANSIENT_FAILURE_COUNTS.clear()


def record_recently_written(file_path: Path | str, size: int, mtime: int) -> None:
    """Records that a file was written by the metadata sync daemon to prevent watcher loops."""
    norm = os.path.normcase(os.path.normpath(str(file_path)))
    now = time.time()
    with _RECENTLY_WRITTEN_LOCK:
        _RECENTLY_WRITTEN[norm] = (size, mtime, now)
        for k, (_, _, ts) in list(_RECENTLY_WRITTEN.items()):
            if now - ts > 30.0:
                _RECENTLY_WRITTEN.pop(k, None)


def is_recently_written(
    file_path: Path | str,
    size: int | None = None,
    mtime: int | None = None,
    window_secs: float = 5.0,
) -> bool:
    """Checks whether a file was written by the sync daemon within the last window_secs."""
    norm = os.path.normcase(os.path.normpath(str(file_path)))
    with _RECENTLY_WRITTEN_LOCK:
        entry = _RECENTLY_WRITTEN.get(norm)
        if entry is None:
            return False
        rec_size, rec_mtime, ts = entry
        if time.time() - ts > window_secs:
            return False
        if size is not None and rec_size != size:
            return False
        if mtime is not None and rec_mtime != mtime:
            return False
        return True


def build_wlpg_xmp_packet(media_detail: dict[str, Any]) -> bytes:
    """
    Constructs a standards-compliant WLPG / Lightroom / digiKam / MWG XMP packet containing:
    - xmp:Rating & MicrosoftPhoto:Rating (0..5 & 0, 1, 25, 50, 75, 99)
    - tiff:Orientation & exif:DateTimeOriginal
    - dc:description & dc:title (caption), dc:creator (author)
    - Iptc4xmpCore:Location (location_name) & exif:GPSLatitude/Longitude
    - dc:subject (leaf names), lr:hierarchicalSubject (|), MicrosoftPhoto:LastKeywordXMP (/), digiKam:TagsList (/)
    - MP:RegionInfo (top-left) & mwg-rs:Regions (center-point) strictly for is_video == 0
    """
    raw_rating = int(media_detail.get("rating") or 0)
    is_rejected = bool(media_detail.get("is_rejected")) or raw_rating == -1
    rating = max(0, min(5, raw_rating)) if raw_rating > 0 else 0
    ms_rating = _rating_to_microsoft_percent(rating)
    orientation = int(media_detail.get("orientation") or 1)
    caption = str(media_detail.get("caption") or "")
    author = str(media_detail.get("author") or "").strip()
    location_name = str(media_detail.get("location_name") or "").strip()
    lat = media_detail.get("lat")
    lon = media_detail.get("lon")
    is_video = bool(media_detail.get("is_video"))
    date_taken = media_detail.get("date_taken")

    if date_taken is not None:
        dt = _epoch_to_datetime_utc(int(date_taken))
        iso_dt = dt.strftime("%Y-%m-%dT%H:%M:%S")
    else:
        iso_dt = ""

    raw_tags = media_detail.get("tags")
    if isinstance(raw_tags, list) and raw_tags and isinstance(raw_tags[0], str):
        full_paths = [str(x) for x in raw_tags]
        leaf_names = [str(x).split("/")[-1] for x in raw_tags]
    elif isinstance(raw_tags, list) and raw_tags and isinstance(raw_tags[0], dict):
        full_paths = [str(t["full_path"]) for t in raw_tags if t.get("full_path")]
        leaf_names = [str(t["name"]) for t in raw_tags if t.get("name")]
    elif "hierarchical_tags" in media_detail:
        ht = media_detail["hierarchical_tags"] or []
        full_paths = [str(x) for x in ht]
        leaf_names = [str(x).split("/")[-1] for x in ht]
    else:
        full_paths = []
        leaf_names = []

    # Only confirmed (state = 1) faces are written to permanent file metadata
    people: list[dict[str, Any]] = (
        [p for p in media_detail.get("people", []) if not p.get("is_unconfirmed")]
        if not is_video
        else []
    )

    # Build RDF Bag / Seq sections
    dc_subject_items = "\n".join(
        f"            <rdf:li>{xml_escape(name)}</rdf:li>" for name in leaf_names
    )
    lr_hier_items = "\n".join(
        f"            <rdf:li>{xml_escape(fp.replace('/', '|'))}</rdf:li>"
        for fp in full_paths
    )
    ms_kw_items = "\n".join(
        f"            <rdf:li>{xml_escape(fp)}</rdf:li>" for fp in full_paths
    )
    digikam_items = "\n".join(
        f"            <rdf:li>{xml_escape(fp)}</rdf:li>" for fp in full_paths
    )

    creator_xml = (
        f"""\n      <dc:creator>
        <rdf:Seq>
          <rdf:li>{xml_escape(author)}</rdf:li>
        </rdf:Seq>
      </dc:creator>"""
        if author
        else ""
    )

    location_xml = (
        f"\n      <Iptc4xmpCore:Location>{xml_escape(location_name)}</Iptc4xmpCore:Location>"
        if location_name
        else ""
    )

    gps_xml = ""
    if lat is not None and lon is not None:
        try:
            f_lat = float(lat)
            f_lon = float(lon)
            gps_xml = (
                f"\n      <exif:GPSLatitude>{f_lat:.6f}</exif:GPSLatitude>"
                f"\n      <exif:GPSLongitude>{f_lon:.6f}</exif:GPSLongitude>"
            )
        except (ValueError, TypeError):
            pass

    regions_xml = ""
    if not is_video and people:
        seen_people: set[tuple[str, float, float, float, float]] = set()
        deduped_people: list[dict[str, Any]] = []
        for p in people:
            pname = str(p.get("name") or "").strip()
            if not pname:
                continue
            if "rect" in p and isinstance(p["rect"], (tuple, list)) and len(p["rect"]) == 4:
                rx, ry, rw, rh = (float(v) for v in p["rect"])
            else:
                rx = float(p.get("rect_x", 0.0))
                ry = float(p.get("rect_y", 0.0))
                rw = float(p.get("rect_w", 0.0))
                rh = float(p.get("rect_h", 0.0))
            key = (pname.lower(), round(rx, 3), round(ry, 3), round(rw, 3), round(rh, 3))
            if key not in seen_people:
                seen_people.add(key)
                deduped_people.append(p)
        people = deduped_people

        mp_region_li_list = []
        mwg_region_li_list = []
        for p in people:
            pname = xml_escape(str(p["name"]))
            if "rect" in p and isinstance(p["rect"], (tuple, list)) and len(p["rect"]) == 4:
                rx, ry, rw, rh = (float(v) for v in p["rect"])
            else:
                rx = float(p.get("rect_x", 0.0))
                ry = float(p.get("rect_y", 0.0))
                rw = float(p.get("rect_w", 0.0))
                rh = float(p.get("rect_h", 0.0))

            # Microsoft Photo Region: top-left (x, y, w, h)
            rect_str = f"{rx:.6f}, {ry:.6f}, {rw:.6f}, {rh:.6f}"
            mp_region_li_list.append(
                f"""              <rdf:li rdf:parseType="Resource">
                <MPReg:PersonDisplayName>{pname}</MPReg:PersonDisplayName>
                <MPReg:Rectangle>{rect_str}</MPReg:Rectangle>
              </rdf:li>"""
            )

            # MWG Region: center-point (cx, cy, w, h)
            cx = rx + (rw / 2.0)
            cy = ry + (rh / 2.0)
            mwg_region_li_list.append(
                f"""              <rdf:li rdf:parseType="Resource">
                <mwg-rs:Name>{pname}</mwg-rs:Name>
                <mwg-rs:Type>Face</mwg-rs:Type>
                <mwg-rs:Area stArea:x="{cx:.6f}" stArea:y="{cy:.6f}" stArea:w="{rw:.6f}" stArea:h="{rh:.6f}" stArea:unit="normalized"/>
              </rdf:li>"""
            )

        disp_w = int(media_detail.get("width") or 0)
        disp_h = int(media_detail.get("height") or 0)
        applied_dim_xml = ""
        if disp_w > 0 and disp_h > 0:
            applied_dim_xml = f"""\n        <mwg-rs:AppliedToDimensions stDim:w="{disp_w}" stDim:h="{disp_h}" stDim:unit="pixel"/>"""

        mp_regions_joined = "\n".join(mp_region_li_list)
        mwg_regions_joined = "\n".join(mwg_region_li_list)
        regions_xml = f"""
      <MP:RegionInfo rdf:parseType="Resource">
        <MPRI:Regions>
          <rdf:Bag>
{mp_regions_joined}
          </rdf:Bag>
        </MPRI:Regions>
      </MP:RegionInfo>
      <mwg-rs:Regions rdf:parseType="Resource">{applied_dim_xml}
        <mwg-rs:RegionList>
          <rdf:Bag>
{mwg_regions_joined}
          </rdf:Bag>
        </mwg-rs:RegionList>
      </mwg-rs:Regions>"""

    if rating > 0:
        rating_attrs = (
            f'\n        xmp:Rating="{rating}"'
            f'\n        MicrosoftPhoto:Rating="{ms_rating}"'
        )
    elif is_rejected:
        rating_attrs = '\n        xmp:Rating="-1"'
    else:
        rating_attrs = ""
    date_attr = f'\n        exif:DateTimeOriginal="{iso_dt}"' if iso_dt else ""
    caption_clean = caption.strip()
    description_xml = (
        f"""\n      <dc:description>
        <rdf:Alt>
          <rdf:li xml:lang="x-default">{xml_escape(caption_clean)}</rdf:li>
        </rdf:Alt>
      </dc:description>"""
        if caption_clean
        else ""
    )
    title_xml = (
        f"""\n      <dc:title>
        <rdf:Alt>
          <rdf:li xml:lang="x-default">{xml_escape(caption_clean)}</rdf:li>
        </rdf:Alt>
      </dc:title>"""
        if caption_clean
        else ""
    )
    subject_xml = (
        f"""\n      <dc:subject>
        <rdf:Bag>
{dc_subject_items}
        </rdf:Bag>
      </dc:subject>"""
        if leaf_names
        else ""
    )
    hier_xml = (
        f"""\n      <lr:hierarchicalSubject>
        <rdf:Bag>
{lr_hier_items}
        </rdf:Bag>
      </lr:hierarchicalSubject>
      <MicrosoftPhoto:LastKeywordXMP>
        <rdf:Bag>
{ms_kw_items}
        </rdf:Bag>
      </MicrosoftPhoto:LastKeywordXMP>
      <digiKam:TagsList>
        <rdf:Seq>
{digikam_items}
        </rdf:Seq>
      </digiKam:TagsList>"""
        if full_paths
        else ""
    )

    xmp_str = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description rdf:about=""
        xmlns:dc="http://purl.org/dc/elements/1.1/"
        xmlns:xmp="http://ns.adobe.com/xap/1.0/"
        xmlns:lr="http://ns.adobe.com/lightroom/1.0/"
        xmlns:MicrosoftPhoto="http://ns.microsoft.com/photo/1.0/"
        xmlns:MP="http://ns.microsoft.com/photo/1.2/"
        xmlns:MPRI="http://ns.microsoft.com/photo/1.2/t/RegionInfo#"
        xmlns:MPReg="http://ns.microsoft.com/photo/1.2/t/Region#"
        xmlns:exif="http://ns.adobe.com/exif/1.0/"
        xmlns:tiff="http://ns.adobe.com/tiff/1.0/"
        xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"
        xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"
        xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#"
        xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#"
        xmlns:digiKam="http://www.digikam.org/ns/1.0/"{rating_attrs}
        tiff:Orientation="{orientation}"{date_attr}>{description_xml}{title_xml}{creator_xml}{location_xml}{gps_xml}{subject_xml}{hier_xml}{regions_xml}
    </rdf:Description>
  </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""
    return xmp_str.encode("utf-8")


# Exact Clark-notation tags managed by Essentials Photo Gallery during XMP write-back.
# Any attribute or element outside this set (e.g. Adobe crs:*, darktable:*, dc:rights,
# photoshop:Headline, xmpMM:*, drone telemetry) is preserved intact during merge.
_MANAGED_XMP_TAGS: frozenset[str] = frozenset(
    {
        f"{{{NS['xmp']}}}Rating",
        f"{{{NS['MicrosoftPhoto']}}}Rating",
        f"{{{NS['tiff']}}}Orientation",
        f"{{{NS['exif']}}}DateTimeOriginal",
        f"{{{NS['exif']}}}GPSLatitude",
        f"{{{NS['exif']}}}GPSLongitude",
        f"{{{NS['dc']}}}description",
        f"{{{NS['dc']}}}title",
        f"{{{NS['dc']}}}subject",
        f"{{{NS['dc']}}}creator",
        f"{{{NS['lr']}}}hierarchicalSubject",
        f"{{{NS['MicrosoftPhoto']}}}LastKeywordXMP",
        f"{{{NS['digiKam']}}}TagsList",
        f"{{{NS['Iptc4xmpCore']}}}Location",
        f"{{{NS['MP']}}}RegionInfo",
        f"{{{NS['mwg-rs']}}}Regions",
    }
)


def _extract_xmp_xml_slice(raw_bytes: bytes) -> bytes | None:
    """Extracts the <x:xmpmeta>...</x:xmpmeta> or <rdf:RDF>...</rdf:RDF> XML fragment from an XMP packet."""
    for start_tag, end_tag in (
        (b"<x:xmpmeta", b"</x:xmpmeta>"),
        (b"<rdf:RDF", b"</rdf:RDF>"),
    ):
        s_idx = raw_bytes.find(start_tag)
        if s_idx != -1:
            e_idx = raw_bytes.find(end_tag, s_idx)
            if e_idx != -1:
                return raw_bytes[s_idx : e_idx + len(end_tag)]
    return None


def merge_wlpg_xmp_packet(
    existing_xmp_bytes: bytes | None, media_detail: dict[str, Any]
) -> bytes:
    """
    Surgically updates Gallery-managed metadata inside `existing_xmp_bytes` while
    preserving all unrelated third-party XMP namespaces and properties (e.g. Adobe
    Camera Raw `crs:*`, darktable history `darktable:*`, `photoshop:Headline`,
    `dc:rights`, `xmpMM:*`, drone telemetry). Falls back to `build_wlpg_xmp_packet()`
    when no valid existing XMP packet is present.
    """
    fresh_bytes = build_wlpg_xmp_packet(media_detail)
    if not existing_xmp_bytes:
        return fresh_bytes

    existing_slice = _extract_xmp_xml_slice(existing_xmp_bytes)
    fresh_slice = _extract_xmp_xml_slice(fresh_bytes)
    if not existing_slice or not fresh_slice:
        return fresh_bytes

    try:
        # Preserve original prefixes declared in the existing XMP document (crs, darktable, photoshop, etc.)
        discovered_ns: dict[str, str] = {}
        for _ev, (prefix, uri) in ET.iterparse(io.BytesIO(existing_slice), events=("start-ns",)):
            if prefix and uri and uri not in discovered_ns.values():
                discovered_ns[prefix] = uri
        for prefix, uri in discovered_ns.items():
            if uri not in NS.values():
                try:
                    ET.register_namespace(prefix, uri)
                except ValueError:
                    pass
        for prefix, uri in NS.items():
            ET.register_namespace(prefix, uri)

        existing_root = ET.fromstring(existing_slice)
        fresh_root = ET.fromstring(fresh_slice)
    except Exception:
        return fresh_bytes

    rdf_tag = f"{{{NS['rdf']}}}RDF"
    desc_tag = f"{{{NS['rdf']}}}Description"

    existing_rdf = existing_root if existing_root.tag == rdf_tag else existing_root.find(f".//{rdf_tag}")
    fresh_desc = fresh_root.find(f".//{desc_tag}")
    if existing_rdf is None or fresh_desc is None:
        return fresh_bytes

    existing_descs = existing_rdf.findall(desc_tag)
    if not existing_descs:
        primary_desc = ET.SubElement(existing_rdf, desc_tag, {f"{{{NS['rdf']}}}about": ""})
        existing_descs = [primary_desc]
    else:
        primary_desc = existing_descs[0]

    dc_title_tag = f"{{{NS['dc']}}}title"
    dc_desc_tag = f"{{{NS['dc']}}}description"
    rdf_li_tag = f"{{{NS['rdf']}}}li"

    def _extract_dc_text(descs: list[ET.Element], tag: str) -> str:
        for d in descs:
            if tag in d.attrib and d.attrib[tag].strip():
                return d.attrib[tag].strip()
            el = d.find(tag)
            if el is not None:
                li = el.find(f".//{rdf_li_tag}")
                if li is not None and li.text and li.text.strip():
                    return li.text.strip()
                if el.text and el.text.strip():
                    return el.text.strip()
        return ""

    existing_title = _extract_dc_text(existing_descs, dc_title_tag)
    existing_desc = _extract_dc_text(existing_descs, dc_desc_tag)
    new_caption = str(media_detail.get("caption") or "").strip()
    preserve_existing_title = (
        bool(existing_title)
        and existing_title != existing_desc
        and existing_title != new_caption
    )

    # Remove ONLY Gallery-managed attributes & child elements from all existing Description blocks
    for desc in existing_descs:
        for attr_key in list(desc.attrib.keys()):
            if attr_key in _MANAGED_XMP_TAGS:
                if preserve_existing_title and attr_key == dc_title_tag:
                    continue
                del desc.attrib[attr_key]
        for child in list(desc):
            if child.tag in _MANAGED_XMP_TAGS:
                if preserve_existing_title and child.tag == dc_title_tag:
                    continue
                desc.remove(child)

    # Splice freshly computed Gallery-managed attributes & child elements onto the primary Description
    for attr_key, attr_val in fresh_desc.attrib.items():
        if attr_key in _MANAGED_XMP_TAGS:
            if preserve_existing_title and attr_key == dc_title_tag:
                continue
            primary_desc.set(attr_key, attr_val)
    for child in list(fresh_desc):
        if child.tag in _MANAGED_XMP_TAGS:
            if preserve_existing_title and child.tag == dc_title_tag:
                continue
            primary_desc.append(child)

    # Ensure root is wrapped in <x:xmpmeta>
    xmpmeta_tag = f"{{{NS['x']}}}xmpmeta"
    if existing_root.tag != xmpmeta_tag:
        wrapper = ET.Element(xmpmeta_tag)
        wrapper.append(existing_root)
        output_root = wrapper
    else:
        output_root = existing_root

    try:
        ET.indent(output_root, space="  ")
    except Exception:
        pass
    xml_body = ET.tostring(output_root, encoding="unicode")
    packet = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        f"{xml_body}\n"
        '<?xpacket end="w"?>'
    )
    return packet.encode("utf-8")


def _extract_jpeg_xmp_packet(file_path: Path) -> bytes | None:
    """Reads the existing APP1 XMP packet bytes from a JPEG without touching image scan data."""
    try:
        raw = file_path.read_bytes()
    except OSError:
        return None
    n = len(raw)
    if n < 4 or raw[:2] != b"\xff\xd8":
        return None
    pos = 2
    while pos + 1 < n:
        if raw[pos] != 0xFF:
            break
        marker = raw[pos + 1]
        if marker in (0xD8, 0x01) or (0xD0 <= marker <= 0xD7):
            pos += 2
            continue
        if marker in (0xDA, 0xD9) or pos + 4 > n:
            break
        seg_len = struct.unpack(">H", raw[pos + 2 : pos + 4])[0]
        seg_end = pos + 2 + seg_len
        if seg_end > n:
            break
        payload = raw[pos + 4 : seg_end]
        if marker == 0xE1 and payload.startswith(XMP_HEADER):
            return payload[len(XMP_HEADER) :]
        pos = seg_end
    return None


def _resolve_sidecar_write_path(file_path: Path) -> Path:
    """
    Returns the target `.xmp` sidecar path for opt-in Camera RAW metadata writes.
    Delegates to `resolve_xmp_sidecar_write_path()` so existing `<stem>.xmp` or
    `<filename>.xmp` sidecars are updated in place and new sidecars default to `<stem>.xmp`.
    """
    return resolve_xmp_sidecar_write_path(file_path)


from src.utils.xmp_parser import (
    PNG_SIGNATURE,
    PNG_XMP_KEYWORD,
    _parse_iso_or_exif_datetime,
    extract_png_xmp_packet,
    extract_webp_xmp_packet,
    find_existing_xmp_sidecar,
    parse_xmp_packet_bytes,
    read_xmp_from_file,
    resolve_xmp_sidecar_write_path,
    transform_box_raw_to_display,
)


def _patch_exif_orientation_in_tiff_header(
    exif_payload: bytes, new_orientation: int
) -> bytes:
    """
    Losslessly patches the IFD0 Orientation tag (0x0112) inside an existing JPEG EXIF APP1 payload
    if present, without altering any other EXIF/MakerNote tag or offset.
    """
    if not exif_payload.startswith(EXIF_HEADER) or len(exif_payload) < 16:
        return exif_payload
    tiff = bytearray(exif_payload[6:])
    endian_mark = bytes(tiff[:2])
    if endian_mark == b"II":
        endian = "<"
    elif endian_mark == b"MM":
        endian = ">"
    else:
        return exif_payload

    try:
        ifd0_offset = struct.unpack(f"{endian}I", tiff[4:8])[0]
        if ifd0_offset + 2 > len(tiff):
            return exif_payload
        num_entries = struct.unpack(f"{endian}H", tiff[ifd0_offset : ifd0_offset + 2])[0]
        pos = ifd0_offset + 2
        for _ in range(num_entries):
            if pos + 12 > len(tiff):
                break
            tag_id, field_type, count = struct.unpack(f"{endian}HHI", tiff[pos : pos + 8])
            if tag_id == 0x0112 and field_type == 3 and count == 1:
                struct.pack_into(f"{endian}H", tiff, pos + 8, int(new_orientation))
                return EXIF_HEADER + bytes(tiff)
            pos += 12
    except Exception:
        pass
    return exif_payload


MPF_HEADER = b"MPF\x00"


def _patch_mpf_app2_payload(
    mpf_payload: bytes,
    *,
    primary_size_delta: int,
    secondary_offset_delta: int,
) -> bytes | None:
    """
    Patches CIPA DC-007 Multi-Picture Format (APP2 `MPF\\x00`) offsets used by
    Ultra HDR gain-map JPEGs.

    - Entry 0 (`Individual Image Size` at +4) is adjusted by `primary_size_delta`.
    - Entries 1..N (non-zero `Individual Image Data Offset` at +8) are adjusted by
      `secondary_offset_delta` (exact delta from MPF TIFF header to secondary image).

    Returns patched payload bytes, or `None` if the MPF segment is malformed or an
    updated size/offset would overflow/underflow uint32.
    """
    if not mpf_payload.startswith(MPF_HEADER) or len(mpf_payload) < 14:
        return None
    tiff_start = 4
    endian_marker = mpf_payload[tiff_start : tiff_start + 4]
    if endian_marker == b"II\x2a\x00":
        endian = "<"
    elif endian_marker == b"MM\x00\x2a":
        endian = ">"
    else:
        return None

    ifd_rel = struct.unpack(f"{endian}I", mpf_payload[tiff_start + 4 : tiff_start + 8])[0]
    ifd_pos = tiff_start + ifd_rel
    if ifd_pos + 2 > len(mpf_payload):
        return None
    num_ifd = struct.unpack(f"{endian}H", mpf_payload[ifd_pos : ifd_pos + 2])[0]
    entries_pos = None
    entry_count_bytes = 0
    for i in range(num_ifd):
        ep = ifd_pos + 2 + i * 12
        if ep + 12 > len(mpf_payload):
            return None
        tag, _ftype, cnt = struct.unpack(f"{endian}HHI", mpf_payload[ep : ep + 8])
        if tag == 0xB002:
            val_off = struct.unpack(f"{endian}I", mpf_payload[ep + 8 : ep + 12])[0]
            cand_pos = tiff_start + val_off
            if cnt < 16 or (cnt % 16) != 0 or cand_pos + cnt > len(mpf_payload):
                return None
            entries_pos = cand_pos
            entry_count_bytes = cnt
            break
    if entries_pos is None:
        return None

    num_mp = entry_count_bytes // 16
    buf = bytearray(mpf_payload)

    # Entry 0: Individual Image Size (uint32 at +4)
    old_p_size = struct.unpack(f"{endian}I", buf[entries_pos + 4 : entries_pos + 8])[0]
    new_p_size = old_p_size + primary_size_delta
    if new_p_size <= 0 or new_p_size > 0xFFFFFFFF:
        return None
    buf[entries_pos + 4 : entries_pos + 8] = struct.pack(f"{endian}I", new_p_size)

    # Entries 1..N: Individual Image Data Offset (uint32 at +8)
    if secondary_offset_delta != 0:
        for idx in range(1, num_mp):
            mp_pos = entries_pos + idx * 16
            old_off = struct.unpack(f"{endian}I", buf[mp_pos + 8 : mp_pos + 12])[0]
            if old_off == 0:
                continue
            new_off = old_off + secondary_offset_delta
            if new_off <= 0 or new_off > 0xFFFFFFFF:
                return None
            buf[mp_pos + 8 : mp_pos + 12] = struct.pack(f"{endian}I", new_off)

    return bytes(buf)


def _inject_xmp_and_exif_into_jpeg_lossless(
    file_path: Path, xmp_packet: bytes, orientation: int
) -> bool:
    """
    Losslessly injects/replaces the XMP APP1 segment (FF E1) and patches EXIF Orientation
    in a JPEG file while keeping the compressed image scan (FF DA .. FF D9) 100% byte-identical.
    Preserves CIPA DC-007 APP2 `MPF\\x00` Ultra HDR gain-map offsets when present.
    """
    raw = file_path.read_bytes()
    if len(raw) < 4 or raw[:2] != b"\xff\xd8":
        return False

    xmp_app1_payload = XMP_HEADER + xmp_packet
    if len(xmp_app1_payload) + 2 > 65535:
        return False
    xmp_segment = (
        b"\xff\xe1"
        + struct.pack(">H", len(xmp_app1_payload) + 2)
        + xmp_app1_payload
    )

    out_chunks: list[bytes] = [b"\xff\xd8"]
    pos = 2
    out_len = 2
    xmp_inserted = False
    mpf_chunk_idx: int | None = None
    old_mpf_pos: int | None = None
    new_mpf_pos: int | None = None
    mpf_payload: bytes | None = None
    old_tail_start: int | None = None
    n = len(raw)

    while pos + 1 < n:
        if raw[pos] != 0xFF:
            old_tail_start = pos
            out_chunks.append(raw[pos:])
            break

        marker = raw[pos + 1]
        if marker in (0xD8, 0x01) or (0xD0 <= marker <= 0xD7):
            seg = raw[pos : pos + 2]
            out_chunks.append(seg)
            out_len += len(seg)
            pos += 2
            continue

        if marker in (0xDA, 0xD9):
            if not xmp_inserted:
                out_chunks.append(xmp_segment)
                out_len += len(xmp_segment)
                xmp_inserted = True
            old_tail_start = pos
            out_chunks.append(raw[pos:])
            break

        if pos + 4 > n:
            old_tail_start = pos
            out_chunks.append(raw[pos:])
            break

        seg_len = struct.unpack(">H", raw[pos + 2 : pos + 4])[0]
        seg_end = pos + 2 + seg_len
        if seg_end > n:
            old_tail_start = pos
            out_chunks.append(raw[pos:])
            break

        payload = raw[pos + 4 : seg_end]

        if marker == 0xE1 and payload.startswith(XMP_HEADER):
            if not xmp_inserted:
                out_chunks.append(xmp_segment)
                out_len += len(xmp_segment)
                xmp_inserted = True
        elif marker == 0xE1 and payload.startswith(EXIF_HEADER):
            patched_payload = _patch_exif_orientation_in_tiff_header(payload, orientation)
            seg = b"\xff\xe1" + struct.pack(">H", len(patched_payload) + 2) + patched_payload
            out_chunks.append(seg)
            out_len += len(seg)
        elif marker == 0xE2 and payload.startswith(MPF_HEADER):
            if mpf_chunk_idx is None:
                mpf_chunk_idx = len(out_chunks)
                old_mpf_pos = pos
                new_mpf_pos = out_len
                mpf_payload = payload
            seg = raw[pos:seg_end]
            out_chunks.append(seg)
            out_len += len(seg)
        else:
            seg = raw[pos:seg_end]
            out_chunks.append(seg)
            out_len += len(seg)

        pos = seg_end

    if not xmp_inserted:
        out_chunks.insert(1, xmp_segment)
        out_len += len(xmp_segment)
        if mpf_chunk_idx is not None and new_mpf_pos is not None:
            mpf_chunk_idx += 1
            new_mpf_pos += len(xmp_segment)

    if mpf_chunk_idx is not None and mpf_payload is not None and old_mpf_pos is not None and new_mpf_pos is not None:
        primary_size_delta = out_len - (old_tail_start if old_tail_start is not None else n)
        mpf_pos_delta = new_mpf_pos - old_mpf_pos
        secondary_offset_delta = primary_size_delta - mpf_pos_delta
        patched_mpf = _patch_mpf_app2_payload(
            mpf_payload,
            primary_size_delta=primary_size_delta,
            secondary_offset_delta=secondary_offset_delta,
        )
        if patched_mpf is None:
            logger.warning(
                "Skipping JPEG XMP write-back (malformed or unparseable APP2 MPF segment): %s",
                file_path,
            )
            return False
        out_chunks[mpf_chunk_idx] = (
            b"\xff\xe2" + struct.pack(">H", len(patched_mpf) + 2) + patched_mpf
        )

    tmp_path = file_path.with_suffix(file_path.suffix + ".tmp_xmp")
    tmp_path.write_bytes(b"".join(out_chunks))
    return _safe_atomic_replace(tmp_path, file_path)


def _inject_xmp_into_png_lossless(filepath: Path | str, xmp_packet_bytes: bytes) -> bool:
    """
    Losslessly embeds/replaces the uncompressed `iTXt` XMP chunk (keyword `XML:com.adobe.xmp`) in a PNG.
    Every other chunk (IDAT, eXIf, iCCP, pHYs, tEXt, ...) is copied bit-for-bit. Existing third-party
    XMP is merged by the caller. Returns False (no sidecar fallback) on invalid/corrupt PNGs.
    """
    file_path = Path(filepath)
    try:
        raw = file_path.read_bytes()
    except OSError:
        return False
    if raw[:8] != PNG_SIGNATURE:
        return False

    payload = PNG_XMP_KEYWORD + b"\x00\x00\x00\x00\x00" + xmp_packet_bytes
    xmp_chunk = (
        struct.pack(">I", len(payload))
        + b"iTXt"
        + payload
        + struct.pack(">I", zlib.crc32(b"iTXt" + payload) & 0xFFFFFFFF)
    )

    out: list[bytes] = [raw[:8]]
    pos = 8
    n = len(raw)
    seen_ihdr = False
    seen_iend = False
    inserted = False
    while pos + 12 <= n:
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > n:
            return False
        chunk = raw[pos:end]
        if not seen_ihdr:
            if ctype != b"IHDR":
                return False
            seen_ihdr = True
            out.append(chunk)
            pos = end
            continue
        if ctype == b"iTXt" and raw[pos + 8 : pos + 8 + len(PNG_XMP_KEYWORD) + 1] == PNG_XMP_KEYWORD + b"\x00":
            if not inserted:
                out.append(xmp_chunk)
                inserted = True
            # Drop the old (and any duplicate) XMP chunk
        else:
            if ctype == b"IDAT" and not inserted:
                out.append(xmp_chunk)
                inserted = True
            out.append(chunk)
        pos = end
        if ctype == b"IEND":
            seen_iend = True
            break
    if not seen_ihdr or not seen_iend:
        return False
    if not inserted:
        return False
    out.append(raw[pos:])  # trailing bytes after IEND, if any
    tmp_path = file_path.with_suffix(file_path.suffix + ".tmp_xmp")
    try:
        tmp_path.write_bytes(b"".join(out))
    except OSError:
        return False
    return _safe_atomic_replace(tmp_path, file_path)


def _webp_canvas_from_bitstream(fourcc: bytes, data: bytes) -> tuple[int, int, bool] | None:
    """Returns (width, height, has_alpha) from a simple VP8 / VP8L chunk payload."""
    if fourcc == b"VP8L" and len(data) >= 5 and data[0] == 0x2F:
        bits = int.from_bytes(data[1:5], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, bool((bits >> 28) & 1)
    if fourcc == b"VP8 " and len(data) >= 10 and data[3:6] == b"\x9d\x01\x2a":
        w = struct.unpack("<H", data[6:8])[0] & 0x3FFF
        h = struct.unpack("<H", data[8:10])[0] & 0x3FFF
        return w, h, False
    return None


def _inject_xmp_into_webp_lossless(filepath: Path | str, xmp_packet_bytes: bytes) -> bool:
    """
    Losslessly embeds/replaces the RIFF `XMP ` chunk in a WebP, upgrading simple VP8/VP8L files with a
    VP8X header (XMP flag 0x04) and leaving all bitstream/ICCP/EXIF/ALPH/ANIM chunks bit-for-bit untouched.
    Returns False (no sidecar fallback) on invalid/corrupt WebPs.
    """
    file_path = Path(filepath)
    try:
        raw = file_path.read_bytes()
    except OSError:
        return False
    if len(raw) < 20 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        return False
    riff_end = min(len(raw), 8 + struct.unpack("<I", raw[4:8])[0])

    chunks: list[tuple[bytes, bytes]] = []  # (fourcc, payload)
    pos = 12
    while pos + 8 <= riff_end:
        fourcc = raw[pos : pos + 4]
        size = struct.unpack("<I", raw[pos + 4 : pos + 8])[0]
        if pos + 8 + size > riff_end:
            return False
        chunks.append((fourcc, raw[pos + 8 : pos + 8 + size]))
        pos += 8 + size + (size & 1)
    if not chunks:
        return False

    xmp_payload = xmp_packet_bytes
    vp8x_idx = next((i for i, (cc, _) in enumerate(chunks) if cc == b"VP8X"), None)
    if vp8x_idx is None:
        bitstream = next(((cc, d) for cc, d in chunks if cc in (b"VP8 ", b"VP8L")), None)
        if bitstream is None:
            return False
        dims = _webp_canvas_from_bitstream(*bitstream)
        if dims is None:
            return False
        w, h, has_alpha = dims
        flags = 0x04 | (0x10 if has_alpha else 0)
        vp8x = bytes([flags, 0, 0, 0]) + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
        chunks.insert(0, (b"VP8X", vp8x))
    else:
        cc, data = chunks[vp8x_idx]
        if len(data) < 10:
            return False
        buf = bytearray(data)
        buf[0] |= 0x04
        chunks[vp8x_idx] = (cc, bytes(buf))

    xmp_idx = next((i for i, (cc, _) in enumerate(chunks) if cc == b"XMP "), None)
    if xmp_idx is None:
        chunks.append((b"XMP ", xmp_payload))
    else:
        chunks[xmp_idx] = (b"XMP ", xmp_payload)
        chunks = [c for i, c in enumerate(chunks) if not (c[0] == b"XMP " and i != xmp_idx)]

    body = bytearray(b"WEBP")
    for cc, data in chunks:
        body += cc + struct.pack("<I", len(data)) + data
        if len(data) & 1:
            body += b"\x00"
    out = b"RIFF" + struct.pack("<I", len(body)) + bytes(body) + raw[riff_end:]
    tmp_path = file_path.with_suffix(file_path.suffix + ".tmp_xmp")
    try:
        tmp_path.write_bytes(out)
    except OSError:
        return False
    return _safe_atomic_replace(tmp_path, file_path)


def _safe_atomic_replace(tmp_path: Path, target_path: Path, max_retries: int = 5) -> bool:
    """
    Atomically replaces target_path with tmp_path on Windows, retrying briefly on
    transient antivirus/indexer locks. Never falls back to non-atomic `write_bytes()`.
    """
    if target_path.exists():
        try:
            os.chmod(target_path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass

    for attempt in range(max_retries):
        try:
            os.replace(tmp_path, target_path)
            return True
        except (PermissionError, OSError) as exc:
            if attempt == max_retries - 1:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                logger.warning(
                    "Atomic replace failed for %s after %d attempts (%s); leaving file untouched.",
                    target_path,
                    max_retries,
                    exc,
                )
                return False
            time.sleep(0.04 * (2 ** attempt))
    return False


def _sync_single_media_item(
    media_detail: dict[str, Any],
    engine: DualDatabaseEngine | None = None,
    *,
    write_raw_sidecars: bool | None = None,
    active_video_path: Path | str | None = None,
) -> int | None:
    """
    Synchronizes metadata for a single media item losslessly under WLPG-clean format policy:
    - JPEG (.jpg/.jpeg): in-file APP1 XMP/EXIF embedding ONLY (never creates .jpg.xmp sidecars).
    - PNG (iTXt) / WebP (RIFF "XMP "): lossless in-file embedding ONLY (never sidecars).
    - Tier-2 (HEIC/AVIF/JXL/TIFF/DNG/MP4/MOV/M4V): in-file via ExifTool ONLY when ExifTool is available.
    - BMP/GIF/AVI/MKV/WMV (and Tier-2 when ExifTool unavailable): catalog-only (NEVER creates .xmp sidecars).
    - Camera RAW: writes .xmp sidecar ONLY when `write_raw_sidecars=True` AND either a sidecar
      already exists on disk or `has_writable_user_metadata()` is True.
    Preserves original filesystem mtime via os.utime and updates catalog.db.
    Returns preserved mtime (int epoch seconds) on success, or None if skipped/missing.
    """
    from src.core.exiftool_service import EXIFTOOL_WRITABLE_EXTS, ExifToolService, get_exiftool_service

    # Never write back un-enriched Stage-1 photo stubs or offline/missing rows.
    if int(media_detail.get("is_video") or 0) == 0 and media_detail.get("width") is None:
        return None
    if int(media_detail.get("is_missing") or 0) == 1 or int(media_detail.get("volume_offline") or 0) == 1:
        return None
    folder_path = media_detail.get("folder_path")
    filename = media_detail.get("filename")
    if not folder_path or not filename:
        return None

    file_path = Path(folder_path) / filename
    suffix = file_path.suffix.lower()
    is_vid = bool(media_detail.get("is_video"))
    et_avail = ExifToolService.is_available()
    is_tier2_exiftool = et_avail and (suffix in EXIFTOOL_WRITABLE_EXTS)

    # Catalog-only formats & videos (when not Tier-2 ExifTool-writable) never get sidecars or in-file writes
    if not is_tier2_exiftool and (is_vid or (suffix not in EMBEDDED_EXT_SET and suffix not in RAW_EXT_SET)):
        if engine is not None and "id" in media_detail:
            CatalogRepository(engine).mark_media_clean([int(media_detail["id"])])
        return None

    allow_raw = get_write_raw_sidecars_enabled() if write_raw_sidecars is None else bool(write_raw_sidecars)
    if not is_tier2_exiftool and suffix in RAW_EXT_SET and not allow_raw:
        return None

    if not file_path.exists() or not file_path.is_file():
        return None

    try:
        stat_res = file_path.stat(follow_symlinks=False)
        if is_cloud_only_stat(stat_res):
            return None
        orig_atime = stat_res.st_atime
        orig_mtime = stat_res.st_mtime
        cur_size = int(stat_res.st_size)
    except OSError:
        return None

    # External-modification conflict detection: do not overwrite files edited outside EPG
    cat_mtime = float(media_detail.get("mtime") or 0)
    cat_size = int(media_detail.get("size") or 0)
    if cat_mtime > 0 and cat_size > 0:
        size_changed = cur_size != cat_size
        mtime_changed = abs(orig_mtime - cat_mtime) > _EXTERNAL_MTIME_TOLERANCE_SECS
        if size_changed or mtime_changed:
            mid_val = int(media_detail.get("id") or 0)
            sig = (int(orig_mtime), cur_size)
            with _CONFLICT_SKIPPED_LOCK:
                already_logged = mid_val > 0 and _CONFLICT_SKIPPED.get(mid_val) == sig
                if mid_val > 0:
                    _CONFLICT_SKIPPED[mid_val] = sig
            if not already_logged:
                logger.warning(
                    "Skipping metadata write-back for %s (modified externally: disk mtime=%d/size=%d vs catalog mtime=%d/size=%d)",
                    file_path,
                    int(orig_mtime),
                    cur_size,
                    int(cat_mtime),
                    cat_size,
                )
            return None

    orientation = int(media_detail.get("orientation") or 1)
    if media_detail.get("width") is None and orientation == 1 and suffix in JPEG_EXT_SET:
        try:
            from PIL import Image

            with Image.open(file_path) as _im:
                _disk_ori = int(_im.getexif().get(0x0112) or 1)
            if _disk_ori in (2, 3, 4, 5, 6, 7, 8):
                orientation = _disk_ori
                media_detail = dict(media_detail)
                media_detail["orientation"] = orientation
        except Exception:
            pass

    ok = False
    if is_tier2_exiftool:
        if is_vid or suffix in {".mp4", ".mov", ".m4v"}:
            if _is_video_file_locked(file_path, active_video_path):
                logger.debug("Skipping locked video metadata write-back (retry later): %s", file_path)
                return None
        ok = get_exiftool_service().write_metadata(
            file_path,
            media_detail,
            preserve_mtime=True,
            is_video=is_vid,
        )
        if not ok:
            logger.warning("ExifTool in-file write failed for %s (skipping without sidecar fallback)", file_path)
            return None
    elif suffix in RAW_EXT_SET:
        # Camera RAW (opt-in only): write to .xmp sidecar, NEVER modify RAW container directly
        sidecar = _resolve_sidecar_write_path(file_path)
        sidecar_exists = sidecar.is_file()
        if not sidecar_exists and not has_writable_user_metadata(media_detail):
            # Hard empty-sidecar guard: never create a brand-new boilerplate .xmp file
            return None
        existing_xmp: bytes | None = None
        if sidecar_exists and not is_cloud_only_file(sidecar):
            try:
                existing_xmp = sidecar.read_bytes()
            except OSError:
                existing_xmp = None
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        sidecar_tmp = sidecar.with_suffix(sidecar.suffix + ".tmp_xmp")
        sidecar_tmp.write_bytes(xmp_packet)
        ok = _safe_atomic_replace(sidecar_tmp, sidecar)
        record_recently_written(sidecar, len(xmp_packet), int(time.time()))
    elif suffix in PNG_EXT_SET or suffix in WEBP_EXT_SET:
        # PNG iTXt / WebP "XMP " chunk: lossless in-file ONLY; never fall back to sidecars
        is_png = suffix in PNG_EXT_SET
        try:
            with open(file_path, "rb") as _fh:
                head12 = _fh.read(12)
        except OSError:
            return None
        valid = head12[:8] == PNG_SIGNATURE if is_png else (head12[:4] == b"RIFF" and head12[8:12] == b"WEBP")
        if not valid:
            logger.warning("Skipping metadata write-back for corrupt or misnamed %s: %s", suffix, file_path)
            return None
        existing_xmp = extract_png_xmp_packet(file_path) if is_png else extract_webp_xmp_packet(file_path)
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        try:
            ok = (
                _inject_xmp_into_png_lossless(file_path, xmp_packet)
                if is_png
                else _inject_xmp_into_webp_lossless(file_path, xmp_packet)
            )
        except Exception:
            logger.warning("Lossless %s XMP embedding failed: %s", suffix, file_path, exc_info=True)
            ok = False
        if not ok:
            logger.warning("Skipping %s metadata write-back (invalid structure): %s", suffix, file_path)
            return None
    else:
        # JPEG: embed losslessly in-file ONLY; never fall back to creating .jpg.xmp sidecars
        try:
            with open(file_path, "rb") as _fh:
                magic = _fh.read(2)
        except OSError:
            return None
        if magic != b"\xff\xd8":
            logger.warning(
                "Skipping JPEG metadata write-back for corrupt or misnamed file (missing SOI): %s",
                file_path,
            )
            return None
        existing_xmp = _extract_jpeg_xmp_packet(file_path)
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        if len(XMP_HEADER + xmp_packet) + 2 > 65535:
            logger.warning(
                "Skipping JPEG metadata write-back (XMP packet exceeds 64 KiB APP1 limit): %s",
                file_path,
            )
            return None
        ok = _inject_xmp_and_exif_into_jpeg_lossless(file_path, xmp_packet, orientation)

    if ok:
        try:
            os.utime(file_path, (orig_atime, orig_mtime))
        except OSError:
            pass
        try:
            cur_st = os.stat(file_path)
            new_size = int(cur_st.st_size)
            orig_mtime_int = int(cur_st.st_mtime)
        except OSError:
            orig_mtime_int = int(orig_mtime)
            new_size = int(media_detail.get("size") or 0)

        record_recently_written(file_path, new_size, orig_mtime_int)

        if engine is not None and "id" in media_detail:
            repo = CatalogRepository(engine)
            repo.mark_media_clean([int(media_detail["id"])], {int(media_detail["id"]): orig_mtime_int})
            with engine.write_lock:
                conn = engine.catalog_conn()
                conn.execute(
                    "UPDATE media SET size = ?, mtime = ? WHERE id = ?;",
                    (new_size, orig_mtime_int, int(media_detail["id"])),
                )
                conn.commit()
        return orig_mtime_int
    return None


def write_metadata_lossless(
    media_detail: dict[str, Any],
    *,
    write_raw_sidecars: bool | None = None,
) -> int | None:
    """
    Writes XMP and EXIF metadata for `media_detail` back to disk losslessly.
    Preserves original filesystem mtime via os.utime.
    Returns the file mtime (int epoch seconds) on success, or None if skipped/missing.
    """
    return _sync_single_media_item(media_detail, write_raw_sidecars=write_raw_sidecars)


def write_date_taken_directly(
    engine: DualDatabaseEngine,
    media_ids: Sequence[int],
    *,
    write_metadata: bool = True,
    update_file_mtime: bool = False,
) -> tuple[int, int]:
    """
    Targeted direct date write for selected media IDs without unpausing MetadataSyncDaemon.
    When write_metadata=False and update_file_mtime=True, skips EXIF/XMP writes and only
    updates filesystem mtime and catalog.db media.mtime.
    Returns (written_count, catalog_only_count).
    """
    written_count = 0
    catalog_only_count = 0
    repo = CatalogRepository(engine)
    for raw_id in media_ids:
        mid = int(raw_id)
        try:
            detail = repo.get_media_detail(mid)
        except KeyError:
            continue
        item = dict(detail)
        if write_metadata:
            if int(item.get("is_video") or 0) == 0 and item.get("width") is None:
                item["width"] = 0
            res_mtime = _sync_single_media_item(item, engine=engine)
            if res_mtime is not None:
                written_count += 1
            else:
                catalog_only_count += 1
        else:
            catalog_only_count += 1

        if update_file_mtime and item.get("date_taken") is not None:
            folder_path = item.get("folder_path")
            filename = item.get("filename")
            if folder_path and filename:
                file_path = Path(folder_path) / str(filename)
                if file_path.is_file() and not is_cloud_only_file(file_path):
                    new_ts = int(item["date_taken"])
                    if new_ts < 0:
                        logger.debug(
                            "Skipping os.utime for pre-1970 date_taken (%s) on %s",
                            new_ts,
                            file_path,
                        )
                    else:
                        try:
                            os.utime(file_path, (new_ts, new_ts))
                            st = os.stat(file_path)
                            new_mtime_int = int(st.st_mtime)
                            new_size = int(st.st_size)
                            record_recently_written(file_path, new_size, new_mtime_int)
                            with engine.write_lock:
                                conn = engine.catalog_conn()
                                conn.execute(
                                    "UPDATE media SET mtime = ?, size = ? WHERE id = ?;",
                                    (new_mtime_int, new_size, mid),
                                )
                                conn.commit()
                        except (OSError, ValueError, OverflowError):
                            logger.warning("Failed to update file mtime for %s", file_path, exc_info=True)
    return written_count, catalog_only_count


class _AsyncFlushSignals(QObject):
    batch_synced = Signal(list)
    sync_error = Signal(int, str)
    finished = Signal(bool)


class _AsyncFlushWorker(QRunnable):
    """
    Background worker that runs a single metadata flush batch on a worker thread.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        batch_limit: int,
        signals: _AsyncFlushSignals,
        stop_requested: threading.Event | None = None,
        write_raw_sidecars: bool = False,
    ) -> None:
        super().__init__()
        self.engine = engine
        self.batch_limit = batch_limit
        self.signals = signals
        self.stop_requested = stop_requested
        self.write_raw_sidecars = bool(write_raw_sidecars)
        self.skipped_conflicts: int = 0

    def run(self) -> None:
        has_more = False
        try:
            repo = CatalogRepository(self.engine)
            dirty_items = repo.fetch_dirty_media_batch(
                limit=self.batch_limit, write_raw_sidecars=self.write_raw_sidecars
            )
            if not dirty_items:
                return

            has_more = len(dirty_items) >= self.batch_limit
            synced_ids: list[int] = []
            updated_mtimes: dict[int, int] = {}
            updated_sizes: dict[int, int] = {}

            from src.imaging.recipe_persistence import compute_file_sig, file_sig_matches

            for item in dirty_items:
                if self.stop_requested and self.stop_requested.is_set():
                    has_more = False
                    break
                mid = int(item["id"])
                if int(item.get("is_video") or 0) == 0 and item.get("width") is None:
                    continue
                if int(item.get("is_missing") or 0) == 1 or int(item.get("volume_offline") or 0) == 1:
                    continue
                with _TRANSIENT_FAILURE_LOCK:
                    if _TRANSIENT_FAILURE_COUNTS.get(mid, 0) >= _MAX_TRANSIENT_RETRIES:
                        continue
                fp = item.get("folder_path")
                fn = item.get("filename")
                fpath = (Path(fp) / fn) if (fp and fn) else None
                if fpath is not None:
                    try:
                        _st = fpath.stat(follow_symlinks=False)
                        _sig = (int(_st.st_mtime), int(_st.st_size))
                        with _CONFLICT_SKIPPED_LOCK:
                            if _CONFLICT_SKIPPED.get(mid) == _sig:
                                self.skipped_conflicts += 1
                                continue
                    except OSError:
                        pass
                pre_recipe: str | None = None
                pre_sig_matched = False
                if fpath is not None:
                    try:
                        pre_recipe, pre_sig = repo.get_media_recipe(mid)
                        if pre_recipe and file_sig_matches(fpath, pre_sig):
                            pre_sig_matched = True
                    except Exception:
                        pass
                try:
                    new_mtime = write_metadata_lossless(
                        item, write_raw_sidecars=self.write_raw_sidecars
                    )
                    if new_mtime is not None:
                        with _TRANSIENT_FAILURE_LOCK:
                            _TRANSIENT_FAILURE_COUNTS.pop(mid, None)
                        synced_ids.append(mid)
                        updated_mtimes[mid] = new_mtime
                        if fpath is not None:
                            try:
                                updated_sizes[mid] = int(
                                    fpath.stat(follow_symlinks=False).st_size
                                )
                                if pre_sig_matched and pre_recipe is not None:
                                    new_sig = compute_file_sig(fpath)
                                    if new_sig is not None:
                                        repo.set_media_recipe(mid, pre_recipe, new_sig)
                            except OSError:
                                pass
                except Exception as exc:
                    with _TRANSIENT_FAILURE_LOCK:
                        fail_count = _TRANSIENT_FAILURE_COUNTS.get(mid, 0) + 1
                        _TRANSIENT_FAILURE_COUNTS[mid] = fail_count
                    logger.warning(
                        "Transient XMP write failure for media_id=%s (attempt %d/%d): %s",
                        mid,
                        fail_count,
                        _MAX_TRANSIENT_RETRIES,
                        exc,
                    )
                    self.signals.sync_error.emit(mid, str(exc))

            if synced_ids:
                repo.mark_media_clean(synced_ids, updated_mtimes, updated_sizes)
                self.signals.batch_synced.emit(synced_ids)
            elif dirty_items:
                has_more = False
        except Exception as exc:
            has_more = False
            self.signals.sync_error.emit(0, str(exc))
        finally:
            self.engine.close_thread_connections()
            self.signals.finished.emit(has_more)


class MetadataSyncDaemon(QObject):
    """
    Background worker daemon that polls catalog.db for metadata_dirty = 1 rows
    and writes XMP/EXIF back to disk without blocking the UI thread.
    """

    batch_synced = Signal(list)       # list[int] of synced media_ids
    sync_error = Signal(int, str)     # media_id, error_message

    def __init__(
        self,
        engine: DualDatabaseEngine,
        poll_interval_ms: int = 1500,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repo = CatalogRepository(engine)
        self.poll_interval_ms = poll_interval_ms
        self._running = False
        self._paused = False
        self._write_raw_sidecars = get_write_raw_sidecars_enabled()
        self.stop_requested = threading.Event()
        self._lock = threading.Lock()
        self._is_flushing = False
        self._active_flush_worker: _AsyncFlushWorker | None = None
        self._timer: QTimer | None = None
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(1)

    def is_paused(self) -> bool:
        """Returns whether background file write-back is currently paused (Safe Mode)."""
        return self._paused

    def set_paused(self, paused: bool) -> None:
        """Pauses or resumes background file write-back."""
        self._paused = bool(paused)

    def write_raw_sidecars_enabled(self) -> bool:
        """Returns whether opt-in .xmp sidecar writes for Camera RAW files are enabled."""
        return self._write_raw_sidecars

    def set_write_raw_sidecars(self, enabled: bool) -> None:
        """Enables or disables opt-in .xmp sidecar writes for Camera RAW files."""
        self._write_raw_sidecars = bool(enabled)

    def notify_dirty(self) -> None:
        """Wakes the daemon to sync dirty metadata rows immediately if running and not paused."""
        if not self._running or self._paused or self._is_flushing or self.stop_requested.is_set():
            return
        QTimer.singleShot(0, self._on_timer_tick)

    def start(self) -> None:
        self._running = True
        self.stop_requested.clear()
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setInterval(self.poll_interval_ms)
            self._timer.timeout.connect(self._on_timer_tick)
        self._timer.start()

    def stop(self, timeout_ms: int = 800) -> None:
        self._running = False
        self.stop_requested.set()
        if self._timer is not None and self._timer.isActive():
            self._timer.stop()
        self._thread_pool.clear()
        self._thread_pool.waitForDone(max(0, int(timeout_ms)))

    def _on_timer_tick(self) -> None:
        if not self._running or self._is_flushing or self._paused or self.stop_requested.is_set():
            return
        self._is_flushing = True
        signals = _AsyncFlushSignals(self)
        signals.batch_synced.connect(self.batch_synced.emit)
        signals.sync_error.connect(self.sync_error.emit)
        signals.finished.connect(self._on_flush_finished)
        worker = _AsyncFlushWorker(
            self.engine,
            batch_limit=25,
            signals=signals,
            stop_requested=self.stop_requested,
            write_raw_sidecars=self._write_raw_sidecars,
        )
        worker.setAutoDelete(False)
        self._active_flush_worker = worker
        self._thread_pool.start(worker)

    def _on_flush_finished(self, has_more: bool = False) -> None:
        self._is_flushing = False
        w = getattr(self, "_active_flush_worker", None)
        self._active_flush_worker = None
        if w is not None:
            try:
                w.signals.deleteLater()
            except RuntimeError:
                pass
        if has_more and self._running and not self._paused and not self.stop_requested.is_set():
            QTimer.singleShot(50, self._on_timer_tick)

    def flush_now(self, batch_limit: int = 100, force: bool = False) -> int:
        """
        Synchronously drains dirty metadata items (up to batch_limit per pass until clean).
        If paused and not force, returns 0 immediately without modifying files.
        Returns total number of media items synced to disk.
        """
        if self._paused and not force:
            return 0
        total_synced = 0
        with self._lock:
            while True:
                dirty_items = self.repo.fetch_dirty_media_batch(
                    limit=batch_limit, write_raw_sidecars=self._write_raw_sidecars
                )
                if not dirty_items:
                    break

                synced_ids: list[int] = []
                updated_mtimes: dict[int, int] = {}

                for item in dirty_items:
                    mid = int(item["id"])
                    try:
                        new_mtime = write_metadata_lossless(
                            item, write_raw_sidecars=self._write_raw_sidecars
                        )
                        if new_mtime is not None:
                            synced_ids.append(mid)
                            updated_mtimes[mid] = new_mtime
                    except Exception as exc:
                        self.sync_error.emit(mid, str(exc))
                        # Still mark clean or skip to avoid infinite tight loop on read-only file
                        synced_ids.append(mid)

                if synced_ids:
                    self.repo.mark_media_clean(synced_ids, updated_mtimes)
                    total_synced += len(synced_ids)
                    self.batch_synced.emit(synced_ids)

                if len(dirty_items) < batch_limit:
                    break
        return total_synced

