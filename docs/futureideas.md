# Future Ideas & Architectural Roadmap

This document tracks **genuinely unbuilt future enhancements** for **Essentials Photo Gallery**, maintaining the classic Windows Live Photo Gallery (WLPG) ease-of-use, clean UI, and speed while expanding optional local AI, heritage migration, and enthusiast editing capabilities.

> **Graduated Features:** Completed initiatives—including recent milestones **v0.47.0** (**Photo Movie** creator + Left-Nav album shortcut, optional **Depth Anything V2** add-on + **`Depth & Light ▾`** quick presets, **Effects** Strength slider, **Export** metadata/privacy modes & RAW/save EXIF hygiene, **Ultra HDR** gain-map detection/badge/SDR-flattening warnings, external RAW developer sidecar safety, and **Import Workspace** polish), **v0.46.0** (**Year in Review** cinema overhaul with native animated Story player, background music, `.mp4` & offline `.html` story exports; smart portable-drive auto-relinking, live safe-eject & true offline browsing; quiet offline & mass-change safety; **Copy Resized to Clipboard** & `.zip` export; and `main_window.py` / `media_viewer.py` modularization), **v0.45.0** (Lazy Contextual Ribbon Tabs & startup recovery, **Image Basket** cross-folder holding tray, unified naming engine for **Batch Rename** & **Export**, and **Smart Search** leaf folder support), **v0.43.0–v0.44.0** (100 built-in AI subjects, visual Places/Cameras/Subjects browsers, revamped **Export** dialog & 1-click presets, on-demand **Relink / Locate Folder**, **Library Maintenance** Smart Albums, and `main_window.py` / `media_viewer.py` modular splits), **v0.40.0–v0.42.0** (full-window Import Workspace with provider-grouped Cloud Drives, dimmed-by-default duplicates with `New Only` toggle, leaf-preserving destination path & comma-aware tag autocomplete; per-view scroll memory; Ignore JPEG Metadata duplicate matching; Reload Metadata from File; permanent `Date added` tracking & **Recently Added** card; unified Google Picasa importer with DB-backed tracking & quiet discovery banner; ribbon Light/Dark toggle & update pill; polished First-Run Setup Wizard; and the Astro GitHub Pages site), **v0.39.0** (Gallery-mode Quick Adjustments & live hover previews, unified 15-look Curated Film Looks catalog, custom user edit presets, and unified `EssentialsPhotoGallery` settings/AppData migration), and **v0.38.0** (photo-first Duplicate & Burst Finder overhaul, redesigned Smart Album Builder, collapsed-ribbon flyouts, and USB MTP/PTP import hardening)—are documented in [`RELEASES.md`](../RELEASES.md), [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), and [`docs/editing_engine.md`](editing_engine.md).

---

## Longer-Term / Unscheduled Ideas

### Smart Culling, Best Shots & Camera Coaching
* **Best Shots v2 (Photography-Aware Scoring):** Evolve `highlights_scorer.py` beyond user flags and whole-frame thumbnail Laplacian sharpness (which can be fooled by high-ISO noise and busy backgrounds) by adding:
  * **Face-Region Sharpness:** Measure sharpness inside existing InsightFace face bounding boxes so sharp-eye bokeh portraits outrank sharp-background/blurry-face frames.
  * **Exposure, Noise & Motion Penalties:** Penalize extreme ISO, clipped highlights/crushed shadows, MakerNote `BlurWarning`/`FocusWarning` (when ExifTool-enriched), and slow shutter speeds (`< 1/60s`) when faces are present.
  * **Burst Winner Picking:** Compare rapid bursts (`dhash` + timestamps) head-to-head on face sharpness, eye openness, and exposure to auto-badge the best frame.
