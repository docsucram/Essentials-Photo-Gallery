# Future Ideas & Architectural Roadmap

This document tracks **genuinely unbuilt future enhancements** for **Essentials Photo Gallery**, maintaining the classic Windows Live Photo Gallery (WLPG) ease-of-use, clean UI, and speed while expanding optional local AI, heritage migration, and enthusiast editing capabilities.

> **Graduated Features:** Completed initiatives—including **v0.25.0-dev (✨ Smart Hybrid Natural-Language Search with Interactive Disambiguation Strip & Async Stage 1 Execution, MobileCLIP2-S2 Semantic Engine Upgrade with Model-Calibrated Scoring & Prompt Templating, Unified Global Tooltip Filter & QSS Cleanup, Navigation Pane Folder Drag-and-Drop & Context Paste, and Video 5s Skip Shortcuts)**, **v0.24.0 (View Ribbon `Theme ▾` + Icon Pack Switcher, Batch People Tag Outlier Filter Strip & `IoU ≥ 0.70` Auto-Clean Overlapping Duplicates + `Already in photo` Tag Indicator, Expanded 64-Concept + Custom AI Subject Catalog with `Group by category` Nav Hierarchy & Customize Dialog, Zero-AI `Docs & Screenshots` Detection across Quick Filter / Media Type / Smart Albums, Deferred Heavy Startup Hooks, Stack-Aware Photo Counts, and Navigation Pane `F2` Rename / Folder Drag-and-Drop / Context Paste / Drag Badges)**, **v0.21.0 (4th `Dark Modern` Theme with Fluent Dark Ribbon & Live Onboarding Preview + Automatic Icon Pairing, Single-Controller Hover Preview for GIF/WebP/Video, WLPG Instant `"Loading..."` Startup Shell, `ThemeTokens` Chrome Grammar & QSS Consolidation Part 1, `wlpg_icons.py` / `xmp_parser.py` / `media_metadata.py` Extractions, `create_studio_dialogs.py` Retirement, and Automated AST Architecture Boundary Ratchet)**, **v0.20.1 (Windows Known Folder / OneDrive `Pictures` Detection & View Ribbon 150% DPI Zero-Overlap Compaction)**, **v0.20.0 (3-Step First-Run Setup Wizard + Options Re-Run, Compact `Camera & EXIF` & 10-Swatch `Colour` Filtering + `Group by` ISO / Aperture / Focal Length / Colour, Smart Albums EXIF Fields with Dual-Handle Photographer-Stop Range Sliders, Copy / Paste Edit Adjustments `Ctrl+Shift+C`/`Ctrl+Shift+V` with Selective Group Paste, Redesigned `UnsavedChangesDialog`, and WLPG Geometric Group Chevrons)**, **v0.19.0 (Contextual Markup Studio Ribbon + Canva-Style Text Size Stepper, Spot Fix `Shift+Drag` Line Healing & Unified `B` Hold-to-Compare, Contextual 5-Group `Crop` Ribbon with Live Vertical/Horizontal Perspective & Configurable 7-Toggle `Auto adjust ▾`, Relocatable DB/Cache Migration + Offline Recovery + `PRAGMA quick_check(1)`, Shared Resumable SHA-256 Add-on Downloader, Content-Sniffed Image Decode Fallback, Configurable Startup Auto-Update Check + Bundled Release Notes, Lightroom `Z`/`X` Pick/Reject Culling Shortcuts, and Plain-English Options UX Overhaul)**, **v0.18.0 (Scoped / Incremental Nav Refresh, Startup Stall Fixes `~14.2 s → ~3.2 s`, `media_signatures` Reuse + Sharpness Tie-Breaker in Duplicate Finder, Non-Blocking Progressive NumPy-Vectorized Semantic-Blended `Find Similar`, Semantic Subject / Natural-Language Rules in Smart Albums, Priority 1–3 SQL/Cache Optimizations, Mosaic Flag Squircles & 3 Default-Off Monochrome Tag Badges, Always-On Favourites, Unified Image Right-Click Menu & Compare Ribbon AF Focus Points, 2-Column Manage Tags Shortcuts & Delete Tag, Geotag Hover/Copy & Compact Folder Path, Video Frame Capture, Stack-Aware Delete/Move/Rename, Upgraded Key-Aware Auto Exposure & Neutral-Lab Auto Color, Fine Tune Look Profiles + `.cube` 3D LUT Importer, and Map View Coalesced Cluster Thumbnails)**, **v0.17.0 (Thumbnail-Time Visual Signatures `media_signatures` + Undoable Hardened Auto-Stacking, 4-Mode Photo Layout Engine `Grid`/`Tiles`/`Mosaic`/`Masonry`, Optional `Cameras` & `Subjects` Nav Sections, `F1` Keyboard Shortcuts Modal + `Alt+1..9` Quick-Tag Hotkeys, and Optional `MobileCLIP-S1` ONNX `SemanticVectorRepository` + FTS5 RRF Search)**, **v0.16.0 World Map View Speed Overhaul, P2 Grid/RAW/Background Perf, Photographer Culling Toolkit (Zoom Minimap, Batch Rename `F2`, Borderless Fullscreen Spacebar Quick Preview + `Shift+Rating/Flag/Fav` Auto-Advance, Camera AF Area Overlay, Animated Filmstrip with Attached Pull-Tab), Photo Favourites (`is_favourite`) & Tri-State Pick/Reject Flags, Auto-Detecting Google Picasa Importer, Apple Live Photos & Android Motion Photos, Offline Drive/NAS Browsing (`volume_offline`), and Duplicate Preferred Folder Priority**, **v0.14.0 (Metadata Merge on Duplicate Cleanup via Duplicates Ribbon `Metadata` Merge Mode)**, **Depth & Light 2.0**, **UI Theme Architecture Consolidation**, **Visual Similarity Search (`Find Similar`)**, **Companion Phone GPS Matching & GPX Interpolation**, **Fine Tune Two-Tier `Basic | Advanced` Mode**, **Phase 1 Regional Masking (`Whole | Subject | Bg | Sky`)**, SQLite FTS5 RapidOCR search, Per-Folder Scan & Privacy Controls with PBKDF2 PIN lock, and Unified `LaMa` ONNX Generative Inpainting—have been graduated into [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), [`RELEASES.md`](../RELEASES.md), and [`docs/editing_engine.md`](editing_engine.md).

