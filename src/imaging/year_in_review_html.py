"""
Qt-Free Offline Interactive HTML5 Story Exporter for Year in Review.

Bundles per-element layered ``SlideScene`` sprites from ``year_in_review_motion``
as compressed WebP (or PNG/JPEG fallback) data URIs inside a single self-contained
HTML5 file powered by a single opaque 2D Canvas compositor (``<canvas id="storyCanvas">``,
``{ alpha: false }``) that mirrors ``year_in_review_video.py`` frame-for-frame:
beat-synced entrances, unified camera push & shake, straddling background
transitions, opening/closing cinema fades, end-of-story Replay curtain,
GPU-transform progress bar, optional looping background music (URI for embedded
preview, base64 embed up to 15 MB for standalone export), fullscreen bridge,
touch swipe, keyboard shortcuts, and ``window.__epgStory`` host control.
Zero external network requests, zero Qt, zero cv2.
"""

from __future__ import annotations

import base64
import html
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from src.core.year_in_review import YearInReviewReport, build_slide_specs
from src.imaging.year_in_review_motion import build_slide_scene
from src.imaging.year_in_review_renderer import REVIEW_PALETTES, SlideImageResolver
from src.imaging.year_in_review_visuals import resolve_slide_palette

_MAX_EMBED_AUDIO_BYTES = 15 * 1024 * 1024
_AUDIO_MIME_BY_EXT: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
}

HTML_SLIDE_MAX_DIM: dict[str, tuple[int, int]] = {
    "widescreen": (1600, 900),
    "portrait": (960, 1200),
    "story": (900, 1600),
}

HTML_PREVIEW_MAX_DIM: dict[str, tuple[int, int]] = {
    "widescreen": (1280, 720),
    "portrait": (720, 900),
    "story": (640, 1138),
}

_ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "widescreen": (16, 9),
    "portrait": (4, 5),
    "story": (9, 16),
}


def _resolve_audio_src(music_path: str | Path | None, *, embedded: bool) -> str:
    """Resolve an optional local audio file to a file:// URI (embedded) or base64 data URI (standalone)."""
    if not music_path:
        return ""
    try:
        p = Path(music_path)
        if not p.is_file():
            return ""
        mime = _AUDIO_MIME_BY_EXT.get(p.suffix.lower())
        if not mime:
            return ""
        if embedded:
            return p.resolve().as_uri()
        if p.stat().st_size > _MAX_EMBED_AUDIO_BYTES:
            return ""
        raw = p.read_bytes()
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except OSError:
        return ""


_AUDIO_START_MARKER = "<!--EPG_AUDIO_START-->"
_AUDIO_END_MARKER = "<!--EPG_AUDIO_END-->"


def update_story_html_audio(
    html_path: str | Path,
    music_path: str | Path | None,
    *,
    embedded: bool = True,
) -> bool:
    """Swap or clear the ``<audio id='bgm'>`` tag in an already-built story HTML file in place."""
    p = Path(html_path)
    if not p.is_file():
        return False
    try:
        text = p.read_text(encoding="utf-8")
        i0 = text.find(_AUDIO_START_MARKER)
        i1 = text.find(_AUDIO_END_MARKER, i0 + len(_AUDIO_START_MARKER)) if i0 >= 0 else -1
        if i0 < 0 or i1 < 0:
            return False
        audio_src = _resolve_audio_src(music_path, embedded=embedded)
        audio_attr = f' src="{html.escape(audio_src, quote=True)}"' if audio_src else ""
        replacement = (
            f'{_AUDIO_START_MARKER}<audio id="bgm" loop preload="auto"{audio_attr}></audio>{_AUDIO_END_MARKER}'
        )
        updated = text[:i0] + replacement + text[i1 + len(_AUDIO_END_MARKER):]
        p.write_text(updated, encoding="utf-8")
        return True
    except OSError:
        return False


def _encode_rgb_data_uri(img: Image.Image, quality: int = 84) -> str:
    """Encode an opaque RGB image as a base64 WebP (or JPEG fallback) data URI."""
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    q = max(40, min(100, int(quality)))
    try:
        rgb.save(buf, format="WEBP", quality=q, method=4)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/webp;base64,{b64}"
    except Exception:
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=86, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def _encode_rgba_data_uri(img: Image.Image, quality: int = 82) -> str:
    """Encode an RGBA sprite as a base64 WebP (or PNG fallback) data URI."""
    rgba = img.convert("RGBA")
    buf = io.BytesIO()
    q = max(40, min(100, int(quality)))
    try:
        rgba.save(buf, format="WEBP", quality=q, method=4)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/webp;base64,{b64}"
    except Exception:
        buf = io.BytesIO()
        rgba.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"


