---
title: "Everyday Editing with Fine Tune & Film Looks"
description: "A practical guide to everyday photo edits in Essentials Photo Gallery: Auto Adjust, Basic Fine Tune sliders, 15 built-in Film Looks, Copy/Paste adjustments, and reversible saves."
category: "Guide"
order: 9
published: true
draft: false
ogImage: "images/release-0.14.0/fine-tune-regional-sky-mask.jpg"
coverImage: "images/release-0.14.0/fine-tune-regional-sky-mask.jpg"
coverAlt: "Fine Tune panel beside a landscape photo with regional sky adjustments"
coverPosition: "top right"
---

Most everyday photos do not need a heavy desktop suite—just brighter shadows, a cleaner horizon, warmer skin tones, or a film-inspired look. **Essentials Photo Gallery** splits its editor into two layers: **Basic Fine Tune** for quick, approachable edits, and **Advanced Fine Tune** for deeper tonal and colour control.

This guide covers the everyday workflow, from one-click Auto Adjust to saving reversible edits without losing your original files.

## Opening Fine Tune (`Ctrl + F`)

In **Single Image View**, press **`Ctrl + F`** (or click **Fine tune** on the **Edit** ribbon) to open the **Fine Tune** panel in the right-hand dock.

At the top of **Basic** mode, a compact luminance histogram gives you a quick read on whether shadows are crushed against the left edge or highlights are clipped against the right.

For the fastest possible tweaks without even opening Single Image View, you can also apply **Quick Adjustments & Film Looks** directly in the Gallery with live hover previews.

## Start Quickly with Auto Adjust

Click **Auto adjust** on the **Edit** ribbon for a balanced starting point. Instead of blindly stretching every photo, it uses key-aware exposure and near-neutral white balance analysis so moody low-key or bright high-key shots stay natural.

Open the **Auto adjust ▾** dropdown to choose which of the seven passes you want active:

- Exposure & contrast
- Colour / white balance
- Detail / clarity
- Denoise
- Dehaze
- Straighten
- Perspective

## What the Basic Fine Tune Sliders Do

In **Basic** mode, every slider is tuned to stay forgiving on real photos:

- **Smart enhance:** An adaptive single slider that lifts underexposed shadows, tames harsh highlights, adds mild contrast, and boosts skin-safe vibrance together.
- **Brightness:** Lifts or lowers overall exposure using a gentle highlight roll-off so bright skies do not clip abruptly.
- **Contrast:** Adds punch with a filmic S-curve without turning shadow detail completely black.
- **Shadows & Highlights:** Pulls detail out of dark doorways or bright clouds independently using edge-aware smoothing so edges do not develop halos.
- **Clarity:** Boosts midtone local contrast for extra crispness on landscapes, architecture, and textures.
- **Colour temperature & Tint:** Shifts cool blue ↔ warm amber and green ↔ magenta in perceptual colour space.
- **Saturation (Vibrance):** Lifts muted blues and greens cleanly while protecting human skin tones so portraits do not turn orange.
- **Dehaze:** Cuts through atmospheric mist and washed-out distant hills.
- **Auto straighten & Angle:** Levels tilted horizons quickly.
- **Reduce noise & Sharpen:** Gently smooths high-ISO grain or restores crispness on soft shots.
- **Vignette:** Adds subtle corner darkening (or lightening) to pull focus inward.

![Basic Fine Tune panel](../../../../docs/images/blog/basic-fine-tune-panel.png)

*Tip:* Focus any slider and press the arrow keys to nudge by `1`, or hold **`Shift`** to step by `5`.

## Film Looks (15 Built-In Profiles)

Both the **Edit** ribbon **Effects** gallery and Fine Tune's **Look** menu share the same 15 built-in looks—ranging from subtle everyday polish to classic film emulations:

- **Everyday:** *As Shot*, *Natural*
- **Film:** *Classic Chrome*, *Classic Neg*, *Kodak Gold 200*
- **Portrait & Creative:** *Warm Portrait*, *Soft Editorial*, *Grand Pastel*
- **Landscape & Vintage:** *Vivid Landscape*, *Matte Vintage*
- **Cinema:** *Cool Cinema*, *CineStill 800T*
- **Black & White:** *Acros B&W*, *Ilford HP5 B&W*, *Sepia*

Every look blends continuously with a **Profile amount** slider from `0%` to `200%`, so you can dial a strong look back to a subtle `40%` hint or push it further for stylised shots.

## Comparing Before & After (`B`)

While editing, hold **`B`** at any time to peek at the untouched original image. Release **`B`** to return immediately to your edited view. You can also toggle the split-curtain comparison view to drag a divider across the photo side by side.

## Copying, Pasting & Saving Custom Presets

When you dial in a look you love across a set of photos from the same afternoon:

1. Press **`Ctrl + Shift + C`** on the edited photo to copy its adjustments.
2. Select one or more other photos in the Gallery and press **`Ctrl + Shift + V`** to paste them in a batch (you can pick which adjustment groups to apply).
3. To keep a look permanently across sessions, click **Save…** inside **Presets** to create a **Custom Edit Preset**. Custom presets automatically strip photo-specific framing (crop, straighten, perspective, and mask strokes) so applying a preset never messes up another photo's composition.

## Saving Safely (Original Images Backups & Re-Editing)

Saving an edited photo always protects your untouched original first:

- **Save (over original):** Copies the untouched file into your centralised `Original Images` folder before writing the edited photo. Because parametric edits (**Fine Tune**, **Crop**, **Perspective**, **Depth & Light**, and **Film Looks**) also store their slider recipe in the catalog, reopening the photo later lets you re-edit from the untouched original without repeat JPEG compression loss.
- **Save as Copy:** Leaves the original file completely untouched and writes a new edited file alongside it, preserving EXIF camera details and existing XMP metadata.
- **Revert to original:** Restores the untouched backup anytime from Single Image View or Gallery View.

*Ready for RGB Tone Curves, the 8-band Color Mixer, Regional Sky/Subject masks, `.cube` 3D LUTs, and virtual studio lighting? Read [Going Deeper with Advanced Fine Tune & Depth & Light](../advanced-fine-tune-and-depth-light/).*
