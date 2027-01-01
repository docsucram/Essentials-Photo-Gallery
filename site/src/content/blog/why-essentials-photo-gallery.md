---
title: "Why Build Essentials Photo Gallery?"
description: "Why build a free, open-source, 64-bit local photo manager for Windows, bridging the gap left by Windows Live Photo Gallery and Google Picasa."
category: "Story"
order: 0
published: true
draft: false
ogImage: "images/gallery_light_mosaic.jpg"
featured: true
coverImage: "images/gallery_light_mosaic.jpg"
coverAlt: "Essentials Photo Gallery main window in Light Aero theme"
coverPosition: "top left"
---

**Essentials Photo Gallery** is a free, open-source, 64-bit local photo manager for Windows, built to bridge the gap left by classics like **Windows Live Photo Gallery (WLPG)** and **Google Picasa** and bring that straightforward, folder-first workflow up to date for modern libraries and modern hardware.

Anyone who has accumulated photos over twenty or thirty years knows how rare it has become to find a fast, full-featured photo manager that simply runs on a local PC: no monthly subscription, no mandatory cloud upload, and no app hiding files inside a proprietary database.

Both WLPG and Picasa have been discontinued for a long time, and keeping them limping along gets harder every year. WLPG is still a 32-bit application; once a catalog grows large, it regularly hits memory limits and crashes. Picasa has been frozen for a decade and struggles with modern camera RAWs, phone formats like HEIC and AVIF, and high-DPI displays.

![Main Gallery (Light Aero)](../../../../docs/images/gallery_light_mosaic.jpg)

## The Gap in Free Local Photo Software

Plenty of people still want their photo archive kept locally, under their own control, without paying a monthly fee to keep their own memories in someone else's cloud. On Windows today, though, the **free** local options all come with a noticeable catch:

