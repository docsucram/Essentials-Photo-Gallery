<div align="center">
  <img src="resources/icons/essentials_photo_gallery.png" alt="Essentials Photo Gallery" width="96">
  <h1>Essentials Photo Gallery</h1>
  <p><strong>A fast, 100% local photo manager and editor for Windows 10 &amp; 11, inspired by Windows Live Photo Gallery.</strong></p>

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
    <a href="https://docsucram.github.io/Essentials-Photo-Gallery/blog/">Guides</a> ·
    <a href="RELEASES.md">Release Notes</a> ·
    <a href="https://github.com/docsucram/Essentials-Photo-Gallery/issues">Issues</a>
  </p>
</div>

---

**Essentials Photo Gallery** is a free, open-source, 64-bit photo manager for people who keep their photos in ordinary folders on their own Windows PC.

Inspired by **Windows Live Photo Gallery (WLPG)** and **Google Picasa**, it brings that straightforward folder-first workflow to Windows 10 and 11 with modern format support, built-in editing, and search that actually works on decades of photos. Even if you never tagged a shot, optional offline AI search lets you find almost anything in seconds by describing what is in the picture, alongside people, places, dates, cameras, and text inside images, all running locally on your own machine.

<p align="center">
  <img src="docs/images/gallery_dark_masonry.jpg" alt="Main Gallery view in Dark Modern theme with Masonry layout" width="900">
</p>

---

## Download

