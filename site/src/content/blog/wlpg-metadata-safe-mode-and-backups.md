---
title: "Safe Mode, XMP Metadata & Original Backups Explained"
description: "When Essentials Photo Gallery touches your files on disk, how opt-in XMP write-back works across other photo managers, and how Original Images backups keep edits reversible."
category: "Explainer"
order: 3
published: true
draft: false
ogImage: "images/blog/options-save-and-originals.png"
coverImage: "images/blog/options-save-and-originals.png"
coverAlt: "Options Save and Originals tab showing the centralised Original Images folder"
coverPosition: "top center"
---

Before trusting any photo manager with a decades-old archive, it helps to know two things: *when does it actually modify files on disk?* and *how easy is it to undo changes or move to another app later?*

Essentials Photo Gallery separates everyday **catalog organisation** from **writing to your files**, and automatically protects originals whenever you save an image edit.

## Catalog-Only Safe Mode (Default)

Out of the box, **Write metadata to files** (in **File → Options → General**) is **off**.

In this default Safe Mode:

- Tagging, rating, captioning, flagging, organising albums, or confirming faces updates only `%LOCALAPPDATA%\EssentialsPhotoGallery\db\catalog.db`.
- Your photo and video files are never modified on disk when scanning, browsing, or organising.
- Sync tools like OneDrive, Dropbox, or a home NAS will not re-upload gigabytes of files just because you added a few tags.

You can stay in Safe Mode permanently, or turn on file write-back whenever you want your tags, ratings, and face boxes stored inside your files so other apps and Windows Explorer can read them.

## Opt-In Metadata Write-Back (By Format)

When you enable **Write metadata to files** in **File → Options → General**, Essentials Photo Gallery writes standard **EXIF, XMP, and MWG face-region** metadata without recompressing image pixels, split into clear tiers by file format:

### Built-In Lossless Embedding (`JPEG`, `PNG`, `WebP`)

- Embeds star ratings (`xmp:Rating` and `MicrosoftPhoto:Rating`), Rejected flags (`xmp:Rating = -1`), captions (`dc:description`), hierarchical and flat keywords (`dc:subject`, `lr:hierarchicalSubject`, `digiKam:TagsList`, `MicrosoftPhoto:LastKeywordXMP`), GPS coordinates, capture dates, and confirmed face boxes (`mwg-rs:Regions` and `MP:RegionInfo`) directly inside the file.
- Preserves your file's modification timestamp (`mtime`), copyright/IPTC fields, Ultra HDR gain-map metadata (`APP2 MPF` offsets on Android/Pixel JPEGs), third-party Lightroom `crs:*` develop settings, darktable edit history, and any distinct `dc:title` title already present in the file.
- Uses atomic-only file replacement and skips files modified externally since the last scan so another editor's changes are never overwritten.
- Removing a rating, caption, tag, or confirmed face actively removes those owned fields on write-back so deleted metadata does not reappear on the next scan.

### Expanded In-File Formats via Optional ExifTool (`HEIC`, `AVIF`, `JXL`, `TIFF`, `DNG`, `MP4`/`MOV`)

- If you install the optional **ExifTool** add-on from **File → Options → Add-ons**, Essentials Photo Gallery uses it to embed the same standard metadata safely inside `HEIC`/`HEIF`, `AVIF`, `JPEG XL (.jxl)`, `TIFF`, `DNG`, and `MP4`/`MOV`/`M4V` videos.
- Without ExifTool installed, these formats stay cleanly catalog-only and never get cluttered with unexpected sidecar files.
- Older/simple containers (`BMP`, `GIF`, `AVI`, `MKV`, `WMV`) always stay catalog-only.

### Camera RAW `.xmp` Sidecars (Separate Opt-In)

