# Essentials Photo Gallery - Releases

Release history matching the published GitHub Releases (`EssentialsPhotoGallery_Setup_x64.exe`).

---

## Essentials Photo Gallery v0.29.0

**Essentials Photo Gallery 0.29.0** introduces the optional **ExifTool v13.x** add-on (enthusiast Lens, Film / Profile & Shutter Count inspection, searchable **Properties → All Metadata**, safe Tier-2 in-file write-back for HEIC/AVIF/JXL/TIFF/DNG/MP4/MOV, and accurate timezone-aware video GPS & dates), a **Virtualized People Directory Canvas** for instant 60 FPS scrolling and drag-to-merge, **resizable Batch People Tag** tiles with album-style navigation and a Gallery-matched scrollbar, **Right Pane actual-photo face crops**, **Fine Tune Split View** edge-to-edge polish, **ranked People Autocomplete**, **`Go to Folder in Gallery`**, and broad main-thread freeze elimination.

### What's New

- **Optional ExifTool v13.x Add-on (Enthusiast Metadata, Searchable Properties & Safe Tier-2 Write-Back):**
  - **Zero-Boot-Cost Lazy Service:** Resolves ExifTool without spawning a process at launch, starts a persistent background service lazily on first use with automatic recovery and idle shutdown, skips OneDrive cloud-only placeholders, and installs/updates cleanly via **Options → Add-ons**.
  - **Lazy Enrichment & Conditional Right Info Pane:** Enriches Lens Model, 35 mm focal length, Film / Profile (including Fujifilm monochrome/Acros profiles), and Shutter Count into your catalog without marking files dirty, surfacing **Lens** and **Film / Profile** in the Right Information Pane only when present.
  - **Two-Tab Properties Dialog:** Replaces the bare Windows-only popup with a themed two-tab dialog (**General** summary including Lens, Film / Profile, and Shutter Count + searchable read-only **All Metadata** tree grouped by family with **Copy Value**, **Copy Tag = Value**, **Copy All**, async loading, and pure-Python fallback when ExifTool is not installed).
  - **Safe Tier-2 In-File Write-Back:** When ExifTool is installed, embeds ratings (including Windows-readable star ratings and video ratings), captions, hierarchical tags, GPS/location, capture dates, and confirmed still-image face regions directly inside **HEIC/HEIF/AVIF/JXL, TIFF, DNG, and MP4/MOV/M4V** while keeping pure-Python lossless JPEG/PNG/WebP embedding as Tier 1 and opt-in RAW `.xmp` sidecars unchanged.
  - **Accurate Video GPS & Timezone-Aware Creation Dates:** Preserves camera local wall-clock time on `.mp4`/`.mov`/`.m4v` alongside video GPS coordinates and offline reverse geocoding without triggering spurious dirty-metadata writes.
  - **Compare View Lens/Film Diff & AF Fallback:** Highlights differing **Lens** and **Film / Profile** tags across Compare panes and adds an ExifTool MakerNote autofocus-area fallback with EXIF orientation rotation.
  - **Clean Automatic & Library Backfill:** Automatically enriches newly imported RAWs and videos after scan/watcher completion, and provides a pausable/cancellable **`Scan existing library (RAWs, DSLR & videos)`** button inside **Options → Add-ons**.
- **Virtualized Named People Canvas:** Replaced 500+ individual widget cards and batched layout timers in **People Directory** with a single virtualized `QPainter` canvas and off-thread circular avatar decoding for instant 60 FPS opens, resizes, hover/context menus, drag-to-merge, and instantaneous 4-theme switching.
- **Resizable Batch People Tag & Gallery-Matched Scrollbar:** Added smooth face-tile scaling (`88–220 px`, persisted across sessions) controlled via the status-bar zoom slider, `−`/`+` zoom buttons, View ribbon zoom, and `Ctrl+Wheel`; synced the Batch People vertical scrollbar pixel-for-pixel with Gallery View's rounded 10 px pill scrollbar across all 4 themes; and made view-mode switching asynchronous.
- **Right Pane Actual-Photo Face Crops:** Ensured boxed faces (`rect_w, rect_h > 0.001`) in the Right Pane always render that specific face's crop from the active photo (cropping on demand from the cached thumbnail or local file and backfilling `face_thumbnails` off-thread when missing) rather than substituting global person cover avatars or generic blue silhouettes on untagged `"Who is this?"` faces.
- **`Go to Folder in Gallery` Context Action:** Added **Go to Folder in Gallery** to photo right-click menus in both Grid View and Single Image View (for cataloged items), clearing conflicting filters, jumping to the parent folder in the Navigation Pane, and selecting/scrolling to the exact photo.
- **Album-Style Batch People Navigation:** Double-clicking a face tile in **Batch People Tag** opens `SingleMediaViewer` scoped to the ordered pending batch photos so `Left`/`Right` steps strictly through those suggestions (returning cleanly to Batch People on `Esc`), and `Left`/`Right` inside the `Space` preview popover steps between adjacent suggestions in place.
- **Fine Tune Split View — Full Edge-to-Edge Drag & Auto-Off Lifecycle:** Removed interior margin clamps on `SplitCurtainState` so the before/after curtain drags cleanly to `0.0` (100% Edited) and `1.0` (100% Original) while keeping the grab handle interactive at both edges and auto-hiding orphaned `Original` / `Edited` corner pills when collapsed. Split View now turns off automatically when leaving Fine Tune, Depth & Light, or Crop, switching to Markup/Spot Fix, navigating between photos, or returning to the Grid View, and the `Y` shortcut is guarded to active Split-capable edit modes.
- **Prefix-First, Photo-Count-Weighted People Autocomplete:** Added `RankedPeopleCompleter` (`src/ui/people_autocomplete.py`) wired into **Add people tags** in the Right Pane and **Tag someone** face popups, ranking exact matches, then prefix matches, then word-boundary matches, then substring matches, breaking ties by tagged photo count descending so frequent people appear at the top.

### Improvements & Fixes

- **People View `Gallery Layout` Guard:** Disabled **Gallery Layout** in non-gallery views and guarded the layout handler so clicking it in People View never switches away to a gallery.
- **Eliminated `BottomFilmstripDock` N+1 Freeze:** Replaced per-item `get_media_detail()` loops during Batch People album navigation with a single batched `get_filmstrip_records_by_ids()` query and `tuple(media_ids)` caching so `Left`/`Right` key presses are instantaneous.
- **Sub-5 ms Restricted-Person Lookup & Cached Header Completer:** Added the `idx_media_people_person_state_media` covering index and per-person short-circuiting `EXISTS` in `compute_restricted_person_ids()`, cached `ExifToolService` resolved paths in memory (invalidated on set/install/uninstall), and cached `PersonHeaderBar` autocomplete names across `load_person()` navigation.
- **Zero-Stall Viewer Flipping & Instant Virtualized Theme Switching:** Made `SingleMediaViewer.set_dark_mode()`, `_apply_floating_toolbar_theme()`, and `MarkupFloatingToolbar.set_dark_mode()` idempotent on unchanged theme state, skipped redundant `_render_current_recipe()` calls from `set_crop_mode(False)` during `load_media()`, and updated `PeopleDirectoryView` theme switching to repaint `VirtualizedPeopleGridCanvas` instantaneously without rebuilding widgets.
- **Hidden Histogram Short-Circuit & Fast Stride Subsampling:** Skipped histogram computation in `HistogramWidget.set_histogram_data()` when hidden (recomputing lazily on `showEvent()`) and replaced full-resolution `PIL.Image.resize()` with NumPy stride subsampling when visible.
- **Chunked Face-Suggestion Writes, Off-Thread OCR & Options Fix:** Batched `CatalogRepository.update_suggested_matches()` into 250-row committed chunks so GUI writes never block behind multi-second locks, suppressed throwaway full-catalog queries in `_on_directory_unnamed_selected()` (`emit_signal=False`), added `OcrEngine.peek_available_backend()` so `_start_ocr_worker()` never constructs `onnxruntime.InferenceSession` on the GUI thread, fixed `NameError` in `options_dialog.py:apply_face_addon_status()`, and resolved all 6 legacy pytest collection errors (`1,167` tests collected, `0` errors).

<details>
<summary>Full Technical Changelog</summary>

- **ExifTool v13.x Service, Add-on, Tier-2 Write-Back & Properties (`src/core/exiftool_service.py`, `src/workers/addon_download_worker.py`, `src/workers/xmp_sync_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/properties_dialog.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/right_tag_dock.py`):**
  - Implemented `ExifToolService` with zero-boot path resolution + in-memory path caching (`invalidate_exiftool_path_cache()` on `set_custom_exiftool_path()`, `download_exiftool_addon()`, and `uninstall_exiftool_addon()`), numeric `-execute<seq>` `-stay_open` framing, `8.0 s` queue timeout recovery, `180 s` idle auto-shutdown, OneDrive cloud-only guards (`is_cloud_only_stat()`), `resolve_latest_exiftool_release()` SourceForge + SHA-256 downloader, `read_enthusiast_summary()`, `read_all_metadata()`, `read_video_metadata()`, and `write_metadata()`.
  - Added `media.film_mode`, `media.shutter_count`, `media.exiftool_enriched` schema columns (never setting `metadata_dirty = 1` on enrichment); 150 ms debounced enrichment (`exiftool_enrichment_helper.py`); conditional `lbl_lens` / `lbl_film_mode` rows in `TagAndCaptionDock`; `PropertiesDialog` two-tab inspector; Tier-2 `EXIFTOOL_WRITABLE_EXTS` routing + video lock deferral in `xmp_sync_worker.py` and `connection.py`; automatic new-import RAW/video enrichment; `LibraryExifToolBackfillWorker` in **Options → Add-ons**; and fixed `NameError` in `apply_face_addon_status()`.
- **Virtualized People Canvas, Batch People Zoom & Right Pane Face Crops (`src/ui/people_grid_canvas.py`, `src/ui/people_directory_view.py`, `src/ui/batch_people_view.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/theme_tokens.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`):**
  - Built `VirtualizedPeopleGridCanvas` (`O(1)` layout & hit-testing, viewport-clipped `paintEvent`, drag-to-merge, instant `apply_theme`) + `_AvatarDecodeWorker`; added `BatchPeopleView.set_card_size()` (`88–220 px`, `QSettings("ui/batch_people_thumb_size")`), `Ctrl+Wheel`, `MainWindow` slider/ribbon sync, Gallery-matched `scrollbar_qss()`, and async `set_view_mode()`; enforced strict photo-crop priority for boxed faces in `get_media_detail()` and `TagAndCaptionDock._crop_face_pixmap_from_photo()`.
- **Filmstrip Batching, Restricted-Person Index, Compare AF & Freeze Fixes (`src/db/filmstrip_queries.py`, `src/ui/bottom_filmstrip_dock.py`, `src/db/connection.py`, `db/schema.sql`, `src/core/af_area_parser.py`, `src/ui/compare_view.py`, `src/ui/grid_view.py`, `src/ui/people_autocomplete.py`, `src/ui/split_curtain.py`, `src/core/ocr_engine.py`, `src/db/repository.py`):**
  - Added `fetch_filmstrip_records_by_ids()` + `BottomFilmstripDock._build_override_records()` caching; added `idx_media_people_person_state_media` + `compute_restricted_person_ids()` `EXISTS` short-circuit; added `_extract_exiftool_af_areas()` + Compare `lens`/`film_mode` diffing; added `Go to Folder in Gallery`, edge-to-edge `SplitCurtainState` + auto-off guards, `RankedPeopleCompleter`, chunked `update_suggested_matches()`, `OcrEngine.peek_available_backend()`, and hidden-histogram short-circuiting.

</details>

---

## Essentials Photo Gallery v0.28.0

**Essentials Photo Gallery 0.28.0** is a major workflow, responsiveness, and metadata-hygiene release. It introduces **Guided Upright** 4-line perspective correction in Crop, automatic full-sensor demosaicing when zooming to `100%+` on camera RAW files, standalone external **"Open with..."** viewing without polluting your catalog, and lossless in-file XMP embedding for **JPEG, PNG (`iTXt`), and WebP (`XMP `)** alongside opt-in Camera RAW `.xmp` sidecars. On the responsiveness front, it eliminates navigation and view-switching stalls, smooths out **People Directory** and **Batch People Tag** loading with crisp full-resolution face crops, recovers nested subfolders after interrupted imports with live newest-first EXIF enrichment, and polishes Cut/Copy/Paste, `Esc` hierarchy navigation, view-preference persistence, and search `AND`/`OR` toggling.

### What's New

- **Guided Upright Perspective (4-Line Helper in Crop):** Added a checkable **Guided** mode inside the Crop Geometry ribbon allowing you to drag 2 to 4 vertical or horizontal edge lines directly on tilted architecture (right-click undoes the last line), solved via damped Gauss-Newton projective fitting with live warped preview and cyan/amber overlays.
- **Automatic Full Demosaic on 100%+ RAW Zoom:** Zooming to `>= 100%` in Single Image View on a camera RAW file whose embedded preview is `< 60%` of full sensor resolution automatically triggers background full `rawpy` demosaicing so fine detail is crisp without adding extra preferences.
- **Standalone External `"Open with"` Mode & Installer Registration:** Launching Essentials Photo Gallery via Explorer **"Open with..."** or a CLI file argument on a file outside your library opens directly in standalone `SingleMediaViewer` mode with non-recursive sibling `Next`/`Prev` navigation, an optional Info-pane **Add folder to library...** button, and clean `Esc` exit back to Gallery without auto-adding uncataloged folders (such as `Downloads` or `Desktop`) into `catalog.db`. Updated the Windows installer with non-intrusive opt-in **"Open with"** and **Default Apps** registration for standard and RAW image formats.
- **Multi-Select `OR` Default & Clickable `+` / `/` Boolean Toggle:** Defaulted both multi-select People and multi-select Descriptive Tags in the Navigation Pane to **OR** (`/`), and turned the `+` / `/` separator in the search scope bar into a clickable toggle button with clear tooltips to switch between **ANY (OR)** and **ALL (AND)** live.
- **Complete View Preference Persistence:** Fixed **Group By** Ascending/Descending and **Sort By** Ascending/Descending resetting on restart, raised the saved zoom limit from `320 px` to `420 px`, and persisted visible card details and **Show Index** across sessions.

### Improvements & Fixes

- **WLPG-Clean Metadata Write-Back Policy & Lossless PNG/WebP XMP:** Aligned file metadata write-back with classic Windows Live Photo Gallery so ratings, captions, tags, confirmed people, and geotags embed losslessly in-file for **JPEG**, **PNG (`iTXt`)**, and **WebP (`XMP `)** with full round-trip reading (never creating `.xmp` sidecars on corrupt or misnamed files). BMP, GIF, HEIC/HEIF, AVIF, JXL, TIFF, and video files stay strictly catalog-only with zero `.xmp` sidecar clutter. Camera RAW `.xmp` sidecars are strictly opt-in via a new **Options -> General** checkbox (`Write XMP sidecars for Camera RAW files`, default off) with an empty-sidecar guard, and spurious `metadata_dirty` triggers on file moves/renames, catalog-only flags/favourites, and unconfirmed/dismissed face suggestions have been eliminated.
- **Zero-Stall Navigation & View Switching:** Added section-scoped navigation dirty tracking so pure view switches skip synchronous full Navigation Pane rebuilds when nothing mutated; optimized tag tree queries (~3x faster on 360k+ catalogs) and restricted-person caching; eliminated double gallery queries on `People`, `Albums`, and `Places` clicks; moved `numpy.random` out of first-viewer-open icon generation and DB stats / worker-monitor polling off the GUI thread; deferred synchronous People tree refreshes during active background face scans; and eliminated drag-selection jitter in the Navigation Pane.
- **Smooth People View Loading & Instant Repeat Visits:** Removed the `"No people found"` flash while loading **People Directory**, eliminated vertical squash-and-stretch during batched card insertion, kept the Left Navigation Pane highlighted and scrolled on `People` when clearing folder filters, cached the loaded directory with dirty-flag invalidation for instant repeat visits, and made cluster dismissal and person merging update cards in-place.
- **Crisp Face Crops & Smooth Batch People Tagging:** Fixed close-up faces in Individual Person View **Face Crops** mode rendering shifted down-and-right by computing pixel-space centered square crops, and upgraded **Face Crops** to decode crisp crops directly from local online files at the active card size (`192–420 px`). Moved **Batch People Tag** suggestion reloads off the GUI thread with avatar-pill caching and 3.5 s click-inactivity coalescing during active tagging, backfilled missing `face_thumbnails` crops asynchronously instead of leaving grey `"Face"` tiles, and widened bold pill measurements so long names with high counts never clip.
- **Person Header Face Suggestion Crop Fallback:** Filtered out missing-media and boxless face rows from unconfirmed suggestions, added an async background crop worker to replace grey `?` placeholders on demand, and prevented **Confirm all** from confirming tiles whose source photo is unavailable.
- **Nested Subfolder Recovery, Stage-1 Filename Dates & Live EXIF Enrichment:** Fixed interrupted offline imports leaving nested folders permanently empty by stamping `folders.mtime` only after scanning finishes and expanding startup/overflow reconciliation to scan all monitored folders for untracked child subdirectories. Populated `date_taken` from camera filename timestamps during Stage-1 ingestion with instant startup backfill, ordered deep EXIF enrichment newest-first with throttled live UI refreshes and priority on-demand sync when opening un-enriched folders, and guarded viewer, XMP write-back, face/OCR workers, and Docs/Screenshots heuristics against un-enriched Stage-1 photo stubs (`width IS NULL`).
- **Gallery Cut (`Ctrl+X`), Copy (`Ctrl+C`), and Paste (`Ctrl+V`):** Fixed `Ctrl+X` cut state being wiped by asynchronous Windows `WM_CLIPBOARDUPDATE` events, standardized Windows Explorer `Preferred DropEffect` MIME payloads, added **Cut (`Ctrl+X`)** and **Paste (`Ctrl+V`)** to photo/blank-space context menus, added `Esc` to cancel pending cut dimming, added collision-safe ` - Copy` naming with `.xmp` sidecar preservation, and guarded shortcuts so they never fire in virtual scopes or text editors.
- **Clean People View Entry & Hierarchical `Esc` Navigation:** Cleared stale folder, album, date, place, tag, and search filters when entering the People Directory so selecting a person shows their full photo set, and replaced history-back `Esc` loops with strict upward hierarchical navigation (`Single Viewer -> Batch People -> Person Grid -> People Directory -> Gallery`).
- **Preserve Viewer Position, Grid Scroll & Sort Direction:** Skipped unnecessary full model resets on in-place saves, refreshed edited thumbnails in-place, restored vertical scroll position on full refreshes (e.g., Save as Copy or sort-by-modified), kept viewer and filmstrip anchored on the edited original or new copy, and decoupled **Sort by** Ascending/Descending from **Group by** order.
- **Right Pane Uncommitted Tag Draft Clearing:** Cleared uncommitted draft text (and dismissed the completer popup) in **Add descriptive tag** when selecting a different photo while preserving active typing during same-selection refreshes.
- **Early Shutdown Import Safety:** Added cancellation checkpoints inside tag/people assignment, EXIF enrichment, and new-subfolder tree sync plus longer pool teardown waits so closing the app mid-import never races database shutdown.

<details>
<summary>Full Technical Changelog</summary>

- **Guided Upright & RAW Zoom (`src/imaging/guided_upright.py`, `src/ui/guided_upright_controller.py`, `src/ui/crop_tool.py`, `src/imaging/raw_zoom_helper.py`, `src/ui/media_viewer.py`):**
  - Implemented `solve_guided_upright()` damped Gauss-Newton projective homography fitting across 2–4 user-drawn vertical/horizontal lines with right-click undo and cyan/amber overlays; added automatic background full `rawpy` demosaicing in `raw_zoom_helper.py` when zooming `>= 100%` on previews `< 60%` of full sensor resolution.
