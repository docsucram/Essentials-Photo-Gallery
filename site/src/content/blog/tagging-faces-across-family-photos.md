---
title: "Tagging Faces Across Years of Family Photos"
description: "A practical workflow for enabling local face recognition, naming people quickly with Batch People Tagging, merging duplicates, and keeping confirmed face tags portable."
category: "Guide"
order: 8
published: true
draft: false
ogImage: "images/blog/batch-people-tagging.png"
coverImage: "images/blog/batch-people-tagging.png"
coverAlt: "Batch People Tagging view showing suggested face clusters with Confirm Selected, Not This Person, and Confirm All buttons"
coverPosition: "top left"
---

Searching a twenty-year archive for a specific person is one of the fastest ways to appreciate a photo manager. **Essentials Photo Gallery** runs face detection and recognition **100% locally** on your PC using the optional **Face Recognition** add-on—no cloud uploads, no accounts, and no risk of sending family photos to a third-party server.

Here is a practical workflow for getting faces tagged cleanly without turning it into a weekend chore.

## 1. Enable the Add-on and Pick Your Folders

Face recognition is an optional download so the core installer stays lean:

1. Open **File → Options → Add-ons** and install **Face Recognition** (powered by InsightFace).
2. Open **Folder Manager** to choose which folders should be scanned for faces. Keeping face indexing enabled on family and trip folders—while leaving screenshots, downloads, or receipt folders unchecked—saves indexing time and cuts down on stray detections.

Because recognition runs locally in the background, you can keep browsing, rating, or organising while your folders are indexed.

## 2. Start from the People Directory

Open **People** from the left **Navigation Pane** to see everyone your library has grouped so far:

- **Named People:** Cards sorted with photo counts and representative portraits. Click a person to browse every confirmed photo and review new suggestions.
- **Unnamed Clusters:** Faces that look like the same person across multiple photos, grouped together automatically so you can name a whole batch in one step instead of photo by photo.

![People Directory](../../../../docs/images/people_directory.jpg)

## 3. Name and Confirm Fast with Batch People Tagging

Once you have named a handful of photos for someone, **Batch People Tagging** lets you fly through matching suggestions quickly:

- **Resize faces to taste:** Use the zoom slider (`88–220 px`) to show more faces at once for obvious matches, or zoom in larger for trickier angles and older childhood photos.
- **Confirm or reject in batches:** Select matching faces and click **Confirm Selected**, or use **Not This Person** on false matches so the model learns who *not* to group together.
- **One-click verify:** When reviewing a person's timeline header, **Confirm all** clears a whole row of confident matches in a single click.

The more confirmed examples a person has across different ages, lighting, and angles, the more accurate future suggestions become.

![Batch People Tagging view](../../../../docs/images/blog/batch-people-tagging.png)

## 4. Tag Missed Faces Manually in Single Image View

Backlit shots, side profiles, sunglasses, and old scanned prints occasionally slip past automatic detection. In **Single Image View**:

- Open the right-hand **Information** pane (`Ctrl + I`) to see tagged and suggested people in the photo.
- Click a face box to confirm, rename, or remove it, or draw a new face rectangle manually around a missed face.
- As you type a name, **ranked autocomplete** puts your most frequently tagged matching people at the top so naming stays quick and consistent.

![Face tagging in Single Image View](../../../../docs/images/single_view_face_tag.jpg)

## 5. Merge Duplicate People Cleanly

Sometimes the same person ends up split into two clusters—most commonly a child growing up over a decade, or a slight spelling typo like *"Jon"* and *"John"*.

In the **People** directory, drag one person card onto another to merge them into a single identity. All confirmed photos and face boxes combine immediately without losing history.

## 6. How Face Tags Stay Safe and Portable

Essentials Photo Gallery keeps a clear boundary between guesses and confirmed people:

- **Only confirmed faces are written to files:** Unconfirmed suggestions stay strictly inside your local catalog and are never written into photo metadata.
- **Standard cross-app formats:** When **Write metadata to files** is enabled in **File → Options → General**, confirmed face rectangles are saved in both **MWG Regions** (centre-point coordinates used by Lightroom, digiKam, XnView MP, and ACDSee) and Microsoft **`MP:RegionInfo`** (top-left coordinates used by Windows Explorer and WLPG).
- **Coming from Picasa or WLPG?** Existing face boxes from WLPG and `contacts.xml` / `.picasa.ini` are imported automatically—see [Moving from Windows Live Photo Gallery or Google Picasa](../moving-from-wlpg-and-picasa/) for details.
- **Photos only:** Face tags are never written to video files.

Once a few key people are confirmed, you can combine them directly in **Smart Search**—try queries like `Alex NOT Ava` or `Sam beach 2022` to pull up exactly the memories you want.
