---
title: "Supported File Formats, Motion Photos & Known Limitations"
description: "What photo, RAW, next-gen, video, and Motion Photo formats Essentials Photo Gallery opens natively, how colour management works, and honest current limitations."
category: "Explainer"
order: 7
published: true
draft: false
ogImage: "images/release-0.17.0/tiles-gallery-view.jpg"
coverImage: "images/release-0.17.0/tiles-gallery-view.jpg"
coverAlt: "Gallery Tiles view displaying mixed photo formats with metadata details"
coverPosition: "top left"
---

Modern photo archives rarely contain just JPEGs. A single family library often mixes 20-year-old scanned BMPs and point-and-shoot JPEGs with iPhone HEICs, Android Motion Photos, mirrorless RAWs, AVIF web saves, and `.mp4` or `.mov` clips.

This page lists what **Essentials Photo Gallery** supports out of the box, how special formats like **Motion Photos** and **Camera RAW** are handled, and a straightforward look at current limitations.

## Still Image Formats

| Category | Formats | Notes |
| :--- | :--- | :--- |
| **Standard Photos & Graphics** | `JPEG` (`.jpg`, `.jpeg`), `PNG`, `WebP`, `GIF`, `BMP`, `TIFF` (`.tif`, `.tiff`), `ICO` | Full browsing, thumbnails, metadata reading, and editing. Built-in lossless XMP write-back covers `JPEG`, `PNG`, and `WebP`. |
| **Next-Gen Phone & Web** | `HEIC`, `HEIF`, `HIF`, `AVIF`, `JPEG XL` (`.jxl`) | Decoded natively with bundled codecs. Optional ExifTool add-on enables in-file XMP write-back. |
| **Legacy Windows HDR** | `JPEG XR` (`.jxr`, `.wdp`, `.hdp`) | Decoded through Windows' built-in WIC imaging component; HDR content is tone-mapped to SDR for viewing. |
| **Animated Images** | Animated `GIF` and animated `WebP` | Animate cleanly inside the Gallery on hover and play in Single Image View. |

Essentials Photo Gallery also inspects the first few bytes of a file (magic-byte sniffing) rather than trusting the filename extension alone. If a PNG, WebP, or HEIC file was saved with a `.jpg` extension by a website or messaging app, it still decodes reliably.

## Camera RAW Support

Over two dozen Camera RAW formats are supported via LibRaw, including:

- **Canon:** `CR2`, `CR3`, `CRW`
- **Nikon:** `NEF`, `NRW`
- **Sony:** `ARW`, `SR2`, `SRF`
- **Fujifilm:** `RAF`
- **Adobe / Leica / Universal:** `DNG`, `RWL`, `RAW`
- **Olympus / OM System / Panasonic:** `ORF`, `ORI`, `RW2`
- **Pentax / Samsung / Hasselblad / Others:** `PEF`, `SRW`, `3FR`, `MRW`, `X3F`, `ERF`, `KDC`, `DCR`, `MOS`, `MEF`, `IIQ`, `GPR`

**Fast browsing, full demosaic on demand:** To keep scrolling and opening RAWs responsive, thumbnails and initial Single Image View opens extract the camera's embedded JPEG preview directly (respecting orientation). Full sensor demosaicing runs automatically when you zoom closely into a shot or begin adjusting sliders in Fine Tune.

Proprietary RAW files are **never modified** on disk—saving an edit creates a copy, and `.xmp` sidecar writing is strictly opt-in.

## Motion Photos & Apple Live Photos

Short video moments captured alongside still photos are recognised automatically:

- **Android / Google Pixel & Samsung Motion Photos:** Detects embedded MP4 streams appended to JPEGs using Google Pixel XMP `MicroVideoOffset`, `MotionPhoto="1"` container length tags, and a fast tail scan for Samsung `MotionPhoto_Data` or `EOI + ftyp` markers.
- **Apple Live Photos:** Pairs `.HEIC`, `.HEIF`, `.JPG`, or `.JPEG` stills with a matching companion `.MOV` file in the same folder.

Embedded Motion Photo clips are extracted on demand into a temporary local cache when played, without altering the source JPEG and without triggering downloads for OneDrive cloud-only placeholders.

## Video Formats

Common desktop and phone video containers—including **`MP4`**, **`MOV`**, **`M4V`**, **`AVI`**, **`MKV`**, and **`WMV`**—can be catalogued, browsed in the Gallery, hovered for previews, and played inside Single Image View.

- You can capture a still frame directly from video playback (with matching offset capture timestamp and GPS metadata when available).
- With the optional **ExifTool** add-on installed, `MP4`, `MOV`, and `M4V` videos gain in-file metadata write-back and richer camera/timestamp reads. `AVI`, `MKV`, and `WMV` always remain catalog-only.

## Colour Management

Photos tagged with wide-gamut embedded ICC profiles (such as **Display P3** from modern iPhones and mirrorless cameras) are converted cleanly to **sRGB** for consistent display inside the Gallery, Single Image View, Quick Preview, and exported copies.

## Known Limitations (Honest List)

Rather than glossing over edge cases, here are the current format limitations worth knowing:

- **Ultra HDR / HDR JPEGs display as SDR:** Gain-map HDR JPEGs from modern phones and cameras open using their standard SDR base image—they are not currently rendered in true HDR brightness on HDR monitors. However, when opt-in XMP write-back modifies a JPEG containing a CIPA DC-007 `APP2 MPF` gain-map segment, Essentials Photo Gallery recalculates and patches the `MPF` offsets so the embedded gain map stays intact for HDR-capable viewers.
- **JPEG XR (`.jxr` / `.wdp` / `.hdp`) is tone-mapped to SDR:** High-dynamic-range Windows captures are Reinhard tone-mapped to standard 8-bit SDR for reliable viewing and thumbnails.
- **Metadata write-back on `BMP`, `GIF`, `AVI`, `MKV`, and `WMV`:** These containers stay catalog-only to avoid fragile format hacks and never generate sidecar files.
- **Motion Photos and edited saves:** Re-encoding/saving an edited JPEG replaces the image payload (with the untouched original backed up to `Original Images` first). If you want to keep an embedded Motion Photo clip intact, save edits as a copy or use **Revert to original** anytime.
- **Video playback codecs:** Playback relies on the media codecs available on your Windows 10/11 system; rare or legacy proprietary camera codecs may show a thumbnail or require installing standard Windows media extensions.
- **Export metadata on non-XMP targets:** Lossless XMP embedding on exported copies covers `JPEG`, `PNG`, and `WebP`.

If you care deeply about how tags, ratings, GPS, and face boxes travel across formats and other photo managers, read [Metadata Standards & Compatibility: XMP, MWG, EXIF & IPTC](../metadata-standards-and-compatibility/).
