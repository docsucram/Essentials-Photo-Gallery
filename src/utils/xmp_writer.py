"""
Pure-Python, Qt-free, cv2-free XMP packet builder and lossless JPEG/PNG/WebP
XMP & EXIF injector for Essentials Photo Gallery.

Shared by `src/workers/xmp_sync_worker.py` (background metadata sync daemon)
and `src/utils/export_metadata.py` (export & viewer save metadata hygiene)
without pulling in PySide6, OpenCV, or database modules.
"""

from __future__ import annotations

import datetime
import io
import logging
import os
import stat
import struct
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from src.utils.runtime_helpers import EPOCH_UTC
from src.utils.xmp_parser import PNG_SIGNATURE, PNG_XMP_KEYWORD

logger = logging.getLogger(__name__)

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
EXIF_HEADER = b"Exif\x00\x00"
MPF_HEADER = b"MPF\x00"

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

for _prefix, _uri in NS.items():
    ET.register_namespace(_prefix, _uri)


def _epoch_to_datetime_utc(epoch: int) -> datetime.datetime:
    """Convert Unix epoch seconds (including negative pre-1970 values) to UTC datetime."""
    return EPOCH_UTC + datetime.timedelta(seconds=int(epoch))


def _rating_to_microsoft_percent(rating: int) -> int:
    mapping = {0: 0, 1: 1, 2: 25, 3: 50, 4: 75, 5: 99}
    return mapping.get(int(rating), 0)


def _format_xmp_gps_coordinate(value: float, *, is_lon: bool = False) -> str:
    """Format a decimal degree coordinate as XMP GPSCoordinate (``DDD,MM.mmmmmN/S/E/W``)."""
    hemi = ("E" if value >= 0 else "W") if is_lon else ("N" if value >= 0 else "S")
    abs_val = abs(float(value))
    deg = int(abs_val)
    mins = (abs_val - deg) * 60.0
    if round(mins, 5) >= 60.0:
        deg += 1
        mins = 0.0
    return f"{deg},{mins:.5f}{hemi}"