- **The built-in Microsoft Photos app** is what eventually replaced WLPG, and for opening a single picture it does the job. As a photo manager, however, it has always felt like a major step backwards. Even though Windows File Explorer still exposes star ratings and tags, the Photos app itself lacks proper hierarchical tagging, ratings, local face recognition, serious metadata control, and fast library-wide search. It leans heavily toward OneDrive and basic browsing rather than helping you organise a massive local folder tree.
- **Self-hosted servers** like **[Immich](https://immich.app/)** are fantastic if you want a Google Photos–style experience across your phone and browser and do not mind running a server. Even so, a web app talking to a server still feels different from a native desktop program reading straight off your local drives.
- **Lightweight viewers** such as [FastStone Image Viewer](https://www.faststone.org/FSViewerDetail.htm), [IrfanView](https://www.irfanview.com/), and [ImageGlass](https://imageglass.org/) are brilliant for opening a folder fast, but they are viewers first, not full managers built around library-wide search, face recognition, people views, map browsing, and multi-decade organisation.
- **Full desktop managers** mostly come down to **[digiKam](https://www.digikam.org/)** on the free side or subscription suites like **[Adobe Lightroom](https://www.adobe.com/products/photoshop-lightroom.html)**. digiKam is enormously capable, though its dense interface and day-to-day workflow can feel heavy for people coming from WLPG or Picasa.

What still felt missing on Windows was an approachable, native 64-bit photo manager that respected your folders, scaled to a serious lifelong archive, and felt easy to use from day one.

## Built for Real, Messy, Multi-Decade Archives

Essentials Photo Gallery was not designed around a neat demo folder of 500 holiday shots. Real home photo libraries are messy: decades of family photos, scanned prints, old point-and-shoot JPEGs, WhatsApp saves with stripped dates, modern mirrorless RAWs, and phone videos, often spread across hundreds of folders.

A few principles guided the design from the start:

- **100% local and folder-first:** Your photos stay exactly where they already live on disk. Nothing is copied into a hidden library, there is no account or telemetry, and cloud-only OneDrive Files On-Demand placeholders are skipped so browsing your `Pictures` folder will not trigger surprise multi-gigabyte downloads.
- **Fast at 500,000+ photos, not just 10,000:** Plenty of apps feel snappy on ten thousand photos and grind to a halt past a hundred thousand. Essentials Photo Gallery uses a 64-bit SQLite catalog and virtualised views built to stay responsive even across half a million or a million+ photos and videos.
- **Safe to try without risking your files:** Writing metadata back to your files is **off by default** (catalog-only Safe Mode). You can scan your entire archive, test tagging, organise albums, and explore without a single image on disk being altered. When you do edit a photo, the untouched original is backed up automatically so every edit stays reversible.
- **A complete everyday workflow:** Importing from cameras, SD cards, and cloud drives; fast keyboard culling and side-by-side comparison; hierarchical tags, ratings, and face recognition; Visual Timeline and World Map views; duplicate cleanup; non-destructive everyday editing; and flexible exporting.

## Reading Legacy Metadata Without Repeating Old Mistakes

One subtle headache with older software (especially **Windows Live Photo Gallery**) is how loosely it treated metadata standards. WLPG came from an era before today's cross-app conventions settled down:

- It blurred the line between **captions and titles** across EXIF and XMP fields.
- It handled **geotags and location names** in its own quirky way rather than cleanly separating GPS coordinates and standard location metadata.
- It relied on Microsoft-specific formats for **ratings** and **face rectangles**, and when saving face tags it could update a file's modified timestamp on disk while keeping the older date cached only inside its own database.

Meanwhile, **Google Picasa** kept albums, stars, and face tags outside the images altogether in hidden `.picasa.ini` files and `contacts.xml`.

Essentials Photo Gallery reads all of that legacy work automatically (WLPG tags, ratings, captions, and face boxes, plus non-destructive import of Picasa albums, stars, and contacts) so years of organisation do not go to waste. When you choose to enable file write-back, though, it writes clean, standard **EXIF, XMP, and MWG face-region** metadata designed to interoperate properly with Windows Explorer, [Lightroom](https://www.adobe.com/products/photoshop-lightroom.html), [digiKam](https://www.digikam.org/), [XnView MP](https://www.xnview.com/en/xnviewmp/), [ACDSee](https://www.acdsee.com/), and [darktable](https://www.darktable.org/), without trampling existing titles or third-party develop settings. You should never feel locked into a single photo manager again.

## Search That Actually Helps You Find Old Photos

Organising photos into folders works fine until someone asks, *"Do you have that photo of us on the beach in Thailand from around 2009?"* or *"Find the receipt for the dishwasher."* With twenty years of files, scrolling through folders stops working.

Making search truly usable was one of the biggest goals of the project. You should be able to find a photo taken fifteen years ago whether you remember the **date**, a **person**, a **place**, a **tag**, the **camera or lens**, a word written on a **sign or receipt**, or simply **what was in the shot**.

Instead of forcing you to memorise cryptic query syntax, Smart Search lets you type in plain English (like `monkey or butterfly in thailand <2010`, `Alex NOT Ava`, `Fujifilm X-S20`, or `best shots 2025`) and shows clickable filter chips underneath so you can see exactly how your search was interpreted and tweak any part with a click. Pair that with the calendar density heatmap under **Find → Date taken** and one-click **Smart Albums**, and a huge archive starts feeling small again.

![Visual Semantic Search](../../../../docs/images/semantic_v2.jpg)

## 15 Years of Progress, Running Completely Offline

Keeping the spirit of WLPG and Picasa does not mean staying stuck in 2012. Open-source desktop AI and imaging libraries have matured dramatically over the last fifteen years, to the point where features that once required uploading an entire archive to a cloud provider now run locally on an ordinary Windows PC.

Just as importantly, none of these smart tools are forced on you. The core app installs lean, and every AI model or metadata add-on is a strictly optional one-time download in **File → Options → Add-ons** that runs 100% offline.

Essentials Photo Gallery only exists because of the open-source projects and research it stands on:

- **[ONNX Runtime](https://onnxruntime.ai/)** for fast, offline local inference on Windows without requiring cloud APIs.
- **[InsightFace](https://github.com/deepinsight/insightface)** for modern on-device face detection and recognition that holds up across years, angles, and lighting changes far better than 2010-era desktop matchers.
- **[Apple MobileCLIP2](https://github.com/apple/ml-mobileclip)** for offline visual semantic search, letting you search untagged photos by describing what is in them.
- **[LaMa](https://github.com/advimman/lama)** for context-aware local object removal and edge fill when straightening or stitching panoramas.
- **[RapidOCR](https://github.com/RapidAI/RapidOCR)** for offline text recognition inside receipts, signs, and scanned documents.
- **[ExifTool](https://exiftool.org/)** for deep enthusiast camera metadata (lens names, film profiles, shutter counts, video timestamps) and expanded in-file write-back across `HEIC`, `AVIF`, `JPEG XL`, `TIFF`, `DNG`, and video.
- **[PySide6 / Qt 6](https://doc.qt.io/qtforpython-6/)**, **[SQLite](https://www.sqlite.org/)** (with FTS5 and R\*Tree), **[OpenCV](https://opencv.org/)**, **[Pillow](https://python-pillow.org/)**, **[LibRaw](https://www.libraw.org/)**, **[Leaflet](https://leafletjs.com/)**, and **[GeoNames](https://www.geonames.org/)** for the native 64-bit interface, database, image pipeline, and offline map/location data.

## What It Is, and What It Isn't

If you are deciding whether Essentials Photo Gallery fits your setup, it helps to be clear about its boundaries:

- **Windows 10 & 11 (64-bit) only:** It is built specifically as a native Windows desktop app. If you need macOS or Linux support, [digiKam](https://www.digikam.org/) or [XnView MP](https://www.xnview.com/en/xnviewmp/) are better choices right now.
- **No cloud sync or mobile companion app:** That is deliberate. If browsing your archive from your phone over the internet is your top priority, a self-hosted server like [Immich](https://immich.app/) is built for that job.
- **Everyday editing alongside dedicated RAW developers:** Essentials Photo Gallery handles fast, re-editable adjustments, film looks, cropping, perspective fixes, spot healing, depth relighting, and markup for 95% of everyday photos. It does not try to replace specialist RAW developers like [Lightroom](https://www.adobe.com/products/photoshop-lightroom.html), [darktable](https://www.darktable.org/), [DxO PhotoLab](https://www.dxo.com/), or [Greycard](https://github.com/jessolmstead/greycard). Instead, standard XMP ratings, tags, and captions round-trip cleanly without overwriting third-party develop settings, and external sidecars (`.xmp`, `.gcd`, `.dop`, `.pp3`, `.arp`) stay paired with your RAW files when you import, rename, move, or clean up folders.
- **Independent and open source (GPLv3):** There is no company behind it and no monetisation angle, just an active project built out in the open on GitHub. *(Because it does not yet carry a paid code-signing certificate, Windows SmartScreen may show an "Unknown publisher" prompt on first install.)*

If you have been hanging onto an aging WLPG or Picasa install, or bouncing between basic viewers and cloud subscriptions wishing there were a clean, fast local home for your photos, Essentials Photo Gallery is built to be that tool.

## Where to Go Next

If you want to see how the core workflows work in practice, these guides walk through them step by step:

- **[Moving from Windows Live Photo Gallery or Google Picasa](../moving-from-wlpg-and-picasa/):** How to open your existing folders safely without copying files, what carries over automatically, and how OneDrive Files On-Demand stays protected.
- **[Safe Mode, XMP Metadata & Original Backups Explained](../wlpg-metadata-safe-mode-and-backups/):** Exactly when files are touched on disk, how opt-in XMP write-back interoperates with other managers, and how original backups keep edits reversible.
- **[Using Quick Preview to Rate and Cull Your Photos](../quick-preview-to-rate/):** A fast, keyboard-driven workflow for sorting through a fresh shoot.
- **[Finding Photos Fast with Smart Search & the Date Heatmap](../smart-search-guide/):** Combining people, places, dates, cameras, and visual search in plain English, plus saving searches as Smart Albums.
- **[Choosing Optional On-Device AI & ExifTool Add-ons](../optional-local-ai-addons/):** What works out of the box without downloads, what each optional add-on unlocks, and how to control indexing per folder.
