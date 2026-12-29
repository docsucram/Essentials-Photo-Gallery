"""
Pure-Python XMP metadata & EXIF/ISO datetime parser.

Shared canonical implementation used by both catalog schema migrations (src/db)
and background scanning/sync workers (src/workers) with zero db/, workers/, or ui/
imports.
"""

from __future__ import annotations

import datetime
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any



def _parse_iso_or_exif_datetime(dt_str: str) -> int | None:
    s = dt_str.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(s[:19], fmt).replace(
                tzinfo=datetime.timezone.utc
            )
            if dt.year < 1826 or dt.year > 2100:
                return None
            epoch_zero = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
            ts = int((dt - epoch_zero).total_seconds())
            # Reject unset QuickTime/MP4 epoch zero (1904-01-01, -2082844800) and Unix epoch zero (1970-01-01 / 1969-12-31)
            if abs(ts - (-2082844800)) <= 172800 or abs(ts) <= 86400:
                return None
            return ts
        except ValueError:
            continue
    return None



def _ms_percent_to_stars(pct: int) -> int:
    if pct <= 0:
        return 0
    if pct <= 12:
        return 1
    if pct <= 37:
        return 2
    if pct <= 62:
        return 3
    if pct <= 87:
        return 4
    return 5


_XMP_NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "MicrosoftPhoto": "http://ns.microsoft.com/photo/1.0/",
    "MP": "http://ns.microsoft.com/photo/1.2/",
    "MPRI": "http://ns.microsoft.com/photo/1.2/t/RegionInfo#",
    "MPReg": "http://ns.microsoft.com/photo/1.2/t/Region#",
    "mwg-rs": "http://www.metadataworkinggroup.com/schemas/regions/",
    "stDim": "http://ns.adobe.com/xap/1.0/sType/Dimensions#",
    "stArea": "http://ns.adobe.com/xmp/sType/Area#",
    "stEvt": "http://ns.adobe.com/xap/1.0/sType/ResourceEvent#",
    "lr": "http://ns.adobe.com/lightroom/1.0/",
    "digiKam": "http://www.digikam.org/ns/1.0/",
    "Iptc4xmpCore": "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/",
}


def transform_box_raw_to_display(
    rect: tuple[float, float, float, float] | list[float],
    orientation: int,
) -> tuple[float, float, float, float]:
    """
    Transforms a normalized bounding box [x, y, w, h] from raw unrotated sensor space
    to display space according to EXIF orientation.
    """
    x, y, w, h = rect
    if orientation == 6:  # 90° CW: (x, y) -> (1 - (y + h), x), (w, h) -> (h, w)
        rx, ry, rw, rh = 1.0 - (y + h), x, h, w
    elif orientation == 8:  # 90° CCW / 270° CW: (x, y) -> (y, 1 - (x + w)), (w, h) -> (h, w)
        rx, ry, rw, rh = y, 1.0 - (x + w), h, w
    elif orientation == 3:  # 180°: (x, y) -> (1 - (x + w), 1 - (y + h)), (w, h) -> (w, h)
        rx, ry, rw, rh = 1.0 - (x + w), 1.0 - (y + h), w, h
    elif orientation == 2:  # Flip horizontal
        rx, ry, rw, rh = 1.0 - (x + w), y, w, h
    elif orientation == 4:  # Flip vertical
        rx, ry, rw, rh = x, 1.0 - (y + h), w, h
    elif orientation == 5:  # Transpose
        rx, ry, rw, rh = y, x, h, w
    elif orientation == 7:  # Transverse
        rx, ry, rw, rh = 1.0 - (y + h), 1.0 - (x + w), h, w
    else:  # Orientation 1 or default
        rx, ry, rw, rh = x, y, w, h

    rx = max(0.0, min(1.0, rx))
    ry = max(0.0, min(1.0, ry))
    rw = max(0.0, min(1.0 - rx, rw))
    rh = max(0.0, min(1.0 - ry, rh))
    return (rx, ry, rw, rh)