* **Local Aesthetic & Blink Scoring *(Reusing `MobileCLIP2-S2` + Tiny Eye-Landmark ONNX)*:**
  * *Realistic expectations ("how good is it?"):* Strong at separating well-composed, well-lit keepers from accidental, cluttered, or flat snapshots across unrated folders (a major step up from Laplacian variance), while still below human or frontier-VLM judgment on subtle emotion, storytelling, or unusual visual defects (such as a twisted lens hood or filter ghosting). Best used as a weighted ranking boost inside **Best Shots** and **Rate & Cull** — never for auto-deletion, and always subordinate to explicit user stars/favourites/picks.
  * *Lightweight architecture:* Reuse already-cached 512-d `MobileCLIP2-S2` embeddings (zero new heavy vision backbone) via either **CLIP-IQA-style positive/negative prompt ensembles** (`0 MB` extra download, `<1 ms`/photo) or a tiny **`<1 MB` AVA/LAION regression head** trained on `MobileCLIP2-S2` embeddings, paired with a small (`~5 MB`) ONNX eye-openness / blink check on detected face crops.
* **Assisted Rate & Cull Mode:** Faster triage for freshly imported folders (`tosort`):
  * **Auto-Face Loupe Inset:** Live 100% zoom inset on detected face(s)/eyes while stepping through photos (`P` Pick / `X` Reject / `1–5` Stars) so focus and blinks are verifiable in under a second.
  * **Cull Blurry / Technical Misses *(Non-Destructive)*:** Soft-flag likely rejects (`FocusWarning = Out of focus`, `BlurWarning`, blurry face crops, closed eyes, severe clipping) for rapid batch review rather than silent deletion.
  * **Side-by-Side Burst Compare:** Lock 2–3 frames from a burst stack at 100% on the faces with quick objective pills (`Face Sharpness`, `f-stop`, `Shutter`, `ISO`).
* **Camera Coach / Shoot Checkup *(Offline ExifTool + Catalog Diagnostics)*:** Pure-Python, 100% local audit runnable on any folder, year, or camera model using `catalog.db` + `ExifToolService` to surface actionable habits (e.g., variable-aperture zoom parked stopped-down at high ISO, `AF-C` + `Release` priority driving `FocusWarning`, `JPEG NORMAL` vs. `FINE`, Auto-ISO ceilings causing slow shutters on faces, `Clarity != 0` save lag, `Flicker Reduction Off` indoors, stuck Exposure Compensation runs, `RollAngle` horizon tilt %, and a **Lens & Focal-Length Usage Heatmap**).
* **Optional "Export for AI Critique" / BYOK Vision Bridge *(Zero-Bloat)*:** One-click packager exporting the deterministic Shoot Checkup JSON + 6–8 smartly sampled resized JPEGs (top Best Shots, high-ISO indoor shots, blur/OOF misses) to drop into an external AI chat — or optionally send to a user-configured local Ollama VLM (`gemma3` / `qwen2.5vl`) or BYOK API — for deep semantic critique (filter glare, hood obstruction, framing) without bloating the installer.

### Dedicated `Tools` Ribbon Tab (Maintenance, Culling & Diagnostics Hub)
* Consolidate batch library-hygiene, repair, culling, and diagnostic workflows into a dedicated **`Tools`** ribbon tab (`Home | Edit | Find | Create | Tools | View`) so they stop getting scattered across `Home` submenus, `Find`, `File`, and `Library Maintenance` Smart Albums:
  * **Clean Up & Cull:** `Find Duplicates & Bursts`, `Cull Blurry / Technical Misses`, `Rate & Cull Mode` (with Face Loupe), `Clean Up Tags` (unused / duplicate root tags).
  * **Fix Metadata & Dates:** `Find Missing / Broken Dates` & batch date repair, `Auto-Add Geotags` (match from phone photos / `.gpx` tracks), `Reload Metadata from File`.
  * **Analyze & Health:** `Shoot Checkup / Camera Coach`, `Library Health` shortcuts (Missing Files, Missing Dates, Un-geotagged, Missing Face Boxes).
