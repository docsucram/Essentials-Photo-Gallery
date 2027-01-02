---
title: "Metadata Standards & Compatibility: XMP, MWG, EXIF & IPTC"
description: "Reference for how Essentials Photo Gallery reads and writes EXIF, IPTC, XMP, and MWG metadata, what stays in the catalog versus files, and how write-back avoids file corruption."
category: "Explainer"
order: 9
published: true
draft: false
ogImage: "images/release-0.16.0/export-resize-dialog.png"
coverImage: "images/release-0.16.0/export-resize-dialog.png"
coverAlt: "Export dialog showing resize, format, and metadata privacy controls"
coverPosition: "top center"
---

Essentials Photo Gallery runs in **Catalog-Only Safe Mode** by default, so photo and video files on disk are not modified unless you enable write-back or export copies. When write-back or export metadata embedding is enabled, it writes standard **EXIF**, **XMP**, and **MWG** fields designed to interoperate cleanly with Windows Explorer, Lightroom Classic, digiKam, XnView MP, ACDSee, and darktable.

This reference covers which standards are read and written, what stays catalog-only, how each file format is handled, and how write-back guards against partial writes, binary corruption, and two-way edit conflicts.

## Metadata Standards Used

- **EXIF:** Camera and capture metadata written at capture time (camera make/model, lens, shutter speed, aperture, ISO, focal length, capture date, orientation, and GPS coordinates). Older software also wrote captions in `EXIF:ImageDescription`.
- **IPTC:** Legacy binary editorial metadata (keywords, creator, caption, location). Read during scans for backwards compatibility with older archives and tools such as FastStone; new writes target XMP for full Unicode and hierarchy support.
- **XMP:** Extensible XML metadata embedded inside image/video containers or stored in `.xmp` sidecars beside Camera RAW files. Used for star ratings, Rejected flags (`-1`), flat and hierarchical keywords, captions, titles, creators, locations, GPS coordinates, and preserving third-party develop history.
- **MWG Regions & `MP:RegionInfo`:** Face rectangles are written using both the Metadata Working Group **`mwg-rs:Regions`** schema (normalized centre-point coordinates used by Lightroom, digiKam, XnView MP, and ACDSee) and Microsoft's **`MP:RegionInfo`** schema (top-left coordinates used by Windows Explorer and WLPG).

## Reading Legacy Metadata

During folder scans, Essentials Photo Gallery reads EXIF, IPTC, embedded XMP, Camera RAW sidecars (`photo.xmp` and `photo.ext.xmp`), and Google Picasa `.picasa.ini` / `contacts.xml` files. Several rules prevent legacy metadata quirks from polluting the catalog:

- **XMP keyword precedence:** When modern XMP keywords are present, they take precedence over stale legacy Windows `XPKeywords` or IPTC keyword lists so tags deleted in another XMP-aware app do not reappear on rescan.
- **Lens & ISO fallbacks:** If a camera omits a lens model string, Essentials Photo Gallery falls back to EXIF lens specification ratios (focal length and aperture range). Extended ISO tags are checked when the base ISO tag is absent.
- **Boilerplate caption filtering:** Generic camera placeholder strings in `EXIF:ImageDescription` are ignored rather than imported as captions.
- **Undated files stay undated:** Metadata-edit timestamps (`xmp:MetadataDate`) are never used as a capture-date fallback, so tagging an undated scan does not assign today's date as its Date Taken.

## Catalog vs. File-Written Fields

Essentials Photo Gallery keeps portable archive metadata eligible for opt-in file write-back while keeping local workflow state strictly inside `catalog.db`:

| Field | Catalog (`catalog.db`) | Written to File / Sidecar (Opt-In) |
| :--- | :---: | :--- |
| Star rating (`1–5`) | Yes | `xmp:Rating` + `MicrosoftPhoto:Rating` |
| Rejected flag (`X`) | Yes | `xmp:Rating = -1` (matches Lightroom & darktable) |
| Caption / description | Yes | `dc:description` (preserves any distinct existing `dc:title`) |
| Flat & hierarchical tags | Yes | `dc:subject`, `lr:hierarchicalSubject` (`\|`), `digiKam:TagsList` (`/`), `MicrosoftPhoto:LastKeywordXMP` (`/`) |
| Confirmed people / face boxes | Yes | `mwg-rs:Regions` (centre-point) + `MP:RegionInfo` (top-left), photos only |
| Unconfirmed face suggestions | Yes | Never written until confirmed |
| Capture date | Yes | `exif:DateTimeOriginal` (in-place on JPEG) + `xmp` date |
| GPS coordinates | Yes | XMP `GPSCoordinate` (`DDD,MM.mmmmmN/S/E/W`) |
| Location name | Yes | `Iptc4xmpCore:Location` |
| Author / creator | Yes | `dc:creator` |
| Static Albums & Smart Albums | Yes | Catalog only |
| Pick (`Z`) & Favourite (`F`) flags | Yes | Catalog only |
| AI search & OCR text indexes | Yes | Catalog only |
| Re-editable adjustment sliders | Yes | Catalog only (`Original Images` stores the untouched file) |

XMP GPS coordinates are written in standard degree-minute format (`DDD,MM.mmmmmN/W`) expected by Adobe and XMP parsers; legacy signed decimal coordinates are still parsed when reading older files.

