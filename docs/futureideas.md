# Future Ideas & Architectural Roadmap

This document tracks **genuinely unbuilt future enhancements** for **Essentials Photo Gallery**, maintaining the classic Windows Live Photo Gallery (WLPG) ease-of-use, clean UI, and speed while expanding optional local AI, heritage migration, and enthusiast editing capabilities.

> **Graduated Features:** Completed initiatives—including recent milestones **v0.39.0** (Gallery-mode Quick Adjustments & live hover previews, unified 15-look Curated Film Looks catalog, custom user edit presets, Single Person Masonry & Face Crops reliability, People Directory 4-theme polish, larger secondary-view zoom, QAT menu updates, and unified `EssentialsPhotoGallery` settings/AppData migration) and **v0.38.0** (photo-first Duplicate & Burst Finder overhaul with virtualized Side-by-Side and Grid views, redesigned Smart Album Builder with rolling relative dates & view defaults, collapsed-ribbon flyouts, consistent Date Taken filtering, and USB MTP/PTP camera import hardening)—are documented in [`RELEASES.md`](../RELEASES.md), [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), and [`docs/editing_engine.md`](editing_engine.md).

---

## Near-Term Roadmap Candidates

* **GitHub Pages Showcase & Technical Blog:** Publish a zero-build static site from `docs/` (`docs/index.html`, `docs/.nojekyll`, `docs/blog/`) at `https://docsucram.github.io/Essentials-Photo-Gallery/` while keeping `docs/` excluded from `photogallery.spec`.
* **Relocate Root Folder / Drive Letter Remap:** One-click path remapping (`D:\Photos` → `E:\Photos`) in Folder Manager for drive upgrades, NAS moves, and portable USB drives.
* **Portable Edition (`.zip`):** `portable.flag` / `--portable` mode storing `settings.ini`, `db/`, `addons/`, and `logs/` next to the `.exe`, published alongside the Inno Setup installer on GitHub Releases.
* **Free Open-Source Code Signing (`SignPath.io`):** Removes the Windows SmartScreen "Unknown publisher" warning and can shave seconds off Windows Defender cold-boot scanning on the installed `.exe`.
* **Winget & Scoop Package Manifests:** Submit `EssentialsPhotoGallery` to `winget` (installer) and `scoop` (once the portable `.zip` exists) for one-command installs and updates.
* **Metadata Quality / "Fix My Library" Filters:** Quick maintenance views for *Ungeotagged Photos*, *Untagged People*, and *Offline / Missing Files*.

---

## Longer-Term / Unscheduled Ideas

* **Rework Import:** Significant rework of the import workflow with all-image preview, duplicate detection, and a more modern Lightroom-style import layout.
* **Year in Review Enhancements:** Additional slide templates, highlights curation, and Google Photos–inspired storytelling touches.
* **Quick Batch Crop:** Synchronized cropping workflow across a large group of images.
* **AI Upscaler (Optional ONNX Add-on):** Local upscaling tool similar in spirit to Upscayl, delivered as an optional downloadable add-on.
* **GPU Acceleration (DirectML for AI Add-ons / Optional OpenCL):** Optional DirectML execution provider for ONNX add-ons and an optional OpenCL GPU path for image editing.
* **Multi-Language OCR & Interactive Text Selection:** Optional CJK / Latin / Cyrillic RapidOCR packs and click-to-drag text selection overlay directly on photos in Single Image View.
* **Basic Video Clipping (Lossless Trim):** Simple `In` / `Out` trim handles on the video seek bar saving a lossless trimmed copy via optional `ffmpeg -c copy`.
* **Portable Offline HTML Album / Contact Sheet Export:** Export any Trip or Album into a self-contained offline HTML folder or printable multi-page PDF booklet.
* **UI Localization (i18n):** `QTranslator` support for menus, ribbons, and dialogs (keeping UI strings decoupled from English `query_parser.py` phrases initially, with localized Smart Search dictionaries later).
* **Linux Support & Cross-Platform CI:** Guard Windows-only modules (`win32_frame.py`, `win32_dir_watcher.py`, `wpd_mtp.py`, Known Folders, Registry `Open with`) and stand up `ubuntu-latest` GitHub Actions pytest CI + WSLg visual testing.
* **"On This Day" Memories & Automatic Smart Album Examples *(Low Priority)*:** Optional showcase inside **Smart Albums** view without cluttering the main Thumbnail Grid.
* **Ultra HDR (Gain Map JPEG) Preservation & Badge:** Detect ISO 21496-1 / Ultra HDR gain maps, show a subtle HDR badge, ensure XMP write-back preserves MPF offsets safely, and warn before SDR-flattening edits.
* **Animated AVIF & APNG Playback:** Multi-frame playback in Single Image View via Pillow / `pillow-heif` frame iteration (low priority).
* **Color Labels (`xmp:Label`):** Standard Lightroom/digiKam-compatible color labels alongside stars and Pick/Reject flags, if culling workflows ever call for them.

