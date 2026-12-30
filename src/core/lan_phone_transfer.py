"""
Zero-cable local Wi-Fi phone transfer server and ISO/IEC 18004 QR encoder
for Essentials Photo Gallery.

Strictly Qt-free, cv2-free, and stdlib-only so cold-boot and architecture
boundary guards stay clean. Provides:
- `encode_qr_matrix(text)`: Byte-mode QR code matrix (Versions 1-10, EC Level M)
- `detect_local_lan_ips()`: Non-loopback, non-APIPA IPv4 discovery
- `LanPhoneTransferServer`: Ephemeral token-gated streaming HTTP upload server
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from src.core.import_engine import SUPPORTED_MEDIA_EXTS

logger = logging.getLogger(__name__)

_MAX_UPLOAD_BYTES: int = 4 * 1024 * 1024 * 1024  # 4 GiB
_STREAM_CHUNK_BYTES: int = 64 * 1024  # 64 KiB
_CTRL_AND_BAD_CHARS_RE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')

# ---------------------------------------------------------------------------
# Pure-Python ISO/IEC 18004 QR Code Encoder (Byte Mode, EC Level M, V1-V10)
# ---------------------------------------------------------------------------

# (version): (ec_codewords_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw, alignment_centers)
_QR_V1_V10_M: dict[int, tuple[int, int, int, int, int, tuple[int, ...]]] = {
    1: (10, 1, 16, 0, 0, ()),
    2: (16, 1, 28, 0, 0, (6, 18)),
    3: (26, 1, 44, 0, 0, (6, 22)),
    4: (18, 2, 32, 0, 0, (6, 26)),
    5: (24, 2, 43, 0, 0, (6, 30)),
    6: (16, 4, 27, 0, 0, (6, 34)),
    7: (18, 4, 31, 0, 0, (6, 22, 38)),
    8: (22, 2, 38, 2, 39, (6, 24, 42)),
    9: (22, 3, 36, 2, 37, (6, 26, 46)),
    10: (26, 4, 43, 1, 44, (6, 28, 50)),
}

# GF(256) with primitive polynomial 0x11D (x^8 + x^4 + x^3 + x^2 + 1)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf256() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf256()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        poly = nxt
    return poly


def _rs_compute_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    rem = [0] * ec_len
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        if factor != 0:
            for i in range(ec_len):
                rem[i] ^= _gf_mul(gen[i + 1], factor)
    return rem


def _append_bits(bits: list[int], value: int, length: int) -> None:
    for shift in range(length - 1, -1, -1):
        bits.append((value >> shift) & 1)


def _choose_qr_version(byte_len: int) -> int:
    for ver in range(1, 11):
        _ec, g1_b, g1_d, g2_b, g2_d, _al = _QR_V1_V10_M[ver]
        total_data_bits = (g1_b * g1_d + g2_b * g2_d) * 8
        count_bits = 8 if ver <= 9 else 16
        if 4 + count_bits + byte_len * 8 <= total_data_bits:
            return ver
    raise ValueError(f"Payload too large for QR Versions 1-10 (EC M): {byte_len} bytes")


def _encode_codewords(payload: bytes, version: int) -> list[int]:
    ec_len, g1_b, g1_d, g2_b, g2_d, _al = _QR_V1_V10_M[version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    total_data_bits = total_data_cw * 8
    count_bits = 8 if version <= 9 else 16

    bits: list[int] = []
    # Byte mode indicator = 0100
    _append_bits(bits, 0b0100, 4)
    _append_bits(bits, len(payload), count_bits)
    for b in payload:
        _append_bits(bits, b, 8)

    # Terminator (up to 4 zero bits)
    term_len = min(4, total_data_bits - len(bits))
    bits.extend([0] * term_len)

    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for bit in bits[i : i + 8]:
            val = (val << 1) | bit
        data_cw.append(val)

    # Pad alternating 0xEC, 0x11 codewords
    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pad_idx & 1])
        pad_idx += 1

    # Split into blocks and compute Reed-Solomon EC codewords
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for _ in range(g1_b):
        blk = data_cw[offset : offset + g1_d]
        offset += g1_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_compute_remainder(blk, ec_len))
    for _ in range(g2_b):
        blk = data_cw[offset : offset + g2_d]
        offset += g2_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_compute_remainder(blk, ec_len))

    # Interleave data codewords, then EC codewords
    out: list[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for blk in ec_blocks:
            out.append(blk[i])
    return out


def _bch_format_bits(ec_bits: int, mask_id: int) -> int:
    data = (ec_bits << 3) | mask_id
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    return ((data << 10) | rem) ^ 0x5412


def _bch_version_bits(version: int) -> int:
    rem = version << 12
    for i in range(5, -1, -1):
        if rem & (1 << (i + 12)):
            rem ^= 0x1F25 << i
    return (version << 12) | rem


def _build_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool) -> None:
        modules[r][c] = val
        is_func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    in_box = 0 <= dr <= 6 and 0 <= dc <= 6
                    dark = in_box and (in_outer or in_center)
                    set_func(r, c, dark)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = (i % 2) == 0
        if not is_func[6][i]:
            set_func(6, i, val)
        if not is_func[i][6]:
            set_func(i, 6, val)

    # Alignment patterns
    centers = _QR_V1_V10_M[version][5]
    for r0 in centers:
        for c0 in centers:
            if (r0 < 9 and c0 < 9) or (r0 < 9 and c0 >= size - 8) or (r0 >= size - 8 and c0 < 9):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dist = max(abs(dr), abs(dc))
                    set_func(r0 + dr, c0 + dc, dist != 1)

    # Reserve format info strips & always-dark module
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
        is_func[size - 1 - i][8] = True
    set_func(size - 8, 8, True)

    # Version info for V7+
    if version >= 7:
        vbits = _bch_version_bits(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a = i // 3
            b = i % 3
            set_func(size - 11 + b, a, bit)
            set_func(a, size - 11 + b, bit)

    return modules, is_func


def _draw_format_info(modules: list[list[bool]], mask_id: int) -> None:
    size = len(modules)
    # EC Level M indicator bits = 00
    fmt = _bch_format_bits(0b00, mask_id)

    # Copy 1 around top-left finder (bit 14 MSB at (8,0), bit 0 LSB at (0,8))
    tl_coords: list[tuple[int, int]] = (
        [(8, c) for c in range(6)]
        + [(8, 7), (8, 8), (7, 8)]
        + [(r, 8) for r in range(5, -1, -1)]
    )
    for idx, (r, c) in enumerate(tl_coords):
        modules[r][c] = bool((fmt >> (14 - idx)) & 1)

    # Copy 2 around bottom-left vertical (bits 14..8) and top-right horizontal (bits 7..0)
    for idx in range(7):
        modules[size - 1 - idx][8] = bool((fmt >> (14 - idx)) & 1)
    for idx in range(8):
        modules[8][size - 8 + idx] = bool((fmt >> (7 - idx)) & 1)


def _place_data_bits(
    modules: list[list[bool]], is_func: list[list[bool]], codewords: list[int]
) -> None:
    size = len(modules)
    total_bits = len(codewords) * 8
    bit_idx = 0
    upward = True

    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    if bit_idx < total_bits:
                        cw = codewords[bit_idx >> 3]
                        modules[r][c] = bool((cw >> (7 - (bit_idx & 7))) & 1)
                        bit_idx += 1
                    else:
                        modules[r][c] = False
        upward = not upward
        col -= 2


def _mask_condition(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0

    def run_penalty(line: list[bool]) -> int:
        pen = 0
        run = 1
        for i in range(1, size):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    pen += 3 + (run - 5)
                run = 1
        if run >= 5:
            pen += 3 + (run - 5)
        return pen

    finder_a = (True, False, True, True, True, False, True, False, False, False, False)
    finder_b = (False, False, False, False, True, False, True, True, True, False, True)

    def finder_penalty(line: list[bool]) -> int:
        pen = 0
        t = tuple(line)
        for i in range(size - 10):
            seg = t[i : i + 11]
            if seg == finder_a or seg == finder_b:
                pen += 40
        return pen

    # Rule 1 & Rule 3 (rows)
    for r in range(size):
        row = modules[r]
        score += run_penalty(row)
        score += finder_penalty(row)

    # Rule 1 & Rule 3 (cols)
    for c in range(size):
        col_vals = [modules[r][c] for r in range(size)]
        score += run_penalty(col_vals)
        score += finder_penalty(col_vals)

    # Rule 2 (2x2 blocks)
    for r in range(size - 1):
        row0 = modules[r]
        row1 = modules[r + 1]
        for c in range(size - 1):
            v = row0[c]
            if v == row0[c + 1] == row1[c] == row1[c + 1]:
                score += 3

    # Rule 4 (dark ratio balance)
    dark = sum(1 for row in modules for cell in row if cell)
    total = size * size
    pct = (dark * 100) / total
    k = int(abs(pct - 50.0) // 5)
    score += k * 10
    return score


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """
    Encodes `text` as a UTF-8 Byte-mode QR code matrix (Versions 1-10, EC Level M).
    Returns a square `list[list[bool]]` where `True` denotes a dark module.
    """
    payload = text.encode("utf-8")
    version = _choose_qr_version(len(payload))
    codewords = _encode_codewords(payload, version)
    base, is_func = _build_base_matrix(version)
    _place_data_bits(base, is_func, codewords)

    size = len(base)
    best_score: int | None = None
    best_matrix: list[list[bool]] = base

    for mask_id in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        _draw_format_info(cand, mask_id)
        sc = _penalty_score(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_matrix = cand

    return best_matrix


# ---------------------------------------------------------------------------
# Local LAN IP Discovery
# ---------------------------------------------------------------------------

def _is_usable_lan_ipv4(ip_str: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return False
    return True


def _is_rfc1918(ip_str: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip_str)
        return addr.is_private and not addr.is_loopback and not addr.is_link_local
    except ValueError:
        return False


def detect_local_lan_ips() -> list[str]:
    """
    Returns deduplicated non-loopback, non-APIPA (`169.254.*`) IPv4 addresses sorted
    with the primary default-route private LAN IP first. Falls back to `["127.0.0.1"]`.
    """
    primary: str | None = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.25)
            # Non-transmitting UDP route probe (TEST-NET-1, RFC 5737)
            sock.connect(("192.0.2.1", 80))
            cand = sock.getsockname()[0]
            if _is_usable_lan_ipv4(cand):
                primary = cand
    except OSError:
        pass

    discovered: list[str] = []
    if primary:
        discovered.append(primary)

    try:
        _name, _aliases, addrs = socket.gethostbyname_ex(socket.gethostname())
        for ip in addrs:
            if _is_usable_lan_ipv4(ip) and ip not in discovered:
                discovered.append(ip)
    except OSError:
        pass

    if not discovered:
        return ["127.0.0.1"]

    # Keep primary default-route RFC1918 IP first, then other RFC1918, then remaining usable IPv4s
    discovered.sort(
        key=lambda ip: (
            0 if (ip == primary and _is_rfc1918(ip)) else (1 if _is_rfc1918(ip) else (2 if ip == primary else 3)),
            0 if ip.startswith("192.168.") else (1 if ip.startswith("10.") else 2),
            ip,
        )
    )
    return discovered


# ---------------------------------------------------------------------------
# Mobile Upload Web UI (inline, zero external CDN dependencies)
# ---------------------------------------------------------------------------

def _build_mobile_upload_html(token: str) -> bytes:
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Send Photos to Essentials Photo Gallery</title>
<style>
:root {{
  color-scheme: light dark;
  --bg: #f4f6fb; --card: #ffffff; --text: #111827; --muted: #4b5563;
  --border: #d1d5db; --accent: #0078d4; --accent-h: #0066b4; --ok: #15803d; --err: #b91c1c;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #111827; --card: #1f2937; --text: #f3f4f6; --muted: #9ca3af;
    --border: #374151; --accent: #3b82f6; --accent-h: #2563eb; --ok: #4ade80; --err: #f87171;
  }}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 20px 16px 40px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg); color: var(--text);
}}
.wrap {{ max-width: 520px; margin: 0 auto; }}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 20px; box-shadow: 0 2px 10px rgba(0,0,0,.06);
}}
h1 {{ margin: 0 0 6px; font-size: 1.25rem; line-height: 1.3; }}
.sub {{ margin: 0 0 18px; color: var(--muted); font-size: 0.92rem; line-height: 1.4; }}
.pick-btn {{
  display: block; width: 100%; text-align: center; background: var(--accent); color: #fff;
  font-size: 1.05rem; font-weight: 600; padding: 15px 18px; border-radius: 12px; cursor: pointer;
  user-select: none; -webkit-tap-highlight-color: transparent;
}}
.pick-btn:active {{ background: var(--accent-h); }}
input[type=file] {{ display: none; }}
.summary {{
  margin-top: 16px; display: none; font-size: 0.92rem; font-weight: 600;
}}
.bar-bg {{
  height: 8px; border-radius: 99px; background: var(--border); overflow: hidden; margin-top: 8px;
}}
.bar-fill {{
  height: 100%; width: 0%; background: var(--accent); transition: width .12s linear;
}}
.queue {{ list-style: none; padding: 0; margin: 14px 0 0; display: grid; gap: 10px; }}
.item {{
  border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; font-size: 0.88rem;
}}
.row {{ display: flex; justify-content: space-between; gap: 10px; align-items: center; }}
.name {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }}
.state {{ flex-shrink: 0; font-size: 0.82rem; color: var(--muted); }}
.state.ok {{ color: var(--ok); font-weight: 600; }}
.state.err {{ color: var(--err); font-weight: 600; }}
.retry {{
  margin-top: 6px; padding: 6px 12px; border-radius: 8px; border: 1px solid var(--border);
  background: transparent; color: var(--text); font-size: 0.82rem; font-weight: 600; cursor: pointer;
}}
.note {{ margin-top: 16px; font-size: 0.82rem; color: var(--muted); text-align: center; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>Send to Essentials Photo Gallery</h1>
    <p class="sub">Photos and videos stay on your local Wi-Fi and stream straight to your PC for duplicate-checked import.</p>
    <label class="pick-btn" for="picker">Choose Photos &amp; Videos</label>
    <input id="picker" type="file" accept="image/*,video/*" multiple>
    <div id="summary" class="summary">
      <div class="row"><span id="summary-text">0 of 0 sent</span><span id="summary-pct">0%</span></div>
      <div class="bar-bg"><div id="overall-fill" class="bar-fill"></div></div>
    </div>
    <ul id="queue" class="queue"></ul>
  </div>
  <p class="note">Keep this page open until uploads finish.</p>
</div>
<script>
(() => {{
  const uploadUrl = "/t/{token}/upload";
  const picker = document.getElementById("picker");
  const queueEl = document.getElementById("queue");
  const summaryEl = document.getElementById("summary");
  const summaryText = document.getElementById("summary-text");
  const summaryPct = document.getElementById("summary-pct");
  const overallFill = document.getElementById("overall-fill");

  const entries = [];
  let uploading = false;

  function fmtSize(n) {{
    if (n >= 1073741824) return (n / 1073741824).toFixed(1) + " GB";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    return Math.max(1, Math.round(n / 1024)) + " KB";
  }}

  function updateOverall() {{
    if (!entries.length) {{ summaryEl.style.display = "none"; return; }}
    summaryEl.style.display = "block";
    let total = 0, loaded = 0, done = 0, failed = 0;
    for (const e of entries) {{
      total += e.file.size || 1;
      loaded += e.loaded;
      if (e.status === "ok") done++;
      if (e.status === "err") failed++;
    }}
    const pct = total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 100;
    overallFill.style.width = pct + "%";
    summaryPct.textContent = pct + "%";
    let label = done + " of " + entries.length + " sent";
    if (failed > 0) label += " (" + failed + " failed)";
    summaryText.textContent = label;
  }}

  function makeEntryRow(entry) {{
    const li = document.createElement("li");
    li.className = "item";
    const row = document.createElement("div");
    row.className = "row";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = entry.file.name + " (" + fmtSize(entry.file.size) + ")";
    const state = document.createElement("span");
    state.className = "state";
    state.textContent = "Queued";
    row.append(name, state);
    const barBg = document.createElement("div");
    barBg.className = "bar-bg";
    const barFill = document.createElement("div");
    barFill.className = "bar-fill";
    barBg.appendChild(barFill);
    const retry = document.createElement("button");
    retry.className = "retry";
    retry.textContent = "Retry";
    retry.style.display = "none";
    retry.addEventListener("click", () => {{
      entry.status = "queued";
      entry.loaded = 0;
      retry.style.display = "none";
      state.className = "state";
      state.textContent = "Queued";
      barFill.style.width = "0%";
      updateOverall();
      pumpQueue();
    }});
    li.append(row, barBg, retry);
    entry.stateEl = state;
    entry.barFill = barFill;
    entry.retryBtn = retry;
    return li;
  }}

  function sendOne(entry) {{
    return new Promise((resolve) => {{
      const xhr = new XMLHttpRequest();
      entry.status = "sending";
      entry.stateEl.className = "state";
      entry.stateEl.textContent = "Sending…";
      xhr.open("POST", uploadUrl, true);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.setRequestHeader("X-Filename", encodeURIComponent(entry.file.name || "upload.jpg"));
      if (entry.file.lastModified) {{
        xhr.setRequestHeader("X-Last-Modified", String(entry.file.lastModified));
      }}
      xhr.upload.onprogress = (ev) => {{
        if (ev.lengthComputable) {{
          entry.loaded = ev.loaded;
          const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
          entry.barFill.style.width = pct + "%";
          entry.stateEl.textContent = pct + "%";
          updateOverall();
        }}
      }};
      xhr.onload = () => {{
        if (xhr.status >= 200 && xhr.status < 300) {{
          entry.status = "ok";
          entry.loaded = entry.file.size || 1;
          entry.barFill.style.width = "100%";
          entry.stateEl.className = "state ok";
          entry.stateEl.textContent = "Sent";
        }} else {{
          entry.status = "err";
          entry.loaded = 0;
          entry.stateEl.className = "state err";
          entry.stateEl.textContent = "Error (" + xhr.status + ")";
          entry.retryBtn.style.display = "inline-block";
        }}
        updateOverall();
        resolve();
      }};
      xhr.onerror = () => {{
        entry.status = "err";
        entry.loaded = 0;
        entry.stateEl.className = "state err";
        entry.stateEl.textContent = "Failed";
        entry.retryBtn.style.display = "inline-block";
        updateOverall();
        resolve();
      }};
      xhr.send(entry.file);
    }});
  }}

  async function pumpQueue() {{
    if (uploading) return;
    uploading = true;
    try {{
      for (const e of entries) {{
        if (e.status === "queued") {{
          await sendOne(e);
        }}
      }}
    }} finally {{
      uploading = false;
    }}
  }}

  picker.addEventListener("change", () => {{
    const files = Array.from(picker.files || []);
    for (const file of files) {{
      const entry = {{ file, status: "queued", loaded: 0 }};
      entries.push(entry);
      queueEl.appendChild(makeEntryRow(entry));
    }}
    picker.value = "";
    updateOverall();
    pumpQueue();
  }});
}})();
</script>
</body>
</html>"""
    return page.encode("utf-8")


