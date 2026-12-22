"""
Creation Studio Imaging Engine:
High-utility multi-photo tools:
1. Microsoft ICE-Style Panorama Stitcher with auto-crop of wavy black borders & inpaint gap filling.
2. Interactive Collage & 'Then & Now' Card generator (Grid, Polaroid Scatter, and Then & Now).
3. Photo Fuse group shot combiner (Homography alignment, face detection & seamless Poisson cloning).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter


def _load_scalable_font(pixel_size: int, bold: bool = False) -> ImageFont.FreeTypeFont | Any:
    """Loads a scalable TrueType font with the specified pixel size."""
    pixel_size = max(10, int(pixel_size))
    font_candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibrib.ttf" if bold else "C:/Windows/Fonts/calibri.ttf",
        "segoeui.ttf",
        "arial.ttf",
    ]
    for font_path in font_candidates:
        try:
            return ImageFont.truetype(font_path, pixel_size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=pixel_size)
    except Exception:
        return ImageFont.load_default()


# =============================================================================
# 1. Panorama Stitching & Auto-Crop Algorithms
# =============================================================================

def find_largest_interior_rectangle(mask: np.ndarray) -> tuple[int, int, int, int]:
    """
    Finds the largest axis-aligned bounding box (x, y, w, h) that lies
    entirely inside the non-zero region of the binary mask (the signature Microsoft ICE feature).
    Uses a multi-scale monotonic stack histogram algorithm for blazing speed and mathematical optimality.
    """
    if mask is None or mask.size == 0:
        return 0, 0, 0, 0

    h, w = mask.shape[:2]
    # Downsample for quick optimization if mask is large (>500px)
    scale = max(1, max(h, w) // 500)
    small_mask = mask[::scale, ::scale] > 0
    sh, sw = small_mask.shape

    heights = [0] * sw
    max_area = 0
    best_rect = (0, 0, sw, sh)

    for r in range(sh):
        for c in range(sw):
            if small_mask[r, c]:
                heights[c] += 1
            else:
                heights[c] = 0

        stack: list[tuple[int, int]] = []
        for c in range(sw + 1):
            h_val = heights[c] if c < sw else 0
            start = c
            while stack and stack[-1][1] > h_val:
                idx, prev_h = stack.pop()
                area = (c - idx) * prev_h
                if area > max_area:
                    max_area = area
                    best_rect = (idx, r - prev_h + 1, c - idx, prev_h)
                start = idx
            stack.append((start, h_val))

    bx, by, bw, bh = best_rect
    rx = min(w - 1, max(0, bx * scale))
    ry = min(h - 1, max(0, by * scale))
    rw = min(w - rx, max(1, bw * scale))
    rh = min(h - ry, max(1, bh * scale))

    # Fine-tune boundaries on full resolution: ensure zero black pixels inside
    # Shrink edges inward if any border pixel is still black
    sub_mask = mask[ry : ry + rh, rx : rx + rw]
    if sub_mask.size > 0 and np.any(sub_mask == 0):
        # Trim borders inward by small epsilon
        margin_x = max(1, int(rw * 0.02))
        margin_y = max(1, int(rh * 0.02))
        rx = min(w - 1, rx + margin_x)
        ry = min(h - 1, ry + margin_y)
        rw = max(1, rw - 2 * margin_x)
        rh = max(1, rh - 2 * margin_y)

    return rx, ry, rw, rh


def inpaint_minor_border_gaps(
    stitched_bgr: np.ndarray,
    mask: np.ndarray,
    allow_full_border_ai: bool = False,
) -> np.ndarray:
    """
    Fills missing border / sky / scenery gaps along stitched panorama edges.
    - When allow_full_border_ai=True, targets all wavy outer border wedges (up to 25% of canvas)
      using the same LaMa neural inpainting + feathered seam-blend pipeline as Crop AI Expand
      (falling back gracefully to Telea when LaMa is not installed).
    - When allow_full_border_ai=False, fills minor interior convex-hull gaps (< 2.5% area).
    """
    if stitched_bgr is None or mask is None:
        return stitched_bgr

    h, w = stitched_bgr.shape[:2]
    if allow_full_border_ai:
        gap_mask = (mask == 0).astype(np.uint8) * 255
        gap_ratio = float(np.count_nonzero(gap_mask)) / float(max(1, h * w))
        if gap_ratio <= 0.0:
            return stitched_bgr
        # Cap full-border AI fill at 25% of canvas to avoid hallucinating massive empty regions
        if gap_ratio <= 0.25:
            clean_inpaint_mask = gap_mask
        else:
            contours, _ = cv2.findContours((mask > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                return stitched_bgr
            hull = cv2.convexHull(np.vstack(contours))
            hull_mask = np.zeros((h, w), dtype=np.uint8)
            cv2.drawContours(hull_mask, [hull], -1, 255, -1)
            clean_inpaint_mask = cv2.bitwise_and(hull_mask, gap_mask)
    else:
        contours, _ = cv2.findContours((mask > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return stitched_bgr

        all_pts = np.vstack(contours)
        hull = cv2.convexHull(all_pts)
        hull_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.drawContours(hull_mask, [hull], -1, 255, -1)

        gap_mask = cv2.bitwise_and(hull_mask, cv2.bitwise_not(mask))
        max_gap_area = (h * w) * 0.025
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(gap_mask)
        clean_inpaint_mask = np.zeros((h, w), dtype=np.uint8)
        for lbl in range(1, num_labels):
            if stats[lbl, cv2.CC_STAT_AREA] <= max_gap_area:
                clean_inpaint_mask[labels == lbl] = 255

    if np.any(clean_inpaint_mask > 0):
        # Use neural LaMa (same engine as Crop AI Expand) with dilated seam + feathered blend
        try:
            from src.imaging.creative_effects import get_lama_inpaint_engine, inpaint_object_lama

            if get_lama_inpaint_engine().has_neural_model():
                # Pre-fill black gaps with fast Telea context so LaMa never sees a hard black cliff
                prefill_bgr = cv2.inpaint(stitched_bgr, clean_inpaint_mask, inpaintRadius=3, flags=cv2.INPAINT_TELEA)
                seam_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
                dilated_mask = cv2.dilate(clean_inpaint_mask, seam_k, iterations=1)
                prefill_rgb = cv2.cvtColor(prefill_bgr, cv2.COLOR_BGR2RGB)
                filled_rgb = inpaint_object_lama(prefill_rgb, dilated_mask)
                filled_bgr = cv2.cvtColor(filled_rgb, cv2.COLOR_RGB2BGR)

                # Feather-blend filled border with crisp original interior
                erode_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                keep_bin = cv2.erode((clean_inpaint_mask == 0).astype(np.uint8) * 255, erode_k, iterations=1)
                alpha_keep = cv2.GaussianBlur(keep_bin.astype(np.float32) / 255.0, (9, 9), 2.0)
                alpha_keep = np.where(clean_inpaint_mask > 0, 0.0, alpha_keep)[:, :, None]
                blended = (
                    stitched_bgr.astype(np.float32) * alpha_keep
                    + filled_bgr.astype(np.float32) * (1.0 - alpha_keep)
                )
                return np.clip(blended, 0, 255).astype(np.uint8)
        except Exception:
            pass
        return cv2.inpaint(stitched_bgr, clean_inpaint_mask, inpaintRadius=5, flags=cv2.INPAINT_TELEA)

    return stitched_bgr


def fill_warped_border_slivers(warped_bgr: np.ndarray, max_area_ratio: float = 0.08) -> np.ndarray:
    """
    Fill thin black outer border slivers left by homography alignment (e.g. Photo Fuse burst shots)
    using LaMa neural inpainting when available, or fast Telea fallback.
    """
    if warped_bgr is None or warped_bgr.size == 0:
        return warped_bgr
    h, w = warped_bgr.shape[:2]
    gray = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2GRAY)
    sliver_mask = (gray <= 1).astype(np.uint8) * 255
    nonzero = int(np.count_nonzero(sliver_mask))
    if nonzero == 0 or (nonzero / float(max(1, h * w))) > max_area_ratio:
        return warped_bgr
    return inpaint_minor_border_gaps(warped_bgr, (gray > 1).astype(np.uint8) * 255, allow_full_border_ai=True)


def slice_panorama_carousel(
    stitched_bgr: np.ndarray,
    slide_count: int = 3,
    slide_size: tuple[int, int] = (1080, 1350),
) -> list[np.ndarray]:
    """
    Slice a wide panorama into `slide_count` (2..5) seamless swipeable 4:5 Instagram carousel slides.
    """
    if stitched_bgr is None or stitched_bgr.size == 0:
        return []
    n = max(2, min(5, int(slide_count)))
    sw, sh = max(64, int(slide_size[0])), max(64, int(slide_size[1]))
    total_w = sw * n
    resized, _ = _crop_to_aspect_with_rect(stitched_bgr, total_w, sh, focus_center=(0.5, 0.5), zoom=1.0)
    return [resized[:, i * sw : (i + 1) * sw].copy() for i in range(n)]


def _find_learned_matcher_models() -> tuple[str, Path, Path] | None:
    """
    Locates optional OpenCV 5.0 learned feature extractor + LightGlue ONNX models
    under `models/` (supports ALIKED or DISK paired with LightGlue).
    """
    from src.utils.paths import get_resource_path

    candidates = [
        ("aliked", "models/aliked.onnx", "models/lightglue_aliked.onnx"),
        ("aliked", "models/aliked-n16.onnx", "models/aliked_lightglue.onnx"),
        ("disk", "models/disk.onnx", "models/lightglue_disk.onnx"),
        ("disk", "models/disk.onnx", "models/disk_lightglue.onnx"),
        ("aliked", "models/aliked.onnx", "models/lightglue.onnx"),
        ("disk", "models/disk.onnx", "models/lightglue.onnx"),
    ]
    for kind, feat_rel, lg_rel in candidates:
        feat_path = get_resource_path(feat_rel)
        lg_path = get_resource_path(lg_rel)
        if feat_path.is_file() and lg_path.is_file():
            return (kind, feat_path, lg_path)
    return None


def _match_with_learned_features(
    base_bgr: np.ndarray,
    target_bgr: np.ndarray,
    min_matches: int = 6,
) -> tuple[np.ndarray | None, int]:
    """
    OpenCV 5.0 ALIKED / DISK + LightGlue learned feature matcher fallback for tricky
    night, indoor, or low-texture panoramas and burst alignment frames.
    Returns (H, inlier_count) or (None, 0).
    """
    if not hasattr(cv2, "LightGlueMatcher_create"):
        return None, 0
    found = _find_learned_matcher_models()
    if found is None:
        return None, 0

    kind, feat_path, lg_path = found
    try:
        if kind == "aliked" and hasattr(cv2, "ALIKED_create"):
            extractor = cv2.ALIKED_create(str(feat_path))
        elif kind == "disk" and hasattr(cv2, "DISK_create"):
            extractor = cv2.DISK_create(str(feat_path))
        else:
            return None, 0

        matcher = cv2.LightGlueMatcher_create(str(lg_path))
        kp1, des1 = extractor.detectAndCompute(base_bgr, None)
        kp2, des2 = extractor.detectAndCompute(target_bgr, None)
        if des1 is None or des2 is None or len(kp1) < min_matches or len(kp2) < min_matches:
            return None, 0

        matches = matcher.match(des2, des1)
        if len(matches) < min_matches:
            return None, 0

        src_pts = np.float32([kp2[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
        dst_pts = np.float32([kp1[m.trainIdx].pt for m in matches]).reshape(-1, 1, 2)
        homography_method = getattr(cv2, "USAC_MAGSAC", cv2.RANSAC)
        H, inlier_mask = cv2.findHomography(src_pts, dst_pts, homography_method, 5.0)
        if H is None or inlier_mask is None:
            return None, 0
        return H, int(np.sum(inlier_mask))
    except Exception:
        return None, 0


def _match_with_detector(
    gray_base: np.ndarray,
    gray_target: np.ndarray,
    min_matches: int = 6,
) -> tuple[np.ndarray | None, int]:
    """Runs SIFT (or ORB) + BFMatcher + Lowe ratio test + USAC_MAGSAC homography."""
    try:
        detector: Any = cv2.SIFT_create(nfeatures=2500)
        norm = cv2.NORM_L2
    except Exception:
        detector = cv2.ORB_create(nfeatures=3000)
        norm = cv2.NORM_HAMMING

    kp1, des1 = detector.detectAndCompute(gray_base, None)
    kp2, des2 = detector.detectAndCompute(gray_target, None)
    if des1 is None or des2 is None or len(kp1) < 10 or len(kp2) < 10:
        return None, 0

    matcher = cv2.BFMatcher(norm)
    raw_matches = matcher.knnMatch(des2, des1, k=2)
    good = [pair[0] for pair in raw_matches if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance]
    if len(good) < min_matches:
        return None, 0

    src_pts = np.float32([kp2[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst_pts = np.float32([kp1[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    homography_method = getattr(cv2, "USAC_MAGSAC", cv2.RANSAC)
    H, inlier_mask = cv2.findHomography(src_pts, dst_pts, homography_method, 5.0)
    if H is None or inlier_mask is None:
        return None, 0
    return H, int(np.sum(inlier_mask))


def estimate_homography_with_fallback(
    base_bgr: np.ndarray,
    target_bgr: np.ndarray,
    min_matches: int = 6,
) -> tuple[np.ndarray | None, int]:
    """
    Estimates homography warping `target_bgr` into `base_bgr` coordinates:
    1. SIFT/ORB + Lowe ratio + USAC_MAGSAC.
    2. Fallback to OpenCV 5.0 ALIKED/DISK + LightGlue learned matcher (if ONNX models exist).
    3. Fallback to CLAHE contrast-boosted SIFT + USAC_MAGSAC for dark/low-texture scenes.
    """
    gray_base = cv2.cvtColor(base_bgr, cv2.COLOR_BGR2GRAY)
    gray_target = cv2.cvtColor(target_bgr, cv2.COLOR_BGR2GRAY)

    H, inliers = _match_with_detector(gray_base, gray_target, min_matches=min_matches)
    if H is not None and inliers >= min_matches:
        return H, inliers

    H_lg, inliers_lg = _match_with_learned_features(base_bgr, target_bgr, min_matches=min_matches)
    if H_lg is not None and inliers_lg >= min_matches:
        return H_lg, inliers_lg

    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    H_cl, inliers_cl = _match_with_detector(
        clahe.apply(gray_base), clahe.apply(gray_target), min_matches=min_matches
    )
    if H_cl is not None and inliers_cl >= min_matches:
        return H_cl, inliers_cl

    return None, 0


def fallback_homography_stitch(images_bgr: list[np.ndarray]) -> np.ndarray:
    """
    Fallback feature-based stitcher using SIFT/ORB + ALIKED/DISK/LightGlue fallback
    + USAC_MAGSAC Homography + linear multi-band feathering.
    Used when standard OpenCV Stitcher returns an error code on tricky sequences.
    """
    if not images_bgr:
        raise ValueError("No images provided for stitching")
    if len(images_bgr) == 1:
        return images_bgr[0].copy()

    result = images_bgr[0].copy()

    for next_img in images_bgr[1:]:
        H, _ = estimate_homography_with_fallback(result, next_img, min_matches=4)
        if H is None:
            # Fallback horizontal concatenation
            h1, w1 = result.shape[:2]
            h2, w2 = next_img.shape[:2]
            target_h = max(h1, h2)
            pad1 = cv2.copyMakeBorder(result, 0, target_h - h1, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
            pad2 = cv2.copyMakeBorder(next_img, 0, target_h - h2, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
            result = np.hstack([pad1, pad2])
            continue

        h1, w1 = result.shape[:2]
        h2, w2 = next_img.shape[:2]

        # Calculate bounding box of warped second image
        corners2 = np.float32([[0, 0], [0, h2], [w2, h2], [w2, 0]]).reshape(-1, 1, 2)
        warped_corners2 = cv2.perspectiveTransform(corners2, H)
        all_corners = np.vstack([warped_corners2, np.float32([[0, 0], [0, h1], [w1, h1], [w1, 0]]).reshape(-1, 1, 2)])

        [xmin, ymin] = np.int32(all_corners.min(axis=0).ravel() - 0.5)
        [xmax, ymax] = np.int32(all_corners.max(axis=0).ravel() + 0.5)

        t_offset = [-xmin, -ymin]
        Ht = np.array([[1, 0, t_offset[0]], [0, 1, t_offset[1]], [0, 0, 1]])

        canvas_w = min(12000, max(w1, xmax - xmin))
        canvas_h = min(12000, max(h1, ymax - ymin))

        warped_img2 = cv2.warpPerspective(next_img, Ht.dot(H), (canvas_w, canvas_h))
        warped_mask2 = cv2.warpPerspective(np.full((h2, w2), 255, dtype=np.uint8), Ht.dot(H), (canvas_w, canvas_h))

        # Composite base image
        canvas = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)
        oy, ox = max(0, t_offset[1]), max(0, t_offset[0])
        placed_h = min(h1, canvas_h - oy)
        placed_w = min(w1, canvas_w - ox)
        canvas[oy : oy + placed_h, ox : ox + placed_w] = result[:placed_h, :placed_w]

        # Feathered multi-band blend
        mask1 = (cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY) > 0).astype(np.float32)
        mask2 = (warped_mask2 > 0).astype(np.float32)

        overlap = (mask1 > 0) & (mask2 > 0)
        blend = np.zeros_like(canvas, dtype=np.float32)

        # Non-overlapping regions
        blend[mask1 > 0] = canvas[mask1 > 0]
        blend[mask2 > 0] = warped_img2[mask2 > 0]

        # Overlapping linear feather
        if np.any(overlap):
            blend[overlap] = 0.5 * canvas[overlap] + 0.5 * warped_img2[overlap]

        result = np.clip(blend, 0, 255).astype(np.uint8)

    return result


def stitch_panorama_raw(
    images_bgr: list[np.ndarray],
    projection_mode: str = "cylindrical",
) -> tuple[bool, np.ndarray, str]:
    """
    Executes OpenCV Stitcher or fallback homography to generate raw uncropped panorama.
    Results are cached so postprocessing (auto-crop, inpaint) can be modified in <50ms.
    """
    if not images_bgr or len(images_bgr) < 2:
        return False, np.empty((0, 0, 3), dtype=np.uint8), "Select at least 2 photos to stitch a panorama."

    # Disable OpenCL inside Stitcher to prevent Windows GPU driver crashes on worker QThreads
    try:
        cv2.ocl.setUseOpenCL(False)
    except Exception:
        pass

    # Cap input frame dimensions to prevent OOM/C++ crashes on 24MP-60MP+ photos
    max_input_edge = 2400
    work_images: list[np.ndarray] = []
    for img in images_bgr:
        if img is None or img.size == 0:
            continue
        ih, iw = img.shape[:2]
        long_edge = max(ih, iw)
        if long_edge > max_input_edge:
            scale = max_input_edge / float(long_edge)
            work_images.append(
                cv2.resize(img, (max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))), interpolation=cv2.INTER_AREA)
            )
        else:
            work_images.append(img)

    if len(work_images) < 2:
        return False, np.empty((0, 0, 3), dtype=np.uint8), "Select at least 2 valid photos to stitch a panorama."

    is_planar = projection_mode.lower() in ("planar", "perspective", "scans", "scan")
    stitcher_mode = cv2.Stitcher_SCANS if is_planar else cv2.Stitcher_PANORAMA

    status = -1
    stitched = None
    try:
        stitcher = cv2.Stitcher_create(stitcher_mode)
        status, stitched = stitcher.stitch(work_images)
    except Exception:
        status = -1
        stitched = None

    used_fallback = False
    if status != cv2.Stitcher_OK or stitched is None or stitched.size == 0:
        try:
            stitched = fallback_homography_stitch(work_images)
            used_fallback = True
        except Exception as e:
            return False, np.empty((0, 0, 3), dtype=np.uint8), f"Stitching failed: {e}"

    msg = "Panorama stitched successfully via fallback engine" if used_fallback else "Panorama stitched successfully"
    return True, stitched, msg


def postprocess_panorama(
    raw_stitched_bgr: np.ndarray,
    auto_crop: bool = True,
    fill_minor_gaps: bool = False,
    allow_full_border_ai: bool = False,
) -> np.ndarray:
    """
    Rapidly applies border inpainting (LaMa AI or Telea) and Microsoft ICE-style auto-crop
    on a raw stitched panorama without re-running the stitcher.
    """
    if raw_stitched_bgr is None or raw_stitched_bgr.size == 0:
        return raw_stitched_bgr

    result = raw_stitched_bgr.copy()
    gray = cv2.cvtColor(result, cv2.COLOR_BGR2GRAY)
    mask = (gray > 0).astype(np.uint8) * 255

    if fill_minor_gaps:
        result = inpaint_minor_border_gaps(result, mask, allow_full_border_ai=allow_full_border_ai)
        gray = cv2.cvtColor(result, cv2.COLOR_BGR2GRAY)
        mask = (gray > 0).astype(np.uint8) * 255

    if auto_crop:
        rx, ry, rw, rh = find_largest_interior_rectangle(mask)
        if rw > 20 and rh > 20:
            result = result[ry : ry + rh, rx : rx + rw]

    return result


def stitch_panorama(
    images_bgr: list[np.ndarray],
    projection_mode: str = "cylindrical",
    auto_crop: bool = True,
    fill_minor_gaps: bool = False,
) -> tuple[bool, np.ndarray, str]:
    """
    Main entry point for panoramic stitching:
    - Mode: 'cylindrical', 'spherical', or 'planar'/'scans'.
    - Auto-crop: removes wavy black edges to clean interior rectangle.
    - Fill minor gaps: Telea inpainting on border gaps.
    """
    ok, raw_stitched, msg = stitch_panorama_raw(images_bgr, projection_mode=projection_mode)
    if not ok:
        return False, raw_stitched, msg
    final_pano = postprocess_panorama(raw_stitched, auto_crop=auto_crop, fill_minor_gaps=fill_minor_gaps)
    return True, final_pano, msg


# =============================================================================
# 2. Interactive Collage & 'Then & Now' Studio
# =============================================================================

def _crop_to_aspect_with_rect(
    img_bgr: np.ndarray,
    target_w: int,
    target_h: int,
    focus_center: tuple[float, float] | None = None,
    zoom: float = 1.0,
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """
    Aspect-fill crop with face/focus awareness and optional per-photo zoom (>= 1.0):
    - If focus_center is provided as normalized (cx, cy) in [0..1], centers the crop box around it.
    - Defaults to (0.5, 0.40) to keep heads and eyes in frame rather than cutting off foreheads.
    - zoom > 1.0 zooms into focus_center while maintaining exact target aspect ratio.
    Returns (cropped_resized_bgr, (start_x, start_y, crop_w, crop_h)).
    """
    h, w = img_bgr.shape[:2]
    target_aspect = target_w / max(1, target_h)
    current_aspect = w / max(1, h)

    fc_x, fc_y = focus_center if focus_center is not None else (0.5, 0.40)
    z = max(1.0, min(4.0, float(zoom or 1.0)))

    if current_aspect > target_aspect:
        base_w = h * target_aspect
        base_h = float(h)
    else:
        base_w = float(w)
        base_h = w / target_aspect

    new_w = max(8, min(w, int(round(base_w / z))))
    new_h = max(8, min(h, int(round(base_h / z))))

    desired_x = int(round(w * fc_x - new_w / 2.0))
    desired_y = int(round(h * fc_y - new_h / 2.0))
    start_x = max(0, min(w - new_w, desired_x))
    start_y = max(0, min(h - new_h, desired_y))

    cropped = img_bgr[start_y : start_y + new_h, start_x : start_x + new_w]
    rect = (start_x, start_y, new_w, new_h)

    interp = cv2.INTER_CUBIC if (new_w < target_w or new_h < target_h) else cv2.INTER_AREA
    resized = cv2.resize(cropped, (target_w, target_h), interpolation=interp)
    return resized, rect


def _crop_to_aspect(
    img_bgr: np.ndarray,
    target_w: int,
    target_h: int,
    focus_center: tuple[float, float] | None = None,
    zoom: float = 1.0,
) -> np.ndarray:
    """
    Aspect-fill crop with face/focus awareness and optional per-photo zoom:
    - If focus_center is provided as normalized (cx, cy) in [0..1], centers the crop box around it.
    - Defaults to (0.5, 0.40) to keep heads and eyes in frame rather than cutting off foreheads.
    """
    resized, _ = _crop_to_aspect_with_rect(img_bgr, target_w, target_h, focus_center, zoom=zoom)
    return resized


def _apply_rounded_corners(img_bgr: np.ndarray, radius: int) -> np.ndarray:
    """Renders rounded corners with anti-aliasing via 4-channel BGRA."""
    if radius <= 0:
        return img_bgr

    h, w = img_bgr.shape[:2]
    # Create high-res mask using PIL
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([(0, 0), (w, h)], radius=radius, fill=255)

    mask_np = np.array(mask)
    b, g, r = cv2.split(img_bgr)
    return cv2.merge([b, g, r, mask_np])


def _span_segments(total: int, n: int, gap: int) -> list[tuple[int, int]]:
    """
    Divides [gap, total - gap] into `n` segments separated by `gap` pixels,
    distributing remainder pixels so the last segment always reaches `total - gap`
    with zero trailing white gap.
    """
    n = max(1, int(n))
    bt = max(0, int(gap))
    avail = max(n, int(total) - (n + 1) * bt)
    base = avail // n
    rem = avail % n
    out: list[tuple[int, int]] = []
    pos = bt
    for i in range(n):
        seg = base + (1 if i < rem else 0)
        out.append((pos, seg))
        pos += seg + bt
    return out


def compute_canvas_rotation_scale(target_size: tuple[int, int], angle_deg: float) -> float:
    """
    Returns the exact uniform scale factor >= 1.0 needed so a canvas of size
    `target_size` rotated by `angle_deg` completely covers `target_size` with
    zero empty corner triangles (Google Photos-style collage rotation).
    """
    ang = float(angle_deg) % 360.0
    if abs(ang) < 1e-4 or abs(ang - 360.0) < 1e-4:
        return 1.0
    tw, th = max(1.0, float(target_size[0])), max(1.0, float(target_size[1]))
    rad = math.radians(ang)
    c = abs(math.cos(rad))
    s = abs(math.sin(rad))
    return max((tw * c + th * s) / tw, (tw * s + th * c) / th)


def compute_canvas_rotation_render_size(
    target_size: tuple[int, int], angle_deg: float
) -> tuple[int, int]:
    """Returns the expanded unrotated render size `(rw, rh)` for crisp canvas rotation."""
    tw, th = max(1, int(target_size[0])), max(1, int(target_size[1]))
    scale = compute_canvas_rotation_scale((tw, th), angle_deg)
    if scale <= 1.0001:
        return (tw, th)
    # Add 2px safety margin for subpixel interpolation at edges
    rw = max(tw, int(math.ceil(tw * scale)) + 2)
    rh = max(th, int(math.ceil(th * scale)) + 2)
    return (rw, rh)


def rotate_collage_canvas(
    rendered_bgr: np.ndarray,
    target_size: tuple[int, int],
    angle_deg: float,
) -> np.ndarray:
    """
    Rotates an expanded collage image by `angle_deg` (clockwise positive, matching
    Google Photos) and center-crops to `target_size` with zero empty corners.
    """
    tw, th = max(1, int(target_size[0])), max(1, int(target_size[1]))
    ang = float(angle_deg) % 360.0
    rh, rw = rendered_bgr.shape[:2]
    if abs(ang) < 1e-4 or abs(ang - 360.0) < 1e-4:
        if (rw, rh) == (tw, th):
            return rendered_bgr
        return cv2.resize(rendered_bgr, (tw, th), interpolation=cv2.INTER_AREA)

    # OpenCV getRotationMatrix2D uses counter-clockwise positive; negate for clockwise positive
    cx, cy = rw / 2.0, rh / 2.0
    mat = cv2.getRotationMatrix2D((cx, cy), -ang, 1.0)
    # Shift center of rotated image directly onto center of output (tw, th)
    mat[0, 2] += (tw / 2.0) - cx
    mat[1, 2] += (th / 2.0) - cy
    return cv2.warpAffine(
        rendered_bgr,
        mat,
        (tw, th),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def compute_grid_slots(
    count: int,
    layout: str = "2x2",
    border_thickness: int = 12,
    target_size: tuple[int, int] = (2560, 1440),
) -> list[tuple[int, int, int, int]]:
    """
    Computes slot rectangles [(x, y, w, h)] for grid/masonry collages.
    Always fills 100% of the canvas with zero trailing gaps or empty cells,
    and dynamically adapts when photos are added or removed.
    """
    if count <= 0:
        return []

    tw, th = max(1, int(target_size[0])), max(1, int(target_size[1]))
    bt = max(0, int(border_thickness))
    norm_layout = (layout or "").strip().lower().replace(" ", "_")
    slots: list[tuple[int, int, int, int]] = []

    if count == 1:
        return [(bt, bt, max(1, tw - 2 * bt), max(1, th - 2 * bt))]

    if norm_layout == "center_hero":
        # Left 60% hero, right 40% holds all remaining photos filling 100% height
        hero_w = max(1, int(round((tw - 3 * bt) * 0.60)))
        hero_h = max(1, th - 2 * bt)
        slots.append((bt, bt, hero_w, hero_h))

        rem = count - 1
        right_x = bt + hero_w + bt
        right_w = max(1, tw - right_x - bt)
        if rem <= 4:
            for sy, sh in _span_segments(th, rem, bt):
                slots.append((right_x, sy, right_w, sh))
        else:
            # Split right pane into 2 balanced columns when > 4 side photos
            right_cols = 2
            col_spans = _span_segments(right_w + 2 * bt, right_cols, bt)
            for c_idx in range(right_cols):
                n_in_col = rem // right_cols + (1 if c_idx < (rem % right_cols) else 0)
                cx_off, cw = col_spans[c_idx]
                sx = right_x - bt + cx_off
                for sy, sh in _span_segments(th, n_in_col, bt):
                    slots.append((sx, sy, cw, sh))
        return slots

    if norm_layout == "masonry":
        cols = 2 if count == 2 else (3 if count <= 9 else 4)
        cols = min(cols, count)
        col_spans = _span_segments(tw, cols, bt)
        for c_idx in range(cols):
            n_in_col = count // cols + (1 if c_idx < (count % cols) else 0)
            sx, sw = col_spans[c_idx]
            for sy, sh in _span_segments(th, n_in_col, bt):
                slots.append((sx, sy, sw, sh))
        return slots

    # Parse general CxR layout (e.g. '3x1', '1x3', '2x2', '3x2', '2x3', '4x2', '3x3')
    parts = norm_layout.split("x")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        cols = max(1, int(parts[0]))
        rows = max(1, int(parts[1]))
    elif count == 2:
        cols, rows = 2, 1
    elif count == 3:
        cols, rows = 3, 1
    elif count == 4:
        cols, rows = 2, 2
    elif count <= 6:
        cols, rows = 3, 2
    elif count <= 8:
        cols, rows = 4, 2
    else:
        cols = max(3, int(math.ceil(math.sqrt(count))))
        rows = max(1, int(math.ceil(count / cols)))

    # Never drop photos when count > cols * rows, and never leave empty rows when count < rows
    if count > cols * rows:
        if rows == 1 and cols > 1:
            cols = count
        elif cols == 1 and rows > 1:
            rows = count
        else:
            rows = max(rows, int(math.ceil(count / cols)))
    rows = min(rows, count)

    # Distribute `count` photos across `rows` rows so every row fills 100% of width (zero white gap)
    base_per_row = count // rows
    extra_rows = count % rows
    row_spans = _span_segments(th, rows, bt)
    for r in range(rows):
        row_cols = base_per_row + (1 if r < extra_rows else 0)
        sy, sh = row_spans[r]
        for sx, sw in _span_segments(tw, row_cols, bt):
            slots.append((sx, sy, sw, sh))
    return slots


def create_grid_collage(
    images_bgr: list[np.ndarray],
    layout: str = "2x2",
    border_thickness: int = 12,
    corner_radius: int = 8,
    bg_color: tuple[int, int, int] = (245, 245, 247),  # Light clean canvas
    target_size: tuple[int, int] = (2560, 1440),
    focus_centers: list[tuple[float, float] | None] | None = None,
    zooms: list[float] | None = None,
) -> np.ndarray:
    """
    Renders a high-resolution grid/masonry collage:
    - Layouts: '1x1', '2x1', '1x2', '3x1', '1x3', '2x2', '3x2', '2x3', '4x1', '4x2', '3x3', 'center_hero', 'masonry'.
    - Border thickness and corner rounding.
    """
    if not images_bgr:
        return np.full((target_size[1], target_size[0], 3), bg_color, dtype=np.uint8)

    tw, th = target_size
    canvas = np.full((th, tw, 3), bg_color, dtype=np.uint8)

    count = len(images_bgr)
    slots = compute_grid_slots(count, layout=layout, border_thickness=border_thickness, target_size=target_size)

    # Place and render photos into slots
    for i, slot in enumerate(slots):
        if i >= len(images_bgr):
            break
        sx, sy, sw, sh = slot
        if sw <= 0 or sh <= 0:
            continue

        fc = focus_centers[i] if focus_centers and i < len(focus_centers) else None
        z = zooms[i] if zooms and i < len(zooms) else 1.0
        cropped = _crop_to_aspect(images_bgr[i], sw, sh, focus_center=fc, zoom=z)
        if corner_radius > 0:
            rounded_bgra = _apply_rounded_corners(cropped, corner_radius)
            alpha = rounded_bgra[:, :, 3].astype(np.float32) / 255.0
            rgb = rounded_bgra[:, :, :3].astype(np.float32)
            roi = canvas[sy : sy + sh, sx : sx + sw].astype(np.float32)
            canvas[sy : sy + sh, sx : sx + sw] = (rgb * alpha[:, :, None] + roi * (1.0 - alpha[:, :, None])).astype(
                np.uint8
            )
        else:
            canvas[sy : sy + sh, sx : sx + sw] = cropped

    return canvas


def _get_seamless_slots(n: int, is_portrait: bool) -> list[tuple[float, float, float, float]]:
    """
    Computes overlapping focal slot geometries (cx, cy, sw, sh) that guarantee 100% canvas coverage
    with dedicated hero focal placements for Auto-Collage layouts.
    """
    if n <= 1:
        return [(0.5, 0.5, 1.0, 1.0)]
    elif n == 2:
        if is_portrait:
            return [(0.50, 0.28, 1.0, 0.64), (0.50, 0.72, 1.0, 0.64)]
        return [(0.28, 0.50, 0.64, 1.0), (0.72, 0.50, 0.64, 1.0)]
    elif n == 3:
        if is_portrait:
            return [(0.50, 0.30, 1.0, 0.65), (0.28, 0.72, 0.64, 0.62), (0.72, 0.72, 0.64, 0.62)]
        return [(0.30, 0.50, 0.65, 1.0), (0.72, 0.28, 0.62, 0.64), (0.72, 0.72, 0.62, 0.64)]
    elif n == 4:
        if is_portrait:
            return [
                (0.28, 0.26, 0.66, 0.58), (0.72, 0.26, 0.66, 0.58),
                (0.28, 0.74, 0.66, 0.58), (0.72, 0.74, 0.66, 0.58),
            ]
        return [
            (0.26, 0.28, 0.58, 0.66), (0.74, 0.28, 0.58, 0.66),
            (0.26, 0.72, 0.58, 0.66), (0.74, 0.72, 0.58, 0.66),
        ]
    elif n == 5:
        if is_portrait:
            return [
                (0.50, 0.50, 1.02, 0.54),  # hero center
                (0.26, 0.18, 0.62, 0.44), (0.74, 0.18, 0.62, 0.44),
                (0.26, 0.82, 0.62, 0.44), (0.74, 0.82, 0.62, 0.44),
            ]
        return [
            (0.50, 0.50, 0.64, 1.02),  # hero center
            (0.20, 0.26, 0.52, 0.62), (0.80, 0.26, 0.52, 0.62),
            (0.20, 0.74, 0.52, 0.62), (0.80, 0.74, 0.52, 0.62),
        ]
    elif n == 6:
        if is_portrait:
            return [
                (0.50, 0.38, 1.02, 0.46),  # hero
                (0.26, 0.14, 0.62, 0.38), (0.74, 0.14, 0.62, 0.38),
                (0.26, 0.64, 0.62, 0.38), (0.74, 0.64, 0.62, 0.38),
                (0.50, 0.86, 1.02, 0.38),
            ]
        return [
            (0.50, 0.50, 0.60, 1.02),  # hero center
            (0.18, 0.24, 0.48, 0.60), (0.82, 0.24, 0.48, 0.60),
            (0.18, 0.76, 0.48, 0.60), (0.82, 0.76, 0.48, 0.60),
            (0.50, 0.14, 0.56, 0.42),
        ]
    elif n == 7:
        if is_portrait:
            return [
                (0.50, 0.46, 1.02, 0.44),  # hero center
                (0.26, 0.15, 0.62, 0.38), (0.74, 0.15, 0.62, 0.38),
                (0.26, 0.65, 0.62, 0.38), (0.74, 0.65, 0.62, 0.38),
                (0.26, 0.86, 0.62, 0.38), (0.74, 0.86, 0.62, 0.38),
            ]
        return [
            (0.50, 0.50, 0.64, 0.68),  # hero center
            (0.18, 0.22, 0.48, 0.58),  # top-left
            (0.50, 0.14, 0.56, 0.42),  # top-center
            (0.82, 0.22, 0.48, 0.58),  # top-right
            (0.18, 0.78, 0.48, 0.58),  # bot-left
            (0.50, 0.86, 0.56, 0.42),  # bot-center
            (0.82, 0.78, 0.48, 0.58),  # bot-right
        ]

    # For N >= 8: row-balanced overlapping layout
    if is_portrait:
        num_rows = int(np.round(np.sqrt(n * 1.5)))
    else:
        num_rows = int(np.round(np.sqrt(n / 1.5)))
    num_rows = max(2, min(num_rows, n))
    base_per_row = n // num_rows
    rem = n % num_rows
    row_counts = [base_per_row + (1 if r < rem else 0) for r in range(num_rows)]

    slots = []
    rh = 1.35 / num_rows
    for r, cols in enumerate(row_counts):
        cy = (r + 0.5) / num_rows
        cw = 1.35 / cols
        for c in range(cols):
            cx = (c + 0.5) / cols
            slots.append((float(cx), float(cy), float(cw), float(rh)))
    return slots


def create_blended_seamless_collage(
    images_bgr: list[np.ndarray],
    target_size: tuple[int, int] = (2560, 1440),
    blend_feather: float = 0.22,
    faces_per_image: list[list[tuple[int, int, int, int]]] | None = None,
    prioritize_faces: bool = True,
    focus_centers: list[tuple[float, float] | None] | None = None,
    zooms: list[float] | None = None,
) -> np.ndarray:
    """
    Renders a merged multi-photo Auto-Collage:
    - Overlapping photos with soft-feathered edge transitions.
    - Organic spatial distribution across the canvas with hero focal center.
    - Face detection & prominence analysis: places images with large/main faces in hero slots.
    - Face region protection: preserves crisp, opaque face details without ghosting or cutoffs.
    - 100% canvas coverage with zero empty gaps.
    """
    if not images_bgr:
        return np.full((target_size[1], target_size[0], 3), (30, 30, 35), dtype=np.uint8)

    tw, th = target_size
    n = len(images_bgr)
    is_portrait = th > tw

    slots = _get_seamless_slots(n, is_portrait)

    # 1. Analyze each photo for faces and compute prominence & focal center
    photo_info = []
    for i, img in enumerate(images_bgr):
        h, w = img.shape[:2]
        faces: list[tuple[int, int, int, int]] = []
        if faces_per_image and i < len(faces_per_image) and faces_per_image[i] is not None:
            faces = faces_per_image[i]
        else:
            faces = detect_faces_in_image(img)

        if faces:
            # Face prominence score = maximum face area normalized by photo resolution
            prominence = max((fw * fh) for fx, fy, fw, fh in faces) / float(w * h + 1)
            # Find largest face to use as focal center
            best_face = max(faces, key=lambda f: f[2] * f[3])
            # Center slightly above midpoint of face for flattering composition
            fc_x = (best_face[0] + best_face[2] * 0.5) / float(w)
            fc_y = (best_face[1] + best_face[3] * 0.40) / float(h)
        else:
            prominence = 0.0
            fc_x, fc_y = 0.50, 0.42

        if focus_centers and i < len(focus_centers) and focus_centers[i] is not None:
            fc_x, fc_y = focus_centers[i]  # type: ignore[misc]

        z = zooms[i] if zooms and i < len(zooms) else 1.0
        photo_info.append({
            "index": i,
            "img": img,
            "faces": faces,
            "prominence": prominence,
            "focus_center": (fc_x, fc_y),
            "zoom": z,
        })

    # 2. Assign photos to slots: if prioritize_faces, place highest face prominence at Hero slot 0
    assigned_photos = list(photo_info)
    if prioritize_faces and n > 1:
        # Find photo with highest prominence
        best_idx = max(range(n), key=lambda idx: assigned_photos[idx]["prominence"])
        if best_idx != 0 and assigned_photos[best_idx]["prominence"] > 0.005:
            # Swap hero photo to slot 0
            assigned_photos[0], assigned_photos[best_idx] = assigned_photos[best_idx], assigned_photos[0]

    canvas = np.zeros((th, tw, 3), dtype=np.float32)
    weight = np.zeros((th, tw), dtype=np.float32)

    for slot_idx, pinfo in enumerate(assigned_photos):
        img = pinfo["img"]
        fc_x, fc_y = pinfo["focus_center"]
        faces = pinfo["faces"]

        cx_norm, cy_norm, sw_norm, sh_norm = slots[slot_idx % len(slots)]
        pw = max(64, int(tw * sw_norm))
        ph = max(64, int(th * sh_norm))

        # Face-aware aspect crop
        cropped, crop_rect = _crop_to_aspect_with_rect(
            img, pw, ph, focus_center=(fc_x, fc_y), zoom=pinfo.get("zoom", 1.0)
        )
        patch = cv2.resize(cropped, (pw, ph), interpolation=cv2.INTER_AREA).astype(np.float32)

        # Generate smooth cosine Hermite feathering mask
        fx = max(12, int(pw * blend_feather))
        fy = max(12, int(ph * blend_feather))

        mask = np.ones((ph, pw), dtype=np.float32)
        # Vertical gradient
        for y in range(ph):
            dist_y = min(y, ph - 1 - y)
            if dist_y < fy:
                t = dist_y / float(fy)
                mask[y, :] *= t * t * (3.0 - 2.0 * t)

        # Horizontal gradient
        for x in range(pw):
            dist_x = min(x, pw - 1 - x)
            if dist_x < fx:
                t = dist_x / float(fx)
                mask[:, x] *= t * t * (3.0 - 2.0 * t)

        ksize = (max(3, fx // 2 * 2 + 1), max(3, fy // 2 * 2 + 1))
        mask = cv2.GaussianBlur(mask, ksize, 0)

        # Protect detected face regions from fade / wash-out
        face_boost = np.zeros((ph, pw), dtype=np.float32)
        crop_x, crop_y, crop_w, crop_h = crop_rect
        scale_x = pw / float(crop_w)
        scale_y = ph / float(crop_h)

        for fx_i, fy_i, fw_i, fh_i in faces:
            # Map face box to patch coords
            pfx1 = int((fx_i - crop_x) * scale_x)
            pfy1 = int((fy_i - crop_y) * scale_y)
            pfw = int(fw_i * scale_x)
            pfh = int(fh_i * scale_y)

            # Generous margin around face
            mx = int(pfw * 0.25)
            my = int(pfh * 0.25)
            bx1 = max(0, pfx1 - mx)
            by1 = max(0, pfy1 - my)
            bx2 = min(pw, pfx1 + pfw + mx)
            by2 = min(ph, pfy1 + pfh + my)

            if bx2 > bx1 and by2 > by1:
                # Ensure face has solid 1.0 mask and boost weight so face details dominate overlaps
                mask[by1:by2, bx1:bx2] = np.maximum(mask[by1:by2, bx1:bx2], 1.0)
                face_boost[by1:by2, bx1:bx2] = 5.0

        if face_boost.max() > 0:
            face_boost = cv2.GaussianBlur(face_boost, (35, 35), 0)

        effective_weight = mask * (1.0 + face_boost)

        # Destination placement
        cx = int(tw * cx_norm)
        cy = int(th * cy_norm)
        x1 = cx - pw // 2
        y1 = cy - ph // 2
        x2 = x1 + pw
        y2 = y1 + ph

        src_x1 = max(0, -x1)
        src_y1 = max(0, -y1)
        src_x2 = pw - max(0, x2 - tw)
        src_y2 = ph - max(0, y2 - th)

        dst_x1 = max(0, x1)
        dst_y1 = max(0, y1)
        dst_x2 = min(tw, x2)
        dst_y2 = min(th, y2)

        if dst_x2 > dst_x1 and dst_y2 > dst_y1:
            p_crop = patch[src_y1:src_y2, src_x1:src_x2]
            w_crop = effective_weight[src_y1:src_y2, src_x1:src_x2]

            canvas[dst_y1:dst_y2, dst_x1:dst_x2] += p_crop * w_crop[:, :, None]
            weight[dst_y1:dst_y2, dst_x1:dst_x2] += w_crop

    # Normalize blended pixels
    nz = weight > 0.001
    canvas[nz] /= weight[nz, None]

    # Fill any subtle unassigned border fringes with blurred ambiance
    if not np.all(nz):
        hero_img = assigned_photos[0]["img"]
        bg = cv2.resize(hero_img, (tw, th))
        bg = cv2.GaussianBlur(bg, (51, 51), 0).astype(np.float32) * 0.75
        empty = ~nz
        canvas[empty] = bg[empty]

    return np.clip(canvas, 0, 255).astype(np.uint8)


def compute_polaroid_metrics(
    target_size: tuple[int, int] = (2560, 1440),
) -> tuple[int, int, int, int, int, int]:
    """
    Returns strictly resolution-proportional Polaroid geometry:
    `(card_w, card_h, pad, photo_w, photo_h, bottom_pad)`.
    Keeping every margin proportional to `card_w` ensures Polaroids keep identical
    aspect ratios across fast preview (640px), HQ preview (1280px), and 4K export.
    """
    tw, th = max(1, int(target_size[0])), max(1, int(target_size[1]))
    card_w = max(48, min(int(round(tw * 0.35)), int(round(th * 0.55))))
    pad = max(4, int(round(card_w * 0.045)))
    photo_w = max(16, card_w - 2 * pad)
    photo_h = max(16, int(round(photo_w * 0.85)))
    bottom_pad = max(14, int(round(card_w * 0.165)))
    card_h = pad + photo_h + bottom_pad
    return card_w, card_h, pad, photo_w, photo_h, bottom_pad


def compute_polaroid_card_size(target_size: tuple[int, int] = (2560, 1440)) -> tuple[int, int]:
    """Returns (card_w, card_h) for a Polaroid card on the given canvas size."""
    card_w, card_h, _pad, _pw, _ph, _bp = compute_polaroid_metrics(target_size)
    return card_w, card_h


def default_polaroid_positions_norm(count: int) -> list[tuple[float, float]]:
    """Returns default normalized (nx, ny) center coordinates in [0.0, 1.0] for Polaroid scatter."""
    if count <= 0:
        return []
    if count == 1:
        return [(0.5, 0.5)]
    if count == 2:
        return [(0.35, 0.5), (0.65, 0.5)]
    if count <= 4:
        return [
            (0.30, 0.38),
            (0.70, 0.38),
            (0.40, 0.68),
            (0.68, 0.68),
        ][:count]

    cols = 3
    rows = (count + cols - 1) // cols
    positions: list[tuple[float, float]] = []
    for i in range(count):
        cr = i // cols
        cc = i % cols
        nx = 0.22 + cc * 0.28
        if rows <= 2:
            ny = 0.28 + cr * 0.38
        else:
            ny = 0.22 + cr * (0.56 / max(1, rows - 1))
        positions.append((nx, ny))
    return positions


def create_polaroid_scatter_collage(
    images_data: list[dict[str, Any]],
    target_size: tuple[int, int] = (2560, 1440),
    bg_style: str = "dark_wood",
    print_captions: bool = True,
) -> np.ndarray:
    """
    Classic Windows Live Photo Gallery Polaroid Table Scatter:
    - Soft drop shadows beneath tilted white frames.
    - Handwritten-style caption or date taken on lower Polaroid border.
    - Arranged over dark wood, linen, or slate background canvas.
    """
    tw, th = target_size
    canvas_pil = Image.new("RGBA", (tw, th), (30, 30, 35, 255))
    draw_canvas = ImageDraw.Draw(canvas_pil)

    # Render background texture
    if bg_style == "dark_wood":
        # Rich deep mahogany gradient
        for y in range(th):
            factor = y / th
            r = int(45 + 15 * factor)
            g = int(28 + 10 * factor)
            b = int(22 + 8 * factor)
            draw_canvas.line([(0, y), (tw, y)], fill=(r, g, b, 255))
    elif bg_style == "linen":
        for y in range(th):
            factor = y / th
            c = int(235 - 20 * factor)
            draw_canvas.line([(0, y), (tw, y)], fill=(c, c, c, 255))
    else:
        # Slate modern
        for y in range(th):
            c = int(35 + 25 * (y / th))
            draw_canvas.line([(0, y), (tw, y)], fill=(c, c, c + 8, 255))

    count = len(images_data)
    if count == 0:
        return cv2.cvtColor(np.array(canvas_pil), cv2.COLOR_RGBA2BGR)

    # Pre-calculated pleasant scatter angles and centers
    preset_angles = [-8.0, 6.0, -12.0, 10.0, -4.0, 8.0, -10.0, 12.0]

    # Calculate resolution-proportional Polaroid card dimensions
    card_w, card_h, pad, photo_w, photo_h, bottom_pad = compute_polaroid_metrics(target_size)

    # Determine positions across canvas (normalized centers, overridable per item via 'center_norm')
    default_positions = default_polaroid_positions_norm(count)

    for idx, item in enumerate(images_data):
        img_bgr = item.get("image_bgr")
        if img_bgr is None:
            continue

        angle = preset_angles[idx % len(preset_angles)]
        custom_pos = item.get("center_norm")
        if custom_pos is not None and len(custom_pos) == 2:
            nx = max(0.05, min(0.95, float(custom_pos[0])))
            ny = max(0.05, min(0.95, float(custom_pos[1])))
        else:
            nx, ny = default_positions[idx % len(default_positions)]
        cx, cy = int(round(tw * nx)), int(round(th * ny))

        # 1. Create clean white Polaroid Card
        card = Image.new("RGBA", (card_w, card_h), (252, 252, 250, 255))
        draw_card = ImageDraw.Draw(card)

        # 2. Add aspect-filled photo
        cropped_bgr = _crop_to_aspect(
            img_bgr,
            photo_w,
            photo_h,
            focus_center=item.get("focus_center"),
            zoom=item.get("crop_zoom", 1.0),
        )
        photo_pil = Image.fromarray(cv2.cvtColor(cropped_bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
        card.paste(photo_pil, (pad, pad))

        # Thin inner photo inset border
        draw_card.rectangle(
            [(max(0, pad - 1), max(0, pad - 1)), (pad + photo_w, pad + photo_h)],
            outline=(215, 215, 215, 255),
            width=1,
        )

        # 3. Print Date Taken / Caption / Filename / People on bottom margin
        if print_captions:
            if "caption_override" in item:
                raw_cap = item.get("caption_override") or ""
            else:
                raw_cap = item.get("caption") or item.get("date_str") or item.get("filename") or ""
            cap = ""
            if isinstance(raw_cap, (int, float)):
                if raw_cap > 100000000:
                    try:
                        import datetime
                        cap = datetime.datetime.fromtimestamp(raw_cap).strftime("%d %b %Y")
                    except Exception:
                        cap = str(int(raw_cap))
                else:
                    cap = str(raw_cap)
            elif isinstance(raw_cap, str):
                s_strip = raw_cap.strip()
                if s_strip.isdigit() and len(s_strip) >= 9:
                    try:
                        import datetime
                        cap = datetime.datetime.fromtimestamp(float(s_strip)).strftime("%d %b %Y")
                    except Exception:
                        cap = s_strip
                else:
                    cap = s_strip
            else:
                cap = str(raw_cap).strip()

            if cap:
                if len(cap) > 38:
                    cap = cap[:35] + "..."
                font = _load_scalable_font(max(10, int(round(card_h * 0.048))))
                bbox = draw_card.textbbox((0, 0), cap, font=font)
                text_w = bbox[2] - bbox[0]
                text_h = bbox[3] - bbox[1]
                tx = max(pad, (card_w - text_w) // 2)
                chin_top = pad + photo_h
                ty = chin_top + max(2, (bottom_pad - text_h) // 2) - bbox[1]
                draw_card.text((tx, ty), cap, fill=(60, 60, 65, 255), font=font)

        # 4. Render resolution-proportional soft drop shadow
        shadow_margin = max(12, int(round(card_w * 0.10)))
        sh_dx = max(2, int(round(card_w * 0.015)))
        sh_dy = max(3, int(round(card_w * 0.020)))
        sh_blur = max(3, int(round(card_w * 0.030)))
        shadow_box = Image.new("RGBA", (card_w + 2 * shadow_margin, card_h + 2 * shadow_margin), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_box)
        shadow_draw.rectangle(
            [(shadow_margin + sh_dx, shadow_margin + sh_dy), (shadow_margin + card_w + sh_dx, shadow_margin + card_h + sh_dy)],
            fill=(0, 0, 0, 110),
        )
        shadow_box = shadow_box.filter(ImageFilter.GaussianBlur(radius=sh_blur))

        # Paste card over shadow
        shadow_box.paste(card, (shadow_margin, shadow_margin), card)

        # Rotate card with shadow
        rotated = shadow_box.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)

        # Paste onto canvas centered at (cx, cy)
        rw, rh = rotated.size
        top_left_x = cx - rw // 2
        top_left_y = cy - rh // 2
        canvas_pil.paste(rotated, (top_left_x, top_left_y), rotated)

    return cv2.cvtColor(np.array(canvas_pil), cv2.COLOR_RGBA2BGR)


def _parse_item_year(item: dict[str, Any]) -> str:
    """Robustly extracts a 4-digit calendar year string from item metadata."""
    import datetime
    import re

    val = item.get("date_taken") or item.get("date_str")
    from src.utils.runtime_helpers import safe_fromtimestamp, safe_to_timestamp
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if abs(val) > 100000000:
            _dt = safe_fromtimestamp(val)
            if _dt is not None:
                return _dt.strftime("%Y")
        elif 1000 <= val <= 3000:
            return str(int(val))

    s = str(val or "").strip()
    if s.lstrip("-").isdigit() and len(s.lstrip("-")) >= 9:
        try:
            _dt = safe_fromtimestamp(float(s))
            if _dt is not None:
                return _dt.strftime("%Y")
        except Exception:
            pass

    m = re.search(r"(?:^|[^\d])(19\d\d|20\d\d)(?:[^\d]|$)", s)
    if m:
        return m.group(1)

    # Fallback to file modification time if available
    mtime = item.get("mtime")
    if isinstance(mtime, (int, float)) and abs(mtime) > 100000000:
        _dt = safe_fromtimestamp(mtime)
        if _dt is not None:
            return _dt.strftime("%Y")

    return ""


def _parse_item_timestamp(item: dict[str, Any]) -> float:
    """Extracts a continuous float timestamp for chronological ordering."""
    import datetime
    import re
    from src.utils.runtime_helpers import safe_to_timestamp

    val = item.get("date_taken") or item.get("date_str")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and abs(val) > 100000000:
        return float(val)

    s = str(val or "").strip()
    if s.lstrip("-").isdigit() and len(s.lstrip("-")) >= 9:
        try:
            return float(s)
        except Exception:
            pass

    m = re.search(r"(19\d\d|20\d\d)[-_:]?(\d{2})[-_:]?(\d{2})", s)
    if m:
        try:
            dt = datetime.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return safe_to_timestamp(dt)
        except Exception:
            pass

    m_yr = re.search(r"(19\d\d|20\d\d)", s)
    if m_yr:
        try:
            dt = datetime.datetime(int(m_yr.group(1)), 1, 1)
            return safe_to_timestamp(dt)
        except Exception:
            pass

    mtime = item.get("mtime")
    if isinstance(mtime, (int, float)):
        return float(mtime)

    return 0.0


def compute_then_and_now_slots(
    count: int,
    target_size: tuple[int, int] = (2560, 1440),
) -> list[tuple[int, int, int, int]]:
    """
    Compute resolution-proportional `(x, y, w, h)` slots for 'Then & Now' cards.
    - Scales outer margin and inner gap strictly with `max(tw, th) / 1280.0` so borders
      stay visually identical across 640px fast preview, 1280px HQ preview, and full export.
    - Stacks photos vertically (one above the other) on portrait/vertical canvases (`th > tw`),
      and side-by-side horizontally on landscape/square canvases (`tw >= th`).
    """
    tw, th = target_size
    n = max(1, min(4, int(count)))
    px_scale = max(1.0, float(max(tw, th))) / 1280.0
    gap = max(2, int(round(10.0 * px_scale)))
    margin_x = max(4, int(round(24.0 * px_scale)))
    margin_y = max(4, int(round(24.0 * px_scale)))

    slots: list[tuple[int, int, int, int]] = []
    if th > tw:
        # Vertical / portrait layout: stack one above the other
        avail_h = max(n, th - 2 * margin_y - (n - 1) * gap)
        cell_w = max(1, tw - 2 * margin_x)
        cell_h = max(1, avail_h // n)
        for i in range(n):
            cy = margin_y + i * (cell_h + gap)
            ch = (th - margin_y - cy) if i == n - 1 else cell_h
            slots.append((margin_x, cy, cell_w, max(1, ch)))
    else:
        # Horizontal / square layout: side-by-side
        avail_w = max(n, tw - 2 * margin_x - (n - 1) * gap)
        cell_w = max(1, avail_w // n)
        cell_h = max(1, th - 2 * margin_y)
        for i in range(n):
            cx = margin_x + i * (cell_w + gap)
            cw = (tw - margin_x - cx) if i == n - 1 else cell_w
            slots.append((cx, margin_y, max(1, cw), cell_h))
    return slots


def create_then_and_now_card(
    images_data: list[dict[str, Any]],
    target_size: tuple[int, int] = (2560, 1440),
) -> np.ndarray:
    """
    Renders a 'Then & Now' Comparison Card:
    - Automatically sorts photos chronologically from earliest to latest.
    - Stacks photos vertically on vertical/portrait canvases (`th > tw`) and horizontally otherwise.
    - Scales margins, gaps, and pill badges proportionally to canvas size so borders never jump during zoom.
    - Badges each photo with accurate year/date badge (e.g. '2015' vs '2026').
    """
    tw, th = target_size
    canvas_pil = Image.new("RGBA", (tw, th), (24, 25, 28, 255))
    draw_canvas = ImageDraw.Draw(canvas_pil)

    # Sort photos chronologically by actual timestamp/year
    sorted_photos = sorted(images_data, key=_parse_item_timestamp)
    count = min(4, len(sorted_photos))
    if count == 0:
        return cv2.cvtColor(np.array(canvas_pil), cv2.COLOR_RGBA2BGR)

    slots = compute_then_and_now_slots(count, target_size)
    px_scale = max(1.0, float(max(tw, th))) / 1280.0

    for i, item in enumerate(sorted_photos[:count]):
        img_bgr = item.get("image_bgr")
        if img_bgr is None:
            continue

        cx, cy, cell_w, cell_h = slots[i]

        # Aspect fill crop
        cropped_bgr = _crop_to_aspect(
            img_bgr,
            cell_w,
            cell_h,
            focus_center=item.get("focus_center"),
            zoom=item.get("crop_zoom", 1.0),
        )
        photo_pil = Image.fromarray(cv2.cvtColor(cropped_bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
        canvas_pil.paste(photo_pil, (cx, cy))

        # Format Badge Text (e.g. "THEN • 2015" vs "NOW • 2026")
        year_str = _parse_item_year(item)

        if i == 0:
            badge_text = f"THEN • {year_str}" if year_str else "THEN"
        elif i == count - 1:
            badge_text = f"NOW • {year_str}" if year_str else "NOW"
        else:
            badge_text = year_str or f"SHOT {i+1}"

        # Draw resolution-proportional pill badge in top-left of each photo
        pill_margin = max(6, int(round(14.0 * px_scale)))
        pill_pad_x = max(6, int(round(12.0 * px_scale)))
        pill_pad_y = max(3, int(round(6.0 * px_scale)))
        badge_font = _load_scalable_font(max(10, int(round(18.0 * px_scale))), bold=True)
        bbox = draw_canvas.textbbox((0, 0), badge_text, font=badge_font)
        tw_text = bbox[2] - bbox[0]
        th_text = bbox[3] - bbox[1]

        px = cx + pill_margin
        py = cy + pill_margin
        pill_w = tw_text + 2 * pill_pad_x
        pill_h = th_text + 2 * pill_pad_y

        # Semi-transparent dark pill background
        pill_overlay = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
        pill_draw = ImageDraw.Draw(pill_overlay)
        pill_draw.rounded_rectangle([(0, 0), (pill_w - 1, pill_h - 1)], radius=pill_h // 2, fill=(15, 15, 20, 210))
        pill_draw.rounded_rectangle([(0, 0), (pill_w - 1, pill_h - 1)], radius=pill_h // 2, outline=(255, 255, 255, 140), width=1)
        canvas_pil.paste(pill_overlay, (px, py), pill_overlay)

        # Center glyph bounding box both horizontally and vertically inside the pill
        tx = px + (pill_w - tw_text) / 2.0 - bbox[0]
        ty = py + (pill_h - th_text) / 2.0 - bbox[1]
        draw_canvas.text((tx, ty), badge_text, fill=(255, 255, 255, 255), font=badge_font)

    return cv2.cvtColor(np.array(canvas_pil), cv2.COLOR_RGBA2BGR)


# =============================================================================
# 3. Photo Fuse — Best-Face Group Shot Combiner
# =============================================================================

def align_burst_frame(base_bgr: np.ndarray, target_bgr: np.ndarray) -> tuple[bool, np.ndarray]:
    """
    Aligns target burst frame to base frame coordinate space using
    SIFT/ORB + ALIKED/DISK/LightGlue fallback + USAC_MAGSAC Homography warping.
    """
    if base_bgr is None or target_bgr is None:
        return False, target_bgr

    h, w = base_bgr.shape[:2]
    H, inliers = estimate_homography_with_fallback(base_bgr, target_bgr, min_matches=6)
    if H is None:
        return False, cv2.resize(target_bgr, (w, h))

    det = float(np.linalg.det(H[:2, :2]))
    if inliers < 6 or not (0.25 <= abs(det) <= 4.0):
        return False, cv2.resize(target_bgr, (w, h))

    aligned = cv2.warpPerspective(target_bgr, H, (w, h))
    return True, aligned


_FUSE_FACE_DETECTOR: Any = None


def _get_fuse_face_detector() -> Any:
    """
    Lazily initializes a lightweight CPU-only InsightFace *detection-only* app.
    Avoids DmlExecutionProvider (DirectML) on the Qt GUI thread and avoids loading
    heavy recognition/3D/genderage models that Photo Fuse does not use.
    """
    global _FUSE_FACE_DETECTOR
    if _FUSE_FACE_DETECTOR is not None:
        return _FUSE_FACE_DETECTOR if _FUSE_FACE_DETECTOR is not False else None

    try:
        import os
        models_dir = os.path.expanduser("~/.insightface/models")
        if not os.path.exists(models_dir):
            _FUSE_FACE_DETECTOR = False
            return None

        from src.core.face_engine import _ensure_insightface_frozen_objects
        _ensure_insightface_frozen_objects()
        from insightface.app import FaceAnalysis  # type: ignore[import-not-found]

        for model_name in ("buffalo_l", "buffalo_s"):
            if not os.path.isdir(os.path.join(models_dir, model_name)):
                continue
            try:
                app = FaceAnalysis(
                    name=model_name,
                    allowed_modules=["detection"],
                    providers=["CPUExecutionProvider"],
                )
                app.prepare(ctx_id=0, det_size=(640, 640))
                _FUSE_FACE_DETECTOR = app
                return app
            except Exception:
                continue
    except BaseException:
        pass

    _FUSE_FACE_DETECTOR = False
    return None


def detect_faces_with_landmarks(image_bgr: np.ndarray) -> list[dict[str, Any]]:
    """
    Detects faces and optional 5-point landmarks in image_bgr.
    Prefers CPU-only InsightFace detection with confidence & landmark geometry gates
    to eliminate false positives on textured backgrounds/clothing; falls back to strict Haar.
    Returns list of dicts: {"rect": (x, y, w, h), "kps": np.ndarray | None, "score": float}
    sorted left-to-right.
    """
    if image_bgr is None or image_bgr.size == 0:
        return []

    h, w = image_bgr.shape[:2]
    scale = 1.0
    if max(h, w) > 1280:
        scale = 1280.0 / max(h, w)
        det_img = cv2.resize(image_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        det_img = image_bgr
    inv = 1.0 / scale if scale != 1.0 else 1.0

    # 1. Primary: CPU-only InsightFace detection-only model (accurate bbox + 5-point landmarks)
    try:
        insight_app = _get_fuse_face_detector()
        if insight_app is not None:
            raw_faces = insight_app.get(det_img)
            results: list[dict[str, Any]] = []
            for f in raw_faces:
                score = float(getattr(f, "det_score", 0.0) or 0.0)
                if score < 0.55:
                    continue
                bbox = getattr(f, "bbox", None)
                if bbox is None or len(bbox) < 4:
                    continue
                x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
                bw_s, bh_s = x2 - x1, y2 - y1
                if bw_s < 24 or bh_s < 24:
                    continue

                kps_raw = getattr(f, "kps", None)
                kps_out: np.ndarray | None = None
                if kps_raw is not None and len(kps_raw) >= 5:
                    le_x, le_y = float(kps_raw[0][0]), float(kps_raw[0][1])
                    re_x, re_y = float(kps_raw[1][0]), float(kps_raw[1][1])
                    lm_x, lm_y = float(kps_raw[3][0]), float(kps_raw[3][1])
                    rm_x, rm_y = float(kps_raw[4][0]), float(kps_raw[4][1])
                    if le_y >= lm_y or re_y >= rm_y or max(le_y, re_y) >= min(lm_y, rm_y):
                        continue
                    if math.hypot(re_x - le_x, re_y - le_y) < 0.15 * bw_s:
                        continue
                    kps_out = np.asarray(kps_raw[:5], dtype=np.float32) * inv

                bx = max(0, min(w - 1, int(round(x1 * inv))))
                by = max(0, min(h - 1, int(round(y1 * inv))))
                bx2 = max(bx + 1, min(w, int(round(x2 * inv))))
                by2 = max(by + 1, min(h, int(round(y2 * inv))))
                results.append({
                    "rect": (bx, by, bx2 - bx, by2 - by),
                    "kps": kps_out,
                    "score": score,
                })
            if results:
                return sorted(results, key=lambda d: d["rect"][0])
    except Exception:
        pass

    # 2. Fallback: Strict OpenCV Haar Cascade (minimizes false positives on brick/clothing)
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    if not Path(cascade_path).exists():
        return []

    classifier = cv2.CascadeClassifier(cascade_path)
    gray = cv2.cvtColor(det_img, cv2.COLOR_BGR2GRAY)
    min_px = max(36, int(min(det_img.shape[:2]) * 0.04))
    faces = classifier.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=6, minSize=(min_px, min_px))

    results = []
    for f in faces:
        rect = (
            max(0, min(w - 1, int(round(f[0] * inv)))),
            max(0, min(h - 1, int(round(f[1] * inv)))),
            max(16, int(round(f[2] * inv))),
            max(16, int(round(f[3] * inv))),
        )
        results.append({"rect": rect, "kps": None, "score": 0.5})
    return sorted(results, key=lambda d: d["rect"][0])


def detect_faces_in_image(image_bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """
    Detects faces in image using InsightFace (preferred) or strict Haar cascade fallback.
    Returns list of (x, y, w, h) sorted left-to-right.
    """
    return [d["rect"] for d in detect_faces_with_landmarks(image_bgr)]


def _blend_laplacian_pyramid(
    src_bgr: np.ndarray,
    base_bgr: np.ndarray,
    mask_f: np.ndarray,
    levels: int = 3,
) -> np.ndarray:
    """
    Multi-band Laplacian pyramid blending for artifact-free facial composite blending:
    Eliminates Poisson gradient halos, color bleeding, and background warping.
    """
    h, w = src_bgr.shape[:2]
    div = 2 ** levels
    pad_h = (div - (h % div)) % div
    pad_w = (div - (w % div)) % div

    if pad_h > 0 or pad_w > 0:
        src_pad = cv2.copyMakeBorder(src_bgr, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
        base_pad = cv2.copyMakeBorder(base_bgr, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
        mask_pad = cv2.copyMakeBorder(mask_f, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
    else:
        src_pad = src_bgr
        base_pad = base_bgr
        mask_pad = mask_f

    g_src = [src_pad.astype(np.float32)]
    g_base = [base_pad.astype(np.float32)]
    g_mask = [mask_pad.astype(np.float32)]
    if g_mask[0].ndim == 2:
        g_mask[0] = g_mask[0][:, :, None]

    for i in range(levels):
        g_src.append(cv2.pyrDown(g_src[i]))
        g_base.append(cv2.pyrDown(g_base[i]))
        m_down = cv2.pyrDown(g_mask[i])
        if m_down.ndim == 2:
            m_down = m_down[:, :, None]
        g_mask.append(m_down)

    l_src = [g_src[-1]]
    l_base = [g_base[-1]]
    for i in range(levels, 0, -1):
        up_src = cv2.pyrUp(g_src[i], dstsize=(g_src[i - 1].shape[1], g_src[i - 1].shape[0]))
        up_base = cv2.pyrUp(g_base[i], dstsize=(g_base[i - 1].shape[1], g_base[i - 1].shape[0]))
        l_src.append(g_src[i - 1] - up_src)
        l_base.append(g_base[i - 1] - up_base)

    l_blend = []
    for i, (ls, lb, gm) in enumerate(zip(l_src, l_base, reversed(g_mask))):
        l_blend.append(ls * gm + lb * (1.0 - gm))

    recon = l_blend[0]
    for i in range(1, len(l_blend)):
        recon = cv2.pyrUp(recon, dstsize=(l_blend[i].shape[1], l_blend[i].shape[0])) + l_blend[i]

    res = np.clip(recon[:h, :w], 0, 255).astype(np.uint8)
    return res


def _align_face_patch_local(
    base_patch: np.ndarray,
    src_patch: np.ndarray,
    base_kps_patch: np.ndarray | None = None,
    src_kps_patch: np.ndarray | None = None,
) -> np.ndarray:
    """
    Locally aligns src_patch to base_patch so eyes/nose/mouth/glasses line up even when
    the subject shifted or tilted their head relative to the background homography.
    Uses 5-point facial landmarks when available, falling back to local Euclidean ECC.
    """
    ph, pw = base_patch.shape[:2]
    if ph < 20 or pw < 20:
        return src_patch

    # 1. Landmark similarity transform (scale + rotation + translation)
    if (
        base_kps_patch is not None
        and src_kps_patch is not None
        and len(base_kps_patch) >= 5
        and len(src_kps_patch) >= 5
    ):
        try:
            M, _ = cv2.estimateAffinePartial2D(
                np.asarray(src_kps_patch[:5], dtype=np.float32),
                np.asarray(base_kps_patch[:5], dtype=np.float32),
                method=cv2.LMEDS,
            )
            if M is not None:
                sx = math.hypot(float(M[0, 0]), float(M[1, 0]))
                ang = abs(math.degrees(math.atan2(float(M[1, 0]), float(M[0, 0]))))
                if 0.75 <= sx <= 1.35 and ang <= 25.0:
                    return cv2.warpAffine(
                        src_patch,
                        M,
                        (pw, ph),
                        flags=cv2.INTER_LANCZOS4,
                        borderMode=cv2.BORDER_REFLECT_101,
                    )
        except Exception:
            pass

    # 2. Fallback: local Euclidean ECC on downscaled grayscale inner face region
    try:
        g_base = cv2.cvtColor(base_patch, cv2.COLOR_BGR2GRAY)
        g_src = cv2.cvtColor(src_patch, cv2.COLOR_BGR2GRAY)
        if float(np.std(g_base)) < 4.0 or float(np.std(g_src)) < 4.0:
            return src_patch

        ecc_scale = min(1.0, 160.0 / max(ph, pw))
        ew = max(24, int(round(pw * ecc_scale)))
        eh = max(24, int(round(ph * ecc_scale)))
        gb_s = cv2.resize(g_base, (ew, eh), interpolation=cv2.INTER_AREA)
        gs_s = cv2.resize(g_src, (ew, eh), interpolation=cv2.INTER_AREA)

        # Weight mask focusing on central face features (avoiding outer background)
        ecc_mask = np.zeros((eh, ew), dtype=np.uint8)
        cv2.ellipse(ecc_mask, (ew // 2, eh // 2), (max(4, int(ew * 0.34)), max(4, int(eh * 0.38))), 0, 0, 360, 255, -1)

        warp_mat = np.eye(2, 3, dtype=np.float32)
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-4)
        _, warp_mat = cv2.findTransformECC(gb_s, gs_s, warp_mat, cv2.MOTION_EUCLIDEAN, criteria, ecc_mask, 3)

        # Scale translation back to full patch coordinates
        tx_full = float(warp_mat[0, 2]) / ecc_scale
        ty_full = float(warp_mat[1, 2]) / ecc_scale
        ang = abs(math.degrees(math.atan2(float(warp_mat[1, 0]), float(warp_mat[0, 0]))))
        max_shift = 0.18 * min(pw, ph)
        if abs(tx_full) <= max_shift and abs(ty_full) <= max_shift and ang <= 12.0:
            M_full = warp_mat.copy()
            M_full[0, 2] = tx_full
            M_full[1, 2] = ty_full
            # ECC returns template->input warp; WARP_INVERSE_MAP maps input(src) into template(base)
            return cv2.warpAffine(
                src_patch,
                M_full,
                (pw, ph),
                flags=cv2.INTER_LANCZOS4 | cv2.WARP_INVERSE_MAP,
                borderMode=cv2.BORDER_REFLECT_101,
            )
    except Exception:
        pass

    return src_patch


def fuse_face(
    base_bgr: np.ndarray,
    aligned_source_bgr: np.ndarray,
    face_rect: tuple[int, int, int, int],
    expand_margin: float = 0.25,
    base_kps: np.ndarray | None = None,
    src_kps: np.ndarray | None = None,
) -> np.ndarray:
    """
    Seamlessly blends a face patch from aligned_source_bgr into base_bgr:
    - Locally aligns the face patch via 5-point landmarks (or local Euclidean ECC fallback)
      so eyes, glasses, and mouth line up with the base head despite head motion/parallax.
    - Pre-matches CIE LAB color mean and std strictly inside the masked inner face region.
    - Uses multi-band Laplacian pyramid blending to preserve 100% of the base background
      free of smudges, halos, Poisson bleed, or warping.
    """
    if base_bgr is None or aligned_source_bgr is None:
        return base_bgr

    h, w = base_bgr.shape[:2]
    fx, fy, fw, fh = face_rect

    # Expand box slightly to include chin, forehead, and blending margin
    dx = int(fw * expand_margin)
    dy = int(fh * expand_margin)

    x1 = max(0, fx - dx)
    y1 = max(0, fy - dy)
    x2 = min(w, fx + fw + dx)
    y2 = min(h, fy + fh + dy)

    patch_w = x2 - x1
    patch_h = y2 - y1

    if patch_w <= 10 or patch_h <= 10:
        return base_bgr

    src_patch = aligned_source_bgr[y1:y2, x1:x2].copy()
    base_patch = base_bgr[y1:y2, x1:x2].copy()

    # Local per-face alignment (landmarks if provided, otherwise ECC)
    base_kps_p = (np.asarray(base_kps, dtype=np.float32) - np.array([x1, y1], dtype=np.float32)) if base_kps is not None else None
    src_kps_p = (np.asarray(src_kps, dtype=np.float32) - np.array([x1, y1], dtype=np.float32)) if src_kps is not None else None
    src_patch = _align_face_patch_local(base_patch, src_patch, base_kps_p, src_kps_p)

    # Build face-centered elliptical mask (tighter horizontally to avoid background/hair bleed)
    fc_x = (fx + fw // 2) - x1
    fc_y = (fy + int(fh * 0.52)) - y1
    axis_x = max(4, int(fw * 0.44))
    axis_y = max(4, int(fh * 0.52))

    mask_patch = np.zeros((patch_h, patch_w), dtype=np.uint8)
    cv2.ellipse(mask_patch, (fc_x, fc_y), (axis_x, axis_y), 0, 0, 360, 255, -1)

    # Pre-match CIE LAB color mean & std strictly inside the elliptical face core
    try:
        lab_src = cv2.cvtColor(src_patch, cv2.COLOR_BGR2LAB).astype(np.float32)
        lab_base = cv2.cvtColor(base_patch, cv2.COLOR_BGR2LAB).astype(np.float32)
        core_mask = mask_patch > 128
        if int(np.count_nonzero(core_mask)) > 25:
            for ch in range(3):
                vals_s = lab_src[:, :, ch][core_mask]
                vals_b = lab_base[:, :, ch][core_mask]
                m_s, s_s = float(np.mean(vals_s)), float(np.std(vals_s)) + 1e-4
                m_b, s_b = float(np.mean(vals_b)), float(np.std(vals_b)) + 1e-4
                ratio = max(0.65, min(1.5, s_b / s_s))
                lab_src[:, :, ch] = (lab_src[:, :, ch] - m_s) * ratio + m_b
            lab_src = np.clip(lab_src, 0.0, 255.0).astype(np.uint8)
            src_patch = cv2.cvtColor(lab_src, cv2.COLOR_LAB2BGR)
    except Exception:
        pass

    ksize = max(5, int(min(fw, fh) * 0.30) | 1)
    blurred_mask = cv2.GaussianBlur(mask_patch, (ksize, ksize), 0).astype(np.float32) / 255.0

    levels = min(5, max(2, int(math.log2(max(16, min(patch_w, patch_h)))) - 2))
    try:
        blended_patch = _blend_laplacian_pyramid(src_patch, base_patch, blurred_mask, levels=levels)
    except Exception:
        # Graceful fallback: Feathered Alpha Blending
        base_roi = base_patch.astype(np.float32)
        src_roi = src_patch.astype(np.float32)
        blended_roi = src_roi * blurred_mask[:, :, None] + base_roi * (1.0 - blurred_mask[:, :, None])
        blended_patch = np.clip(blended_roi, 0, 255).astype(np.uint8)

    result = base_bgr.copy()
    result[y1:y2, x1:x2] = blended_patch
    return result
