<div align="center">
  <img src="resources/icons/essentials_photo_gallery.png" alt="Essentials Photo Gallery" width="96">
  <h1>Essentials Photo Gallery</h1>
  <p><strong>A fast, 100% local photo manager and editor for Windows 10 &amp; 11 — inspired by Windows Live Photo Gallery.</strong></p>

  <p>
    <a href="https://github.com/docsucram/Essentials-Photo-Gallery/releases/latest"><img src="https://img.shields.io/github/v/release/docsucram/Essentials-Photo-Gallery?label=Release&color=0078D6" alt="Latest Release"></a>
    <a href="https://github.com/docsucram/Essentials-Photo-Gallery/releases"><img src="https://img.shields.io/github/downloads/docsucram/Essentials-Photo-Gallery/total?color=green" alt="Downloads"></a>
    <a href="https://github.com/docsucram/Essentials-Photo-Gallery/stargazers"><img src="https://img.shields.io/github/stars/docsucram/Essentials-Photo-Gallery" alt="Stars"></a>
    <a href="https://github.com/docsucram/Essentials-Photo-Gallery/releases/latest"><img src="https://img.shields.io/badge/Windows-10%20%7C%2011%20(64--bit)-0078D6.svg" alt="Windows 10/11 x64"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPLv3-blue.svg" alt="License: GPL v3"></a>
  </p>

  <p>
    <strong><a href="https://github.com/docsucram/Essentials-Photo-Gallery/releases/latest">Download Windows Installer (.exe)</a></strong> ·
    <a href="https://docsucram.github.io/Essentials-Photo-Gallery/">Website</a> ·
    <a href="RELEASES.md">Release Notes</a>
  </p>
</div>

---

**Essentials Photo Gallery** is a free, open-source, 64-bit desktop photo manager for people who keep their photos in ordinary folders on their own PC.

Inspired by Microsoft's classic **Windows Live Photo Gallery (WLPG)**, it brings that familiar folder-first workflow to Windows 10 and 11—updated for large archives, modern camera and phone formats, optional offline AI search and face recognition, re-editable photo adjustments, and built-in creation tools.

<p align="center">
  <img src="docs/images/gallery_dark_masonry.jpg" alt="Main Gallery view in Dark Modern theme with Masonry layout" width="900">
</p>

| Visual Timeline View | Smart &amp; Visual AI Search |
| :---: | :---: |
| ![Visual Timeline view by decade and year](docs/images/033_timeline.jpg) | ![Smart natural-language and visual search](docs/images/semantic_v2.jpg) |

| Single Image View, Filmstrip &amp; Editor | Multi-Photo Compare Light Table |
| :---: | :---: |
| ![Single image viewer with filmstrip and zoom minimap](docs/images/016_filmstrip_and_zoom_map.jpg) | ![Multi-Photo Compare Mode](docs/images/release-0.12.0/compare-mode.jpg) |

| Interactive World Map | Light Aero Theme &amp; Mosaic Layout |
| :---: | :---: |
| ![Interactive World Map with photo clusters](docs/images/release-0.10.0/world-map-clusters.jpg) | ![Gallery view in Light Aero theme with Mosaic layout](docs/images/gallery_light_mosaic.jpg) |

---

## Download

