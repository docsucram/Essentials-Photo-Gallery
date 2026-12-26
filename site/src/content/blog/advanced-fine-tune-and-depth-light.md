---
title: "Going Deeper with Advanced Fine Tune & Depth & Light"
description: "How to use RGB Tone Curves, the 8-band HSL Color Mixer, Smart Enhance, Regional Masks, .cube 3D LUTs, and Depth & Light bokeh, haze, and 3D virtual lighting."
category: "Guide"
order: 10
published: true
draft: false
ogImage: "images/release-0.14.0/fine-tune-advanced-curve.jpg"
coverImage: "images/release-0.14.0/fine-tune-advanced-curve.jpg"
coverAlt: "Advanced Fine Tune panel displaying the multi-channel RGB histogram and Tone Curve"
coverPosition: "top right"
---

When **Basic Fine Tune** is not quite enough—a harsh backlit portrait, a flat overcast sky, or a photo that needs targeted colour grading—toggle **Advanced** at the top of the **Fine Tune** panel (`Ctrl + F`). All controls run non-destructively while you work, and stay re-editable after saving.

## Expanded Histogram & Tonal Control

Switching to **Advanced** expands the histogram into a larger multi-channel **R / G / B** display so you can spot colour clipping in a single channel (such as blown reds in flowers or clipped blue skies).

You also gain finer tonal sliders alongside Brightness, Contrast, Shadows, and Highlights:

- **Smart Enhance:** A single adaptive slider that reads overall frame brightness to lift underexposed shadows, tame harsh highlights, add mild contrast, and boost skin-safe vibrance together.
- **Whites & Blacks:** Set the exact upper highlight and deep shadow endpoints without shifting midtones.
- **Structure:** Adds crisp high-frequency texture while automatically dialling back intensity on warm human skin and smooth bright skies, avoiding crunchy portraits or noisy sky bands.

![Advanced Fine Tune Tone Curve](../../../../docs/images/release-0.14.0/fine-tune-advanced-curve.jpg)

## Tone Curve (`RGB / R / G / B`)

Click directly on the **Tone Curve** to add control points and sculpt tonal response smoothly across shadows, midtones, and highlights. Switch between the master **RGB** curve and individual **Red**, **Green**, or **Blue** channels for subtle colour grading, or start from a built-in **S-Curve** preset.

## White Balance Presets & Pipette Eyedropper

Alongside the **Temperature** and **Tint** sliders, **Advanced** mode provides quick white balance presets and a **Pipette eyedropper**—click any surface that should be neutral grey or white (like a wall, shirt, or pavement) to remove mixed indoor colour casts quickly.

## 8-Band Color Mixer (HSL)

The **Color Mixer** lets you adjust **Hue**, **Saturation**, and **Luminance** independently across eight colour ranges. Use it to:

- Shift distracting neon greens in foliage toward calmer, filmic olive tones.
- Deepen a pale blue sky by pulling **Blue Luminance** slightly down.
- Brighten or soften skin tones gently without shifting the entire photo warmer or cooler.

## Precision Sharpening, Denoise & Atmospheric Finish

- **Sharpen Radius & Masking:** Adjust the sharpening radius from tight fine detail up to broader punch, and raise **Masking** to restrict sharpening strictly to real edges—leaving smooth skies and skin untouched.
- **Denoise Detail & Color:** Separate luminance noise reduction from chroma (colour-speckle) noise reduction, with a **Detail** slider controlling how strongly edges stay preserved.
- **Orton Glow & Golden Hour:** Add soft highlight bloom for dreamy landscapes or warm sunset glow weighted strictly toward bright highlights.
- **Film Grain:** Blend organic grain with adjustable **Amount** and **Size** to give digital photos or monochrome conversions natural texture.

## Regional Masking (`Whole | Subject | Bg | Sky`)

Rather than flattening an entire image to fix one bright sky or dark face, switch the target pill inside Fine Tune to **Subject**, **Bg** (background), or **Sky**:

- Each region keeps its own independent slider overrides while leaving the rest of the frame untouched.
- Toggle **Show mask** to preview exactly which pixels are targeted, and watch the live histogram restrict itself to the active region.
- Use the **Paint** and **Erase** edge-aware brush tools to refine tricky hair edges, tree lines, or horizons by hand.

![Regional Sky Masking](../../../../docs/images/release-0.14.0/fine-tune-regional-sky-mask.jpg)

## Importing Custom `.cube` 3D LUTs

If you already use cinema or photography **`.cube` 3D LUTs** from another editor, click **LUT…** inside Fine Tune's **Presets** section to import and apply them directly. Like the 15 built-in looks, imported LUTs blend continuously from `0%` to `200%` using the **Profile amount** slider.

## 3D Depth & Light

Switch to the **Depth & Light** panel for scene-aware adjustments driven by local depth and portrait matting models (100% offline):

- **Optical Bokeh Blur:** Set a target focal plane and soften the background with realistic specular highlight bloom, plus **Boundary shift** and **Feather** sliders to keep hair and shoulders crisp.
- **Atmospheric Depth Haze:** Add subtle warm or cool mist layered naturally behind foreground subjects.
- **Virtual 3D Studio Lights:** Place up to **three** draggable **Point**, **Spot**, or **Rim** lights directly on the photo. Reconstructed 3D surface normals wrap directional light around faces and clothing rather than washing out the frame flatly, paired with six one-click studio lighting presets and an ambient background dimmer.

![Depth & Light 3D Relighting](../../../../docs/images/release-0.15.0/depth-3d-relight.jpg)

*Looking for the faster day-to-day workflow? Start with [Everyday Editing with Fine Tune & Film Looks](../fine-tune-everyday-adjustments/).*
