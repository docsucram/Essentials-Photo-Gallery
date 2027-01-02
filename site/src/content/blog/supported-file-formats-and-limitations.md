---
title: "Supported File Formats, Motion Photos & Known Limitations"
description: "Reference for photo, Camera RAW, next-gen, video, and Motion Photo formats supported in Essentials Photo Gallery, colour management behaviour, and current limitations."
category: "Explainer"
order: 10
published: true
draft: false
ogImage: "images/release-0.17.0/tiles-gallery-view.jpg"
coverImage: "images/release-0.17.0/tiles-gallery-view.jpg"
coverAlt: "Gallery Tiles view displaying mixed photo formats with metadata details"
coverPosition: "top left"
---

This page documents the still image, Camera RAW, Motion Photo, and video formats supported by **Essentials Photo Gallery**, how colour management and RAW decoding behave, and current format limitations.

## Still Image Formats

| Category | Formats | Notes |
| :--- | :--- | :--- |
| **Standard Photos & Graphics** | `JPEG` (`.jpg`, `.jpeg`), `PNG`, `WebP`, `GIF`, `BMP`, `TIFF` (`.tif`, `.tiff`), `ICO` | Full browsing, thumbnails, metadata reading, and editing. Built-in lossless XMP write-back covers `JPEG`, `PNG`, and `WebP`. |
| **Next-Gen Phone & Web** | `HEIC`, `HEIF`, `HIF`, `AVIF`, `JPEG XL` (`.jxl`) | Decoded natively with bundled codecs. Optional ExifTool add-on enables in-file XMP write-back. |
| **Legacy Windows HDR** | `JPEG XR` (`.jxr`, `.wdp`, `.hdp`) | Decoded via Windows' built-in WIC imaging component; HDR content is tone-mapped to SDR for viewing. |
| **Animated Images** | Animated `GIF` and animated `WebP` | Animate in the Gallery on hover and play in Single Image View. |

Essentials Photo Gallery also inspects the file header (magic-byte sniffing) rather than relying solely on filename extensions, so misnamed files (such as a PNG, WebP, or HEIC saved with a `.jpg` extension) still decode properly.

## Camera RAW Support

Over two dozen Camera RAW formats are supported via LibRaw:

- **Canon:** `CR2`, `CR3`, `CRW`
- **Nikon:** `NEF`, `NRW`
- **Sony:** `ARW`, `SR2`, `SRF`
- **Fujifilm:** `RAF`
- **Adobe / Leica / Universal:** `DNG`, `RWL`, `RAW`
- **Olympus / OM System / Panasonic:** `ORF`, `ORI`, `RW2`
- **Pentax / Samsung / Hasselblad / Others:** `PEF`, `SRW`, `3FR`, `MRW`, `X3F`, `ERF`, `KDC`, `DCR`, `MOS`, `MEF`, `IIQ`, `GPR`

**Embedded preview fast-path:** Thumbnails and initial Single Image View opens extract the camera's embedded JPEG preview directly (respecting orientation) to keep browsing fast. Full sensor demosaicing runs automatically when you zoom closely into a photo or begin adjusting sliders in Fine Tune.

Proprietary RAW files are **never modified** on disk. Saving an edit creates a copy, and `.xmp` sidecar writing is strictly opt-in.

## Motion Photos & Apple Live Photos

Short video clips captured alongside still photos are detected automatically:

- **Android / Google Pixel & Samsung Motion Photos:** Detects embedded MP4 streams appended to JPEGs using Google Pixel XMP `MicroVideoOffset`, `MotionPhoto="1"` container length tags, and a tail scan for Samsung `MotionPhoto_Data` or `EOI + ftyp` markers.
- **Apple Live Photos:** Pairs `.HEIC`, `.HEIF`, `.JPG`, or `.JPEG` stills with a matching companion `.MOV` file in the same folder.

Embedded Motion Photo clips are extracted on demand into a temporary local cache during playback, leaving the source JPEG untouched and skipping OneDrive cloud-only placeholders.

## Video Formats

Common video containers including **`MP4`**, **`MOV`**, **`M4V`**, **`AVI`**, **`MKV`**, and **`WMV`** can be catalogued, hovered for previews in the Gallery, and played in Single Image View.

- Still frames can be captured directly from video playback with offset capture timestamps and GPS metadata when available.
- With the optional **ExifTool** add-on installed, `MP4`, `MOV`, and `M4V` videos gain in-file metadata write-back and richer camera/timestamp reads. `AVI`, `MKV`, and `WMV` remain catalog-only.

## Colour Management

Images tagged with wide-gamut embedded ICC profiles (such as **Display P3** from modern phones and mirrorless cameras) are converted to **sRGB** for consistent display across the Gallery, Single Image View, Quick Preview, and exported copies.

## Known Limitations

- **Ultra HDR / HDR JPEGs display as SDR:** Gain-map HDR JPEGs open using their standard SDR base image and are not currently rendered in HDR brightness on HDR monitors. When opt-in XMP write-back updates a JPEG containing a CIPA DC-007 `APP2 MPF` gain-map segment, the `MPF` byte offsets are recalculated and patched so the embedded gain map remains valid for HDR-capable viewers.
- **JPEG XR (`.jxr` / `.wdp` / `.hdp`) is tone-mapped to SDR:** High-dynamic-range Windows captures are Reinhard tone-mapped to standard 8-bit SDR for viewing and thumbnails.
- **Catalog-only containers (`BMP`, `GIF`, `AVI`, `MKV`, `WMV`):** These formats stay catalog-only for metadata and never generate `.xmp` sidecars.
- **Motion Photos and edited saves:** Saving an edited JPEG replaces the image payload (after backing up the untouched original to `Original Images`). To preserve an embedded Motion Photo clip, save edits as a copy or use **Revert to original** later.
- **Video playback codecs:** Playback relies on the media codecs installed on Windows 10/11; uncommon or legacy camera codecs may require standard Windows media extensions.
- **Export XMP embedding:** Lossless XMP embedding on exported copies covers `JPEG`, `PNG`, and `WebP`.

For a full breakdown of how EXIF, IPTC, XMP, and MWG metadata behave across formats and other photo managers, see [Metadata Standards & Compatibility: XMP, MWG, EXIF & IPTC](../metadata-standards-and-compatibility/).