* **UX Guardrail:** Keep fast everyday single-photo actions (`Rotate`, `Delete`, `Tag`, `Rate`, `Flag`, `Adjust Time`, `Map`) on `Home` so casual workflows stay familiar and uncluttered; reserve `Tools` for batch maintenance, culling, and diagnostics.

### RAW & Pro Workflows
* **RAW + JPEG Metadata Cascading:** When a RAW+JPEG pair is collapsed or stacked, cascading star ratings, Pick/Reject flags, tags, and captions to both files prevents the classic mismatch where you cull the JPEG in EPG and open the RAW in Greycard or Lightroom only to find it unrated.
* **First-Class "Develop in External Editor…" Round-Trip:** Let users register external RAW developers (Greycard, Lightroom, darktable, DxO PureRAW) with custom arguments (`{file}`), explicitly hand off the RAW file itself, and automatically pick up and stack any exported JPEG, TIFF, or DNG that lands back beside the RAW.
* **Optional Manual Stacking & Custom Auto-Stack Rules *(Opt-In)*:** Revisit manual stacking (`Stack Selected` / `Unstack` / `Set as Stack Cover`) and tunable auto-stacking time thresholds strictly as an opt-in advanced toggle in *Options → General* (right-click only, hidden by default) so it never clutters the core UI or competes with Albums.
* **Color Labels (`xmp:Label`) *(Opt-In)*:** Standard Lightroom/digiKam-compatible color labels alongside stars and Pick/Reject flags, optionally enabled in *Options* (hidden by default; renders only an unobtrusive color dot on thumbnails when active).
* **Quick Batch Crop:** Synchronized cropping workflow across a large group of images.

### Portability, Performance & Distribution
* **Portable Edition (`.zip`):** `portable.flag` / `--portable` mode storing `settings.ini`, `db/`, `addons/`, and `logs/` next to the `.exe`, published alongside the Inno Setup installer on GitHub Releases.
* **Free Open-Source Code Signing (`SignPath.io`):** Removes the Windows SmartScreen "Unknown publisher" warning and can shave seconds off Windows Defender cold-boot scanning on the installed `.exe`.
* **Winget & Scoop Package Manifests:** Submit `EssentialsPhotoGallery` to `winget` (installer) and `scoop` (once the portable `.zip` exists) for one-command installs and updates.
* **Relocatable Add-ons Folder (Options → Add-ons):** Let users choose a custom storage directory (such as a secondary SSD) for the 6 optional add-ons (InsightFace, MobileCLIP2-S2, LaMa, Depth Anything V2, RapidOCR, ExifTool), mirroring the existing relocatable database directory flow so large optional ONNX models can move off a small `C:` drive.
* **AI Upscaler (Optional ONNX Add-on):** Local upscaling tool similar in spirit to Upscayl, delivered as an optional downloadable add-on.
* **GPU Acceleration (DirectML for AI Add-ons / Optional OpenCL):** Optional DirectML execution provider for ONNX add-ons and an optional OpenCL GPU path for image editing.

### Import, Video & Sharing
* **Zero-Cable Local Phone Transfer (LAN QR Upload):** Optional local-Wi-Fi upload mode inside the Import Workspace spinning up a temporary local web page + QR code so users can beam photos straight from a phone browser into EPG's duplicate-checked Import pipeline with no native mobile app or cloud account required.
* **Basic Video Clipping (Lossless Trim):** Simple `In` / `Out` trim handles on the video seek bar saving a lossless trimmed copy via optional `ffmpeg -c copy`.
* **Animated AVIF & APNG Playback:** Multi-frame playback in Single Image View via Pillow / `pillow-heif` frame iteration (low priority).
* **Portable Offline HTML Album / Contact Sheet Export:** Export any Trip or Album into a self-contained offline HTML folder or printable multi-page PDF booklet.
* **"On This Day" Memories & Automatic Smart Album Examples *(Low Priority)*:** Optional showcase inside **Smart Albums** view without cluttering the main Thumbnail Grid.

