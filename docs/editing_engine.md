# Essentials Photo Gallery — Edit & Create Engine Specification (`docs/editing_engine.md`)

Unified technical architecture, mathematical formulations, Depth & Light subsystem, Multi-Photo Create studio algorithms, and interactive UI/UX behavior for **Essentials Photo Gallery** (`src/imaging/` and `src/ui/`).

---

## 1. Architectural Overview & Core Design Principles

The **Edit & Create Engine** pairs deterministic floating-point / LUT-accelerated image pipelines with responsive PySide6 graphics viewports across three layers:

```text
+-------------------------------------------------------------------------+
|                            UI & Viewer Layer                            |
|  (src/ui/media_viewer.py, src/ui/viewer_save_helper.py,                    |
|   src/ui/viewer_retouch_controller.py, src/ui/right_tag_dock.py,        |
|   src/ui/edit_presets_ui.py, src/ui/grid_quick_edit_helper.py,          |
|   src/ui/crop_tool.py, src/ui/markup_overlay.py,                        |
|   src/ui/create_studio/, src/ui/ribbon_toolbar.py, src/ui/dialogs.py)   |
|  - SingleMediaViewer with hardware-accelerated zoom/pan & proxy preview |
|  - Right dock Fine Tune + Depth & Light controls (16ms timer coalesce)  |
|  - Save to Original (.OriginalFiles backup) vs Save as Copy split flows |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|                         Imaging Pipeline Layer                          |
|  (src/imaging/opencv_engine.py, src/imaging/look_catalog.py,            |
|   src/imaging/film_looks.py, src/imaging/creative_effects.py,           |
|   src/imaging/create_tools.py, src/imaging/image_loader.py,             |
|   src/imaging/video_frame_capture.py, src/core/edit_presets.py,         |
|   src/imaging/year_in_review_renderer.py)                               |
|  - Non-destructive PhotoAdjustmentRecipe parametric stack & .cube LUTs  |
|  - Precomputed sRGB <-> Linear LUTs & unified 256-entry cv2.LUT tonal   |
|  - Monocular 3D depth maps & portrait alpha matte proxy caching         |
|  - Next-gen codec decoding, Display P3 -> sRGB, & video frame capture   |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|                    Computer Vision & AI Runtime Layer                   |
|  - OpenCV 5.0 (cv2): SIFT/ORB, ALIKED/DISK+LightGlue, USAC_MAGSAC,      |
|    Telea/NS Inpainting, CIE LAB                                         |
|  - ONNX Runtime: Depth-Anything-V2 / MiDaS & MODNet / RMBG matting      |
|  - NumPy 2.5.4: Vectorized AVX2/AVX-512 float / Laplacian math          |
|  - Pillow 13.0.0: Next-gen codecs (HEIC/AVIF/JXL), ICC & EXIF handling  |
+-------------------------------------------------------------------------+
```

### Core Performance & Fidelity Guarantees
1. **Two-Tier Display Proxies (`scrub_proxy_rgb` & `display_proxy_rgb`):** Active slider scrubbing (`_is_sliding`) evaluates against a fast `960px` `scrub_proxy_rgb` with `16ms` timer coalescing (`_ft_timer`, `_dl_timer` in `right_tag_dock.py`), snapping immediately to the crisp `1280px` `display_proxy_rgb` on release.
2. **Background Master Commit & Dirty-Stage Cache (`_MasterRenderRunnable` & `_STAGE_CACHE`):** Releasing sliders schedules a debounced (`250ms` `_master_render_timer`) full-resolution `master_np_rgb` pass on `QThreadPool` with generation-counter cancellation (and synchronous `ensure_master_rendered()` before Save/Export). `render_adjusted_image()` caches intermediate `dd_img`, `tl_img`, and `bokeh_data` checkpoints per `(media_id, H, W)` so downstream sliders skip upstream passes.
3. **Precomputed Look-Up Tables (`cv2.LUT`):** Levels, Filmic Exposure, and Filmic Contrast combine into a single 256-entry `uint8` LUT executing in **`1.1 ms`**, paired with precomputed sRGB/linear (`_LUT_SRGB_TO_LIN`, `_LUT_LIN_TO_SRGB`, `_VIBRANCE_POW_LUT`) and 4x downsampled base/detail illumination decomposition.
4. **Non-Destructive File Protocol (`Original Images` Vault, `recipe_json` & Opt-In `.OriginalFiles/`):** Saving over an original file stashes a byte-identical untouched copy via `src/core/originals_vault.py` into `<active_db_dir>/Original Images/YYYY-MM/<media_id>_<filename>` by default (stored as a portable `"vault:..."` reference in `media.original_backup_path`), or `<folder>/.OriginalFiles/<filename>` when `originals/storage_mode` is set to `"per_folder"`, never overwriting an existing backup. Pure-parametric saves also persist a versioned `recipe_json` envelope (`src/imaging/recipe_persistence.py`) + `recipe_file_sig` (`mtime_ns:size`, updated on in-app XMP write-backs) and `orig_face_rects` snapshot so repeat crops re-project face boxes without drift, while destructive pixel edits (Markup, Spot Fix, AI Expand, Remove Background, pixel 90° rotate) clear `recipe_json` so pixel edits are never lost. Reopening a photo keeps `load_media()` fast and lazily hydrates the untouched original + sliders (`hydrate_saved_recipe_if_needed()`) only when entering Fine Tune, Crop, Depth & Light, Quick Adjustments, or `B`/`Y` Compare.
5. **Embedded JPEG Fast-Path for Camera RAW Files (`decode_raw_embedded_preview`):** Thumbnails and initial Single Image View opens extract the camera's embedded JPEG/bitmap preview (`raw.extract_thumb()` with EXIF orientation) for instant browsing, deferring full `rawpy` demosaicing (`_upgrade_raw_to_full_demosaic_async()`) until active slider editing.
6. **Two-Tier Fine Tune (`Basic | Advanced`), Unified 15-Look Catalog, Custom User Edit Presets & `.cube` 3D LUTs:** Defaults to classic WLPG simplicity with a `94px` single-color luminance histogram (`HistogramWidget`), while toggling **Advanced** unlocks a `128px` multi-channel `R/G/B` histogram, **Presets** (the unified 15-look `BUILTIN_LOOKS` catalog shared with the Ribbon **Effects** gallery, `Save…` / `⋯` Custom User Edit Presets, importable `.cube` 3D LUTs via `LUT...`, and `Profile amount 0–200%`), **Smart Enhance**, **Whites/Blacks**, content-aware **Structure**, **Tone Curve** (`RGB/R/G/B` + S-Curve), **WB Presets & Pipette Eyedropper**, **8-Band Color Mixer (HSL)**, **Sharpen Radius/Masking**, **Denoise Detail/Color**, **Orton Glow / Golden Hour**, **Film Grain**, and **Regional Masking (`Whole | Subject | Bg | Sky`)** with mask-restricted live histogram updates (`set_histogram_mask`) and neutral red-dot mask fill toggle. `_AeroFineTuneSlider` uses `Qt.StrongFocus` (ignoring wheel events when unfocused unless `Alt` is held, stepping `±1` or `±5` with `Shift`) and propagates disabled states cleanly to paired headers.