Download the standalone 64-bit Windows installer (`EssentialsPhotoGallery_Setup_x64.exe`) from **[GitHub Releases](https://github.com/docsucram/Essentials-Photo-Gallery/releases/latest)**—no Python or extra runtime required. See [RELEASES.md](RELEASES.md) for the full release history.

> **Safe to try on an existing library:** Writing tags, ratings, or faces back into your photo files is **off by default**. Everything stays in the local catalog until you choose to enable file write-back, and image edits automatically back up the untouched original.

> **Windows SmartScreen note:** Because this is an independent open-source project without a paid code-signing certificate, Windows SmartScreen may show an *"Unknown publisher"* warning on first run. Click **More info → Run anyway** to install.

---

## Why Essentials Photo Gallery?

- **100% local and folder-first:** No cloud account, no subscription, and no copying your photos into a locked database. Point it at your existing folders and your files stay right where they are—with built-in protection so OneDrive cloud-only files are never downloaded automatically.
- **Built for large libraries:** Native 64-bit architecture with virtualised scrolling and a fast local catalog, designed to stay responsive across collections of 500,000+ photos and videos.
- **Optional offline AI—no forced bloat:** Keep the app lean, or download only the local add-ons you want (**Face Recognition**, **Visual Semantic Search**, **AI Object Eraser**, **Text-in-Photo OCR**, and **ExifTool**) from **File → Options → Add-ons**. Everything runs on your own machine.
- **Familiar, customizable interface:** Classic Ribbon, Navigation, and Info panes updated with **4 themes** (*Light Aero*, *Light Modern*, *Dark Studio*, *Dark Modern*), **3 icon packs**, and **4 gallery layouts** (*Grid*, *Tiles*, *Mosaic*, *Masonry*).
- **Open standards & cross-app compatibility:** Reads and (when write-back is enabled) writes standard **EXIF, XMP, and MWG face-region metadata** compatible with **Windows Live Photo Gallery**, **Adobe Lightroom Classic / Bridge**, **digiKam**, **XnView MP**, **ACDSee**, and **Windows File Explorer**—preserving third-party develop settings (`crs:*`, darktable history) and distinct titles (`dc:title`), reading both `photo.xmp` and `photo.ext.xmp` sidecars, and auto-importing `.picasa.ini` albums, stars, captions, and faces from **Google Picasa**.

---

## Features

### Organise &amp; Browse
- **Folders, Albums, Image Basket &amp; Smart Albums:** Browse your folder tree with subfolder support, drag-and-drop move/copy, static **Albums**, a collapsible **Image Basket** (`Shift+B`) for cross-folder shortlists, and live rule-based **Smart Albums** across 23+ criteria (people, places, dates, tags, camera/lens/EXIF, file type, colour, and optional AI subjects).
- **Visual Timeline &amp; Trips:** Click **Date taken** to browse your archive visually by decade, year, and month with clickable 365-day activity heatmaps, or group your library automatically into **Trips &amp; Events** and save any trip as an album in one click.
- **Tags, Ratings, Stacks &amp; Best Shots:** Organise with nested hierarchical tags, stars, Pick/Reject flags, favourites, automatic burst and RAW+JPEG stacks, or one-click **Best Shots (Highlights)** to surface your sharpest, highest-rated keepers in any folder or search.
- **Folder Manager, Portable Drives &amp; Private Folders:** Control per-folder scanning (*Scan Always*, *Scan Once*, *Exclude*) and per-folder AI indexing (*Faces*, *OCR*, *AI*), automatically reconnect USB drives that change drive letters (or browse cached previews offline and use **Relink / Locate Folder**), and hide sensitive folders behind a PIN or Windows Hello lock.

### Search &amp; Discover
- **Search Everything:** Type plain-English queries like `monkey or butterfly in thailand <2010`, `best shots 2025`, `Fujifilm X-S20`, or `Alex NOT Ava`. Searches across captions, filenames, nested tags, people, cameras, lenses, film profiles, dates, locations, text inside photos (OCR), and optional visual AI—and saves any search as a Smart Album.
- **Calendar Density Heatmap:** Filter by date from a single **Find → Date taken** popover featuring quick presets (*Today*, *Last 30 days*, *On This Day*), a shaded **Days** calendar (`Shift+Click` for custom ranges), *Any year* month filters (e.g. all Julys), and year grids.
- **Facial Recognition &amp; People:** Detect and group faces offline, browse a smooth **People Directory**, review matches quickly in **Batch People Tag**, and clean up double-tagged outliers.
- **Interactive World Map &amp; Places:** Explore geotagged photos on a clustered map with offline tile caching, browse by **Country → State → City** via a built-in offline gazetteer (275,000+ places and 48,000+ landmarks), or auto-geotag camera photos from phone shots or GPX tracks.

### Edit &amp; Create
- **Re-Editable Non-Destructive Adjustments:** Quick Auto Adjust, **Fine Tune** (exposure, colour, tone curve, HSL, film looks, `.cube` 3D LUTs, and automatic Subject/Background/Sky masks), **Crop, Straighten &amp; Guided Upright** perspective correction, **Hold-to-Compare (`B`)** &amp; **Split View (`Y`)**, and cross-session **Copy / Paste Edits**. Parametric edits reload from your untouched original when you return to edit, avoiding repeat JPEG recompression.
- **Retouching, Depth &amp; Markup:** **Spot Fix** (blemish heal, `Shift+Drag` line healing, Red Eye, optional AI Object Eraser), **Depth &amp; Light** (portrait bokeh, interactive 3D relighting, one-click subject cutout / background removal), and vector **Markup** (16 stickers, 12 shapes, text, numbered step badges, EXIF/watermark stamps, and privacy blur).
- **Create Studio:** Build **Photo Collages**, stitch **Panoramas**, swap expressions in group shots with **Photo Fuse**, create **Colour Pop** edits and **3D Cinematic** motion clips, print contact sheets, or turn any year into an animated **Year in Review** story with optional local background music and `.mp4` video or offline `.html` exports.

### Cull, Clean Up &amp; Import
- **Fast Culling &amp; Multi-Photo Compare:** Flick through photos with borderless **Spacebar Quick Preview**, `Z`/`X`/`F` Pick/Reject/Favourite shortcuts, a resizable viewer filmstrip, zoom minimap, camera autofocus-point overlay (`A`), and 2-to-4-pane **Compare Mode** with synchronized pan/zoom and wipe slider.
- **Duplicate Finder &amp; Clutter Filtering:** Reclaim disk space with the **Duplicate &amp; Burst Finder**, locate matching shots with **Find Similar Photos**, and filter or hide **Docs &amp; Screenshots**.
- **Format Support, `"Open with"` &amp; Import Workspace:** Handles everyday photos, modern HEIC/AVIF/JXL, major Camera RAW formats (with fast embedded preview browsing and automatic full-detail zoom), Apple Live Photos, Android Motion Photos, and video playback (including frame capture). Open external files via Windows **"Open with"** without cluttering your catalog, or bring in photos through the full-window **Import Workspace** from USB cameras, phones, SD cards, and cloud sync folders (OneDrive, Dropbox, Google Drive, iCloud Photos) with persistent duplicate history, RAW+JPEG pairing, and custom folder/filename presets.

---

## Supported Formats

| Category | Formats |
| :--- | :--- |
| **Photos &amp; Motion** | `JPG`/`JPEG`/`JFIF`, `PNG`, `BMP`, `TIFF`, `WebP` (static &amp; animated), `GIF`, `ICO`, **Apple Live Photos**, **Android Motion Photos** |
| **Next-Gen &amp; Wide-Gamut** | `HEIC`, `HEIF`, `HIF`, `AVIF`, `JPEG XL (.jxl)` with colour profile management, `JPEG XR (.jxr, .wdp, .hdp)` (read-only viewing via Windows WIC, including Windows 11 HDR screenshots) |
| **Camera RAW** | `CR2`, `CR3`, `CRW`, `NEF`, `NRW`, `ARW`, `SR2`, `SRF`, `RAF`, `DNG`, `ORF`, `ORI`, `RW2`, `RWL`, `GPR`, `PEF`, `SRW`, `MRW`, `X3F`, `3FR` |
| **Videos** | `MP4`, `MOV`, `M4V`, `MKV`, `AVI`, `WMV`, `FLV`, `WebM`, `3GP`, `3G2`, `TS`, `MTS`, `M2TS`, `MPG`, `MPEG`, `ASF`, `MOD` |

---

## Privacy, Backups &amp; Data Ownership

- **Local catalog, relocatable storage:** Your catalog (`catalog.db`) and cached thumbnails (`thumbnails.db`) live in `%LOCALAPPDATA%\EssentialsPhotoGallery\db\` and can be moved to another drive or backed up automatically on a schedule in **Options → Database**. There is no telemetry; the only optional network check is a configurable GitHub Releases update check (can be disabled in **Options → General**).
- **Catalog-only Safe Mode &amp; clean XMP write-back:** Metadata changes stay strictly in the local catalog unless you turn on **Write metadata to files**. When enabled, ratings, captions, nested keywords, GPS, capture dates, and confirmed MWG face regions embed in-file for JPEG, PNG, and WebP (and HEIC/AVIF/JXL, TIFF, DNG, and MP4/MOV when ExifTool is installed) while preserving third-party Lightroom/darktable fields and distinct `dc:title` values. Camera RAW `.xmp` sidecars remain strictly opt-in (defaulting to standard `photo.xmp` and updating existing `photo.xmp` or `photo.ext.xmp` sidecars in place). Static Albums, Smart Albums, Pick/Reject flags, AI search indexes, and re-editable edit sliders always stay in the local catalog. See the full [Privacy &amp; Data Ownership guide](https://docsucram.github.io/Essentials-Photo-Gallery/privacy/).
- **Centralized Original Backups:** Before saving image edits, untouched originals are backed up automatically into a single **Original Images** folder alongside your database—keeping your photo folders clean for OneDrive or NAS sync while letting you **Revert to original** anytime (an opt-in per-folder `.OriginalFiles` mode is also available in **Options → Save &amp; Originals**).
- **OneDrive Files On-Demand safe:** Cloud-only placeholder files are never opened by background scanners, thumbnailers, OCR, face detection, or duplicate hashing.

---

## Uninstall &amp; Clean Up

Uninstalling Essentials Photo Gallery (or removing its catalog) **never deletes your photos or videos**.

1. Open **Windows Settings → Apps → Installed apps**, find **Essentials Photo Gallery**, and select **Uninstall**.
2. *(Optional)* To also remove the local catalog, thumbnail cache, logs, and optional downloaded add-ons:
   ```powershell
   Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$env:LOCALAPPDATA\EssentialsPhotoGallery"
   ```

---

## Running from Source

Requires **Python 3.11–3.13 (64-bit)** on Windows 10 or 11.

```powershell
git clone https://github.com/docsucram/Essentials-Photo-Gallery.git
cd Essentials-Photo-Gallery
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Official installers build automatically via GitHub Actions when a release tag is pushed. For optional local debugging (installer requires [Inno Setup 6](https://jrsoftware.org/isinfo.php)), `1_build_exe.bat`, `2_test_exe.bat`, and `3_build_installer.bat` are also included. Technical architecture and 500k-photo scale benchmarks are documented in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

---

## Built With &amp; Acknowledgements

Essentials Photo Gallery builds on open-source libraries and research:

| Project | Role |
| :--- | :--- |
| [PySide6 / Qt 6](https://doc.qt.io/qtforpython-6/) | Native 64-bit desktop interface and graphics views |
| [SQLite](https://www.sqlite.org/) | Local catalog, full-text search (FTS5), and spatial map index (R*Tree) |
| [OpenCV](https://opencv.org/) &amp; [NumPy](https://numpy.org/) | 32-bit image adjustments, panorama stitching, and similarity scoring |
| [Pillow](https://python-pillow.org/), [pillow-heif](https://github.com/bigcat88/pillow_heif), [pillow-jxl-plugin](https://github.com/Isotr0py/pillow-jxl-plugin) &amp; [rawpy / LibRaw](https://www.libraw.org/) | Image, next-gen codec, and Camera RAW decoding |
| [ONNX Runtime](https://onnxruntime.ai/) | Local offline inference for optional AI add-ons |
| [InsightFace](https://github.com/deepinsight/insightface) | Optional local face detection and recognition |
| [Apple MobileCLIP2](https://github.com/apple/ml-mobileclip) | Optional local visual semantic search |
| [LaMa](https://github.com/advimman/lama) &amp; [RapidOCR](https://github.com/RapidAI/RapidOCR) | Optional local object removal and text-in-photo OCR |
| [ExifTool](https://exiftool.org/) | Optional enthusiast camera metadata and expanded in-file write-back |
| [Leaflet](https://leafletjs.com/) &amp; [GeoNames](https://www.geonames.org/) | Interactive world map and offline places gazetteer |

---

## License

Released under the [GNU General Public License v3.0 (GPLv3)](LICENSE).
