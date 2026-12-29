"""Fast, pure-Python Ultra HDR (gain-map JPEG) header detector.

Inspects bounded JPEG marker segments up to SOS (0xFF 0xDA) without decoding
image pixels, importing Qt, or importing OpenCV. Guards against hydrating
cloud-only placeholders (e.g., OneDrive Files On-Demand) via is_cloud_only_stat().
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from src.utils.paths import is_cloud_only_stat

JPEG_DOT_EXTS: Final[frozenset[str]] = frozenset({".jpg", ".jpeg", ".jfif"})
MAX_HEADER_READ_BYTES: Final[int] = 256 * 1024  # 256 KB bounded read

_SOI_MARKER: Final[bytes] = b"\xff\xd8"
_MARKER_SOS: Final[int] = 0xDA
_MARKER_EOI: Final[int] = 0xD9
_MARKER_APP1: Final[int] = 0xE1
_MARKER_APP2: Final[int] = 0xE2

_ISO_21496_HEADER: Final[bytes] = b"urn:iso:std:iso:ts:21496:-1"
_MPF_SIGNATURE: Final[bytes] = b"MPF\x00"

# XMP signatures inside APP1 segments (checked case-sensitively on bytes).
_DIRECT_XMP_HDR_SIGNATURES: Final[tuple[bytes, ...]] = (
    b"hdrgm:Version",
    b"http://ns.adobe.com/hdr-gain-map/1.0/",
)
_APPLE_OR_GAINMAP_XMP_MARKERS: Final[tuple[bytes, ...]] = (
    b"apple.com/pixeldata/hdrgainmap",
    b"HDRGainMapHeadroom",
    b"GainMap",
)


def _iter_jpeg_app_segments(data: bytes) -> list[tuple[int, bytes]]:
    """Parse JPEG APP1/APP2 marker payloads up to SOS/EOI or buffer end."""
    n = len(data)
    if n < 4 or data[:2] != _SOI_MARKER:
        return []

    segments: list[tuple[int, bytes]] = []
    pos = 2
    while pos + 1 < n:
        if data[pos] != 0xFF:
            break
        # Skip fill bytes (0xFF padding before marker code).
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break

        marker = data[pos]
        pos += 1

        if marker in (_MARKER_SOS, _MARKER_EOI):
            break
        # Standalone markers without a length field (RST0..RST7, TEM, SOI).
        if marker == 0x00 or marker == 0x01 or 0xD0 <= marker <= 0xD8:
            continue

        if pos + 2 > n:
            break
        seg_len = int.from_bytes(data[pos : pos + 2], "big")
        if seg_len < 2:
            break
        payload_start = pos + 2
        payload_end = pos + seg_len
        if payload_end > n:
            # Truncated segment within bounded read: still inspect available payload.
            payload = data[payload_start:n]
            if marker in (_MARKER_APP1, _MARKER_APP2) and payload:
                segments.append((marker, payload))
            break

        if marker in (_MARKER_APP1, _MARKER_APP2):
            segments.append((marker, data[payload_start:payload_end]))
        pos = payload_end

    return segments


def _is_xmp_payload(payload: bytes) -> bool:
    return (
        payload.startswith(b"http://ns.adobe.com/xap/1.0/\x00")
        or payload.startswith(b"http://ns.adobe.com/xmp/extension/\x00")
    )


def detect_ultra_hdr_jpeg_bytes(header_bytes: bytes) -> bool:
    """Return True if bounded JPEG header bytes declare an Ultra HDR gain map.

    Matches:
    1. APP1 XMP containing ``hdrgm:Version``,
       ``http://ns.adobe.com/hdr-gain-map/1.0/``, or ``GContainer:Item`` /
       ``Item:Semantic`` paired with ``GainMap``.
    2. APP2 containing the ISO 21496-1 header (``urn:iso:std:iso:ts:21496:-1``).
    3. APP2 ``MPF\\x00`` paired with an Apple/HDR gain-map XMP marker.
    """
    if not header_bytes or len(header_bytes) < 4:
        return False

    has_mpf = False
    has_gainmap_xmp_for_mpf = False

    for marker, payload in _iter_jpeg_app_segments(header_bytes):
        if marker == _MARKER_APP1:
            if not _is_xmp_payload(payload):
                continue
            for sig in _DIRECT_XMP_HDR_SIGNATURES:
                if sig in payload:
                    return True
            if (b"GContainer:Item" in payload or b"Item:Semantic" in payload) and b"GainMap" in payload:
                return True
            for m_sig in _APPLE_OR_GAINMAP_XMP_MARKERS:
                if m_sig in payload:
                    has_gainmap_xmp_for_mpf = True
                    break
        elif marker == _MARKER_APP2:
            if _ISO_21496_HEADER in payload:
                return True
            if payload.startswith(_MPF_SIGNATURE):
                has_mpf = True

    return has_mpf and has_gainmap_xmp_for_mpf


def strip_hdr_gain_map_xmp_bytes(xmp_bytes: bytes) -> bytes:
    """Remove Ultra HDR gain-map XMP markers from an XMP packet when saving a flattened SDR file."""
    if not xmp_bytes:
        return xmp_bytes
    import re

    out = re.sub(rb'\s+hdrgm:Version\s*=\s*"[^"]*"', b"", xmp_bytes)
    out = re.sub(rb"\s+hdrgm:Version\s*=\s*'[^']*'", b"", out)
    out = re.sub(rb'<hdrgm:Version>.*?</hdrgm:Version>', b"", out, flags=re.DOTALL)
    out = re.sub(rb'\s+xmlns:hdrgm\s*=\s*"[^"]*"', b"", out)
    out = re.sub(rb"\s+xmlns:hdrgm\s*=\s*'[^']*'", b"", out)
    out = out.replace(b"http://ns.adobe.com/hdr-gain-map/1.0/", b"")
    out = out.replace(b"apple.com/pixeldata/hdrgainmap", b"")
    out = re.sub(rb'\s+HDRGainMapHeadroom\s*=\s*"[^"]*"', b"", out)
    out = re.sub(rb"\s+HDRGainMapHeadroom\s*=\s*'[^']*'", b"", out)
    return out


def is_ultra_hdr_jpeg(file_path: Path | str) -> bool:
    """Return True if `file_path` is a local Ultra HDR gain-map JPEG.

    Immediately returns False for non-JPEG extensions, missing files, or
    cloud-only placeholder files (never opens online-only placeholders).
    """
    p = Path(file_path)
    if p.suffix.lower() not in JPEG_DOT_EXTS:
        return False

    try:
        st = os.stat(p, follow_symlinks=False)
    except OSError:
        return False

    if is_cloud_only_stat(st):
        return False

    try:
        with open(p, "rb") as fh:
            header_bytes = fh.read(MAX_HEADER_READ_BYTES)
    except OSError:
        return False

    return detect_ultra_hdr_jpeg_bytes(header_bytes)