# ---------------------------------------------------------------------------
# Filename sanitization & collision-safe target allocation
# ---------------------------------------------------------------------------

def _sanitize_upload_filename(raw_header: str) -> str:
    decoded = unquote(str(raw_header or ""))
    # Strip any Windows or POSIX directory components strictly
    leaf = decoded.replace("\\", "/").split("/")[-1]
    leaf = Path(leaf).name
    cleaned = _CTRL_AND_BAD_CHARS_RE.sub("_", leaf).strip(" .")
    if not cleaned:
        cleaned = "upload"
    return cleaned


def _reserve_unique_path(staging_dir: Path, filename: str) -> Path:
    p = Path(filename)
    stem = p.stem or "upload"
    suffix = p.suffix
    candidate = staging_dir / f"{stem}{suffix}"
    idx = 2
    while candidate.exists():
        candidate = staging_dir / f"{stem}_{idx}{suffix}"
        idx += 1
    return candidate


# ---------------------------------------------------------------------------
# Streaming Local HTTP Server
# ---------------------------------------------------------------------------

class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LanPhoneTransferServer:
    """
    Ephemeral token-gated HTTP server accepting raw binary media uploads from
    a phone browser over local Wi-Fi without buffering full files in RAM.
    """

    def __init__(
        self,
        on_file_received: Callable[[Path], None] | None = None,
        *,
        staging_dir: Path | None = None,
    ) -> None:
        self._on_file_received = on_file_received
        self._token = secrets.token_urlsafe(12)
        self._owns_staging = staging_dir is None
        self._staging_dir = (
            Path(staging_dir)
            if staging_dir is not None
            else Path(tempfile.mkdtemp(prefix="epg_wifi_import_"))
        )
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        self._upload_html = _build_mobile_upload_html(self._token)
        self._save_lock = threading.Lock()
        self._httpd: _QuietThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int = 0

    @property
    def staging_dir(self) -> Path:
        return self._staging_dir

    @property
    def port(self) -> int:
        return self._port

    @property
    def token(self) -> str:
        return self._token

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def url_for_ip(self, ip: str) -> str:
        return f"http://{ip}:{self._port}/t/{self._token}"

    def start(self) -> None:
        if self.is_running:
            return
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                logger.debug("LAN transfer HTTP: " + format, *args)

            def _send_json(self, status: int, payload: dict[str, object]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def _check_route(self, req_path: str) -> str | None:
                base = f"/t/{owner._token}"
                if req_path == base:
                    return "index"
                if req_path == f"{base}/ping":
                    return "ping"
                if req_path == f"{base}/upload":
                    return "upload"
                if req_path.startswith("/t/"):
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Invalid session token"})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
                return None

            def do_GET(self) -> None:  # noqa: N802
                req_path = urlsplit(self.path).path
                route = self._check_route(req_path)
                if route is None:
                    return
                if route == "ping":
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return
                if route == "index":
                    body = owner._upload_html
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "Method not allowed"})

            def do_POST(self) -> None:  # noqa: N802
                req_path = urlsplit(self.path).path
                route = self._check_route(req_path)
                if route is None:
                    return
                if route != "upload":
                    self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "Method not allowed"})
                    return

                raw_cl = self.headers.get("Content-Length")
                if raw_cl is None:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Missing Content-Length"})
                    return
                try:
                    content_length = int(raw_cl.strip())
                except ValueError:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Invalid Content-Length"})
                    return
                if content_length < 0 or content_length > _MAX_UPLOAD_BYTES:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Upload size out of range"})
                    return

                safe_name = _sanitize_upload_filename(self.headers.get("X-Filename", ""))
                ext = Path(safe_name).suffix.lower()
                if ext not in SUPPORTED_MEDIA_EXTS:
                    self._send_json(
                        HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                        {"ok": False, "error": f"Unsupported file type: {ext or 'none'}"},
                    )
                    return

                part_path = owner._staging_dir / f".__part_{secrets.token_hex(8)}_{ext}"
                received = 0
                try:
                    remaining = content_length
                    with open(part_path, "wb") as out_f:
                        while remaining > 0:
                            chunk = self.rfile.read(min(_STREAM_CHUNK_BYTES, remaining))
                            if not chunk:
                                raise ConnectionError("Client disconnected before upload completed")
                            out_f.write(chunk)
                            received += len(chunk)
                            remaining -= len(chunk)

                    with owner._save_lock:
                        final_path = _reserve_unique_path(owner._staging_dir, safe_name)
                        os.replace(part_path, final_path)

                    raw_lm = self.headers.get("X-Last-Modified", "").strip()
                    if raw_lm:
                        try:
                            lm_ms = float(raw_lm)
                            # Sanity range: 1980-01-01 .. now + 10 years
                            now_s = time.time()
                            lm_s = lm_ms / 1000.0
                            if 315532800.0 <= lm_s <= now_s + (10 * 365 * 86400):
                                os.utime(final_path, (lm_s, lm_s))
                        except (ValueError, OSError, OverflowError):
                            pass

                    if owner._on_file_received is not None:
                        try:
                            owner._on_file_received(final_path)
                        except Exception as cb_exc:
                            logger.warning("on_file_received callback failed for %s: %s", final_path, cb_exc)

                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "filename": final_path.name, "size": received},
                    )
                except Exception as exc:
                    try:
                        if part_path.exists():
                            part_path.unlink()
                    except OSError:
                        pass
                    logger.debug("LAN upload failed (%s): %s", safe_name, exc)
                    try:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    except OSError:
                        pass

        self._httpd = _QuietThreadingHTTPServer(("0.0.0.0", 0), _Handler)
        self._port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="LanPhoneTransferServer",
            daemon=True,
        )
        self._thread.start()

    def cleanup_staging_dir(self) -> None:
        if self._staging_dir.exists():
            shutil.rmtree(self._staging_dir, ignore_errors=True)

    def stop(self, cleanup_staging: bool = True) -> None:
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        if cleanup_staging:
            self.cleanup_staging_dir()