---

## 2. Parametric Recipe Stack (`PhotoAdjustmentRecipe`)

Defined in [`src/imaging/recipe_constants.py`](../src/imaging/recipe_constants.py) (re-exported by [`src/imaging/opencv_engine.py`](../src/imaging/opencv_engine.py)), all non-destructive tonal, color, geometry, and 3D depth controls serialize cleanly:

```python
@dataclass
class PhotoAdjustmentRecipe:
    # Tone & Exposure
    brightness: float = 0.0          # -100.0 .. +100.0 (Filmic shoulder roll-off)
    smart_enhance: float = 0.0       # 0.0 .. 100.0 (Adaptive single-slider balance)
    contrast: float = 0.0            # -100.0 .. +100.0 (Filmic S-curve on L*)
    shadows: float = 0.0             # -100.0 .. +100.0 (Edge-aware shadow lift/crush)
    highlights: float = 0.0          # -100.0 .. +100.0 (Highlight recovery)
    whites: float = 0.0              # -100.0 .. +100.0 (Upper highlight stretch)
    blacks: float = 0.0              # -100.0 .. +100.0 (Deep shadow toe stretch)
    clarity: float = 0.0             # -100.0 .. +100.0 (Midtone local contrast)
    structure: float = 0.0           # -100.0 .. +100.0 (Skin/sky-safe detail)
    black_point: float = 0.0         # 0.0 .. 255.0 (Histogram shadow clip)
    white_point: float = 255.0       # 0.0 .. 255.0 (Histogram highlight clip)
    curve_rgb/r/g/b: list[tuple]     # PCHIP tone curve control points

    # Color, Glow & Atmospheric
    temperature: float = 0.0         # -100.0 .. +100.0 (Cool Blue <-> Warm Amber)
    tint: float = 0.0                # -100.0 .. +100.0 (Green <-> Magenta)
    saturation: float = 0.0          # -100.0 .. +100.0 (Skin-safe vibrance)
    dehaze: float = 0.0              # -100.0 .. +100.0 (Dark channel prior recovery)
    hsl_hue/sat/lum: dict            # 8-band perceptual HSL color mixer
    vignette: float = 0.0            # -100.0 .. +100.0 (Elliptical corner shading)
    vignette_feather: float = 50.0   # 0.0 .. 100.0 (Vignette falloff softness)
    orton_glow: float = 0.0          # 0.0 .. 100.0 (Dreamy highlight bloom)
    golden_hour: float = 0.0         # 0.0 .. 100.0 (Warm sunset highlight glow)

    # Detail, Grain & Geometry
    straighten_deg: float = 0.0      # -15.0 .. +15.0 degrees
    perspective_v: float = 0.0       # -100.0 .. +100.0 Vertical keystone pitch
    perspective_h: float = 0.0       # -100.0 .. +100.0 Horizontal keystone yaw
    flip_h: bool = False             # Horizontal mirror toggle
    flip_v: bool = False             # Vertical flip toggle
    sharpen: float = 0.0             # 0.0 .. 100.0 (Luminance unsharp mask)
    sharpen_radius: float = 25.0     # 0.0 .. 100.0 (0.5x .. 2.5x radius scale)
    sharpen_masking: float = 0.0     # 0.0 .. 100.0 (Sobel edge-only mask)
    denoise: float = 0.0             # 0.0 .. 100.0 (2D Sobel edge-guided luma denoise)
    denoise_detail: float = 50.0     # 0.0 .. 100.0 (Luma edge preservation weight)
    denoise_chroma: float = 0.0      # 0.0 .. 100.0 (Independent chroma denoise)
    grain_amount: float = 0.0        # 0.0 .. 100.0 (Organic film grain)
    grain_size: float = 25.0         # 0.0 .. 100.0 (Grain particle size)
    region_edits: dict[str, dict]    # Per-region overrides ("subject"|"background"|"sky" + mask_strokes)
    crop_rect: tuple[int, ...] | None = None  # (left, top, right, bottom)

    # Creative Presets, Look Profiles / .cube 3D LUTs & Selective Control Points
    effect: str = "none"             # Canonical look ID (15-look catalog), .cube LUT ("cube:<path>", legacy "lut:" fallback), or user preset ("preset:<id>")
    effect_intensity: float = 100.0  # 0.0 .. 200.0 (Look / LUT profile amount)
    selective_points: list[dict] = field(default_factory=list)

    # 3D Depth & Light 2.0
    depth_blur: float = 0.0          # Optical bokeh defocus strength
    focal_plane: float = 0.0         # Target focal depth slice
    bokeh_glow: float = 0.0          # Specular bokeh highlight bloom
    boundary_shift: float = 0.0      # Matte boundary expansion/contraction
    boundary_feather: float = 0.0    # Matte edge feathering
    relight_near: float = 0.0        # Legacy foreground fill lighting
    relight_far: float = 0.0         # Legacy background illumination balance
    warmth_near: float = 0.0         # Foreground warmth
    warmth_far: float = 0.0          # Background warmth
    relight_ambient_dim: float = 0.0 # Linear ambient background dimming
    virtual_lights: list[dict] = field(default_factory=list)  # Up to 3 3D Point/Spot/Rim lights (x, y, z, color, intensity, radius, mode)
    depth_haze: float = 0.0          # Beer-Lambert atmospheric depth fog
    depth_haze_warmth: float = 0.0   # Mist warmth tint
```