- **View Preferences, External Open & Navigation Helpers (`src/ui/app_state_helper.py`, `src/ui/external_open_helper.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/main_window.py`, `installer.iss`):**
  - Extracted view-state persistence (`group_reverse`, `sort_reverse`, `zoom_val` up to `420`, card details, `Show Index`); added standalone external `"Open with"` sibling-navigation mode with Info-pane **Add folder to library...**; added section-scoped `_nav_dirty_sections`, filter clearing on People entry, and `handle_hierarchical_escape()`; updated `installer.iss` to v0.28.0 with opt-in Windows **"Open with"** / **Default Apps** registration.
- **WLPG-Clean Metadata Write-Back & Lossless PNG/WebP XMP (`src/utils/xmp_parser.py`, `src/workers/xmp_sync_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/dialogs.py`):**
  - Added PNG `iTXt` (`XML:com.adobe.xmp`) and WebP `XMP ` RIFF chunk extraction and lossless in-file embedding with full round-trip reading; kept BMP/GIF/HEIC/HEIF/AVIF/JXL/TIFF/videos strictly catalog-only; gated Camera RAW `.xmp` sidecars behind `metadata/write_raw_sidecars` with `has_writable_user_metadata()` empty-sidecar guard; eliminated spurious `metadata_dirty = 1` triggers on moves/renames, catalog-only flags/favourites, and unconfirmed/dismissed faces.
- **Navigation, People & Batch People Performance (`src/db/repository.py`, `src/ui/left_nav_dock.py`, `src/ui/people_directory_view.py`, `src/ui/batch_people_view.py`, `src/ui/person_header_bar.py`, `src/ui/right_tag_dock.py`, `src/ui/search_scope_bar.py`, `src/ui/ribbon_toolbar.py`):**
  - Optimized `get_tag_tree()`, added `_get_restricted_person_ids()` invalidation, suppressed `_NavTreeWidget.mouseMoveEvent()` drag-selection jitter, blocked signals in `_on_smart_album_counts_ready()`, removed `numpy.random` from `make_default_variation_base_image()`, moved `AppSettingsDialog._refresh_db_stats()` to `QRunnable`, and added WAL-safe TTL/async caching to `_update_worker_monitor()`.
  - Removed `"No people found"` loading flash, fixed-height batched card insertion, preserved Left Nav `People` highlight/scroll on folder clear, added dirty-flag repeat-visit caching and in-place cluster dismissal/merge in `PeopleDirectoryView`; moved `BatchPeopleView` reloads off-thread with generation tokens, avatar-pill caching, 3.5 s idle coalescing, missing-crop backfill, and bold `QFontMetrics` pill sizing; added `_FaceSuggestionCropWorker` in `person_header_bar.py`; cleared uncommitted tag draft text + completer popup on selection change in `right_tag_dock.py`; made `+` / `/` clickable in `search_scope_bar.py`.
- **Face Crops, Clipboard, Scanner & Watcher Safety (`src/workers/thumb_scheduler.py`, `src/ui/grid_view.py`, `src/ui/folder_clipboard_ops.py`, `src/workers/folder_watcher.py`, `src/workers/scanner_thumb_worker.py`, `src/workers/face_worker.py`, `src/workers/ocr_worker.py`, `src/core/screenshot_detector.py`):**
  - Added `compute_centered_face_crop_rect()` and `decode_crisp_face_crop_qimage()` in `BatchFaceCropWorker`; fixed `WM_CLIPBOARDUPDATE` cut-state race, `Preferred DropEffect` MIME payloads, `resolve_paste_target_folder()`, and `.xmp` copy preservation in `folder_clipboard_ops.py`; added `_timestamp_from_filename()`, newest-first Step-4 EXIF enrichment, `prioritize_unenriched_folder()`, Stage-1 `width IS NULL` guards, and shutdown cancellation checkpoints across `FolderWatcherDaemon` / `ScannerThumbWorker`.

</details>

---

## Essentials Photo Gallery v0.27.0

**Essentials Photo Gallery 0.27.0** is a major stability and polish release bringing a large number of fixes across responsiveness, Windows file locking, folder watching, video playback, face tagging, and UI performance. Highlights include eliminating 60+ s freezes on large multi-selections, fixing 11-13 s theme-switching stalls, resolving un-purged blank tiles after external Explorer bulk deletions/moves with overflow-resilient root-only watching, clearing `QMediaPlayer` file locks, and hardening face-import mismatch guards and person merging, alongside an upgraded two-tier **cities500 + Landmarks/Parks** offline gazetteer, **Komoot Photon** online geotag search, **multi-select albums**, **People & Review Suggestions** sorting, leaner **float16** face storage, and streamlined **Options** & **Setup Wizard** add-ons.

### What's New

- **Two-Tier Offline Gazetteer (`cities500` + Curated Landmarks & Parks):**
  - Expanded the bundled offline settlement index from ~12,800 entries to **275,630 populated places** (cities, towns, villages, and suburbs) and **48,985 curated parks, nature reserves, beaches, castles, museums, and airports** with calibrated containment radii.
  - Resolved photos inside major parks and landmarks (such as Richmond Park) as `<Landmark>, <City>, <State>, <Country>` while keeping the Navigation Pane **Places** tree clean (`Country -> State -> City`), and fixed latitude cosine scaling for accurate high-latitude reverse geocoding.
- **Hybrid Photon + Nominatim Geotag Search & Geotag Box Overhaul:**
  - Replaced silent `Searching...` hangs in the Info Pane Geotag box with clear outcomes (`No matches found`, `Offline - cities only`, `Lookup failed`) and generation-guarded background requests.
  - Added instant autocomplete suggestions from places already tagged in your library, followed by debounced **Komoot Photon** autocomplete (typo-tolerant type-ahead with proximity bias from the photo GPS or library home location) and **OpenStreetMap Nominatim** fallback cached locally in SQLite.
  - Added actionable bottom dropdown options (`Pick "<query>" on Map...` and `Use "<query>" as custom place name`) so street names or custom local labels never dead-end.
- **On-Demand `Refine Location (Online)` & `Refresh Place Names (Offline)`:**
  - Added **Refine Location (Online)** to the photo right-click **Scan** menu, **Home -> Map** dropdown, and **Adjust Location on Map...** (`Refine (Online)` button) with a ~100 m SQLite grid cache and single-step `Ctrl+Z` undo.
  - Added **Refresh Place Names (Offline)** in **File -> Options -> Database** so previously indexed geotagged photos can be re-matched cleanly against the upgraded offline gazetteer without internet access or modifying files on disk.
- **Multi-Select Albums & Multi-Album Delete:** Added `Ctrl`/`Shift` multi-selection across Static Albums and Smart Albums in the Navigation Pane (showing combined contents with an `Albums: N` scope label) plus multi-album delete via the context menu and `Delete` key.
- **Additive `Ctrl+Shift+Click` Range Selection:** Holding `Ctrl+Shift` while clicking a photo in the gallery now adds the range from the last anchor to the existing selection instead of clearing prior selections or toggling only one card.
- **Larger Gallery Thumbnail Zoom:** Raised the maximum gallery thumbnail zoom from 320 px to 420 px (~30% larger) on both the status bar zoom slider and view zoom controls.
- **People & Review Suggestions Sort Options:** Added persisted Sort dropdowns to both the People directory (**Most photos**, **Fewest photos**, **Name (A-Z)**, **Name (Z-A)**, **Most suggestions**) and **Review Face Suggestions** (**Most suggestions**, **Fewest suggestions**, **Name (A-Z)**, **Name (Z-A)**) so both avatar strips and grouped sections follow your chosen order.

### Improvements & Fixes

- **Options Dialog Organization & Clarity (`File -> Options`):**
  - Merged **Originals** and **Save** into a scrollable **Save & Originals** tab (routing both legacy `edit` and `originals` callers seamlessly), and unified **Face Recognition (InsightFace buffalo_l)** alongside LaMa, RapidOCR, and MobileCLIP2-S2 inside a scrollable **Add-ons** tab.
  - Changed **Optimize Databases**, **Rebuild Thumbnails**, **Backup Catalog...**, and **Clean Up Edit Originals** to run immediately on click (preserving queued fallbacks only when no catalog is open), generalized the **Rebuild Thumbnails** tooltip, and placed **Refresh Place Names (Offline)** into the Database 2x2 grid.
  - Hardened **Fresh Start** (`reset_all_databases()` + `run_fresh_start_extra_cleanup()`) so it cleanly deletes `semantic_vectors.db`, stray `thumbs.db` files, WAL/SHM sidecars, `settings.json`, `scan_breadcrumb.json`, and cached preferences while keeping your photo files and downloaded AI add-ons intact.
  - Upgraded **First-Run Setup Wizard** Step 3 to **3. Add-ons**, offering optional background downloads for **Face Recognition (~281 MB)**, **Semantic Search & Subjects (~162 MB)**, and **AI Object Eraser & Expand / LaMa (~208 MB)**.
- **Fast Theme Switching (Fixed 11-13 s Freeze):**
  - Removed the global `QApplication.setStyleSheet()` call during `apply_theme()` and moved popup menu chrome (`popup_chrome_qss`) to lazy on-show styling alongside tooltips inside `install_universal_tooltip_filter()`, eliminating full-application stylesheet repolishes when switching themes in Setup Wizard or Options.
- **Leaner Face Database Storage (`float16` & Crop Cleanup):**
  - Switched newly stored `media_people.embedding` vectors from `float32` (2,048 B) to L2-normalized `float16` (1,024 B) while reading both formats transparently, stepped down 96x96 face crop WebP quality from 85 to 74, and immediately cleared embeddings + `face_thumbnails` crops when marking a face **Don't show again** or **Not a face**.
  - Updated **Optimize Databases** (`compact_catalog()`) to migrate legacy 2,048-byte face embeddings down to 1,024-byte `float16` and purge leftover embeddings/crops on ignored or dismissed faces before `VACUUM`.
- **Adjust Location for Mixed Selections:** Multi-photo **Adjust Location on Map...** now includes an **Apply to N without geotag** button next to **Apply to N Photos** to preserve existing GPS tags.
- **Search Bar & Empty-State Clarity:** Narrowed the search input minimum width and shortened placeholder text so `Smart` never overlaps the clear (`x`) button on narrow windows; added **All** at the top of **Find -> Media type**; clicking **Try searching all photos and videos** cleanly clears Navigation Pane filters; empty global searches show `"Sorry, no items matched your search"` / `"Try removing filters to expand your search."`.
- **Safe Face Tag Reconciliation, Merging & Crash Fixes:**
  - Hardened boxless face snapping during face scans (`FaceDetectionWorker`) and `auto_link_unambiguous_boxless_faces()` so a boxless tag never snaps blindly onto an unrelated face when the person's centroid disagrees, when that face already matches another known person, or when that person is already tagged on the photo, and updated Picasa face import (`apply_picasa_import`) to skip duplicate person tags and overlapping (`IoU >= 0.45`) confirmed boxes.
  - Hardened `merge_people()` / `deduplicate_media_people()` (`classify_duplicate_face_rows()`) to keep real small face boxes (`rect_w, rect_h > 0.001`) over boxless tags, delete overlapping (`IoU >= 0.30`) duplicate tags and their orphaned `face_thumbnails` crops, and unassign distinct non-overlapping second boxes (`person_id = NULL, state = 0`) instead of destroying them.
  - Fixed an `UnboundLocalError` (`shift_held`) when clicking albums in the Navigation Pane and wired **Optimize Databases** (`compact_catalog()` / `compact_thumbnails()`) cleanly on `DualDatabaseEngine`.
- **Navigation & Gallery Polish:**
  - Persisted Navigation Pane folder expand/collapse states across restarts (`nav/expanded_folder_paths` and `nav/root_all_expanded`).
  - Refined `LeftNavigationDock` selection styling across all four themes (`wlpg_aero`, `modern`, `dark`, `dark_modern`) with transparent branch gutters, borderless calm selection pills, distinct primary vs. auto-included descendant subfolder tints, and quiet unfocused neutral highlights.
  - Clicking a different folder resets gallery scroll back to the top; switched the status bar delete icon to `recycle_bin` across all icon themes; kept the perforated filmstrip border across every video hover preview frame.
- **Video File Lock & Playback Stability Fixes:** Cleared `QMediaPlayer` media handles on video stop, view switches, photo changes, deletes, renames, and moves (and cancelled hover preview workers) so played or hovered videos can be deleted, renamed, or moved in-app or in Windows Explorer without sharing violations; fixed unbounded video widget window expansion, RHI packaging (`PySide6.QtQuickWidgets`), Win32 frameless window styling on handle changes, and added `video_playback.log` diagnostics.
- **Root-Only Windows Folder Watcher & External Bulk-Delete Recovery:** Replaced per-subfolder Windows directory watches with a single root-ancestor `ReadDirectoryChangesW` watcher (`FILE_SHARE_DELETE`) so moving, renaming, or deleting subfolders in Windows Explorer is never blocked; handled kernel buffer overflows (`ERROR_NOTIFY_ENUM_DIR` / zero-byte overflow notifications) via targeted subtree mtime reconciliation (`_SubtreeOverflowReconcileWorker`), moved `StartupReconciliationWorker` onto a dedicated `_reconcile_pool` so live and on-demand folder delta syncs are never starved by large offline imports, prevented parent `DeltaSyncWorker` passes from overwriting unscanned child folder mtimes, fixed inline `DeltaSyncWorker` connection closure and count accumulation inside `StartupReconciliationWorker`, hardened `FolderWatcherDaemon.stop()` teardown waits, and made `ThumbnailDecodeWorker` emit `file_missing` (triggering folder delta sync when the parent folder is online) instead of leaving un-purged blank placeholders; also fixed inline folder rename logging and OpenCV video handle cleanup on errors.
- **Responsiveness & Delete/UI Stall Fixes:** Moved `.picasa.ini` scanning/import off the GUI thread, moved Smart Search floor vector scoring to a background worker, coalesced `GridView.set_selected_media_ids()` into contiguous `QItemSelection` ranges (fixing a 60+ s freeze when restoring large multi-selections), eliminated redundant `os.path.isdir()` stats on covered subfolders inside `compute_minimal_watch_roots()` and `update_watched_paths()`, cached dirty-metadata progress counts, limited expanded-tree selection updates to visible rows, deferred heavy 8-tree Navigation Pane rebuilds during Single Media Viewer deletes/watches, coalesced rapid Grid View delete refreshes, batched SQLite delete commits, and skipped full-table stack scans when deleting unstacked photos.

<details>
<summary>Full Technical Changelog</summary>

- **Two-Tier Offline Gazetteer & Maintenance (`src/core/geotag_resolver.py`, `src/db/geotag_ops.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/right_tag_dock.py`, `src/ui/geotag_dialog.py`):**
  - Generated GeoNames-backed `places.tsv.gz` (`275,630` entries) and `landmarks.tsv.gz` (`48,985` entries), added `cos(lat)` scaling to `_NumPyCoordTree`, added `reverse_geocode_cache` (~100 m `grid_lat, grid_lon` table), `search_places_online_status()` (Photon + Nominatim + `saved_places` caching), `reverse_geocode_online()`, `refresh_offline_place_names()`, and `run_refresh_offline_places()`.
- **Gallery, Search & Selection (`src/ui/grid_view.py`, `src/ui/search_scope_bar.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/navigation_dock.py`, `src/ui/icon_provider.py`, `src/db/repository.py`):**
  - Updated `MAX_THUMB_SIZE` / slider maximum to `420`, added `Qt.ControlModifier | Qt.ShiftModifier` additive range selection (`_anchor_row`), coalesced `GridView.set_selected_media_ids()` into `QItemSelectionRange` runs, implemented `build_album_filter_sql()` multi-album union queries, updated `SearchScopeBar` sizing, added `All` to **Find -> Media type**, and cached `count_dirty_media()` for 5 s.
- **File Locking, Watcher & Video Stability (`src/workers/win32_dir_watcher.py`, `src/workers/folder_watcher.py`, `src/workers/scanner_thumb_worker.py`, `src/workers/picasa_worker.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`, `EssentialsPhotoGallery.spec`):**
  - Added `Win32SubtreeWatcher` using `ReadDirectoryChangesW` with `FILE_SHARE_DELETE` and `ERROR_NOTIFY_ENUM_DIR` / 0-byte overflow recovery via `_SubtreeOverflowReconcileWorker` + `FolderWatcherDaemon.request_folder_sync()`, pruned covered child paths in `compute_minimal_watch_roots()` before checking `os.path.isdir()` (and skipped redundant `isdir` checks in `FolderWatcherDaemon.update_watched_paths()`), isolated `StartupReconciliationWorker` onto `FolderWatcherDaemon._reconcile_pool` with clean shutdown `waitForDone()`, stopped parent `DeltaSyncWorker` from overwriting existing child folder mtimes, fixed `StartupReconciliationWorker` inline `DeltaSyncWorker(..., close_connections=False)` connection reuse and count accumulation, added `ThumbnailDecodeWorkerSignals.file_missing` (`_on_thumbnail_file_missing`), ensured `QMediaPlayer.setSource(QUrl())` teardown before delete/rename/switch, introduced `BoundedVideoWidget`, bundled `PySide6.QtQuickWidgets`, added `video_playback.log`, moved `.picasa.ini` auto-import into `PicasaAutoPromptController`, coalesced Grid View delete refreshes, and skipped `reconcile_stack_after_delete` for unstacked rows.
- **Face Import Mismatch Guards & Crash Fixes (`src/workers/face_worker.py`, `src/core/face_matcher.py`, `src/core/picasa_importer.py`, `src/db/connection.py`, `src/ui/left_nav_dock.py`):**
  - Added `centroid_similarity()`, blocked blind 1-to-1 boxless face snapping when `had_centroid`, already-boxed `person_id`, or rival centroid (`>= 0.48`) conflicts exist, deduplicated overlapping/duplicate Picasa face imports, added `classify_duplicate_face_rows()` in `deduplicate_media_people()` (keeping small boxes over boxless tags, deleting `IoU >= 0.30` repeats + orphaned `face_thumbnails`, and unassigning distinct second boxes), fixed `shift_held` ordering in `LeftNavDock._on_item_clicked()`, and added `DualDatabaseEngine.compact_catalog()` / `compact_thumbnails()`.
- **Float16 Face Storage & Unified Options UI (`src/core/face_matcher.py`, `src/core/face_engine.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`):**
  - Added `serialize_face_embedding()` (`1024 B` float16) and float16/float32 decoding in `deserialize_embedding()`, stepped down face crop WebP encoding quality to `74`, cleared embeddings/crops in `ignore_face()` / `mark_not_a_face()` / `dismiss_face_region()`, implemented `compact_face_storage()`, merged `Save & Originals` + scrollable unified `Add-ons` (`build_face_addon_card`), and moved Database/Originals maintenance actions to immediate execution (`run_optimize_databases`, `run_prune_edit_originals`, `run_backup_catalog_now`, `run_rebuild_thumbnails_now`).
- **Thorough Fresh Start, Wizard Add-ons & Theme Speed (`src/db/connection.py`, `src/ui/theme_tokens.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/main_window.py`, `main.py`):**
  - Extended `reset_all_databases()` + `run_fresh_start_extra_cleanup()` to clear `semantic_vectors.db`, stray `thumbs.db`, `QSettings`, JSON state files, and secondary caches; added `build_wizard_addons_page()` for Setup Wizard Step 3; removed global `app.setStyleSheet()` in favor of lazy `QMenu` styling inside `_ToolTipFilter` and cached `MainWindow._last_main_qss`.
- **Navigation Tree Expansion Persistence & Theme Polish (`src/ui/theme_tokens.py`, `src/ui/left_nav_dock.py`):**
  - Added `nav_sel_*` tokens and `left_nav_qss()` with transparent `::branch` gutters, borderless selection fills, and unfocused `:selected:!active` neutral fallback; installed `_LeftNavItemDelegate` for primary vs. `_DESCENDANT_SELECTED_ROLE` hierarchy; persisted folder expand/collapse states across launches in `QSettings`.

</details>

---

## Essentials Photo Gallery v0.26.0

