# Future Ideas & Architectural Roadmap

This document tracks **genuinely unbuilt future enhancements** for **Essentials Photo Gallery**, maintaining the classic Windows Live Photo Gallery (WLPG) ease-of-use, clean UI, and speed while expanding optional local AI, heritage migration, and enthusiast editing capabilities.

> **Graduated Features:** Completed features and recent releases (including **v0.38.0–v0.50.0**) are no longer recapped inline here. See [`RELEASES.md`](../RELEASES.md) for user-facing release notes and [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) (plus [`docs/editing_engine.md`](editing_engine.md)) for the current architecture.

---

## Longer-Term / Unscheduled Ideas

### Culling, RAW & Diagnostics

* **Best Shots Eye-Openness / Blink Scoring (`~5 MB` ONNX) & ExifTool `BlurWarning`/`FocusWarning` Penalties:** Extend the shipped **Best Shots v2** scorer and CLIP-IQA aesthetic boost with a lightweight (`~5 MB`) ONNX eye-openness / blink check on detected face crops and MakerNote `BlurWarning` / `FocusWarning` penalties when ExifTool-enriched (never for auto-deletion, always subordinate to explicit user stars/favourites/picks).
* **Assisted Rate & Cull Mode:** Faster triage for freshly imported folders (`tosort`):
  * **Auto-Face Loupe Inset:** Live 100% zoom inset on detected face(s)/eyes while stepping through photos (`P` Pick / `X` Reject / `1–5` Stars) so focus and blinks are verifiable in under a second.
  * **Cull Blurry / Technical Misses *(Non-Destructive)*:** Soft-flag likely rejects (`FocusWarning = Out of focus`, `BlurWarning`, blurry face crops, closed eyes, severe clipping) for rapid batch review rather than silent deletion.
  * **Side-by-Side Burst Compare:** Lock 2–3 frames from a burst stack at 100% on the faces with quick objective pills (`Face Sharpness`, `f-stop`, `Shutter`, `ISO`).