---

## 3. Mathematical & Algorithmic Specifications

### 3.1 Dual-Domain Denoise, 2D Sobel Edge Preservation & MAD Noise Estimation
Laplacian MAD noise estimate:
$$\hat{\sigma} = \frac{\text{median}(|\nabla^2 I - \text{median}(\nabla^2 I)|)}{0.6745}$$
Resolution-scaled bilateral smoothing separates chrominance (`denoise_chroma`, wide $\sigma_c$) from luminance (`denoise`). When `denoise >= 1.0`, full 2D Sobel gradient magnitude (`cv2.magnitude(gx, gy)`) computes `edge_weight`, modulated by **Detail preservation** (`denoise_detail`, scaling edge protection between `0.35` and `0.95`) so skies and flat shadows smooth cleanly while textures remain crisp.

### 3.2 Filmic Exposure, Smart Enhance, Content-Aware Structure & AgX Roll-Off
- **Levels & Whites/Blacks Stretching:** Baked with Filmic Exposure into the 256-entry uint8 `cv2.LUT` (`1.1 ms`).
- **Positive Exposure Shoulder:** $f_{\text{scaled}} = f \cdot (1 + 1.4 b)$, asymptotically compressed above $\text{knee} = 0.65$ via $f_{\text{compressed}} = \text{knee} + \frac{\Delta}{1 + 1.8\Delta}$ to avoid harsh highlight clipping.
- **Negative Exposure Toe:** Attenuates in stops ($2^{1.5 b}$) with subtle shadow toe lift $0.05 |b| f (1 - f)$ preserving deep shadow detail.
- **Smart Enhance (`0..100`):** Measures mean frame luminance to adaptively lift underexposed shadows/midtones, gently pull harsh highlights, add mild midtone contrast, and boost skin-safe vibrance from a single slider.
- **Content-Aware Structure (`-100..+100`):** Extracts high-frequency luminance detail and attenuates positive boosts by `75%` across warm human skin locus and `65%` across smooth bright sky/highlights.
- **CIE LAB Shadows/Highlights + Ambience & AgX Roll-Off:** Bilateral base/detail separation ($L = L_{\text{base}} + L_{\text{detail}}$) lifts dark regions while keeping micro-contrast punchy; highlights ($L^* > 220$) smoothly desaturate toward paper-white.
- **Clarity & Orton Glow / Golden Hour:** Midtone bell-curve `Clarity`, screen-blended `Orton Glow`, and warm highlight-weighted `Golden Hour`.

### 3.3 Color Temperature, Tint, Skin-Safe Vibrance & Upgraded Auto Adjust in CIE LAB
- **Temperature ($B^*$) & Tint ($A^*$):** Orthogonal chromatic offsets in perceptual LAB space. The Edit Ribbon **Exposure** (Brighter top → Darker bottom × Lower→Higher contrast) and **Color** (High/magenta tint top → Low/green tint bottom × Cooler→Warmer temperature) 3×3 variation menus match WLPG ordering with descriptive hover tooltips and live image previews.
- **Upgraded Configurable Auto Adjust (`analyze_auto_adjust`, `DEFAULT_AUTO_ADJUST_OPTIONS`):**
  - Supports 7 independent toggleable passes controlled via **Edit → Auto adjust ▾** (`exposure_contrast`, `colour_wb`, `detail_clarity`, `denoise`, `dehaze`, `straighten`, `perspective`).
  - **Key-Aware & Highlight-Safe Auto Exposure + Black Point Anchor:** Dampens median shifts on intentional low-key/high-key scenes, scales back positive brightness when `p98 > 232`, and lifts crushed/washed-out black points gently without clipping.
  - **Near-Neutral CIE Lab White Balance & Adaptive Vibrance:** Estimates color cast from low-chroma midtone pixels (`chroma < 24`, `28 < L < 228`), falls back to damped Gray-World when neutral pixels are scarce, and gates Detail/Sharpening by estimated Laplacian MAD noise $\hat{\sigma}$.
- **Skin-Safe Vibrance (Zero HSV Round-Trip):** Measures Euclidean chroma $C = \sqrt{(A^*-128)^2 + (B^*-128)^2}$ and proximity to the warm human skin locus ($A^* \approx 146, B^* \approx 152$):
  $$W_{\text{vibrance}} = \left(1 - \left(\frac{C}{128}\right)^{0.8}\right) \cdot \left(1 - 0.6 \cdot \text{clip}(1 - D_{\text{skin}}, 0, 1)\right)$$
  Boosting muted blues/greens cleanly without turning portraits orange.

### 3.4 Atmospheric Dehaze & Halo-Free Sharpening
- **Koschmieder Dark Channel Prior:** Estimates atmospheric light $A$ (99th percentile luminance $\ge 100$) and refines the transmission map $t(x)$ with a bilateral filter before recovering $J(x) = \frac{I(x) - A}{t(x)} + A$ without sky/horizon halos.
- **Luminance Unsharp Mask with Radius, Masking & Halo Clamping:** Evaluates Gaussian radius from `sharpen_radius` (`0.5x..2.5x`, floored proxy `res_scale >= 0.5`), applies $\pm 3.0$ dead-zone soft thresholding, clamps `sharp_delta` to `[-14, +18]` in `L*` to eliminate overshoot halos, and optionally gates flat regions via `sharpen_masking` (`Sobel` edge magnitude).