---

## Planned for v0.25.0
* **Docs & Screenshots Classifier v2 (Thumbnail Pixel Heuristics + Optional CLIP Boost):**
  * **Layer 2 (Zero-AI Thumbnail Pixel Score, `~0.2 ms`/image):** Compute a compact `doc_screen_score` inside `media_signatures` from flat-region/dominant-bin coverage, bright low-chroma paper ratio, and axis-aligned horizontal/vertical UI edge bias so EXIF-stripped screenshots and receipts shared over messaging apps are caught reliably without picking up normal family photos.
  * **Layer 3 (Optional `MobileCLIP2-S2` Boost):** Optionally union high-confidence `documents`, `screenshots`, and `receipts` CLIP matches when installed so even camera photos of paper receipts/documents with full EXIF are included.

---

## Planned for v0.26.0

* **Cold-Start Follow-Up (Lazy Secondary Views):** Lazy-instantiate `SingleMediaViewer`, `AlbumsView`, `PeopleDirectoryView`, `BatchPeopleView`, `DuplicateFinderView`, and `CompareView` (matching `_ensure_map_view()`), keeping `src/ui/media_viewer.py` and `src/imaging/opencv_engine.py` out of initial boot until needed — an especially strong cold-disk win on older laptops.

* **Info Pane Suggested AI Subject Tags:** Surface top-scoring `MobileCLIP-S1` concept hits inside the right Info dock as one-click **Suggested Subject Tags** (`Accept ✓ / Dismiss ✕`) when viewing an untagged photo.

