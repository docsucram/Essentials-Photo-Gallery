---
title: "Choosing Optional On-Device AI & ExifTool Add-ons"
description: "What works out of the box without any add-ons, what each optional download in Options → Add-ons unlocks, and how to control indexing per folder in Folder Manager."
category: "Guide"
order: 4
published: true
draft: false
---

Not everyone wants gigabytes of AI models bundled into a photo gallery. Essentials Photo Gallery installs lean by default—folder browsing, Visual Timeline, Albums & Smart Albums, World Map, Quick Preview, Compare Mode, non-destructive editing, and Create Studio all work without downloading any extra add-ons.

If you want local face recognition, visual search, text-in-photo OCR, AI object removal, or expanded camera metadata, you can pick only the add-ons you want in **File → Options → Add-ons**. Each one downloads once to your PC and runs **100% offline**—your photos never leave your machine.

<!-- IMAGE: docs/images/blog/options-addons-tab.jpg — File → Options → Add-ons showing optional local downloads -->

## What Each Optional Add-on Unlocks

### 1. Face Recognition (InsightFace)

- **Best for:** Automatically grouping family and friends across large archives without tagging every shot by hand.
- **What it unlocks:** Offline face detection, matching suggestions in **People Directory** and **Batch People Tag** (*Confirm Selected* / *Not This Person*), and automatic clustering of unnamed faces.
- **Good to know:** You do **not** need this add-on just to view existing face tags from Windows Live Photo Gallery, Google Picasa, Lightroom, or digiKam—those are read automatically out of the box.

### 2. Visual Semantic Search (Apple MobileCLIP2)

- **Best for:** Finding untagged photos by describing what is in them—like `sunset over mountains`, `birthday cake`, or `golden retriever on beach`.
- **What it unlocks:** Visual matching inside the **Smart Search** bar, smarter **Find Similar Photos** results, and **Subjects** filtering across 70 built-in categories plus custom topics (available via **Find → Subjects**, or shown in the Navigation Pane by enabling **Subjects** in **File → Options → General**).

### 3. AI Object Eraser (LaMa)

- **Best for:** Cleaning up distractions or filling edges cleanly when straightening and stitching photos.
- **What it unlocks:** Neural background reconstruction for **Spot Fix → Object Eraser**, **Crop → AI Expand**, **Straighten** edge fill, and **Panorama** gap fill.
- **Good to know:** Standard blemish healing, **`Shift + Drag`** straight-line healing, and Red Eye removal already work without this add-on.

### 4. Text-in-Photo OCR (RapidOCR)

- **Best for:** Searching inside receipts, street signs, menus, book pages, documents, and screenshots—and copying text straight out of images.
- **What it unlocks:** Offline text recognition indexed into the main search bar, selectable/copyable text in the right-hand **Information** pane, and better **Docs & Screenshots** detection.
- **Good to know:** OCR is **off per folder by default** so it does not waste CPU on holiday photos. Turn it on only for folders like `Receipts` or `Scans` in **Folder Manager**, or run it on any single photo via right-click **Scan → Scan for text (OCR)**. Existing **Tesseract** or **Windows Native OCR** setups are also supported.

### 5. ExifTool

- **Best for:** Camera enthusiasts, modern phone formats (`HEIC`/`AVIF`), and tagging videos in place.
- **What it unlocks:**
  - Extended camera metadata: accurate **Lens** names, camera **Film / Profile** simulations (such as Fujifilm Acros or Classic Chrome), **Shutter Count**, and reliable video GPS and local capture timestamps.
  - A searchable **All Metadata** tab inside **Properties**.
  - Optional Tier-2 in-file metadata write-back for `HEIC`/`HEIF`, `AVIF`, `JPEG XL`, `TIFF`, `DNG`, and `MP4`/`MOV`/`M4V` videos when write-back is enabled.
- **Good to know:** ExifTool stays idle until needed, enriches new RAWs and videos quietly, and includes a pausable **Scan existing library** option (plus right-click **Read extended metadata (ExifTool)** on any folder).

## Pick Which Folders Get Indexed in Folder Manager

You never have to run face detection, OCR, or visual AI across your entire drive. Open **Folder Manager** to control each folder individually:

- **Scan policy:** Use *Scan Always* for active folders, *Scan Once* for finished yearly archives, or *Exclude* for folders you want ignored.
- **Per-folder toggles:** Switch **Faces**, **OCR**, **AI** (Semantic Search), and **Private** on or off independently for each folder (cascading cleanly to subfolders when enabled).
- **OneDrive safety:** Cloud-only OneDrive placeholder files are always skipped by local AI indexers so they never trigger unwanted downloads.

<!-- IMAGE: docs/images/blog/folder-manager-toggles.jpg — Folder Manager showing per-folder Faces, OCR, AI, and Private toggles -->

## Removing Add-ons Anytime

Every add-on lives inside `%LOCALAPPDATA%\PhotoGallery\`. You can uninstall any add-on directly from **File → Options → Add-ons** whenever you want to reclaim disk space—your photos and catalog stay untouched.