Proprietary Camera RAW files (`CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `ORF`, `RW2`, `PEF`, `SRW`) are never modified directly. On scan, Essentials Photo Gallery reads both standard `photo.xmp` and `photo.ext.xmp` sidecars automatically.

Writing `.xmp` sidecars beside RAW files requires turning on a separate checkbox (**Also create .xmp sidecar files for Camera RAW files**) in **File → Options → General** (off by default). When enabled:

- If a sidecar already exists beside the RAW file (whether `DSCF1234.xmp` or `DSCF1234.RAF.xmp`), it is updated in place so you never get a second conflicting file.
- Brand-new RAW sidecars default to standard `DSCF1234.xmp` for widest compatibility with Lightroom, Bridge, ACDSee, and XnView MP.

### Pulling External Edits Back In (`Reload metadata from file`)

If you edit tags, ratings, dates, or GPS coordinates in another tool like Lightroom, darktable, or ExifTool, right-click the selected photos and choose **Scan ▸ Reload metadata from file** to refresh the catalog immediately from disk.

## How Metadata Interoperates with Other Apps

| App | What Works Together |
| :--- | :--- |
| **Windows Explorer & WLPG** | Reads and writes ratings (`1–5` and Microsoft percent scale), captions, nested keywords, GPS, dates, and `MP:RegionInfo` face boxes on embedded formats. |
| **Lightroom Classic / Bridge** | Shares ratings (including `xmp:Rating = -1` Rejected), captions, pipe-separated `lr:hierarchicalSubject` tags, GPS, dates, and MWG face regions; preserves `crs:*` develop settings and distinct `dc:title`; new RAW sidecars use `photo.xmp`. |
| **digiKam** | Shares `digiKam:TagsList` hierarchies, flat keywords, ratings, captions, GPS, dates, and MWG face regions; updates existing `photo.ext.xmp` or `photo.xmp` sidecars in place. |
| **XnView MP & ACDSee** | Shares standard XMP ratings, captions, nested keywords, GPS, and MWG face regions without overwriting distinct titles. |
| **darktable** | Reads existing `photo.ext.xmp` sidecars, shares `xmp:Rating = -1` Rejected flags, and preserves `darktable:*` edit history during XMP merges. |
| **FastStone Image Viewer** | Shares standard EXIF dates, GPS, and descriptions cleanly; legacy IPTC-IIM-only keywords remain separate from modern XMP fields. |
| **Google Picasa** | Read-only automatic import of `.picasa.ini` albums, stars, captions, and face boxes without altering `.picasa.ini`, while ignoring `.picasaoriginals` backup folders. |

**What stays in `catalog.db`:** Static **Albums**, **Smart Albums**, **Pick** flags, **Favourites**, optional AI search/OCR indexes, and **re-editable adjustment sliders** stay in the local database rather than inside your photo files, matching how Lightroom, digiKam, and darktable handle catalog-only workflow state.

## Automatic Original Backups (`Original Images`)

When you save an edited photo (whether a crop, Fine Tune adjustment, perspective fix, Depth & Light edit, Spot Fix, Markup, or an in-place **Gallery Quick Adjustment / Film Look**), Essentials Photo Gallery copies the untouched original first before writing the saved result.

By default, backups live in a single centralised folder alongside your database:

`%LOCALAPPDATA%\EssentialsPhotoGallery\db\Original Images\`

Keeping backups in one central place means:

- **No hidden clutter in your photo folders:** OneDrive, NAS shares, and synced picture folders stay clean.
- **Moves with your database:** Relocating your database to another drive in **File → Options → Database** moves `Original Images` automatically.
- **Survives Fresh Start:** Resetting your catalog leaves your original backups untouched.
- **Revert anytime:** Click **Revert to original** in Single Image View (or directly from Gallery View) to restore the untouched file.

If you prefer keeping backups beside each folder on a portable drive, you can switch to **Per-folder `.OriginalFiles`** in **File → Options → Save & Originals** (which also includes a one-click **Consolidate .OriginalFiles into Central Folder…** tool if you have older per-folder backups).

![Save & Originals settings](../../../../docs/images/blog/options-save-and-originals.png)

## Re-Editable Photo Edits (Without Repeat JPEG Loss)

When you save parametric edits (**Fine Tune**, **Crop**, **Perspective**, **Depth & Light**, or **Gallery Quick Adjustments & Film Looks**), Essentials Photo Gallery saves your adjustment recipe in the catalog alongside the exported image:

- **Fast everyday viewing:** Browsing in Gallery, Quick Preview, or Windows Explorer shows your saved photo immediately with zero live re-rendering lag.
- **Clean re-editing:** Reopening that photo and entering edit mode reloads the untouched original from `Original Images` and restores your saved sliders and crop frame, avoiding repeat JPEG recompression.
- **Pixel edits & external editors stay safe:** If you added **Markup** or **Spot Fix** retouching, those pixel edits are preserved safely (with **Revert to original** still available). If another program edits the file on disk outside Essentials Photo Gallery, the app detects the change so your external edits are never overwritten.
- **Reuse looks across sessions:** Press **`Ctrl+Shift+C`** on an edited photo to copy its saved adjustments and **`Ctrl+Shift+V`** to paste them onto other photos, or save your favourite look as a reusable **Custom Edit Preset**.