**Essentials Photo Gallery 0.26.0** delivers a major **Cold-Start Speedup** by keeping heavy viewers and AI engines off the startup path, splits **Documents vs. Screenshots** with smart local detection, sticky clutter hiding, and one-click reclassification, introduces **Side-by-Side Split-Curtain Compare (`Y`)** across Fine Tune, Depth & Light, and Crop, and unifies all optional AI add-on downloads onto a non-blocking, cancellable background downloader.

### What's New

- **Much Faster Cold Startup & Lazy Secondary Views:** Deferred heavy secondary views (`SingleMediaViewer`, `BatchPeopleView`, `PeopleDirectoryView`, `AlbumsView`, `DuplicateFinderView`, `CompareMediaView`) via a lazy view factory, moved subject concept vector encoding off the GUI thread into a batched background worker, eliminated a duplicate startup full-app stylesheet repolish and 85,000+ startup event filter calls, and lazy-forwarded `FaceEngine` / next-gen codecs until needed.
- **Documents vs. Screenshots Split, Sticky Clutter Hiding & One-Click Override:**
  - **Split Classification (`Documents & Receipts` vs. `Screenshots`):** Filter specifically by **All Docs & Screenshots**, **Documents & Receipts**, or **Screenshots** across the Search Quick Filter menu, **Find -> Media type**, **Smart Search** (`screenshots` vs. `documents` / `docs` / `receipts`), and **Smart Albums** (`Any Document or Screenshot`, `Documents & Receipts`, `Screenshots`), backed by separated MobileCLIP2-S2 matching (`documents`+`receipts` vs. `screenshots`).
  - **Orthogonal Sticky `Hide Docs & Screenshots`:** Toggle **Hide Docs & Screenshots** inside the Search Filter menu (persisted across launches and combined cleanly with **Images Only**, **Favourites**, **Flagged**, **Folders**, and **Tags**, showing `All (no docs)` or `Images · no docs` on the filter pill). Automatically suspends when you intentionally browse a Docs/Screenshots filter, Smart Album, Document Subject, or `"Screenshots"` / `"Receipts"` folder.
  - **Fast Local Document & Screenshot Scoring:** Computes `doc_screen_score` from cached thumbnails inside `media_signatures` using neighbor flatness, 9-bit palette concentration, paper brightness, and orthogonal edge bias so EXIF-stripped WhatsApp screenshots and receipts are caught accurately without requiring an AI add-on.
  - **6 New Document Sub-Categories in AI Subjects:** Added **Receipts & Bills**, **Notes & Whiteboards**, **IDs & Cards**, **Recipes & Menus**, **Books & Pages**, and **Tickets & Passes** under the **Documents** category (unpinned by default in **Customize Subjects...** and **Subjects -> Group by category**).
  - **One-Click Right-Click Override (`doc_override`):** Right-click any photo in a Docs/Screenshots view (or classified as a doc/screenshot) for one-click **Not a Document / Screenshot** plus a **Document / Screenshot** submenu (**Not a Document / Screenshot**, **Mark as Document**, **Mark as Screenshot**, **Reset to Automatic**); tucked cleanly inside **Scan** on normal photos.
- **Side-by-Side Split-Curtain Compare (`Y`) in Single Image Editor:**
  - Press **`Y`** (including while dragging sliders in **Fine Tune** / **Depth & Light**) or click **Split View (Y)** in the redesigned segmented footer (**Compare (B) | Split View (Y)** + subtle **Reset**) or on the **Crop** floating toolbar to compare **Original** vs. **Edited** interactively across a shared high-contrast curtain engine reused with Light Table Compare View.
  - The divider line, drag range, and `Original` / `Edited` corner badges automatically constrain to the visible image bounds whether zoomed out or zoomed in, double-click resets to 50%, and crop handles, zoom, pan, face boxes, and virtual light gizmos stay interactive.
- **Unified Non-Blocking Add-in Downloads & 99% Stall Fix:**
  - Added inline streaming SHA-256 verification inside the shared downloader so large model files (including **MobileCLIP2-S2**) finish cleanly without pausing at 99% on slower laptops.
  - Unified **MobileCLIP2-S2**, **AI Object Eraser (LaMa)**, **RapidOCR**, and **InsightFace (`buffalo_l`)** downloads onto a shared non-blocking background downloader owned by the main window, complete with live `%` and stage labels, HTTP Range resume retries, working **Cancel Download** controls, and real failure details (surviving closing Options).

<details>
<summary>Full Technical Changelog</summary>

- **Cold-Start Optimizations (`main.py`, `src/ui/secondary_view_factory.py`, `src/imaging/recipe_constants.py`, `src/imaging/__init__.py`, `src/core/__init__.py`, `src/core/semantic_engine.py`, `src/ui/main_window.py`):**
  - Extracted lazy secondary view instantiation/wiring into `src/ui/secondary_view_factory.py` and light constants into `recipe_constants.py`, deferred `cv2` / `FaceEngine` / `register_nextgen_codecs` from cold import, pre-applied `popup_chrome_qss(tok)` in `create_app()` with QSS deduplication in `apply_theme()`, deferred `_FramelessResizeFilter` installation until end of `__init__`, and replaced GUI-thread `ensure_subject_vectors()` with background batched `encode_texts_batch()` inside `_SubjectsCountWorker`.
- **Documents & Screenshots Layer 2 + Split UX (`src/db/connection.py`, `src/core/screenshot_detector.py`, `src/core/subject_catalog.py`, `src/core/query_parser.py`, `src/db/repository.py`, `src/ui/search_scope_bar.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/smart_album_dialog.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`):**
  - Added `media_signatures.doc_screen_score` + `compute_doc_screen_score()` + `SignatureBackfillWorker` wiring, `media.doc_override` column & `idx_media_doc_override`, separated `get_semantic_doc_screenshot_split()` sets (`documents`+`receipts` vs. `screenshots`), `mode`-aware `screenshot_doc_sql_clause()`, orthogonal `FilterQuerySpec.hide_docs_screenshots` with `should_bypass_hide_docs()`, 6 unpinned `Documents` subject presets, split `query_parser.py` patterns, upgraded `screenshot_doc` Smart Album choices, and context-sensitive `populate_doc_override_context_menu()`.
- **Shared Split-Curtain Compare (`src/ui/split_curtain.py`, `src/ui/compare_view.py`, `src/ui/media_viewer.py`, `src/ui/right_tag_dock.py`):**
  - Extracted `SplitCurtainState`, `paint_split_curtain_chrome()`, and `SplitCurtainGraphicsOverlay` (with `visible_image_rect()` screen bounds clamping and scene eviction protection) shared by `_CompareWipeCanvas` and `SingleMediaViewer`; added segmented `FineTuneCompareBar` (`Compare (B)` | `Split View (Y)`) + ghost `FineTuneResetLinkBtn` and global `Qt.Key_Y` handling.
- **Unified Add-in Download Pipeline (`src/utils/downloader.py`, `src/workers/addon_download_worker.py`, `src/core/face_engine.py`, `src/core/ocr_engine.py`, `src/imaging/creative_effects.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/people_directory_view.py`):**
  - Added streaming inline SHA-256 digest computation, `status_cb`, `error_out`, atomic extraction in `FaceEngine.download_models()` over `download_file_resumable()`, and unified `AddonDownloadThread` lifecycle across Options, Quick Prompts, People Directory, and Viewer toolbars.

</details>

---

## Essentials Photo Gallery v0.25.0

**Essentials Photo Gallery 0.25.0** overhauls search with the new **Smart Search** engine, upgrades the optional Semantic Search engine to **MobileCLIP2-S2**, adds optional AI-boosted **Docs & Screenshots** detection, brings folder drag-and-drop and context-menu **Paste** to the Navigation Pane, adds 5-second video playback skip shortcuts (`Ctrl+Left` / `Ctrl+Right`), and unifies tooltips across all themes.

### Smart Search

Search brings a major revamp that understands what you mean so you can type everyday queries instead of building filters by hand:

- **Understands Your Query Automatically:** Keep **Smart** toggled on right next to the Search box (enabled by default) and Essentials Photo Gallery intelligently searches across **People** (including unambiguous first names), **Places**, **Dates and relative ranges** (years, months, seasons, days of the week, `last weekend`, `this weekend`), **Ratings** (`5 stars`, `4+ stars`, `unrated`), **Flags and Favourites** (`picked`, `flagged`, `rejected`, `favourites`), and **Media Types / Orientation** (`videos`, `RAW`, `screenshots`, `documents`, `portrait`, `landscape`, `panoramas`), while still matching **captions, filenames, descriptive tags, and OCR text** so nothing is missed.
  - For example, type **`evening photos rated 5 stars`**, **`May in Dover 5 stars`**, **`Sarah last weekend videos`**, or **`portrait photos from summer 2024`** to get right to the exact shots you want.
- **Interactive Query Strip and Disambiguation:** Recognized filters appear cleanly below the search box as clickable pills inside the compact 2-row Search bar. When a word has more than one possible meaning (such as `May` the person vs. the month of May, or a phrase matching a Descriptive Tag), click its dropdown arrow to pick **Person**, **Date**, **Tag only**, or **Literal text only** in one click, or uncheck **Smart** anytime for plain literal text search.
- **Even Better with Optional Semantic Search:** Turn on the 100% local Semantic Search add-on and **Smart** goes even further, letting you search visually for almost anything across your library, even on completely untagged photos (for example **`butterflies`**, **`sunset at the beach`**, **`children playing`**, **`castle in Dover`**, or **`birthday cake`**).
  - Fine-tune recall live with zero lag using the inline strictness slider (**Broader** to **Stricter**), see scoped hit counts (**`AI: 142`** or **`AI: 2,000+`**), and automatically sort ungrouped results by **Relevance (AI)** (while preserving your active **Group by** when grouped).

### Semantic Search Engine (`MobileCLIP2-S2`)

- **Upgraded from MobileCLIP-S1 to MobileCLIP2-S2:** The underlying local ONNX semantic search engine has been upgraded to **MobileCLIP2-S2** (FP16 vision + INT8 text ONNX), delivering stronger visual understanding and finer scene, object, and subject recognition while staying fast and 100% offline on CPU.
- **Calibrated Scoring and Ranked Fusion:** Added model-calibrated cosine bounds with automatic `"a photo of ..."` prompt templating and boosted text + AI Reciprocal Rank Fusion so exact captions, filenames, and tags always rank near the top alongside visual AI hits.
- **Seamless Upgrade for Existing Users:** Existing **MobileCLIP-S1** catalogs keep working immediately until you click **Upgrade to MobileCLIP2-S2** in **Options -> Add-ons**, which downloads S2 and cleanly re-indexes `semantic_vectors.db` with `model_id` isolation.
- Learn more about Apple's MobileCLIP and MobileCLIP2 research models on GitHub: [apple/ml-mobileclip](https://github.com/apple/ml-mobileclip).

### More New Features

- **Docs & Screenshots Layer 3 (Optional MobileCLIP2-S2 Boost):** When Semantic Search is installed, filtering by **Docs & Screenshots** (or **Hide Docs & Screenshots**) unions high-confidence `documents`, `screenshots`, and `receipts` AI matches with existing zero-AI metadata heuristics so even camera photos of paper receipts and printed documents with full EXIF are caught accurately.
- **Navigation Pane Folder Drag-and-Drop & Context Paste:** Drag folders directly onto other folders in the Navigation Pane (showing **`Move to <folder>`**, or **`Copy to <folder>`** with `Ctrl`), or right-click drag either folders or photos onto a folder to choose **Move here**, **Copy here**, or **Cancel**. Right-clicking a folder also now includes **Paste** (`Ctrl+V`) when a folder or photo has been cut or copied.
- **Video Playback 5-Second Skip (`Ctrl+Left` / `Ctrl+Right`):** Press **Ctrl+Left** or **Ctrl+Right** during video playback in the Single Media Viewer to skip backward or forward 5 seconds (also listed in the **F1** Keyboard Shortcuts dialog).

### Improvements & Fixes

- **Smooth Typing and 2-Row Search Bar Polish:** Moved Stage 1 SQL/FTS execution onto a single-thread background worker with generation cancellation so typing and backspacing never stutter, stopped cursor/text sync from eating trailing spaces while typing, enlarged the search box, and consolidated filters and query pills into a compact 2-row Search bar.
- **Unified Global Tooltips and Menus:** Installed a universal tooltip filter (`QEvent.Show` + `QEvent.Polish` + `adjustSize()`) and stripped remaining per-widget `QToolTip` / `QMenu` stylesheet overrides across the ribbon, person bar, and Find Duplicates, fixing intermittent black-on-black light-theme tooltips and bottom-clipped tooltip labels.
- **Navigation Pane Right-Click Drag Fix:** Fixed a crash when right-click dragging photos onto a folder.
- **Quick Preview 100% Zoom Cap & Shortcut Hint:** Quick Preview no longer upscales small images past 100% actual size by default, and its bottom shortcut bar now shows **`Shift + Key: Auto-advance`** alongside `Z: Pick`.
- **Find Duplicates Folder Label Polish:** Increased folder label and section header heights in Find Duplicates so descenders are no longer clipped at the bottom.

<details>
<summary>Full Technical Changelog</summary>

- **Smart Hybrid Natural-Language Search (`src/core/query_parser.py`, `src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/db/repository.py`, `src/ui/main_window.py`):**
  - Added pure-Python `CatalogEntityIndex`, `ParsedSearchQuery`, and `parse_hybrid_query()` supporting People (including unambiguous first names), Places, Dates / Seasons / Weekend / Day-of-Week, Ratings, Flags/Favourites, Media Types / Orientation, and on-demand Descriptive Tag alternatives (`visual_tag_matches` without auto-peeling tags); added 2-row `SearchScopeBar` + `QueryInterpretationBar` + async `HybridSearchController` (`_Stage1QueryRunnable`, cached floor vector scrubbing, `format_match_count()` `AI: N` / `AI: 2,000+`, ungrouped auto Relevance sorting with prior-sort restoration).
- **MobileCLIP2-S2 Semantic Engine & Docs/Screenshots Layer 3 (`src/core/semantic_engine.py`, `src/workers/semantic_worker.py`, `src/core/screenshot_detector.py`, `src/ui/dialogs.py`):**
  - Added `SEMANTIC_MODEL_SPECS` for `mobileclip2_s2` (256x256 input, `[0, 1]` normalization, zero-padded BPE, `model_id` metadata isolation and clean upgrade reset), calibrated `get_model_threshold_bounds()`, `format_clip_visual_prompt()`, boosted `fuse_semantic_and_fts_scores()`, one-click S1 -> S2 upgrade UX in Options -> Add-ons, and `get_semantic_doc_screenshot_ids()` unioned into `screenshot_doc_sql_clause()` via `FilterQuerySpec.screenshot_boost_ids`.
- **Global Theme Chrome & Navigation Pane Operations (`src/ui/theme_tokens.py`, `src/ui/person_header_bar.py`, `src/ui/ribbon_toolbar.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/left_nav_dock.py`, `src/db/folder_tree_ops.py`, `src/ui/folder_clipboard_ops.py`):**
  - Wired `install_universal_tooltip_filter(app)` in `MainWindow.apply_theme()`, removed redundant inline `QToolTip` / `QMenu` QSS overrides, and modularized folder drag-and-drop / clipboard operations (`folder_tree_ops.py`, `folder_clipboard_ops.py`).
- **Quick Preview & Video Seek (`src/ui/quick_preview_dialog.py`, `src/ui/media_viewer.py`, `src/ui/shortcuts_dialog.py`):**
  - Capped `QuickPreviewDialog._update_scaled_pixmap()` at 100% native size for small images, added `Shift + Key: Auto-advance` hint, added `SingleMediaViewer.seek_video_relative()` (`Ctrl+Left` / `Ctrl+Right` +/-5s), and documented it in `SHORTCUT_CATALOG`.

</details>

---

## Essentials Photo Gallery v0.24.0

**Essentials Photo Gallery 0.24.0** streamlines initial window loading and responsiveness, fixes **View → Theme ▾** switching (with a new **Icons** style picker), introduces **Auto-Clean Double-Tagged Outliers**, expands **AI Subjects** with 64 customizable concepts and custom topics, and adds zero-AI **Docs & Screenshots** detection.

### What's New

