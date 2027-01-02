---
title: "Finding Photos Fast with Smart Search & Visual AI"
description: "How to combine people, places, dates, cameras, folders, OCR text, and optional offline Visual Semantic Search in one query, tweak parsed filter chips, and save searches as Smart Albums."
category: "Guide"
order: 6
published: true
draft: false
ogImage: "images/semantic_v2.jpg"
coverImage: "images/semantic_v2.jpg"
coverAlt: "Smart Search results for 'monkey or butterfly in thailand <2010' showing parsed filter chips and matching photos"
coverPosition: "top left"
---

**Essentials Photo Gallery** combines structured metadata filters (people, places, dates, tags, folders, and camera EXIF) with optional offline **Visual Semantic Search** and **OCR** inside a single search bar. You can type natural queries, inspect how each part was parsed, adjust individual chips with a click, and save useful searches as live **Smart Albums**.

## Opening the Search Bar

To open the search bar directly above the Gallery:

- Click **Text search** on the **Home** or **Find** ribbon, or
- Press **`Ctrl + F`** while in the Gallery *(in Single Image View, `Ctrl + F` opens Fine Tune instead)*.

Click the **Pin** button near the right edge of the bar if you want it to stay open while you browse.

![Smart Search combining place, date, and visual AI](../../../../docs/images/semantic_v2.jpg)

## What You Can Search

Leave **Smart** toggled on next to the search box (on by default) to mix any combination of structured filters and visual concepts:

- **People:** `Alex`, `Alex Ava`, or `Alex NOT Ava` (photos of Alex without Ava).
- **Places & dates:** `thailand 2019`, `Cornwall <2015`, `Japan 2023..2025`, `14-16 March 2025`, or `last 30 days`.
- **Folders:** `folder:Screenshots`, `folder:"2026_03 Claremont Gardens"`, `NOT folder:Exports`, or `folder:A OR folder:B` (searching a screenshots folder automatically bypasses *Hide Docs & Screenshots*).
- **Boolean `OR` and `NOT`:** `dog or cat in park`, `beach NOT screenshot`.
- **Exact phrases & OCR text:** Wrap words in quotes like `"Golden Gate"` or `"invoice"` to match captions, filenames, tags, or recognised text inside signs, receipts, and documents.
- **Cameras, lenses, film profiles & EXIF:** `Fujifilm X100VI`, `iPhone`, `35mm`, `Classic Chrome`, `ISO > 3200`, `<= f/2.8`, `>20MP`, or `>50MB`.
- **Ratings & media types:** `>=4 stars`, `unrated`, `raw`, `videos`, `portrait`, or `landscape`.
- **Best shots:** Add `best shots` or `highlights` (such as `best shots 2025` or `highlights Cornwall`) to surface your sharpest, highest-rated keepers spread across distinct days.

Click **Smart** to turn smart parsing off whenever you want strict literal keyword matching instead.

## Real-World Query Examples

| Query | What It Matches |
| :--- | :--- |
| `monkey or butterfly in thailand <2010` | Geotagged or place-matched Thailand photos before 2010 containing monkeys or butterflies via Visual AI |
| `Alex NOT Ava 2022..2025` | Confirmed photos of Alex without Ava taken between 2022 and 2025 |
| `Fujifilm X100VI Classic Chrome <= f/2.8` | Shots from a specific camera and film profile taken at wide apertures |
| `iPhone >=4 stars 2025` | Highly rated phone photos from 2025 |
| `best shots Cornwall 2024` | Top-scored keepers from Cornwall in 2024, deduplicated across bursts |
| `"receipt" OR "invoice" 2025` | Photos or scans matching either word in captions, filenames, or OCR text from 2025 |
| `folder:Screenshots NOT "draft"` | Items directly inside a `Screenshots` folder excluding anything matching `"draft"` |
| `red bicycle Japan 2024` | Filters to Japan 2024 first, then scores visual matches for a red bicycle inside that subset |

## How Hybrid Visual Semantic Search Works

Structured search (people, places, dates, tags, folders, ratings, and EXIF) works out of the box with no extra downloads. To search untagged photos by describing what is in them (such as `monkey`, `red bicycle`, or `snowy bridge`), install the optional **Visual Semantic Search** add-on (powered by Apple MobileCLIP2) in **File → Options → Add-ons**. You can also install **Text-in-Photo OCR** there to index words inside receipts, signs, and documents.

For details on download sizes, what runs locally, and controlling indexing per folder in Folder Manager, see [Choosing Optional On-Device AI & ExifTool Add-ons](../optional-local-ai-addons/).

When a query mixes structured filters with visual terms, Essentials Photo Gallery runs the fast SQL filters first (for example, narrowing 500,000 photos down to `Thailand` + `<2010`) and runs visual similarity scoring only on that subset. That keeps hybrid queries fast and focused even on very large libraries.

## Checking and Tweaking Parsed Chips

As you type, a row of clickable chips appears beneath the search box showing how each part of your query was interpreted (**Person**, **Place**, **Date**, **Folder**, **Camera**, **Tag**, or **Visual search**):

- **Drop a filter:** Click **`×`** on any chip to remove that part without retyping the query.
- **Resolve ambiguous words:** If a word has multiple meanings, such as `May` (a person vs. the month of May) or `portrait` (portraits of people vs. vertical orientation), click the **`▾`** arrow on its chip to switch meanings.
- **Tune visual matches:** Drag the **AI** strictness slider on the right edge of the chip bar to widen or tighten Visual Semantic Search results live.

## Save Useful Searches as Smart Albums

If you run the same search regularly (such as `Alex >=4 stars`, `Fujifilm X100VI`, or a recurring trip), click **Save as Smart Album…** (or the **`★+`** icon) on the search bar.

Essentials Photo Gallery converts your current search into a live **Smart Album** in the left Navigation Pane alongside built-in views like **Recently Added**, **Favourites**, **Picked**, and **Rejected**. New matching photos added later appear automatically.

## Extra Tips

- **Hide clutter while browsing:** Open the **Filter** dropdown on the right of the search bar and turn on **Hide Docs & Screenshots** to keep receipts and phone screenshots out of everyday results (or switch to **Documents** / **Screenshots** when looking for them).
- **Click metadata instead of typing:** In the right-hand **Information** pane, clicking any **Camera**, **Lens**, **Film / Profile**, **Tag**, **Person**, or **Folder** segment filters the Gallery directly.
- **Prefer visual date browsing?** Click **Find → Date taken** for the calendar density heatmap and **Date repair** tools, or click **Date taken** in the Navigation Pane for **Visual Timeline**.
