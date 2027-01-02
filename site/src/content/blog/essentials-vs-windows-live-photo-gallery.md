---
title: "Essentials Photo Gallery vs. Windows Live Photo Gallery (WLPG)"
description: "What stays familiar from Windows Live Photo Gallery, what changes on 64-bit Windows 10 and 11, and how speed, modern formats, and local AI compare."
category: "Comparison"
order: 6
published: true
draft: false
ogImage: "images/gallery_light_mosaic.jpg"
coverImage: "images/gallery_light_mosaic.jpg"
coverAlt: "Essentials Photo Gallery main window in Light Aero theme"
coverPosition: "top left"
---

Microsoft discontinued **Windows Live Photo Gallery (WLPG)** in 2017, leaving a long-running gap for people who liked its simple folder tree, Ribbon toolbar, tagging pane, and people views. **Essentials Photo Gallery** follows that same folder-first tradition on Windows 10 and 11, keeping the familiar workflow while modernising performance, file formats, local AI, and metadata handling.

![Main Gallery in Light Aero theme](../../../../docs/images/gallery_light_mosaic.jpg)

## Side by Side

| | Windows Live Photo Gallery (2012) | Essentials Photo Gallery |
| :--- | :--- | :--- |
| **Platform & status** | 32-bit Windows Essentials (discontinued 2017) | 64-bit native Windows 10 & 11 today (actively maintained, GPLv3), with support for other platforms planned in future |
| **Speed & large archive scaling** | Slows down and hits 32-bit memory crashes as catalogs grow large | Built around a 64-bit SQLite catalog (FTS5 + R\*Tree) and virtualised views, tested at 500,000+ items with smooth 60+ FPS scrolling |
| **Folder model** | Reads your existing folders directly | Reads your existing folders directly, with no copying or hidden library |
| **Interface** | Classic Aero Ribbon, Navigation Pane, and Info Pane | Familiar Ribbon, Navigation Pane, and Info Pane with 4 themes (including *Light Aero*) and 4 gallery layouts |
| **File formats** | JPEG, TIFF, PNG, BMP, WMV, and older RAW codecs | JPEG, PNG, WebP, TIFF, BMP, GIF, HEIC/HEIF, AVIF, JPEG XL, JPEG XR, 20 Camera RAW formats, Live & Motion Photos, Ultra HDR badges, and modern video |
| **Metadata & file writes** | Wrote directly into files immediately; blurred caption/title fields and used Microsoft-specific face and rating conventions | Writes metadata to its own local catalog by default so files stay untouched; optional lossless EXIF/XMP/MWG write-back compatible with Lightroom, digiKam, XnView MP, ACDSee, and Explorer |
| **Face recognition** | Built-in 2010-era matcher (slower and prone to missed or mismatched faces) | Optional modern local **InsightFace** model: much faster and far more accurate across ages, angles, and lighting, with People Directory and Batch People Tag; also reads legacy WLPG face boxes automatically |
| **Local AI & search** | Tag, date, and rating filters plus a basic text box | Plain-English **Smart Search**, rule-based **Smart Albums**, calendar density heatmap, visual Timeline/Places/Cameras/Subjects browsers, Best Shots, Image Basket, plus optional local AI for visual object/scene search (MobileCLIP2), 100 built-in subjects, and OCR (RapidOCR) |
| **Editing & backups** | Auto adjust, exposure, crop, red eye, and basic spot fix; stored originals in hidden `.OriginalFiles` folders | Re-editable **Fine Tune** (curves, HSL, `.cube` LUTs, auto masks, Split View), **15 Film Looks**, **Depth & Light** (with optional AI Depth Map), high-quality **AI Object Eraser (LaMa)**, **Markup**, and **lossless video trim**; central `Original Images` backup folder by default (opt-in `.OriginalFiles` mode available) |
| **Create tools** | Panorama, Photo Fuse, Auto Collage | **Photo Collage**, **Panorama**, **Photo Fuse**, **Colour Pop**, **Photo Movie**, **Web Gallery**, contact sheets, and **Year in Review** |
| **Cloud folders & phone import** | No cloud-placeholder awareness; USB import only | Skips cloud-only placeholders across OneDrive, Dropbox, Google Drive, iCloud, and Phone Link; built-in Import Workspace with Cloud Drives and Wi-Fi QR phone transfers |
| **Accounts & sign-in** | Tied sharing, contacts, and cloud features to a Microsoft / Windows Live account | None; runs 100% locally with no account or sign-in required |

## What Feels Familiar Right Away

If you spent years in WLPG, the core layout needs almost no relearning:

- **Your folders stay where they are:** The left Navigation Pane mirrors your Windows folder tree alongside **Date taken**, **People**, **Descriptive tags**, **Ratings**, and **Places**.
- **Ribbon + Info Pane rhythm:** The **Home**, **Edit**, **Find**, **Create**, and **View** tabs sit at the top, with tags, captions, people tags, and EXIF details in the right-hand pane.
- **Light Aero theme:** If you prefer the bright classic look over dark studio themes, *Light Aero* is built in alongside *Light Modern*, *Dark Studio*, and *Dark Modern*.
- **Classic Create tools:** **Panorama**, **Photo Fuse** (swapping expressions across a burst of group shots), and **Photo Collage** are all carried forward.

## Key Upgrades Over WLPG

- **Faster browsing and no 32-bit ceiling:** Multi-decade libraries with hundreds of thousands of photos and videos scroll smoothly at 60+ FPS without hitting WLPG's 32-bit memory limits or crashes.
- **Modern local AI (strictly optional):** Fifteen years of progress in on-device AI makes a night-and-day difference, and everything runs locally on your PC only if you install the add-on:
  - **Much faster, far more accurate face recognition** (InsightFace) that recognises people reliably across years, lighting changes, and angles.
  - **Visual object and scene recognition** (Apple MobileCLIP2) so you can search untagged photos by describing what is in them or browse 100 built-in AI subjects.
  - **High-quality context-aware object removal** (LaMa) for cleaning up distractions or filling edges when straightening and stitching panoramas, alongside **AI depth relighting** (Depth Anything V2) and **text-in-photo OCR** (RapidOCR).
- **Modern phone & camera formats:** iPhone `HEIC`, Android Motion Photos, `AVIF`, `JPEG XL`, Windows 11 HDR `JPEG XR` screenshots, and modern mirrorless RAW formats (`CR3`, `ARW`, `RAF`, `NEF`, `DNG`, and more) work without hunting down abandoned codec packs.
- **Re-editable edits without repeat JPEG loss:** Reopening an edited photo reloads your saved adjustments from the untouched original instead of re-saving an already-compressed JPEG.
- **Cleaner metadata habits:** Essentials reads your existing WLPG tags, captions, ratings, and face rectangles automatically, keeps new changes in its own catalog by default, and writes clean standard EXIF/XMP/MWG fields whenever you choose to turn file write-back on.

## What WLPG Had That Essentials Leaves Out

To keep the project lightweight and private, a couple of legacy WLPG pieces are intentionally left out:

- **Microsoft account sign-in:** WLPG tied parts of its workflow to signing into a Microsoft / Windows Live account. Essentials Photo Gallery requires no account, login, or telemetry.
- **Windows Movie Maker integration:** Essentials plays videos, captures still frames, trims clips losslessly with **In / Out** handles, and builds animated **Photo Movie** slideshows with music, but it is not a replacement multi-track video editor.

Ready to try it alongside your existing folders? Read [Moving from Windows Live Photo Gallery or Google Picasa](../moving-from-wlpg-and-picasa/). Metadata is written to the local catalog by default, so nothing on disk is changed while you explore.