def _parse_xmp_gps_coord(raw: str | None) -> float | None:
    """Parse XMP GPSCoordinate (``DDD,MM.mmmmN``, ``DDD,MM,SS.ssW``) or signed decimal float."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    hemi = ""
    if s[-1].upper() in ("N", "S", "E", "W"):
        hemi = s[-1].upper()
        s = s[:-1].strip()
    sign = -1.0 if hemi in ("S", "W") else 1.0
    if "," in s:
        parts = [p.strip() for p in s.split(",") if p.strip()]
        try:
            if len(parts) == 2:
                deg = float(parts[0])
                mins = float(parts[1])
                val = abs(deg) + (mins / 60.0)
                if not hemi and deg < 0:
                    sign = -1.0
                return sign * val
            if len(parts) == 3:
                deg = float(parts[0])
                mins = float(parts[1])
                secs = float(parts[2])
                val = abs(deg) + (mins / 60.0) + (secs / 3600.0)
                if not hemi and deg < 0:
                    sign = -1.0
                return sign * val
        except ValueError:
            return None
        return None
    try:
        val = float(s)
        if hemi:
            return sign * abs(val)
        return val
    except ValueError:
        return None


def parse_xmp_packet_bytes(
    xmp_bytes: bytes,
    image_width: int | None = None,
    image_height: int | None = None,
    raw_width: int | None = None,
    raw_height: int | None = None,
    orientation: int | None = None,
) -> dict[str, Any]:
    """
    Parses WLPG / Lightroom / digiKam / MWG XMP XML bytes into structured metadata fields
    with 100% deterministic face region handling matching digiKam and Windows Live Photo Gallery.
    """
    result: dict[str, Any] = {
        "rating": None,
        "orientation": None,
        "date_taken": None,
        "caption": None,
        "author": None,
        "location_name": None,
        "lat": None,
        "lon": None,
        "hierarchical_tags": [],
        "people": [],
        "applied_to_dimensions": None,
    }
    try:
        start_idx = xmp_bytes.find(b"<x:xmpmeta")
        end_idx = xmp_bytes.find(b"</x:xmpmeta>")
        if start_idx == -1 or end_idx == -1:
            return result
        xml_slice = xmp_bytes[start_idx : end_idx + len(b"</x:xmpmeta>")]
        try:
            root = ET.fromstring(xml_slice)
        except Exception:
            root = ET.fromstring(xml_slice.decode("utf-8", errors="ignore"))

        raw_ms_rating = None
        for desc in root.findall(".//rdf:Description", _XMP_NS):
            rating_attr = desc.attrib.get(f"{{{_XMP_NS['xmp']}}}Rating")
            if rating_attr is not None:
                try:
                    rv = int(rating_attr)
                    result["rating"] = -1 if rv < 0 else max(0, min(5, rv))
                except ValueError:
                    pass

            if raw_ms_rating is None:
                ms_attr = desc.attrib.get(f"{{{_XMP_NS['MicrosoftPhoto']}}}Rating")
                if ms_attr is not None:
                    raw_ms_rating = ms_attr

            orient_attr = desc.attrib.get(f"{{{_XMP_NS['tiff']}}}Orientation")
            if orient_attr is not None:
                try:
                    result["orientation"] = int(orient_attr)
                except ValueError:
                    pass

            dt_attr = desc.attrib.get(f"{{{_XMP_NS['exif']}}}DateTimeOriginal") or desc.attrib.get(f"{{{_XMP_NS['xmp']}}}CreateDate")
            if dt_attr and result["date_taken"] is None:
                result["date_taken"] = _parse_iso_or_exif_datetime(dt_attr)

        if result["rating"] is None:
            r_el = root.find(".//xmp:Rating", _XMP_NS)
            if r_el is not None and r_el.text:
                try:
                    rv = int(r_el.text.strip())
                    result["rating"] = -1 if rv < 0 else max(0, min(5, rv))
                except ValueError:
                    pass

        if result["rating"] is None:
            if raw_ms_rating is None:
                ms_el = root.find(".//MicrosoftPhoto:Rating", _XMP_NS)
                if ms_el is not None and ms_el.text:
                    raw_ms_rating = ms_el.text.strip()
            if raw_ms_rating is not None:
                try:
                    result["rating"] = _ms_percent_to_stars(int(raw_ms_rating))
                except ValueError:
                    pass

        if result["date_taken"] is None:
            for dt_tag in (".//xmp:CreateDate", ".//photoshop:DateCreated", ".//exif:DateTimeOriginal"):
                dt_el = root.find(dt_tag, _XMP_NS)
                if dt_el is not None and dt_el.text:
                    try:
                        result["date_taken"] = _parse_iso_or_exif_datetime(dt_el.text.strip())
                        if result["date_taken"] is not None:
                            break
                    except Exception:
                        pass

        # Fallback for edited/exported JPEGs where DateTimeOriginal/CreateDate were stripped
        # but xmpMM:History stEvt:when or xmp:ModifyDate preserves the original edit date.
        # xmp:MetadataDate is intentionally excluded because tagging or rating a genuinely
        # undated photo stamps xmp:MetadataDate = today and must not fabricate date_taken.
        if result["date_taken"] is None:
            hist_ts: list[int] = []
            for el in root.iter():
                when_val = el.attrib.get(f"{{{_XMP_NS['stEvt']}}}when")
                if when_val:
                    parsed_ts = _parse_iso_or_exif_datetime(when_val)
                    if parsed_ts is not None:
                        hist_ts.append(parsed_ts)
            if hist_ts:
                result["date_taken"] = min(hist_ts)
        if result["date_taken"] is None:
            for desc in root.findall(".//rdf:Description", _XMP_NS):
                mod_attr = desc.attrib.get(f"{{{_XMP_NS['xmp']}}}ModifyDate")
                if mod_attr:
                    result["date_taken"] = _parse_iso_or_exif_datetime(mod_attr)
                    if result["date_taken"] is not None:
                        break
        if result["date_taken"] is None:
            mod_el = root.find(".//xmp:ModifyDate", _XMP_NS)
            if mod_el is not None and mod_el.text:
                result["date_taken"] = _parse_iso_or_exif_datetime(mod_el.text.strip())

        # Caption (prefer dc:description, fallback to dc:title or photoshop:Headline)
        cap_el = root.find(".//dc:description/rdf:Alt/rdf:li", _XMP_NS)
        if cap_el is not None and cap_el.text is not None:
            result["caption"] = cap_el.text.strip()
        if not result["caption"]:
            title_el = root.find(".//dc:title/rdf:Alt/rdf:li", _XMP_NS)
            if title_el is not None and title_el.text is not None:
                result["caption"] = title_el.text.strip()
        if not result["caption"]:
            hl_el = root.find(".//photoshop:Headline", _XMP_NS)
            if hl_el is not None and hl_el.text is not None:
                result["caption"] = hl_el.text.strip()

        # Author / Creator
        author_el = root.find(".//dc:creator/rdf:Seq/rdf:li", _XMP_NS)
        if author_el is not None and author_el.text:
            result["author"] = author_el.text.strip()

        # Location name
        loc_el = root.find(".//Iptc4xmpCore:Location", _XMP_NS)
        if loc_el is not None and loc_el.text:
            result["location_name"] = loc_el.text.strip()

        # GPS lat / lon (supports both XMP GPSCoordinate DDD,MM.mmmmN/W and legacy signed decimals,
        # stored as either child elements or rdf:Description attributes)
        lat_raw: str | None = None
        lon_raw: str | None = None
        lat_el = root.find(".//exif:GPSLatitude", _XMP_NS)
        lon_el = root.find(".//exif:GPSLongitude", _XMP_NS)
        if lat_el is not None and lat_el.text:
            lat_raw = lat_el.text.strip()
        if lon_el is not None and lon_el.text:
            lon_raw = lon_el.text.strip()
        if lat_raw is None or lon_raw is None:
            for desc in root.findall(".//rdf:Description", _XMP_NS):
                if lat_raw is None:
                    la = desc.attrib.get(f"{{{_XMP_NS['exif']}}}GPSLatitude")
                    if la:
                        lat_raw = la.strip()
                if lon_raw is None:
                    lo = desc.attrib.get(f"{{{_XMP_NS['exif']}}}GPSLongitude")
                    if lo:
                        lon_raw = lo.strip()
        result["lat"] = _parse_xmp_gps_coord(lat_raw)
        result["lon"] = _parse_xmp_gps_coord(lon_raw)
        if (
            result["lat"] is not None
            and result["lon"] is not None
            and abs(result["lat"]) < 1e-5
            and abs(result["lon"]) < 1e-5
        ):
            result["lat"] = None
            result["lon"] = None

        # Hierarchical and descriptive tags
        hier_tags: list[str] = []
        for tag_xpath in (
            ".//MicrosoftPhoto:LastKeywordXMP/rdf:Bag/rdf:li",
            ".//lr:hierarchicalSubject/rdf:Bag/rdf:li",
            ".//digiKam:TagsList/rdf:Seq/rdf:li",
        ):
            for li in root.findall(tag_xpath, _XMP_NS):
                if li.text and li.text.strip():
                    norm = li.text.strip().replace("|", "/")
                    if norm not in hier_tags:
                        hier_tags.append(norm)

        # Collect leaf names of all hierarchical tags (case-insensitive)
        hier_leaves = {t.split("/")[-1].strip().lower() for t in hier_tags}

        # Flat tags from dc:subject (Dublin Core flat fallback).
        # Only add if not already represented as a leaf or path of a hierarchical tag.
        for li in root.findall(".//dc:subject/rdf:Bag/rdf:li", _XMP_NS):
            if li.text and li.text.strip():
                raw_t = li.text.strip().replace("|", "/")
                if "/" in raw_t:
                    if raw_t not in hier_tags:
                        hier_tags.append(raw_t)
                        hier_leaves.add(raw_t.split("/")[-1].strip().lower())
                else:
                    if raw_t.lower() not in hier_leaves and raw_t not in hier_tags:
                        hier_tags.append(raw_t)
                        hier_leaves.add(raw_t.lower())

        result["hierarchical_tags"] = hier_tags

        # ---------------------------------------------------------------------
        # Deterministic Face Region Parsing:
        # 1. Strict Per-Item <rdf:li> Pairing (never separate .findall() lists)
        # 2. Prefer mwg-rs:Regions (digiKam standard). If present, ignore MP:RegionInfo.
        # 3. Fallback to MP:RegionInfo only if mwg-rs:Regions is absent.
        # ---------------------------------------------------------------------
        def _local(t: str) -> str:
            return t.split("}")[-1] if "}" in t else t

        def _attr_or_child(el: ET.Element, name: str) -> str | None:
            for k, v in el.attrib.items():
                if _local(k).lower() == name.lower():
                    return v
            for ch in el:
                if _local(ch.tag).lower() == name.lower() and ch.text:
                    return ch.text.strip()
            return None

        # Check mwg-rs:AppliedToDimensions
        applied_w: int | None = None
        applied_h: int | None = None
        dim_el = root.find(".//mwg-rs:AppliedToDimensions", _XMP_NS)
        if dim_el is not None:
            w_str = _attr_or_child(dim_el, "w") or _attr_or_child(dim_el, "width")
            h_str = _attr_or_child(dim_el, "h") or _attr_or_child(dim_el, "height")
            if w_str and h_str:
                try:
                    applied_w = int(float(w_str))
                    applied_h = int(float(h_str))
                    result["applied_to_dimensions"] = (applied_w, applied_h)
                except ValueError:
                    pass

        mwg_people: list[dict[str, Any]] = []
        rlist_parent = root.find(".//mwg-rs:RegionList", _XMP_NS)
        if rlist_parent is not None:
            # Iterate strictly over each <rdf:li> inside mwg-rs:RegionList
            for li in rlist_parent.findall(".//rdf:li", _XMP_NS) or [c for c in rlist_parent.iter() if _local(c.tag).lower() == "li"]:
                pname = _attr_or_child(li, "name")
                if not pname:
                    name_el = li.find(".//mwg-rs:Name", _XMP_NS)
                    if name_el is not None and name_el.text:
                        pname = name_el.text.strip()
                if not pname:
                    name_el = li.find(".//Name")
                    if name_el is not None and name_el.text:
                        pname = name_el.text.strip()

                area_el = li.find(".//mwg-rs:Area", _XMP_NS)
                if area_el is None:
                    area_el = li.find(".//Area")
                if area_el is None and any(_local(k).lower() in ("x", "y", "w", "h") for k in li.attrib):
                    area_el = li

                if pname and area_el is not None:
                    cx_str = _attr_or_child(area_el, "x")
                    cy_str = _attr_or_child(area_el, "y")
                    w_str = _attr_or_child(area_el, "w") or _attr_or_child(area_el, "width")
                    h_str = _attr_or_child(area_el, "h") or _attr_or_child(area_el, "height")
                    if cx_str and cy_str and w_str and h_str:
                        try:
                            f_cx = float(cx_str)
                            f_cy = float(cy_str)
                            f_w = float(w_str)
                            f_h = float(h_str)
                            # Convert center (cx, cy, w, h) to top-left (rx, ry, rw, rh)
                            rx = max(0.0, f_cx - (f_w / 2.0))
                            ry = max(0.0, f_cy - (f_h / 2.0))
                            rw = min(1.0 - rx, f_w)
                            rh = min(1.0 - ry, f_h)
                            mwg_people.append({"name": pname, "rect": (rx, ry, rw, rh)})
                        except (ValueError, TypeError):
                            pass

        effective_orient = orientation or result.get("orientation") or 1
        disp_w = image_width
        disp_h = image_height

        if mwg_people:
            # Rule for mwg-rs:Regions (Primary Source — Used by digiKam):
            # Check AppliedToDimensions against post-exif_transpose display (disp_w, disp_h):
            # - If stDim is present and (st_w == disp_w and st_h == disp_h) (or same aspect orientation), do NOT rotate.
            # - Only rotate if st_w == raw_w and st_h == raw_h while disp_w == raw_h (orientations 5, 6, 7, 8).
            should_rotate = False
            if applied_w and applied_h:
                dim_is_portrait = (applied_h > applied_w)
                disp_is_portrait = (disp_h > disp_w) if (disp_w and disp_h) else None

                if (applied_w == disp_w and applied_h == disp_h) or (
                    disp_is_portrait is not None and dim_is_portrait == disp_is_portrait
                ):
                    should_rotate = False
                elif raw_width and raw_height and (applied_w == raw_width and applied_h == raw_height) and (
                    disp_w == raw_height or effective_orient in (5, 6, 7, 8)
                ):
                    should_rotate = True
                elif disp_is_portrait is not None and dim_is_portrait != disp_is_portrait and effective_orient in (5, 6, 7, 8):
                    should_rotate = True

            if should_rotate and effective_orient in (2, 3, 4, 5, 6, 7, 8):
                result["people"] = [
                    {"name": p["name"], "rect": transform_box_raw_to_display(p["rect"], effective_orient)}
                    for p in mwg_people
                ]
            else:
                result["people"] = mwg_people

        else:
            # Fallback to MP:RegionInfo (WLPG standard)
            mp_people: list[dict[str, Any]] = []
            for reg_node in (root.find(".//MP:RegionInfo", _XMP_NS), root.find(".//MPRI:Regions", _XMP_NS)):
                if reg_node is None:
                    continue
                for li in reg_node.findall(".//rdf:li", _XMP_NS) or [c for c in reg_node.iter() if _local(c.tag).lower() == "li"]:
                    rect_str = _attr_or_child(li, "rectangle")
                    pname = _attr_or_child(li, "persondisplayname") or _attr_or_child(li, "name")
                    if not pname:
                        name_el = li.find(".//MPReg:PersonDisplayName", _XMP_NS)
                        if name_el is not None and name_el.text:
                            pname = name_el.text.strip()
                    if not rect_str:
                        rect_el = li.find(".//MPReg:Rectangle", _XMP_NS)
                        if rect_el is not None and rect_el.text:
                            rect_str = rect_el.text.strip()

                    if pname and rect_str:
                        try:
                            parts = [float(x.strip()) for x in rect_str.split(",")]
                            if len(parts) == 4:
                                rx = max(0.0, min(1.0, parts[0]))
                                ry = max(0.0, min(1.0, parts[1]))
                                rw = max(0.0, min(1.0 - rx, parts[2]))
                                rh = max(0.0, min(1.0 - ry, parts[3]))
                                mp_people.append({"name": pname, "rect": (rx, ry, rw, rh)})
                        except (ValueError, TypeError):
                            pass
                if mp_people:
                    break

            if mp_people:
                if effective_orient in (2, 3, 4, 5, 6, 7, 8):
                    result["people"] = [
                        {"name": p["name"], "rect": transform_box_raw_to_display(p["rect"], effective_orient)}
                        for p in mp_people
                    ]
                else:
                    result["people"] = mp_people
            else:
                result["people"] = []

    except Exception:
        pass
    return result





PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_XMP_KEYWORD = b"XML:com.adobe.xmp"


def parse_png_itxt_xmp(chunk_data: bytes) -> bytes | None:
    """Returns the XMP packet bytes from an iTXt chunk payload if its keyword is XML:com.adobe.xmp."""
    kw_end = chunk_data.find(b"\x00")
    if kw_end < 0 or chunk_data[:kw_end] != PNG_XMP_KEYWORD or len(chunk_data) < kw_end + 3:
        return None
    flag = chunk_data[kw_end + 1]
    rest = chunk_data[kw_end + 3 :]
    lang_end = rest.find(b"\x00")
    if lang_end < 0:
        return None
    trans_end = rest.find(b"\x00", lang_end + 1)
    if trans_end < 0:
        return None
    text = rest[trans_end + 1 :]
    if flag:
        import zlib

        try:
            text = zlib.decompress(text)
        except zlib.error:
            return None
    return text


def extract_png_xmp_packet(file_path: Path | str) -> bytes | None:
    """Walks PNG chunks (seeking past pixel data) and returns the embedded XMP iTXt packet, if any."""
    import struct

    try:
        with Path(file_path).open("rb") as f:
            if f.read(8) != PNG_SIGNATURE:
                return None
            while True:
                hdr = f.read(8)
                if len(hdr) < 8:
                    return None
                length, ctype = struct.unpack(">I4s", hdr)
                if ctype == b"iTXt" and length < 16 * 1024 * 1024:
                    pkt = parse_png_itxt_xmp(f.read(length))
                    if pkt:
                        return pkt
                    f.seek(4, 1)
                else:
                    f.seek(length + 4, 1)
                if ctype == b"IEND":
                    return None
    except Exception:
        return None


def extract_webp_xmp_packet(file_path: Path | str) -> bytes | None:
    """Walks RIFF/WEBP chunks and returns the payload of the `XMP ` chunk, if any."""
    import struct

    try:
        with Path(file_path).open("rb") as f:
            hdr = f.read(12)
            if len(hdr) < 12 or hdr[:4] != b"RIFF" or hdr[8:12] != b"WEBP":
                return None
            end = 8 + struct.unpack("<I", hdr[4:8])[0]
            pos = 12
            while pos + 8 <= end:
                f.seek(pos)
                ch = f.read(8)
                if len(ch) < 8:
                    return None
                size = struct.unpack("<I", ch[4:8])[0]
                if ch[:4] == b"XMP " and size < 16 * 1024 * 1024:
                    return f.read(size)
                pos += 8 + size + (size & 1)
    except Exception:
        return None
    return None


def find_existing_xmp_sidecar(file_path: str | Path) -> Path | None:
    """
    Locates an existing `.xmp` sidecar beside `file_path`, supporting both:
    - Commercial / Adobe Lightroom convention: `<stem>.xmp` (e.g. `DSCF1234.xmp`)
    - Appended-extension convention (darktable / digiKam): `<filename>.xmp` (e.g. `DSCF1234.RAF.xmp`)

    Deterministic rule when both exist: prefer `<stem>.xmp` unless `<filename>.xmp`
    has a strictly newer filesystem mtime.
    """
    p = Path(file_path)
    stem_sidecar = p.with_suffix(".xmp")
    ext_sidecar = p.with_name(p.name + ".xmp")
    stem_exists = stem_sidecar != p and stem_sidecar.is_file()
    ext_exists = ext_sidecar != p and ext_sidecar.is_file()
    if stem_exists and ext_exists:
        try:
            if ext_sidecar.stat().st_mtime > stem_sidecar.stat().st_mtime:
                return ext_sidecar
        except OSError:
            pass
        return stem_sidecar
    if stem_exists:
        return stem_sidecar
    if ext_exists:
        return ext_sidecar
    return None


def resolve_xmp_sidecar_write_path(file_path: str | Path) -> Path:
    """
    Returns the target `.xmp` sidecar path for opt-in Camera RAW metadata writes.
    If an existing sidecar (`<stem>.xmp` or `<filename>.xmp`) is already on disk,
    returns that exact path to update in place without spawning a second sidecar.
    Otherwise defaults brand-new sidecars to `<stem>.xmp` for widest cross-app compatibility.
    """
    existing = find_existing_xmp_sidecar(file_path)
    if existing is not None:
        return existing
    return Path(file_path).with_suffix(".xmp")


def read_xmp_from_file(
    file_path: Path | str,
    image_width: int | None = None,
    image_height: int | None = None,
    raw_width: int | None = None,
    raw_height: int | None = None,
    orientation: int | None = None,
) -> dict[str, Any]:
    """Reads XMP metadata from a JPEG, RAW sidecar, or header slice without loading full pixel data."""
    from PIL import Image

    p = Path(file_path)
    # Check sidecars (<stem>.xmp and <filename>.xmp) using deterministic preference order
    primary_sc = find_existing_xmp_sidecar(p)
    sidecar_candidates: list[Path] = []
    if primary_sc is not None:
        sidecar_candidates.append(primary_sc)
        other_sc = p.with_name(p.name + ".xmp") if primary_sc == p.with_suffix(".xmp") else p.with_suffix(".xmp")
        if other_sc != p and other_sc.is_file():
            sidecar_candidates.append(other_sc)
    for sc in sidecar_candidates:
        try:
            data = sc.read_bytes()
            if b"<x:xmpmeta" in data or b"<rdf:RDF" in data:
                res = parse_xmp_packet_bytes(
                    data,
                    image_width=image_width,
                    image_height=image_height,
                    raw_width=raw_width,
                    raw_height=raw_height,
                    orientation=orientation,
                )
                if (
                    res.get("people")
                    or res.get("hierarchical_tags")
                    or res.get("rating") is not None
                    or res.get("caption")
                    or res.get("author")
                    or res.get("location_name")
                    or res.get("lat") is not None
                    or res.get("date_taken") is not None
                ):
                    return res
        except Exception:
            pass

    # Lossless in-file containers: PNG iTXt / WebP "XMP " chunk
    _sfx = p.suffix.lower()
    if _sfx in (".png", ".webp"):
        _pkt = extract_png_xmp_packet(p) if _sfx == ".png" else extract_webp_xmp_packet(p)
        if _pkt and b"<x:xmpmeta" in _pkt:
            try:
                return parse_xmp_packet_bytes(
                    _pkt,
                    image_width=image_width,
                    image_height=image_height,
                    raw_width=raw_width,
                    raw_height=raw_height,
                    orientation=orientation,
                )
            except Exception:
                pass

    try:
        with p.open("rb") as f:
            head = f.read(262144)  # First 256 KB covers APP1 XMP segments
        if b"<x:xmpmeta" in head:
            return parse_xmp_packet_bytes(
                head,
                image_width=image_width,
                image_height=image_height,
                raw_width=raw_width,
                raw_height=raw_height,
                orientation=orientation,
            )
    except Exception:
        pass

    # Fallback via Pillow metadata (covers HEIC/AVIF/JXL/TIFF container-embedded XMP)
    try:
        from PIL import Image

        with Image.open(p) as img:
            xmp_raw = img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")
            if xmp_raw:
                xmp_bytes = xmp_raw if isinstance(xmp_raw, bytes) else str(xmp_raw).encode("utf-8", "ignore")
                if b"<x:xmpmeta" in xmp_bytes:
                    return parse_xmp_packet_bytes(
                        xmp_bytes,
                        image_width=image_width,
                        image_height=image_height,
                        raw_width=raw_width,
                        raw_height=raw_height,
                        orientation=orientation,
                    )
    except Exception:
        pass
    return {
        "rating": None,
        "orientation": None,
        "date_taken": None,
        "caption": None,
        "author": None,
        "location_name": None,
        "lat": None,
        "lon": None,
        "hierarchical_tags": [],
        "people": [],
    }




__all__ = [
    "extract_png_xmp_packet",
    "extract_webp_xmp_packet",
    "read_xmp_from_file",
    "_XMP_NS",
    "_ms_percent_to_stars",
    "_parse_iso_or_exif_datetime",
    "parse_xmp_packet_bytes",
    "transform_box_raw_to_display",
]