def _build_story_html_document(
    *,
    page_title: str,
    year_label: str,
    aspect: str,
    slides: list[dict[str, Any]],
    audio_src: str = "",
    embedded: bool = False,
    auto_play: bool = True,
) -> str:
    """Build a self-contained single-canvas HTML5 cinema story player document."""
    safe_title = html.escape(page_title, quote=True)
    safe_year = html.escape(year_label, quote=True)
    rw, rh = _ASPECT_RATIOS.get(aspect, _ASPECT_RATIOS["widescreen"])
    pad_px = 10 if embedded else 18
    has_audio = bool(audio_src)
    mute_display = "inline-flex" if has_audio else "none"
    audio_attr = f' src="{html.escape(audio_src, quote=True)}"' if has_audio else ""
    payload_json = json.dumps(
        {
            "title": page_title,
            "yearLabel": year_label,
            "ratioW": rw,
            "ratioH": rh,
            "padPx": pad_px,
            "autoPlay": bool(auto_play),
            "embedded": bool(embedded),
            "hasAudio": has_audio,
            "slides": slides,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{safe_title}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #080A0C;
    color: #F8FAFC;
    font-family: 'Outfit', 'Segoe UI', system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
    user-select: none;
    -webkit-user-select: none;
    -webkit-tap-highlight-color: transparent;
  }}
  .ambient {{
    position: fixed;
    inset: 0;
    overflow: hidden;
    pointer-events: none;
    z-index: 0;
    background:
      radial-gradient(ellipse 72% 62% at 22% 18%, var(--amb1, #1E293B) 0%, transparent 72%),
      radial-gradient(ellipse 72% 62% at 80% 84%, var(--amb2, #334155) 0%, transparent 74%),
      linear-gradient(145deg, #090C12 0%, #0D111A 52%, #080A0F 100%);
  }}
  .ambient::after {{
    content: "";
    position: absolute;
    inset: 0;
    background: rgba(8, 10, 14, 0.62);
  }}
  .viewport {{
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: {pad_px}px;
  }}
  .stage {{
    position: relative;
    aspect-ratio: {rw} / {rh};
    border-radius: 14px;
    overflow: hidden;
    background: #080A0C;
    box-shadow: 0 26px 76px rgba(0, 0, 0, 0.72), 0 0 0 1px rgba(255, 255, 255, 0.08);
    cursor: pointer;
    touch-action: pan-y;
  }}
  .story-canvas {{
    width: 100%;
    height: 100%;
    display: block;
    background: #080A0C;
  }}
  .replay-overlay {{
    position: absolute;
    inset: 0;
    z-index: 28;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 14px;
    background: rgba(8, 10, 14, 0.86);
    opacity: 0;
    visibility: hidden;
    transition: opacity 400ms ease, visibility 0s 400ms;
    text-align: center;
    padding: 24px;
  }}
  .replay-overlay.on {{
    opacity: 1;
    visibility: visible;
    transition: opacity 400ms ease;
  }}
  .replay-overlay h2 {{
    margin: 0;
    font-size: clamp(22px, 4vw, 38px);
    font-weight: 800;
    letter-spacing: -0.02em;
  }}
  .replay-overlay p {{
    margin: 0;
    font-size: 14px;
    color: rgba(248, 250, 252, 0.75);
  }}
  .replay-btn {{
    appearance: none;
    border: none;
    border-radius: 999px;
    padding: 11px 26px;
    background: #FFFFFF;
    color: #0F172A;
    font-family: inherit;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
    transition: transform 140ms ease;
  }}
  .replay-btn:hover {{ transform: scale(1.05); }}
  .progress-bar {{
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    display: flex;
    gap: 6px;
    padding: 18px 18px 12px;
    z-index: 22;
    background: linear-gradient(to top, rgba(7, 9, 13, 0.56), rgba(7, 9, 13, 0));
  }}
  .seg {{
    flex: 1;
    height: 20px;
    display: flex;
    align-items: flex-end;
    cursor: pointer;
    padding-bottom: 2px;
  }}
  .seg-track {{
    width: 100%;
    height: 3.5px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.30);
    overflow: hidden;
    transition: height 140ms ease;
  }}
  .seg:hover .seg-track {{ height: 5.5px; }}
  .seg-fill {{
    width: 100%;
    height: 100%;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.96);
    transform-origin: left center;
    transform: scaleX(0);
    will-change: transform;
  }}
  .hud {{
    position: absolute;
    left: 50%;
    bottom: 34px;
    transform: translateX(-50%);
    z-index: 25;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 5px 10px;
    border-radius: 999px;
    background: rgba(12, 16, 26, 0.88);
    border: 1px solid rgba(255, 255, 255, 0.16);
    color: #F8FAFC;
    font-size: 12px;
    font-weight: 600;
    max-width: calc(100% - 28px);
    transition: opacity 220ms ease, transform 220ms ease;
  }}
  .hud.hidden {{
    opacity: 0;
    transform: translateX(-50%) translateY(8px);
    pointer-events: none;
  }}
  .hud button {{
    appearance: none;
    border: 1px solid rgba(255, 255, 255, 0.18);
    background: rgba(30, 41, 59, 0.82);
    color: #F8FAFC;
    border-radius: 999px;
    width: 28px;
    height: 28px;
    padding: 0;
    flex-shrink: 0;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }}
  .hud button svg {{ width: 15px; height: 15px; display: block; }}
  .hud button:hover {{
    background: #2563EB;
    border-color: #60A5FA;
  }}
  #btnFs {{ display: inline-flex; }}
  #btnMute {{ display: {mute_display}; }}
  .hud-info {{
    padding: 0 6px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex-shrink: 1;
    max-width: 230px;
  }}
  @media (max-width: 560px) {{
    .viewport {{ padding: 0; }}
    .stage {{ border-radius: 0; box-shadow: none; }}
    .hud-info {{ display: none; }}
  }}
</style>
</head>
<body>
  <div class="ambient" id="ambientBg" aria-hidden="true"></div>
  {_AUDIO_START_MARKER}<audio id="bgm" loop preload="auto"{audio_attr}></audio>{_AUDIO_END_MARKER}
  <div class="viewport">
    <main class="stage" id="stage" aria-label="Year in Review Story">
      <canvas id="storyCanvas" class="story-canvas"></canvas>
      <div class="replay-overlay" id="replayOverlay">
        <h2>{safe_year} &mdash; Year in Review</h2>
        <p id="replayMeta"></p>
        <button type="button" class="replay-btn" id="btnReplay">Replay Story</button>
      </div>
      <div class="hud" id="hud">
        <button type="button" id="btnPrev" title="Previous (Left Arrow)" aria-label="Previous"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M10 3.5L5.5 8 10 12.5"/></svg></button>
        <button type="button" id="btnPlay" title="Pause (Space)" aria-label="Pause"></button>
        <button type="button" id="btnNext" title="Next (Right Arrow)" aria-label="Next"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3.5L10.5 8 6 12.5"/></svg></button>
        <span class="hud-info" id="hudInfo"></span>
        <button type="button" id="btnMute" title="Mute (M)" aria-label="Mute"></button>
        <button type="button" id="btnFs" title="Fullscreen (F)" aria-label="Fullscreen"></button>
      </div>
      <div class="progress-bar" id="progressBar" role="tablist" aria-label="Slides"></div>
    </main>
  </div>
<script>
(() => {{
  const DATA = {payload_json};
  const slides = DATA.slides || [];
  if (!slides.length) return;

  const TRANS_MS = 450;
  const OPEN_FADE_MS = 500;
  const CLOSE_FADE_MS = 450;

  const ambientBg = document.getElementById("ambientBg");
  const stage = document.getElementById("stage");
  const canvas = document.getElementById("storyCanvas");
  const ctxOpts = {{ alpha: false, willReadFrequently: !!DATA.embedded }};
  const ctx = canvas.getContext("2d", ctxOpts);
  const progressBar = document.getElementById("progressBar");
  const hud = document.getElementById("hud");
  const hudInfo = document.getElementById("hudInfo");
  const btnPrev = document.getElementById("btnPrev");
  const btnPlay = document.getElementById("btnPlay");
  const btnNext = document.getElementById("btnNext");
  const btnMute = document.getElementById("btnMute");
  const btnFs = document.getElementById("btnFs");
  const btnReplay = document.getElementById("btnReplay");
  const replayOverlay = document.getElementById("replayOverlay");
  const replayMeta = document.getElementById("replayMeta");
  const bgm = document.getElementById("bgm");
  let hasAudio = !!bgm && !!bgm.getAttribute("src");
  btnMute.style.display = hasAudio ? "inline-flex" : "none";

  const sceneW = Math.max(1, slides[0].w || 1280);
  const sceneH = Math.max(1, slides[0].h || 720);
  canvas.width = sceneW;
  canvas.height = sceneH;
  ctx.fillStyle = "#080A0C";
  ctx.fillRect(0, 0, sceneW, sceneH);

  const sceneBuf = document.createElement("canvas");
  sceneBuf.width = sceneW;
  sceneBuf.height = sceneH;
  const sceneCtx = sceneBuf.getContext("2d", ctxOpts);

  const prevBuf = document.createElement("canvas");
  prevBuf.width = sceneW;
  prevBuf.height = sceneH;
  const prevCtx = prevBuf.getContext("2d", ctxOpts);

  const hashParams = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
  const hashFs = hashParams.get("fs") === "1";
  const hashSlideRaw = parseInt(hashParams.get("slide") || "", 10);
  const initialIdx = Number.isFinite(hashSlideRaw)
    ? Math.max(0, Math.min(slides.length - 1, hashSlideRaw))
    : 0;
  const SVG_PLAY = '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M4.8 2.8L12.8 8l-8 5.2z"/></svg>';
  const SVG_PAUSE = '<svg viewBox="0 0 16 16" fill="currentColor"><rect x="3.8" y="3.2" width="3.1" height="9.6" rx="0.8"/><rect x="9.1" y="3.2" width="3.1" height="9.6" rx="0.8"/></svg>';
  const SVG_SOUND_ON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2.2 6.1h2.7L8.2 3.2v9.6L4.9 9.9H2.2z" fill="currentColor" stroke="none"/><path d="M10.5 5.4a3.4 3.4 0 0 1 0 5.2"/><path d="M12.6 3.5a6.2 6.2 0 0 1 0 9"/></svg>';
  const SVG_SOUND_OFF = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2.2 6.1h2.7L8.2 3.2v9.6L4.9 9.9H2.2z" fill="currentColor" stroke="none"/><path d="M10.3 5.8l4 4.4M14.3 5.8l-4 4.4"/></svg>';
  const SVG_FS = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.8 6.2V2.8h3.4M9.8 2.8h3.4v3.4M2.8 9.8v3.4h3.4M9.8 13.2h3.4V9.8"/></svg>';
  const SVG_EXIT_FS = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.6 6.1h3.5V2.6M9.9 2.6v3.5h3.5M2.6 9.9h3.5v3.5M9.9 13.4V9.9h3.5"/></svg>';
  function syncPlayBtn() {{
    btnPlay.innerHTML = paused ? SVG_PLAY : SVG_PAUSE;
    const lbl = paused ? "Play (Space)" : "Pause (Space)";
    btnPlay.title = lbl;
    btnPlay.setAttribute("aria-label", lbl);
  }}
  function syncMuteBtn() {{
    btnMute.innerHTML = muted ? SVG_SOUND_OFF : SVG_SOUND_ON;
    const lbl = muted ? "Unmute (M)" : "Mute (M)";
    btnMute.title = lbl;
    btnMute.setAttribute("aria-label", lbl);
  }}
  function syncFsBtn(isFs) {{
    btnFs.innerHTML = isFs ? SVG_EXIT_FS : SVG_FS;
    const lbl = isFs ? "Exit Fullscreen (Esc / F)" : "Fullscreen (F)";
    btnFs.title = lbl;
    btnFs.setAttribute("aria-label", lbl);
  }}
  if (hashFs) syncFsBtn(true); else syncFsBtn(false);
  syncMuteBtn();
  replayMeta.textContent = `${{slides.length}} chapters`;

  function fitStage() {{
    const pad = window.innerWidth <= 560 ? 0 : (DATA.padPx || 16);
    const aw = Math.max(200, window.innerWidth - pad * 2);
    const ah = Math.max(160, window.innerHeight - pad * 2);
    const ratio = (DATA.ratioW || 16) / (DATA.ratioH || 9);
    let w = aw;
    let h = w / ratio;
    if (h > ah) {{
      h = ah;
      w = h * ratio;
    }}
    stage.style.width = `${{Math.round(w)}}px`;
    stage.style.height = `${{Math.round(h)}}px`;
  }}
  fitStage();
  window.addEventListener("resize", fitStage);

  function clamp01(t) {{
    return t < 0 ? 0 : (t > 1 ? 1 : t);
  }}
  function smoothstep(t) {{
    const c = clamp01(t);
    return c * c * (3 - 2 * c);
  }}
  function easeOutCubic(t) {{
    const c = clamp01(t);
    const u = 1 - c;
    return 1 - u * u * u;
  }}
  function easeOutBack(t) {{
    const c = clamp01(t);
    const c1 = 1.70158;
    const c3 = c1 + 1;
    const u = c - 1;
    return 1 + c3 * u * u * u + c1 * u * u;
  }}

  // Pre-build in-memory Image assets (zero DOM <img> layer nodes)
  const slideAssets = slides.map((s) => {{
    const bgImg = new Image();
    bgImg.decoding = "async";
    bgImg.src = s.bg;
    const layerAssets = (s.layers || []).map((ly) => {{
      const img = new Image();
      img.decoding = "async";
      img.src = ly.src;
      return {{ img, ly }};
    }});
    return {{ bgImg, layerAssets }};
  }});

  const fills = slides.map((s, i) => {{
    const seg = document.createElement("div");
    seg.className = "seg";
    seg.title = `${{i + 1}}. ${{s.title}}`;
    seg.setAttribute("role", "tab");
    const track = document.createElement("div");
    track.className = "seg-track";
    const fill = document.createElement("div");
    fill.className = "seg-fill";
    track.appendChild(fill);
    seg.appendChild(track);
    seg.addEventListener("click", (ev) => {{
      ev.stopPropagation();
      unlockAudioOnGesture();
      goTo(i);
    }});
    progressBar.appendChild(seg);
    return fill;
  }});

  let index = initialIdx;
  let paused = !DATA.autoPlay;
  let ended = false;
  let hasStarted = false;
  let inTransition = false;
  let transElapsedMs = 0;
  let elapsedMs = 0;
  let openFadeMs = 0;
  let lastTs = null;
  let rafId = null;
  let hudTimer = null;
  let fadeTimer = null;
  let muted = false;
  let pendingAudioUnlock = false;
  let touchStartX = null;

  function curDuration() {{
    return Math.max(2000, (slides[index] && slides[index].durationMs) || 4000);
  }}

  function setAmbient(idx) {{
    const s = slides[idx] || {{}};
    if (s.amb1) ambientBg.style.setProperty("--amb1", s.amb1);
    if (s.amb2) ambientBg.style.setProperty("--amb2", s.amb2);
  }}

  function renderProgress() {{
    const p = inTransition ? 0 : clamp01(elapsedMs / curDuration());
    for (let i = 0; i < fills.length; i++) {{
      let sx = 0;
      if (ended || i < index) sx = 1;
      else if (i === index) sx = p;
      fills[i].style.transform = `scaleX(${{sx.toFixed(4)}})`;
    }}
  }}

  function blitCamera(srcCanvas, targetCtx, zoom, sx, sy) {{
    const w = sceneW;
    const h = sceneH;
    const z = Math.max(1.0, zoom);
    targetCtx.save();
    targetCtx.fillStyle = "#080A0C";
    targetCtx.fillRect(0, 0, w, h);
    targetCtx.translate(w * 0.5 - sx, h * 0.5 - sy);
    targetCtx.scale(z, z);
    targetCtx.drawImage(srcCanvas, -w * 0.5, -h * 0.5, w, h);
    targetCtx.restore();
  }}

  function compositeSlide(slideIdx, localT_s, zoomBase, targetCtx) {{
    const s = slides[slideIdx];
    const assets = slideAssets[slideIdx];
    if (!s || !assets) return;

    const durS = Math.max(0.1, (s.durationMs || 4000) / 1000);
    const progress = clamp01(localT_s / durS);
    let zoom = zoomBase + 0.038 * progress;
    let sx = 0;
    let sy = 0;

    if (typeof s.shakeAtMs === "number") {{
      const dtSh = localT_s - (s.shakeAtMs / 1000);
      if (dtSh >= 0 && dtSh <= 0.30) {{
        const decay = Math.pow(1 - dtSh / 0.30, 2);
        const amp = Math.max(6, sceneW * 0.011) * decay;
        sx = Math.sin(dtSh * 58) * amp;
        sy = Math.cos(dtSh * 47) * amp * 0.6;
        zoom += 0.012 * decay;
      }}
    }}

    sceneCtx.fillStyle = "#080A0C";
    sceneCtx.fillRect(0, 0, sceneW, sceneH);
    if (assets.bgImg.complete && assets.bgImg.naturalWidth > 0) {{
      sceneCtx.drawImage(assets.bgImg, 0, 0, sceneW, sceneH);
    }}

    const list = assets.layerAssets;
    for (let i = 0; i < list.length; i++) {{
      const item = list[i];
      const img = item.img;
      const ly = item.ly;
      if (!img.complete || img.naturalWidth <= 0) continue;

      const enterAt = (ly.delay || 0) / 1000;
      if (localT_s < enterAt) continue;

      const enterDur = Math.max(0.05, (ly.dur || 500) / 1000);
      const rawP = (localT_s - enterAt) / enterDur;
      const x = ly.x;
      const y = ly.y;
      const w = ly.w;
      const h = ly.h;

      if (rawP >= 1.0) {{
        sceneCtx.globalAlpha = 1;
        sceneCtx.drawImage(img, x, y, w, h);
        continue;
      }}

      const kind = ly.anim;
      if (kind === "rise_mask") {{
        const p = easeOutCubic(rawP);
        const visFrac = Math.max(1 / Math.max(1, img.naturalHeight), p);
        const srcH = img.naturalHeight * visFrac;
        const dstH = h * visFrac;
        const dy = (1 - p) * h * 0.40;
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.2);
        sceneCtx.drawImage(img, 0, 0, img.naturalWidth, srcH, x, y + dy, w, dstH);
      }} else if (kind === "grow_up") {{
        const p = easeOutCubic(rawP);
        const syCur = Math.max(0.03, p);
        const bottomY = y + h;
        sceneCtx.save();
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.5);
        sceneCtx.translate(x + w * 0.5, bottomY - (h * syCur) * 0.5);
        sceneCtx.scale(1, syCur);
        sceneCtx.drawImage(img, -w * 0.5, -h * 0.5, w, h);
        sceneCtx.restore();
      }} else if (kind === "pop_spring") {{
        const pSc = 0.72 + 0.28 * easeOutBack(rawP);
        sceneCtx.save();
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.8);
        sceneCtx.translate(x + w * 0.5, y + h * 0.5);
        sceneCtx.scale(pSc, pSc);
        sceneCtx.drawImage(img, -w * 0.5, -h * 0.5, w, h);
        sceneCtx.restore();
      }} else if (kind === "fan_card") {{
        const p = easeOutBack(rawP);
        const pCl = clamp01(rawP);
        const ox = typeof ly.ox === "number" ? ly.ox : (sceneW - w) * 0.5;
        const oy = typeof ly.oy === "number" ? ly.oy : (sceneH - h) * 0.5;
        const curCx = ox + (x - ox) * p + w * 0.5;
        const curCy = oy + (y - oy) * p + h * 0.5;
        const pSc = 0.58 + 0.42 * Math.min(1.06, p);
        const angRad = ((ly.ang || 0) * (1 - easeOutCubic(pCl))) * Math.PI / 180;
        sceneCtx.save();
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.6);
        sceneCtx.translate(curCx, curCy);
        sceneCtx.rotate(angRad);
        sceneCtx.scale(pSc, pSc);
        sceneCtx.drawImage(img, -w * 0.5, -h * 0.5, w, h);
        sceneCtx.restore();
      }} else if (kind === "slide_up") {{
        const p = easeOutCubic(rawP);
        const dy = (1 - p) * Math.max(26, sceneH * 0.055);
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.0);
        sceneCtx.drawImage(img, x, y + dy, w, h);
      }} else if (kind === "slide_right") {{
        const p = easeOutCubic(rawP);
        const dx = -(1 - p) * Math.max(40, sceneW * 0.07);
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.1);
        sceneCtx.drawImage(img, x + dx, y, w, h);
      }} else if (kind === "slide_left") {{
        const p = easeOutCubic(rawP);
        const dx = (1 - p) * Math.max(40, sceneW * 0.07);
        sceneCtx.globalAlpha = Math.min(1, rawP * 2.1);
        sceneCtx.drawImage(img, x + dx, y, w, h);
      }} else if (kind === "wipe_right") {{
        const p = easeOutCubic(rawP);
        const visFrac = Math.max(1 / Math.max(1, img.naturalWidth), p);
        const srcW = img.naturalWidth * visFrac;
        const dstW = w * visFrac;
        sceneCtx.globalAlpha = 1;
        sceneCtx.drawImage(img, 0, 0, srcW, img.naturalHeight, x, y, dstW, h);
      }} else {{
        sceneCtx.globalAlpha = smoothstep(rawP);
        sceneCtx.drawImage(img, x, y, w, h);
      }}
    }}
    sceneCtx.globalAlpha = 1;
    blitCamera(sceneBuf, targetCtx, zoom, sx, sy);
  }}

  function renderFrame() {{
    if (inTransition) {{
      const e = smoothstep(transElapsedMs / TRANS_MS);
      blitCamera(prevBuf, ctx, 1.0 + 0.055 * e, 0, 0);
      const nextBg = slideAssets[index] && slideAssets[index].bgImg;
      if (nextBg && nextBg.complete && nextBg.naturalWidth > 0) {{
        ctx.save();
        ctx.globalAlpha = e;
        ctx.drawImage(nextBg, 0, 0, sceneW, sceneH);
        ctx.restore();
      }}
      renderProgress();
      return;
    }}

    compositeSlide(index, elapsedMs / 1000, 1.0, ctx);

    if (index === initialIdx && openFadeMs < OPEN_FADE_MS) {{
      const a = 1 - smoothstep(openFadeMs / OPEN_FADE_MS);
      if (a > 0.005) {{
        ctx.save();
        ctx.globalAlpha = a;
        ctx.fillStyle = "#080A0C";
        ctx.fillRect(0, 0, sceneW, sceneH);
        ctx.restore();
      }}
    }}

    if (index === slides.length - 1 && !ended) {{
      const rem = curDuration() - elapsedMs;
      if (rem < CLOSE_FADE_MS) {{
        const aClose = 1 - smoothstep(rem / CLOSE_FADE_MS);
        if (aClose > 0.005) {{
          ctx.save();
          ctx.globalAlpha = aClose;
          ctx.fillStyle = "#080A0C";
          ctx.fillRect(0, 0, sceneW, sceneH);
          ctx.restore();
        }}
      }}
    }}

    renderProgress();
  }}

  function clearFadeTimer() {{
    if (fadeTimer !== null) {{
      clearInterval(fadeTimer);
      fadeTimer = null;
    }}
  }}

  function startAudio() {{
    if (!hasAudio || muted || paused || ended) return;
    clearFadeTimer();
    try {{
      bgm.volume = 1;
      const res = bgm.play();
      if (res && typeof res.catch === "function") {{
        res.then(() => {{ pendingAudioUnlock = false; }}).catch(() => {{ pendingAudioUnlock = true; }});
      }}
    }} catch (_e) {{
      pendingAudioUnlock = true;
    }}
  }}

  function pauseAudio() {{
    clearFadeTimer();
    if (!hasAudio) return;
    try {{ bgm.pause(); }} catch (_e) {{}}
  }}

  function fadeOutAudio() {{
    if (!hasAudio) return;
    clearFadeTimer();
    let vol = typeof bgm.volume === "number" ? bgm.volume : 1;
    const step = vol / 17;
    fadeTimer = setInterval(() => {{
      vol = Math.max(0, vol - step);
      try {{ bgm.volume = vol; }} catch (_e) {{}}
      if (vol <= 0.005) {{
        clearFadeTimer();
        try {{ bgm.pause(); bgm.volume = 1; }} catch (_e) {{}}
      }}
    }}, 50);
  }}

  function stopAudio() {{
    pauseAudio();
    if (!hasAudio) return;
    try {{ bgm.currentTime = 0; bgm.volume = 1; }} catch (_e) {{}}
  }}

  function setMuted(nextMuted) {{
    muted = !!nextMuted;
    if (hasAudio) {{
      bgm.muted = muted;
      syncMuteBtn();
      if (!muted && !paused && !ended) startAudio();
    }}
  }}

  function setAudioSrc(nextSrc) {{
    stopAudio();
    const clean = (typeof nextSrc === "string") ? nextSrc.trim() : "";
    if (!bgm) return;
    if (clean) {{
      bgm.setAttribute("src", clean);
      hasAudio = true;
      muted = false;
      bgm.muted = false;
      syncMuteBtn();
      btnMute.style.display = "inline-flex";
      try {{ bgm.load(); }} catch (_e) {{}}
      if (!paused && !ended) startAudio();
    }} else {{
      bgm.removeAttribute("src");
      hasAudio = false;
      btnMute.style.display = "none";
      try {{ bgm.load(); }} catch (_e) {{}}
    }}
  }}

  function unlockAudioOnGesture() {{
    if (pendingAudioUnlock && hasAudio && !muted && !paused && !ended) {{
      startAudio();
    }}
  }}

  function showHud() {{
    hud.classList.remove("hidden");
    clearTimeout(hudTimer);
    if (!paused && !ended) {{
      hudTimer = setTimeout(() => hud.classList.add("hidden"), 2200);
    }}
  }}

  function showReplay() {{
    ended = true;
    replayOverlay.classList.add("on");
    if (rafId !== null) {{
      cancelAnimationFrame(rafId);
      rafId = null;
    }}
    fadeOutAudio();
    renderProgress();
    showHud();
  }}

  function goTo(targetIdx) {{
    const nextIdx = ((targetIdx % slides.length) + slides.length) % slides.length;
    const isCut = hasStarted && nextIdx !== index;
    hasStarted = true;
    ended = false;
    replayOverlay.classList.remove("on");

    if (isCut) {{
      prevCtx.drawImage(canvas, 0, 0, sceneW, sceneH);
      inTransition = true;
      transElapsedMs = 0;
    }} else {{
      inTransition = false;
      transElapsedMs = 0;
    }}

    index = nextIdx;
    elapsedMs = 0;
    lastTs = null;
    setAmbient(index);
    hudInfo.textContent = `${{index + 1}} / ${{slides.length}} — ${{slides[index].title}}`;
    renderFrame();
    showHud();
    if (!paused) {{
      startAudio();
      if (rafId === null) rafId = requestAnimationFrame(tick);
    }}
  }}

  function setPaused(nextPaused) {{
    paused = !!nextPaused;
    syncPlayBtn();
    if (paused) {{
      if (rafId !== null) {{
        cancelAnimationFrame(rafId);
        rafId = null;
      }}
      lastTs = null;
      pauseAudio();
      showHud();
    }} else {{
      if (ended) {{
        replay();
        return;
      }}
      lastTs = null;
      startAudio();
      showHud();
      if (rafId === null) rafId = requestAnimationFrame(tick);
    }}
  }}

  function replay() {{
    paused = false;
    ended = false;
    openFadeMs = 0;
    syncPlayBtn();
    if (hasAudio) {{
      try {{ bgm.currentTime = 0; bgm.volume = 1; }} catch (_e) {{}}
    }}
    goTo(0);
  }}

  function toggleFullscreen() {{
    if (DATA.embedded) {{
      document.title = (hashFs ? "__EPG_EXIT_FS__:" : "__EPG_ENTER_FS__:") + Date.now();
      return;
    }}
    if (!document.fullscreenElement) {{
      const el = document.documentElement;
      if (el.requestFullscreen) el.requestFullscreen().catch(() => {{}});
    }} else if (document.exitFullscreen) {{
      document.exitFullscreen().catch(() => {{}});
    }}
  }}

  function tick(ts) {{
    if (paused || ended) {{
      rafId = null;
      return;
    }}
    if (lastTs === null) lastTs = ts;
    const dt = Math.max(0, Math.min(100, ts - lastTs));
    lastTs = ts;

    if (inTransition) {{
      transElapsedMs += dt;
      if (transElapsedMs >= TRANS_MS) {{
        inTransition = false;
        elapsedMs = 0;
      }}
    }} else {{
      if (index === initialIdx && openFadeMs < OPEN_FADE_MS) {{
        openFadeMs += dt;
      }}
      elapsedMs += dt;
      if (elapsedMs >= curDuration()) {{
        if (index + 1 < slides.length) {{
          goTo(index + 1);
          rafId = requestAnimationFrame(tick);
          return;
        }}
        renderFrame();
        showReplay();
        return;
      }}
    }}

    renderFrame();
    rafId = requestAnimationFrame(tick);
  }}

  btnPrev.addEventListener("click", (e) => {{ e.stopPropagation(); unlockAudioOnGesture(); goTo(index - 1); }});
  btnNext.addEventListener("click", (e) => {{ e.stopPropagation(); unlockAudioOnGesture(); goTo(index + 1); }});
  btnPlay.addEventListener("click", (e) => {{ e.stopPropagation(); unlockAudioOnGesture(); setPaused(!paused); }});
  btnMute.addEventListener("click", (e) => {{ e.stopPropagation(); setMuted(!muted); }});
  btnFs.addEventListener("click", (e) => {{ e.stopPropagation(); toggleFullscreen(); }});
  btnReplay.addEventListener("click", (e) => {{ e.stopPropagation(); replay(); }});
  hud.addEventListener("click", (e) => e.stopPropagation());

  stage.addEventListener("mousemove", showHud);
  stage.addEventListener("click", (e) => {{
    unlockAudioOnGesture();
    if (ended) return;
    const r = stage.getBoundingClientRect();
    const x = e.clientX - r.left;
    goTo(x < r.width * 0.25 ? index - 1 : index + 1);
  }});
  window.addEventListener("pointerdown", unlockAudioOnGesture, {{ passive: true }});
  stage.addEventListener("touchstart", (e) => {{
    if (e.touches && e.touches.length) touchStartX = e.touches[0].clientX;
  }}, {{ passive: true }});
  stage.addEventListener("touchend", (e) => {{
    if (touchStartX === null || !e.changedTouches || !e.changedTouches.length) return;
    const dx = e.changedTouches[0].clientX - touchStartX;
    touchStartX = null;
    if (Math.abs(dx) > 48) goTo(dx > 0 ? index - 1 : index + 1);
  }}, {{ passive: true }});

  window.addEventListener("keydown", (e) => {{
    unlockAudioOnGesture();
    if (e.key === "ArrowRight") {{ e.preventDefault(); goTo(index + 1); }}
    else if (e.key === "ArrowLeft") {{ e.preventDefault(); goTo(index - 1); }}
    else if (e.key === " ") {{ e.preventDefault(); setPaused(!paused); }}
    else if (e.key === "f" || e.key === "F") {{ e.preventDefault(); toggleFullscreen(); }}
    else if (hashFs && e.key === "Escape") {{ e.preventDefault(); document.title = "__EPG_EXIT_FS__:" + Date.now(); }}
    else if (hasAudio && (e.key === "m" || e.key === "M")) {{ e.preventDefault(); setMuted(!muted); }}
  }});

  document.addEventListener("fullscreenchange", () => {{
    syncFsBtn(!!(document.fullscreenElement || hashFs));
  }});

  window.__epgStory = {{
    goTo,
    setPaused,
    togglePause: () => setPaused(!paused),
    replay,
    setMuted,
    toggleMute: () => setMuted(!muted),
    setAudioSrc,
    stopAudio,
    getIndex: () => index,
  }};

  function decodeImgs(imgs) {{
    return Promise.all(imgs.map((img) => (
      img && typeof img.decode === "function" ? img.decode().catch(() => {{}}) : Promise.resolve()
    )));
  }}

  function warmRemainingSlides() {{
    const rest = [];
    for (let i = 0; i < slideAssets.length; i++) {{
      if (i === initialIdx) continue;
      rest.push(slideAssets[i].bgImg);
      slideAssets[i].layerAssets.forEach((la) => rest.push(la.img));
    }}
    let cursor = 0;
    function nextBatch() {{
      if (cursor >= rest.length) return;
      const batch = rest.slice(cursor, cursor + 4);
      cursor += 4;
      decodeImgs(batch).then(() => setTimeout(nextBatch, 20));
    }}
    setTimeout(nextBatch, 160);
  }}

  const initialImgs = [
    slideAssets[initialIdx].bgImg,
    ...slideAssets[initialIdx].layerAssets.map((la) => la.img),
  ];
  let booted = false;
  function boot() {{
    if (booted) return;
    booted = true;
    openFadeMs = 0;
    goTo(initialIdx);
    syncPlayBtn();
    warmRemainingSlides();
  }}
  decodeImgs(initialImgs).then(boot);
  setTimeout(boot, 350);
}})();
</script>
</body>
</html>
"""


def export_review_html(
    report: YearInReviewReport,
    output_path: str | Path,
    *,
    repo: Any | None = None,
    aspect: str = "widescreen",
    palette: str = "vibrant_recap",
    privacy_mode: bool = False,
    slide_ids: list[str] | None = None,
    slide_duration_ms: int | None = None,
    webp_quality: int = 84,
    preview: bool = False,
    embedded: bool = False,
    auto_play: bool = True,
    music_path: str | Path | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> Path | None:
    """
    Export active Year in Review slides as a single-canvas animated offline HTML5 story.

    Returns the written ``Path`` on success, or ``None`` if cancelled.
    """
    all_specs = build_slide_specs(report, privacy_mode=privacy_mode)
    active_ids = list(slide_ids) if slide_ids is not None else [sp.slide_id for sp in all_specs]
    if not active_ids:
        raise ValueError("No slides available to export.")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dim_map = HTML_PREVIEW_MAX_DIM if preview else HTML_SLIDE_MAX_DIM
    max_dim = dim_map.get(aspect, dim_map["widescreen"])
    eff_q = min(int(webp_quality), 80) if preview else int(webp_quality)
    resolver = SlideImageResolver(repo, report)
    base_dur_s = (float(slide_duration_ms) / 1000.0) if slide_duration_ms is not None else None

    base_palette = REVIEW_PALETTES.get(palette, REVIEW_PALETTES["vibrant_recap"])
    audio_src = _resolve_audio_src(music_path, embedded=embedded)
    slides_payload: list[dict[str, Any]] = []
    total = len(active_ids)
    for idx, sid in enumerate(active_ids, 1):
        if cancel_cb is not None and cancel_cb():
            return None
        scene = build_slide_scene(
            report,
            sid,
            resolver=resolver,
            repo=repo,
            palette_id=palette,
            aspect_id=aspect,
            target_size=max_dim,
            privacy_mode=privacy_mode,
            base_duration_s=base_dur_s,
        )
        if cancel_cb is not None and cancel_cb():
            return None

        layer_entries: list[dict[str, Any]] = []
        for ml in scene.layers:
            entry: dict[str, Any] = {
                "src": _encode_rgba_data_uri(ml.image, quality=max(40, eff_q - 2)),
                "x": round(float(ml.x), 2),
                "y": round(float(ml.y), 2),
                "w": round(float(ml.image.width), 2),
                "h": round(float(ml.image.height), 2),
                "delay": int(round(ml.enter_at_s * 1000.0)),
                "dur": int(round(ml.enter_dur_s * 1000.0)),
                "anim": ml.motion_kind,
            }
            if ml.motion_kind == "fan_card":
                entry["ox"] = round(float(ml.origin_x if ml.origin_x is not None else ml.x), 2)
                entry["oy"] = round(float(ml.origin_y if ml.origin_y is not None else ml.y), 2)
                entry["ang"] = round(float(ml.start_angle), 2)
            layer_entries.append(entry)

        slide_pal = resolve_slide_palette(base_palette, sid)
        slide_obj: dict[str, Any] = {
            "id": sid,
            "title": scene.title,
            "w": int(scene.width),
            "h": int(scene.height),
            "durationMs": int(round(scene.duration_s * 1000.0)),
            "bg": _encode_rgb_data_uri(scene.bg_rgb, quality=eff_q),
            "amb1": str(slide_pal.get("grad_top") or slide_pal.get("bg") or "#1E293B"),
            "amb2": str(slide_pal.get("accent") or slide_pal.get("grad_bot") or "#334155"),
            "layers": layer_entries,
        }
        if scene.shake_at_s is not None:
            slide_obj["shakeAtMs"] = int(round(scene.shake_at_s * 1000.0))
        slides_payload.append(slide_obj)
        if progress_cb is not None:
            progress_cb(idx, total, sid)

    if cancel_cb is not None and cancel_cb():
        return None

    page_title = f"{report.year_label} — Year in Review"
    html_text = _build_story_html_document(
        page_title=page_title,
        year_label=report.year_label,
        aspect=aspect,
        slides=slides_payload,
        audio_src=audio_src,
        embedded=embedded,
        auto_play=auto_play,
    )

    fd, tmp_name = tempfile.mkstemp(prefix=".epg_yir_story_", suffix=".html", dir=str(out_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    completed = False
    try:
        if cancel_cb is not None and cancel_cb():
            return None
        tmp_path.write_text(html_text, encoding="utf-8")
        if cancel_cb is not None and cancel_cb():
            return None
        os.replace(tmp_path, out_path)
        completed = True
        return out_path
    finally:
        if not completed and tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
