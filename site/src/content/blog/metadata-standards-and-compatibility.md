---
title: "Metadata Standards & Compatibility: XMP, MWG, EXIF & IPTC"
description: "A plain-English reference to what lives in the catalog versus inside your files, how EXIF, IPTC, XMP, and MWG face regions work across apps, and how writes stay safe."
category: "Explainer"
order: 6
published: true
draft: false
ogImage: "images/release-0.16.0/export-resize-dialog.png"
coverImage: "images/release-0.16.0/export-resize-dialog.png"
coverAlt: "Export dialog showing resize, format, and metadata privacy controls"
coverPosition: "top center"
---

If you have ever tagged a photo in one program only to open it somewhere else and find the tags missing—or a caption overwritten by a title, or a face box in the wrong corner—you already know why photo metadata standards matter.

Essentials Photo Gallery keeps **Catalog-Only Safe Mode** on by default, so your files are never touched unless you choose to enable write-back. When you do write metadata back to files (or export photos), it follows established cross-app standards so your archive stays readable in Windows Explorer, Lightroom Classic, digiKam, XnView MP, ACDSee, and darktable.

This guide is a practical reference for how **EXIF**, **IPTC**, **XMP**, and **MWG** fit together in Essentials Photo Gallery, and the safeguards that keep file writes from corrupting originals.

## The Four Standards in Plain English

Modern photo files commonly carry metadata from four overlapping eras of standards:

- **EXIF (camera & capture data):** Written by your camera or phone at the moment you take a picture—shutter speed, aperture, ISO, focal length, lens model, capture date, orientation, and GPS coordinates. Older cameras and apps also wrote descriptions here (`ImageDescription`).
- **IPTC (legacy editorial fields):** Older newsroom-style tags (keywords, creator, caption, location) stored in a binary block. Still read for compatibility with older archives and tools like FastStone, though modern photo managers prefer XMP for nested keywords and Unicode text.
- **XMP (modern extensible metadata):** An XML packet embedded inside the file (or in a sidecar `.xmp` file beside Camera RAWs). It cleanly supports Unicode, star ratings, Rejected flags (`-1`), flat and hierarchical keywords, captions, titles, creators, locations, and third-party edit history.
- **MWG Regions (face rectangles):** A joint Metadata Working Group schema storing face boxes as **normalized centre-point coordinates**, so a face tag stays in the right place even after a photo is resized. For compatibility with Windows Explorer and older WLPG libraries, Essentials Photo Gallery also writes Microsoft's **top-left `MP:RegionInfo`** format alongside MWG.

## Reading Legacy Quirks Cleanly

When scanning existing folders, Essentials Photo Gallery reads EXIF, IPTC, embedded XMP, Camera RAW sidecars (`photo.xmp` and `photo.ext.xmp`), and Google Picasa `.picasa.ini` / `contacts.xml` files. A few deliberate rules keep older files from producing messy results:

- **Keywords:** Modern XMP keywords take precedence over stale legacy Windows `XPKeywords` or IPTC keyword lists, so a tag you removed in another XMP-aware app does not come back on the next scan.
- **Lens & ISO fallbacks:** If a camera omits a human-readable lens model name, Essentials Photo Gallery falls back to EXIF lens specification ratios (focal length and aperture range). Extended ISO values are also checked when the base ISO tag is blank.
- **Boilerplate captions filtered:** Generic camera strings in `EXIF:ImageDescription` (such as placeholder text inserted by some phones or cameras) are ignored instead of cluttering your caption field.
- **Undated photos stay undated:** Metadata-edit timestamps (`xmp:MetadataDate`) are never treated as a capture date, so tagging an undated scan will not accidentally stamp today's date onto it.

## What Is Stored in the Catalog vs. Written to Files

Not everything belongs inside your photo files. Essentials Photo Gallery separates **portable archive metadata** from **local workflow state**:

| Data | Catalog (`catalog.db`) | Written to File / Sidecar (Opt-In) |
| :--- | :---: | :--- |
| Star rating (`1–5`) | Yes | `xmp:Rating` + `MicrosoftPhoto:Rating` |
| Rejected flag (`X`) | Yes | `xmp:Rating = -1` (matches Lightroom & darktable) |
| Caption / description | Yes | `dc:description` (preserves any distinct existing `dc:title`) |
| Flat & hierarchical tags | Yes | `dc:subject`, `lr:hierarchicalSubject` (`\|`), `digiKam:TagsList` (`/`), `MicrosoftPhoto:LastKeywordXMP` (`/`) |
| Confirmed people / face boxes | Yes | `mwg-rs:Regions` (centre-point) + `MP:RegionInfo` (top-left) — *photos only* |
| Unconfirmed face suggestions | Yes | Never written until confirmed |
| Capture date | Yes | `exif:DateTimeOriginal` (in-place on JPEG) + `xmp` date |
| GPS coordinates | Yes | XMP `GPSCoordinate` format (`DDD,MM.mmmmmN/S/E/W`) |
| Location name | Yes | `Iptc4xmpCore:Location` |
| Author / creator | Yes | `dc:creator` |
| Static Albums & Smart Albums | Yes | Catalog only |
| Pick (`Z`) & Favourite (`F`) flags | Yes | Catalog only |
| AI search & OCR text indexes | Yes | Catalog only |
| Re-editable adjustment sliders | Yes | Catalog only (`Original Images` keeps the untouched file) |

*Note:* XMP GPS coordinates are written in the standard degree-minute format (`DDD,MM.mmmmmN/W`) expected by Adobe and XMP parsers, while legacy signed decimal coordinates are still read cleanly when scanning older files.