* **Camera Coach / Shoot Checkup *(Offline ExifTool + Catalog Diagnostics)*:** Pure-Python, 100% local audit runnable on any folder, year, or camera model using `catalog.db` + `ExifToolService` to surface actionable habits (e.g., variable-aperture zoom parked stopped-down at high ISO, `AF-C` + `Release` priority driving `FocusWarning`, `JPEG NORMAL` vs. `FINE`, Auto-ISO ceilings causing slow shutters on faces, `Clarity != 0` save lag, `Flicker Reduction Off` indoors, stuck Exposure Compensation runs, `RollAngle` horizon tilt %, and a **Lens & Focal-Length Usage Heatmap**).
* **Optional "Export for AI Critique" / BYOK Vision Bridge *(Zero-Bloat)*:** One-click packager exporting the deterministic Shoot Checkup JSON + 6–8 smartly sampled resized JPEGs (top Best Shots, high-ISO indoor shots, blur/OOF misses) to drop into an external AI chat — or optionally send to a user-configured local Ollama VLM (`gemma3` / `qwen2.5vl`) or BYOK API — for deep semantic critique (filter glare, hood obstruction, framing) without bloating the installer.
* **Dedicated `Tools` Ribbon Tab (Maintenance, Culling & Diagnostics Hub):** Consolidate batch library-hygiene, repair, culling, metadata-rescue, and diagnostic workflows into a dedicated **`Tools`** ribbon tab (`Home | Edit | Find | Create | Tools | View`) so they stop getting scattered across `Home` submenus, `Find`, `File`, and `Library Maintenance` Smart Albums, keeping fast everyday single-photo actions (`Rotate`, `Delete`, `Tag`, `Rate`, `Flag`, `Adjust Time`, `Map`) on `Home`:
  * **Clean Up & Cull:** `Find Duplicates & Bursts`, `Cull Blurry / Technical Misses`, `Rate & Cull Mode` (with Face Loupe), `Clean Up Tags` (unused / duplicate root tags).
  * **Fix Metadata & Dates:** `Find Missing / Broken Dates` & batch date repair, `Auto-Add Geotags` (match from phone photos / `.gpx` tracks), `Reload Metadata from File`, and **Shared / WhatsApp Photo Metadata Rescue** (a guided workflow to restore stripped dates and GPS from filenames, companion photos, and nearby timestamps when someone sends a batch via WhatsApp or messaging apps).
  * **Analyze & Health:** `Shoot Checkup / Camera Coach`, `Library Health` shortcuts (Missing Files, Missing Dates, Un-geotagged, Missing Face Boxes), and **`Check for Corrupted Photos`**.
    * **Check for Corrupted Photos (On-Demand Integrity Scanner):** Folder-scoped or library-wide diagnostic scan (never run during cold boot or normal scanning) to catch damaged JPEGs that Pillow/`libjpeg-turbo` silently render as shifted halves, grey bands, or rainbow stripes:
      * *Tier 1 — Fast Header & Known-Bug Check:* Magic bytes (`SOI`/`EOI`), 0-byte or truncated files, and known deterministic writer bugs—specifically the legacy **WLPG 16.4 + Samsung Galaxy S7 (`Se=0`) `SOS` header bug** where saving face tags flips Cb/Cr AC Huffman table selectors from `0x11` to `0x10`.
      * *Tier 2 — Strict Bitstream / MCU Validation:* Strict Huffman/MCU count and `RST` marker verification (catching mid-stream entropy breaks, MCU underflow/overflow, and bit-rot with near-zero false positives).
      * *Tier 3 — Optional EXIF Thumbnail Divergence Hint:* Secondary "Suspicious" flag comparing the decoded image against an embedded IFD1 thumbnail to catch visually corrupted files that were later re-saved with valid syntax (kept advisory only so cropped photos with stale thumbnails aren't misclassified as hard errors).
      * *Actionable Results:* Group results into **Header bug (Losslessly repairable)**, **Corrupted image data**, and **Unreadable / 0-byte files**, letting users open affected items in the Gallery to compare against backups or extract intact embedded EXIF thumbnails.
    * **Deterministic Lossless Header Repair (WLPG / Samsung `SOS` Bug):** Narrow, self-verifying lossless bulk repair strictly for deterministic header bugs (starting with the 2-byte `0x10 → 0x11` `SOS` patch):
      * Dry-run patch in memory + strict decode check confirming zero `RST`/Huffman errors, paired with a Before/After preview dialog.
      * Preserves all XMP face tags/metadata and original `mtime`, backs up originals to `Original Images` (or saves fixed copies), and commits via atomic `os.replace()`.
    * **Preventive Regression Test Note:** Add a synthetic Samsung S7–style JPEG (`DRI=162`, `Se=0`, `SOS` `0x00/0x11/0x11`) regression test for `xmp_sync_worker.py` to guarantee Tier-1 XMP write-back always leaves `SOS` and scan bytes untouched.
* **RAW + JPEG Metadata Cascading:** When a RAW+JPEG pair is collapsed or stacked, cascading star ratings, Pick/Reject flags, tags, and captions to both files prevents the classic mismatch where you cull the JPEG in EPG and open the RAW in Greycard or Lightroom only to find it unrated.
* **First-Class "Develop in External Editor…" Round-Trip:** Let users register external RAW developers (Greycard, Lightroom, darktable, DxO PureRAW) with custom arguments (`{file}`), explicitly hand off the RAW file itself, and automatically pick up and stack any exported JPEG, TIFF, or DNG that lands back beside the RAW.
* **Optional Manual Stacking & Custom Auto-Stack Rules *(Opt-In)*:** Revisit manual stacking (`Stack Selected` / `Unstack` / `Set as Stack Cover`) and tunable auto-stacking time thresholds strictly as an opt-in advanced toggle in *Options → General* (right-click only, hidden by default) so it never clutters the core UI or competes with Albums.
* **Color Labels (`xmp:Label`) *(Opt-In)*:** Standard Lightroom/digiKam-compatible color labels alongside stars and Pick/Reject flags, optionally enabled in *Options* (hidden by default; renders only an unobtrusive color dot on thumbnails when active).
* **Quick Batch Crop:** Synchronized cropping workflow across a large group of images.

### Discovery & Sharing

* **"On This Day" Memories & Automatic Smart Album Examples *(Low Priority)*:** Optional showcase inside **Smart Albums** view without cluttering the main Thumbnail Grid.
* **Multi-Session `Imports` History:** Optional session-grouped history view inside **Smart Albums** browsing earlier import batches from `import_history.batch_id` beyond **Last Import**.
* **`Home` / Discover Memories View:** Optional visual hub in the Left Navigation Pane featuring *On This Day* (with a `±3` day strip), curated memory rows (*Last week*, *Revisiting Month*, trips, mood/subject moments), a reshufflable *Moments that found you* Best Shots collage, and quick links to People/Timeline/Albums/Year in Review (keeping normal folder/gallery launch as default).
* **Printable Multi-Page PDF Album / Contact Sheet Export:** Export any Trip or Album into a printable multi-page PDF booklet or contact sheet.
* **Native Windows Share Sheet (`Share…` menu):** Invoke the native Windows Share dialog to send selected photos directly to mobile devices, messaging apps, or email (note: drag-and-drop to Quick Share already shipped in `v0.48.0`).
* **Animated AVIF & APNG Playback:** Multi-frame playback in Single Image View via Pillow / `pillow-heif` frame iteration (low priority).

### Portability & Packaging

* **Portable Edition (`.zip`):** `portable.flag` / `--portable` mode storing `settings.ini`, `db/`, `addons/`, and `logs/` next to the `.exe`, published alongside the Inno Setup installer on GitHub Releases.
* **Free Open-Source Code Signing (`SignPath.io`):** Removes the Windows SmartScreen "Unknown publisher" warning and can shave seconds off Windows Defender cold-boot scanning on the installed `.exe`.
* **Winget & Scoop Package Manifests:** Submit `EssentialsPhotoGallery` to `winget` (installer) and `scoop` (once the portable `.zip` exists) for one-command installs and updates.
* **Relocatable Add-ons Folder (Options → Add-ons):** Let users choose a custom storage directory (such as a secondary SSD) for the 6 optional add-ons (InsightFace, MobileCLIP2-S2, LaMa, Depth Anything V2, RapidOCR, ExifTool), mirroring the existing relocatable database directory flow so large optional ONNX models can move off a small `C:` drive.

### Platform & Long-Term

* **AI Upscaler (Optional ONNX Add-on):** Local upscaling tool similar in spirit to Upscayl, delivered as an optional downloadable add-on.
* **GPU Acceleration (DirectML for AI Add-ons / Optional OpenCL):** Optional DirectML execution provider for ONNX add-ons and an optional OpenCL GPU path for image editing.
* **UI Localization (i18n):** `QTranslator` support for menus, ribbons, and dialogs (keeping UI strings decoupled from English `query_parser.py` phrases initially, with localized Smart Search dictionaries later).
* **Linux Support, Mac Support & Cross-Platform CI:** Guard Windows-only modules (`win32_frame.py`, `win32_dir_watcher.py`, `wpd_mtp.py`, Known Folders, Registry `Open with`) and stand up `ubuntu-latest` GitHub Actions pytest CI + WSLg visual testing.
* **Multi-Language OCR & Interactive Text Selection:** Optional CJK / Latin / Cyrillic RapidOCR packs and click-to-drag text selection overlay directly on photos in Single Image View.
* **In-App Frosted Glass Modals & Neutral Studio Grey Theme:** Lightweight in-window blurred-backdrop glass styling for centered modal dialogs (Smart Album, Quick Preview, Export, Shortcuts) plus a strictly achromatic **Neutral Studio Grey** (`R=G=B`) DAM / light-table colour scheme preset in `ThemeTokens`.
* **Fast-Launch Lite Image Viewer:** True lightweight pre-`MainWindow` standalone viewer for Explorer `"Open with"` launches (`←/→`, zoom, rotate, delete, info, and *Open in Full Gallery*) targeting sub-half-second cold open.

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
* **Automated Mid-Stream JPEG Entropy / MCU-Shift Reconstruction:** *Out of Scope.* Heuristic bitstream splicing, DC offset solving, and thumbnail-guided MCU inpainting for true mid-file corruption are too brittle to automate safely inside a general photo manager; EPG focuses on reliably **detecting** damaged files so users can restore from backups or perform manual forensic recovery on irreplaceable shots.
