---
title: "Importing Safely from Cameras, SD Cards & Cloud Drives"
description: "How to use the Import Workspace to copy photos from USB cameras, SD cards, local folders, and OneDrive/Dropbox/Google Drive with RAW+JPEG pairing, duplicate detection, and live folder templates."
category: "Guide"
order: 5
published: true
draft: false
ogImage: "images/import_workspace.jpg"
coverImage: "images/import_workspace.jpg"
coverAlt: "Import Workspace in Dark Modern theme showing cameras, removable drives, cloud drives, and live destination preview"
coverPosition: "top left"
---

The **Import Workspace** gives you a single place to bring new photos into your local folder structure — whether they live on a camera, an SD card, a phone, an external drive, or a synced cloud Camera Roll. Sources are read-only during import, so nothing is deleted from your card or modified unexpectedly.

Open it anytime by clicking **Home → Import**.

![Import Workspace showing sources, photo selection grid, and live destination preview](../../../../docs/images/import_workspace.jpg)

## Supported Sources

The left **Sources** pane groups everything ready to browse:

- **Devices & Drives:** Connected USB cameras (via MTP/PTP), phones, SD cards, and removable USB drives.
- **Local Folders:** Click **Browse Folder…** to pull in photos from a downloads folder, an external backup, or a shared drive.
- **Cloud Drives:** Built-in entries for **OneDrive**, **Dropbox**, and **Google Drive** let you browse synced Camera Roll folders and copy only the photos you select into your local archive.

For OneDrive folders using Files On-Demand, importing selected items this way avoids forcing Windows to download an entire cloud archive just to browse thumbnails.

## Reviewing Before You Copy

Before committing anything to your library, the Import grid helps you sort out what is actually new:

- **Already-imported dimming:** Photos that already exist in your catalog are dimmed automatically so you can spot new shots at a glance. Click **New Only** on the ribbon to hide previously imported items completely.
- **RAW+JPEG pairing:** Toggle **RAW+JPEG** to keep matching RAW and JPEG frames grouped together during selection and import.
- **Spacebar Quick Preview:** Press **`Space`** on any thumbnail to inspect sharpness and framing at full size before copying it over.
- **Filter & sort controls:** Filter by filename, media type (**All**, **Photos**, **RAW**, **Videos**), or date range, and group shots by day so large memory cards stay easy to scan.
- **Rotate before import:** Use **Rotate Left** / **Rotate Right** when a scanned print or older camera file came in sideways.

## Folder Templates & Live Destination Preview

On the right-hand **Destination** pane, pick your root **Import To** folder and choose a **Folder Organisation** template (such as `YYYY_MM`, `YYYY/YYYY-MM-DD`, or custom event folders).

- **Live Destination Preview:** Shows the exact folder names and item counts that will be created before you click **Import Selected**.
- **Event names:** Add an optional event name directly onto any date group header in the grid to label trips or shoots as they land on disk.
- **Apply on Import:** Expand **Apply on Import** to add default tags, captions, or copyright metadata to incoming photos automatically, and expand **More Options** for backup or rename preferences.

Your template choices and destination defaults are remembered between sessions.

## Non-Destructive Source Handling

Import **copies** selected files into your chosen destination folders — it never deletes photos from your SD card, camera, or cloud folder, and never writes back to a memory card. Verify that your copied photos appear in the Gallery (and that your backup routine has picked them up) before formatting a card in your camera.

If you also use dedicated RAW developers alongside Essentials Photo Gallery, matching sidecar files (such as `.xmp`, `.gcd`, `.dop`, `.pp3`, or `.arp`) stay paired with your RAW files during import.

## Opening Loose Files Without Importing

Sometimes someone emails you a picture or you download a single image to `Desktop` that does not belong in your permanent photo archive. Use Windows **Right-click → Open with → Essentials Photo Gallery** to view, inspect, or quickly edit external files without adding their folder to your catalog.

## What to Do Next

Once your new photos are copied in:

- Sort keepers fast with [Using Quick Preview to Rate and Cull Your Photos](../quick-preview-to-rate/).
- Understand when metadata changes touch disk in [Safe Mode, XMP Metadata & Original Backups Explained](../wlpg-metadata-safe-mode-and-backups/).