## Format-by-Format Write-Back Matrix

To avoid unexpected sidecar clutter or risky container rewrites, write-back follows three clear tiers:

| File Formats | Write-Back Behaviour | Sidecar Created? |
| :--- | :--- | :--- |
| **JPEG, PNG, WebP** | Built-in pure-Python lossless in-file XMP embedding (`APP1`, `iTXt`, `XMP ` chunk). Image pixels are never recompressed. | No |
| **HEIC, HEIF, AVIF, JPEG XL, TIFF, DNG, MP4, MOV, M4V** | In-file embedding via the optional **ExifTool** add-on. Stays catalog-only if ExifTool is not installed. | No |
| **Camera RAW** (`CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `ORF`, `RW2`, `PEF`, `SRW`, etc.) | Original RAW files are **never modified**. Sidecar writing is a separate opt-in toggle. Updates existing `photo.xmp` or `photo.ext.xmp` in place; creates `photo.xmp` for new sidecars. | Opt-in only |
| **BMP, GIF, AVI, MKV, WMV** | Always catalog-only. | No |

### What the Optional ExifTool Add-on Adds

Essentials Photo Gallery handles **JPEG, PNG, and WebP** natively without external tools. Installing the optional **ExifTool v13.x** add-on in **File → Options → Add-ons** (or pointing to an existing install) unlocks two things:

1. **Expanded in-file write-back** for `HEIC/HEIF`, `AVIF`, `JPEG XL`, `TIFF`, `DNG`, and `MP4`/`MOV`/`M4V` videos.
2. **Deeper camera metadata reads**—lens IDs, film simulations / picture styles (such as Fujifilm Film Modes), shutter counts, focus-point data, and richer video timestamps.

ExifTool runs lazily in the background only when needed and automatically shuts down after a short idle period, so it adds zero startup overhead.

## Protections Against Partial Writes & File Corruption

Modifying binary photo containers in place carries real risks—a crash mid-write, a shifted offset inside a JPEG, or an overly aggressive rewrite can break camera MakerNotes or HDR gain maps. Essentials Photo Gallery guards against these traps directly:

- **Atomic replacement:** Metadata updates are written to a temporary file first and swapped into place only after the write completes cleanly. If a file is locked by another program or antivirus scanner, the swap retries briefly and otherwise leaves the original untouched.
- **No pixel recompression:** JPEG scan data, PNG image chunks, and WebP image payloads are copied byte-for-byte without decoding or re-encoding.
- **MakerNote-safe JPEG date patching:** When updating `DateTimeOriginal` on a JPEG, Essentials Photo Gallery patches the existing fixed 20-byte ASCII slot in place without shifting bytes or disturbing camera MakerNote offsets.
- **Ultra HDR gain-map preservation:** Android and Pixel Ultra HDR JPEGs store a secondary gain-map image referenced by byte offsets inside an `APP2 MPF` segment. When injecting or replacing an XMP packet shifts that offset, Essentials Photo Gallery recalculates and patches the `MPF` offsets automatically so the secondary image stays valid.
- **Third-party metadata preserved:** Merging into an existing XMP packet preserves copyright/IPTC fields, Lightroom `crs:*` develop settings, darktable edit history, and any distinct `dc:title` already stored in the file.
- **Original timestamps preserved:** File modification timestamps (`mtime`) are preserved across metadata write-backs so your folder sorting by modified date stays intact.
- **Cloud-only placeholder guards:** OneDrive Files On-Demand placeholders are never hydrated or rewritten by background sync workers.

## Two-Way Conflict Handling & External Edits

If you use another editor alongside Essentials Photo Gallery, silent overwrites are the fastest way to lose work. Before writing to a file, the sync worker checks its current size and modification time against what the catalog last recorded:

- **Externally modified files are skipped:** If another app changed the file since the last scan, Essentials Photo Gallery skips the write-back instead of overwriting your external changes, and tracks it as conflict-skipped for the session.
- **Pull external changes back in:** Right-click any photo or selection and choose **Scan ▸ Reload metadata from file** to refresh EXIF, IPTC, XMP, sidecars, and ExifTool fields from disk while keeping catalog-only data (albums, Pick flags, Favourites, and AI indexes) intact.
- **Clean deletions on write-back:** Clearing a rating, caption, tag, or confirmed face in the catalog removes the owned field on write-back so deleted metadata does not sneak back in on a future scan.
- **Offline drive isolation:** If an external drive or network folder is disconnected, pending metadata edits remain safely queued in the catalog until the drive reconnects.

## Export Metadata & Privacy Hygiene

When exporting copies to share or archive via **Export**, you can choose exactly what travels with the exported file:

- **Keep original file metadata only:** Carries over the source file's EXIF/XMP without baking in catalog tags or ratings.
- **All metadata (file + catalog):** Merges your catalog tags, ratings, captions, GPS, and dates (plus an optional **Include confirmed people tags** toggle).
- **Camera & catalog (No GPS):** Keeps camera settings and organisation tags while stripping location coordinates and place names.
- **Strip all metadata (Privacy):** Removes identifying metadata for public sharing.

Every exported photo is also saved upright with normalized orientation and updated dimensions, **stale embedded EXIF thumbnails are stripped** (so cropped-out edges or obscured details can never leak inside an old preview thumbnail), and Camera RAW exports carry forward key camera EXIF (make, model, lens, exposure, ISO, focal length, capture date, and GPS) onto the resulting JPEG.

*For a step-by-step look at Safe Mode settings and `Original Images` backups, see [Safe Mode, XMP Metadata & Original Backups Explained](../wlpg-metadata-safe-mode-and-backups/).*