### 3.5 Regional Masking (`Whole | Subject | Bg | Sky`) & Interactive Mask Brush
- **Region Segmentation (`DepthAndMatteEngine.get_region_mask`):** Derives `subject` and `background` from `alpha_matte` and segments `sky` by combining upper-frame depth priors, blue/overcast/golden-hour sunset chromaticity, $5 \times 5$ local luminance standard deviation + 4-neighbor Laplacian texture rejection (excluding foliage/roofs), top-edge connected components, $3 \times 3$ morphological close, and Joint Guided Filter edge snapping.
- **Interactive Brush Touch-Up (`apply_region_mask_strokes`):** Supports normalized `Paint` and `Erase` edge-aware bilateral brush strokes per region (`mask_strokes`), reflected live in both the **Show mask** overlay and the region-masked histogram (`HistogramWidget.set_histogram_mask`).

### 3.6 Contextual Crop, Perspective Homography & Zero-Wedge Auto-Crop
- **Projective Keystone & Live GPU Proxy (`build_perspective_homography`, `apply_geometry_transform`):** Solves 4-point projective homographies from `perspective_v`, `perspective_h`, `straighten_deg`, `flip_h`, and `flip_v` (`cv2.getPerspectiveTransform` + `cv2.warpPerspective(..., flags=cv2.INTER_LANCZOS4)`), anchored at scene `(0, 0)` during interactive slider scrubbing and evaluated via `estimate_auto_perspective()` for architectural vertical convergence.
- **Zero-Border Auto-Straighten / Inscribed Homography Crop & Async AI Fill:** Analytically solves the largest axis-aligned inscribed rectangle (`compute_inscribed_rect_for_homography`) or matches original aspect ratio $R = W_0 / H_0$ (`detect_auto_straighten_angle`) with optional non-blocking background `LaMa` AI Expand corner fill (`chk_gen_fill` / `btn_ribbon_crop_ai_fill`):
  $$W_{\text{crop}} = \frac{W_0\cos\alpha - H_0\sin\alpha}{\cos 2\alpha}, \quad H_{\text{crop}} = \frac{H_0\cos\alpha - W_0\sin\alpha}{\cos 2\alpha}$$
- **U-Point Control Points:** Combines spatial falloff $w_s$ and LAB photometric affinity $w_c = \exp(-(\Delta E / 28)^2)$ using normalized $[0, 1]$ coordinates identical across proxy and master renders.

---

## 4. Photographic Preset Effects Engine

The Ribbon **Effects** gallery and the Fine Tune **Look** dropdown share a single 15-look catalog defined in [`src/imaging/look_catalog.py`](../src/imaging/look_catalog.py) (`BUILTIN_LOOKS`, `LOOK_ALIASES`, `canonical_look_id()`), rendered with vectorized float32 NumPy/OpenCV grading in [`src/imaging/film_looks.py`](../src/imaging/film_looks.py):

| Effect ID | Display Name | Category | Core Character |
| :--- | :--- | :--- | :--- |
| `none` | **As Shot** | `basic` | Original photo with no look applied |
| `natural` | **Natural** | `basic` | Subtle contrast & balanced everyday colour |
| `classic_chrome` | **Classic Chrome** | `film` | Documentary muted greens, cyan skies & rich contrast |
| `classic_neg` | **Classic Neg** | `film` | Punchy street film with cool shadows & warm highlights |
| `kodak_gold` | **Kodak Gold 200** | `film` | Sunlit golden midtones, warm reds & nostalgic contrast |
| `warm_portrait` | **Warm Portrait** | `portrait` | Portra-style warm golden skin tones & soft highlights |
| `soft_editorial` | **Soft Editorial** | `portrait` | Airy lifted midtones, muted greens & clean skin |
| `grand_pastel` | **Grand Pastel** | `creative` | Storybook pastel pinks, turquoise skies & sunlit warmth |
| `vivid_landscape` | **Vivid Landscape** | `landscape` | Velvia-style punchy skies & foliage with skin protection |
| `matte_vintage` | **Matte Vintage** | `vintage` | Soft lifted film blacks & subtle warm shadow fade |
| `cool_cinema` | **Cool Cinema** | `cinema` | Deep teal shadows & warm golden highlights |
| `cinestill_800t` | **CineStill 800T** | `cinema` | Tungsten night look with cool cyan shadows & amber highlights |
| `fine_art_bw` | **Acros B&W** | `bw` | Panchromatic fine-art monochrome with deep blacks |
| `ilford_hp5` | **Ilford HP5 B&W** | `bw` | Classic journalistic B&W with open shadows & subtle grain |
| `sepia` | **Sepia** | `bw` | Warm silver-bromide antique monochrome |

All built-in looks and imported `.cube` 3D LUTs blend continuously from `0%` to `200%` intensity (`effect_intensity`), adjustable from both Fine Tune's `Profile amount` slider and the compact **Strength** slider (`0–200%`, double-click resets to `100%`) at the bottom of the Ribbon **Effects** dropdown.

### 4.1 Custom User Edit Presets (`src/core/edit_presets.py`, `src/ui/edit_presets_ui.py`)
- Qt-free, `cv2`-free `UserEditPreset` records persist atomically to `<get_app_data_dir()>/edit_presets.json` with CRUD helpers (`Save…`, overwrite, rename, delete).
- `sanitize_recipe_for_preset()` strips per-photo geometry and local strokes (`crop_rect`, `straighten_deg`, `straighten_ai_fill`, `perspective_v`, `perspective_h`, `flip_h`, `flip_v`, `selective_points`, and `region_edits[*]["mask_strokes"]`) so applying a preset via `apply_preset_to_recipe()` never clobbers a photo's framing or retouching.
- Accessible as `"preset:<id>"` entries in both Fine Tune → **Presets** and the Ribbon **Effects → My Presets** section (with live hover preview in Single Image View and Gallery View).