## Format-by-Format Write-Back Tiers

Write-back is split into three tiers to avoid unintended sidecars and fragile container rewrites:

| File Formats | Write-Back Behaviour | Sidecar Created? |
| :--- | :--- | :--- |
| **JPEG, PNG, WebP** | Built-in lossless in-file XMP embedding (`APP1`, `iTXt`, `XMP ` chunk). Image pixels are never recompressed. | No |
| **HEIC, HEIF, AVIF, JPEG XL, TIFF, DNG, MP4, MOV, M4V** | In-file embedding via the optional **ExifTool** add-on. Remains catalog-only if ExifTool is not installed. | No |
| **Camera RAW** (`CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `ORF`, `RW2`, `PEF`, `SRW`, etc.) | Original RAW files are **never modified**. Sidecar writing is a separate opt-in setting. Existing `photo.xmp` or `photo.ext.xmp` sidecars are updated in place; new sidecars default to `photo.xmp`. | Opt-in only |
| **BMP, GIF, AVI, MKV, WMV** | Always catalog-only. | No |

### Optional ExifTool Add-on

Built-in pure-Python handling covers **JPEG, PNG, and WebP** with no external dependencies. Installing the optional **ExifTool v13.x** add-on in **File → Options → Add-ons** (or pointing to an existing install) adds:

1. **Expanded in-file write-back** for `HEIC/HEIF`, `AVIF`, `JPEG XL`, `TIFF`, `DNG`, and `MP4`/`MOV`/`M4V` videos.
2. **Extended camera metadata reads**, including lens IDs, film simulations / picture styles (such as Fujifilm Film Modes), shutter counts, focus-point data, and detailed video timestamps.

ExifTool starts lazily only when required by a background task and shuts down automatically after an idle period, adding no startup overhead.

## Write Safety & Corruption Protections

Writing metadata into binary containers carries risks around partial writes, broken byte offsets, and overwritten third-party data. Essentials Photo Gallery applies the following protections:

- **Atomic file replacement:** Updates are written to a temporary file first and moved into place only after the write completes. If a file is locked by another process or antivirus scanner, the replace retries briefly and otherwise leaves the original intact.
- **Zero pixel recompression:** JPEG entropy-coded scan data, PNG image chunks, and WebP image payloads are copied byte-for-byte without decoding or re-encoding.
- **MakerNote-safe JPEG date patching:** Updating `DateTimeOriginal` on a JPEG patches the existing 20-byte ASCII slot in place without shifting bytes or invalidating camera MakerNote offsets.
- **Ultra HDR gain-map preservation:** Android and Pixel Ultra HDR JPEGs reference a secondary gain-map image via byte offsets in an `APP2 MPF` segment. When injecting or resizing an XMP packet shifts those byte positions, the `MPF` offsets are recalculated and patched automatically so the gain map remains valid.
- **Third-party metadata preservation:** Merging into an existing XMP packet preserves copyright/IPTC fields, Lightroom `crs:*` develop settings, darktable edit history, and any distinct `dc:title`.
- **File timestamp preservation:** Modification timestamps (`mtime`) are preserved across metadata write-backs.
- **Cloud-only placeholder guards:** OneDrive Files On-Demand placeholders are skipped so background sync workers never trigger downloads or writes on dehydrated files.

## Two-Way Conflict Handling & External Edits

Before writing to a file on disk, the background sync worker compares the file's current size and modification timestamp against the values recorded at the last scan:

- **External modifications skipped:** If another application modified the file since the last scan, Essentials Photo Gallery skips the write-back rather than overwriting external edits and records the item as conflict-skipped for the session.
- **Reloading external edits:** Right-click any selection and choose **Scan ▸ Reload metadata from file** to re-read EXIF, IPTC, XMP, sidecars, and ExifTool fields from disk while preserving catalog-only data (albums, Pick flags, Favourites, and AI indexes).
- **Explicit removals on write-back:** Clearing a rating, caption, tag, or confirmed face in the catalog removes that owned field on write-back so deleted metadata does not return on a future scan.
- **Offline drive isolation:** When an external drive or network folder is disconnected, pending metadata edits remain queued in the catalog without error churn and flush once the drive reconnects.

## Export Metadata & Privacy Controls

When exporting copies via **Export**, four metadata modes control what is written to the output file:

- **Keep original file metadata only:** Copies source EXIF/XMP without adding catalog tags or ratings.
- **All metadata (file + catalog):** Merges catalog tags, ratings, captions, GPS, and dates, with an optional **Include confirmed people tags** toggle.
- **Camera & catalog (No GPS):** Keeps camera EXIF and organisation tags while removing GPS coordinates and location names.
- **Strip all metadata (Privacy):** Removes identifying metadata before sharing.

Exported photos are saved upright with normalized EXIF orientation and updated dimensions. **Stale embedded EXIF thumbnails are stripped** so cropped or obscured regions cannot leak inside an outdated thumbnail, and Camera RAW exports carry forward core camera EXIF (make, model, lens, exposure, ISO, focal length, 35mm equivalent, capture date, and GPS) onto the exported JPEG.

*For Safe Mode defaults and `Original Images` backup behaviour, see [Safe Mode, XMP Metadata & Original Backups Explained](../wlpg-metadata-safe-mode-and-backups/).*