### Platform & Long-Term
* **UI Localization (i18n):** `QTranslator` support for menus, ribbons, and dialogs (keeping UI strings decoupled from English `query_parser.py` phrases initially, with localized Smart Search dictionaries later).
* **Linux Support & Cross-Platform CI:** Guard Windows-only modules (`win32_frame.py`, `win32_dir_watcher.py`, `wpd_mtp.py`, Known Folders, Registry `Open with`) and stand up `ubuntu-latest` GitHub Actions pytest CI + WSLg visual testing.
* **Multi-Language OCR & Interactive Text Selection:** Optional CJK / Latin / Cyrillic RapidOCR packs and click-to-drag text selection overlay directly on photos in Single Image View.

---

## Removed / Rethink

The following previously proposed ideas have been **removed or placed on hold for rethinking** to keep Essentials Photo Gallery fast, clean, and easy to understand:

* **Info Pane Suggested AI Subject Tags:** *Removed / Rethink.* Surfacing automatic AI tag suggestions inside the Info dock adds unnecessary clutter when Smart Search and the 100-concept AI Subjects catalog (`MobileCLIP2-S2`) already find subjects directly without per-photo accept/dismiss noise.
* **4th AI Conceptual Similarity Mode inside `Find Duplicates`:** *Removed.* Putting conceptual/semantic similarity inside Duplicate Finder confuses "exact/burst duplicates to delete" with "similar-looking scenes to explore." Instead, `Find Duplicates` stays focused on fast cached `media_signatures` + sharpness-aware keeper picking, while `Find Similar` (right-click) transparently blends `MobileCLIP2-S2` semantic embeddings behind the scenes.
* **RAW Display Preference:** *Retired.* Automatic 100%+ RAW zoom demosaicing (`raw_zoom_helper.py`) now upgrades soft embedded camera previews to full sensor demosaic on demand with zero UI clutter.
* **Semantic Masking Phase 2 (`MobileSAM` / `EdgeSAM` + `sam3_presets.bin`):** *Removed / Rethink.* Heavy model footprint and complex Lightroom-style masking UX that goes beyond WLPG's clean, approachable editing philosophy.
* **Portable `.epgbackup` Catalog Bundles:** *Removed / Rethink.* High maintenance and path-remapping edge-case complexity relative to standard folder/sidecar backup workflows.
* **Customizable Status Bar / Info Pane Field Reordering:** *Removed / Rethink.* Unnecessary settings bloat; sensible built-in defaults keep the UI consistent and uncluttered.
* **Zero-Shot Auto-Tagging (`concept_presets.bin`):** *Superseded.* Covered by `subject_catalog.py` (expand concepts there rather than maintaining a second preset system).
* **Quick Social Share / Upload (Instagram / Facebook):** *Removed.* Cloud OAuth and API maintenance conflict with the 100% local offline philosophy (an offline social aspect-ratio preset in Export / Resize is a cleaner fit).
* **Microsoft Ribbon `Alt` KeyTips:** *Removed / Rethink.* High overlay complexity across dynamic ribbons compared to fast single-key shortcuts (`C`, `Space`, `Z`, `X`, `F1`, `Alt+1..9`).
* **Photo Fuse Boundary Fill (`LaMa`):** *Removed.* Generative fill along outer edges of group portraits risks uncanny faces/limbs compared to clean auto-cropping.
* **Map Polygon Geofencing & KML Track Import:** *Removed / Rethink.* `.gpx` matching and rectangular `View area in grid` already cover the vast majority of travel workflows.
* **Bundled Stock Music & Automatic Beat Detection:** *Removed.* User-supplied local music with FFmpeg H.264 + AAC muxing already shipped in **Year in Review** (`v0.46.0`) and **Photo Movie** (`v0.47.0`); bundling licensed stock music tracks and automatic beat detection remain out of scope.