### Maintenance / Performance Backlog

* **`media_viewer.py` Modular Split Part 2:** Extract `viewer_markup_controller.py` and `viewer_face_tagging.py` to bring `media_viewer.py` well under 9,000 LOC.
* **Ribbon Split Part 2 (Lazy Contextual Tabs):** Lazy-build the 7 hidden contextual ribbon tabs to trim another ~300–500 ms off startup.

---

## Removed / Rethink

The following previously proposed ideas have been **removed or placed on hold for rethinking** to keep Essentials Photo Gallery fast, clean, and easy to understand:

* **Info Pane Suggested AI Subject Tags:** *Removed / Rethink.* Surfacing automatic AI tag suggestions inside the Info dock adds unnecessary clutter when Smart Search and the 70-concept AI Subjects catalog (`MobileCLIP2-S2`) already find subjects directly without per-photo accept/dismiss noise.
* **4th AI Conceptual Similarity Mode inside `Find Duplicates`:** *Removed.* Putting conceptual/semantic similarity inside Duplicate Finder confuses "exact/burst duplicates to delete" with "similar-looking scenes to explore." Instead, `Find Duplicates` stays focused on fast cached `media_signatures` + sharpness-aware keeper picking, while `Find Similar` (right-click) transparently blends `MobileCLIP2-S2` semantic embeddings behind the scenes.
* **Manual Stack Creation UI:** *Removed.* Previously prototyped and removed because it added extra dropdown complexity and overlapped confusingly with Albums.
* **RAW Display Preference:** *Retired.* Automatic 100%+ RAW zoom demosaicing (`raw_zoom_helper.py`) now upgrades soft embedded camera previews to full sensor demosaic on demand with zero UI clutter.
* **Semantic Masking Phase 2 (`MobileSAM` / `EdgeSAM` + `sam3_presets.bin`):** *Removed / Rethink.* Heavy model footprint and complex Lightroom-style masking UX that goes beyond WLPG's clean, approachable editing philosophy.
* **Portable `.epgbackup` Catalog Bundles:** *Removed / Rethink.* High maintenance and path-remapping edge-case complexity relative to standard folder/sidecar backup workflows.
* **Customizable Status Bar / Info Pane Field Reordering:** *Removed / Rethink.* Unnecessary settings bloat; sensible built-in defaults keep the UI consistent and uncluttered.
* **Zero-Shot Auto-Tagging (`concept_presets.bin`):** *Superseded.* Covered by `subject_catalog.py` (expand concepts there rather than maintaining a second preset system).
* **Quick Social Share / Upload (Instagram / Facebook):** *Removed.* Cloud OAuth and API maintenance conflict with the 100% local offline philosophy (an offline social aspect-ratio preset in Export / Resize is a cleaner fit).
* **Microsoft Ribbon `Alt` KeyTips:** *Removed / Rethink.* High overlay complexity across dynamic ribbons compared to fast single-key shortcuts (`C`, `Space`, `Z`, `X`, `F1`, `Alt+1..9`).
* **Photo Fuse Boundary Fill (`LaMa`):** *Removed.* Generative fill along outer edges of group portraits risks uncanny faces/limbs compared to clean auto-cropping.
* **Map Polygon Geofencing & KML Track Import:** *Removed / Rethink.* `.gpx` matching and rectangular `View area in grid` already cover the vast majority of travel workflows.
* **Beat-Synced Slideshow Music & MP4 Export:** *Removed.* Audio muxing (`ffmpeg`), licensing, and beat-detection maintenance outweigh the niche benefit.
