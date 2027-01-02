---
title: "Essentials Photo Gallery vs. Windows Live Photo Gallery (WLPG)"
description: "What stays familiar from Windows Live Photo Gallery, what changes on 64-bit Windows 10 and 11, and which legacy WLPG features are intentionally left out."
category: "Comparison"
order: 6
published: true
draft: false
ogImage: "images/gallery_light_mosaic.jpg"
coverImage: "images/gallery_light_mosaic.jpg"
coverAlt: "Essentials Photo Gallery main window in Light Aero theme"
coverPosition: "top left"
---

Microsoft discontinued **Windows Live Photo Gallery (WLPG)** in 2017, leaving a long-running gap for people who liked its simple folder tree, Ribbon toolbar, tagging pane, and people views. **Essentials Photo Gallery** follows that same folder-first tradition on Windows 10 and 11, keeping the familiar workflow while modernising the architecture, file formats, and metadata handling.

![Main Gallery in Light Aero theme](../../../../docs/images/gallery_light_mosaic.jpg)

## Side by Side

| | Windows Live Photo Gallery (2012) | Essentials Photo Gallery |
| :--- | :--- | :--- |
| **Platform & status** | 32-bit Windows Essentials (discontinued 2017) | 64-bit native Windows 10 & 11 (actively maintained, GPLv3) |
| **Large archive scaling** | Hits 32-bit memory limits and crashes as catalogs grow large | 64-bit SQLite catalog (FTS5 + R\*Tree) and virtualised views built for 500,000+ items |
| **Folder model** | Reads your existing folders directly | Reads your existing folders directly, with no copying or hidden library |
| **Interface** | Classic Aero Ribbon, Navigation Pane, and Info Pane | Familiar Ribbon, Navigation Pane, and Info Pane with 4 themes (including *Light Aero*) and 4 gallery layouts |
| **File formats** | JPEG, TIFF, PNG, BMP, WMV, and older RAW codecs | JPEG, PNG, WebP, TIFF, BMP, GIF, HEIC/HEIF, AVIF, JPEG XL, JPEG XR, 20 Camera RAW formats, Live & Motion Photos, Ultra HDR badges, and modern video |
| **Metadata & safety** | Wrote directly into files immediately; blurred caption/title fields and used Microsoft-specific face and rating conventions | Catalog-only **Safe Mode** on by default; opt-in lossless EXIF/XMP/MWG write-back compatible with Lightroom, digiKam, XnView MP, ACDSee, and Explorer |
| **Face recognition** | Built-in 2010-era matcher | Optional offline **InsightFace** add-on with People Directory and Batch People Tag; reads legacy WLPG face boxes automatically |
| **Search & organisation** | Tag, date, and rating filters plus a basic text box | Plain-English **Smart Search**, rule-based **Smart Albums**, calendar density heatmap, visual Timeline/Places/Cameras/Subjects browsers, Best Shots, Image Basket, optional OCR, and optional local Visual Semantic Search |
| **Editing & backups** | Auto adjust, exposure, crop, red eye, and spot fix; stored originals in hidden `.OriginalFiles` folders | Re-editable **Fine Tune** (curves, HSL, `.cube` LUTs, auto masks, Split View), **15 Film Looks**, **Depth & Light**, **Markup**, and **lossless video trim**; central `Original Images` backup folder by default (opt-in `.OriginalFiles` mode available) |
| **Create tools** | Panorama, Photo Fuse, Auto Collage | **Photo Collage**, **Panorama**, **Photo Fuse**, **Colour Pop**, **Photo Movie**, **Web Gallery**, contact sheets, and **Year in Review** |
| **Cloud folders & phone import** | No cloud-placeholder awareness; USB import only | Skips cloud-only placeholders across OneDrive, Dropbox, Google Drive, iCloud, and Phone Link; built-in Import Workspace with Cloud Drives and Wi-Fi QR phone transfers |
| **Online publishing** | Built-in Flickr, Facebook, YouTube, and SkyDrive plugins | None; intentionally 100% local with no cloud accounts |

## What Feels Familiar Right Away

If you spent years in WLPG, the core layout needs almost no relearning:

- **Your folders stay where they are:** The left Navigation Pane mirrors your Windows folder tree alongside **Date taken**, **People**, **Descriptive tags**, **Ratings**, and **Places**.
- **Ribbon + Info Pane rhythm:** The **Home**, **Edit**, **Find**, **Create**, and **View** tabs sit at the top, with tags, captions, people tags, and EXIF details in the right-hand pane.
- **Light Aero theme:** If you prefer the bright classic look over dark studio themes, *Light Aero* is built in alongside *Light Modern*, *Dark Studio*, and *Dark Modern*.
- **Classic Create tools:** **Panorama**, **Photo Fuse** (swapping expressions across a burst of group shots), and **Photo Collage** are all carried forward.

## Key Upgrades Over WLPG

- **No 32-bit ceiling:** Multi-decade libraries with hundreds of thousands of photos and videos stay responsive without running out of addressable memory.
- **Modern phone & camera formats:** iPhone `HEIC`, Android Motion Photos, `AVIF`, `JPEG XL`, Windows 11 HDR `JPEG XR` screenshots, and modern mirrorless RAW formats (`CR3`, `ARW`, `RAF`, `NEF`, `DNG`, and more) work without hunting down abandoned codec packs.
- **Re-editable edits without repeat JPEG loss:** Reopening an edited photo reloads your saved adjustments from the untouched original instead of re-saving an already-compressed JPEG.
- **Cleaner metadata habits:** Essentials reads your existing WLPG tags, captions, ratings, and face rectangles automatically, while opt-in write-back uses standard cross-app EXIF/XMP/MWG fields instead of legacy quirks.
- **Optional modern add-ons:** Add offline OCR (text inside signs and receipts), modern face matching, Visual Semantic Search, AI object removal, AI depth relighting, or ExifTool only if you want them. Nothing is forced or sent to a cloud server.

## What WLPG Had That Essentials Leaves Out

To keep the project focused and 100% local, a few legacy WLPG features are deliberately omitted:

- **Direct social & cloud uploading:** WLPG's built-in publish buttons for Flickr, Facebook, YouTube, and OneDrive/SkyDrive are not recreated here. Use **Export** (or **Copy resized to clipboard** / **Web Gallery**) to prepare resized, privacy-cleaned files and share them wherever you prefer.
- **Windows Movie Maker integration:** Essentials plays videos, captures still frames, trims clips losslessly with **In / Out** handles, and builds animated **Photo Movie** slideshows with music, but it is not a replacement multi-track video editor.

Ready to try it alongside your existing folders? Read [Moving from Windows Live Photo Gallery or Google Picasa](../moving-from-wlpg-and-picasa/). Safe Mode ensures nothing on disk is changed while you explore.