Download the standalone 64-bit Windows installer (`EssentialsPhotoGallery_Setup_x64.exe`) from **[GitHub Releases](https://github.com/docsucram/Essentials-Photo-Gallery/releases/latest)**. No Python or extra runtime is required. See [RELEASES.md](RELEASES.md) for the full release history.

> **Safe to try on an existing library:** Writing tags, ratings, or faces back into your photo files is **off by default**. Everything stays in the local catalog until you choose to enable file write-back, and saving an edited photo automatically backs up the untouched original.

> **Windows SmartScreen note:** Because this is an independent open-source project without a paid code-signing certificate, Windows SmartScreen may show an *"Unknown publisher"* warning on first run. Click **More info → Run anyway** to install.

---

## Why Essentials Photo Gallery?

- **100% local and folder-first:** No cloud account, no subscription, and no copying your photos into a locked database. Point it at your existing folders and your files stay where they are. Cloud-only OneDrive placeholders are skipped automatically so browsing never triggers surprise downloads.
- **Built for huge libraries:** Native 64-bit architecture with virtualised scrolling and a fast local SQLite catalog, built to stay responsive across collections of 500,000+ photos and videos.
- **Optional offline AI, with zero forced bloat:** Keep the base app lean, or download only the local add-ons you want (**Face Recognition**, **Visual Semantic Search**, **AI Object Eraser**, **AI Depth Map**, **Text-in-Photo OCR**, and **ExifTool**) from **File → Options → Add-ons**. Everything runs offline on your PC.
- **Familiar, customisable interface:** Classic Ribbon, Navigation, and Information panes updated with **4 themes** (*Light Aero*, *Light Modern*, *Dark Studio*, *Dark Modern*), **3 icon packs**, and **4 gallery layouts** (*Grid*, *Tiles*, *Mosaic*, *Masonry*).
- **Works alongside your other photo apps:** Reads and writes standard EXIF, XMP, and face-region metadata compatible with **Windows Live Photo Gallery**, **Adobe Lightroom Classic / Bridge**, **darktable**, **digiKam**, **XnView MP**, **ACDSee**, and **Windows File Explorer**, while preserving third-party develop settings and automatically importing albums, stars, captions, and faces from **Google Picasa**.

---

## Screenshots

### Visual Timeline View
<p align="center">
  <img src="docs/images/033_timeline.jpg" alt="Visual Timeline view by decade and year" width="860">
</p>

### Smart &amp; Local AI Search
<p align="center">
  <img src="docs/images/semantic_v2.jpg" alt="Smart natural-language and visual search" width="860">
</p>

### Single Image View, Filmstrip &amp; Editor
<p align="center">
  <img src="docs/images/016_filmstrip_and_zoom_map.jpg" alt="Single image viewer with filmstrip and zoom minimap" width="860">
</p>

<details>
<summary>More screenshots (Compare Mode, World Map &amp; Light Aero theme)</summary>

### Multi-Photo Compare Light Table
<p align="center">
  <img src="docs/images/release-0.12.0/compare-mode.jpg" alt="Multi-Photo Compare Mode" width="860">
</p>

### Interactive World Map
<p align="center">
  <img src="docs/images/release-0.10.0/world-map-clusters.jpg" alt="Interactive World Map with photo clusters" width="860">
</p>

### Light Aero Theme &amp; Mosaic Layout
<p align="center">
  <img src="docs/images/gallery_light_mosaic.jpg" alt="Gallery view in Light Aero theme with Mosaic layout" width="860">
</p>

</details>

---

## Features

### Search &amp; Discover
- **Find almost anything in plain English:** Type queries like `monkey or butterfly in thailand <2010`, `best shots 2025`, `Fujifilm X-S20`, or `Alex NOT Ava`. Searches across captions, filenames, folders, nested tags, people, cameras, lenses, film profiles, dates, locations, text inside photos (OCR), and optional offline visual AI. Clickable filter chips show how your query was understood, and any search can be saved as a Smart Album.
- **Visual Browsers &amp; Calendar Heatmap:** Browse visually with cover cards for **Timeline** (by decade, year, and month with 365-day activity heatmaps), **Places**, **Cameras**, **Subjects** (100 built-in AI topics), **Albums**, and **People**. Filter dates from **Find → Date taken** using quick presets (*Today*, *Last 30 days*, *On This Day*), a shaded day calendar, or *Any year* month filters.
- **Facial Recognition &amp; People:** Detect and group faces offline, browse the **People Directory**, confirm suggestions quickly in **Batch People Tag**, and clean up mismatched outliers.
- **Interactive World Map &amp; Offline Geotagging:** Explore geotagged photos on a clustered map with offline tile caching, browse by **Country → State → City** using a built-in offline gazetteer (275,000+ places and 48,000+ landmarks), or auto-geotag camera shots from phone photos or GPX tracks.

### Organise &amp; Browse
- **Folders, Albums, Image Basket &amp; Smart Albums:** Browse your real folder tree, check **Recently Added**, build static **Albums**, gather cross-folder shortlists in a collapsible **Image Basket**, or create live rule-based **Smart Albums** across 23+ criteria.
- **Tags, Ratings, Stacks &amp; Best Shots:** Organise with nested hierarchical tags, star ratings, Pick/Reject flags, favourites, automatic burst and RAW+JPEG stacks, automatic **Trips &amp; Events**, and one-click **Best Shots (Highlights)** to surface your sharpest, highest-rated keepers.
- **Folder Manager, Portable Drives &amp; Private Folders:** Set per-folder scanning (*Scan Always*, *Scan Once*, *Exclude*) and per-folder AI indexing (*Faces*, *OCR*, *AI*). Reconnect USB drives automatically if their drive letter changes (or browse cached previews offline and use **Relink / Locate Folder**), and hide sensitive folders behind a PIN or Windows Hello lock.

### Edit &amp; Create
- **Non-Destructive Adjustments &amp; Film Looks:** Apply quick adjustments right from the gallery with live hover previews, curated **Film Looks**, and custom user presets, or open **Fine Tune** for exposure, colour, tone curves, HSL, `.cube` 3D LUTs, Subject/Background/Sky masks, **Crop, Straighten &amp; Guided Upright**, and cross-session **Copy / Paste Edits**. Edits reload from your untouched original when you come back later, avoiding repeated JPEG quality loss.
- **Retouching, Depth &amp; Markup:** Use **Spot Fix** (blemish heal, line healing, Red Eye, and optional AI Object Eraser), **Depth &amp; Light** (1-click portrait bokeh presets, atmospheric haze, 3D relighting, and subject cutout powered by the optional AI Depth Map add-on), and vector **Markup** (shapes, stickers, text, numbered badges, EXIF/watermark stamps, and privacy blur).
- **Create Studio:** Build **Photo Collages**, stitch **Panoramas**, swap faces in group shots with **Photo Fuse**, create **Colour Pop** images and **3D Cinematic** motion clips, print contact sheets, make a **Photo Movie** from any album or selection, or generate an animated **Year in Review** story with optional local music and `.mp4` or offline `.html` export.

### Cull, Clean Up, Import &amp; Export
- **Fast Culling &amp; Multi-Photo Compare:** Move through shoots quickly with borderless **Spacebar Quick Preview**, keyboard rating and Pick/Reject shortcuts, a resizable viewer filmstrip, zoom minimap, camera autofocus-point overlay, Ultra HDR badges (with SDR-flattening edit warnings), and 2-to-4-pane **Compare Mode** with synchronised pan/zoom and wipe slider.
- **Library Maintenance &amp; Cleanup:** Reclaim disk space with the **Duplicate &amp; Burst Finder**, locate similar shots with **Find Similar Photos**, filter or hide **Docs &amp; Screenshots**, fix missing or broken capture dates with **Date Repair**, reload changed file metadata on demand, and audit gaps using built-in **Library Maintenance** views (*Ungeotagged*, *Missing Capture Date*, *Unrated*, *Untagged*, *Untagged People*, and *Offline / Missing Files*).
- **Import Workspace, Export Presets &amp; `"Open with"`:** Bring in photos from USB cameras, phones, SD cards, and cloud sync folders (OneDrive, Dropbox, Google Drive, iCloud Photos) with duplicate history, RAW+JPEG pairing, and custom folder/filename templates. Share resized copies with **1-click Export Presets** and privacy metadata controls (such as stripping GPS), or open external files via Windows **"Open with"** without adding them to your catalog.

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

- **Local catalog, relocatable storage:** Your catalog (`catalog.db`) and cached thumbnails (`thumbnails.db`) live in `%LOCALAPPDATA%\EssentialsPhotoGallery\db\` and can be moved to another drive or backed up automatically on a schedule in **Options → Database**. There is no telemetry. The only optional network requests are a configurable GitHub Releases update check (can be disabled in **Options → General**), map tiles when browsing the World Map, and on-demand online place lookups.
- **Catalog-only Safe Mode &amp; clean XMP write-back:** Metadata changes stay in the local catalog unless you turn on **Write metadata to files**. When enabled, ratings, captions, nested keywords, GPS, capture dates, Rejected flags, and confirmed MWG face regions embed in-file for JPEG, PNG, and WebP (and HEIC/AVIF/JXL, TIFF, DNG, and MP4/MOV when ExifTool is installed) while preserving third-party Lightroom/darktable fields, distinct `dc:title` values, and Ultra HDR gain-map offsets. Camera RAW `.xmp` sidecars remain opt-in (defaulting to `photo.xmp` and updating existing `photo.xmp` or `photo.ext.xmp` sidecars in place), and external developer sidecars (`.xmp`, `.dop`, `.pp3`, `.arp`, `.gcd`) stay paired when moving, renaming, or trashing RAW files. Static Albums, Smart Albums, Pick flags, Favourites, AI search indexes, and edit sliders always stay in the local catalog. See the full [Privacy &amp; Data Ownership guide](https://docsucram.github.io/Essentials-Photo-Gallery/privacy/).
- **Centralised original backups:** Before saving image edits, untouched originals are backed up automatically into a single **Original Images** folder alongside your database. This keeps your photo folders clean for OneDrive or NAS sync while letting you **Revert to original** anytime (an opt-in per-folder `.OriginalFiles` mode is also available in **Options → Save &amp; Originals**).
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

Requires **Python 3.11-3.13 (64-bit)** on Windows 10 or 11.

```powershell
git clone https://github.com/docsucram/Essentials-Photo-Gallery.git
cd Essentials-Photo-Gallery
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Official installers build automatically via GitHub Actions when a release tag is pushed. For optional local debugging (the installer requires [Inno Setup 6](https://jrsoftware.org/isinfo.php)), `1_build_exe.bat`, `2_test_exe.bat`, and `3_build_installer.bat` are included.

---

## Feedback &amp; Contributing

Bug reports, feature ideas, and pull requests are welcome:

- Report bugs or request features in **[GitHub Issues](https://github.com/docsucram/Essentials-Photo-Gallery/issues)**.
- Read [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) for the technical overview and 500k-photo scale benchmarks before diving into the code.

---

## Built With &amp; Acknowledgements

Essentials Photo Gallery builds on open-source libraries and research:

| Project | Role |
| :--- | :--- |
| [PySide6 / Qt 6](https://doc.qt.io/qtforpython-6/) | Native 64-bit desktop interface and graphics views |
| [SQLite](https://www.sqlite.org/) | Local catalog, full-text search (FTS5), and spatial map index (R*Tree) |
| [OpenCV](https://opencv.org/) &amp; [NumPy](https://numpy.org/) | 32-bit image adjustments, panorama stitching, and similarity scoring |
| [Pillow](https://python-pillow.org/), [pillow-heif](https://github.com/bigcat88/pillow_heif), [pillow-jxl-plugin](https://github.com/Isotr0py/pillow_jxl_plugin) &amp; [rawpy / LibRaw](https://www.libraw.org/) | Image, next-gen codec, and Camera RAW decoding |
| [ONNX Runtime](https://onnxruntime.ai/) | Local offline inference for optional AI add-ons |
| [InsightFace](https://github.com/deepinsight/insightface) | Optional local face detection and recognition |
| [Apple MobileCLIP2](https://github.com/apple/ml-mobileclip) | Optional local visual semantic search |
| [Depth Anything V2](https://github.com/DepthAnything/Depth-Anything-V2) | Optional local depth estimation for portrait bokeh, 3D relighting, and subject cutout |
| [LaMa](https://github.com/advimman/lama) &amp; [RapidOCR](https://github.com/RapidAI/RapidOCR) | Optional local object removal, edge fill, and text-in-photo OCR |
| [ExifTool](https://exiftool.org/) | Optional enthusiast camera metadata and expanded in-file write-back |
| [Leaflet](https://leafletjs.com/) &amp; [GeoNames](https://www.geonames.org/) | Interactive world map and offline places gazetteer |

---

## License

Released under the [GNU General Public License v3.0 (GPLv3)](LICENSE).