def build_wlpg_xmp_packet(media_detail: dict[str, Any]) -> bytes:
    """
    Constructs a standards-compliant WLPG / Lightroom / digiKam / MWG XMP packet containing:
    - xmp:Rating & MicrosoftPhoto:Rating (0..5 & 0, 1, 25, 50, 75, 99)
    - tiff:Orientation & exif:DateTimeOriginal
    - dc:description & dc:title (caption), dc:creator (author)
    - Iptc4xmpCore:Location (location_name) & exif:GPSLatitude/Longitude (XMP GPSCoordinate)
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
            if not (abs(f_lat) < 1e-5 and abs(f_lon) < 1e-5) and -90.0 <= f_lat <= 90.0 and -180.0 <= f_lon <= 180.0:
                lat_str = _format_xmp_gps_coordinate(f_lat, is_lon=False)
                lon_str = _format_xmp_gps_coordinate(f_lon, is_lon=True)
                gps_xml = (
                    f"\n      <exif:GPSLatitude>{lat_str}</exif:GPSLatitude>"
                    f"\n      <exif:GPSLongitude>{lon_str}</exif:GPSLongitude>"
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

            rect_str = f"{rx:.6f}, {ry:.6f}, {rw:.6f}, {rh:.6f}"
            mp_region_li_list.append(
                f"""              <rdf:li rdf:parseType="Resource">
                <MPReg:PersonDisplayName>{pname}</MPReg:PersonDisplayName>
                <MPReg:Rectangle>{rect_str}</MPReg:Rectangle>
              </rdf:li>"""
            )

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


def _patch_exif_datetime_in_tiff_header(
    exif_payload: bytes, new_date_taken: int | None
) -> bytes:
    """
    Losslessly patches EXIF DateTimeOriginal (0x9003) — and DateTimeDigitized (0x9004)
    when it matched the prior DateTimeOriginal — strictly in-place inside an existing
    JPEG EXIF APP1 payload (20-byte ASCII slots, zero byte shifts, MakerNote-safe).
    Never modifies IFD0 Tag 306 (DateTime).
    """
    if new_date_taken is None or not exif_payload.startswith(EXIF_HEADER) or len(exif_payload) < 16:
        return exif_payload
    try:
        dt = _epoch_to_datetime_utc(int(new_date_taken))
        new_dt_bytes = dt.strftime("%Y:%m:%d %H:%M:%S").encode("ascii") + b"\x00"
        if len(new_dt_bytes) != 20:
            return exif_payload
    except Exception:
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
        num_ifd0 = struct.unpack(f"{endian}H", tiff[ifd0_offset : ifd0_offset + 2])[0]
        exif_ifd_offset: int | None = None
        pos = ifd0_offset + 2
        for _ in range(num_ifd0):
            if pos + 12 > len(tiff):
                break
            tag_id, field_type, count = struct.unpack(f"{endian}HHI", tiff[pos : pos + 8])
            if tag_id == 0x8769 and field_type in (4, 13) and count == 1:
                exif_ifd_offset = struct.unpack(f"{endian}I", tiff[pos + 8 : pos + 12])[0]
                break
            pos += 12

        if exif_ifd_offset is None or exif_ifd_offset + 2 > len(tiff):
            return exif_payload

        num_exif = struct.unpack(f"{endian}H", tiff[exif_ifd_offset : exif_ifd_offset + 2])[0]
        dto_off: int | None = None
        dtd_off: int | None = None
        epos = exif_ifd_offset + 2
        for _ in range(num_exif):
            if epos + 12 > len(tiff):
                break
            tag_id, field_type, count = struct.unpack(f"{endian}HHI", tiff[epos : epos + 8])
            if tag_id == 0x9003 and field_type == 2 and count == 20:
                cand = struct.unpack(f"{endian}I", tiff[epos + 8 : epos + 12])[0]
                if 8 <= cand and cand + 20 <= len(tiff):
                    dto_off = cand
            elif tag_id == 0x9004 and field_type == 2 and count == 20:
                cand = struct.unpack(f"{endian}I", tiff[epos + 8 : epos + 12])[0]
                if 8 <= cand and cand + 20 <= len(tiff):
                    dtd_off = cand
            epos += 12

        if dto_off is None:
            return exif_payload

        old_dto = bytes(tiff[dto_off : dto_off + 20])
        tiff[dto_off : dto_off + 20] = new_dt_bytes
        if dtd_off is not None and bytes(tiff[dtd_off : dtd_off + 20]) == old_dto:
            tiff[dtd_off : dtd_off + 20] = new_dt_bytes
        return EXIF_HEADER + bytes(tiff)
    except Exception:
        return exif_payload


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

    old_p_size = struct.unpack(f"{endian}I", buf[entries_pos + 4 : entries_pos + 8])[0]
    new_p_size = old_p_size + primary_size_delta
    if new_p_size <= 0 or new_p_size > 0xFFFFFFFF:
        return None
    buf[entries_pos + 4 : entries_pos + 8] = struct.pack(f"{endian}I", new_p_size)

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


def _inject_xmp_and_exif_into_jpeg_lossless(
    file_path: Path,
    xmp_packet: bytes,
    orientation: int,
    *,
    date_taken: int | None = None,
) -> bool:
    """
    Losslessly injects/replaces the XMP APP1 segment (FF E1) and patches EXIF Orientation
    (and optionally EXIF DateTimeOriginal in-place) in a JPEG file while keeping the
    compressed image scan (FF DA .. FF D9) 100% byte-identical.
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
            if date_taken is not None:
                patched_payload = _patch_exif_datetime_in_tiff_header(patched_payload, date_taken)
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
    out.append(raw[pos:])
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

    chunks: list[tuple[bytes, bytes]] = []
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


__all__ = [
    "EXIF_HEADER",
    "MPF_HEADER",
    "NS",
    "XMP_HEADER",
    "_MANAGED_XMP_TAGS",
    "_extract_jpeg_xmp_packet",
    "_extract_xmp_xml_slice",
    "_format_xmp_gps_coordinate",
    "_inject_xmp_and_exif_into_jpeg_lossless",
    "_inject_xmp_into_png_lossless",
    "_inject_xmp_into_webp_lossless",
    "_patch_exif_datetime_in_tiff_header",
    "_patch_exif_orientation_in_tiff_header",
    "_patch_mpf_app2_payload",
    "_rating_to_microsoft_percent",
    "_safe_atomic_replace",
    "_webp_canvas_from_bitstream",
    "build_wlpg_xmp_packet",
    "merge_wlpg_xmp_packet",
]
