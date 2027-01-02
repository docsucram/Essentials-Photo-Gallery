---
title: "Using Quick Preview to Rate and Cull Your Photos"
description: "A fast, keyboard-driven workflow for sorting through a fresh folder of photos using star ratings, Pick/Reject flags, multi-select, and fullscreen Quick Preview."
category: "Guide"
order: 8
published: true
draft: false
ogImage: "images/blog/quick-preview-fullscreen.jpg"
coverImage: "images/blog/quick-preview-fullscreen.jpg"
coverAlt: "Fullscreen Quick Preview with top star rating bar and bottom shortcut strip"
coverPosition: "center"
---

Coming back from a trip or event with hundreds of shots can make sorting feel like a chore. Essentials Photo Gallery gives you a few simple ways to rate, flag, and narrow down a folder, starting with mouse clicks and scaling up to a fast fullscreen keyboard workflow.

## Rating and Flagging Basics

You can assign a **0–5 star rating** to any photo by clicking **Rate** on the **Home** ribbon, clicking the stars directly beneath a thumbnail in the Gallery, or clicking the rating stars in the right-hand **Information** pane.

Alongside star ratings, you can also mark photos with **Favourites** and **Pick / Reject** culling flags via **Flag** on the **Home** ribbon (or right-click **Flag ▸**):

- **Favourite:** Keep track of all-time keepers independently of your culling flags.
- **Pick:** Mark the shots you want to keep from a shoot.
- **Reject:** Mark blurry, duplicate, or unwanted shots to review and delete at the end.

## Faster with Keyboard Shortcuts (and Multi-Select)

Once you are sorting more than a handful of photos, keyboard shortcuts are much quicker than reaching for the ribbon:

- **`0` – `5`**: Set star rating (`0` clears the rating)
- **`F`**: Toggle Favourite
- **`Z`**: Flag as Pick
- **`X`**: Flag as Reject

*(You can check or search all keyboard shortcuts at any time by pressing **`F1`**.)*

Every one of these shortcuts also works on **multiple selected photos at once**. In the Gallery, select several photos by ticking the checkbox in the top-left corner of each thumbnail, holding **`Ctrl` + click** to pick individual shots, or using **`Shift` + click** to select a range. Then press a single key to rate or flag the whole batch.

![Multi-select & star ratings](../../../../docs/images/blog/gallery-multiselect-ratings.jpg)

## Reviewing Full Screen with Quick Preview

Thumbnails are fine for obvious rejects, but it is hard to judge focus or expressions without seeing a photo larger. Instead of opening and closing full Single Image View for every shot, use **Quick Preview**:

1. **Filter to what still needs sorting (optional):** Click **Rated ▾** (or **Flagged ▾**) on the **Home** or **Find** ribbon, or use the **Filter** dropdown in the Search bar, to show only unrated or unflagged photos.
2. **Press `Spacebar`** on a photo in the Gallery to open it full screen in Quick Preview. A small bar at the top shows the filename and current rating, while the bottom bar reminds you of the shortcuts.
3. **Rate or flag and move on:** Press **`0–5`**, **`Z`**, **`X`**, or **`F`**, and use the **`←` / `→`** arrow keys to step through the folder.
4. **Need a closer look?** Press **`Enter`** to jump straight into Single Image View (where you can zoom to `1:1` or edit), or press **`Spacebar` / `Esc`** (or click outside the photo) to close Quick Preview.

![Fullscreen Quick Preview](../../../../docs/images/blog/quick-preview-fullscreen.jpg)

When deciding between nearly identical burst shots, select them in the Gallery and press **`C`** for **Compare Mode**. It uses the same **`Z`**, **`X`**, and **`F`** shortcuts alongside **`Space`** solo-view and **`A`** autofocus brackets.

## Speeding Up with `Shift` Auto-Advance

Still not fast enough for a big shoot? Hold **`Shift`** while pressing any rating or flag key inside Quick Preview, for example **`Shift + 4`**, **`Shift + Z`**, **`Shift + X`**, or **`Shift + F`**.

Essentials Photo Gallery applies the rating or flag and **automatically advances to the next photo**, so you can keep one hand on the keyboard and fly through hundreds of shots without touching the arrow keys.

## Reviewing Rejects Safely Before Deleting

Flagging photos as **Rejected (`X`)** never deletes them immediately, which makes it easy to cull quickly without worrying about mistakes (and if XMP write-back is enabled, **Rejected (`X`)** also syncs as standard `xmp:Rating = -1` for Lightroom Classic and darktable).

When you finish a pass:

1. Filter to your rejects by clicking **Flagged ▾ → Rejected** on the **Home** or **Find** ribbon (or clicking **Smart Albums → Rejected** in the left **Navigation Pane**).
2. Do a quick final scan of the rejected shots. Press **`X`** on anything you change your mind about to un-reject it.
3. Select the remaining rejects (`Ctrl + A`) and press **`Delete`** to send them safely to the Windows Recycle Bin.

From there, switch to **Picked**, **Favourites**, or **4+ stars** to enjoy (or edit) just the shots worth keeping.