---

## Longer-Term / Unscheduled Ideas

* **Side-by-Side Split-Curtain Compare (`Fine Tune` & `Crop`):** Optional draggable before/after divider line on canvas alongside Hold-to-Compare (`B`) for fine tonal or keystone comparisons.

* **Guided Upright Perspective (4-Line Helper):** Click-drag two vertical or horizontal reference lines directly on a photo inside the contextual `Crop` tab to solve exact keystone angles when scenes confuse automatic edge detection.

* **RAW Display Preference:** Configurable RAW display mode (*Embedded Preview* vs. *Full Demosaic* vs. *Paired JPEG*).

* **Multi-Language OCR & Interactive Text Selection:** Optional CJK / Latin / Cyrillic RapidOCR packs and click-to-copy text bounding box overlay in Single Image View.

* **Visual Calendar Density Heatmap:** Optional GitHub-style activity heatmap inside the **Date Taken** navigation panel.

* **"On This Day" Memories & Automatic Smart Album Examples *(Low Priority)*:** Optional future enhancement inside the **Smart Albums** view rather than cluttering the main Thumbnail Grid.

---

## Removed / Rethink

The following previously proposed ideas have been **removed or placed on hold for rethinking** to keep Essentials Photo Gallery fast, clean, and easy to understand:

* **4th AI Conceptual Similarity Mode inside `Find Duplicates`:** *Removed.* Putting conceptual/semantic similarity inside Duplicate Finder confuses "exact/burst duplicates to delete" with "similar-looking scenes to explore." Instead, `Find Duplicates` stays focused on fast cached `media_signatures` + sharpness-aware keeper picking, while `Find Similar` (right-click) transparently blends MobileCLIP-S1 semantic embeddings behind the scenes.
* **Manual Stack Creation UI:** *Removed.* Previously prototyped and removed because it added extra dropdown complexity and overlapped confusingly with Albums.
* **Semantic Masking Phase 2 (`MobileSAM` / `EdgeSAM` + `sam3_presets.bin`):** *Removed / Rethink.* Heavy model footprint and complex Lightroom-style masking UX that goes beyond WLPG's clean, approachable editing philosophy.
* **Portable `.epgbackup` Catalog Bundles:** *Removed / Rethink.* High maintenance and path-remapping edge-case complexity relative to standard folder/sidecar backup workflows.
* **Customizable Status Bar / Info Pane Field Reordering:** *Removed / Rethink.* Unnecessary settings bloat; sensible built-in defaults keep the UI consistent and uncluttered.
* **Zero-Shot Auto-Tagging (`concept_presets.bin`):** *Superseded.* Covered by v0.24.0's 64-concept + custom `subject_catalog.py` (expand concepts there rather than maintaining a second preset system).
* **Quick Social Share / Upload (Instagram / Facebook):** *Removed.* Cloud OAuth and API maintenance conflict with the 100% local offline philosophy (an offline social aspect-ratio preset in Export / Resize is a cleaner fit).
* **Microsoft Ribbon `Alt` KeyTips:** *Removed / Rethink.* High overlay complexity across dynamic ribbons compared to fast single-key shortcuts (`C`, `Space`, `Z`, `X`, `F1`, `Alt+1..9`).
* **Photo Fuse Boundary Fill (`LaMa`):** *Removed.* Generative fill along outer edges of group portraits risks uncanny faces/limbs compared to clean auto-cropping.
* **Map Polygon Geofencing & KML Track Import:** *Removed / Rethink.* `.gpx` matching and rectangular `View area in grid` already cover the vast majority of travel workflows.
* **Beat-Synced Slideshow Music & MP4 Export:** *Removed.* Audio muxing (`ffmpeg`), licensing, and beat-detection maintenance outweigh the niche benefit.