---

## 5. Interactive Spot Fix (Retouch & Red Eye) and WYSIWYG Markup

### 5.1 Unified Spot Fix & Neural LaMa Inpainting (`src/ui/viewer_retouch_controller.py`, `src/ui/media_viewer.py`, `src/imaging/creative_effects.py`)
- **Mutual-Exclusion Modes:** Compact floating toolbar toggles **Blemish** healing, **Object eraser** (powered by `LaMaInpaintEngine` with automatic frequency-separation + Telea fallback when the add-on is not installed), and **Red eye** reduction sharing a continuous $6\text{px}..80\text{px}$ slider, `[` / `]` keyboard sizing, unified **`B`** Hold-to-Compare (also shared by **Fine Tune** and **Depth & Light**, preserving `_original_pixmap` before the first bake), and **`Shift+Drag` Straight Line Mode** (live brush-width + dashed center-guide preview healing film scratches or power lines in a single stroke).
- **Unified LaMa ONNX Inpainting (`LaMaInpaintEngine`):** Runs `lama_fp32.onnx` (Fast Fourier Convolutions with image-wide receptive field) inside padded $512 \times 512$ local bounding-box crops with $21\text{px}$ feathered Gaussian alpha blending into surrounding pixels. Reused across **Spot Fix Object Eraser**, **Crop & Straighten Generative Corner Fill** (`chk_gen_fill`), **Panorama Stitcher Boundary Fill**, and **Depth & Light Background Removal Fill**. Managed via *File → Options → Add-ons*, where `get_lama_model_status()` inspects disk state without eagerly loading ONNX Runtime into memory.
- **Exact 1:1 View-Scale Geometry:** Brush radius maps dynamically through graphics transform scale $M_{11}$ ($r_{\text{scene}} = r_{\text{screen}} / \text{scale}$, $r_{\text{master}} = \max(2, \text{round}(r_{\text{scene}}))$) paired with a dual-ring high-contrast cursor.
- **Frequency-Separation Texture Transfer (Blemish):** Splits local illumination via Gaussian blur ($L_{\text{low}}$ inpainted via Telea), extracts high-frequency pores/grain ($I_{\text{high}} = I - I_{\text{low}}$), evaluates surrounding candidate patches and blends the **top-2 best-match directional donor** patches via `cv2.warpAffine`, variance-normalizes ($\sigma_{\text{donor}} / \sigma_{\text{transferred}}$), and recombines cleanly without smudging.
- **Dual-Mode Red Eye:** Connected-component pupil detection (`r_ratio >= 1.25`, morphological closing to protect white corneal glints, neutral dark replacement) triggered either by brush click/stroke or legacy box drag.

### 5.2 Contextual Markup Studio Ribbon & WYSIWYG Engine (`src/ui/markup_overlay.py`, `src/ui/markup_assets.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`)
- **Contextual `Markup` Ribbon Tab & 9 Tools:** Entering Markup opens a dedicated `Markup` tab (`Edit | Create | View | Markup`) with 9 WLPG tools:
  - **Select (`V` / Hold `Alt` temporary Select):** Reselects any session markup item for interactive move, 4-corner resize, on-canvas rotation (round top handle + corner outer-zone rotate), `Edit Text`, `Duplicate` (`Ctrl+D`), undoable `Delete` (`Del`), and global `Ctrl+C` / `Ctrl+V` copy/paste from any active tool. Uses an app-level `Key_Alt` event filter so holding `Alt` temporarily switches to Select without Windows menu-bar focus stealing.
  - **Pen:** Freehand strokes with non-cumulative live opacity (`item.setOpacity`) so overlapping strokes never darken mid-stroke.
  - **Text:** True WYSIWYG inline editor (transparent canvas, live `QTextCharFormat` outline stroke and `QGraphicsDropShadowEffect` shadow preview while typing, first click-away commits/deselects, `Enter` commits, `Shift+Enter` newline) with Font, Bold/Italic, Alignment, an editable Canva/Fluent-style `[ − | pt | + ]` **Text Size** stepper + popup preset list (`12–440 pt`), and icon-equipped `Pill / Outline / Shadow / Plain` style dropdown.
  - **Shapes ▾ (4×3 Visual Gallery):** Rectangle, Ellipse, Triangle, Diamond, Pentagon, Hexagon, Octagon, Star, Heart, Block Arrow, Speech Bubble, and Thought Bubble; `Outline / Solid / Both` fill style (filled shapes use the Secondary/Background colour) and `Solid / Outlined / Dashed / Dotted` border line styles.
  - **Line ▾:** Straight Line, Single Arrow, and Double Arrow with `Solid / Outlined / Dashed / Dotted` styles, live post-draw style switching, 4-corner resize, and on-canvas rotation.
  - **Obscure ▾:** Privacy Blur ($\sigma$ scaled by Level) and Mosaic Pixelation in either Brush or Box mode (Brush Size slider hidden in Box mode; neutral frosted preview with no blue selection box).
  - **Stickers ▾ & Stamp ▾:** Drag-to-draw 16-sticker (`4×4`) pure-vector gallery (expressions, callouts, and symbols) and live-editable metadata/watermark/step stamps (Place GPS, Date, Camera, auto-incrementing **Step Number (1, 2, 3…)** circular badge with Undo/Clear counter tracking, and Custom Watermark), both dynamically updating their Ribbon button icon to reflect the active selection.
  - **Magnify:** Antialiased `QBrush` glass loupe (`1.5x..4.0x` zoom + configurable initial circle Size).
