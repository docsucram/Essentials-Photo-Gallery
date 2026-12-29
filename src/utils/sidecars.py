"""
Shared RAW-developer companion sidecar helpers (`src/utils/sidecars.py`).

Pure-Python (Qt-free, cv2-free) single source of truth for locating and mapping
external companion sidecars alongside media files during Move, Copy, Rename,
and Recycle Bin deletion:
- `.xmp` (Adobe Lightroom / Camera Raw / darktable / digiKam): `<file>.xmp` and `<stem>.xmp`
- `.dop` (DxO PhotoLab): `<file>.dop`
- `.pp3` (RawTherapee): `<file>.pp3`
- `.arp` (ART): `<file>.arp`
- `.gcd` (greycard): `<file>.gcd` and `<stem>.gcd`
"""

from __future__ import annotations

import os
from pathlib import Path

EXT_ONLY_SIDECAR_EXTS: tuple[str, ...] = (".dop", ".pp3", ".arp")
EXT_AND_STEM_SIDECAR_EXTS: tuple[str, ...] = (".xmp", ".gcd")
ALL_SIDECAR_EXTS: tuple[str, ...] = (".xmp", ".dop", ".pp3", ".arp", ".gcd")


def find_sidecar_companions(file_path: Path | str) -> list[tuple[Path, str]]:
    """
    Returns existing companion sidecar files for ``file_path`` as ``(path, kind)`` pairs.

    ``kind`` encodes how to map the sidecar onto a new destination media path:
    - ``"ext:<.ext>"`` for ``<filename><.ext>`` (e.g. ``DSC_0001.NEF.dop``)
    - ``"stem:<.ext>"`` for ``<stem><.ext>`` (e.g. ``DSC_0001.xmp``, ``DSC_0001.gcd``)
    """
    p = Path(file_path)
    companions: list[tuple[Path, str]] = []
    seen: set[str] = {os.path.normcase(str(p))}

    for sc_ext in ALL_SIDECAR_EXTS:
        ext_cand = p.with_name(p.name + sc_ext)
        ext_key = os.path.normcase(str(ext_cand))
        if ext_key not in seen and ext_cand.is_file():
            seen.add(ext_key)
            companions.append((ext_cand, f"ext:{sc_ext}"))

        if sc_ext in EXT_AND_STEM_SIDECAR_EXTS:
            stem_cand = p.with_suffix(sc_ext)
            stem_key = os.path.normcase(str(stem_cand))
            if stem_key not in seen and stem_cand.is_file():
                seen.add(stem_key)
                companions.append((stem_cand, f"stem:{sc_ext}"))

    return companions


def sidecar_target_path(dst_media_path: Path | str, kind: str) -> Path:
    """
    Computes the destination path for a companion sidecar matching ``kind``
    alongside ``dst_media_path``. Also accepts legacy ``"ext_xmp"`` and ``"stem_xmp"``.
    """
    dst = Path(dst_media_path)
    if kind == "ext_xmp":
        return dst.with_name(dst.name + ".xmp")
    if kind == "stem_xmp":
        return dst.with_suffix(".xmp")
    if kind.startswith("ext:"):
        return dst.with_name(dst.name + kind[4:])
    if kind.startswith("stem:"):
        return dst.with_suffix(kind[5:])
    raise ValueError(f"Unknown sidecar companion kind: {kind!r}")