- **Faster Responsive Shell & Deferred Heavy Imports:** Eliminated duplicate startup stylesheet passes, deferred next-gen codec registration and tooltip filter installation until after the main window paints, lazy-loaded `QtWebEngine` / World Map and OpenCV video imports, and cached ribbon font metrics to trim main-window construction overhead.
- **View Ribbon `Theme ▾` & Icon Pack Switcher:** Moved **Photo stacks ▾** right next to **Badges** in **Show details** for faster access while browsing, added a paired Aero light/dark windows **Theme** icon, fixed **Light Modern** and **Dark Studio** theme switching, added an **Icons** section (*Classic Aero*, *Fluent*, *Minimalist*) inside **Theme ▾** with startup checkmark sync, and fixed missing Fluent icons for **Albums** and **Camera**.
- **Gallery Stacks Context Menus:** Added a **Stacks ▸** submenu (matching the ribbon's *Auto-stack bursts*, *Auto-stack RAW + JPEG*, *Expand all stacks*, *Collapse all stacks*, and *View stacks only*) to both photo right-click menus and blank-background right-click menus.
- **Navigation Pane Inline Tag Creation, F2 Rename & Drag-to-Organize:** Right-clicking **Descriptive tags** or any existing tag now offers **Add new tag** to create top-level tags or nested subtags inline; pressing **F2** (or choosing **Rename**) edits **Tags**, **My Albums**, and **Folders** directly inline; and dragging photos from the gallery onto an album or tag now shows **`Add to <album>`** / **`Apply <tag>`** floating badges and assigns them on drop.
- **Stack-Aware Photo Counts:** Bottom-left item and selection counts, group headers, Index Scrubber tooltips, and the Info pane summary now count every photo inside collapsed stacks rather than counting a multi-photo stack as `1`.
- **Double-Tagged Detection & Auto-Clean in Batch People Tag:** **Review Outliers** now surfaces **Double-tagged** faces alongside a category filter strip (**All**, **Wrong person ⇄**, **Low match**, **Double-tagged**, **No face**), pairs duplicate faces side-by-side on the same photo, marks same-photo overlaps with **`Dup (XX%)`**, offers one-click **✨ Auto-Clean Overlapping Duplicates** (resolving boxes with `IoU ≥ 0.70` automatically while keeping distant distinct faces manual), shows a purple sibling frame in Spacebar preview, and marks existing people with **`✓ Already in photo`** in single-photo face tagging.
- **Expanded & Customizable AI Subjects (64 Concepts + Custom Topics):** Expanded **MobileCLIP-S1** subjects from 12 to 64 categorized built-in concepts (keeping 12 defaults pinned) plus user-defined custom topics (right-click to delete), updated the **Subjects** icon to a sparkle motif, placed **Find → Subjects ▾** before **Find similar** (with a clear prompt when `MobileCLIP-S1` is not installed and 9 visible Quick Find faces at full width), and added Navigation Pane right-click **Group by category** hierarchy, **Customize Subjects...**, and **Hide from Subjects** options.
- **Zero-AI Docs & Screenshots Filter:** Detects screenshots, receipts, and text-heavy scanned documents purely from indexed catalog metadata (screen/scan filename tokens, missing camera EXIF/GPS/faces + screen display formats/dimensions, and indexed OCR length `≥ 100` chars—excluding stripped messaging JPEGs like WhatsApp camera photos) — available in **Quick Filter** (*Docs & Screenshots* / *Hide Docs & Screenshots*), **Find → Media type ▾**, and **Smart Albums**.

### Improvements & Fixes

- **Navigation Pane Right-Click Scroll & Spacing Fix:** Fixed an issue where right-clicking a tag could jump the pane to the top, and tightened horizontal padding around Home ribbon **People tag ▾** / **Descriptive tag ▾** and tree rows; dragging onto a tag now refreshes the Info pane tags immediately.
- **Burst Stack State Sync & UI Polish Fixes:** Reconciled stale automatic burst/RAW+JPEG stacks on startup when **Auto-stack bursts** is disabled (while preserving manual stacks), fixed missing checkmarks in checkable trees (`Customize Subjects`) across all four themes, and fixed `&` mnemonic rendering on **Find → Camera & EXIF** and **Quick Filter → Docs & Screenshots**.

<details>
<summary>Full Technical Changelog</summary>

- **Startup Latency Optimizations (`main.py`, `src/ui/main_window.py`, `src/ui/ribbon_toolbar.py`, `src/ui/right_tag_dock.py`, `src/ui/theme_tokens.py`, `src/ui/map_view.py`, `src/utils/media_metadata.py`):**
  - Added `defer_startup_hooks=True` in `create_app()` and post-show scheduling for `register_nextgen_codecs()` and `install_universal_tooltip_filter()`, added fast-path `eventFilter()` check in `_ToolTipFilter`, eliminated duplicate startup `apply_theme` stylesheet passes via `defer_stylesheet=True` on `RibbonToolbar` and `TagAndCaptionDock`, cached `_large_btn_fm` font metrics in `RibbonToolbar`, lazy-loaded `WorldMapView` / `PySide6.QtWebEngineWidgets` / `QtWebChannel`, and deferred `import cv2` into video metadata extraction paths only.
- **Theme & Icon Style Switcher (`src/ui/theme_tokens.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`):**
  - Added `"light_modern"` and `"dark_studio"` aliases to `_THEME_MAP` in `theme_tokens.py`; added crisp `"theme"` icon in `wlpg_icons.py` and `icon_provider.py`; extracted `build_view_theme_menu()` with exclusive **Theme** and **Icons** radio actions (`set_icon_theme:` dispatch); added `_photo_stacks_split_container` next to Badges in `grp_details`.
- **Double-Tagged Outlier Filter Strip & Auto-Clean (`src/ui/batch_people_view.py`, `src/ui/tag_someone_dialog.py`, `src/ui/media_viewer.py`):**
  - Added `_box_iou()`, overlap/sibling detection in `_query_double_tagged_outliers()`, `outlier_filter_bar` pill strip (`all`, `swap`, `low_match`, `double_tagged`, `non_face`), `btn_auto_clean_double` (`IoU >= 0.70`, ranking by `(has_embedding, confidence, area)`), `"✓ Keep this box (remove duplicate on photo)"` context menu action, purple sibling rectangle in `_FaceContextPreviewDialog`, and `already_tagged_ids` indicator in `TagSomeoneDialog`.
- **Expanded Subjects & Zero-AI Screenshot Detection (`src/core/subject_catalog.py`, `src/core/semantic_engine.py`, `src/ui/customize_subjects_dialog.py`, `src/ui/ribbon_menus_helper.py`, `src/core/screenshot_detector.py`, `src/db/repository.py`, `src/ui/search_scope_bar.py`, `src/ui/smart_album_dialog.py`, `src/ui/left_nav_dock.py`):**
  - Added `SubjectPreset` catalog (64 curated concepts + `subjects_prefs.json` pinned/custom persistence), `CustomizeSubjectsDialog`, Find `Subjects ▾`, Quick Filter `Subjects ▸`, and Nav right-click `Hide`/`Customize`; added `screenshot_doc_sql_clause()` + `is_screenshot_or_document()` wired into `FilterQuerySpec.media_type` and `compile_smart_album_where` (`screenshot_doc`).
- **Gallery, Stack Counts & Navigation Pane UX (`src/ui/grid_model.py`, `src/ui/grid_view.py`, `src/ui/left_nav_dock.py`):**
  - Stack-aware `_record_photo_count()`, `selected_photo_count()`, **Stacks ▸** context menus, `_LeftNavTree` right-click scroll fix, inline **Add new tag** / `F2` rename for tags & albums, `Add to <album>` / `Apply <tag>` drag-drop badges, and immediate Info pane tag refresh on drop.

</details>

---

## Essentials Photo Gallery v0.23.0

**Essentials Photo Gallery 0.23.0** introduces a host of UI changes including a new **Index Scrubber** to visually navigate groups, **Quick Filter / Sort / Group dropdowns** in the Search bar and **streamlined Home & View ribbons**. It also makes some updates to the EXIF ISO / Aperture / Focal Length grouping introduced in v0.20.0 including calculating **35mm-equivalent focal length**. 

### What's New

- **Index Scrubber:** Navigate large libraries quickly using the new slim Index bar beside the Gallery scrollbar. It replaces the old WLPG Table of Contents, adapts to every **Group by** mode (Years & Months, A–Z anchors, rating/optical labels, and colour swatches), and shows a live group & count callout as you hover or drag. Toggle it anytime via **Show Index** in the right-click menu or **View → Group by ▾**.
- **Search Bar Quick Filter, Sort & Group Dropdowns:** Added compact **Filter**, **Sort**, and **Group by** dropdowns directly to the Search bar (*Search by* bar) so common views are faster to reach and easier to discover. Quick Filter swaps cleanly between **All**, **Favourites**, **Flagged (Picked / Rejected)**, **Images Only**, **Videos Only**, and **RAW Only**, while **Sort** and **Group by** mirror the right-click menu and ribbon.
- **Streamlined Home & View Ribbons:**
  Several ribbon updates simplify the layout, reduce redundant buttons, and make common tools easier to find:
  - Merged **People tag** and **Batch people tag** on **Home** into a single **People tag ▾** split button (top click opens **Batch people tag**; menu offers **Single image face tagging** and **Open People view**).
  - Replaced the wide 2-row **Arrange list** box on **View** with compact **Group by ▾** and **Sort by ▾** dropdown buttons paired with **Reverse sort**.
  - Merged **Photo layout** into **Views** as a single **Gallery Layout ▾** split button (keeping its label fixed while cycling icons across Grid / Mosaic / Tiles / Masonry) and moved **Photo stacks ▾** onto **View → Views**.
  - Improved narrow-window responsiveness on **View**, **Home**, **Edit**, and **Find** so groups never overlap: **Zoom in / Zoom out** stack into compact rows and **Gallery / Albums / People / World Map / Compare** collapse cleanly into a **Views ▾** menu.
- **35mm-Equivalent Focal Length:** The app now calculates 35mm-equivalent focal lengths where possible, making focal length info and grouping much more meaningful across phones and compact cameras. Previously based on raw physical focal lengths, the app now resolves 35mm equivalents automatically (while protecting interchangeable-lens fisheyes), displays them in the Info pane (`5.8 mm (35 mm eq.)`), and quietly backfills existing libraries in the background.
- **Granular ISO, Aperture & Focal Length Grouping:** Expanded **ISO** (`Very Low ≤100` through `Very High >6400`) and **Aperture** (`Very Wide ≤f/1.8` through `Very Narrow >f/11`), with clean 5-bucket **Focal Length** grouping (`Super-wide <24mm`, `Wide 24–35mm`, `Standard 35–70mm`, `Telephoto 70–200mm`, `Super-telephoto >200mm`).

### Improvements & Fixes

- Upgraded Smart Album EXIF range sliders (`Focal Length (35mm eq.)`, `ISO`, `Aperture (f/)`) with open-ended edge stops (`≤10mm` / `600mm+`, `≤ISO 50` / `ISO 25600+`, `≤f/1.2` / `f/22+`) and fixed range carryover when switching to `<=`, `>=`, or `=`.
- Aligned Smart Album item counts with the visible grid (excluding collapsed stack children and Live Photo companions) and refreshed counts automatically after background focal-length backfill.
- Fixed **Group by: Month** being overridden by a previous grouping mode, and matched the Index Scrubber background seamlessly to the gallery canvas.
- Deduplicated camera manufacturer prefixes in both the Info pane and **Group by: Camera** headers (`Canon PowerShot A510`, `HTC One S`, `Jolla`).
- Updated the blank-space Gallery right-click **View ▸** menu to switch between **Grid**, **All details**, **Tiles**, **Mosaic**, and **Masonry** layouts, added icons throughout the menu, replaced *Table of contents* with checkable **Show Index**, and made right-clicking on the Index rail open the same menu.
- Fixed inline dropdown arrow alignment on 2-line ribbon buttons (**Group by ▾**, **Sort by ▾**) and matched **Images Only** / **Videos Only** icons in the Search bar quick filter menu.
- Fixed **Fresh Start** in **Options → Database** so it automatically launches the First-Run Setup Wizard after resetting the catalog.
- Fixed missing People thumbnails on new/large libraries by backfilling avatar crops automatically after folder scans (including portrait-biased crops for whole-photo tags without face boxes).
- Suppressed noisy FFmpeg/OpenCV H.264 reference-frame console warnings during video thumbnail extraction.

<details>
<summary>Full Technical Changelog</summary>

- **Right-Edge Group Index Scrubber (`src/ui/group_scrubber_rail.py`, `src/ui/grid_view.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`, `tests/test_group_scrubber_rail.py`):**
  - Added standalone `GroupScrubberRail` + `_ScrubberCallout` + O(G) `compute_rail_markers()` collision-thinning engine across temporal, alphabetical, categorical/optical, and colour-swatch modes with 4-theme `ThemeTokens` styling, `"ui/show_group_index"` `QSettings` persistence, right-click menu forwarding, and bidirectional sync with `View → Group by`.
- **SearchScopeBar Quick Pills & Responsive Ribbon (`src/ui/search_scope_bar.py`, `src/ui/ribbon_toolbar.py`, `src/ui/theme_tokens.py`):**
  - Added `btn_quick_filter`, `btn_quick_sort`, `btn_quick_group` (`resolve_chevron_svg_url`), inline second-line menu-arrow layout in `_RibbonLargeToolButton.paintEvent()`, `_zoom_compact_widget`, `btn_views_collapsed`, fixed `Gallery\nLayout ▾` split button text across layout cycles, and progressive zero-overlap width cascades across **View** and **Find**.
- **35mm Equivalent Resolver, EXIF Backfill & Smart Album Fixes (`src/utils/media_metadata.py`, `src/workers/focal35_backfill_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/smart_album_dialog.py`, `src/ui/right_tag_dock.py`, `tests/test_focal_length_35mm.py`):**
  - Added `compute_focal_length_35mm()`, `extract_focal_length_35mm_from_file()` (with lazy `pillow_heif` opener and Sub-IFD `0x8769` merging), `format_camera_display_name()`, `media.focal_length_35mm` + `idx_media_focal35`, `recheck_focal35_sub10mm_v1` migration, `Focal35BackfillWorker` (with DB Tier 3 cloud-stub fallback and automatic Smart Album/grid refresh), open-ended `SteppedRangeSlider` / `_compile_numeric_expr_rule` bounds, `SmartRuleRowWidget` operator-switch coercion, `count_smart_album_matches()` alignment (`live_companion_for_id` & `stack_parent_id`), and `SORT_BY_CRITERIA` + granular EXIF/camera SQL grouping.
- **Fresh Start, Avatars & Logging (`src/ui/main_window.py`, `main.py`):**
  - Cleared `first_run_setup_completed` and queued `open_first_run_setup_wizard(force=True)` in Fresh Start, triggered `_start_async_avatar_backfill()` on `on_sync_finished()` with center-crop fallback in `backfill_missing_people_thumbnails()`, and set `OPENCV_FFMPEG_CAPTURE_OPTIONS="loglevel;quiet"` + `QT_LOGGING_RULES="qt.multimedia.ffmpeg*=false"`.

</details>

---

## Essentials Photo Gallery v0.22.0

**Essentials Photo Gallery 0.22.0** adds **Automatic Trip & Event Clustering**, an **Axial Defringe** slider in Fine Tune, **Scheduled Automatic Catalog Backups**, a **Find similar** ribbon button, and major polish across editing, Markup, Collage, Options, and the filmstrip.

### What's New

- **Automatic Trip & Event Clustering:** Group your library by **Events / Trips** (from **View → Arrange list** or right-click **Group by**) to separate day-to-day events and merge multi-day travel into named trips (e.g. *Trip to Paris — 12–16 Jun 2025*). Right-click any group header to **Save Trip / Event as Album...** in one click.
- **Axial Defringe Slider:** New optical correction slider in **Fine Tune (Advanced) → Adjust Detail** to suppress purple and green colour fringes along high-contrast backlit edges without affecting flat colours or sharpness.
- **Scheduled Automatic Catalog Backups:** Optional automatic backups of your catalog database in **Options → Database** (off by default) with Daily, Weekly, or Monthly schedules, automatic rotation (keep last 1–20 backups), and a customizable backup folder.
- **Modernized Options → Import:** Streamlined device import defaults for **Cameras, Phones, SD Cards & USB Drives** that feed the Import Wizard directly (destination folder, subfolder structure, file naming with live preview, duplicate skipping, and verified source deletion).
- **Find Similar in Ribbon:** Added a **Find similar** button to the **Find** tab (next to **Flagged**) matching the right-click **Find Similar Photos...** action.

### Improvements & Fixes

- **Filmstrip Centering:** Keeps the selected photo centered in the filmstrip as you browse, clamping smoothly at the start and end without looping.
- **Save as Copy & Duplicate Folder Fix:** Saving an edited or marked-up photo as a copy now refreshes and highlights the new copy in the filmstrip, clears unsaved state so closing no longer prompts *Save Changes*, and prevents duplicate folder entries in the Navigation Pane (existing slash-variant duplicates are automatically merged on startup).
- **Create Collage — Then & Now:** Borders now scale proportionally when zooming, and portrait canvases stack images vertically instead of side by side.
- **Markup Tools:** Removed the redundant dropdown arrow on the text size stepper and fixed foreground/background colour swapping (`⇄`) on reselected text and shapes.
- **Options & Theme Polish:** Eliminated the brief blank flash when opening Options, unified dropdown arrows and section borders across all themes, and kept automatic icon-style pairing inside the First-Run Setup Wizard.
- **Ribbon, Window & Navigation:** Disabled **Edit** ribbon tools in Grid View when no photo is selected, restored smooth 4-edge window resizing, improved **Esc** and double-click navigation between Grid and Single Image views, and renamed Home **Geotag** to **Map**.

<details>
<summary>Full Technical Changelog</summary>

- **Trip & Event Clustering (`src/core/trip_clustering.py`, `src/db/repository.py`, `src/ui/ribbon_toolbar.py`, `src/ui/grid_view.py`, `src/ui/main_window.py`):**
  - Added O(N) temporal/geographic clustering (`Δt > 6h` local event split, `≤ 36h` away-from-home multi-day trip continuity, home-centroid estimation, city/country transitions), fast-path `group_mode == "trips"` SQL query, unified `Arrange list` / right-click `Group by` options, and `save_group_as_album()` group-header action.
- **Axial Defringe (`src/imaging/opencv_engine.py`, `src/ui/right_tag_dock.py`, `src/ui/media_viewer.py`):**
  - Added `defringe` to `PhotoAdjustmentRecipe` and `apply_axial_defringe()` (CIE Lab high-contrast Sobel edge-masked purple/green chroma suppression) wired to `ft_slider_defringe` in Fine Tune (Advanced) → Adjust Detail.
- **Scheduled Automatic Catalog Backups (`src/core/scheduled_backup.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/main_window.py`):**
  - Added `ScheduledBackupConfig`, `is_backup_due()`, `run_scheduled_backup()` with `catalog_auto_*.db` rotation, `ScheduledBackupGroupBox` in Options → Database, and deferred startup background runner `_maybe_run_scheduled_catalog_backup()`.
- **Save as Copy, Folder Deduplication & Filmstrip (`src/ui/media_viewer.py`, `src/ui/main_window.py`, `src/db/repository.py`, `src/ui/import_dialog.py`, `src/ui/bottom_filmstrip_dock.py`):**
  - Flushed active markup before `save_as_copy()`, cleared dirty/undo state on copy switch, normalized Windows paths in `save_as_copy()`, direct-file startup ingest, `upsert_folder()`, and `get_media_id_by_file_path()`, and added `deduplicate_slash_folders()` on startup.
  - Updated `BottomFilmstripDock._center_active_media()` for exact clamped horizontal centering on navigation and width resize, and avoided unnecessary `beginResetModel()` resets in `refresh_items()`.
- **Collage, Markup, Options, Ribbon & Window Framing (`src/imaging/create_tools.py`, `src/ui/create_studio/collage_workspace.py`, `src/ui/markup_overlay.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/theme_tokens.py`, `src/ui/grid_view.py`, `src/ui/win32_frame.py`, `src/ui/ribbon_toolbar.py`, `src/ui/wlpg_icons.py`):**
  - Scaled Then & Now inner border/badges proportionally and stacked slots vertically when `th > tw`.
  - Removed dropdown arrow from `cmb_mk_txt_size` and wired `swap_colors_requested` / `swap_selected_colors()` for reselected markup objects.
  - Eliminated premature `winId()` / `apply_windows_dark_titlebar()` calls during `AppSettingsDialog.__init__()` and moved Face/OCR/AI status probes onto background `QThread` workers.
  - Added `build_combobox_qss(is_dark, compact=...)` with `chevron_down_light.svg` / `chevron_down_dark.svg`, unified `QGroupBox` borders (`#D1D5DB` light / `#3E4756` dark), hid `QToolButton#QATBtn::menu-indicator`, matched `btn_arrange_more` bar-over-triangle icon, added `btn_find_similar` (`action_id == "find_similar"`), added `set_edit_grid_selection_enabled()`, and fixed Win32 DWM resize framing (`src/ui/win32_frame.py`) + O(1) breakpoint-bucketed ribbon layout.

</details>

---

## Essentials Photo Gallery v0.21.0

**Essentials Photo Gallery 0.21.0** introduces a 4th visual theme (**Dark Modern**), smooth **Hover Previews** for GIFs and videos in Grid View, faster flicker-free startup, and major under-the-hood cleanup.

### What's New

- **Dark Modern Theme & Live Setup Preview:** A new Windows 11-style dark theme with flat borderless tabs, subtle blue active underlines, and automatic Microsoft Fluent icons. The First-Run Setup Wizard now offers all 4 themes (*Light Aero*, *Light Modern*, *Dark Studio*, *Dark Modern*) with instant live preview.
- **Hover Preview for GIFs & Videos:** Hovering over an animated GIF, animated WebP, or video in Grid View smoothly previews it in place without triggering OneDrive cloud downloads.
- **Faster, Flicker-Free Startup:** Launches straight into the themed Ribbon and a clean `"Loading..."` view at your saved window size before populating your library in one smooth frame.

### Improvements & Fixes

- Automatically pairs Classic Aero icons with Light Aero / Dark Studio and Fluent icons with Light Modern / Dark Modern.
- Fixed People Directory header and section title contrast in dark themes.
- Improved View and Edit ribbon compaction on narrower windows (`Arrange list` and `Copy / Paste edits`).
- Smoothed the filmstrip open/close slide animation and reduced thumbnail flicker.

<details>
<summary>Full Technical Changelog</summary>

- **Structural Hygiene & Boundary Ratchet (`src/ui/wlpg_icons.py`, `src/utils/xmp_parser.py`, `src/utils/media_metadata.py`, `src/ui/create_studio/workers.py`, `tests/test_architecture_boundaries.py`):**
  - Extracted procedural WLPG Aero icon rendering (`_render_aero_raw`, stickers, avatars) out of `ribbon_toolbar.py` into leaf module `src/ui/wlpg_icons.py` (`ribbon_toolbar.py` `-2,905 LOC`, fan-in `24 → 1`, 5 circular imports eliminated).
  - Deduplicated `parse_xmp_packet_bytes()`, `read_xmp_from_file()`, and `_parse_iso_or_exif_datetime()` into pure-Python `src/utils/xmp_parser.py` and extracted pure EXIF/IPTC/MP4 metadata helpers into `src/utils/media_metadata.py` (eliminating all `db/` ↔ `workers/` circular imports; `scanner_thumb_worker.py` `-963 LOC`, `xmp_sync_worker.py` `-474 LOC`).
  - Removed the `PySide6.QtWidgets` leak from `src/utils/scan_logger.py` (`install_universal_tooltip_filter` moved to `src/ui/theme_tokens.py`), reaching **0** non-UI layer violations.
  - Extracted active Create Studio workers/canvas views into `src/ui/create_studio/workers.py` and retired dead legacy `src/ui/create_studio_dialogs.py` (`-4,432 LOC`, `-86` inline stylesheets).
  - Added automated AST boundary suite `tests/test_architecture_boundaries.py` enforcing strict non-UI layering, zero `ui → main_window` imports, circular-import ratchet (`≤ 2`), and God-file LOC ceilings.
- **ThemeTokens & QSS Consolidation (`src/ui/theme_tokens.py`, `src/ui/main_window.py`, `src/ui/ribbon_toolbar.py`, `src/ui/albums_view.py`, `src/ui/people_directory_view.py`, `src/ui/dialogs.py`):**
  - Expanded `ThemeTokens` with decoupled chrome grammar (`style_family`, `icon_theme`, `radius_sm/md`, header/banner/scrollbar tokens) and shared semantic QSS builders (`build_shared_roles_qss`, `button_qss`, `banner_qss`, `scrollbar_qss`, `status_bar_qss`, `dialog_base_qss`), cutting inline `.setStyleSheet(` calls `1,068 → 932` and raw theme-name `==` checks `55 → 12`.
  - Added `DARK_MODERN_TOKENS` (`dark_modern`) and verified WCAG 2.1 contrast across all 4 themes in `tests/test_theme_contrast_audit.py`.
- **Hover Preview & Instant Startup (`src/ui/hover_preview_controller.py`, `src/ui/grid_view.py`, `src/ui/main_window.py`, `src/ui/win32_frame.py`, `main.py`):**
  - Added `HoverPreviewController` (`QMovie` for multi-frame GIF/WebP + background `_VideoStripWorker` for video scrub strips) with targeted single-card `visualRect` repaints and `tests/test_hover_preview_controller.py`.
  - Added `defer_initial_load` WLPG `"Loading..."` startup shell with pre-`show()` geometry/state restoration and `WM_ERASEBKGND` suppression in `src/ui/win32_frame.py`.

</details>

---

## Essentials Photo Gallery v0.20.1

**Essentials Photo Gallery 0.20.1** is a focused polish update fixing OneDrive `Pictures` folder detection on first launch and View ribbon layout at 150% Windows DPI scaling.

### Improvements & Fixes

- Automatically detects OneDrive-redirected `Pictures` folders during first-run setup, folder management, and imports instead of defaulting to an empty local folder.
- Improved View ribbon compaction on 1080p screens at 150% Windows DPI scaling and narrower windows so `Arrange list`, `Show details`, and `Compare` never overlap.

<details>
<summary>Full Technical Changelog</summary>

- **Windows Known Folder & OneDrive Pictures Helper (`src/utils/paths.py`, `src/ui/main_window.py`, `src/ui/dialogs.py`, `src/ui/folder_manager_dialog.py`):**
  - Added `_query_windows_known_pictures_dir()` (`SHGetKnownFolderPath(FOLDERID_Pictures)`), `_dir_has_entries()`, and `get_user_pictures_dir()` to prefer the first populated Pictures directory across Windows Known Folders and OneDrive roots.
  - Wired `get_user_pictures_dir()` into `MainWindow._default_pictures_dir()`, `FirstRunSetupWizard._on_add_folder()`, `AppSettingsDialog` default import destination, and `FolderManagerDialog`.
- **View Ribbon Responsive Compaction (`src/ui/ribbon_toolbar.py`):**
  - Raised View tab breakpoints (`view_details_checkboxes < 1460`, `view_arrange_buttons < 1380`, `btn_reverse_sort` / `btn_detail_rating` / `btn_detail_caption < 1260`, `view_tier4` including `btn_view_compare < 1140`) and added `_sync_page_group_widths()` with a zero-overlap cascade fallback when total group width exceeds available width.
- **Documentation & Architecture Audit (`docs/ARCHITECTURE.md`, `docs/editing_engine.md`, `docs/CODE_HEALTH_AUDIT.md`):**
  - Synced `ARCHITECTURE.md` and `editing_engine.md` with v0.20.x modules, schemas, Depth & Light 2.0, and Create Studio workspaces; added read-only AST maintainability audit (`docs/CODE_HEALTH_AUDIT.md`).

</details>

---

## Essentials Photo Gallery v0.20.0

**Essentials Photo Gallery 0.20.0** introduces a **3-step First-Run Setup Wizard**, **Camera & EXIF + Dominant Colour filtering**, **Smart Album range sliders**, and **Copy / Paste Edit Adjustments**.

### What's New

- **First-Run Setup Wizard:** New installs launch a clean 3-step wizard to choose your theme, watched folders, metadata write-back safety, and optional Face Recognition. Revisit anytime from **Options → General**.
- **Camera, EXIF & Dominant Colour Filters:** Filter your library from **Find → File details** by Camera, ISO, Aperture, Focal length, 10 dominant colour swatches, or Favourites, and group by **ISO**, **Aperture**, **Focal length**, or **Colour**.
- **Smart Albums EXIF Rules & Range Sliders:** Build Smart Albums using Lens, ISO, Aperture, and Focal Length with dual-handle range sliders.
- **Copy & Paste Edit Adjustments (`Ctrl+Shift+C` / `Ctrl+Shift+V`):** Copy Fine Tune and geometry adjustments from one photo and paste selected groups onto another photo or a batch selection in Grid View (with automatic backups and undo).

### Improvements & Fixes

- Replaced the unsaved-edits prompt with a themed **Save Changes** dialog that clearly separates **Don't Save**, **Keep Editing**, **Save as Copy**, and **Save**.
- Upgraded group header arrows in Grid View to cleaner, sharper chevrons.

<details>
<summary>Full Technical Changelog</summary>

- **First-Run Onboarding & Unsaved Changes Dialog (`src/ui/dialogs.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`):**
  - Added `FirstRunSetupWizard` (3-step `QStackedWidget` supporting `wlpg_aero`, `modern`, and `dark` live theme preview, `get_all_folders_with_policies()` root-folder loading on re-run, Pictures-folder default on `Add Folder...`, metadata write-back toggle, and optional background `buffalo_l` download) plus `btn_rerun_setup` in `AppSettingsDialog`.
  - Replaced `QMessageBox` in `SingleMediaViewer.prompt_save_changes_if_needed()` with `UnsavedChangesDialog` and `_discard_unsaved_edits()`, ensuring `remember_choice` only persists `overwrite` or `copy`.
- **Indexed EXIF Metadata, Dominant Colour Bitmask & Grouping (`src/db/connection.py`, `src/db/repository.py`, `src/core/duplicate_finder.py`, `src/workers/scanner_thumb_worker.py`, `src/workers/signature_backfill_worker.py`, `src/workers/thumb_scheduler.py`):**
  - Added `lens_model` and `idx_media_exif_filter(iso, focal_length, f_number)` to `media`, and `color_mask` + `idx_media_signatures_color` to `media_signatures` in `thumbnails.db`.
  - Added `DOMINANT_COLOR_SWATCHES`, `compute_dominant_color_mask()`, and `compute_color_mask_from_qimage()` with automatic thumbnail-time capture and zero-disk-read backfill in `SignatureBackfillWorker`.
  - Extended `FilterQuerySpec`, `CatalogRepository.query_media_records()`, `LeftNavigationDock`, `SearchScopeBar`, `RibbonToolbar`, and `ThumbnailGridView` with EXIF/Colour filters, removable chips, and `Group by` (`iso`, `aperture`, `focal_length`, `colour`).
- **Smart Albums Dual-Handle Range Sliders (`src/ui/smart_album_dialog.py`, `src/db/repository.py`):**
  - Added `SteppedRangeSlider` (`_DualHandleTrack`) with photographer-stop scales for `iso`, `aperture`, and `focal_length` `between` rules, plus `lens_model` / `iso` / `focal_length` / `aperture` compilation in `_compile_single_smart_rule()`.
- **Copy / Paste Edit Adjustments & Grid Polish (`src/imaging/opencv_engine.py`, `src/ui/dialogs.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`, `src/ui/grid_view.py`):**
  - Added `describe_recipe_changed_groups()`, `merge_recipe_groups()`, `PasteAdjustmentsDialog`, `SingleMediaViewer.apply_pasted_recipe()`, `Ctrl+Shift+C` / `Ctrl+Shift+V` shortcuts, and batch grid paste with `.OriginalFiles/` backup.
  - Replaced Unicode `›` / `⌄` group header arrows in `MediaCardDelegate` with antialiased symmetric 90° `QPainter.drawPolyline()` chevrons.

</details>

---

## Essentials Photo Gallery v0.19.0

**Essentials Photo Gallery 0.19.0** introduces a redesigned contextual **Markup Studio**, a dedicated **Crop & Perspective** Ribbon tab, configurable **Auto Adjust**, **`Shift+Drag` Line Healing** in Spot Fix, **relocatable databases**, and **automatic update checks**.

### What's New

- **Contextual Crop & Perspective Tab:** Opening **Crop** switches to a dedicated tab with aspect ratios, flip/grid toggles, live **Vertical & Horizontal Perspective** keystone sliders, **Auto Perspective**, and **AI Expand**.
- **Configurable Auto Adjust:** Choose which of 7 passes (**Exposure**, **Colour**, **Detail**, **Noise**, **Haze**, **Straighten**, **Perspective**) run when clicking **Auto adjust**.
- **Contextual Markup Studio Ribbon:** Dedicated **Markup** tab with visual **Shapes** and **Stickers** galleries, a compact text-size stepper, drag-to-move live text boxes, double-click in-place text editing, and EXIF/GPS/Watermark stamps.

![Redesigned contextual Markup Studio Ribbon with live outlined text and stickers](docs/images/release-0.19.0/markup-studio.jpg)

- **Spot Fix Line Healing (`Shift+Drag`):** Remove power lines, wires, and scratches in one straight-line stroke with a live brush preview.
- **Relocatable Database & Integrity Checks:** Move your catalog and thumbnail cache to another drive in **Options → Database** with byte-verified migration and one-click **Check Integrity**.
- **Automatic Update Checks & Inline Release Notes:** Quietly checks for new versions on startup (configurable in **Options → General**) and displays readable release notes in **Help → About**.

### Improvements & Fixes

- Added unified **Hold-to-Compare (`B`)** across Spot Fix, Fine Tune, and Depth & Light, plus Lightroom-style **`Z` / `X`** Pick/Reject culling shortcuts.
- Made optional AI add-on downloads resumable with integrity verification, and added content-sniffed decoding for misnamed PNG/WebP files.
- Added a subtle notice banner in **People** when Face Recognition models aren't downloaded yet, and refined default Options settings and plain-English tooltips.
- Improved video handling in Quick Preview, Compare, and Immersive (`F4`) mode.

<details>
<summary>Full Technical Changelog</summary>

- **Contextual Crop & Perspective Pipeline (`src/imaging/opencv_engine.py`, `src/ui/crop_tool.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`):**
  - Added `perspective_v`, `perspective_h`, `flip_h`, and `flip_v` to `PhotoAdjustmentRecipe` alongside `build_perspective_homography()`, `compute_inscribed_rect_for_homography()`, `apply_geometry_transform()`, and `estimate_auto_perspective()`.
  - Built 5-group contextual `tab_crop` with Dark Studio theme support, `Fine Grid (9×9)`, live proxy perspective preview anchored at `(0, 0)`, strict fixed-aspect-ratio preservation when dragging outside image bounds, and single-step undo across Crop + Flip + Straighten + Perspective.
  - Added `DEFAULT_AUTO_ADJUST_OPTIONS` and `_make_split_auto_adjust_button()` persisting 7 toggleable `Auto adjust` passes to `QSettings` for both Single Viewer and Batch Auto Adjust.
- **Contextual Markup Ribbon, WYSIWYG Text, Spot Fix & Workflow Polish (`src/ui/ribbon_toolbar.py`, `src/ui/markup_overlay.py`, `src/ui/media_viewer.py`, `src/imaging/opencv_engine.py`, `src/ui/right_tag_dock.py`, `src/ui/shortcuts_dialog.py`, `src/ui/grid_view.py`, `src/ui/compare_view.py`, `src/ui/quick_preview_dialog.py`):**
  - Added `_AdaptiveStackedWidget`, `_make_mk_split_tool_button()`, compact 3-digit `Size` stepper + wider `Text Style` dropdown, border hit-testing & repositioning (`_hit_test_inline_text_border`, `_move_inline_text_box_to`) before commit, direct `QPainterPath`/shadow rendering inside `_InlineTextEdit.paintEvent()`, double-click in-place text editing (`edit_active_markup_text()`) with clean deep-cloned Markup undo/redo snapshots, immediate multi-line inline & committed text alignment, Markup `Delete`-key photo guard, `invalidate_stage_cache()` so Markup renders immediately over cropped/adjusted photos, resolution-aware stroke defaults (`16px` / `short_edge / 120`), `flatten_markup_element_roi()`, `PixelArrayUndoCommand.from_roi_patch()`, `_start_retouch(..., straight_line=True)` for `Shift+Drag` line healing, `set_edit_pane_mode` / `clear_depth_light_session()` active-pane sync & mask cleanup, global `Key_B` Hold-to-Compare, Lightroom-aligned `Key_Z` (`Pick`) / `Key_X` (`Reject`) shortcuts, and `MainWindow.closeEvent()` unsaved-edits guard.
- **Storage Reliability, Resumable Downloads & Format Sniffing (`src/utils/downloader.py`, `src/db/connection.py`, `src/utils/paths.py`, `src/imaging/image_loader.py`, `src/workers/scanner_thumb_worker.py`, `main.py`):**
  - Extracted `download_file_resumable()` (`Range` resume, `Content-Length` check, `X-Linked-Etag` SHA-256 verification, HTML guard) for LaMa, u2netp, MobileCLIP-S1, and RapidOCR add-ons.
  - Added `quick_check_db()`, `checkpoint_and_close_all()`, `migrate_database_directory()`, custom DB path helpers + offline-volume recovery dialog on startup, and `sniff_image_format()` + `QImageReader.setDecideFormatFromContent(True)`.
- **Auto-Updates, Offline Release Notes, Defaults & Options Redesign (`src/version.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/left_nav_dock.py`, `src/ui/people_directory_view.py`, `photogallery.spec`):**
  - Added `sanitize_release_notes_markdown()`, `load_local_release_notes()`, configurable daily/weekly/monthly `should_run_auto_update_check()`, `UpdateAvailableDialog` + expandable `AboutDialog` release notes, bundled `RELEASES.md` in `photogallery.spec`, updated first-install defaults (`jpeg_quality=90`, `auto_group_raw_jpeg=True`, `retention_days=180`, clean `LeftNavDock` initial expand/visibility state, `"Show Subjects"` label), added `PeopleFaceModelBanner` in `PeopleDirectoryView` for one-click background `buffalo_l` download & face scan startup, redesigned **Options → Database** & **General** cards, added 2×2 maintenance grid + Dark Mode styling to `FaceRecognitionOptionsTab`, and rewrote Options tooltips to lead with plain English.
- **Video Polish & Non-Flickering Filmstrip (`src/ui/right_tag_dock.py`, `src/ui/quick_preview_dialog.py`, `src/ui/compare_view.py`, `src/ui/bottom_filmstrip_dock.py`):**
  - Added `VideoUnavailablePage` (`set_video_mode`), video thumbnails + Play badges in `QuickPreviewDialog`, video guards in Compare / Colour Pop, and froze `QListView` relayout during `BottomFilmstripDock.animate_visible()`.

</details>

---

## Essentials Photo Gallery v0.18.0

**Essentials Photo Gallery 0.18.0** delivers major **startup and large-library speedups**, **non-blocking Find Similar**, **Semantic Smart Albums**, **Photo Stacks** improvements, and **Video Frame Capture**.

### What's New

- **Much Faster Launch & Browsing:** Cut cold startup on large libraries from ~14 s to ~3 s, sped up Navigation pane updates and **Batch People Tagging** up to 10×, and moved People Directory loading and large Retouch strokes off the UI thread.
- **Instant, Non-Blocking Find Similar:** Right-click any photo to find visual and AI-semantic matches immediately with progressive background results and a Stop button—plus quiet background signature indexing from existing thumbnails (zero disk or OneDrive reads).
- **Semantic Smart Albums:** Add **Subject / Semantic Search (AI)** rules to Smart Albums using built-in Subjects or natural-language queries (e.g. *"golden retriever on beach"*).
- **Photo Stacks & Monochrome Tag Badges:** Filter by **View stacks only**, see stack filenames on hover, delete/move/rename RAW+JPEG pairs and bursts together, and optionally show clean monochrome **Geotagged**, **Descriptive tagged**, and **People tagged** badges.
- **Video Frame Capture:** Save any still frame from a video as a photo directly from Single Image View.

### Improvements & Fixes

- Upgraded **Auto Exposure** and **Auto Color** for safer highlights and more natural white balance, and aligned Exposure/Color 3×3 preset grids to classic WLPG ordering.
- Added Flag squircle badges in Mosaic/Tiles/Masonry layouts, widened the gallery scrollbar, and made **Favourites** always enabled.
- Improved **World Map View** so visible cluster thumbnails generate in parallel and clicking a cluster filters directly.
- Unified the right-click photo menu across Grid View and Single Image View, and sped up **Find Duplicates** by reusing cached visual signatures and sharpness.

<details>
<summary>Full Technical Changelog</summary>

- **Duplicate Finder `media_signatures` Reuse & Sharpness Tie-Breaker (`src/core/duplicate_finder.py`):**
  - `_enrich_burst_face_sharpness()` skips decoding burst thumbnails/files when a photo has no detected faces and already carries cached `laplacian_sharpness > 0.0` from `media_signatures`.
  - `auto_recommend_rules("highest_resolution")` now includes cached `sharpness` as a tie-breaker after pixel area and file size.
- **Semantic-Blended `Find Similar` (`src/core/duplicate_finder.py`, `src/ui/main_window.py`):**
  - `DuplicateDetectionEngine.find_similar_to_photo()` blends MobileCLIP-S1 cosine similarity (`0.45` weight) with visual color/pHash/dHash similarity (`0.55` weight) whenever the optional Semantic AI add-on is installed and the anchor photo is indexed.
- **Smart Albums Semantic Subject / Search Filter (`src/ui/smart_album_dialog.py`, `src/db/repository.py`, `src/ui/main_window.py`):**
  - Added `"semantic_subject"` (`"Subject / Semantic Search (AI)"`, `matches` / `not_matches`) to `SMART_FIELD_SPECS` with built-in Subject preset autocomplete and free-text query support, compiled via `set_smart_album_semantic_provider()` inside `compile_smart_album_where()`.
- **Update Available Dialog Sizing (`src/ui/dialogs.py`):**
  - Fixed clipped button labels (`Download & Install` / `Open Release Page`) in the Update Available dialog on Windows scaling.
- **UI Polish — Mosaic Flag Badges, Info Pane & Ribbon Menus (`src/ui/grid_view.py`, `src/ui/right_tag_dock.py`, `src/ui/ribbon_toolbar.py`):**
  - Added translucent top-right **Flag** (Pick/Reject) squircle badges matching Favourites/Ratings across **Mosaic**, **Tiles**, and **Masonry** layouts.
  - Aligned editable fields (`Filename`, `Date taken`, `Author`) and the `Flag` icon flush with static labels in the **Information** pane, upgraded **Folder** to display compact middle-elided paths (e.g. `D:/Users/M...Photos/September trip`), moved GPS **Coordinates** into the **Geotag** hover tooltip with right-click **Copy coordinates**, and kept mouse-selectable `Latitude`/`Longitude` in Information.
  - Tightened Ribbon and context menu icon-to-text padding (`8px`), lowered large Find Ribbon dropdown arrows, fixed `Find → Flagged` (`Picked` / `Rejected` / `Not flagged`) filtering, fixed View Ribbon responsive overlap, widened Home split buttons (`Geotag`/`Rate`/`Flag`), audited all `make_wlpg_icon()` calls (zero fallback icons remaining), and retained fade-out snapshot overlays so smooth 140 ms menu fade-outs render reliably.
- **New Default-Off Monochrome Tag Badges, Motion Badge Toggle & Always-On Favourites (`src/db/repository.py`, `src/ui/grid_view.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`, `src/ui/dialogs.py`):**
  - Added **Geotagged**, **Descriptive tagged**, and **People tagged** (confirmed `state = 1`) default-off badges to **View → Badges**, annotated lazily in `CatalogRepository.annotate_tag_badges()` only when enabled and drawn as crisp monochrome vector outlines in the **bottom-left** corner after any Stack/Motion pill.
  - Made the existing **Motion photos** badge togglable in **View → Badges ▾** (default on, persisted as `badge_show_motion`).
  - Removed the redundant *Enable Favourites* Options checkbox and cleaned up conditional `favourites_enabled` gating across 9 UI modules.
  - Widened `QScrollBar:vertical` across all 3 QSS themes (`5px → 10px` with `2px` right inset) and tightened frameless right-edge resize hit-testing (`8px → 4px` in `src/ui/win32_frame.py`) so the gallery scrollbar is never clipped when the right pane is closed.
- **Photo Stacks Filter, Tooltips & Ribbon Polish (`src/ui/ribbon_toolbar.py`, `src/ui/grid_view.py`, `src/ui/search_scope_bar.py`, `src/ui/main_window.py`):**
  - Renamed *Photo grouping* to **Photo stacks** across ribbon, menus, and tooltips; upgraded collapsed stack hover tooltips to list the first 5 filenames (`+ (and N more)`).
  - Added **View stacks only** in **Home → Photo stacks ▾** (`set_stacks_only_filter`) with a removable **Photo stacks** chip in `SearchScopeBar`.
  - Tightened **Photo stacks** (`74px → 58px`) and **Descriptive tag** (`80px → 68px`) ribbon button widths, and simplified **Geotag ▾** menu phrasing (`Add or Edit Location...`, `Copy GPS from Phone Photos or GPX...`).
- **Async Retouch, Async People Directory & Low-Priority Signature Backfill (`src/ui/media_viewer.py`, `src/ui/people_directory_view.py`, `src/workers/signature_backfill_worker.py`, `src/ui/main_window.py`):**
  - Offloaded large **Retouch / Spot Heal** strokes (`ROI > 160,000 px`) in `SingleMediaViewer._finish_retouch()` to a dedicated 1-thread `QThreadPool` with `(media_id, generation)` cancellation guards, and kept the **Favourite / Flag HUD** visible when **Fine Tune** is open during Quick Effects hover previews.
  - Made `PeopleDirectoryView.refresh_directory()` query `get_named_people_directory_data()` asynchronously on a background `QRunnable` with generation guards to eliminate the initial ~2 s People view stall.
  - Added `SignatureBackfillWorker` (`src/workers/signature_backfill_worker.py`), starting 10 s after startup reconciliation to backfill `media_signatures` exclusively from already-cached `thumbnails.db` WebP blobs (`0` disk/OneDrive reads, `60 ms` yield per 50-item chunk, pauses with **Pause Background Tasks**, exits permanently once caught up).
- **Non-Blocking Progressive `Find Similar` & Freeze-Log Elimination (`src/core/duplicate_finder.py`, `src/ui/search_scope_bar.py`, `src/ui/main_window.py`, `src/ui/left_nav_dock.py`, `src/ui/map_view.py`):**
  - Replaced the blocking `QProgressDialog` with instant cached similarity results + streaming `partial_cb` indexing via a sleek 6 px pill progress bar + **Stop** button inside `SearchScopeBar`, and vectorized `_score_batch()` in NumPy (`~200×` faster, releasing the GIL; 10k photos scored in `~51 ms`).
  - Staggered `_on_startup_reconciliation_completed()` scoped nav refreshes (skipping non-folder sections when only folder metadata changed), suppressed the throwaway full-library query on Map cluster click (`clear_all_filters(emit_signal=False)`), skipped refreshing `bottom_dock` filmstrip while hidden in Gallery Grid, fixed Duplicate Finder `folder_id → folder_path` resolution, and coalesced Map View `gallerythumb://` cache misses (`cancel_others=False`) so all visible blue clusters generate thumbnails in parallel.
- **Edit Presets, Auto Adjust & Fine Tune Polish (`src/imaging/opencv_engine.py`, `src/ui/ribbon_toolbar.py`, `src/ui/right_tag_dock.py`, `src/ui/media_viewer.py`, `src/ui/dialogs.py`, `src/ui/folder_manager_dialog.py`):**
  - Upgraded `analyze_auto_adjust()` with key-aware / highlight-safe Auto Exposure, near-neutral CIE Lab midtone white balance (with damped Gray-World fallback), and adaptive saturation.
  - Aligned Exposure (`Brighter` top → `Darker` bottom) and Color (`High/magenta tint` top → `Low/green tint` bottom) 3×3 preset grids to classic WLPG ordering with descriptive hover tooltips on all 9 tiles and Auto buttons.
  - Styled Fine Tune combo boxes (`Look`, `White Balance`, `Tone Curve`) with `arrow_dropdown_mini.svg` chevrons, kept `btn_mask_fill` neutral when checked (red dot toggle only), redesigned the WB **Eyedropper** and **Horizon Line-Straighten** (`"line_straighten"`) icons, and added `"restore"` icons to **Reset to default** buttons across the app.
- **Quick-Tag Shortcuts & Navigation Pane Context Menus (`src/ui/tag_hierarchy_dialog.py`, `src/ui/shortcuts_dialog.py`, `src/ui/left_nav_dock.py`, `src/ui/right_tag_dock.py`):**
  - Fixed `Qt.UserRole` vs `_NODE_TYPE_ROLE` collision in **Manage Tags** (`TagHierarchyDialog`), upgraded it to a 2-column tree with right-aligned `Alt+1..9` badges, an inline active-shortcuts header summary, and right-click **Assign keyboard shortcut ▸ / Clear shortcut / Delete tag**, alongside shortcut menus in Left Nav & Right Tag Pane.
  - Added **Expand all** / **Collapse all** to Navigation Pane root context menus (**Albums**, **Date taken**, **Descriptive tags**, **Places**) and **Collapse** / **Expand** to **Folders**, **People**, **Ratings**, **Cameras**, and **Subjects**.
- **Faster App Launch & Unified Image Context Menu (`src/db/connection.py`, `src/ui/main_window.py`, `src/ui/left_nav_dock.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/compare_view.py`, `src/ui/ribbon_toolbar.py`):**
  - Guarded the legacy `confirmed_count` people migration in `DualDatabaseEngine._migrate_catalog_schema()` with `schema_flags` (`migrate_confirmed_people_v1`), cutting database startup from **~9.5 s → ~32 ms** on a 92k-photo / 504 MB catalog (`~14.2 s → ~4.0 s` total launch).
  - Eliminated duplicate startup `apply_theme()` (~500 ms), deduplicated `RightTagDock` / `RibbonToolbar` theme & hidden responsive layout passes, cached `icon_provider` directory lookups, added covering partial indexes for `get_people_list()` (`300 ms → 109 ms`) and `get_tag_tree()` (`147 ms → 62 ms`), lazily initialized `QMediaPlayer` / FFmpeg until first video/motion photo playback, skipped `query_camera_counts()` when hidden, and deferred `deduplicate_media_people()` to 2.2 s post-launch — bringing total cold launch on a 92k-photo / 504 MB catalog down from **`~14.2 s` → `~3.2 s`**.
  - Unified the photo right-click context menu across **Thumbnail Grid** and **Single Image View** with clean **Flag ▸** (*Mark as Favourite*, *Pick*, *Reject*, *Unflag*), **Edit ▸** (*Rotate left/right*, *Copy subject to clipboard*, *Remove background*), and **Scan ▸** (*Find Similar Photos*, *Rescan for faces*, *Scan for text (OCR)*) submenus.
  - Moved **AF Focus Points** out of the image right-click menu onto the **Compare** Ribbon tab (**Inspect & Sync**).
- **Video Frame Capture (`src/imaging/video_frame_capture.py`, `src/ui/media_viewer.py`):**
  - Added **"Save still frame as photo"** to the video right-click context menu in Single Media Viewer—extracting the current full-resolution frame as a collision-safe JPEG in the same folder with offset EXIF capture date + GPS coordinates and immediate catalog indexing.
- **Stack-Aware Delete, Move, Rename & Improved Stack Tooltips (`src/ui/main_window.py`, `src/ui/grid_view.py`):**
  - Upgraded collapsed-stack **Delete** prompts with explicit choices (**Delete Both (RAW + JPEG)** / **Delete JPEG Only** / **Delete RAW Only** / **Cancel** for RAW+JPEG pairs; **Delete All N Photos** / **Delete Top Photo Only** / **Cancel** for Burst groups).
  - Made drag-and-drop **Move** stack-aware so dragging a collapsed RAW+JPEG pair or photo group prompts to move the full stack together instead of stranding hidden members.
  - Upgraded single-file **Rename** (`F2` & Info pane) to automatically rename `.xmp` sidecars / `.OriginalFiles` backups and keep collapsed RAW+JPEG pair stems in sync.
  - Improved hover tooltip text over stacks to clearly show RAW + JPEG pair / photo group counts and click-to-expand/collapse hints.

- **Covering Partial Indexes for Navigation SQL (`src/db/connection.py`, `src/db/repository.py`):**
  - Added `idx_media_rating_active`, `idx_media_date_active`, and `idx_media_places_active` (partial indexes on `is_missing = 0`).
  - Added `_get_hidden_folder_ids()` and removed unconditional `JOIN folders` + `COALESCE(m.is_missing, 0) = 0` from `get_rating_counts()`, `get_date_tree_counts()`, and `get_places_hierarchy()` so SQLite executes pure index-only covering scans (`get_rating_counts`: `539.6 ms → 24.6 ms`; `get_places_hierarchy`: `616.8 ms → 55.7 ms` at 500k).
- **Zero-Sort Partial Indexes for Batch People Tagging (`src/db/connection.py`, `src/db/repository.py`):**
  - Added leading-`state` partial indexes `idx_media_people_pending_named`, `idx_media_people_pending_unnamed`, and `idx_media_people_pending_person`, and split `get_pending_face_suggestions(include_unnamed=True)` into two index-ordered `LIMIT` queries, eliminating `USE TEMP B-TREE FOR ORDER BY` (`275.6 ms → 27.8 ms` at 500k).
- **Async AI Straighten / Expand & Vectorized Semantic Matrix Load (`src/ui/media_viewer.py`, `src/core/semantic_engine.py`, `src/ui/main_window.py`):**
  - Offloaded `straighten_with_ai_fill` and `expand_canvas_with_ai_fill` in `SingleMediaViewer.apply_crop()` to a 1-thread `QThreadPool` with generation/media-ID cancellation guards.
  - Vectorized `SemanticVectorRepository.load_matrix()` (`b"".join` + single `np.frombuffer` + in-place L2 normalization, cutting 100k cold load from `676.0 ms → 403.2 ms` and saving ~205 MB peak RAM) and added `_prewarm_semantic_matrix_async()` 2.5 s after startup.

</details>

---

## Essentials Photo Gallery v0.17.0

**Essentials Photo Gallery 0.17.0** introduces **brand-new Gallery Views** (**Tiles** and portrait-priority **Masonry** alongside **Grid** and **Mosaic**), a **new way to discover photos through local AI Subjects & Semantic Search**, **hardened Auto-Stacking / Photo Grouping**, **multi-selection across the Navigation Pane**, major **Batch People Tagging** and **Create Studio** upgrades, and sweeping **freeze-elimination & stability improvements**.

### New Gallery Views (`Grid`, `Mosaic`, `Tiles` & `Masonry`)

- **Four Ways to Browse Your Library:** Alongside classic **Grid** and landscape **Mosaic**, you can now switch to **Tiles** (clean, edge-to-edge square tiles) or **Masonry** (a waterfall layout that gives portrait photos room to breathe). Click the new **View mosaic ▾** button on the **View** ribbon to cycle layouts or pick one directly.
- **Stay Right Where You Were:** Switching between Grid, Mosaic, Tiles, and Masonry—or resizing the window—keeps your selected photos selected and keeps the view anchored on the same photo instead of jumping back to the top.
- **Cleaner Badges & Controls:** Unified rating/favourite badges, filmstrip borders on video tiles, a crisp Motion Photo icon, and a **Badges ▾** menu on the **View** ribbon to toggle all overlays at once or pick Flags, Favourites, and Photo groups individually.

![New clean Tiles view in gallery mode](docs/images/release-0.17.0/tiles-gallery-view.jpg)

### New Way to Find Photos: AI Subjects & Local Semantic Search

- **Browse by Visual Subject:** Turn on **Subjects** in **File → Options → General** to filter your library across 12 built-in visual categories—**Family**, **Kids**, **Pets**, **Portraits**, **Food**, **Sports**, **Landscape**, **Night**, **Architecture**, **Beach & Coast**, **Nature & Flowers**, and **Documents & Notes**—with live photo counts and multi-select support.
- **Private, 100% Local Search:** Powered by the optional **MobileCLIP-S1** add-on (**File → Options → Add-ons**), which runs completely offline on your PC using your existing thumbnail cache. Natural-language searches in the Search Box blend automatically with your keywords, tags, and OCR text.

![AI Subjects filtering in the Navigation pane](docs/images/release-0.17.0/subjects-ai-search.jpg)

### Photo Grouping, Multi-Select Navigation & Picasa Polish

- **Automatic Photo Grouping (Bursts & RAW+JPEG):** Use the new **Photo grouping ▾** button on the **Home** ribbon to automatically group rapid bursts and RAW+JPEG pairs, pick the sharpest cover shot, expand or collapse groups with **`S`**, or press **`C`** on a collapsed group to compare every shot side by side.
- **Multi-Select Across the Navigation Pane:** Ctrl/Shift-select multiple **Folders**, **Places**, **Cameras**, **Tags**, **Dates**, or **Subjects** at once. When **Subfolders** is enabled, child folders and nested date/tag/place branches highlight together just like classic WLPG. Also adds an optional **Cameras** section (`A–Z`).
- **Cleaner Filters & Picasa Folder Manager:** Simplified **Flagged** (`Picked`) and **Media type** (`Photos`, `RAW`, `Motion photos`, `Video`) filters, clearer Picasa import prompts with an **Include subfolders** checkbox, and a new **View Picasa Folders...** window in **Options → Import** showing which folders have been imported with one-click Import and Open Folder actions.

### Create Studio, Editor & Batch People Tagging

- **Create Collage & Editor Polish:** Create Collage now defaults to **Grid** with gap-free fill, an animated drag-and-drop photo strip, **Polaroid Border Captions** (Caption, Date, File Name, Tagged People), and smooth **Canvas Rotation** (`-45°` to `+45°`). Fixed **Colour Pop** Quick Styles, **Depth & Light** Reset (now also resets **Remove Background**), **Spot Fix** Object Eraser accuracy & circle cursor, and **Fine Tune** Straighten framing.
- **Batch People Tagging Improvements:** Right-click any person's name or avatar to jump straight to their photos, keep your person filter when opening and closing a photo, avoid losing lower-confidence suggestions on partial confirm/reject, restore the Navigation pane on Back, and eliminate idle screen flicker.
- **Keyboard Shortcuts (`F1`) & Quick-Tag Hotkeys (`Alt+1..9`):** Press **`F1`** (or click **`?`** next to Settings) for a searchable keyboard shortcuts guide, configure `Alt+1..9` Quick-Tag hotkeys, click the **Folder** link in the Information pane to open it in Explorer, and enjoy cleaner motion-photo playback without the filmstrip tab overlapping the Play button.

### Smoother & More Reliable

- **Major Freeze & Crash Fixes:** Eliminated main-thread UI freezes across background folder watching, People view, Batch People Tagging, AI Object Eraser, Save as Copy, and post-launch Map pre-warming, plus added a capped 512 KB freeze log (`logs/freeze_traces.log`) and native crash log (`logs/crash.log`).

<details>
<summary>Full Technical Changelog</summary>

- **Visual Signatures & Auto-Stacking (`src/workers/thumbnail_worker.py`, `src/db/repository.py`, `src/ui/grid_view.py`, `src/ui/main_window.py`):**
  - `ThumbnailDecodeWorker` computes `phash64`, `dhash64`, `laplacian_sharpness`, and `lab_haar` in memory during thumbnail decode and writes them to `thumbnails.db` (`media_signatures`).
  - Hardened `auto_stack_raw_jpeg_pairs()` and `auto_stack_bursts()` with `30.0s` burst windows, `dhash64` anchor Hamming distance checks, single-step `Ctrl+Z` undo/redo (`_StackMutationUndoCommand`), `reconcile_stack_after_delete()` head promotion, and fixed `_annotate_media_records()` collapsed stack counts in folders with `<= 500` items.
- **4-Mode Photo Layout Engine (`src/ui/grid_model.py`, `src/ui/grid_view.py`, `src/ui/ribbon_toolbar.py`):**
  - Added `"tiles"` and `"masonry"` layouts alongside `"wlpg_grid"` and `"mosaic"`, `View mosaic ▾` split button, `Badges ▾` split button, viewport anchor preservation across resize/layout/details changes, selection preservation across `set_layout_mode()`, and fixed grouped Mosaic/Masonry blank scroll and double filmstrip perforations.
- **Local Semantic Search & AI Subjects (`src/core/semantic_engine.py`, `src/workers/semantic_worker.py`, `src/ui/left_nav_dock.py`):**
  - Added `SemanticEngine` (pure-Python CLIP BPE `tokenizer.json`, MobileCLIP-S1 FP16 ONNX), `SemanticVectorRepository` (`semantic_vectors.db`), `SemanticIndexWorker`, HTTP `Range` resumable download in **Options → Add-ons**, `fuse_semantic_and_fts_scores()` RRF search, and dedicated-pool `_SubjectsCountWorker`.
- **Navigation, Filters & Picasa (`src/ui/left_nav_dock.py`, `src/ui/picasa_import_dialog.py`, `src/core/picasa_importer.py`, `src/ui/dialogs.py`):**
  - Added multi-selection across Folders, Places, Cameras, Tags, Dates, and Subjects; subtree selection highlighting; optional Cameras nav section; automatic `Country → State → City` Places backfill; `include_subfolders` in `scan_picasa_tree()` and `PicasaImportDialog`; and `PicasaFoldersDialog` with persisted import status.
- **Editor, Create Studio & Batch People (`src/ui/media_viewer.py`, `src/imaging/creative_effects.py`, `src/ui/create_studio/`, `src/ui/batch_people_view.py`):**
  - Fixed Colour Pop Quick Styles HSV hue masking, Depth & Light `reset_depth_light()` resetting `_pre_cutout_rgb`/`master_alpha`, LaMa mask downsampling (`cv2.INTER_AREA` + dilation), async Object Eraser worker, cached Spot Fix hover circle cursor, Create Collage overhaul, and Batch People Tagging context menus / filter persistence / rematch floor (`0.42`) / idle signature guard.
- **Diagnostics, Stability & Benchmarks (`src/utils/freeze_watchdog.py`, `docs/BENCHMARKS.md`):**
  - Added `MainThreadFreezeWatchdog` (`logs/freeze_traces.log`, 512 KB in-place cap), `faulthandler` native crash logging, fixed cross-thread `QRunnable` signal crashes and `_on_dock_person_confirm_requested` `NameError`, and added v0.17.0 pre-release benchmarks to `docs/BENCHMARKS.md`.

</details>

---

## Essentials Photo Gallery v0.16.0

**Essentials Photo Gallery 0.16.0** delivers major **speed & responsiveness improvements** across World Map View and the thumbnail grid, a **borderless fullscreen Quick Preview (`Space`)**, a **redesigned draggable Filmstrip**, an **overhauled Export / Resize** workflow, **Favourites & Tri-State Culling Flags**, and an **auto-detecting Google Picasa importer**.

### Much Faster Map View, Grid & RAW Browsing

- **Instant Offline World Map:** World Map View and Adjust Location now open immediately offline with smooth Web Worker pin clustering, zero lag when panning or zooming, and a new **Current View / Entire Library** toggle.
- **Faster Thumbnails & RAW Previews:** Cached thumbnails load in fast batches without getting stuck behind slow RAW or video decodes, and camera RAW files extract embedded previews directly for instant grid browsing.
- **Sharper HiDPI & Panorama Thumbnails:** Higher-resolution thumbnail caching with dedicated support for wide panoramas, plus a one-click **Rebuild Thumbnail Cache** option in **Options → Database**.

### Quick Preview & Draggable Filmstrip

- **Fullscreen Quick Preview (`Space`):** Press **`Space`** in the gallery for an instant borderless full-screen preview with floating filename, star rating, and Pick/Reject/Favourite controls. Use **`←`/`→`** to browse, **`0–5`** to rate, **`P`/`X`/`U`** to flag, **`F`** to favourite, or hold **`Shift`** to rate/flag and auto-advance.

![Spacebar Quick Preview fullscreen lightbox](docs/images/release-0.16.0/quick-preview-spacebar.jpg)

- **Draggable Filmstrip & Pull-Tab:** A sleek, headerless filmstrip in Single Image View with a flush bottom-left show/hide tab. Drag its top edge taller (up to `148px`) to scale thumbnails smoothly—your preferred height is remembered across restarts.

![Draggable filmstrip and Zoom Minimap in Single Image View](docs/images/release-0.16.0/filmstrip-updated.jpg)

### Upgraded Export / Resize & Culling Tools

- **Overhauled Export / Resize Dialog:** Defaults cleanly to **Original size**, with an expandable section for **Fit within**, **Exact W × H**, **Percentage**, and custom saved presets, plus flexible filename templates with a live preview.

![Updated Export and Resize dialog](docs/images/release-0.16.0/export-resize-dialog.png)

- **Zoom Minimap, Batch Rename (`F2`) & Camera AF Overlay (`A`):** Pan zoomed-in photos effortlessly with a corner minimap, rename selections using templates (`{name}`, `{date}`, `{seq}`, `{camera}`) with automatic sidecar syncing, and press **`A`** to view camera autofocus points for Nikon, Canon, Sony, and Fujifilm shots.

### Favourites, Tri-State Flags & Google Picasa Import

- **Separate Favourites & Culling Flags:** Keep permanent **Favourites** (`F`) separate from **Pick / Neutral / Reject** culling flags (`P`/`X`/`U`), backed by live-counted **Smart Albums** in the Navigation pane.
- **Auto-Detecting Google Picasa Importer:** Automatically spots `.picasa.ini` and `contacts.xml` files when scanning folders to bring in Picasa stars, captions, tags, face regions, and albums non-destructively.
- **Welcome Screen & Auto-Closing Updater:** A clean 3-card Welcome screen for empty libraries, Dark Theme fixes, and an update installer that closes the app cleanly when upgrading.

<details>
<summary>Full Technical Changelog</summary>

- **World Map Overhaul (`src/ui/map_view.py`, `resources/leaflet/`):** Bundled Leaflet `1.9.4` + Web Worker clustering (`map_clusters_worker.js`), `QWebEngineUrlSchemeHandler` (`gallerythumb://leaflet/...` & `gallerythumb://media/<id>`), `query_map_overview_cells()`, lazy cluster member lookup, incremental marker diffing, `media_rtree`-backed bounds, `_map_data_dirty` caching, scope toggle, and 3s post-launch idle pre-warm.
- **Thumbnail & RAW Pipeline (`src/workers/thumb_scheduler.py`, `src/db/repository.py`, `src/imaging/image_loader.py`):** Split `BatchThumbCacheWorker` (`thumb_cache_pool`) from disk decodes (`thumbnail_pool`, 12 in-flight viewport-center window), added `ThumbnailWriteCoalescer`, off-thread `BatchFaceCropWorker` prefetching, `extract_tiff_embedded_jpeg()` Tier-0 RAW fast-path, `ScanCrashTrace` (`active_scan_trace.json`), and raised `THUMB_MAX_DIM` from `256` → `384` (up to `768px` long edge for panoramas, WebP quality `85`).
- **Culling, Filmstrip & Export (`src/ui/quick_preview.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/export_dialog.py`, `src/ui/batch_rename_dialog.py`):** Added borderless `Space` Quick Preview, `Shift`-to-advance culling, resizable `BottomFilmstripDock` with welded pull-tab, Zoom Minimap, `F2` two-phase atomic Batch Rename with `.xmp`/`.OriginalFiles` sync, and MakerNote AF point overlay (`A`).
- **Favourites, Flags & Picasa (`src/core/picasa_importer.py`, `src/ui/picasa_import_dialog.py`, `src/ui/welcome_overlay.py`):** Added `is_favourite` and `is_rejected` columns, permanent built-in Smart Albums, `.picasa.ini` / `contacts.xml` importer, `WelcomeEmptyOverlay`, and auto-closing updater in `AboutDialog`.

</details>

---

## Essentials Photo Gallery v0.15.0

**Essentials Photo Gallery 0.15.0** introduces a **revamped Create Studio with integrated full-window workspaces**, **Depth & Light 2.0 (3D Relight)** with interactive virtual lights, a **unified Crop & Straighten bar**, an upgraded **Resize & Export** dialog, and important **safety & reliability upgrades** for OneDrive libraries and third-party XMP sidecars.

### Revamped Create Studio (Full-Window Workspaces)

- **Integrated Studio Experience:** **Collage**, **Photo Fuse**, **Panorama**, **Colour Pop**, and **3D Cinematic** now open as full-window workspaces with their own contextual Ribbon tab, right-hand inspector, zoomable live canvas, and bottom photo strip—returning you right back to your previous view when closed.
- **Collage, Photo Fuse, Panorama, Colour Pop & 3D Cinematic:**
  - **Collage:** Blended, Grid, Polaroid, and Then & Now layouts with social/print aspect presets, background colours, per-photo pan/zoom, and drag-and-drop reordering.
  - **Photo Fuse:** Full-canvas group expression swapping with **Compare Original**.
  - **Panorama:** Interactive stitching with optional **AI Fill Gaps** for uneven borders.
  - **Colour Pop:** Quick Style colour swatches (**Red**, **Blue**, **Green**, **Warm**, **Cool**) and edge-snapping selection brushes.
  - **3D Cinematic:** 2.5D depth-parallax motion presets with MP4 export.
- **Collapsible Bottom Filmstrip:** Toggle a sleek bottom filmstrip in Single Image View to jump between photos quickly.

![Create Studio Collage workspace](docs/images/release-0.15.0/create-studio-collage.jpg)

### Depth & Light 2.0: 3D Relight Studio

- **Interactive 3D Virtual Lights:** Add up to 3 independent **Point**, **Spot**, or **Rim** lights directly on your photo with draggable light orbs and aim handles, adjusting temperature (`1800K–10000K`), intensity, softness, distance, spot cone, gloss, and gobo shadows.
- **One-Click Relight Looks:** Six visual lighting sphere presets (**Warm Streetlamp**, **Golden Rim**, **Rembrandt**, **Dual Neon**, **Moonlit**, **Window Gobo**) style your lighting in a single click.

![Depth and Light 3D Relight studio with virtual lights](docs/images/release-0.15.0/depth-3d-relight.jpg)

### Unified Crop & Straighten + Resize & Export

- **Draw-a-Line Straighten & Cleaner Aspect Ratios:** Draw a horizon line directly on the photo, fine-tune with the `-15°..+15°` slider (double-click to reset), or click **Auto**. Use **↻ Flip (`X`)** instead of duplicate portrait/landscape presets, cycle composition grids (`G`), and preview **AI Expand** fill zones before applying.
- **Flexible Resize & Export:** Export from Gallery or Single Image View using **Fit within**, **Exact W × H**, or **Percentage**, with custom presets, live file-size estimates, `JPEG`/`WebP`/`PNG` quality controls, and an option to **Strip GPS & EXIF metadata**.

### Safety, Reliability & Everyday Polish

- **OneDrive Files On-Demand Protection:** Background scanners, thumbnailers, OCR, and face detection automatically skip cloud-only OneDrive placeholders so your library stays indexed without triggering unwanted gigabyte downloads.
- **Third-Party XMP Preservation:** When optional file write-back is enabled, edits made in Adobe Lightroom, Camera Raw, or darktable are preserved intact rather than overwritten.
- **Streamlined Context Menus & On-Demand OCR:** Cleaner WLPG-style right-click menus with an **AI & Scan ▸** submenu (including on-demand **Scan for text (OCR)** on any photo).

<details>
<summary>Full Technical Changelog</summary>

- **Create Studio & Filmstrip (`src/ui/create_studio/`, `src/ui/bottom_filmstrip_dock.py`):** Migrated Collage, Photo Fuse, Panorama, Colour Pop, and 3D Cinematic from modal dialogs to integrated main-window workspaces with contextual Ribbon tabs and `BottomFilmstripDock`.
- **Depth & Light 2.0 (`src/imaging/creative_effects.py`, `src/ui/right_tag_dock.py`):** Added joint-guided depth refinement, multi-scale Scharr + hemispherical subject normals (`DepthAndMatteEngine.get_refined_depth_and_normals()`), optional ONNX normal-map model support (`dsine.onnx` / `normal_bae.onnx`), linear-light ambient dimming, up to 3 virtual 3D lights, and 6 sphere presets.
- **Crop, Export & Theme Architecture (`src/ui/crop_tool.py`, `src/ui/export_dialog.py`, `src/ui/theme_tokens.py`):** Unified Crop & Straighten bar, `ThemeTokens` + semantic `uiRole` properties across Aero/Fluent/Dark Studio, and automated headless contrast auditing (`tests/test_theme_contrast_audit.py`).
- **Safety & Worker Hardening (`src/workers/`, `src/metadata/xmp_writer.py`, `src/ui/main_window.py`):** Added Windows `st_file_attributes` (`OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS`) OneDrive guards across all background workers, surgical `merge_wlpg_xmp_packet()` third-party namespace preservation (`crs:*`, `darktable:*`, `dc:rights`, `photoshop:Headline`), fixed `perform_fresh_start_reset()` worker shutdown, and routed `WorldMapView` cluster thumbnails through `thumbnail_pool`.

</details>

---

## Essentials Photo Gallery v0.14.0

**Essentials Photo Gallery 0.14.0** takes a big step forward in both editing power and library cleanup—introducing **Advanced Fine Tune** with **Automatic Regional Masks**, a **revamped Duplicates Finder** paired with **Find Similar Photos**, and **Companion Phone GPS Matching** for automatic geotagging.

### Fine Tune Advanced Mode & Automatic Regional Masks

- **Advanced Fine Tune:** Switch Fine Tune from **Basic** to **Advanced** whenever you want deeper control—unlocking a live RGB histogram, **Smart Enhance**, **Whites** & **Blacks**, **Structure**, **Tone Curve** (`RGB` + individual colour channels), **White Balance Eyedropper**, **8-Band Color Mixer (HSL)**, **Orton Glow / Golden Hour**, and **Film Grain**.

![Fine Tune Advanced mode with Tone Curve and RGB Histogram](docs/images/release-0.14.0/fine-tune-advanced-curve.jpg)

- **Automatic Regional Masks (`Whole | Subject | Background | Sky`):** Automatically isolate and adjust the **Subject**, **Background**, or **Sky**, refine edges with the **Add (+) / Subtract (-)** brush, and see a live histogram for just that region.

![Automatic Sky regional mask in Fine Tune](docs/images/release-0.14.0/fine-tune-regional-sky-mask.jpg)

### Revamped Duplicates Finder & New Find Similar Photos

- **Revamped Duplicates & Bursts Workspace:** A dedicated **Duplicates** Ribbon tab with **Compare Selected**, **Info Pane**, **Auto-Pick** rules, **Metadata Merge** on delete, **Move Duplicates...**, and customizable card details.

![Revamped Find Duplicates workspace](docs/images/release-0.14.0/duplicates-finder-revamped.jpg)

- **New Find Similar Photos:** Right-click any photo and choose **Find Similar** to find visually matching shots across your library, with a live similarity slider (`70%–98%`) in the Search bar.

![Find Similar Photos results with similarity slider](docs/images/release-0.14.0/find-similar-results.jpg)

### Auto-Geotagging from Phone Photos or GPX Tracks

- **Match Locations from Timed Photos (`Home → Geotag ▾`):** Copy GPS locations from your phone's geotagged photos (or a `.gpx` track) onto camera photos taken around the same time, with side-by-side previews, optional camera clock sync, and one-step Undo (`Ctrl+Z`).

![Match Locations from Timed Photos side-by-side preview](docs/images/release-0.14.0/gps-match-locations.jpg)

### Other Notable Improvements

- **Fresh Start Reset & Faster Library Management:** Added **Fresh Start (Reset Catalog & Thumbnails)** in **Options → Database**, faster Face Recognition startup, snappier **Folder Manager** opening and toggling, and smoother large-folder indexing.
- **Everyday Polish & Fixes:** Click anywhere on the video seek bar to jump straight to that timestamp, keep the title bar visible in **Immersive Mode (`F4`)**, true A–Z folder sorting, and fixes for Object Eraser, the 99% LaMa download hang, and Private Folder persistence.

<details>
<summary>Full Technical Changelog</summary>

- **Fine Tune Advanced & Regional Masking (`src/ui/right_tag_dock.py`, `src/imaging/opencv_engine.py`, `src/imaging/creative_effects.py`):** Added Basic/Advanced Fine Tune toggle, live RGB histogram, `Smart Enhance`, `Whites`/`Blacks`, `Structure`, `Tone Curve` (`RGB`/`R`/`G`/`B` + S-Curve), WB Eyedropper, 8-band HSL mixer, Sharpen Masking, Color Noise, Vignette Feather, Orton Glow, Film Grain, and `DepthAndMatteEngine` automatic Subject/Background/Sky masks with paint/erase brush and region-masked histogram.
- **Duplicates & Visual Similarity (`src/ui/duplicates_workspace.py`, `src/core/duplicate_engine.py`):** Redesigned Duplicates workspace with contextual Ribbon tab, Auto-Pick, metadata merge on delete, and Find Similar Photos (spatial + position-invariant LAB color palette and perceptual hash matching with live `70%–98%` Scope Bar slider).
- **GPS Matching (`src/ui/gps_match_dialog.py`):** Added timestamp-based companion phone GPS matching and `.gpx` track interpolation with 2-photo camera clock offset calibration and `Ctrl+Z` undo.
- **Performance & Fixes (`src/core/face_engine.py`, `src/ui/folder_manager_dialog.py`, `src/ui/main_window.py`):** Session-cached `FaceEngine` with `allowed_modules=["detection", "recognition"]`, lowered `FaceDetectionWorker` priority, grouped `media_count` queries in Folder Manager, Fresh Start Reset, and fixes for LaMa download hang, Private Folders unhide persistence, and Places expansion persistence.

</details>

---

## Essentials Photo Gallery v0.13.0

Welcome to **Essentials Photo Gallery 0.13.0**! This release upgrades the core imaging and UI engine for faster everyday browsing, introduces a **Folder Manager & Private Folders** system, adds opt-in **Offline Text-in-Photo Search (OCR)**, and polishes **AI Inpainting** across **Crop AI Expand** and **Object Eraser**.

### Core Stack Upgrade, Faster RAWs & Cleaner Highlights

Under the hood, **0.13.0** moves to a newer runtime (**OpenCV 5.0**, **Qt 6.12**, **NumPy 2.5**, and **Pillow 13**) with noticeable speed and image-quality gains:

- **Instant RAW Browsing & Thumbnails:** Opening folders of camera RAW files (`.CR2`, `.CR3`, `.NEF`, `.ARW`, `.RAF`, `.DNG`) now extracts the camera's embedded JPEG preview for immediate thumbnails and Single Image View opening, only running full 16-bit demosaicing in the background when you actively edit sliders.
- **Natural Highlight Roll-Off in Fine Tune & Auto-Adjust:** Pushing **Exposure**, **Highlights**, or **Auto-Adjust** no longer clips bright skies or skin highlights into harsh yellow or magenta—extreme highlights now desaturate smoothly toward natural white.

### Inpainting: Crop AI Expand & Object Eraser

- **Cleaner Crop AI Expand & Straighten:** Expanding a photo's canvas or straightening crooked horizons now blends seamlessly into the edges and corners without leaving dark seam lines or edge artifacts.
- **Contextual AI Object Eraser:** Painting over unwanted objects in **Spot Fix → Object Eraser** (or using **Crop AI Expand**) now offers a one-time contextual prompt to download the optional **LaMa Neural Inpainting** add-on (~208 MB), while keeping built-in basic inpainting ready out of the box.

![Object Eraser removing a boat with AI inpainting](docs/images/release-0.13.0/inpainting-object-eraser.jpg)

### Offline Text-in-Photo Search (OCR)

Find receipts, street signs, documents, and screenshots by the words inside them—completely offline:

- **Opt-In Per Folder:** Text recognition is off by default; enable it on any folder from **Folder Manager** (or run an on-demand **Scan Folder for Text Now**). If no OCR engine is installed yet, you'll be prompted to download **RapidOCR (~15 MB)** in one click, or point to an existing **Tesseract** or **Windows Native OCR** setup in **Options → Add-ons**.
- **Search & Copy:** Extracted text is indexed in the local database for instant search and Smart Albums, and appears selectable/copyable right in the **Information** pane.

![Text-in-Photo OCR reading text from a station sign](docs/images/release-0.13.0/ocr-text-in-photo.jpg)

### Folder Manager & Private Folders

- **Folder Manager:** Open **Folder Manager** to add or remove catalog folders, filter the folder tree, switch folders between **Scan Always**, **Scan Once**, and **Exclude from catalog**, toggle Face Recognition and Text (OCR) per folder, and cascade settings to subfolders.
- **Private Folders & Flexible Unlock:** Mark sensitive folders as **Private** to hide their photos, people, tags, and places until unlocked from the **File** menu (hidden automatically when no private folders are in use). Protect unlocking with a **PIN / Passcode**, **Windows Login / Windows Hello**, or 1-click unlock, with optional idle auto-lock.

![Folder Manager with scan policies and Private Folders](docs/images/release-0.13.0/folder-manager.jpg)

### Other Notable Improvements

- **USB Smartphone & Camera Import:** Native Windows **MTP/PTP** import with thumbnail previews, duplicate detection, and streamed transfers for iPhones, Android phones, and cameras.
- **Auto Collage Polish:** Reorder photos manually in all collage styles (including **Blended Collage**), drag cropped photos with the **Hand** tool to adjust framing, drag **Polaroids** freely across the canvas, and get count-aware Grid layouts (e.g. `3x1` / `1x3` for 3 photos).
- **Add-ons & In-App Update Check:** Renamed **Options → Add-ons** with clearer status for LaMa and OCR, plus a **Check for Updates...** button in **About**.

<details>
<summary>Full Technical Changelog</summary>

- **Folder Manager, Private Mode, Missing Folder Recovery & Windows Rename Fix (`src/ui/folder_manager_dialog.py`, `src/ui/left_nav_dock.py`, `src/workers/folder_watcher.py`, `src/db/repository.py`, `src/ui/main_window.py`):**
  - Added `FolderManagerDialog` with `monitor_mode` (`always` / `once` / `excluded`), `scan_faces`, `scan_ocr` (default `0`), `is_private`, folder search/expand/collapse, and add/remove folder actions; PBKDF2 PIN hashing, Windows Login / Windows Hello (`UserConsentVerifier`) unlock mode, idle auto-lock, and conditional File menu Unlock visibility (`repo.has_private_folders()`).
  - Added guided *Locate* / *Remove* prompt when a library root folder is missing on startup, fixed `FolderWatcherDaemon.release_watched_subtree()` so Windows inline folder renaming succeeds without `QFileSystemWatcher` handle locks, and fixed clicking **Date taken** in the Navigation bar.
- **Offline OCR & Add-ons Management (`src/core/ocr_engine.py`, `src/workers/ocr_worker.py`, `src/ui/dialogs.py`, `src/ui/right_tag_dock.py`, `src/version.py`):**
  - Added multi-backend OCR (`rapidocr` via bundled `onnxruntime` runner or `rapidocr_onnxruntime`, `pytesseract`, `windows_media_ocr` / `winocr`) with 1-click AppData RapidOCR (~15 MB) download, FTS5 `media_ocr_fts` indexing, Smart Album `OCR Text` rule, and selectable/copyable OCR box in the Information pane.
  - Renamed Options tab to **Add-ons**, fixed `QMessageBox` import in `dialogs.py`, replaced editable-looking path boxes with selectable `QLabel`s, added contextual first-use prompts for LaMa (~208 MB) and RapidOCR (~15 MB), and added `AboutDialog` GitHub Releases update checking (`src/version.py`).
- **RAW Fast-Path, Highlight Roll-Off & Fine Tune Ergonomics (`src/imaging/image_loader.py`, `src/imaging/opencv_engine.py`, `src/ui/media_viewer.py`, `src/ui/right_tag_dock.py`):**
  - Added `decode_raw_embedded_preview()` + `_upgrade_raw_to_full_demosaic_async()`, CIE $L^*a^*b^*$ highlight chroma roll-off, focus-aware mouse-wheel sliders, live RGB/Luminance histogram, and Dark Studio bug fixes across Edit tools, Folder Manager, and Information pane.
- **Crop, AI Expand, Auto Collage & UI Polish (`src/ui/crop_tool.py`, `src/imaging/opencv_engine.py`, `src/imaging/create_tools.py`, `src/ui/create_studio_dialogs.py`, `src/ui/grid_view.py`, `src/ui/people_directory_view.py`):**
  - Fixed `straighten_with_ai_fill` (`BORDER_REPLICATE` + dilated mask + eroded feather) and `expand_canvas_with_ai_fill` seam lines, rotated inscribed crop bounds & rotated dimmed overlay, accidental grey-border click guard, quick *Clear Ratio* button, Auto Collage count-aware grids (`compute_grid_slots`), manual photo reordering across all styles, Hand-tool crop framing (`focus_center`), draggable Polaroids, view-aware title bar (`Map`, `People`, `Albums`, `Compare`), and hiding 0-photo entries in People View.
- **Core Stack, Alignment & Installer (`photogallery.spec`, `installer.iss`, `main.py`):**
  - Upgraded to **OpenCV 5.0.0**, **NumPy 2.5.4**, **PySide6 / Qt 6.12.0**, and **Pillow 13.0.0** (`pillow-heif 1.8.1`, `pillow-jxl-plugin 1.3.8`); upgraded burst/panorama alignment to `cv2.USAC_MAGSAC`; fixed OpenCV 5.0 `cv2.HoughLinesP` `(N, 4)` shape handling; hardened `installer.iss` with `AppMutex=EssentialsPhotoGallery_Mutex`, `CloseApplications=yes`, and optional uninstall AppData cleanup prompt.
- **Geotagging, Undo/Redo & Polish:**
  - Updated offline gazetteer and Geotagging fixes.
  - Added Revert to original into undo/redo queue.
  - Various UI refinements and bug fixes.

</details>

---

## Essentials Photo Gallery v0.12.0

Welcome to **Essentials Photo Gallery 0.12.0**! This release focuses on two of the most-requested ways to organize and cull a growing photo library: **Albums & Smart Albums** for curating collections without duplicating files, and a dedicated **Compare & Light Table Mode** for picking your best shots side by side. Alongside those headline additions, you'll also find smoother live photo editing, a much smarter **Photo Fuse**, a contextual World Map ribbon, and native Windows window snapping.

### Albums & Smart Albums

Whether you're pulling together highlights from a weekend trip or building dynamic collections that update themselves as you import new photos, **Albums** gives your library a new home right at the top of the navigation pane.

![Albums view with My Albums and Smart Albums](docs/images/release-0.12.0/albums-view.jpg)

- **My Albums:** Group photos into non-destructive collections from the right-click menu (`Add to Album` or `New Album from Selection...`) without moving or copying anything on disk. Pick your favorite photo as the **Album Cover**, and browse your albums as stacked photo cards in the new **Albums** view.
- **Smart Albums:** Build live rule-based collections using 17+ metadata dimensions—including date/time of day, orientation, star rating, flags, tags, camera manufacturer, and detected face count—with an instant **Live Preview** of how many photos match before you save. Built-in presets like *On This Day*, *4+ Star & Flagged Favorites*, and *All Videos* are ready out of the box.

![Smart Album rule builder](docs/images/release-0.12.0/smart-album-builder.jpg)

### Multi-Photo Compare & Light Table Mode

Picking the sharpest keeper from a burst of nearly identical shots shouldn't mean flipping back and forth in a single viewer. Press **`C`** (or choose **Compare** from the View ribbon or right-click menu) to open the new **Compare** light table.

![Compare Mode side-by-side light table](docs/images/release-0.12.0/compare-mode.jpg)

- **Flexible Layouts & Wipe Slider:** Inspect 2-up side-by-side, 2-up top/bottom, 3-up columns, 2×2 quad grid, or drag an interactive **Wipe Slider** curtain across two photos.
- **Pin Champion & Cycle Challengers:** Pin your current favorite (`Pin`) and step through the rest of your selection using the arrow keys or the bottom candidate filmstrip—with optional **Auto-Advance** as soon as you rate or flag a shot.
- **Inspect Every Detail:** Lock pan and zoom across all panes at 60 FPS, press **`F`** to **Zoom to Face** on every photo at once, toggle **Focus Peaking** and **Clipping Warnings**, and spot exposure differences immediately thanks to amber-highlighted shutter/ISO values and automatic **`★ Sharpest`** indicators.
- **RAW & High-Bit-Depth Support:** Compare JPEGs, camera RAW files (`.arw`, `.cr2`, `.cr3`, `.nef`, `.dng`, `.raf`, `.rw2`, `.orf`, etc.), and raw-sensor TIFFs side by side, and rate, rotate, dismiss, or jump straight into the editor.

### Smoother Editing & a Fun Photo Fuse Upgrade

- **Fluid Live Adjustments:** Heavy adjustment passes now render on a background worker with stage caching and an interactive drag proxy, so dragging exposure, tone, dehaze, or Colour Pop tolerance sliders stays responsive without freezing the UI.
- **Photo Fuse (for Group & Burst Shots):** Taking a group photo where one person blinked and someone else looked great in the next frame? **Photo Fuse** is a niche but fun tool in the Create menu that aligns burst shots automatically, detects faces, and lets you swap in the best expression per person with seamless blending.

![Photo Fuse expression picker](docs/images/release-0.12.0/photo-fuse.jpg)

### Other Notable Improvements

- **Contextual World Map Ribbon & People View:** Switching to World Map brings up dedicated map styles, location search, and year/person/rating filters; People View adds a quick switcher in `View → Views` and fixes inline suggestion inspection and filtering.
- **Native Windows Framing & Aero Snap:** Restored native Win32/DWM window snapping (`Win+Left/Right/Up/Down` and drag-to-edge), drop shadows, and Windows 11 rounded corners while keeping the custom Ribbon title bar.

<details>
<summary>Full Technical Changelog</summary>

- **Photo Editor & Colour Pop Performance Overhaul (`src/ui/media_viewer.py`, `src/imaging/opencv_engine.py`, `src/imaging/creative_effects.py`, `src/ui/create_studio_dialogs.py`):**
  - **Background Full-Resolution Master Pass:** Moved the 250ms debounced `render_adjusted_image` master render onto a `QRunnable`/`QThreadPool` worker with generation-counter cancellation and synchronous `ensure_master_rendered()` before Save/Export, eliminating UI freezes after releasing sliders.
  - **Dirty-Stage Checkpoint Caching:** Added a thread-safe bounded `_STAGE_CACHE` (`dd_img`, `tl_img`, `bokeh_data`) in `render_adjusted_image` plus in-place `float32` buffers so downstream adjustments skip upstream Denoise, Dehaze, Tone/LAB, and Bokeh Blur passes.
  - **Two-Tier Adaptive Proxy:** Added a `960px` `scrub_proxy_rgb` during active slider dragging (`_is_sliding`) that snaps to the crisp `1280px` `display_proxy_rgb` immediately on release.
  - **Faster Colour Pop Selection & Tolerance Scrubbing:** Added `compute_multi_color_similarity_mask()` (single LAB conversion and single `guided_filter_matte` pass across all picked colours, skipping the guided filter during active tolerance slider drags) and cached `float32` proxy buffers in `ColourPopDialog`.
- **Photo Fuse Overhaul (`src/imaging/create_tools.py`, `src/ui/create_studio_dialogs.py`):**
  - Added InsightFace `det_10g` (with `CPUExecutionProvider`) + Haar fallback face detection, robust ECC/homography burst alignment with unalignable-shot reporting, cached alignment across base-shot switches, landmark-guided seamless Poisson face blending (`cv2.seamlessClone`), cleaner base-shot selection UX, and show/hide face box overlays.
- **Panorama Stitcher Stability (`src/imaging/create_tools.py`, `src/ui/create_studio_dialogs.py`):**
  - Disabled OpenCL (`cv2.ocl.setUseOpenCL(False)`) during stitching and downscaled oversized inputs to prevent native OpenCV/OpenCL driver crashes during panorama synthesis.
- **Batch People Tagging & Navigation Restore (`src/ui/batch_people_view.py`, `src/ui/main_window.py`):**
  - Guarded `None` `outlier_reason` values in `QStyledItemDelegate` `paint`/`editorEvent` and selection handlers, and restored Left Navigation pane visibility when returning from Batch People Tag to Thumbnail, People, or Album views.
- **Multi-Photo Compare & Light Table View (`src/ui/compare_view.py`):**
  - Added native multi-photo side-by-side light table comparison (`2-Up Side-by-Side`, `2-Up Top / Bottom`, `3-Up Columns`, `2×2 Quad Grid`, `Wipe Slider`), `Pin Champion & Cycle Challenger`, Candidate Filmstrip, `Auto-Advance`, 60 FPS synchronized pan/zoom, `Zoom to Face (F)`, Focus Peaking, Clipping Warnings, EXIF difference highlighting, RAW/TIFF decoding via `rawpy`/WIC, and non-destructive culling.
- **Albums View & Smart Albums (`src/ui/albums_view.py`, `src/ui/smart_album_dialog.py`, `src/db/repository.py`):**
  - Added `AlbumsView`, `My Albums` & `Smart Albums` in Left Navigation, `SmartAlbumDialog` 17-dimension boolean rule builder, `camera_make`/`camera_model` EXIF indexing, and custom album covers.
- **Contextual World Map Ribbon, Native Windows Framing & People Suggestions Fixes:**
  - Contextual Map ribbon tab, native Win32/DWM Aero Snap + drop shadow, and People View inline suggestion inspection fixes.

</details>

---

## Essentials Photo Gallery v0.11.0

This release upgrades Depth & Light with one-click subject cutouts, adds new group navigation tools, expands modern image format support, and introduces a simple `F12` fullscreen mode alongside refinements to Fluent styling and Map View.

### Highlights

- **Depth & Light & Subject Cutout Tools:** Added 1-click **Copy Subject** and **Remove Background** (to transparent PNG) with interactive **Boundary shift**, **Boundary feather**, and live mask preview, plus an atmospheric 3D haze/mist engine alongside Portrait Bokeh and 3D Depth Relighting.

![Depth and Light subject cutout and bokeh controls](docs/images/release-0.11.0/depth-light-cutout.jpg)

- **New Group Tools & Scroll Indicator:** Scrolling through large libraries now displays a floating group & date indicator badge (`Group` / `Item` timestamp), and right-clicking a group header offers quick **Collapse Group**, **Collapse all groups**, and **Select All Group Items** actions.

![Floating group scroll indicator badge](docs/images/release-0.11.0/group-scroll-indicator.png)

- **Extended Image Format Support:** Added native viewing and thumbnail generation for `AVIF`, `WebP`, `HEIC`/`HEIF`, and additional camera RAW formats.
- **Static Slideshow (`F12`):** Added a static fullscreen slideshow mode (`F12`) that works as a clean, distraction-free full-screen viewer alongside the animated pan-and-zoom slideshow.

### Other Notable Improvements

- **Fluent Style & Map View Refinements:** Further polish to Fluent icons, Ribbon controls, and theme switching, plus smoother flicker-free Map View zooming, reliable offline tile caching, and cluster pin navigation.
- **Filtering, Faces & Lighter Packaging:** Added Landscape/Portrait orientation filtering, a full-library Face Rescan option, Spot Fix / AI Object Eraser improvements, and removed `scipy` and `scikit-image` dependencies for a smaller installer and faster startup.

<details>
<summary>Full Technical Changelog</summary>

- **Depth & Light & Cutout Tools:** Added 1-click Subject Cutout (`Copy Subject` & `Remove Background` to transparent PNG), interactive mask boundary shift/feather with live preview, and an atmospheric 3D haze engine (optical bloom, horizon layering, soft-knee veiling).
- **Spot Fix & Inpainting:** Integrated AI Object Eraser (LaMa inpainting) alongside smart healing and red-eye correction.
- **Next-Gen Image Format Support:** Native viewing and thumbnail support for `AVIF`, `WebP`, `HEIC`/`HEIF`, and extended RAW formats.
- **Map View Refinements:** Smooth zooming without flicker, reliable offline tile caching, cluster pin navigation, and seamless view switching.
- **Face Detection:** Added full-library Rescan option, improved face thumbnail caching, and grouping stability.
- **Navigation & Filtering:** Added Orientation filter (`Landscape` / `Portrait`), persistent selection highlights across background refreshes, and smooth drag-and-drop file organization.
- **Static Slideshow (`F12`):** Added a static fullscreen presentation mode alongside animated pan-and-zoom.
- **Fluent Style & UI Themes:** Updated Fluent icons, refined Ribbon controls, and improved theme switching.
- **Lightweight Distribution:** Removed `scipy` and `scikit-image` dependencies to reduce installer and disk size while improving startup time.
- **Groups:** Added floating group scroll indicator and Group Context Menu options (`Collapse Group`, `Collapse all groups`, `Select All Group Items`).
- **Performance & Packaging:** 60 FPS interactive slider scrubbing for Fine Tune controls, synchronized `Ctrl + wheel` zoom, and PyInstaller ONNX model bundling and resolution fixes.

</details>

---

## Essentials Photo Gallery v0.10.0

v0.10.0 brings a major overhaul to the World Map view, introduces the offline **Places** browser in the navigation pane, and adds a new **Fluent** theme option for Windows 11.

### Highlights

- **World Map Overhaul:** Rebuilt the map experience with multiple map styles (`Clean (Light)`, `Street (OSM)`, `Satellite`, `Carto Dark`, and `Stamen Terrain`), clustered photo pins with thumbnail preview bubbles, and responsive zoom.

![World Map view with clustered photo pins](docs/images/release-0.10.0/world-map-clusters.jpg)

- **Places & Offline Reverse Geotagging:** Added an offline world gazetteer covering 25,000+ cities and regions and a **Places** tree (`Country / State / City`) in the Left Navigation pane so you can browse your library by where photos were taken.

![Places hierarchy in the Navigation pane](docs/images/release-0.10.0/places-nav-filter.jpg)

- **New Fluent UI Option & Title Bar QAT:** Added a modern Windows 11 **Fluent** light theme and icon style option alongside Classic Aero and Dark modes, plus a Quick Access Toolbar (`Back`, `Forward`, `Undo`, `Redo`) integrated directly into the title bar.

![Fluent UI ribbon icons and title bar Quick Access Toolbar](docs/images/release-0.10.0/fluent-ribbon-icons.png)

### Other Notable Improvements

- **Batch People Tagging & Face Health:** Added `Review Outliers`, `Missing Face Boxes` auditing, and XMP face region recovery directly from original files on disk, alongside a dedicated Batch People Tagging ribbon.
- **RAW, Video & Navigation Polish:** Expanded camera RAW decoding (`DNG`, `CR2`, `CR3`, `NEF`, `ARW`, `RW2`, `ORF`, `PEF`), video thumbnailing/metadata (`MP4`, `MOV`, `WMV`, `AVI`, `MKV`, `M4V`), and back/forward history navigation across views.

<details>
<summary>Full Technical Changelog</summary>

- **Places and Offline Reverse Geotagging:** Offline world gazetteer with 25,000+ cities and regions; Places tree added to the Left Navigation dock (`Country / State / City` hierarchy).
- **World Map View Overhaul:** Multiple map styles supported (`OpenStreetMap Standard`, `Carto Light`, `Carto Dark`, `Satellite/Aerial`, `Stamen Terrain`), clustered photo pins with preview thumbnail bubbles, responsive zoom, and updated map view UI.
- **Batch People Tagging and Face Health:** `Review Outliers` mode (comparing face embeddings against person cluster centroids), `Missing Face Boxes` mode, XMP face region metadata recovery, Batch People Tagging Ribbon, and cleaned up Face Recognition Options dialog.
- **Modern Fluent Theme and Title Bar QAT:** Added Fluent (Windows 11) light theme alongside Classic Aero and Dark modes, and integrated Quick Access Toolbar (QAT) into the custom title bar header (defaults to `Back`, `Forward`, `Undo`, `Redo`).
- **Media Pipeline and RAW Support:** Expanded camera RAW decoding (`DNG`, `CR2`, `CR3`, `NEF`, `ARW`, `RW2`, `ORF`, `PEF`), thumbnail generation and metadata reading for video files (`MP4`, `MOV`, `WMV`, `AVI`, `MKV`, `M4V`), and automatic EXIF orientation normalization and color profile preservation.
- **Navigation and Interface Fixes:** Fixed back/forward history navigation across grid, single viewer, map, and batch tagging views; improved docking pane auto-hide and restore consistency; corrected dropdown border overlap in Quick Find People; fixed Gallery arrow key navigation.

</details>

---

## Essentials Photo Gallery v0.9.0 (Beta)

The first public release of Essentials Photo Gallery — a modern, 64-bit continuation recreating the classic Windows Live Photo Gallery (WLPG) experience while adding large-library performance, updated facial recognition, and Dark Mode.

> **Important (Development Beta):** This project is in active development. File write-back is turned off by default, and we recommend leaving it turned off when using existing photo libraries so tag and metadata updates stay in the local database rather than modifying original files. Always keep backups of important photos.

### Highlights

- **Classic WLPG Ribbon, Thumbnail Grid & Single Image View:** Recreates the familiar WLPG Ribbon (`Home`, `Edit`, `Find`, `Create`, `View`), Left Navigation pane, Right Info/Tagging pane, fast thumbnail grid browsing, and dedicated single-image viewer.

![Classic WLPG thumbnail grid view](docs/images/release-0.9.0/thumbnail-grid-view.jpg)

![Single image view in Light mode](docs/images/release-0.9.0/single-view-light.jpg)

- **WLPG Hierarchical Tagging:** Nested descriptive tags, star ratings, flags, captions, and fast multi-tag filtering.
- **64-Bit Large-Library Architecture:** Eliminates 32-bit out-of-memory crashes and stays responsive across 500,000+ photo libraries.
- **Updated Facial Recognition & People View:** Local SCRFD + ArcFace (ONNX) face detection, a dedicated **People** view (`Named People` & `People to Name`), face crops view, and batch confirmation.

![People view with Named People and People to Name](docs/images/release-0.9.0/people-view.jpg)

- **Dark Mode:** Full Light and Dark theme support across the Ribbon, navigation panes, grid, and single-image viewer.

![Single image view in Dark mode](docs/images/release-0.9.0/single-view-dark.jpg)

### Other Notable Improvements

- **Early Preview Tools:** Includes initial work-in-progress versions of Portrait blur & relighting, interactive Markup, Duplicate & burst photo finder, creation tools, and Map view.