- **Resolution-Aware Defaults & Paint-Style Colours:** Automatically scales initial stroke/text width to the photo's short edge (`12..48px` on photos `>= 600px`, `16px` fallback) so annotations are immediately legible on 12MP–45MP photos. Defaults to Black (`#111111`) foreground / White (`#FFFFFF`) background with a 3×6 swatch grid (`18×18`), enlarged `48×46` overlapping foreground/background chip (`⇄` / `X` swap), and a `36×36` Paint-style rainbow colour wheel (`make_rainbow_color_wheel_icon()`).
- **Zero-Jump Full-Res ROI Baking & Safe Undo:** `flatten_markup_element_roi()` renders only the element's padded bounding box (with explicit `.copy()` to avoid NumPy view aliasing) and paints the dirty ROI directly onto the full-resolution `QPixmap` in place (`scale=1.0`), eliminating viewport jumps and proxy flashes. `PixelArrayUndoCommand` stores only modified bounding-box slices (`<15 KB` vs full 24MP frames) plus `_markup_elements` snapshots so Undo/Redo and Delete/Reselect remain strictly consistent.

---

## 6. 3D Depth & Light 2.0 Subsystem (`src/imaging/creative_effects.py`)

### 6.1 Dual Inference Engine, 3D Surface Normals & Proxy Caching
- **ONNX Runtime:** Uses `DepthAndMatteEngine` (`depth_anything_v2_vits.onnx` / `midas_v21_small_256.onnx` for continuous depth $D \in [0, 1]$ and `u2netp.onnx` / `modnet.onnx` / `rmbg-1.4.onnx` for alpha matting $M \in [0, 1]$) with zero-dependency Haar + GrabCut + Joint Guided Filter fallback. Computed once per `media_id` at $640\text{px}$ (`_base_cache`) and bilinearly scaled (`<0.5ms`). `depth_anything_v2_vits.onnx` (~99 MB) is delivered as an optional downloadable add-on via *File → Options → Add-ons*: `get_depth_model_status()` inspects disk state without loading ONNX Runtime, supports an enable/disable toggle, auto-casts FP16/FP32 inputs, uses `1%–99%` percentile disparity normalization, and surfaces a compact `DepthAddonHintBanner` in Depth & Light 2.0 when not installed.
- **3D Surface Normal Reconstruction:** Derives smooth surface normals $\mathbf{N} = \text{normalize}(-\partial D/\partial x, -\partial D/\partial y, \tau)$ directly from the monocular depth field so directional lighting wraps naturally around faces, clothing, and foreground geometry.

### 6.2 Virtual 3D Lighting, Bokeh & Atmospheric Depth
- **3D Virtual Studio Lights (`virtual_lights`, up to 3 lights):** Supports interactive on-canvas draggable **Point**, **Spot**, and **Rim** lights with Lambertian + Blinn-Phong specular shading against reconstructed 3D normals, distance attenuation, colour temperature/RGB tinting, linear ambient dimming (`relight_ambient_dim`), and **6 studio sphere presets** (plus legacy near/far Z-slice fill compatibility). The Ribbon **`Edit → Depth & Light ▾`** split button exposes `QUICK_DEPTH_LIGHT_PRESETS` (`src/imaging/relight_presets.py`) for one-click Portrait Blur, Atmospheric Mist, all 6 Studio Relight presets, and depth/light-only reset without clearing the active colour look.
- **Optical Bokeh Blur (`35.0 ms` at 1280px):** Defocus map $\delta = |D - z_f| \cdot (1 - M \cdot [z_f < 0.25])$ evaluated at $640\text{px}$ in linear light (`_LUT_LIN_TO_SRGB`) with adjustable `boundary_shift`/`boundary_feather` and specular highlight bloom.
- **Beer-Lambert Depth Haze (`26.0 ms` at 1280px):** Transmittance $T = 1 - \exp(-\beta D^2)$ masked cleanly behind foreground subjects.

---

## 7. Multi-Photo Creation Studio (`src/imaging/create_tools.py`, `src/imaging/year_in_review_renderer.py`, `src/ui/create_studio/`)

