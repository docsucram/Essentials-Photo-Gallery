---
title: "Moving from Windows Live Photo Gallery or Google Picasa"
description: "How to open your existing photo folders without copying files, what carries over automatically from WLPG, Picasa, Lightroom, and digiKam, and how to stay safe with OneDrive."
category: "Migration"
order: 2
published: true
draft: false
ogImage: "images/blog/migration-picasa-import.png"
coverImage: "images/blog/migration-picasa-import.png"
coverAlt: "Unified Import from Google Picasa dialog showing discovered folders"
coverPosition: "top center"
---

Switching photo managers when you have years of family photos is stressful, mostly because nobody wants an app reorganising folders, duplicating gigabytes of files, or throwing away old tags and face names.

Essentials Photo Gallery uses the same folder-first approach as Windows Live Photo Gallery and Picasa, so you can try it on your existing archive without moving or modifying a single photo.

## Start Without Risking Your Files

Essentials Photo Gallery never copies your photos into a hidden library package or renames your folders. When you point it at a folder:

- Every photo and video stays in its exact place on disk.
- Your folder structure appears directly in the left **Navigation Pane**.
- Catalog data, thumbnails, and search indexes are stored separately in `%LOCALAPPDATA%\EssentialsPhotoGallery\db\`.
- **Write metadata to files** is **off by default** (catalog-only Safe Mode), so scanning, browsing, tagging, and testing will not alter your files until you choose to enable write-back.

If you want to test the waters first, add just one or two folders during the **First-Run Setup Wizard** (or click **Home → Add folder**). You can add the rest of your `Pictures` folder or external archive drives whenever you are ready.

![Add folder button on the Home ribbon](../../../../docs/images/blog/migration-add-folder.png)

## What Carries Over from Windows Live Photo Gallery

WLPG stored most of its organisation inside your JPEG (and TIFF) files. As soon as Essentials Photo Gallery scans your folders, that work shows up automatically:

- **Descriptive tags & nested hierarchies:** Your tags (including nested groups like `Places/England/London`) populate the **Descriptive tags** tree.
- **Star ratings & captions:** 1–5 star ratings and captions appear right away in the Gallery and right-hand **Information** pane.
- **People tags & face boxes:** Existing WLPG face rectangles and names are read automatically, so your named people appear in the **People** view without needing to install or run face recognition first.
- **Dates & geotags:** Capture dates and GPS coordinates populate **Date taken** (including the Visual Timeline), **Places**, and the **World Map**.

## What Carries Over from Google Picasa

Google Picasa stored much of its data outside the images in hidden `.picasa.ini` (and older `Picasa.ini`) files inside each folder, plus `contacts.xml` for people names.

When Essentials Photo Gallery scans a folder containing Picasa metadata, it shows a banner offering to import it non-destructively. You can also open the unified **Import from Google Picasa…** dialog anytime from the **File** menu (or **File → Options → Import**):

- **My Library or Specific Folder:** Review all discovered Picasa folders across your library at once, filter between **All** and **Pending only**, or point directly at a single archived folder.
- **Albums:** Picasa albums become static **Albums** in the Navigation Pane, with album covers filled in automatically.
- **Stars, captions & tags:** Starred shots (mapped to **Favourites ♥** by default, or customisable under **Customize**), captions, and keywords carry straight into your catalog without overwriting existing captions.
- **Face boxes & people:** Picasa face rectangles are matched to names from `contacts.xml` (with a **Locate contacts.xml…** button if your contacts file lives on an old backup drive) so you do not have to re-tag family folders from scratch.
- **Clean archive handling:** Your `.picasa.ini` files are only read, never edited or deleted, and hidden `.picasaoriginals` backup folders are automatically ignored on scan so old pre-edit copies do not show up as duplicates.

![Import from Google Picasa](../../../../docs/images/blog/migration-picasa-import.png)

## Coming from Lightroom, digiKam, XnView MP, ACDSee, or darktable

Because Essentials Photo Gallery reads standard **EXIF**, **XMP**, and **MWG face-region** metadata rather than a locked format, libraries tagged in other desktop managers work smoothly too:

- **Ratings, captions, nested tags, GPS, dates & faces:** Imported on scan from Lightroom Classic / Bridge, digiKam, XnView MP, ACDSee, and Windows File Explorer.
- **Both RAW sidecar conventions:** Reads both `photo.xmp` (Lightroom / Bridge style) and `photo.ext.xmp` (darktable / digiKam style) automatically.
- **Third-party edits preserved:** If you later turn on file write-back, Lightroom develop settings, darktable edit history, and separate photo titles are left intact. You can right-click **Scan ▸ Reload metadata from file** anytime to pull external edits back into your catalog.
- **What stays catalog-only:** Static Albums, Smart Albums, Pick flags, Favourites, AI indexes, and adjustment sliders stay in the local database (while **Rejected** flags can optionally round-trip as standard `xmp:Rating = -1` when write-back is enabled).

## Safe with OneDrive Files On-Demand

Even if you do not think of yourself as a cloud-storage user, there is a good chance your `Pictures` folder is connected to **OneDrive**. Windows 10 and 11 often turn on OneDrive folder backup automatically during initial setup or after a Windows update, and many people also use OneDrive to sync their phone's Camera Roll to their PC.

To stop large photo archives from filling up your hard drive (especially on laptops with smaller SSDs), OneDrive uses a feature called **Files On-Demand**:

- **Your photos still look like normal files** inside your `Pictures` folder in File Explorer, but older or rarely opened ones often show a small **blue cloud icon** next to them.
- Those cloud-only files are lightweight **placeholders** that take up almost no local disk space; the full image lives online in OneDrive.
- Normally, the moment any program tries to open or read a placeholder file, Windows automatically downloads the full photo back to your PC.

That creates a common headache with desktop photo managers. Many photo apps open every file in a folder during a scan to read EXIF metadata, generate thumbnails, or check for faces and duplicates. That tricks Windows into downloading tens or hundreds of gigabytes of archived photos all at once, saturating your internet connection or filling up your drive.

**Essentials Photo Gallery avoids this completely:**

- Before reading any image or video, it checks the file's Windows attributes first.
- Cloud-only placeholders are skipped automatically by background folder scans, thumbnail generation, face detection, OCR, AI indexing, and duplicate checks, so pointing the app at your `Pictures` folder will not trigger surprise multi-gigabyte downloads.
- **Want a OneDrive folder included in your local library?** Right-click that folder in Windows File Explorer and choose **Always keep on this device** so Windows downloads the files locally, and Essentials Photo Gallery will pick them up cleanly.
- **Pulling phone shots out of OneDrive Camera Roll?** Use the built-in **Import** workspace instead. It lets you browse OneDrive Camera Roll thumbnails and copy only the photos you want into a local folder without forcing Windows to download the entire archive first.

## Suggested First 10 Minutes

1. **Add one folder (or your `Pictures` root)** via the Setup Wizard or **Home → Add folder**.
2. **Let the initial scan finish** so existing tags, ratings, faces, and any `.picasa.ini` albums populate your Navigation Pane.
3. **Open Folder Manager** to set finished archive years to *Scan Once*, exclude clutter folders, or toggle per-folder **Faces**, **OCR**, and **AI** indexing.
4. **Leave Safe Mode on while you explore.** Once you are happy with your workflow, you can decide whether to turn on **Write metadata to files** in **File → Options → General**.