Hosted as integrated full-window workspaces (`CreateWorkspaceBase` inside `MainWindow`'s central stack with dedicated contextual Create Studio chrome, superseding the legacy modal dialogs):

1. **ICE-Style Panorama Stitcher (`PanoramaWorkspace` — `panorama_workspace.py`):** Background `PanoramaWorker` loads EXIF-safe frames and runs OpenCV `Stitcher` (or `estimate_homography_with_fallback`: SIFT/ORB → OpenCV 5.0 ALIKED/DISK + LightGlue learned matcher when ONNX weights are present → CLAHE-boosted SIFT, all solved with `USAC_MAGSAC` homography) with OpenCL disabled (`cv2.ocl.setUseOpenCL(False)`) and a `2400px` input long-edge cap for stability, plus exposure compensation, multi-band Laplacian feathering, Navier-Stokes/Telea or `LaMa` corner gap fill, and **Largest Interior Rectangle Auto-Crop** (`find_largest_interior_rectangle`) via 2D histogram monotonic stacks.
2. **Interactive Collage & "Then & Now" (`CollageWorkspace` — `collage_workspace.py`):** Smart hero face slot protection (`>94%` opacity lock, $40\%$ upward headroom crop) guaranteeing $100\%$ gapless grid/masonry coverage (1–35 photos), tactile **Polaroid Table Scatter** with drop shadows and date/caption stamping, chronological **Then & Now** comparison cards, 2-row curated backdrop swatches (neutrals + editorial pastels) paired with the shared Paint-style rainbow colour wheel picker, and per-slot zoom/pan/shape framing.
3. **Photo Fuse (`PhotoFuseWorkspace` — `photo_fuse_workspace.py`):** Background `_PhotoFuseWorker` loads frames, aligns burst shots via `estimate_homography_with_fallback` (SIFT/ORB + `USAC_MAGSAC` homography with OpenCV 5.0 ALIKED/DISK + LightGlue and CLAHE fallbacks, $\ge 6$ inliers, determinant sanity gate, and warning banner for unalignable shots), and detects faces with a CPU-only InsightFace detection session (`allowed_modules=["detection"]`, `det_score >= 0.55`, 5-point landmark gate, strict Haar fallback). Features a visual Base Shot thumbnail picker with per-base caching (`_base_cache`), per-face local alignment (`_align_face_patch_local` via 5-point landmark `estimateAffinePartial2D` or Euclidean ECC fallback), mask-aware CIE LAB color matching, multi-band Laplacian pyramid blending (up to 5 levels), a **Show face boxes** toggle, and a **View Original Base** comparison banner.
4. **Colour Pop (`ColourPopWorkspace` — `colour_pop_workspace.py`):** Subject mask seeded from face detections or center saliency + Photoshop-style multi-color eyedropper (`Click` set, `Shift+Click` add, `Right/Alt+Click` remove) refined with He et al. Joint Guided Filter edge snapping.
5. **Photo Movie (`PhotoMovieWorkspace` — `photo_movie_workspace.py` & `src/imaging/photo_movie.py`):** Qt-free, lazy-`cv2` single- and multi-photo movie studio featuring face-aware Ken Burns pan/zoom trajectories, `16:9` / `9:16` / `1:1` / native aspect ratios, `Smart Fill` and `Ambient Backdrop` framing, linear-light cross-fades / dip-to-black / slide / cut transitions, bundled `Outfit.ttf` opening title cards and date/place captions, live 30 FPS storyboard playback with optional `QtMultimedia` music preview, and background FFmpeg H.264 (+ AAC soundtrack) / animated GIF / animated WebP export.
6. **Year in Review (`YearInReviewWorkspace` — `year_in_review_workspace.py`):** Integrated 16-slide annual and All Time story studio powered by `src/core/year_in_review.py` and `src/imaging/year_in_review_renderer.py`, featuring 6 palettes, 3 aspect ratios, safe-sharing `privacy_mode`, checkable slide deck + bottom thumbnail strip, module-level `QRunnable` off-thread stats/render/export workers, frameless `YearInReviewSlideshowDialog` playback, atomic PNG/JPEG export, and collision-safe **Save Highlights Album**.
7. **Web Gallery (`WebGalleryWorkspace` — `web_gallery_workspace.py` & `src/imaging/web_gallery.py`):** Qt-free, `cv2`-free offline HTML5 photo gallery studio with a native `QPainter` live preview (no `QWebEngineView`), cloud-placeholder-safe upright sRGB encoding with all EXIF/GPS/thumbnails stripped, 3 reader themes (`Clean Light`, `Warm Paper`, `Dark Studio` + live Light/Dark toggle), 3 layouts (`Masonry`, `Mosaic`, `Uniform Grid`), fullscreen lightbox with keyboard/touch-swipe/4 s slideshow, drag/button reorderable tray with **Cover ★** selection, temporary **Preview in Browser**, and cancellable atomic **Folder**, **ZIP**, or **Single HTML** export.

---

## 8. Viewer Workflow, Save Controls & Grid Polish (`src/ui/viewer_save_helper.py`)

- **Save to Original, Save as Copy & `UnsavedChangesDialog`:** Edit ribbon houses `SaveCopySplitContainer` (*Save in original location*, *Choose Location...*, *Options...*). `Options -> Edit` configures destination (original folder, custom path, or `"Ask each time"`), naming tokens (`{stem}_edited`, `{stem} (edited)`, `{stem}_copy`, `{stem}-edit`), collision suffixing (`_2`, `_3`), and `save_copy_switch_view` auto-switching. Navigating away or closing the app with uncommitted edits presents the themed **`UnsavedChangesDialog`** (`src/ui/dialogs.py`), cleanly separating **Don't Save** (left) from **Keep Editing (`Esc`)**, **Save as Copy**, and **Save (`Enter`)** (right) with a `"Use Save / Save as Copy as default"` checkbox. For Ultra HDR gain-map JPEGs (`media.is_hdr = 1`), pixel-editing saves display an inline SDR-flattening notice in `UnsavedChangesDialog` and a shared `confirm_ultra_hdr_flatten()` guard (`QSettings` `"ui/warn_hdr_flatten"`) before flattening to SDR while backing up the original (restoring `is_hdr` on revert).
- **Copy / Paste Edit Adjustments (`Ctrl+Shift+C` / `Ctrl+Shift+V`):** `describe_recipe_changed_groups()` and `merge_recipe_groups()` copy non-destructive Fine Tune & geometry adjustments (including persisted `recipe_json` recipes from earlier sessions via `resolve_copy_edit_recipe()`) from an edited photo and paste them via single-step Undo in `SingleMediaViewer.apply_pasted_recipe()` or via `PasteAdjustmentsDialog` across multi-photo Grid View selections with centralized `Original Images` (or opt-in `.OriginalFiles/`) backups.
- **Export & Resize (`src/ui/export_dialog.py`):** Batch or single-photo export supporting target long-edge / dimension presets, JPEG/PNG/WebP quality & format conversion, metadata preservation toggles, and collision-safe output naming.
- **WLPG Crop / Uncrop:** Entering Crop mode on previously cropped photos displays the full uncropped image with the existing crop rectangle adjustable outward or resettable via `"Full Image (Uncrop)"`.
- **Metadata & Face Coordinate Healing:** Spatial edits (crop, straighten, 90° rotate) re-project `[0, 1]` face boxes, purge cached thumbnails, preserve orientation consistency, and mark `metadata_dirty = 1` for XMP/EXIF sync.
- **Authentic Windows `Open with ▸` & Edit Nomenclature:** Inspects Windows Registry (`QFileIconProvider`) for registered apps, opens native `rundll32 shell32.dll,OpenAs_RunDLL`, standardizes **Colour** spelling, and maintains a self-healing thumbnail paint queue (`visible_media_ids(buffer_rows=4)` + decode error flag cleanup).
- **Gallery-Mode Quick Adjustments & Live Hover Previews (`src/ui/grid_quick_edit_helper.py`):** In Grid View, canvas-only Edit ribbon controls (Crop, Spot fix, Markup, Fine tune, Depth & light) are hidden while keeping Auto adjust, Straighten, Colour, Exposure, Copy/Paste edits, Effects, **My Presets**, and Revert to original in place. `GridQuickEditPreviewController` previews Effects, Exposure, Colour, and `"preset:<id>"` recipes live on up to 12 visible selected cached thumbnails with zero disk I/O; applying or reverting edits runs on a background `QRunnable` with `Original Images` vault backups and EXIF/ICC preservation.
- **Single Media Viewer Context Actions & Video Frame Capture (`src/imaging/video_frame_capture.py`):** Unified photo right-click menu with **Flag ▸**, **Edit ▸**, **Scan ▸**, **Find Similar Photos...** (non-blocking progressive search), and **Compare** integration alongside non-destructive Fine Tune, Crop, Spot Fix, and Markup modes. Video playback adds **"Save still frame as photo"**, extracting the current full-resolution frame as a collision-safe JPEG in the same folder with offset EXIF capture date + GPS coordinates and immediate catalog indexing.

---

## 9. Verification & Automated Test Coverage

| Subsystem | Test Suite | Verified Coverage |
| :--- | :--- | :--- |
| **Core Edit & OpenCV** | [`tests/test_modern_opencv_engine.py`](../tests/test_modern_opencv_engine.py), [`tests/test_modern_editor_pipeline.py`](../tests/test_modern_editor_pipeline.py), [`tests/test_raw_fastpath_and_finetune_ux.py`](../tests/test_raw_fastpath_and_finetune_ux.py) | LUT parity, exposure shoulder/toe, AgX highlight chroma roll-off, CIE LAB ambience, vibrance skin locus, U-Point, auto-straighten, RAW embedded JPEG fast-path, focus-aware sliders & RGB histogram |
| **Markup & Callouts** | [`tests/test_markup_ribbon_and_video_immersive.py`](../tests/test_markup_ribbon_and_video_immersive.py), [`tests/test_markup_wysiwyg_and_tools.py`](../tests/test_markup_wysiwyg_and_tools.py), [`tests/test_markup_interactive_move_and_crop.py`](../tests/test_markup_interactive_move_and_crop.py) | Contextual Markup Ribbon, Select/Alt-hold, 9 tools, WYSIWYG inline text, shapes/lines/obscure/stickers/stamp, ROI full-res baking, `PixelArrayUndoCommand`, `.OriginalFiles` save & clear |
| **Spot Fix & Brush** | [`tests/test_spot_fix_consolidation_and_brush_scale.py`](../tests/test_spot_fix_consolidation_and_brush_scale.py) | Frequency separation transfer, 1:1 cursor view scale, `[`/`]` shortcuts, dual-mode red eye, `Esc` cascade |
| **Depth & Light** | [`tests/test_depth_light_and_save_workflow.py`](../tests/test_depth_light_and_save_workflow.py), [`tests/test_photo_movie_and_depth_addon.py`](../tests/test_photo_movie_and_depth_addon.py) | `DepthAndMatteEngine` proxy/master cache, bokeh, relight, haze, optional Depth Anything V2 add-on lifecycle/FP16/percentile normalization, Save vs Save as Copy, dock bindings |
| **Re-Editable Recipes (`recipe_json`)** | [`tests/test_v033_reeditable_recipes.py`](../tests/test_v033_reeditable_recipes.py) | Versioned recipe envelope, LUT fallback, lazy hydration, destructive-edit gating, XMP `recipe_file_sig` sync, `orig_face_rects` crop re-projection & cross-session Copy Edits |
| **Gallery Quick Edits, Film Looks & User Presets** | [`tests/test_v038_gallery_quick_edits.py`](../tests/test_v038_gallery_quick_edits.py), [`tests/test_v039_film_looks_and_fixes.py`](../tests/test_v039_film_looks_and_fixes.py), [`tests/test_v039_custom_edit_presets.py`](../tests/test_v039_custom_edit_presets.py) | Grid-mode quick adjustments & zero-disk-I/O live hover previews, unified 15-look `BUILTIN_LOOKS` catalog & film grades, Auto Straighten / Auto Adjust fixes, legacy `lut:` detection, and atomic `UserEditPreset` CRUD & geometry/mask sanitization |
| **Create Studio** | [`tests/test_create_tools.py`](../tests/test_create_tools.py), [`tests/test_create_tools_overhaul.py`](../tests/test_create_tools_overhaul.py), [`tests/test_photo_fuse_and_ribbon_effects_fixes.py`](../tests/test_photo_fuse_and_ribbon_effects_fixes.py), [`tests/test_creative_and_markup.py`](../tests/test_creative_and_markup.py), [`tests/test_photo_movie_and_depth_addon.py`](../tests/test_photo_movie_and_depth_addon.py), [`tests/test_v032_year_in_review_engine.py`](../tests/test_v032_year_in_review_engine.py), [`tests/test_v032_year_in_review_workspace.py`](../tests/test_v032_year_in_review_workspace.py), [`tests/test_v048_web_gallery.py`](../tests/test_v048_web_gallery.py) | Panorama inscribed crop, Photo Fuse landmark alignment & Laplacian blending, Base Shot caching & UI, Collage face safety, Colour Pop, Photo Movie engine/workspace & exports, Year in Review analytics, 12-slide renderer, workspace, slideshow, export & Highlights album, Web Gallery Qt-free/cv2-free engine, privacy stripping, cloud guard, atomic exports, workspace & entry points |
| **Orientation, Codecs & Ribbon** | [`tests/test_nextgen_codecs.py`](../tests/test_nextgen_codecs.py), [`tests/test_thumbnail_orientation_and_markup_fit.py`](../tests/test_thumbnail_orientation_and_markup_fit.py), [`tests/test_wp07_drag_openwith_ribbon.py`](../tests/test_wp07_drag_openwith_ribbon.py), [`tests/test_perspective_and_crop_ribbon.py`](../tests/test_perspective_and_crop_ribbon.py) | HEIC/AVIF/JXL + Display P3 ICC + magic-byte sniffing, post-edit orientation preservation, Windows `Open with`, contextual Crop Ribbon & keystone perspective, configurable Auto Adjust |
