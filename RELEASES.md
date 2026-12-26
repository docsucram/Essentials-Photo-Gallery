# Essentials Photo Gallery - Releases

Release history matching the published GitHub Releases (`EssentialsPhotoGallery_Setup_x64.exe`).

---

## Essentials Photo Gallery v0.46.0

Happy Holidays, as the year wraps up, **v0.46.0** brings a major **Year in Review** overhaul - complete with an in-app animated story player, optional background music, and shareable video (`.mp4`) and interactive browser story (`.html`) exports so you can relive and share your favourite moments of the year. Alongside that, this release makes portable and external-drive libraries feel effortless with automatic drive-letter reconnection, true offline browsing, calmer handling of large folder changes, one-click resized clipboard copies, and `.zip` archive exports.

### What's New

- **Year in Review Visual Overhaul & New Themes:** Bundled bold geometric typography, **Vibrant Recap** (default) and **Nocturne Aura** dark-aurora multi-mood palettes alongside the four classic palettes, choose-your-year start screen (**Build Recap** / **Browse Slides Only**), fanned photo-stack cover, frameless **Core Memories** with clover date badges, **Your Favourites** wall, **#2 & #1 Person Spotlights** ahead of the flush **Main Cast** podium, tilted **Selfies & Close-Ups**, **Most Captured Subject** & **Favourite Things to Capture**, glowing **24-hour Photo Clock**, gradient monthly rhythm bars with streak dots, floating **Summary Card**, and narrative headlines.
- **In-App Animated Story Player & Background Music:** Plays your animated recap directly inside the app by default (**Animated Story | Edit Slides** toggle + one-click **Fullscreen**), with optional local **Background Music…** (MP3, WAV, M4A, OGG, or FLAC), mute control, instant track switching, **Swap Photos** per slide, and **View in Gallery** to jump straight to any slide's photos.
- **Shareable Video (`.mp4`) & Interactive Story (`.html`) Exports:** Export animated recap videos (with smooth blurred transitions, progress bar, and optional background music baked in) or self-contained offline `.html` browser stories (with an ambient mood backdrop and Replay screen), backed by smart **Videos** / **Music** / **Pictures** folder memory and a completion prompt (**Watch Video**, **Open in Browser**, **Show in Folder**).
- **Single Non-Blocking Offline Folder Banner:** Replaced stacked missing-folder popups at startup with one compact, dismissible banner summarizing all offline drives or folders, with quick **Locate Folder…**, **Folder Manager…**, and **Don't notify for these folders** controls.
- **External Move & Rename Preservation:** Moving photos between watched folders or renaming them in File Explorer now preserves their ratings, flags, favourites, tags, albums, edit recipes, and cached thumbnails without marking unchanged files dirty.
- **Mass-Disappearance Safety Brake:** When a folder suddenly loses 50 or more items and at least 80% of its photos while remaining on disk (such as an empty network mount or interrupted cloud sync), items are marked offline for review instead of deleted, and automatically restored if the files return.
- **Smart Portable Drive Reconnection:** Remembers the drive identity behind monitored folders so reconnecting a USB drive or SD card under a different drive letter (for example, `E:` to `F:`) automatically relinks your folders, preserves all catalog data, and releases handles cleanly when safely ejecting.
- **True Offline Browsing:** Browse cached previews of disconnected photos in Single Image View and Quick Preview (with editing/save actions safely paused while ratings, flags, favourites, tags, albums, and Basket stay active), see clear `(Offline)` markers in the left sidebar, and right-click offline folders to **Locate Folder…**.
- **Copy Resized Photo to Clipboard:** Quickly share a single photo with **`Ctrl+Shift+Alt+C`** or **Export ▸ Copy resized to clipboard**—automatically rotates to match camera orientation, scales down large images without enlarging smaller ones, and strips metadata.
- **Export to `.zip` Archive:** Choose **Export ▸ Export to .zip…** (or check **Package into a .zip archive** in **Export**) to bundle resized, renamed, and privacy-stripped photos directly into a single `.zip` archive without overwriting existing archives.
- **Check for Updates on Every Startup:** Added **Every startup** to **Options ▸ General ▸ Frequency** alongside daily, weekly, and monthly update checks.
- **Cleaner Create Studio Inspector & Stage:** Simplified Create Studio inspector panels by replacing nested bordered boxes with clean hairline section dividers, a borderless slide checklist, a segmented aspect-ratio toggle, and a frameless preview stage with a soft shadow across all four themes.

### Improvements & Fixes

- **Year in Review Stack Heads & Pre-1970 Photos:** Included RAW+JPEG and burst stack cover photos and valid pre-1970 historic photos in **Year in Review** year lists and **All Time** recaps.
- **Calmer Large Copy-Burst Syncing:** Shows a quiet live counter in the status bar while large Explorer copies or cloud syncs are in progress, coalescing refreshes to avoid repeated grid reloads during sustained transfers.
- **Offline Write-Back Isolation:** Keeps pending metadata edits queued safely in the catalog while a folder is offline or missing—without error alerts or retry churn—and writes them to files once the drive reconnects.
- **Reliable Video Mouse-Wheel Volume:** Scrolling the mouse wheel over the video surface, transport bar, or seek slider now adjusts volume consistently (including smooth high-resolution scrolling, auto-unmuting on scroll-up, and a brief on-screen volume indicator).
- **Dark-Theme Video Transport & Status-Bar Fixes:** Fixed the video transport bar and status-bar background-task indicator so they adapt cleanly across Dark Studio and Dark Modern themes instead of falling back to light colors.
- **Cloud-Only File Guards & Background Stability:** Skipped cloud-only placeholders safely during batch paste edits, single-photo OCR rescans, and copy operations so OneDrive files are not downloaded unexpectedly, and hardened background worker shutdown and database connection cleanup.

<details>
<summary>Full Technical Changelog</summary>

- **Non-Blocking Library Status Banners (`src/ui/library_status_banners.py`, `src/ui/main_window.py`):**
  - Added `LibraryAlertBanner` styled with `ThemeTokens` across `wlpg_aero`, `modern`, `dark`, and `dark_modern` (zero `src.ui.main_window` imports), plus `QSettings` helpers under `"offline/quiet_root_paths"` to silence intentional offline drives.
  - Replaced the per-root `QMessageBox` loop in `MainWindow._on_missing_root_folders_detected()` with a lazy-mounted top banner toolbar and wired **Review Offline / Missing** to `activate_builtin_smart_album(self, "maintenance:offline_missing")`.
- **External Move Pairing & Mass-Disappearance Brake (`src/workers/folder_watcher.py`):**
  - Added deterministic 1-to-1 cross-folder move pairing (Pass A: unique `(filename.lower(), size)` with `|Δmtime| <= 2`) and strict intra-folder rename pairing (Pass B: unique `(size, ext)` with `size > 0`, `|Δmtime| <= 2`) skipping temp files (`__epg_*` / `*.tmp`) and cloud-only entries, guarding `UNIQUE(folder_id, filename)` collisions, preserving `metadata_dirty`, and calling `sync_backup_after_move_or_rename()` when applicable.
  - Added `mass_missing_detected = Signal(list)` and chunked `is_missing = 1` marking when `>= 50` items and `>= 80%` of active rows disappear from an existing folder, restoring `is_missing = 0` when files reappear.
- **Copy-Burst Coalescing (`src/ui/main_window.py`):**
  - Updated `_on_folder_watcher_delta()` / `_flush_folder_watcher_delta()` to display a live status-bar counter, reset a 2.5 s settle timer, and enforce a 10 s max-wait ceiling during sustained bursts (preserving fast deterministic timing under `PYTEST_CURRENT_TEST`).
- **Offline Write-Back Isolation (`src/db/connection.py`, `src/workers/xmp_sync_worker.py`):**
  - Joined `folders` and required `COALESCE(m.is_missing, 0) = 0` and `COALESCE(f.volume_offline, 0) = 0` in `fetch_writable_dirty_media_ids()` and `count_writable_dirty_media()`, and skipped non-writable dirty cleanup for offline/missing rows.
  - Guarded `_sync_single_media_item()` and `_AsyncFlushWorker.run()` against `is_missing = 1` / `volume_offline = 1` rows returning cleanly with `metadata_dirty` preserved.
- **Portable Drive Identity, Live Plug-In / Eject & Auto-Relink (`src/utils/volume_identity.py`, `db/schema.sql`, `src/db/connection.py`, `src/db/folder_tree_ops.py`, `src/db/repository.py`, `src/workers/folder_watcher.py`, `src/ui/win32_frame.py`, `src/ui/portable_drive_controller.py`, `src/ui/main_window.py`):**
  - Added Qt-free/cv2-free `src/utils/volume_identity.py` (`VolumeInfo`, `get_volume_info_for_path()`, `list_mounted_volumes()`, `resolve_relocated_volume_path()`, `unitmask_to_drive_letters()`, `parse_dev_broadcast_volume_drives()`) with `SEM_FAILCRITICALERRORS` protection.
  - Added nullable `volume_guid`, `volume_serial`, and `volume_label` columns to `folders` in `db/schema.sql` and idempotent migration in `DualDatabaseEngine._migrate_catalog_schema()`; exposed `stamp_folder_volume_identity()` and `auto_relink_offline_roots_by_volume()` in `folder_tree_ops.py` and `CatalogRepository`.
  - Wired `StartupReconciliationWorker` to auto-relink shifted drive letters before flagging offline roots and emit `volumes_reconnected = Signal(list)`.
  - Extended `WM_DEVICECHANGE` in `src/ui/win32_frame.py` (`0x8000`, `0x8001`, `0x8003`, `0x8004`) dispatching to `src/ui/portable_drive_controller.py` to release watcher/video handles synchronously on eject, mark removed drives offline without modals, and run debounced off-thread auto-relink on arrival.
- **True Offline Browsing UX (`src/ui/media_viewer.py`, `src/ui/ribbon_toolbar.py`, `src/ui/quick_preview_dialog.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window.py`, `src/ui/main_window_wiring.py`):**
  - Added `SingleMediaViewer.load_offline_preview()` with a `ThemeTokens`-styled top-center pill, `RibbonToolbar.set_offline_viewer_mode()` to disable disk-dependent actions while keeping catalog actions enabled, and `QuickPreviewDialog` offline fallback badge.
  - Added `(Offline)` display suffix, theme warning foreground, and tooltip on offline folders in `LeftNavigationDock` (preserving `_OLD_PATH_ROLE` / `_OLD_NAME_ROLE`) plus a context-menu **Locate Folder…** action emitting `folder_locate_requested`.
- **Copy Resized to Clipboard & Export to `.zip` (`src/core/export_presets.py`, `src/ui/export_dialog.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/image_basket.py`, `src/ui/main_window.py`, `src/ui/main_window_wiring.py`, `src/ui/shortcuts_dialog.py`):**
  - Added `copy_resized_image_to_clipboard()` (EXIF-transposed, sRGB, Lanczos downscale with no upscale, cloud-only safe, metadata-stripped standalone `QImage`) reading `export/clipboard_max_dim` (default `1920`, clamped `256..4096`), `copy_selection_resized_to_clipboard()`, `MainWindow.copy_resized_to_clipboard()`, `Ctrl+Shift+Alt+C` (`WindowShortcut`), and `SHORTCUT_CATALOG` entry.
  - Extended `ExportPreset` backward-compatibly with `zip_output: bool = False`, added `chk_zip_output` and `txt_zip_name` to `ResizePhotoDialog` (`zip_output: bool | None = None`), and added `_export_batch_with_optional_zip()` staging inside a temp dir with atomic `os.replace()` packaging (`ZIP_STORED` for JPEG/WebP, `ZIP_DEFLATED` for PNG/others), `_2.zip` auto-suffixing, and `finally:` cleanup.
  - Extended `populate_export_menu()` with optional `on_export_zip`, `on_copy_resized`, and `copy_resized_enabled` inside `Export ▸` across Grid View, Single Image View, and `ImageBasketWidget` (skipping `scan_folder()` for `.zip` outputs).
- **Video Mouse-Wheel Volume & HUD (`src/ui/video_playback_helper.py`, `src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`):**
  - Added `wheel_scrolled = Signal(int, int)` and `ChildAdded` event-filter forwarding on `BoundedVideoWidget`, `install_video_wheel_filters()` across video container/widget/transport/seek/volume controls, and `adjust_video_volume_by_wheel()` with fractional delta accumulation, auto-unmute on scroll-up, `video/volume` persistence, and a `ThemeTokens`-styled `VideoVolumeHud` pill (`WA_TransparentForMouseEvents`, 1100 ms auto-hide).
- **Year in Review Storytelling, Exports & Create Studio Chrome (`src/core/year_in_review.py`, `src/core/year_in_review_copy.py`, `src/imaging/year_in_review_visuals.py`, `src/imaging/year_in_review_renderer.py`, `src/imaging/year_in_review_motion.py`, `src/imaging/year_in_review_video.py`, `src/imaging/year_in_review_html.py`, `src/ui/create_studio/shared_widgets.py`, `src/ui/create_studio/year_in_review_workers.py`, `src/ui/create_studio/year_in_review_workspace.py`, `src/ui/secondary_view_factory.py`, `assets/fonts/Outfit.ttf`):**
  - Fixed stack-head visibility (`stack_parent_id IS NULL OR stack_parent_id = m.id`) and negative pre-1970 Unix timestamp handling (`1900 <= year <= 2100` via `safe_fromtimestamp()`) across `get_available_review_years()` and `build_year_in_review()`.
  - Extended `YearInReviewReport` with 24-hour histogram stats (`hourly_counts`, `peak_hour`, `late_night_count`), `core_memories` (`CoreMemoryStat` with date-prefix stripping, generic-folder filtering, caption/folder/tag/season fallback titles, gentle capitalization for all-lowercase titles, and 10-day spacing), `favourites_count` / `favourites_media_ids` (flagged or `rating >= 4` keepers), `top_person_spotlight_ids` & `second_person_spotlight_ids` (reordered in `_SLIDE_ORDER` to appear before the `people` podium), `top_subject_spotlight_ids`, `cover_media_ids`, `PersonStat.sample_media_id`, deduplicated `top_colours` sample assignment, `top_subjects` (`SubjectStat` via zero-model-load cached `SemanticVectorRepository` matmul), `selfies` (`SelfieStat`), `slide_candidate_pools` (including face boxes for swap candidates), `build_report_with_slide_overrides()`, `slide_supports_photo_swap()`, `resolve_slide_gallery_target()`, subject-aware archetype branches, and privacy redaction in `build_slide_specs()`.
  - Added Qt-free/cv2-free `src/core/year_in_review_copy.py` providing deterministic narrative copy (`rhythm_narrative`, `photo_clock_narrative`, `selfies_narrative`, `camera_narrative`, and privacy-safe `camera_signoff_note`).
  - Bundled SIL OFL variable font `assets/fonts/Outfit.ttf` (with `OFL.txt` and Windows font fallback), added Qt-free `src/imaging/year_in_review_visuals.py` (`VIBRANT_SLIDE_MOODS`, `NOCTURNE_SLIDE_MOODS`, peripheral aurora + deterministic NumPy film grain, 4-lobe clover date badges, vertical gradient bars, streak dot chains, localized text shadows, and swatch luminance contrast), extracted `render_review_slide_backdrop()` and shared `_masonry_rects()` in `year_in_review_renderer.py`, and upgraded `REVIEW_PALETTES` with `"vibrant_recap"` and `"nocturne_aura"` (preserving all 4 classic palettes).
  - Rebuilt `cover`, `people` (flush zero-gap podium columns with borderless portraits and rotated counts on `4:5`/`9:16`), `core_memories` (frameless hero photo + 4-lobe clover badge), `favourites`, `person_spotlight`, `person_spotlight_2`, and `subject_spotlight` (full-bleed 4/5/6-photo 2 px masonry with sliced accent typography), `selfies` (single cohesive pastel/mood gutter + shadowed white type), `rhythm` (frameless gradient monthly bars + heatmap + streak dots), `photo_clock` (24-hour glowing peak silhouette + weekday spark bars), `colour_palette` (Pantone-style split cards), `places_trips` (photo-first trip hero cards + furthest pill), `top_subjects`, and `summary_card` (floating Wrapped-style 2×2 poster + camera sign-off) across `16:9`, `4:5`, and `9:16`.
  - Added Qt-free/cv2-free `src/imaging/year_in_review_motion.py` (`MotionLayer`, `SlideScene`, `build_slide_scene()`) delivering declarative per-element RGBA choreography (`cover`, `people`, `core_memories`, `selfies`, `rhythm`, `photo_clock`, `person_spotlight`, `person_spotlight_2`, `subject_spotlight` via shared `_masonry_rects()`, plus exact layout-aligned card choreography for `favourites` and remaining slides and a damped shake on `personality`) shared by both `.mp4` and `.html` exporters.
  - Upgraded Qt-free `src/imaging/year_in_review_video.py` (function-local `cv2`, sub-pixel `cv2.warpAffine` camera push and sprite transforms, ROI-clamped vectorized alpha compositor, opening/closing fades, segmented progress bar, blurred outgoing-to-backdrop linear-light gamma-2.2 cross-fades via `linear_light_crossfade()`, FFmpeg `libx264` + optional looped AAC audio mux with automatic `cv2.VideoWriter` fallback, atomic temp `.mp4` replacement and cleanup on cancel/error) and Qt-free/cv2-free `src/imaging/year_in_review_html.py` (self-contained single-canvas 60 FPS offline HTML5 story player with `HTML_PREVIEW_MAX_DIM` at 1280×720 / `preview` / `embedded` modes, one opaque `<canvas id="storyCanvas">` `{ alpha: false }` mirroring `year_in_review_video.py` choreography — `rise_mask`, `grow_up`, `pop_spring`, `fan_card`, `slide_*`, `wipe_right`, `fade`, unified camera push + `shakeAtMs` punch, straddling incoming-backdrop transitions, and opening/closing cinema fades — pre-decoded in-memory images, static GPU ambient radial-gradient backdrop, `transform: scaleX()` progress bar, end-of-story Replay overlay with audio fade-out, optional looping `<audio id="bgm">` via `file://` URI when embedded or base64 data URI up to 15 MB when standalone with `#btnMute` and autoplay-unlock fallback, always-visible `#btnFs` with `__EPG_ENTER_FS__`/`__EPG_EXIT_FS__` embedded bridge and `#fs=1` hash support, touch swipe, keyboard shortcuts, `window.__epgStory` host bridge with `togglePause`/`toggleMute`/`stopAudio`, and atomic temp-file writes).
  - Flattened `StudioCardGroup` and `build_studio_panel_qss()` in `src/ui/create_studio/shared_widgets.py` (hairline bottom dividers with `show_divider=False` support, borderless `QListWidget`, `QFrame#StudioSegmentedBar` segmented toggle styling, flat ghost `CreateStudioZoomBar` buttons) across all 6 Create Studio workspaces and all 4 themes.
  - Added custom `"export_html_story"` vector icon across `wlpg_aero` (`src/ui/wlpg_icons.py`), `fluent`, and `minimal` (`src/ui/icon_provider.py`). Added `src/ui/create_studio/year_in_review_story_player.py` (`YearInReviewStoryPlayer` native double-buffered Qt 60 FPS `QPainter` compositor mirroring `year_in_review_video.py` choreography with zero Chromium/D3D11 tile tearing, shared `QPixmap` settled-frame cache, clickable bottom segmented progress bar, floating auto-hide HUD, Replay overlay, and lazy `PySide6.QtMultimedia` looping audio with instant hot-swap and full Windows handle release; plus `YearInReviewFullscreenStoryDialog` reusing shared `QPixmap`s for instant fullscreen launch). Extracted Year in Review background `QRunnable` workers (incl. `_YearsOnlyWorker`, `_LiveStoryPreviewWorker` emitting owned `QImage` scene dicts, `_SlideHtmlExportWorker` with optional `music_path`, and optional `music_path` on `_SlideVideoExportWorker`), `_style_progress_dialog()`, and `_ExportCompleteDialog` (primary open action + Windows Explorer `/select,` **Show in Folder**) into `src/ui/create_studio/year_in_review_workers.py` with `close_thread_connections()` in `finally:`. Added `auto_start` year-picker start stage (`Build Recap` / `Browse Slides Only`), top `Animated Story | Edit Slides` segmented mode switcher (`QStackedWidget`) with adjacent **Fullscreen** button, zero-rebuild music hot-swapping, `Enter`/`F`/`Space`/`M`/arrow keyboard handling, `_default_export_dir()` / `_remember_export_dir()` (`QSettings` + `QStandardPaths` `MoviesLocation` / `MusicLocation` / `PicturesLocation`), frameless drop-shadow preview stage with circular ghost nav arrows and borderless inactive filmstrip tiles, **Export Story (`.html`)…**, renamed **Background Music…** control (with clear button), upgraded `YearInReviewSlideshowDialog` fallback with clickable segmented progress bar, 33 ms Ken Burns tick timer, left-25%/right-75% click stepping, and lazy `PySide6.QtMultimedia` looping playback, and wired **View in Gallery** inside `secondary_view_factory.py` with zero edits to `main_window.py`.
- **Update Check Frequency (`src/version.py`, `src/ui/dialogs.py`):**
  - Added `"startup": 0` to `UPDATE_FREQUENCY_SECONDS`, updated `should_run_auto_update_check()` to bypass the cooldown when `effective_cooldown <= 0`, and added **Every startup** (`"startup"`) as the first option in `AppSettingsDialog.cmb_update_frequency` (keeping `"weekly"` as the default fallback).
- **Main Window & Viewer Modularization, Thread Safety & Theme Fixes (`src/ui/main_window.py`, `src/ui/main_window_workers_controller.py`, `src/ui/main_window_settings_controller.py`, `src/ui/main_window_file_ops.py`, `src/ui/media_viewer.py`, `src/ui/viewer_event_handler.py`, `src/ui/viewer_crop_controller.py`, `src/ui/viewer_depth_light_controller.py`, `src/ui/viewer_save_helper.py`, `src/ui/media_viewer_theme.py`, and existing `main_window` / `viewer` helpers):**
  - Extracted worker/scan/monitor orchestration (`main_window_workers_controller.py`), settings/maintenance/Find Similar (`main_window_settings_controller.py`), and file mutation/export/print operations (`main_window_file_ops.py`) from `main_window.py`, and consolidated scope/nav, app state, geotagging, quick-edit previews, external open, secondary view openers, and portable-drive handlers into existing helpers while preserving delegating methods on `PhotoGalleryMainWindow` with zero circular imports and zero cold-boot regressions.
  - Extracted event/context-menu handling (`viewer_event_handler.py`), crop/perspective/AI-expand (`viewer_crop_controller.py`), and Depth & Light / virtual-light gizmo / cutout / region-brush (`viewer_depth_light_controller.py`) from `media_viewer.py`, consolidated video controls, theme/HUD helpers, and remaining face-tagging handlers into existing helpers, moved `RecipeUndoCommand` / `_AlphaCutoutUndoCommand` into `viewer_save_helper.py`, and removed the hidden legacy `fix_pane` drawer (tracking revert state via `viewer.can_revert`) and unused imports.
  - Moved stranded `video_transport_qss` styling back into `SingleMediaViewer.set_dark_mode()`, replaced hardcoded light-Aero colors in the worker monitor and floating crop/retouch toolbars with `ThemeTokens`, guarded lazy `media_viewer` property accesses against accidental eager instantiation, added `is_cloud_only_file()` guards on batch paste, OCR rescan, and copy paths, and standardized `setAutoDelete(False)`, `QueuedConnection` (preserving `AutoConnection` for blocking scans), `close_thread_connections()`, and `RuntimeError` guards across background workers and event filters.

</details>

---

## Essentials Photo Gallery v0.45.0

**Essentials Photo Gallery 0.45.0** introduces an **Image Basket** for temporary cross-folder shortlists, a unified naming engine shared by **Batch Rename (`F2`)** and **Export…**, and **Smart Search** leaf folder matching, alongside faster startup from lazy contextual ribbon tabs and background Library Maintenance sidebar counts.

### What's New

- **Image Basket (Cross-Folder Holding Tray):** Add photos from any folder, album, or search view into a temporary bottom tray using **`Shift+B`** or the **Add to Basket** context menu (with a subtle top-left `B` badge on collected thumbnails). Drag photos directly into the strip, double-click any tile to browse the shortlist in Single Image View, collapse the tray to a **`Basket (N) ▴`** pull-tab, and run **Compare**, **Create ▸** (**Collage**, **Panorama**, **Photo Fuse**, **Slide show**), **Export ▸**, **Save as Album…**, or **Batch Rename…** without losing your current view or selection.
- **Unified Filename Template & Naming Engine:** Added a shared naming engine powering both **Batch Rename (`F2`)** and **Export…** with categorized metadata tokens (**File & Sequence**, **Date & Time**, **Camera & EXIF**, and **Location & Context**), smart empty-token separator cleanup, **Find & Replace** (with case-sensitive and regex toggles), **Case** (including extension case), **Spaces**, and **Insert / Remove / Trim** controls.
- **Revamped Batch Rename Dialog (`F2`):** Reorganized into a two-column layout with a preset bar (**Save…** / **Delete** plus six built-in presets), **`+ Insert Metadata ▾`** picker, always-visible **Quick Clean-Up** card, collapsible **Advanced (Insert, Remove & Trim)** drawer, and a live preview table with collision and Windows filename validation across all four themes.
- **Shared Custom Naming in Export:** Extended **Export…** and saved export presets with the categorized **`+ Insert ▾`** metadata token menu plus inline **Case**, **Spaces**, and **Find → Replace** controls when **File name:** is set to **Custom…**.
- **Smart Search Folder Matching:** Search directly by leaf folder name using `folder:<name>` (including quoted multi-word names, `NOT folder:` / `-folder:`, and `folder:A OR folder:B`) or by typing distinctive folder names—including date-prefixed event folders like `2026_03 Claremont Gardens`—while matching only photos directly inside that folder and automatically bypassing **Hide Docs & Screenshots** when searching `folder:Screenshots` or similar folders.

### Improvements & Fixes

- **Batch Rename Backup & Theme Reliability:** Synced centralized `Original Images` vault backup references alongside `.xmp` and `.OriginalFiles/` companions during batch renames, replaced numeric spin boxes with clean integer text fields to avoid arrow rendering glitches, and applied full four-theme styling with dark titlebars and themed dropdown arrows across Batch Rename and Export.
- **Contextual Ribbon Theme Switching Fixes:** Applied the active theme immediately when opening the Map, Duplicates, Crop, and Markup tabs for the first time, and updated Crop and Markup controls cleanly when switching from dark themes to Modern light mode.
- **Add-on Download Prompt & Thread Cleanup Fixes:** Restored the background download flow in the Subjects & Semantic Search add-on prompt, hardened background worker lifecycle and queued UI signal delivery, and guarded viewer teardown against late events.
- **Undated Photo Date Guard:** Stopped falling back to metadata-edit timestamps as a capture date so tagging or rating a genuinely undated photo does not turn today's date into its Date Taken on reload or rescan.
- **Offline Drives, Maintenance Counts & Cyclic Batch Rename Safety:** Marked disconnected root folders offline at startup without deleting catalog entries and restored them automatically when reconnected at the original path, excluded offline folders from the five non-offline Library Maintenance views so grid results match displayed counts, and ensured cyclic batch renames (such as swapping A and B) with sidecars or backups succeed cleanly or roll back intact on disk errors.
- **Faster Startup & Lower Initial Work:** Delayed building contextual ribbon tabs (Map, Compare, Duplicates, Batch People Tagging, Create Studio, Markup, and Crop) until you open each mode, deferred optional export, folder manager, and slideshow preview imports until needed, skipped duplicate album/theme work during launch, and moved Library Maintenance sidebar count calculation to the background.

<details>
<summary>Full Technical Changelog</summary>

- **Image Basket (`src/ui/image_basket.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`, `src/ui/main_window_wiring.py`, `src/ui/shortcuts_dialog.py`):**
  - Added Page 2 host (`page_basket`, `basket_layout`, `set_basket_widget()`, `set_basket_mode()`) to `BottomFilmstripDock` without affecting Pages 0/1 and forwarding `apply_theme_mode()`.
  - Added lazy-loaded `src/ui/image_basket.py` (zero `main_window` imports, zero cold-boot imports) with `_BasketItemDelegate`, `_BasketListView` (hover `×` remove, middle-click remove, drag-in MIME/URL drop), `ImageBasketWidget`, and `ImageBasketController` (ordered deduplicated IDs, floating `Basket (N) ▴` pull-tab, view-transition yielding/restoring, private/deleted pruning, and `ThemeTokens` + `menu_stylesheet()` styling).
  - Wired top-left Grid Basket badge, Grid/Viewer `Add to Basket` / `Remove from Basket` context actions, `Shift+B` shortcut, `SHORTCUT_CATALOG` entry, and optional `media_ids` parameters on Compare/Create/Export/Batch Rename entry points.
- **Unified Naming Engine & Preset Store (`src/core/filename_template.py`, `src/ui/filename_template_widget.py`):**
  - Added Qt-free/cv2-free `src/core/filename_template.py` defining immutable `NamingRuleSet`, `RenamePreset`, categorized `METADATA_TOKEN_GROUPS` (using `safe_fromtimestamp()` for pre-1970 timestamps), smart empty-token separator collapsing, deterministic transform pipeline (template → find/replace → insert → remove → trim → spaces → case → Windows validation), `BUILTIN_RENAME_PRESETS`, and atomic `rename_presets.json` persistence.
  - Added `src/ui/filename_template_widget.py` with `ThemeTokens`-styled `build_metadata_token_menu()`, `insert_token_at_cursor()`, and `CompactIntLineEdit`.
- **Batch Rename & Export Integration (`src/ui/batch_rename_dialog.py`, `src/ui/main_window.py`, `src/core/export_presets.py`, `src/ui/export_dialog.py`):**
  - Rebuilt `BatchRenameDialog` with a 2-column layout, preset CRUD, `+ Insert Metadata ▾`, collapsible Advanced drawer, `ThemeTokens` + `build_combobox_qss()` + `scrollbar_qss()` + `apply_windows_dark_titlebar()` + themed `InsertMetaBtn` chevron, full `NamingRuleSet` support in `build_batch_rename_plan()`, and two-phase staging with full rollback (supporting cyclic swaps and companion sidecars/backups) plus `sync_backup_after_move_or_rename()` inside `execute_batch_rename_plan()`.
  - Extended `MainWindow.rename_selection()` to supply catalog EXIF, date, location, dimension, and `original_backup_path` fields.
  - Extended `ExportPreset` backward-compatibly with `naming_case`, `naming_spaces`, `naming_find`, `naming_replace`, `naming_seq_start`, and `naming_seq_digits`; routed `_resolve_export_filename_stem()` through `render_filename_stem()`; added `_fetch_catalog_metadata_map()`, optional `theme_name` parameter, themed `InsertMetaBtn` chevron, queued worker completion signals, and custom naming controls in `ExportDialog` (and `run_quick_export_preset()`).
- **Lazy Contextual Ribbon Tabs (`src/ui/ribbon_context_tabs.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_markup_tab.py`):**
  - Extracted `build_batch_people_tab`, `make_compare_icon`, `build_compare_tab`, `build_duplicates_tab`, `build_map_tab`, `build_create_studio_tab`, and `build_crop_tab` into `src/ui/ribbon_context_tabs.py` (keeping `map_view` and `crop_tool` imports strictly function-local) and initialized all 7 contextual tabs as `None` until requested via `set_active_mode()` / `ensure_contextual_tab()` / `configure_create_studio_tab()`.
  - Added stash-and-replay guards across Map, Duplicates, Batch People, Crop, and Markup sync methods so pre-entry updates preserve state without eagerly building tabs; skipped unbuilt tabs in theme/responsive passes.
  - Populated `_build_slideshow_theme_menu()` preview items lazily on `menu.aboutToShow`, added `embed_scope_bar=False` for `MainWindow`, removed redundant init-time stylesheet passes when `defer_stylesheet=True`, fixed `_flyout.apply_theme(...)` calls in `_apply_aero_stylesheet()` / `_apply_fluent_stylesheet()`, applied active theme to `map_search_box` and pre-assigned `tab_duplicates` on first open in `_finish_contextual_tab()`, and called `_apply_crop_and_markup_theme(False)` in `_apply_fluent_stylesheet()`.
- **Pre-Release Reliability, Threading & Metadata Guard (`src/ui/dialogs.py`, `src/utils/xmp_parser.py`, `src/workers/folder_watcher.py`, `src/db/library_maintenance_ops.py`, `src/ui/async_ui_workers.py`, `src/ui/left_nav_dock.py`, `src/ui/query_interpretation_bar.py`, `src/ui/main_window_commands.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/compare_widgets.py`, `src/ui/media_viewer.py`):**
  - Removed a misplaced duplicate `__getattr__` block inside `prompt_install_semantic_addon()` in `src/ui/dialogs.py` that broke the background download branch and shadowed the module-level lazy export hook.
  - Removed `xmp:MetadataDate` from the `parse_xmp_packet_bytes()` capture-date fallback chain so metadata writes on genuinely undated photos never populate `date_taken` on reload or rescan.
  - Updated `StartupReconciliationWorker` to mark missing root folders and their descendants `volume_offline = 1` (in 500-ID batches) and clear `volume_offline = 0` automatically when previously offline folders reconnect at their original paths.
  - Added `COALESCE(f.volume_offline, 0) = 0` filtering in `get_library_maintenance_summaries()` and matching `NOT EXISTS` offline-folder guards in `build_maintenance_filter_clause()` for all 5 non-offline maintenance views.
  - Standardized `setAutoDelete(False)`, worker retention, `Qt.ConnectionType.QueuedConnection`, and `finally: close_thread_connections()` across background UI runnables, and guarded `SingleMediaViewer.eventFilter()` against deleted `graphics_view` during teardown.
- **Deferred Startup Imports (`src/ui/wlpg_icons.py`, `src/ui/folder_manager_dialog.py`, `src/ui/left_nav_dock.py`, `src/ui/dialogs.py`, `src/ui/main_window.py`):**
  - Moved `_make_feature_icon` and `_FEATURE_ICON_CACHE` into `src/ui/wlpg_icons.py` (re-exported from `folder_manager_dialog.py`) and updated `ribbon_toolbar.py` to import from `src.ui.wlpg_icons`.
  - Moved `TagMergeConfirmDialog` import inside the tag-merge method in `left_nav_dock.py`, converted `export_dialog` re-exports in `src/ui/dialogs.py` to PEP 562 lazy `__getattr__`, and checked `ui/show_private_folders` before importing `folder_manager_dialog` in `MainWindow._restore_app_state()`.
- **Startup Timing & Background Maintenance Counts (`main.py`, `src/ui/async_ui_workers.py`, `src/ui/left_nav_dock.py`):**
  - Called `sync_app_tooltip_chrome(app, tok)` inside `create_app()` before widget construction to eliminate the redundant `QApplication.setStyleSheet()` pass inside `MainWindow.apply_theme()`.
  - Added `LibraryMaintenanceCountsWorker` (generation-guarded `QRunnable` with queued signals and thread connection cleanup) so `LeftNavigationDock` renders Library Maintenance rows immediately and fills in `(N)` counts off the GUI thread.
  - Skipped redundant `refresh_albums_only()` calls inside `LeftNavigationDock.set_builtin_smart_albums_visibility()` when visibility preferences have not changed.
- **Smart Search Leaf Folder Support (`src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `src/core/screenshot_detector.py`, `src/core/smart_search_to_album.py`, `src/db/smart_album_compiler.py`, `src/ui/query_interpretation_bar.py`):**
  - Extended `CatalogEntityIndex` / `build_catalog_entity_index()` with active leaf `folders` and date-prefix-stripped `folder_aliases` (respecting privacy/exclusion rules and `_GENERIC_FOLDER_STOPWORDS` / `_COMMON_VISUAL_NOUNS`), added Pass 0b `folder:` / `NOT folder:` / `-folder:` parsing, collision-safe Pass 2 leaf folder matching with Place priority and `("folder", ...)` alternatives, Pass 3 `folder` OR-grouping, and `HybridFilterSpecMixin` / `merge_parsed_query_into_spec()` propagation.
  - Added strict direct leaf-folder SQL filtering (`m.folder_id IN (SELECT _f.id FROM folders _f WHERE ...)`) with escaped `LIKE` wildcards, `should_bypass_hide_docs()` folder-filter checks, Smart Album round-trip conversion (`equals`/`not_equals`/`contains`/`not_contains` on `folders.name`), and themed `QueryInterpretationBar` folder pills.

</details>

---

## Essentials Photo Gallery v0.44.0

**Essentials Photo Gallery 0.44.0** adds on-demand **Relink / Locate Folder** with offline indicators and filename-match checks in **Folder Manager**, refreshes the **Export** dialog with reusable one-click presets and an **Export ▸** context submenu, introduces **Library Maintenance** Smart Albums (synced between **Albums** and the left sidebar), makes toggling the video filmstrip easier alongside scroll arrow fixes, polishes the **Choose Folder or Album** picker in **Find Duplicates & Bursts**, and resolves several reliability issues across duplicate scanning, sorting, and cleanup.

### What's New

- **Relink / Locate Folder in Folder Manager:** Added an adaptive **Relink Folder…** / **Locate Folder…** action (with offline folder indicators and an inline amber banner) to update saved catalog paths when a folder moves or changes drive letter—without touching files on disk. Includes a lightweight filename-match check that warns before relinking to a folder where expected photos are missing, and clears offline status while preserving tags, ratings, faces, albums, and cached thumbnails.
- **Revamped Export Dialog & Presets:** Renamed **Export / Resize** to **Export** (or **Export Photos** for multiple selections), added a top **Preset:** bar with four built-in options (**Original Size (No Resize)**, **Web & Sharing (1920 px JPEG, No GPS)**, **Email & Messaging (1024 px JPEG, No GPS)**, and **Full-Res JPEG (92%)**) plus **Save…** / **Delete** for custom presets, quick-pick `1024 px` / `1920 px` / `3840 px` size pills, and a top **Resize photo** toggle.
- **One-Click Export Submenu:** Photo right-click menus in **Grid View** and **Single Image View** now include an **Export ▸** submenu with **Export…** and every built-in and saved preset to export photos directly after picking a destination folder.
- **Library Maintenance Smart Albums:** Added a **Library Maintenance** section inside **Albums** with six read-only built-in views (**Ungeotagged Photos**, **Missing Capture Date**, **Unrated**, **Untagged**, **Untagged People**, and **Offline / Missing Files**) plus a collapsible **Library Maintenance** group (with colourful broom and per-item maintenance icons, placed above **Favourites**) under **Smart Albums** in the left sidebar. Both views share per-item visibility toggles (including **Show Unflagged**, **Show all**, and **Hide all**) via right-click menus—including hiding any individual pre-made Smart Album from the sidebar and a blank-space context menu inside **Albums**.

### Improvements & Fixes

- **Export Theme & Control Polish:** Styled radio button indicators clearly across all four themes, replaced the **Percentage** input with a clean numeric field matching the other size inputs, replaced invalid disabled button opacity styling with proper themed colors, and migrated any previously saved custom resize presets automatically.
- **Places Single-Click Behavior:** Single-clicking the **Places** heading in the left navigation bar now opens the visual **Places** browser without expanding its sidebar tree; click the chevron or double-click to expand.
- **Filmstrip Scroll Arrows & Video Toggle:** Fixed the left and right scroll arrows staying hidden after opening or reopening the bottom filmstrip, and matched their click scroll distance to the current thumbnail size when resizing the filmstrip height. Added a Filmstrip toggle button to the video player bar, a **Show filmstrip** option to the video right-click menu, a **Hide filmstrip** / **Reset filmstrip height** right-click menu on the filmstrip itself, and `Ctrl+Shift+F` labels across tooltips and the Keyboard Shortcuts dialog.
- **Scope Picker Dialog Polish:** Restored crisp expand/collapse arrows, added folder and album icons (with a lock prefix for private folders), made section headers bold and non-selectable, nested subfolders reliably, and displayed real item counts for **Albums** and **Smart Albums**.
- **Duplicate Finder Scope & Pre-1970 Accuracy:** Excluded locked private folders and missing items consistently across duplicate scans, fixed folder matching when folder names contain underscores (`_`), included pre-1970 photos in burst detection and date sorting, and counted tags and named people when applying **Keep Most Metadata**.
- **Folder Manager Polish & Fixes:** Styled **Folder Manager** and its OCR and Private Lock sub-dialogs across all four themes (including dark titlebars, radio indicators, headers, and text inputs), fixed the OCR tree-column click to prompt when no OCR engine is configured, defaulted unset OCR flags to off, kept **Remove** and **Relink / Locate** button states synced with selection changes, and fixed folder relinking when names contain underscores (`_`).
- **Grid, Focus Stage & Cleanup Reliability:** Immediately updated card heights when toggling **Show Card Details**, labeled exact matches with differing metadata as **Exact (meta diff)**, refreshed **Focus** view immediately when changing keep rules, matched cleanup confirmation titlebars to dark themes, moved matching `.xmp` sidecars when backing up duplicates, stayed in Duplicate Finder when more groups remain, and avoided reporting success or reclaimed space when moving files fails.

<details>
<summary>Full Technical Changelog</summary>

- **Folder Relink & Folder Manager (`src/db/folder_tree_ops.py`, `src/db/repository.py`, `src/ui/folder_manager_dialog.py`, `src/ui/main_window.py`):**
  - Hardened `relocate_folder_tree_paths()` with target existence/self/descendant/collision validation, escaped SQL `LIKE ... ESCAPE '\'` descendant matching via `_escape_like_term`, and atomic `volume_offline = 0` resets across the relocated subtree.
  - Added `check_relocate_target_matches()` using cached `os.scandir` / `os.path.exists` metadata-only checks (no file reads or cloud hydration), exposed via `CatalogRepository`.
  - Added `COALESCE(f.volume_offline, 0) AS volume_offline` to `get_all_folders_with_policies()`.
  - Added `_is_folder_offline()` (skipping synchronous UNC stats), `(Offline)` tree labels with amber foreground/tooltips, right-pane `offline_banner`, adaptive `btn_relocate_folder` (`Locate Folder…` / `Relink Folder…`), `folder_relocated` signal, and filename-match confirmation/warning dialogs.
  - Defaulted unset `scan_ocr` checkboxes to `0`, guarded column-2 OCR toggles with `_ensure_ocr_ready_prompt()`, removed unused `QStandardPaths`, and fixed `_FEATURE_ICON_CACHE` typing.
  - Accepted `theme_name` on `FolderManagerDialog`, applied full 4-theme `ThemeTokens` QSS (including `QRadioButton::indicator`, `QHeaderView::section`, `QLineEdit`, `QScrollArea`, `scrollbar_qss`, and `offline_banner`), called `apply_windows_dark_titlebar()` in `showEvent()` and both OCR/Private Lock sub-dialogs, and wired `open_folder_manager()` to pass `theme_name` and handle `folder_relocated`.
- **Export Preset Store & Dialog (`src/core/export_presets.py`, `src/ui/export_dialog.py`, `src/ui/dialogs.py`):**
  - Added Qt-free/cv2-free `src/core/export_presets.py` defining immutable `ExportPreset`, 4 `BUILTIN_EXPORT_PRESETS` (`original`, `web_sharing`, `email`, `full_res_jpeg`), atomic `export_presets.json` persistence, and one-time `migrate_legacy_qsettings_presets()` migration from `QSettings("resize/custom_presets")`.
  - Extracted `compute_resize_target`, `_estimate_resized_file_bytes`, `_resolve_output_format_and_ext`, `_resolve_export_filename_stem`, `_process_single_resize`, `_ResizeWorker`, and `ResizePhotoDialog` (aliased as `ExportDialog`) into `src/ui/export_dialog.py` and re-exported them from `src/ui/dialogs.py`.
  - Added a top `Preset:` bar (`cmb_preset`, `btn_save_preset`, `btn_delete_preset`), `chk_resize_enabled` toggle, quick-pick long-edge pills (`1024 px` / `1920 px` / `3840 px`), `_PercentLineEdit(QLineEdit)` + `"%"` label, explicit `QRadioButton::indicator` QSS across all 4 `ThemeTokens` themes, themed `:disabled` button colors on `btn_resize`, and `populate_export_menu()` / `run_quick_export_preset()` (wiring `worker.finished.connect(worker.deleteLater)`).
- **Export UI Entry Points (`src/ui/ribbon_toolbar.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`):**
  - Renamed `"Export / Resize..."` labels to `"Export..."` across the File menu, Edit tab, Save as copy menu, and Edit Properties menu.
  - Replaced single `"Export / Resize..."` context menu actions in Grid View and Single Image View with `Export ▸` submenus wired to `run_export_preset()`.
- **Bottom Filmstrip Dock (`src/ui/bottom_filmstrip_dock.py`):**
  - Restored `btn_scroll_left` and `btn_scroll_right` visibility inside `_position_scroll_buttons()` when `not _animating_visibility` and `stack.currentIndex() == 0`, and invoked `_position_scroll_buttons()` from `showEvent()` so reopening after `animate_visible(False)` re-aligns and shows both arrows.
  - Updated `_scroll_filmstrip()` to use `self.filmstrip_delegate.ITEM_W` instead of the class-level `_FilmstripItemDelegate.ITEM_W`.
  - Removed the unused `QPushButton#FilmstripScrollBtn` stylesheet rules from `apply_theme_mode()`.
  - Added a `ThemeTokens`-styled right-click menu (`menu_stylesheet(theme_name=...)`) on `filmstrip_view` and `page_filmstrip` in Filmstrip mode with **Hide filmstrip (`Ctrl+Shift+F`)** and **Reset filmstrip height**.
- **Video Filmstrip Toggle & Shortcuts (`src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`, `src/ui/ribbon_toolbar.py`, `src/ui/shortcuts_dialog.py`, `src/ui/main_window_wiring.py`):**
  - Added checkable `btn_video_filmstrip` (`VideoFilmstripBtn`) to `video_transport` with active `:checked` styling across all 4 themes in `video_transport_qss()`, synced its state and `(Ctrl+Shift+F)` tooltip inside `_update_filmstrip_toggle()`, and added a checkable **Show filmstrip (`Ctrl+Shift+F`)** action to `_show_video_context_menu()`.
  - Set `Qt.ShortcutContext.WindowShortcut` explicitly on `mw.sc_filmstrip`, updated filmstrip tooltips to include `(Ctrl+Shift+F)`, and listed `Ctrl+Shift+F` under **Single Image Viewer & Zoom** in `SHORTCUT_CATALOG`.
- **Duplicate Finder Scope Picker (`src/ui/duplicate_finder_widgets.py`):**
  - Added `_ScopePickerTree(QTreeWidget)` overriding `drawBranches()` using `draw_chevron()` so `left_nav_qss()` does not hide expand/collapse arrows.
  - Styled section headers (`Library Folders`, `Albums`, `Smart Albums`) with bold fonts, `16×16` icons, click-to-toggle expansion, and no `ItemIsSelectable` flag; added folder/album/smart-album icons, lock prefixes for private folders, two-pass `parent_id` + normalized-path nesting, and `item_count` lookup fallback.
- **Duplicate Finder Engine & Dialog (`src/core/duplicate_finder.py`, `src/ui/duplicate_finder_dialog.py`):**
  - Enforced `_private_folder_clause("f")` and `COALESCE(m.is_missing, 0) = 0` in `_fetch_all_catalog_records()`, `_fetch_folder_records()`, and `_fetch_album_records()`, and escaped LIKE wildcards with `_escape_like_term` + `ESCAPE '\'` in `_fetch_folder_records()`.
  - Changed `date_taken > 0` checks to `date_taken != 0` in `_find_burst_sequences()`, `auto_recommend_rules("oldest_date")`, and `_sort_visible_groups()`.
  - Added `_hydrate_tag_people_metadata()` to lazily query `media_tags` and `media_people (state = 1)` for `most_metadata` scoring.
  - Refreshed `focus_stage` on `_on_rule_changed()`, applied `apply_windows_dark_titlebar()` in `_confirm_cleanup_dialog()`, computed reclaimed/moved bytes strictly from succeeded items, skipped success UI/signal when all deletes fail, moved matching `.xmp` sidecars during backup moves, and stayed in Duplicate Finder when remaining groups exist.
- **Duplicate Finder Grid & Focus Stage (`src/ui/duplicate_finder_grid.py`, `src/ui/duplicate_finder_focus.py`):**
  - Added `force: bool = False` to `_DupGridModel.relayout()` and passed `force=True` from **Show Card Details** toggles; rendered `Exact (meta diff)` when `metadata_ignored` is set; added `DuplicateGridView.closeEvent()` canceling pending decodes and waiting on `_thumb_pool`; removed invalid `opacity: 0.5;` from `ghost_css`.
- **Library Maintenance Built-In Smart Albums (`src/db/library_maintenance_ops.py`, `src/db/repository.py`, `src/ui/albums_view.py`, `src/ui/left_nav_dock.py`, `src/ui/search_scope_bar.py`, `src/ui/main_window_albums.py`, `src/ui/main_window_wiring.py`, `src/ui/secondary_view_factory.py`, `src/core/screenshot_detector.py`, `src/ui/main_window.py`):**
  - Added Qt-free/cv2-free `src/db/library_maintenance_ops.py` defining `MAINTENANCE_SMART_ALBUMS`, batched `get_library_maintenance_summaries()`, and `build_maintenance_filter_clause()` (relaxing `is_missing = 0` only for `offline_missing`).
  - Added `maintenance_filter` to `FilterQuerySpec` and `CatalogRepository.query_media_records()`, and exposed `CatalogRepository.get_library_maintenance_summaries()`.
  - Added the **Library Maintenance** section to `AlbumsView` with async loading in `_AlbumsDataWorker`, vector title glyphs, search/section-filter/zoom/theme integration, read-only context menus (plus **Open Folder Manager…** on **Offline / Missing Files**), and disk-backfill skipping for `offline_missing`.
  - Added `src/ui/smart_album_visibility.py` centralizing `QSettings` visibility prefs (`smart_show_*` and `smart_show_maint_<key>`), colourful `2×` DPR broom and per-item maintenance icons, and the `Library Maintenance ▸` checkable submenu builder (**Show all** / **Hide all**).
  - Synced built-in Smart Albums (including `Unflagged`) and **Library Maintenance** visibility across `LeftNavigationDock` (collapsible `smart_maint_group` with broom glyph above `Favourites`, per-item **Hide** context menu actions on all built-in Smart Albums, remembering expand state) and `AlbumsView` (themed blank-space context menu via `menu_stylesheet()`, accurate `Smart Albums (N)` count badge, hiding empty sections), wired bidirectionally via `builtin_smart_albums_changed`.
  - Removed auto-expand on single-click of `section_places` in `LeftNavigationDock` so it matches `section_cameras` / `section_subjects`.
  - Wired `maintenance_filter` through `LeftNavigationDock`, `SearchScopeBar` removable chips, `activate_builtin_smart_album()`, and `should_bypass_hide_docs()`.
- **Main Window Modularization (`src/ui/main_window.py`, `src/ui/main_window_people.py`, `src/ui/main_window_stacks.py`):**
  - Extracted People, face detection, face crop, and batch-people handlers into `src/ui/main_window_people.py` (with lazy function-local helper imports) and Photo Stack, thumbnail badge, and Quick Preview handlers into `src/ui/main_window_stacks.py`, keeping thin delegating wrappers on `PhotoGalleryMainWindow`.
- **Single Media Viewer Modularization (`src/ui/media_viewer.py`, `src/ui/viewer_markup_controller.py`, `src/ui/viewer_face_tagging.py`):**
  - Extracted markup, magnifier callout, sticker/stamp, selection/rotation handle, and inline text editor handlers into `src/ui/viewer_markup_controller.py`, and face-overlay widgets/popups and face-tagging/adjustment handlers into `src/ui/viewer_face_tagging.py`, keeping thin delegating wrappers and class re-exports on `src/ui/media_viewer.py`.

</details>

---

## Essentials Photo Gallery v0.43.0

**Essentials Photo Gallery 0.43.0** introduces visual **Places**, **Cameras**, and **Subjects** cover-card browsers and expands the built-in semantic subject catalog to 100 concepts, while making the **Home** tab **People** button open **People** view directly, refreshing the **Adjust Photo Location** dialog, improving offline city search ranking, and fixing reliability and pre-1970 timestamp issues.

### What's New

- **100 Built-In Subjects:** Expanded the built-in semantic subject catalog from 70 to 100 concepts with new topics across **People & Events**, **Nature & Weather**, **Animals & Pets**, **Food & Drink**, **Places & Travel**, **Sports & Activities**, and **Documents & Objects**. Existing pinned subjects stay unchanged, and upgrades encode only the 30 newly added subject prompts.
- **Visual Places, Cameras & Subjects Browsers:** Clicking the **Places**, **Cameras**, or **Subjects** heading in the left navigation bar now opens a shared cover-card browser with zoomable `16:10` photo tiles, clickable breadcrumbs, **View all** shortcuts, right-click cover cycling, **Open on World Map** for places, and category jump pills with sidebar pinning for subjects.

### Improvements & Fixes

- **Home Ribbon People Button:** Clicking the top of the **People / ▾** split button on the **Home** tab now opens **People** view directly to browse named people and unnamed face groups. The dropdown arrow sits centered on a second line below **People**, and the menu keeps **Batch people tag**, **Single image face tagging**, **Review outliers**, **Missing face boxes**, and **Open People view**.
- **Major-City Offline Location Search:** Fixed offline place searches such as **London**, **Paris**, **Rome**, **Dublin**, **Moscow**, **Amsterdam**, **Vienna**, and **Warsaw** ranking smaller namesake towns ahead of the major world cities when no proximity bias is active.
- **Left Sidebar Smart Album Refresh:** Fixed an error when refreshing item counts for **Smart Albums** in the left navigation panel.
- **Persistent Picasa Banner Dismissal:** Dismissing the **Found Google Picasa metadata** banner now stays dismissed across restarts unless new folders or updated `.picasa.ini` files are found. Clicking **Review & Import…** only hides the banner for the current session so canceling the dialog does not hide future reminders.
- **Subjects Back & Forward Navigation:** Fixed clicking **Back** after opening a subject's photos (for example **Subjects → Kids**) skipping straight back past the **Subjects** view. Subject filters now record their own history step so **Back** and **Forward** move one step at a time and clear the subject filter when returning to a standard view.
- **Left Navigation Polish:** Star rating rows now show uniform gold stars and a single item count (with tooltips keeping the full star label), single-clicking the **Ratings** heading expands or collapses it, single-clicking **Subjects** or **Cameras** opens their visual browsers without expanding the sidebar tree, and clicking **Descriptive tags** highlights all sub-tags under it.
- **Photo-Layout Badge Positioning & Reset Speed:** Bottom status badges in **Tiles**, **Mosaic**, and **Masonry** layouts now sit directly above the rendered text instead of above the gradient fade headroom and clamp below the top badge row on short landscape tiles. Loading new results in **Mosaic** mode also avoids a duplicate layout pass caused by viewport margin updates.
- **Subjects Custom Subject Button:** Fixed the **+ Custom Subject** button in **Subjects** view doing nothing, and refreshed the view immediately after saving custom or pinned subjects.
- **Refreshed Adjust Photo Location Dialog:** Styled the **Adjust Photo Location** dialog to match all four app themes (including dark titlebars), replaced the plain map buttons with a segmented **Map | Street | Satellite** control, removed duplicate zoom buttons when the interactive map is shown, tightened the location label and coordinate rows above a clear **Apply Location** footer, centered ungeotagged photos on your library's home area, and matched the map's smooth loading, bounds, dark controls, and clean close behavior.
- **Smooth Zoom Relayout & Icon Consistency:** Kept card rows and spacing aligned when resizing zoom across **Places**, **Cameras**, **Subjects**, **Visual Timeline**, and **Albums**; matched the **Home** tab **People** icon to **View → People**; and displayed literal `&` characters on **Subjects** category pills.
- **Smart Albums Favourites & Flag Scope Fix:** Fixed opening **Smart Albums → Favourites** (or **Picked** / **Rejected** / **Unflagged**) showing no photos when a multi-folder selection or previous overlay filter was still active, and aligned sidebar counts with the grid by excluding missing files and collapsed stack members.
- **Preserved Pending Metadata Edits on Transient Errors:** Kept unsaved metadata edits queued for retry instead of clearing them when a file is temporarily locked or fails to write back.
- **Pre-1970 Timestamp & Import Safety:** Avoided rewriting pre-1970 photo file-modified times to `1970-01-01` when updating dates, and handled pre-1970 or out-of-range timestamps safely during folder imports.
- **OneDrive Cloud-Only Watcher Protection:** Prevented background folder reconciliation from reading cloud-only placeholder files even when their modification timestamp or size changes.
- **Semantic Database Cleanup & Watcher Shutdown:** Closed semantic search database connections opened on background worker threads during database reset/relocation, and deferred Win32 directory handle closure if a watcher thread is still unwinding.
- **Consistent UTC Date Search & Face Centroids:** Standardized day-based search bounds on UTC across modern and pre-1970 dates, and added `float16` single-vector support when decoding face centroids.

<details>
<summary>Full Technical Changelog</summary>

- **Home Ribbon People Split Button (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`):**
  - Updated `_make_split_people_tag_button()` so the top button emits `toggle_people_directory`, changed the bottom label from `People\ntag ▾` to `People\n▾`, updated tooltips, and added `open_batch_outliers` and `open_batch_boxless` dropdown entries alongside `batch_people_tag`, `people_tag`, and `toggle_people_directory`.
  - Added `open_batch_outliers` / `open_batch_boxless` dispatch handling to open `BatchPeopleView` when inactive, switch to the requested mode, and sync the checked mode button on the ribbon.
- **Subject Catalog (`src/core/subject_catalog.py`, `src/core/semantic_engine.py`):**
  - Added 30 new `SubjectPreset` entries to `EXPANDED_SUBJECT_PRESETS` (70 → 100 unique keys) while keeping all existing keys and `DEFAULT_PINNED_SUBJECT_KEYS` (12 items) unchanged, and confirmed `ensure_subject_vectors()` encodes only keys missing from `subject_vectors`.
- **Category Grid Browser (`src/db/category_cover_queries.py`, `src/ui/category_grid_view.py`, `src/ui/secondary_view_factory.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/main_window_wiring.py`, `src/ui/main_window.py`):**
  - Added Qt-free/cv2-free `category_cover_queries.py` for Places (UK state normalization, blank-state skip to cities), Cameras (manufacturer collapsing, model-prefix fallback, `"No Camera Recorded"` last), and Subjects (all populated presets grouped by category, ordered by semantic score DESC).
  - Added lazy-loaded `CategoryGridView` (imported exclusively in `secondary_view_factory.py`) with fluid `16:10` zoomable cover cards (`160..442 px`), bottom gradient scrim, face-aware crops, near-black skipping, breadcrumbs, jump pills, in-place cover cycling, sidebar pin/unpin, async `QRunnable` workers, and 4-theme `ThemeTokens` + `scrollbar_qss()` styling.
  - Added `places_root_clicked`, `cameras_root_clicked`, and `subjects_root_clicked` signals on `LeftNavigationDock`, Back/Forward `category_grid` history, hierarchical `Esc` step-up, zoom slider sync, theme propagation, and clean shutdown.
- **Geotag Gazetteer Ranking (`scripts/build_gazetteer.py`, `src/core/geotag_resolver.py`):**
  - Updated `_add_place()` to upgrade placeholder populations when GeoNames provides a larger value instead of discarding duplicates.
  - Added `_MAJOR_CITY_POP_OVERRIDES` applied in `_ensure_gazetteer_loaded()` for `pop == 10000` seed entries so major colliding cities rank ahead of smaller namesakes with the existing `places.tsv.gz`.
- **Left Nav Smart Album Counts & Polish (`src/ui/left_nav_dock.py`):**
  - Removed the undefined `recent_item` reference inside `_on_smart_album_counts_ready()` that raised `UnboundLocalError`.
  - Rendered `1`–`5` star rating rows as count-only items with uniform `14×14` `make_wlpg_icon("star_filled", 14)` pixmaps painted in `_LeftNavItemDelegate` via `CE_ItemViewItem` (no `super().paint()` duplicate text/icon, `QIcon()` kept on `1`–`5` star rows in `refresh_icons()`, cached `_star_pixmap` reset on icon theme change, `Unrated (N)` and full star tooltips retained).
  - Toggled `section_ratings` expansion on single-click, stopped auto-expanding `section_cameras` / `section_subjects` on single-click, and highlighted all sub-tags (excluding `item_untagged`) via `_mark_descendants_selected()` when clicking `section_tags`.
- **Photo-Layout Scrim Badge Anchor & Mosaic Reset (`src/ui/grid_scrim_overlay.py`, `src/ui/grid_view.py`):**
  - Separated `text_band_h` (`content_h + pad_bottom`) from `fade_headroom` in `compute_scrim_layout()` so `badge_bottom_y` anchors directly above the rendered text (`content_top - 4`) and clamps to `max(target_rect.top() + 60, ...)` to prevent overlap with the top badge row on short landscape tiles.
  - Guarded `ThumbnailGridView._sync_metrics_and_scrollbar()` with `_in_sync_metrics` and ran `_update_top_bars_geometry()` / `_sync_scrubber_rail()` before `set_grid_metrics()` to eliminate the re-entrant double `compute_mosaic_geometry()` pass during `set_records()`.
- **Subjects Customize Dialog Wiring (`src/ui/secondary_view_factory.py`, `src/ui/main_window.py`):**
  - Connected `CategoryGridView.customize_subjects_requested` to `mw.open_customize_subjects_dialog()` (replacing the non-existent `_on_customize_subjects_requested` lookup) and reloaded `_category_grid_view` after saving when in `"subjects"` mode.
- **Smart Album Favourites / Flag Scope & Counts (`src/ui/main_window.py`, `src/db/repository.py`):**
  - Added `_clear_scope_for_builtin_smart_album()` clearing `_folder_ids`, `_folder_id`, folder names, album/flag fields, and transient overlay filters (`_active_subject_ids`, `_active_map_media_ids`, `_active_bbox`, `_active_special_people_filter`, `_active_similar_order`) when opening **Favourites** or built-in flag smart albums.
  - Added `COALESCE(m.is_missing, 0) = 0` and `(m.stack_parent_id IS NULL OR m.stack_parent_id = m.id)` to `get_favourite_and_flag_counts()` to match `query_media_records()`.
- **Metadata Sync & Pre-1970 mtime Safety (`src/workers/xmp_sync_worker.py`):**
  - Updated `_AsyncFlushWorker.run()` to retain `metadata_dirty = 1` on exceptions from `write_metadata_lossless()` and added `_TRANSIENT_FAILURE_COUNTS` (cleared by `clear_conflict_skipped_entries()`) with `_MAX_TRANSIENT_RETRIES` to prevent tight retry loops.
  - Removed `max(0, ...)` clamping in `write_date_taken_directly()` and skipped `os.utime()` for negative pre-1970 timestamps or `(OSError, ValueError, OverflowError)`.
- **Watchers (`src/workers/folder_watcher.py`, `src/workers/win32_dir_watcher.py`):**
  - Moved the `is_cloud_only_stat(st)` check ahead of queueing existing files into `to_update_enrich` during delta reconciliation.
  - Guarded `_close_handles()` in `_RootWatcherThread.stop()` with `if not still_alive:` after `join(timeout=1.5)` and added warning logging when a watcher thread does not exit in time.
- **Semantic Vector Repository (`src/core/semantic_engine.py`):**
  - Tracked opened thread-local SQLite connections in `_all_connections` under `_lock`, added `close_thread_connection()`, and closed all tracked connections while swapping `_local` in `close()`.
- **Import, Search & Face Decoding (`src/core/import_engine.py`, `src/core/query_parser.py`, `src/core/face_matcher.py`):**
  - Replaced unguarded `datetime.fromtimestamp()` calls in `scan_local_source_candidates()` with `safe_fromtimestamp()`, and guarded `capture_dt.timestamp()` / `os.utime()` against negative epochs and `(OSError, ValueError, OverflowError)`.
  - Standardized `_local_day_ts_bounds()` on UTC `EPOCH_UTC` subtraction to match month/year/relative filters and SQL predicates.
  - Added the 1,024-byte `float16` single-vector path in `deserialize_centroids()` matching `deserialize_embedding()`.
- **Picasa Library Banner (`src/ui/picasa_auto_prompt.py`):**
  - Persisted dismissed `{folder_digest: ini_mtime}` entries in `QSettings` (`picasa/dismissed_banner_mtimes`) so `PicasaLibraryBannerController` skips previously dismissed unchanged folders across restarts while still reporting new folders or newer `.picasa.ini` modification times.
  - Split `_hide_banner()` from `dismiss()` so clicking **Review & Import…** hides the banner for the current session without persisting dismissal.
- **Subject History Navigation (`src/ui/main_window.py`):**
  - Pushed a `grid_subject` entry (`media_ids`, `label`, `subject_keys`) in `_on_subjects_selected()` when not navigating history.
  - Handled `grid_subject` in `_apply_nav_state()` and cleared `_active_subject_ids` / `_active_subject_label` when restoring a standard `grid` entry.
- **Adjust Location Dialog Polish (`src/ui/map_view.py`):**
  - Styled `AdjustLocationDialog` via `ThemeTokens` across all 4 themes with `search_box.apply_theme_mode()`, a `QButtonGroup(exclusive=True)` segmented **Map | Street | Satellite** switcher, hidden duplicate zoom buttons when WebEngine is active, `_CoordLineEdit` (replacing `QDoubleSpinBox` arrows) alongside clearer **Find** / **Saved name** labels above a `1 px` divider, and `get_library_home_centroid()` default centering at zoom `6` for ungeotagged photos.
  - Eliminated the first-open WebEngine flash by deferring `apply_windows_dark_titlebar()` to `showEvent()` and showing `web_view` directly in `map_stack` with a style-matched `setBackgroundColor()`.
  - Brought `_generate_adjust_pin_leaflet_html()` to `WorldMapView` parity (`updateWhenIdle: false`, `keepBuffer: 5`, `updateWhenZooming: false`, `maxBounds`, `maxBoundsViscosity`, low-res underlay layer, style-matched backgrounds, and `body.map-dark` zoom/attribution rules) and added non-blocking WebEngine teardown in `done()` / `closeEvent()`.
- **Zoom Relayout & Home Ribbon Alignment (`src/ui/category_grid_view.py`, `src/ui/timeline_view.py`, `src/ui/albums_view.py`, `src/ui/ribbon_toolbar.py`):**
  - Cleared stale row/column stretch metadata, invalidated layouts, and refreshed `content_widget` geometry on zoom relayout across `CategoryGridView`, `TimelineView`, and `AlbumsView`, and escaped `&` as `&&` on `CategoryGridView` category jump pills.
  - Aligned the **Home** tab **People** split button icon kind to `"people_tag"` (matching **View → People**) and stepped `home_face_carousel` down gradually (`9..3`) during responsive ribbon compaction.

</details>

---

## Essentials Photo Gallery v0.42.1

**Essentials Photo Gallery 0.42.1** fixes group order reversal across text and metadata groupings, protects pending metadata edits during library rescans, keeps **Recently Added** accessible in the left sidebar, restores stacked photo visibility in Visual Timeline, and improves overall database reliability.

### Improvements & Fixes

- **Group Ascending / Descending Ordering:** Fixed switching between **Ascending** and **Descending** order doing nothing when grouping by **Folder**, **Location**, **Camera**, **Lens**, or **Film Profile**.
- **File Type & Unknown Group Placement:** Grouped dotless and dotted file extensions (such as `jpg` and `.jpeg`, or different RAW formats) into a single contiguous group, and kept unknown/unclassified and undated items at the bottom when reversing group order or browsing photos from around 1970.
- **Recently Added in Sidebar:** Added **Recently Added** under **Smart Albums** in the left navigation bar with a live item count and a **Show Recently Added** toggle in the Smart Albums context menu (avoiding duplicates once opened).
- **Safer Rescans & Rejected Flag Sync:** Preserved pending catalog edits (date taken, GPS coordinates, location, author, and rejected status) during rescans, avoided marking non-writable files for write-back, and synced **Rejected** flag changes while keeping catalog-only **Pick** flags write-free.
- **Missing Files & Weekday Consistency:** Filtered missing files out of grid query results so counts match the sidebar and albums, aligned day-of-week and pre-1970 date filtering with UTC across Smart Search and Smart Albums, excluded unknown `0×0` dimensions from negated orientation filters, and escaped `_` / `%` wildcards in literal search and Smart Album text rules.
- **Visual Timeline, Filmstrip & Cover Order:** Included RAW+JPEG and burst stack heads in Visual Timeline, calendar heatmap counts, and cover candidates while ignoring dismissed/ignored faces during cover framing; showed rejected flags and fallback modification dates in the bottom filmstrip; and respected album item priority order when picking cached cover thumbnails.
- **Privacy, Folder Safety & Import Deduplication:** Excluded locked private and excluded folders from location autocomplete and home-centroid estimates, skipped `(0, 0)` Null Island coordinates during offline place refreshes, prevented moving a folder into its own descendant, and ignored undated `0` timestamps when deduplicating imports.
- **Folder Rename & Face Rematch:** Fixed renaming folders containing underscores (`_`) so similarly named sibling folders are left untouched, and avoided blanking face suggestions while recalculating matches.
- **Database & Startup Reliability:** Isolated thumbnail database writes onto their own write lock, prevented leaked temporary database attachments and stale worker connections after a database reset, skipped repeat location backfill scans on startup, avoided reading cloud-only OneDrive files during migrations, guarded moving the database folder into its own `Original Images` subfolder, and checkpointed the semantic search index before relocating databases.

<details>
<summary>Full Technical Changelog</summary>

- **Catalog Metadata & Write-Back Safety (`src/db/repository.py`):**
  - Added `is_rejected` to `bulk_upsert_media()` `INSERT` and `ON CONFLICT` clauses, guarded `date_taken`, `lat`, `lon`, `location_name`, `location_country`, `location_state`, `location_city`, and `author` when `media.metadata_dirty = 1`, and guarded the `rating > 0 AND excluded.rating = 0` `metadata_dirty` transition with `WRITABLE_MEDIA_ROW_SQL`.
  - Updated `set_flag()` to set `metadata_dirty = 1` via `WRITABLE_MEDIA_ROW_SQL` only when `COALESCE(is_rejected, 0)` actually changes.
  - Verified `trg_media_people_dirty_update` in `src/db/connection.py` already marks writable `media` rows dirty on `confirm_faces()`.
- **Grouping, Ordering & Query Parity (`src/db/repository.py`):**
  - Appended `{grp_dir}` to `COLLATE NOCASE` `grp_expr` clauses for `folder`, `geotag`/`location`, `camera`, `lens`/`lens_model`, and `film_mode`/`film_sim`/`film_profile`.
  - Normalized `file_type` extensions in both SQL `ORDER BY` (bucket `CASE` expression covering `RAW_EXTENSIONS`) and Python label formatting so dotted and dotless values share one contiguous group with `Unknown Format` last.
  - Added leading `0/1` unknown-last sort keys for `colour`, `iso`, `aperture`, `focal_length`, `time`, `image_size`, `orientation`, and chronological groupings (`auto`, `date`, `month`, `year`, including the fast-path `ORDER BY`), and treated `date_taken = 0` as `Unknown Time`.
  - Added `COALESCE(m.is_missing, 0) = 0` to `query_media_records()` and removed `'localtime'` from the `days_of_week` `strftime('%w', ...)` predicate.
- **Locking, Folder Rename & Face Rematch (`src/db/repository.py`):**
  - Stripped trailing slashes and escaped LIKE wildcards with `_escape_like_term()` and `ESCAPE '\'` in `rename_folder()`.
  - Acquired `thumb_write_lock` (falling back to `write_lock`) outside `write_lock` for `thumbnails_conn()` writes in `delete_media()`, `bulk_upsert_media()`, `deduplicate_media_people()`, `_put_face_thumbnail_direct()`, and `_invalidate_face_thumbnails_direct()`.
  - Updated `recalculate_signatures_and_rematch()` to apply `update_suggested_matches()` before clearing stale unmatched `state = 0` suggestions via temp table `_rematch_keep`.
- **Connection, Migrations & Relocation Safety (`src/db/connection.py`):**
  - Always `DETACH` temporary `ATTACH DATABASE` handles in `finally:` blocks (skipping `:memory:` paths) across `clean_xmp_media_people_v3`, `heal_boxless_and_unscanned_faces_v1`, and `video_thumbnails_reorient_v2`.
  - Split index DDL out of `thumbnails_ddl` in `initialize_schemas()` so `_migrate_thumbnails_schema()` runs once between table and index creation under `write_lock` + `thumb_write_lock`.
  - Gated the `places_location_migration_v1` backfill scan and `geotag_resolver` import behind `schema_flags`, committed before `PRAGMA foreign_keys = OFF;` in `media_people_rebuild`, and guarded migration disk reads with `is_cloud_only_file()`.
  - Replaced `self._local = threading.local()` in `close_all()` under `self._lock`, moved `compact_thumbnails()` and `compact_face_storage()` thumbnail writes onto `thumb_write_lock`, rejected relocating into `Original Images`, and checkpointed `semantic_vectors.db-wal` before copying in `migrate_database_directory()`.
- **Timeline, Search Filters, Geotag Privacy & DB Helpers (`src/db/timeline_queries.py`, `src/db/hybrid_sql_filters.py`, `src/db/smart_album_compiler.py`, `src/db/geotag_ops.py`, `src/db/filmstrip_queries.py`, `src/db/thumbnail_repository.py`, `src/db/folder_tree_ops.py`, `src/db/import_history_ops.py`):**
  - Updated `_visibility_where()` and `get_timeline_cover_candidates()` to include stack heads (`stack_parent_id IS NULL OR stack_parent_id = m.id`), and added `COALESCE(state, 0) >= 0` in `get_timeline_cover_face_boxes()`.
  - Updated open-ended `date_from`/`date_to` to use `COALESCE(m.date_taken, m.mtime, 0) != 0`, switched `month_day_ranges`, `exclude_month_day_ranges`, `date_taken` Smart Album rules, `time_of_day`, `on_this_day`, and `month` to UTC (`!= 0`), wrapped negated orientation checks in `dims_ok`, and escaped LIKE wildcards with `ESCAPE '\'` in `_phrase_match_clause()`, `build_literal_term_sql()`, and `compile_smart_text_column_rule()`.
  - Joined `folders` and filtered `monitor_mode != 'excluded'` / `is_private = 0` in `search_library_places()` (with `include_private: bool = False` and LIKE escaping) and `get_library_home_centroid()`, and excluded `(0, 0)` Null Island coordinates from `AVG(lat/lon)` and `refresh_offline_place_names()`.
  - Added `is_rejected` (`flag = -1`) and `mtime` date fallback in `fetch_filmstrip_records_by_ids()`, preserved input ID priority order in `ThumbnailRepository.get_first_cached_media_id()`, rejected self/descendant cycles in `move_folder_tree_paths()`, and ignored `date_taken == 0` in `load_import_dedup_index()`.
- **Left Nav Recently Added (`src/db/repository.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window_wiring.py`, `src/ui/main_window.py`):**
  - Added `recently_added` count to `get_favourite_and_flag_counts()`, added the built-in `Recently Added` node (suppressed when a saved `"Recently Added"` smart album row exists), icon, context-menu toggle, `builtin_smart_album_requested` signal wiring, and `smart_show_recently_added` `QSettings` persistence.

</details>

---

## Essentials Photo Gallery v0.42.0

**Essentials Photo Gallery 0.42.0** adds **Reload metadata from file**, permanent **Date added** tracking with a **Recently Added** view, a unified **Google Picasa** importer, **Import Workspace** and **Cloud Drives** improvements, ribbon quick toggles for theme and updates, and a polished **First-Run Setup Wizard**.

### What's New

- **Reload Metadata from File:** Right-click one or more photos or videos and choose **Scan → Reload metadata from file** to refresh ratings, rejected flags, captions, tags, GPS, and EXIF/XMP changes made in other apps (such as Lightroom, darktable, or Windows Explorer) without losing your albums, favourites, or edit history.
- **Date Added Tracking & Recently Added:** Newly scanned and imported photos permanently record when they were added to your library, with a new **Sort by → Date added** option, a **Date added** rule in Smart Albums, and a built-in **Recently Added** view to find fresh imports regardless of capture date.

### Improvements & Fixes

- **Pre-1970 Date Handling Across the App:** Fixed Windows pre-1970 date crashes and missing dates across Smart Search (`19 april 1966`, `april 19 1966`), saving pre-1970 searches as Smart Albums, Duplicate Finder grouping and cards, Batch Rename tokens, Properties, Slideshow captions, Markup stamps, Collage, and Highlights / Year in Review.
- **Keep View Tab When Returning to Gallery:** Clicking **Gallery**, toggling off **Albums**, **People**, or **World Map**, or pressing `Esc` from those views while on the **View** ribbon tab now keeps you on the **View** tab instead of switching back to **Home**.
- **Low-Resolution Empty Search Message:** Fixed the **"No items match your current search."** message clipping and overlapping **Try searching all photos and videos** on narrow or high-DPI screens.
- **Missing Add-on Prompts & Warnings:** Right-clicking to **Rescan for faces** or opening **Batch People Tagging** now warns clearly when InsightFace (or its face models) is missing, **Options → Re-scan All OCR** and **Folder Manager → Scan Folder for Text Now** prompt for RapidOCR without wiping existing OCR flags, and manual Semantic Search indexing reports a status message when the add-on is not installed.
- **Right-Pane Folder Breadcrumb:** Clicking a folder in the right **Information** pane now selects that folder just like clicking it in the left pane, keeping your active search and filters instead of clearing them.
- **People Suggestion Tooltip Contrast:** Fixed tooltips (such as hovering over a person's suggestion badge in **People** view) rendering with a black background behind dark text on Windows light themes.
- **Import Workspace Polish & Dimmed Duplicates:** Already-imported photos now stay visible by default—dimmed, unchecked, and labeled **Imported ✓** / **In library ✓** with tooltips explaining why they are unchecked—paired with a **New Only** toggle in the ribbon and filter menu (plus a **Show All Items** button when all items are already imported), larger readable text and higher-contrast dark-theme warning labels in the right Destination pane, a clean destination path box that keeps the final folder name intact with right-click **Open in File Explorer** and **Copy path**, and live comma-aware tag autocomplete in **Apply on Import → Tags**.
- **Provider-Grouped Cloud Drives in Import Sources:** The **Sources** sidebar now groups **OneDrive**, **Dropbox**, **Google Drive**, and **iCloud** under **Cloud Drives**, detects multiple Dropbox `Camera Uploads` folders, always shows mounted Google Drive roots even without a `Google Photos` folder, and adds a lazy-expandable folder tree with **Browse…**, **Pin to Sources**, and **Open in File Explorer** actions.
- **Unified Google Picasa Importer:** Combined the two Picasa dialogs into one **Import from Google Picasa…** dialog with a **My Library** / **Specific Folder…** toggle, a fast virtualized folder list with live progress and checkboxes, singular/plural metadata counts, right-click folder actions, chunked cancellable batch imports that save progress as they go, database-backed import tracking (clearing large folder lists from the Windows Registry), and a quiet startup banner when already-indexed library folders have pending Picasa metadata.
- **Quick Light/Dark Ribbon Toggle:** Added a compact contrast-circle button beside the Help and Options corner buttons in the ribbon to toggle between **Light Aero ↔ Dark Studio** and **Light Modern ↔ Dark Modern** while keeping your chosen icon pack unchanged.
- **Ribbon Update Indicator:** Added a subtle corner **↑ vX.Y.Z** pill beside the Light/Dark toggle whenever a newer non-skipped release is detected in the background, staying visible if you choose **Later** and opening the update dialog when clicked.
- **First-Run Setup Wizard Polish:** Step labels are now clickable buttons for jumping directly between steps, previewing a dark or light theme updates the Windows titlebar and add-on status badges live, the **Remove** folder button disables when nothing is selected, a short safety note confirms your folders and OneDrive cloud-only files stay untouched, and Step 3 now includes optional **ExifTool (~8 MB)** setup while disabling face model downloads when Face Recognition support is unavailable.

<details>
<summary>Full Technical Changelog</summary>

- **Reload Metadata from File (`src/core/metadata_reload.py`, `src/ui/main_window_commands.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`):**
  - Added Qt-free `reload_metadata_from_disk()` guarded by `is_cloud_only_stat()`, combining `extract_media_metadata()`, `read_xmp_from_file()`, and optional `ExifToolService` enrichment to refresh file-backed `media` columns, replace descriptive `media_tags`, sync confirmed XMP face regions, update `(mtime, size)`, clear `metadata_dirty = 0`, and prune `xmp_sync_worker._CONFLICT_SKIPPED` while preserving `added_at`, `is_favourite`, Pick `flag == 1`, album memberships, `recipe_json` / `recipe_file_sig`, `original_backup_path`, OCR text, semantic vectors, and `stack_parent_id`.
  - Added **Scan → Reload metadata from file** to Grid View and Single Image View context menus (photos and videos), with a `ThemeTokens`-styled conflict confirmation dialog (`apply_windows_dark_titlebar()`) when selected items have `metadata_dirty = 1` and background `QRunnable` execution for batches over 10 items.
- **Permanent `media.added_at` & Recently Added (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/import_workspace/import_ingest.py`, `src/db/hybrid_sql_filters.py`, `src/db/smart_album_compiler.py`, `src/ui/smart_album_dialog.py`, `src/ui/albums_view.py`, `src/ui/main_window_albums.py`):**
  - Added `media.added_at INTEGER`, `idx_media_added_at`, and one-time `schema_flags`-guarded backfill `backfill_media_added_at_v1` using `import_history.imported_at`, `mtime`, and `date_taken`.
  - Preserved `media.added_at` across `ON CONFLICT` updates via `COALESCE(media.added_at, excluded.added_at)` in `bulk_upsert_media()` and Import Workspace ingest.
  - Added `("Date added", "added_at")` to `SORT_BY_CRITERIA` and `query_media_records()`, extended `compile_smart_date_rule()` and `SMART_FIELD_SPECS` with `date_added`, and added the built-in **Recently Added** Smart Album card (`last_30_days`, sorted by `added_at`).
- **Pre-1970 Timestamps, Navigation & Add-on Guards (`src/utils/runtime_helpers.py`, `src/core/query_parser.py`, `src/core/smart_search_to_album.py`, `src/ui/main_window.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/grid_view.py`, `src/ui/folder_breadcrumb.py`, `src/ui/theme_tokens.py`):**
  - Added pure-stdlib `EPOCH_UTC`, `safe_fromtimestamp()`, and `safe_to_timestamp()` in `src/utils/runtime_helpers.py` and applied them across `smart_search_to_album.py`, `duplicate_finder_dialog.py`, `duplicate_finder_grid.py`, `duplicate_finder_widgets.py`, `duplicate_finder_focus.py`, `grid_model.py`, `batch_rename_dialog.py`, `properties_dialog.py`, `media_viewer.py`, `slideshow_view.py`, `video_frame_capture.py`, `create_tools.py`, `collage_workspace.py`, `highlights_scorer.py`, `year_in_review.py`, `gps_match_dialog.py`, and `gps_matcher.py` (removing `> 0` / `<= 0` / `> 100000000` guards that dropped negative epochs).
  - Added UTC fallback in `_local_day_ts_bounds()` for pre-1970 dates on Windows.
  - Added `preserve_view_tab: bool = False` to `show_grid_view()` and wired `trigger_thumbnail_view()`, `toggle_albums_view`, `toggle_people_directory`, `toggle_map_view`, and `Esc` returns from Albums/People/Map to keep `ribbon.tab_view` active when triggered from the **View** tab.
  - Switched `EmptyStateWidget.lbl_message` to full-width layout with `totalHeightForWidth(ow)` sizing in `_reposition_empty_state()`, and removed filter/search resets from `navigate_to_catalog_folder()`.
  - Added `FaceEngine.probe_status()` checks and `QMessageBox.information()` warnings in `rescan_faces_for_selection()` and `start_face_detection(prompt_if_missing=True)`; guarded **Options → Re-scan All OCR** and **Folder Manager → Scan Folder for Text Now** with `has_configured_ocr_engine()` / `prompt_and_download_rapidocr_addon()` before resetting flags; and reported a status message in `_start_semantic_worker(force=True)` when Semantic Search is unavailable.
  - Updated `popup_chrome_qss()`, `_build_tooltip_qss()`, `sync_app_tooltip_chrome()`, and `install_universal_tooltip_filter()` to target `QTipLabel` explicitly (with `background` and `border-radius: 0px`), disable `Qt.UIEffect.UI_FadeTooltip`, remove mid-`Show` `setStyleSheet("")` resets, and set `setAutoFillBackground(False)` alongside `WA_StyledBackground`.
- **Import Workspace Polish (`src/ui/import_workspace/import_panels.py`, `src/ui/import_workspace/tag_completer.py`, `src/ui/import_workspace/import_grid.py`, `src/ui/import_workspace/import_ribbon.py`, `src/ui/import_workspace/import_view.py`, `src/ui/dialogs.py`, `src/ui/secondary_view_factory.py`):**
  - Aligned `ImportDestinationPanel` and `ImportSourcesPanel` typography with `TagAndCaptionDock` (`10.5 pt` accent heading, `9 pt` section labels/controls/sources, `8.5 pt` preview/footer rows, `8 pt` bold badges) and replaced `tok.danger` on `chk_delete_after` and low-space `lbl_disk_space` with `#FCA5A5` (dark) / `#B91C1C` (light).
  - Styled `Import To:` (`#ImportPathBox` with leading folder icon and **Open in File Explorer** / **Copy path** context menu) and backup path (`#ImportBackupPathBox`), and upgraded `_format_elided_path()` to preserve the full leaf folder name.
  - Added `CommaTagCompleter` (`src/ui/import_workspace/tag_completer.py`) attached to `txt_apply_tags` with `refresh_tags_list()` reading `get_tag_tree()` / `get_recent_tags()`.
  - Flipped default `import/hide_imported` from `True` to `False` across `ImportWorkspaceView`, `import_ribbon.py` (relabeled `"New\nOnly"`), and `AppSettingsDialog` (**Options → Import**), synced an exclusive `All items` / `New items only` scope menu in `#ImportFilterBar`, updated `_ImportGridDelegate` with `0.48` opacity dimming, `Imported ✓` / `In library ✓` / `In library · edited` pills, `all imported` group suffixes, and tooltip explanations, and added zero-new-items banner and `Show All Items` empty-state feedback.
- **Cloud Drives Discovery & Lazy Provider Tree (`src/core/import_engine.py`, `src/ui/import_workspace/cloud_sources_tree.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/import_workspace/import_view.py`):**
  - Added pure-Python `list_cloud_subfolders()` (single-level `os.scandir()` skipping hidden/system directories) and `discover_cloud_roots()` returning deduplicated `(provider_key, display_name, root_path)` entries across OneDrive, Dropbox, Google Drive (`D:`–`Z:` `\My Drive`, `~/Google Drive[/My Drive]`, `~/My Drive`), and iCloud.
  - Expanded Dropbox and Google Drive upload detection to match `camera upload*`, `photos`, `pictures`, and `google photos` subdirectories while always exposing mounted roots to the UI.
  - Replaced flat `Cloud Uploads` with `CloudProviderCard` entries under **Cloud Drives**, featuring header-toggled lazy `QTreeWidget` expansion, concise subfolder labels, **Browse…**, right-click **Pin to Sources** / **Open in File Explorer**, and automatic `Recent Folders` tracking on subfolder selection.
- **Google Picasa Large-Library Overhaul (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/core/picasa_importer.py`, `src/ui/picasa_folder_table_model.py`, `src/ui/picasa_import_dialog.py`, `src/ui/picasa_auto_prompt.py`, `src/ui/dialogs.py`, `src/ui/main_window.py`):**
  - Added `folders.picasa_imported_mtime INTEGER` (idempotent `ALTER TABLE` migration), `get_folders_with_picasa_state()`, `get_picasa_imported_mtimes()`, `mark_picasa_folders_imported_db()`, and lazy one-time `migrate_legacy_picasa_qsettings_to_db()` removing legacy `picasa_imported_folders` / `picasa_imported_folder_mtimes` keys from `QSettings`.
  - Added `find_folder_picasa_ini()`, `scan_picasa_ini_file()` (direct INI read, zero `os.walk()`), `LibraryPicasaFolderRow`, throttled `scan_library_picasa_folders()`, and chunked `apply_picasa_import_batch()` (single cache preload for folders/people/tags/albums, per-chunk mtime persistence and `chunk_committed_cb`, single end-of-run `people.confirmed_count` recompute).
  - Unified `PicasaImportDialog` (`My Library` / `Specific Folder…` scope switcher, `QTableView` + `PicasaFolderTableModel` replacing `QTreeWidget`/`setItemWidget`, shared root prefix stripping, singular/plural formatting, live chunk updates, context menu, and `PicasaFoldersDialog` compatibility wrapper), consolidated **Options → Import** to one **Import from Google Picasa…** button, and added `PicasaLibraryBannerController` for non-intrusive stat-only post-startup discovery.
- **Ribbon Corner Light/Dark Toggle & Update Pill (`src/ui/theme_tokens.py`, `src/ui/wlpg_icons.py`, `src/ui/ribbon_qss.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`):**
  - Added `paired_light_dark_theme()` (`wlpg_aero ↔ dark`, `modern ↔ dark_modern`), `make_contrast_circle_icon()` (2× DPR `ThemeTokens`-styled half-filled circle), and `build_update_badge_qss()`.
  - Added `btn_ribbon_theme_toggle` (with `_update_theme_toggle_tooltip()` updated on init, `set_dark_mode()`, and `apply_theme_mode()`) and hidden-by-default `btn_ribbon_update_badge` (with `set_update_available()`) in the ribbon top-right corner strip.
  - Added `preserve_icon_theme: bool = False` to `PhotoGalleryMainWindow.apply_theme()`, wired `toggle_light_dark_theme` and `open_available_update` in `dispatch_ribbon_action()`, cached `_available_update_info` in `_schedule_startup_update_check()`, and cleared the badge when **Skip this version** is selected in `UpdateAvailableDialog`.
- **First-Run Setup Wizard Polish (`src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/main_window.py`):**
  - Replaced static step `QLabel`s with clickable `QPushButton`s wired to `_go_to_step()`, drove `_apply_wizard_theme()` and `_update_step_pills()` from `ThemeTokens` + `scrollbar_qss(theme_name=tok.name)`, and invoked `_apply_dialog_dark_titlebar()` live when `self.isVisible()`.
  - Disabled `btn_remove_folder` when `list_folders` has no selection via `_sync_remove_folder_btn()`, added full-path `item.setToolTip()` tooltips and a folder/OneDrive safety note on Step 2, and added `update_wizard_addons_theme()` to swap installed-status labels between `#4ADE80` (dark) and `#15803D` (light).
  - Added optional **ExifTool (`~8 MB`)** (`chk_download_exiftool`, `download_exiftool_requested()`) wired to `start_background_addon_download("exiftool")` in `open_first_run_setup_wizard()`, guarded `chk_download_face_models` when `FaceEngine.probe_status()` reports `insightface_installed == False`, and aligned Step 3 installed-status rows and the `Options → Add-ons` footer note.

</details>

---

## Essentials Photo Gallery v0.41.0

**Essentials Photo Gallery 0.41.0** adds per-view scroll memory and metadata-ignoring JPEG duplicate matching, overhauls Google Picasa importing, aligns **Options → Import** and the Import Workspace filter bar with the rest of the app, fixes Folder Manager subfolder cascading, and hardens Recycle Bin deletion, metadata write-back safety, and shutdown cleanup.

### What's New

- **Per-View Scroll & Focus Memory:** Switching between folders, albums, tags, people, dates, and locations remembers your scroll position, selection, and focus during the session without flashing the scroll tooltip. Live text searches and visual similarity results still start at the top, and clearing a search restores your previous position.
- **Ignore JPEG Metadata in Duplicate Finder:** Added an **Ignore JPEG metadata** toggle alongside **Exact** scanning so JPEG copies with identical image data match even when EXIF, XMP, IPTC, or comments differ. Motion Photo and Ultra HDR files with appended trailers stay distinct, and size-differing matches are labeled `Exact (meta diff)`.

### Improvements & Fixes

- **Faster, More Accurate Google Picasa Import:** Reused folder scan results to avoid extra disk walks, added improved decoding for older accented Picasa files, skipped OneDrive cloud-only placeholders, fixed ignored-face filtering and case-insensitive contact matching, batched database updates, and moved both Picasa dialogs to background workers with progress, cancel controls, `All` / `Pending only` filtering, `Locate contacts.xml…` prompts, `Updated` file tracking, and four-theme styling.
- **Aligned Import Workspace Filter Bar & Options → Import:** Styled the Import Workspace filter bar to match the main Gallery Search bar, added filename and file-size sorting alongside date taken, moved **Hide already imported** into the **Filter** menu to remove the duplicate toggle, synced **Options → Import** defaults live with the Import Workspace, and retired the legacy modal import dialog.
- **Folder Manager Subfolder Cascade Fix:** Fixed marking a folder Private or changing face, OCR, or AI policies with **Apply changes to subfolders automatically** so subfolders—including newly scanned or unlinked ones—inherit policies atomically.
- **Safer Recycle Bin Deletion & Sidecar Cleanup:** Stopped silent permanent-delete fallbacks when the Recycle Bin is unavailable (such as on network drives), showed clear error summaries when deletion fails, and trashed matching `.xmp` sidecars and originals backups when deleting duplicates.
- **Safer Metadata Write-Back & Conflict Detection:** Preserved Ultra HDR gain-map pointers in smartphone JPEGs, enforced atomic-only file replacement on write-back, and skipped files modified externally in other apps instead of overwriting them.
- **Rejected Rating (`-1`) Interop & Zero-GPS Filtering:** Preserved standard `-1` Rejected ratings across apps like darktable and Lightroom, and ignored blank `0, 0` GPS coordinates on import.
- **Faster Shutdown & Stability Fixes:** Coordinated background worker cleanup under a shared shutdown timeout, closed worker database connections on exit, fixed **Options → Database → Check Integrity** and RapidOCR download crashes, prevented Picasa policy changes from saving on **Cancel**, ignored `.picasaoriginals` backup folders, preserved lens metadata during live watching, skipped unchanged OneDrive placeholders, and fixed document/screenshot scoring during thumbnailing.

<details>
<summary>Full Technical Changelog</summary>

- **Safety, Metadata Write-Back & Interop (`src/ui/trash_helpers.py`, `src/workers/xmp_sync_worker.py`, `src/utils/xmp_parser.py`, `src/utils/media_metadata.py`, `src/core/exiftool_service.py`, `src/core/originals_vault.py`):**
  - Added `src/ui/trash_helpers.py` (`load_send2trash`, `trash_file_safe`, `trash_sidecars_and_backup`, `format_trash_failure_summary`, `show_trash_failures_warning`), removed silent `unlink()` fallbacks across `main_window.py`, `duplicate_finder_dialog.py`, `compare_view.py`, and `delete_original_backup(..., use_trash=True)`, and trashed matching `.xmp` sidecars and vault backups on duplicate removal.
  - Added `_patch_mpf_app2_payload()` in `_inject_xmp_and_exif_into_jpeg_lossless()` to update CIPA DC-007 `APP2` `MPF\x00` offsets on Ultra HDR JPEGs, removed the non-atomic fallback in `_safe_atomic_replace()`, and added external-edit conflict detection (`2.0 s` mtime tolerance, exact `size` match) with in-session `_CONFLICT_SKIPPED` tracking.
  - Preserved `xmp:Rating="-1"` round-tripping for `is_rejected` (mapping `-1` to `rating=0, is_rejected=1` on read), filtered Null Island GPS coordinates (`abs(lat) < 1e-5 and abs(lon) < 1e-5`), and coordinated shutdown cancellation under a shared `1.8 s` monotonic deadline.
- **Scroll Memory & JPEG Duplicate Matching (`src/ui/view_scroll_memory.py`, `src/ui/grid_view.py`, `src/core/duplicate_finder.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/ribbon_toolbar.py`):**
  - Added `ViewScrollMemory` (in-session `OrderedDict` LRU capped at `128` views, `500` selected IDs) keyed by `FilterQuerySpec`, returning `None` for text search and ranked similarity views; added `set_scroll_y_silent()`, `capture_top_visible_anchor()`, and `focus_media_id` support in `ThumbnailGridView`.
  - Added `fast_jpeg_image_hash()`, `full_jpeg_image_hash()`, and `_hash_jpeg_scan_data()` skipping `APP0..APP15` and `COM` segments while hashing image-defining markers, entropy scans, and post-`EOI` trailers; added `metadata_ignored` on `DuplicateGroup`, `ignore_jpeg_metadata` on `DuplicateDetectionEngine`, and persisted `ui/dup_ignore_jpeg_metadata`.
- **Google Picasa Engine & Dialogs (`src/core/picasa_importer.py`, `src/ui/picasa_auto_prompt.py`, `src/ui/picasa_import_dialog.py`, `src/workers/scanner_thumb_worker.py`):**
  - Added `utf-8-sig` → `cp1252` fallback decoding, `ffffffffffffffff` ignored-face filtering with case-insensitive contact lookup, `find_picasa_contacts_xml()`, `is_cloud_only_file()` guards, `cancel_check`/`progress_cb`, and `count_plan_catalog_matches()`; upgraded `apply_picasa_import()` with `star_mode`, `overwrite_captions=False`, tag reuse via `find_tag_by_leaf_name()`, single-transaction per-folder face inserts with bulk `confirmed_count` refresh, and album descriptions.
  - Piggybacked `FolderSyncWorker.discovered_picasa_dirs` into `PicasaAutoPromptController.maybe_prompt()`, deferred discoveries arriving while open, triggered `_start_async_avatar_backfill()` when faces are imported, tracked `picasa_imported_folder_mtimes` (`Updated` status), moved both dialogs onto background workers with progress/cancel, and added `All` / `Pending only` filtering, `Locate contacts.xml…` prompts, in-place row updates, and 4-theme `ThemeTokens` styling.
- **Folder Manager Cascade & Scanner/Options Fixes (`src/db/folder_tree_ops.py`, `src/db/repository.py`, `src/ui/folder_manager_dialog.py`, `src/workers/scanner_thumb_worker.py`, `src/workers/folder_watcher.py`, `src/ui/dialogs.py`):**
  - Added `normalize_folder_path()`, `collect_descendant_folder_ids()`, and `lookup_inherited_folder_policy()` combining `parent_id` traversal with trailing-slash-bounded path prefix matching; inherited parent policies on `upsert_folder()` **INSERT** only; added atomic `cascade_subfolders=False` expansion in `update_folders_policy_batch()`.
  - Ignored `.picasaoriginals` directories in `IGNORED_DIR_NAMES`, restored `compute_doc_screen_score()` execution in `ThumbnailDecodeWorker`, added `lens_model` to `_enrich_and_upsert_media()`, skipped unchanged cloud-only placeholders in `DeltaSyncWorker`, fixed RapidOCR download label binding, and stopped `AppSettingsDialog._apply_dialog_theme()` from persisting Picasa policy changes before OK/Apply.
- **Import Workspace Alignment & Retirement (`src/ui/search_scope_bar.py`, `src/ui/import_workspace/import_view.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/dialogs.py`):**
  - Exported shared `make_scope_pill_icon()`, `scope_bar_container_qss()`, `scope_search_input_qss()`, and `scope_pill_qss()` from `src/ui/search_scope_bar.py` and rebuilt `ImportWorkspaceView.filter_strip` (`#ImportFilterBar`) on top of them with `"90d"` date filtering, `"date"`/`"name"`/`"size"` sorting (`import/sort_by`, `import/sort_newest_first`), and bidirectional `hide_imported_changed` ribbon sync (removing inline `chk_hide_imported`).
  - Replaced **Options → Import** destination combo with `ElidedPathField` synced live with `get_app_settings()` keys (`import/dest_root`, `import/folder_template`, `import/filename_template`, `import/group_by`, `import/hide_imported`, `import/delete_after_import`) via `reload_settings()`, and removed legacy `src/ui/import_dialog.py`.
- **Modular Extractions & Runtime Hygiene (`src/db/smart_album_compiler.py`, `src/db/thumbnail_repository.py`, `src/ui/ribbon_markup_tab.py`, `src/ui/main_window_wiring.py`, `src/ui/main_window_map_controller.py`, `src/ui/folder_breadcrumb.py`):**
  - Extracted the Smart Album SQL compiler and `ThumbnailRepository` from `src/db/repository.py`, the Markup contextual tab methods from `src/ui/ribbon_toolbar.py`, and status/signal wiring plus lazy `WorldMapView` controller methods from `src/ui/main_window.py` (preserving cold-boot lazy loading).
  - Closed thread-local DB connections on worker exit, removed a shadowed `bind_selection_summary_async` definition, guarded lazy viewer/duplicate-finder access, restored `MediaCardDelegate.heart_rect()` compatibility, fixed missing imports across viewer/editor/Create Studio modules, and tightened `FolderBreadcrumbWidget` leaf elision margin.

</details>

---

## Essentials Photo Gallery v0.40.0

**Essentials Photo Gallery 0.40.0** replaces the modal import wizard with a full-window **Import Workspace** featuring persistent duplicate tracking, cloud-safe source discovery, RAW+JPEG pairing, and safer camera transfers, alongside **per-layout detail overlays in Tiles, Mosaic, and Masonry** and broad stability and performance fixes.

### What's New

- **Full-Window Import Workspace & Contextual Ribbon:** Introduces a three-pane virtualized workspace with an always-visible **Devices & Drives** section, collapsible grouping (**Date**, **Month**, **Source Folder**, or **None**), inline event naming with location suggestions, quick date filters, newest/oldest sorting, group-header context actions, a full-height three-column **Destination Preview** (`Exists ✓` / `New` with click-to-scroll), free disk space readout with low-space warning, card zoom, and a contextual **Import** ribbon tab.
- **Persistent Import History & 3-Tier Duplicate Detection:** Remembers previously imported files so rescans distinguish new files, already-imported files (even if renamed or resized), exact library matches, and library files modified by tagging or editing.
- **Cloud-Safe Source Discovery & Previews:** Detects cameras, phones, removable drives/SD cards (scoping `DCIM` by default with **Scan entire drive…**), OneDrive, Dropbox, Google Drive, iCloud Photos, pinned folders, and recent folders without downloading cloud-only placeholders, while loading OneDrive preview thumbnails on demand.
- **RAW+JPEG Pairing & Custom Templates:** Pairs matching RAW and JPEG files into one card with Both / RAW only / JPEG only modes, puts single-layer folder presets first, supports case-insensitive `{YYYY}`, `{YY}`, `{MM}`, `{DD}`, `{MMM}`, and `{MMMM}` tokens, and saves custom folder and filename presets.
- **Pre-Import Culling & Apply on Import:** Separates import checkmarks from review highlighting (`Ctrl+Click` / `Shift+Click`), adds `Spacebar` Quick Preview, `Ctrl+,`/`Ctrl+.` lossless rotation, `0–5` ratings, `Z`/`X` Pick and Reject shortcuts, collapsible **Apply on Import** and **More Options** drawers, and background catalog ingest with a **View Imported Photos** banner.
- **Per-Layout Detail Overlays:** **View → Show details** now keeps separate saved profiles for **Grid** and **Tiles / Mosaic / Masonry**, wrapping file details onto two compact lines over a dark bottom gradient scrim while keeping the Ribbon and right-click menu in sync.

### Improvements & Fixes

- **Safer MTP/PTP Camera Transfers & Resume:** Stages camera transfers into temporary files with size verification and retry before moving into place, cleans up partial files on error, shows an inline resume banner after USB disconnects, prioritizes `DCIM` during scans, and supports hot-plug detection.
- **Large Cloud Source Banner:** Shows a non-blocking banner with **Select Last 30 Days Only** when a scanned source has more than 500 new items or over 10 GB selected.
- **Icons, Chevrons & Tooltip Contrast:** Replaced Unicode emoji and arrow characters with vector icons and a shared chevron across Import, Batch People Tag, OCR, and Fine Tune drawers; redrew Classic Aero **Rotate Left/Right** icons; and fixed black tooltip backgrounds on Windows 11 light themes.
- **Faster Import, 3D Cinematic & Colour Pop Opening:** Moved offline location lookup, folder collision checks, **3D Cinematic** depth prep, and **Colour Pop** subject detection to background workers, loaded the Import Workspace lazily, and added Windows Shell frame thumbnails for local videos.
- **Search, Timeline & Crash Fixes:** Added a removable **Subject** chip to the Search bar, fixed the **Find → Date taken** popover reopening when clicked to close, fixed first-launch Timeline index clipping behind the scrollbar, fixed crashes in **Edit → Exposure/Colour** and large World Map clusters, fixed clipped welcome text on empty libraries, and merged legacy `%LOCALAPPDATA%\PhotoGallery` libraries safely even when only logs or an empty stub exist.

<details>
<summary>Full Technical Changelog</summary>

- **Import History Ledger & Engine (`db/schema.sql`, `src/db/import_history_ops.py`, `src/core/import_engine.py`, `src/utils/wpd_mtp.py`):**
  - Added `import_history` table with indexes (`idx_import_history_name_size`, `idx_import_history_size_date`) and extracted `ImportHistoryRepoMixin` (`record_import_history_entry()`, `load_import_dedup_index()`).
  - Implemented Qt-free `src/core/import_engine.py` with `ImportSourceInfo` (`cloud_root`, `drive_root`, `is_pinned`), `ImportCandidate`, `ImportPlanEntry`, `ImportTransferSummary`, `discover_import_sources()`, `DCIM`-scoped removable drive discovery, path deduplication/label disambiguation, `classify_duplicate_status()`, `scan_folder_candidates()`, `pair_raw_jpeg_candidates()`, case-insensitive date tokens (`{YY}`, `{MMM}`, `{MMMM}`), per-directory `os.scandir()` caching in `plan_import_destinations()`, `suggest_group_location_name()`, and `execute_import_plan()`.
  - Hardened `src/utils/wpd_mtp.py` with `MtpDisconnectedError`, `DCIM`-first queue ordering, lazy `MtpDeviceSession.fetch_thumbnail()`, and atomic temp-sibling staging with byte-size verification, retry, mtime restoration, and cleanup in `copy_object_to_file()`.
- **Import Workspace UI & Cloud Thumbnails (`src/ui/import_workspace/`, `src/ui/secondary_view_factory.py`, `src/ui/batch_people_zoom_helpers.py`, `src/utils/shell_thumbnail.py`):**
  - Built lazy `ImportWorkspaceView`, `ImportSourcesPanel` (always-visible **Devices & Drives** section, pinned/hidden source management, `scan_entire_drive_requested`), `ImportGridView` (decoupled `_highlighted_ids` review selection, group-by `date`/`month`/`folder`/`none`, group-header context menu, `scroll_to_item_id()`), and `ImportDestinationPanel` (middle-elided paths, custom preset persistence under `import/*`, 3-column `_PreviewFolderRow`, `shutil.disk_usage()` readout).
  - Added `btn_date_filter`, `btn_sort_order` (`import/sort_newest_first`), tone-styled status banners (`info`/`success`/`warning`), and large-source safety banner (`> 500` items or `> 10 GB`).
  - Added `get_shell_thumbnail_bgra_status()` handling `WTS_E_EXTRACTIONPENDING` for non-hydrating OneDrive cloud-only previews and local video frame thumbnails, and fixed `import_ingest.py` to resolve custom presets via `get_user_preset_recipe()`.
- **Per-Layout Detail Overlays & Scrim (`src/ui/grid_scrim_overlay.py`, `src/ui/ribbon_detail_sync.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_qss.py`, `src/ui/app_state_helper.py`):**
  - Split detail tracking into independent `_grid_visible_details` (`visible_details`) and `_photo_layout_visible_details` (`photo_layout_visible_details`) profiles, updated `btn_layout_mosaic_drop` label per layout, and softened dark-theme checked borders.
  - Added `src/ui/grid_scrim_overlay.py` rendering bottom `QLinearGradient` scrim overlays in `tiles`/`mosaic`/`masonry` with compact 2-line metadata, interactive star bar, and duplicate badge suppression.
- **Icons, Chevrons, Popovers & Tooltip Chrome (`src/ui/theme_tokens.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/search_scope_bar.py`, `src/ui/date_heatmap_popover.py`, `src/ui/grid_view.py`):**
  - Added `draw_chevron()` / cached `make_chevron_icon()` across Import, Batch People Tag, OCR, and Fine Tune drawers; added `"cloud"`, `"deselect_all"`, `"hide_imported"` icons; and redrew `rotate_ccw` / `rotate_cw`.
  - Fixed Windows 11 black tooltip rendering in `theme_tokens.py`, added `subject_clear_requested` chip in `SearchScopeBar`, fixed `DateHeatmapPopover` reopen-on-click via `DelayedPopup` and an anchor-dismiss guard, and reserved vertical scrollbar width in `ThumbnailGridView._sync_scrubber_rail()`.
- **Crash, Query & Migration Fixes (`src/ui/main_window.py`, `src/db/repository.py`, `src/ui/create_studio/`, `src/utils/paths.py`, `src/ui/welcome_overlay.py`, `photogallery.spec`):**
  - Switched `_on_exposure_menu_about_to_show()` and `_on_color_menu_about_to_show()` to PySide6 `bytes(qimg.constBits())`, replaced `> 500` `IN (...)` clauses in `repository.py` with `json_each(?)`, moved `prepare_3d_parallax_layers()` and `estimate_subject_mask()` to background workers, skipped redundant theme repaints on Import open, updated `migrate_legacy_appdata_if_needed()` to handle stub target folders, fixed empty-library text clipping, and updated `photogallery.spec`.

</details>

---

## Essentials Photo Gallery v0.39.0

**Essentials Photo Gallery 0.39.0** introduces **Gallery-mode Quick Adjustments with live hover previews**, a unified 15-look **Curated Film Looks** catalog, and reusable **Custom User Edit Presets**, alongside **Single Person View Masonry/Face Crops fixes**, four-theme People Directory polish, larger secondary-view zoom, Quick Access Toolbar updates, and unified `EssentialsPhotoGallery` app data storage.

### What's New

- **Gallery-Mode Quick Adjustments & Live Hover Previews:** Hid canvas-only tools from the Edit ribbon in Grid View while keeping Auto adjust, Straighten, Colour, Exposure, Copy/Paste edits, Effects, and Revert to original accessible. Hovering Effects, Exposure, Colour, or saved user presets previews changes live on up to 12 visible selected thumbnails without disk reads, with untouched originals backed up for revert.
- **Curated Film Looks & Unified Catalog:** Unified the Ribbon **Effects** gallery and Fine Tune **Look** dropdown onto one 15-look catalog—upgrading **Classic Chrome**, **Warm Portrait**, **Vivid Landscape**, **Matte Vintage**, **Acros B&W**, and **Cool Cinema** while adding **Classic Neg**, **Kodak Gold 200**, **Soft Editorial**, **Grand Pastel**, **CineStill 800T**, and **Ilford HP5 B&W**.
- **Custom User Edit Presets:** Save, rename, and delete reusable editing recipes from Fine Tune → **Presets**, preview and apply them from **My Presets** in the Ribbon **Effects** menu, and automatically preserve each photo's crop, straighten, perspective, and selective points.

### Improvements & Fixes

- **Single Person View Masonry & Face Crops:** Fixed blank thumbnails when scrolling large **Masonry** or **Mosaic** galleries, refreshed visible thumbnails after header resizes, synced the **Full Photos** / **Face Crops** toggle on refresh, and cleared stale scaled thumbnail caches on mode/layout changes.
- **Person Header Suggestion Counts & Live Sync:** Inline confirm/reject actions now update the grid, header photo count, and Left Navigation counts together, show the true total pending suggestion count (*Showing 8 of N suggestions*), and decode cached face crops reliably.
- **People Directory Theme Polish & Responsiveness:** Styled the person header bar, suggestion cards, sort dropdown, context menus, and **Merge People** dialogs across all four themes with dark title bars, moved merge centroid recalculation off the UI thread, aligned Named/Unnamed column spacing, closed worker DB connections, and made fallback avatar colors deterministic.
- **Larger Secondary-View Zoom & QAT Menus:** Raised maximum card/avatar zoom by 30% in **Timeline**, **People**, and **Albums**, added **Albums View** and **People View** to Quick Access Toolbar customize/right-click menus, and fixed a ribbon height gap when toggling layouts or removing the scope bar.
- **Gallery Quick-Edit, Storage & Date Dialog Fixes:** Fixed Gallery **Auto Straighten** angle saving, **Auto Adjust** option preservation, legacy look aliases, and missing `.cube` LUT detection; unified settings and local data under `%LOCALAPPDATA%\EssentialsPhotoGallery` with automatic first-launch migration; and expanded **Change Time Taken** filename parsing (day-first, WhatsApp, screenshot, `FB_IMG`) with a fixed `560 px` four-theme layout and decoupled modified-time updates.

<details>
<summary>Full Technical Changelog</summary>

- **Gallery Quick Adjustments & Hover Previews (`src/ui/grid_quick_edit_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_widgets.py`, `src/ui/grid_view.py`):**
  - Added `GridQuickEditPreviewController` (cached-only hover preview on up to 12 visible selected cards), `apply_quick_edit_in_grid()` (vault backup, recipe save, EXIF/ICC preservation), `revert_selection_in_grid()`, `refresh_grid_edit_swatch_thumbnails()`, and `selection_can_copy_and_revert()`.
  - Hid canvas-only Edit ribbon controls in Grid View and added `MediaCardDelegate._edit_preview_pixmaps` overrides cleared on hide or selection change.
- **Unified Film Looks & Custom User Presets (`src/imaging/look_catalog.py`, `src/imaging/film_looks.py`, `src/imaging/opencv_engine.py`, `src/imaging/recipe_persistence.py`, `src/core/edit_presets.py`, `src/ui/edit_presets_ui.py`):**
  - Added pure-stdlib `src/imaging/look_catalog.py` (`BUILTIN_LOOKS`, `LOOK_ALIASES`, `canonical_look_id()`) and vectorized float32 `src/imaging/film_looks.py` powering 15 looks across Ribbon, Fine Tune, and viewer thumbnails; fixed `auto_straighten` writing `recipe.straighten_deg`, `auto_adjust` copying all 15 fields, and `cube:`/`lut:` missing-LUT checks.
  - Added Qt-free `src/core/edit_presets.py` persisting `UserEditPreset` records atomically to `edit_presets.json` with `sanitize_recipe_for_preset()` stripping geometry/selective/mask fields, plus `ThemeTokens`-styled `PresetNameDialog` and **My Presets** UI wiring in `src/ui/edit_presets_ui.py`.
- **Single Person View & People Directory (`src/ui/grid_view.py`, `src/ui/person_header_bar.py`, `src/ui/people_directory_view.py`, `src/ui/people_grid_canvas.py`, `src/db/repository.py`):**
  - Fixed `ThumbnailGridView.visible_media_ids()` ordering for `_mosaic_raw`, scaled `buf_px` for Mosaic/Masonry, added `MainWindow._prefetch_visible_thumbnails()`, cleared `_scaled_pixmap_cache` on layout/view-mode changes, and stripped `PG64THMB` headers in `_generate_face_crop_webp()`.
  - Added `suggestions_updated` / `wire_person_header_signals()` and `count_unconfirmed_suggestions_for_person()`; themed `PersonHeaderBar`, `MergePeopleDialog`, `_MergeConfirmDialog`, and `_UnnamedPersonCard` context menus via `ThemeTokens`; moved merge centroid math off-thread; replaced `hash()` with `zlib.crc32()` in `_initials_color()`; and aligned `_calc_cols()` spacing.
- **Secondary Zoom, QAT & Branding Migration (`src/ui/timeline_view.py`, `src/ui/albums_view.py`, `src/ui/ribbon_qat_helpers.py`, `src/utils/paths.py`, `src/ui/app_state_helper.py`, `src/core/date_repair.py`, `src/ui/change_time_dialog.py`):**
  - Raised max zoom 30% in Timeline (`340` → `442`), People (`180` → `234`), and Albums (`280` → `364`); extracted `src/ui/ribbon_qat_helpers.py` for QAT **Albums**/**People** entries; fixed Ribbon vertical sizing via `_sync_ribbon_height()`.
  - Standardized storage under `%LOCALAPPDATA%\EssentialsPhotoGallery` and `QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")` via `migrate_legacy_appdata_if_needed()` and `migrate_legacy_qsettings_if_needed()` (skipped under `PYTEST_CURRENT_TEST`); updated `installer.iss` and `ChangeTimeTakenDialog`.

</details>

---

## Essentials Photo Gallery v0.38.0

**Essentials Photo Gallery 0.38.0** overhauls **Duplicate & Burst Finder** with virtualized Side-by-Side and Grid views, redesigns the **Smart Album Builder** with rolling relative dates and per-album view defaults, adds **collapsed-ribbon floating flyouts**, aligns **Date Taken** filtering for undated files, and hardens **USB camera (MTP/PTP) discovery**.

### What's New

- **Redesigned Smart Album Builder:** Compact four-theme layout with a segmented **All rules (AND)** / **Any rule (OR)** toggle, inline connectors, categorized fields, rolling relative date presets (*Today*, *Last 7 days*, *Last 30 days*, *This year*), new **Album** and **Date modified** rules, lens/album autocomplete, and optional per-album **Sort by**, **Order**, and **Group by** defaults.

### Improvements & Fixes

- **Photo-First Duplicate & Burst Finder:** Streamlined the **Duplicates** Ribbon with **Scope**, combined **Scan Now / Stop Scan**, **Side-by-Side** / **Grid** toggles, filter-scoped **Auto-Select**, and **Move/Delete Selected**; added a searchable **Choose Folder or Album** dialog and pre-scan card; rebuilt **Side-by-Side** with a virtualized group list, savings bar, metadata headers with safe unchecked checkboxes, synced zoom/pan, inline video controls, and keyboard triage; and virtualized **Grid** mode with viewport-only thumbnail loading.
- **Consistent Date Taken Filtering:** Clicking a year or month in the **Date taken** sidebar, heatmap, or Visual Timeline now shows the same undated photos and screenshots grouped under that date in the Gallery grid, while **Missing capture date** continues targeting files without an embedded capture date.
- **Geotag, Face Outlier, Cleanup & Private Folder Fixes:** Fixed undoing map geotags, restored face-tag outlier detection for people with 10+ confirmed photos, fixed thumbnail orientation cleanup for paths containing apostrophes, cleaned up cached thumbnails when removing folders with 1,000+ items, and excluded locked Private Folders from map bounds, clusters, year filters, album covers, and flag counts.
- **USB Camera (MTP/PTP) Import Hardening:** Fixed camera discovery returning zero items, read PTP capture timestamps accurately, skipped auto-scanning fixed drives without `DCIM`, cancelled active scans on source switch or close, and styled the Import dialog across all four themes.
- **Collapsed Ribbon Flyouts:** Fixed the title-bar height jump and leftover bottom strip when minimizing the ribbon; single-clicking a collapsed tab opens a themed floating flyout, and double-clicking restores the ribbon.

<details>
<summary>Full Technical Changelog</summary>

- **Duplicate Finder Virtualized Views (`src/ui/duplicate_finder_grid.py`, `src/ui/duplicate_finder_focus.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/duplicate_finder_widgets.py`, `src/ui/ribbon_toolbar.py`):**
  - Added virtualized `DuplicateGridView` (`_DupGridModel` / `_DupGridDelegate`) replacing the widget-based `QScrollArea` grid with viewport-only `get_webp_blobs_batch` loading and scroll-preserving scan updates.
  - Rebuilt `DuplicateFocusStage` with `_FocusGroupListModel` / `_FocusGroupDelegate`, `_StorageSavingsCard`, per-pane metadata headers (`chk_select`, `btn_delete_single`), `set_sync_zoom()`, inline `QtMultimedia` video playback, and async thumbnail backfill; streamlined `RibbonToolbar._build_duplicates_tab()` and `stop_scan(refresh=False)`.
- **Smart Album Builder & View Defaults (`src/ui/smart_album_dialog.py`, `src/db/hybrid_sql_filters.py`, `src/ui/main_window_albums.py`):**
  - Redesigned `SmartAlbumDialog` with `ThemeTokens`, `SmartAlbumDefaultsCard`, segmented AND/OR toggle, inline `_RuleConnectorWidget`, categorized `SMART_FIELD_SPECS`, debounced live preview, and autocomplete loading.
  - Added `compile_smart_date_rule()` (`in_relative` presets, `date_modified`), `compile_smart_album_rule()` (`album` membership), and `apply_smart_album_view_defaults()`.
- **Repository Isolation & Effective Date Alignment (`src/db/repository.py`, `src/db/timeline_queries.py`):**
  - Aligned `query_media_records()`, `get_date_tree_counts()`, and `timeline_queries.py` on `COALESCE(m.date_taken, m.mtime, 0)` matching `idx_media_effective_date`, keeping `missing_date_taken` strictly on `(m.date_taken IS NULL OR m.date_taken = 0)`.
  - Fixed `restore_geotag_map()`, multi-era sub-centroid scoring in `get_face_tag_outliers()`, chunked `IN (...)` deletes/updates (`900` IDs), parameterized `ATTACH DATABASE ?` in `purge_mismatched_orientation_thumbnails()`, `is_cloud_only_file()` guards, `COALESCE(scan_ocr, 0)` defaults, and `_private_folder_clause("f")` across map/cover/flag queries.
- **WPD MTP/PTP & Collapsed Ribbon Flyouts (`src/utils/wpd_mtp.py`, `src/ui/import_dialog.py`, `src/ui/ribbon_flyout.py`, `src/ui/ribbon_toolbar.py`):**
  - Fixed `_get_values_guid()` COM vtable index (`22` → `28`), added `WPD_OBJECT_DATE_AUTHORED` and PTP ISO-basic timestamp parsing, filtered Windows drives with `GetDriveTypeW()`, and added scan cancellation with `ThemeTokens` styling.
  - Added `RibbonFlyoutController` mirroring Ribbon QSS across all 4 themes for single-click collapsed-tab flyouts, and fixed `RibbonToolbar.minimumSizeHint()` / `_collapsed_tab_height()`.

</details>

---

## Essentials Photo Gallery v0.37.0

**Essentials Photo Gallery 0.37.0** overhauls **Compare / Light Table**, **World Map**, **Albums**, **People**, **Visual Timeline**, **Find Duplicates & Bursts**, **Single Image View**, **Create Studio**, **Batch People Tag**, and shared dialogs with unified four-theme styling, consistent zoom controls, coalesced Picasa auto-import, and broad OneDrive cloud-file protection.

### What's New

- **Compare / Light Table Overhaul:** Added a live mini RGB histogram per pane, a virtualized drag-to-pane filmstrip with rating badges, Solo mode (`1`–`4` or `Return`) and drag-to-swap panes, smart 3-Up and 2×2 Quad auto-pull, camera-EVF autofocus brackets (`A`), and a neutral dark backdrop with a shared info strip.
- **Dark World Map & Left-Nav Scoping:** Added a Dark map style and dark-themed popups, live Left Navigation scoping while keeping the map open, a cluster popup **Zoom in** button, and smoother panning with a low-res underlay and pole clamping.
- **Boxless Fanned Albums View:** Redesigned **Albums** with boxless fanned 3-photo stacks, built-in **Favourites**, **Picked**, and **Rejected** Smart Album cards, Zoom Slider/`Ctrl+Wheel` resizing, and background thumbnail loading.
- **People & Visual Timeline Zoom:** Added status-bar Zoom Sliders and `Ctrl+Wheel` scaling across **People** and **Visual Timeline**, clickable `+N` suggestion badges in **People**, and `‹` / `›` year stepping in **Visual Timeline**.
- **Duplicate Clusters, Scope Drawer & Card Zoom:** Redesigned **Find Duplicates & Bursts** with wrapping group clusters, slim headers, green `Keep` vs. dimmed `Remove` styling, differing-field highlights, a collapsible **Scope** drawer, and Zoom Slider/`Ctrl+Wheel` card resizing.
- **EVF AF Brackets & Ranked People Suggestions:** Pressing `A` in Single Image View draws camera-EVF corner brackets matching Compare View, and **Tag someone** ranks exact, prefix, word-boundary, and most-tagged people first.
- **Coalesced Picasa Auto-Import:** Groups newly discovered Picasa folders into one summary prompt (**Import All**, **Review Folders…**, **Not Now**, **Remember this choice**) with a persistent policy setting in **Options → Import**.

### Improvements & Fixes

- **Four-Theme Consistency & Dark Title Bars:** Styled **Find Duplicates**, **Tag someone**, **Adjust face box**, floating Crop/Spot Fix toolbars, **Create Studio** inspectors and scrollbars, **Batch People Tag**, **Print Pictures**, **Manage Tags**, **GPS Matcher**, **Date taken** popover, and modal dialogs across all four themes with matching dark title bars.
- **OneDrive Cloud Protection & Non-Blocking Work:** Added cloud-only placeholder guards across Compare, Export, Slideshow, Print Pictures, Panorama, GPS Matcher, Batch People previews, and Single Image View, and moved Options integrity checks off the UI thread.
- **View & Editor Fixes:** Fixed **View area in grid** map counts, repeat album clicks, Timeline heatmap legend and cover cycling, video seek-bar styling on theme switch, region-mask overlay caching, custom crop aspect ratio, 3D relight gizmo repaints, Create Studio bottom tray auto-sizing and horizontal wheel scrolling, **Batch People Tag** Outlier/Missing Face Box actions and upright `Space` previews, upright **Print Pictures** with custom photo paper sizes, and duplicate dropdown arrows on Modern ribbon buttons.

<details>
<summary>Full Technical Changelog</summary>

- **Compare, World Map, Albums, People & Timeline (`src/ui/compare_widgets.py`, `src/ui/compare_view.py`, `src/ui/map_view.py`, `src/ui/albums_view.py`, `src/ui/people_directory_view.py`, `src/ui/timeline_view.py`):**
  - Extracted async decode workers, EVF AF/RGB histogram painters, and virtualized `CompareFilmstripBar` into `src/ui/compare_widgets.py` with Solo mode, drag-to-swap, and Recycle Bin delete.
  - Added Dark map style, pole clamping/underlay, Left Nav scoping, and fixed **View area in grid** counts in `WorldMapView`; redesigned `_AlbumStackCard` with boxless fanned stacks, built-in Smart cards, async `_AlbumsDataWorker`/`AlbumCoverBackfillWorker`, and in-place refresh; added zoom sliders and `Ctrl+Wheel` across People and Timeline with `RankedPeopleCompleter` and year stepping.
- **Duplicate Finder & Single Image View (`src/ui/duplicate_finder_widgets.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`):**
  - Extracted `_FlowLayout`, `_ImageComparisonCard`, `DupGroupCluster`, and `_WLPGSectionHeader` into `src/ui/duplicate_finder_widgets.py`; added `btn_scope_toggle` (`ui/dup_scope_visible`), card zoom sync, batch WebP fetching, and 4-theme `apply_theme_mode()`.
  - Extracted viewer QSS and `build_af_bracket_path()` into `src/ui/media_viewer_theme.py`; fixed region-mask proxy lookup, 3D light gizmo `graphics_view` references, `set_crop_custom_ratio()`, EVF corner brackets, ranked **Tag someone** popup, and cloud-only guards.
- **Create Studio, Batch People & Coalesced Picasa (`src/ui/bottom_filmstrip_dock.py`, `src/ui/create_studio/`, `src/ui/batch_people_view.py`, `src/ui/picasa_auto_prompt.py`):**
  - Auto-sized `BottomFilmstripDock.set_tray_widget()` (`[128, 176]` px) and added `_HorizontalWheelScrollArea` + `configure_studio_combobox()` in `shared_widgets.py`; fixed `CollageWorkspace` cleanup, debounced `CinematicWorkspace` intensity, raised `PhotoFuseWorkspace` cap to `8`, and sped up `PanoramaWorkspace` strip loading.
  - Fixed `_PersonGroupSectionWidget._owner_view()`, upright cloud-safe `_FaceQuickPreviewDialog`, and `outlier_filter_bar` theming; added `1200 ms` coalescing debounce to `PicasaAutoPromptController` backed by `picasa/auto_import_policy` (`"ask"`/`"auto"`/`"never"`).
- **Dialogs, Slideshow, Print & Ribbon Polish (`src/ui/dialogs.py`, `src/ui/slideshow_view.py`, `src/ui/crop_tool.py`, `src/ui/markup_overlay.py`, `src/ui/ribbon_qss.py`, `src/ui/print_dialog.py`, `src/ui/tag_hierarchy_dialog.py`, `src/ui/gps_match_dialog.py`, `src/ui/date_heatmap_popover.py`):**
  - Unified `ThemeTokens`, `scrollbar_qss()`, `apply_windows_dark_titlebar()`, and `is_cloud_only_stat()` guards across modal dialogs, Slideshow (with Unix timestamp formatting and idle timer pause), Print Pictures (`QImageReader.setAutoTransform(True)` + real inch `QPageSize`), Tag Manager, GPS Matcher, and Date Heatmap Popover; offloaded Options integrity checks to a background worker; normalized crop rotation across the `±180°` seam; preserved Markup text background opacity; and fixed Modern ribbon dropdown arrows and hover rounding.

</details>

---

## Essentials Photo Gallery v0.36.0

**Essentials Photo Gallery 0.36.0** cuts startup time roughly in half on large libraries, speeds up Visual Timeline loading, fixes a shutdown crash and common UI stalls, and introduces a complete date-repair workflow with Missing/Suspect date filters and an upgraded **Change Time Taken** dialog.

### What's New

- **Missing & Suspect Date Filters:** Added **Missing capture date** and **Suspect dates** presets under **Find → Date taken** (with removable filter chips and compatibility with folder scope and **Hide Docs & Screenshots**).
- **Upgraded Change Time Taken Dialog:** Added a unified **Mode** dropdown for relative shifts (`-1 hr` / `+1 hr`), exact batch dates (with optional 1-second increments), and per-file auto-fill from filenames, folder names, or file timestamps, plus a collapsible live Before/After preview table and opt-in direct file write-back.

### Improvements & Fixes

- **Faster Startup, Theme Switching & Timeline:** Deferred folder-watcher setup, housekeeping, and collapsed Navigation Pane sections until after the window appears, eliminated redundant stylesheet passes and sub-2-second timestamp-drift rescans, replaced the full-catalog Visual Timeline cover scan with indexed range queries, and added lightweight startup timing logs.
- **Shutdown, UI Stall & Navigation Fixes:** Fixed an exit error when startup integrity checks finish during shutdown, skipped hidden filmstrip and Navigation Pane refreshes during photo opening and people confirms, moved merge-centroid math off the UI thread, restored crisp Navigation Pane chevrons, and fixed the duplicate **Timeline Timeline** header.
- **Date Tooltip, Hotkey Badges & File Menu Polish:** Added an explanatory tooltip when the Right Pane falls back to a file-modified date, recovered `xmp:ModifyDate` on legacy edited JPEGs, replaced cramped Quick-Tag hotkey labels with `Alt + 1`..`Alt + 9` badges, gave **Folder manager...** a dedicated icon, and removed **Back up catalog...** and **Pause file write-back** from the **File** menu (both remain in **Options**).

<details>
<summary>Full Technical Changelog</summary>

- **Startup Profiling & Deferral (`src/utils/scan_logger.py`, `main.py`, `src/ui/main_window.py`, `src/ui/left_nav_dock.py`, `src/ui/bottom_filmstrip_dock.py`, `src/workers/folder_watcher.py`):**
  - Added `record_startup_timing()` / `flush_startup_timings_log()` (`logs/startup_timings.log`, last 10 runs, skipped under `PYTEST_CURRENT_TEST`).
  - Deferred `folder_watcher.update_watched_paths()`, orientation/slash-folder housekeeping, and collapsed nav sections (`dates`/`people`/`ratings` at `+300 ms`, `places`/`cameras`/`subjects` at `+700 ms`); added `> 2 s` SMB/NTFS mtime-drift tolerance; enabled `QListView.LayoutMode.Batched` on `BottomFilmstripDock`; drew vector chevrons in `_LeftNavTree.drawBranches()`; and guarded `sync_app_tooltip_chrome()` against redundant `setStyleSheet()` calls.
  - Retained `_IntegrityRunnable` safely during shutdown with `_is_shutting_down` guards.
- **Visual Timeline & UI Responsiveness (`src/db/timeline_queries.py`, `src/ui/timeline_view.py`, `src/db/repository.py`, `src/ui/people_directory_view.py`):**
  - Rewrote `get_timeline_cover_candidates()` to run indexed `m.date_taken BETWEEN ? AND ?` queries per populated bucket, hid `btn_back_timeline` by default, and added a loading placeholder.
  - Skipped hidden `bottom_dock.refresh_items()` on viewer open, deferred hidden people nav refreshes via `_mark_nav_dirty({"people"})`, and added `recalculate_centroid=False` to `merge_people()`.
- **Date Repair Engine & Dialog (`src/core/date_repair.py`, `src/ui/change_time_dialog.py`, `src/ui/date_heatmap_popover.py`, `src/utils/xmp_parser.py`, `src/workers/xmp_sync_worker.py`):**
  - Added Qt-free `parse_date_from_filename()`, `parse_date_from_folder_name()`, `compute_batch_date_plan()`, and `is_suspect_date_record()`, plus `date_audit_filter` (`"missing_date_taken"` / `"suspect_dates"`) on `FilterQuerySpec`.
  - Extracted `ChangeTimeTakenDialog` into `src/ui/change_time_dialog.py` with `Mode:` dropdown, collapsible preview table, `set_date_taken_batch()`, and `write_date_taken_directly()`; added `xmp:ModifyDate` fallback in `parse_xmp_metadata()` and Right Pane modified-date tooltip.
- **Hotkeys & File Menu (`src/ui/shortcuts_dialog.py`, `src/ui/ribbon_toolbar.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`):**
  - Replaced `QFormLayout` labels with `Alt + 1`..`Alt + 9` `HotkeyBadge` widgets in `KeyboardShortcutsDialog`, removed backup/pause items from `RibbonToolbar.file_menu`, and added the `"folder_manager"` icon.

</details>

---

## Essentials Photo Gallery v0.35.0

**Essentials Photo Gallery 0.35.0** restyles the **File** menu with `24×24` icons, unifies dark-theme popups and tooltip transitions, fixes search/navigation/grid/Right Pane edge cases, trims empty cold startup under 1.5 seconds, and modularizes core UI hubs.

### What's New

- **Restyled File Menu (`24×24` Icons):** Redesigned the Ribbon **File** menu with crisp `24×24` icons, balanced spacing, and theme-matched styling across all four themes.

### Improvements & Fixes

- **Unified Dark-Theme Chrome & Tooltips:** Fixed dark-on-black tooltips after switching from dark to light themes, and unified dark-theme styling across Ribbon popups, Navigation Pane headers, Right Pane inputs/lists, and inline caption editing.
- **Reliable Smart Search & Navigation:** Fixed typing after dismissing a search chip or switching folders so parsed pills and filtered results update reliably, preserved Camera and Subject filters when clearing a Place filter, and fixed Private folder context menus and inline renames.
- **Ribbon, Grid & Right Pane Fixes:** Fixed reverse-sort toggling, compact **Find** dropdown widths, star-bar click guards, stale hover states, `Z` Pick handling, Right Pane arrow-key focus stealing, Geotag coordinate tooltips, and face-crop EXIF orientation.
- **Faster Startup & Scrolling:** Cut empty-library cold startup to `~1.47 s` under Light Aero, deferred building the Ribbon Tags menu until opened, prevented overlapping background face scans in Batch People, cached Windows "Open with" lookups, and kept warm Gallery scrolling at `60 FPS`.

<details>
<summary>Full Technical Changelog</summary>

- **File Menu, Ribbon & Tooltip Chrome (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_qss.py`, `src/ui/theme_tokens.py`):**
  - Restyled `file_menu` with `24×24` icons across all 4 themes; fixed `reverse_sort` signal handling, rated-mode guards, and compact **Find** dropdown widths; deferred `WLPGTagsMenu` widget construction until `aboutToShow`.
  - Added `sync_app_tooltip_chrome()`, `_build_tooltip_qss()`, and `_apply_tooltip_palette_roles()` wired into `MainWindow.apply_theme()` and `install_universal_tooltip_filter()` to keep tooltips readable on dark ↔ light transitions.
- **Search, Batch People & View Fixes (`src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/ui/batch_people_view.py`, `src/ui/grid_view.py`, `src/ui/left_nav_dock.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`):**
  - Fixed `HybridSearchController` typing/override pruning and flushed pending `SearchScopeBar` text on `_on_nav_filter_changed()`; coalesced `BatchPeopleView._schedule_async_rematch()` (`250 ms`) and deferred startup face scans while Batch People is open.
  - Added grid star-bar guards, hover reset on `leaveEvent`, LRU eviction on scaled pixmap cache, Private folder context/rename fixes, Right Dock input arrow-key guards, face-crop EXIF orientation fixes, and cached `get_windows_open_with_apps()`.
- **Core UI Hub Modularization (`src/ui/ribbon_widgets.py`, `src/ui/ribbon_qss.py`, `src/ui/right_dock_widgets.py`, `src/ui/main_window_commands.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window_albums.py`):**
  - Extracted 6 focused UI modules from `ribbon_toolbar.py`, `right_tag_dock.py`, and `main_window.py` while keeping cold-boot lazy-loading guarantees intact (`~1.47 s` empty-DB cold boot in `wlpg_aero`; `p95: 9.16 ms` warm scroll).

</details>

---

## Essentials Photo Gallery v0.34.0

**Essentials Photo Gallery 0.34.0** expands format support with native Windows **JPEG XR** viewing (including HDR screenshots), `.jfif`, legacy videos, and additional camera RAWs, hardens cross-app XMP compatibility, sharpens ultra-wide thumbnails, polishes the Search bar, Options tabs, and dark-theme autocomplete popups, and speeds up startup and search parsing.

### Improvements & Fixes

- **Smarter `portrait` & `landscape` Search:** Searching `portraits`, `portrait horse`, or `mountain landscape` defaults to visual search with a one-click pill dropdown to switch between **Visual search**, **Has faces**, **Orientation**, or **Literal text**, while explicit terms like `vertical` and `horizontal` still filter by orientation.
- **Cleaner Search Bar Controls:** Moved **Save as Smart Album** to a compact `★+` button on the right, simplified the match slider with **Broad** / **Strict** labels and match count, deduplicated pills, and upgraded the **Pin** button highlight and tooltip.
- **Readable Dark-Theme Autocomplete Popups:** Fixed dark text on dark backgrounds in autocomplete dropdowns across Dark Studio and Dark Modern and unified popups to follow the active theme.
- **Cross-App XMP Compatibility:** Reads both `photo.xmp` and `photo.ext.xmp` sidecars, updates existing sidecars in place, defaults new opt-in RAW sidecars to `photo.xmp`, preserves distinct third-party titles, removes cleared ratings/tags/captions/faces on write-back, and aligns ExifTool region/keyword sync.
- **Cleaner Options → Add-ons, Database & Breadcrumb:** Standardized all five add-on cards with plain-English descriptions and **Uninstall** actions (plus collapsible custom OCR paths), grouped manual and scheduled backups on **Database**, middle-elided long paths, aligned the Information pane breadcrumb flush left, and labeled non-catalog parent folders `(Explorer)`.
- **Sharper Ultra-Wide & Panoramic Thumbnails:** Raised the thumbnail size cap for ultra-wide screenshots and panoramas while keeping normal photo caches unchanged, and refreshed blurry existing ultra-wide cache entries automatically.
- **Expanded Format Support:** Added read-only viewing and thumbnails for **JPEG XR / HD Photo (`.jxr`, `.wdp`, `.hdp`)** with HDR tone mapping via native Windows codecs, plus **`.jfif`**, legacy videos (**`.mpg`**, **`.mpeg`**, **`.3g2`**, **`.asf`**, **`.mod`**), and additional RAW formats (**`.crw`**, **`.nrw`**, **`.sr2`**, **`.srf`**, **`.rwl`**, **`.ori`**, **`.gpr`**, **`.mrw`**, **`.x3f`**, **`.3fr`**).
- **Faster Startup, Search & Info Pane Fix:** Deferred heavy imaging and metadata imports until needed, sped up smart query parsing and full-metadata text search, and fixed an error displaying a selected photo's folder path in the Information pane.

<details>
<summary>Full Technical Changelog</summary>

- **Search Disambiguation, Bar Polish & Autocomplete Chrome (`src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `src/core/smart_search_to_album.py`, `src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/ui/theme_tokens.py`):**
  - Added `semantic_available`, plural/multi-word visual defaults for `portrait`/`landscape`, `has_faces` / `exclude_has_faces` SQL and Smart Album compilation, compact `★+` Smart Album button, simplified `Broad`/`Strict` slider readout, `pin`/`pin_active` icons, and `completer_popup_qss()` applied via `install_universal_tooltip_filter()` to top-level `QAbstractItemView` popups.
  - Added lowercase substring pre-filters in `parse_hybrid_query()` and switched `build_literal_term_sql()` from correlated `EXISTS` to uncorrelated `IN (...)` subqueries.
- **Options Tabs, XMP Interop & Breadcrumb (`src/ui/options_dialog.py`, `src/utils/xmp_parser.py`, `src/workers/xmp_sync_worker.py`, `src/core/exiftool_service.py`, `src/ui/folder_breadcrumb.py`, `src/ui/right_tag_dock.py`):**
  - Extracted `build_addons_tab()`, `build_database_tab()`, add-on card builders, and `ElidedPathField` into `src/ui/options_dialog.py`; standardized the 5 add-on cards and Database backup layout.
  - Added dual-sidecar `photo.xmp`/`photo.ext.xmp` discovery and in-place updates, third-party `dc:title` preservation, cleared-field removal, and ExifTool region/keyword parity; aligned `FolderBreadcrumbWidget` flush left with `(Explorer)` labels for non-catalog ancestors.
- **Ultra-Wide Thumbnails & Native WIC JPEG XR (`src/workers/scanner_thumb_worker.py`, `src/db/connection.py`, `src/imaging/wic_decoder.py`, `installer.iss`):**
  - Raised `THUMB_PANORAMA_MAX_LONG` from `768` to `2048` (keeping `THUMB_MAX_DIM = 384`) and added one-time `evict_ultrawide_thumbs_v1` cache migration for `> 3.0:1` images.
  - Added lazy, Qt-free `src/imaging/wic_decoder.py` (`IWICImagingFactory`, `IWICBitmapScaler`, HDR Reinhard tone mapping) for `.jxr`/`.wdp`/`.hdp`, plus `.jfif`, legacy video, and extra LibRaw format support across scanning, viewing, import, Smart Albums, and installer associations.
- **Cold-Boot Hygiene (`src/utils/runtime_helpers.py`, `src/ui/legacy_widgets.py`, `src/imaging/relight_presets.py`):**
  - Extracted shared helpers and deferred `cv2`, `PIL.ImageCms`, and `exiftool_service` imports out of cold startup, removing `legacy_reference.imgBrowserv13` from startup imports.

</details>

---

## Essentials Photo Gallery v0.33.0

**Essentials Photo Gallery 0.33.0** centralizes edited photo backups into a single **Original Images** folder alongside your database, adds re-editable non-destructive edits across sessions, consolidates **Find → Date taken** into a calendar density heatmap popover, and introduces a **Visual Timeline** view.

### What's New

- **Centralized Original Backups (`Original Images`):** Saves edited backups in one **Original Images** folder alongside your database instead of hidden `.OriginalFiles` subfolders—keeping synced folders clean, moving with your database, and staying intact during Fresh Start.
- **Portable Mode & Legacy Consolidation:** Switch between the central folder and per-folder `.OriginalFiles` in **Options → Save & Originals**, open the originals folder directly, and run **Consolidate .OriginalFiles into Central Folder…** to migrate older backups.
- **Re-Editable Non-Destructive Edits:** Reopening a photo edited with Fine Tune, Crop, Perspective, or Depth & Light restores saved sliders and crop framing from the untouched original on edit entry, avoiding repeat JPEG recompression.
- **Consolidated `Find → Date taken` Heatmap Popover:** Replaced separate **Dates**, **Months**, and **Years** ribbon buttons with one popover featuring quick presets, a density-shaded **Days** calendar (`Shift+Click` ranges), **Months** (*Any year* and year-grouped grids), and **Years** views.
- **Visual Timeline View:** Click **Date taken** in the Navigation Pane (or **Open Visual Timeline…**) to browse populated decades, years, and months alongside a clickable 365-day activity heatmap, jump to **Year in Review**, or right-click cards to cycle covers.

### Improvements & Fixes

- **Safe External-Edit & Cross-Session Copy Handling:** Detects photos modified externally so edits are never overwritten, preserves Markup and Spot Fix changes safely, lets **Copy edits (`Ctrl+Shift+C`)** reuse saved edits across sessions, and fixes Hold-to-Compare (`B`) sticking on Original.

<details>
<summary>Full Technical Changelog</summary>

- **Originals Vault (`src/core/originals_vault.py`, `src/ui/options_dialog.py`, `src/ui/viewer_save_helper.py`, `src/db/connection.py`):**
  - Added Qt-free `src/core/originals_vault.py` supporting `originals/storage_mode` (`"central"` using portable `"vault:YYYY-MM/<media_id>_<filename>"` references or opt-in `"per_folder"` `.OriginalFiles`), consolidation via off-thread `_ConsolidateOriginalsRunnable`, relocation in `migrate_database_directory()`, and preservation during `reset_all_databases()`.
- **Re-Editable Non-Destructive Recipes (`src/imaging/recipe_persistence.py`, `src/imaging/recipe_constants.py`, `db/schema.sql`, `src/db/repository.py`, `src/workers/xmp_sync_worker.py`):**
  - Added Qt-free `src/imaging/recipe_persistence.py` (`RECIPE_SCHEMA_VERSION = 1`, `compute_file_sig()`, `file_sig_matches()`, `orig_face_rects`, missing `.cube` fallback), moved `PhotoAdjustmentRecipe` to `src/imaging/recipe_constants.py`, and added nullable `media.recipe_json` and `media.recipe_file_sig` columns refreshed after XMP write-backs.
  - Wired lazy `hydrate_saved_recipe_if_needed()`, destructive-vs-parametric gating, cross-session `resolve_copy_edit_recipe()`, and Hold-to-Compare (`B`) baseline fixes.
- **Date Heatmap Popover & Visual Timeline (`src/db/timeline_queries.py`, `src/ui/date_heatmap_popover.py`, `src/ui/timeline_view.py`, `src/ui/secondary_view_factory.py`, `src/ui/main_window_nav_helpers.py`):**
  - Created Qt-free `src/db/timeline_queries.py` querying `idx_media_date_active` with negative pre-1970 UTC timestamp safety, cover ranking, and face-box lookups.
  - Added `DateHeatmapPopover` (replacing separate ribbon date buttons) and lazy `TimelineView` (decade-grouped years, `QUIET_YEAR_ITEM_THRESHOLD = 60`, clickable 365-day `_YearHeatmapStrip`, `ui/timeline_covers` cover cycling, dark-theme propagation, and Back/Forward history integration).

</details>

---

## Essentials Photo Gallery v0.32.0

**Essentials Photo Gallery 0.32.0** introduces **Create → Year in Review** and **Best Shots (Highlights)** mode, adds a clickable folder breadcrumb in the Information Pane, expands Markup with new stickers, shapes, and numbered step stamps, and improves camera/metadata search and Docs & Screenshots filtering.

### What's New

- **Best Shots (Highlights) Mode:** Choose **Best shots (Highlights)** from the Search **Filter** menu, right-click any folder/group header for **Show Best Shots**, or search `best shots 2025` / `highlights Cornwall` to surface top-rated, sharp photos across distinct days with `Top 15` / `Top 30` / `Top 10%` controls and **Save as Album…**.
- **Create → Year in Review:** Explore any year or **All Time** across 12 visual story slides (overview, heatmap/streaks, top people, trips, photo clock, gear, colours, archetype, and highlights) with 4 palettes, 3 aspect ratios (**16:9**, **4:5**, **9:16**), **Hide names & places**, slide toggles, **Reshuffle Highlights**, fullscreen slideshow playback, PNG/JPEG export, and **Save Highlights Album**.
- **Clickable Folder Breadcrumb:** Click any segment in the Right Information Pane breadcrumb to jump to that folder in the Gallery, use `…` for hidden ancestors, or right-click to open in File Explorer or copy the path.
- **Expanded Markup Assets:** Expanded to 16 vector stickers, 12 shapes (adding block arrow, thought bubble, diamond, octagon), and an auto-incrementing **Step Number (1, 2, 3…)** stamp.

### Improvements & Fixes

- **Camera & Metadata Search:** Smart Search and regular text search now match camera make/model, lens, film profile, author, and folder names, with `NOT`/`OR` camera filters and Smart Album saving.
- **Docs & Screenshots Filtering:** Fixed phone screenshots, screenshots containing people, and scanner/folder-organized scans being hidden under **Docs & Screenshots**, **Documents**, or **Screenshots**.

<details>
<summary>Full Technical Changelog</summary>

- **Viewer Modular Extraction (`src/ui/viewer_save_helper.py`, `src/ui/viewer_retouch_controller.py`, `src/ui/media_viewer.py`):**
  - Extracted Save, Save as Copy, backup stashing, revert, and face re-projection helpers into `src/ui/viewer_save_helper.py`, and Spot Fix/Object Eraser/Red Eye retouch workers, brush cursors, and `PixelArrayUndoCommand` into `src/ui/viewer_retouch_controller.py`.
- **Year in Review Engine, Renderer & Workspace (`src/core/year_in_review.py`, `src/imaging/year_in_review_renderer.py`, `src/ui/create_studio/year_in_review_workspace.py`, `src/ui/secondary_view_factory.py`):**
  - Added Qt-free analytics (`build_year_in_review()`, `classify_photographer_archetype()`, `build_slide_specs()`), Pillow/NumPy 12-slide renderer (`REVIEW_PALETTES`, `REVIEW_ASPECTS`, `privacy_mode`, atomic export, cloud-only fallback), and lazy `YearInReviewWorkspace` + `YearInReviewSlideshowDialog`.
- **Best Shots Highlights (`src/core/highlights_scorer.py`, `src/ui/best_shots_helper.py`, `src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`):**
  - Added Qt-free `highlights_scorer.py` scoring indexed metadata + sharpness with burst/`dhash64` suppression and day spreading (reused by Year in Review), `BestShotsController`, `BestShotsScopeControls`, `save_best_shots_as_album()`, and Smart Search `best_shots` tokens.
- **Folder Breadcrumb, Markup & Search/Classifier Fixes (`src/ui/folder_breadcrumb.py`, `src/ui/markup_assets.py`, `src/ui/markup_overlay.py`, `src/core/screenshot_detector.py`, `src/db/hybrid_sql_filters.py`):**
  - Added `FolderBreadcrumbWidget` wired to gallery navigation; extracted 16 vector stickers and 12 shapes into `src/ui/markup_assets.py` plus auto-incrementing `"step_number"` stamp with Undo/Redo counter snapshots.
  - Fixed empty exposure strings, added `SCANNER_EXIF_TOKENS`, relaxed `tall_scroll` face gating, and added segment-boundary `INSTR(...)` folder matching in `screenshot_detector.py`; extended `CatalogEntityIndex` and `build_literal_term_sql()` for camera make/model, lens, film mode, author, location, and folder names.

</details>

---

## Essentials Photo Gallery v0.31.0

**Essentials Photo Gallery 0.31.0** speeds up photo stepping in Single Image View, adds **Lock zoom** and double-click **1:1** toggling, reuses your running window on Explorer **"Open with"**, backfills filmstrip and album cover thumbnails in the background, and adds inline selection actions in **Batch People Tag** and a filename right-click menu in the Info Pane.

### What's New

- **Faster Photo Stepping & Key-Hold Glide:** Preloads neighboring photos in the background, renders Fit-to-Window views from a display proxy until zooming or editing, shows cached previews while holding `Left`/`Right`, and defers right-pane updates during rapid stepping (skipping OneDrive cloud-only placeholders).
- **Lock Zoom & Double-Click `1:1` Toggle:** Click **Lock zoom** in the **View** ribbon to keep zoom and pan across shots, and double-click a photo in Single Image View to toggle between **1:1 Actual Size** and **Fit to Window**.
- **Single-Instance `"Open with"` Reuse:** Launching another image from Windows Explorer opens it in your existing Essentials Photo Gallery window instead of starting a second copy.
- **Inline Batch People Selection Actions:** Selecting suggestions inside a person's section reveals **Confirm Selected** and **Not This Person** buttons with live counts while toning down **Confirm All**.
- **Distinct Folder Menu Icons & Filename Context Menu:** Gave **Open with**, **Open file location**, and **Go to Folder in Gallery** distinct icons across all icon packs, and added right-click **Rename** and **Copy file path** to the Right Info Pane filename.

### Improvements & Fixes

- **Filmstrip & Album Cover Backfill:** Decodes uncached filmstrip tiles (with nearby lookahead) and local album cover thumbnails in the background without triggering OneDrive downloads, seeds Picasa album covers automatically, previews Smart Albums dynamically, and fixes preview/proxy Fit-to-Window sizing so small images stay capped at 1:1.

<details>
<summary>Full Technical Changelog</summary>

- **Viewer Prefetch, Proxy Rendering & Zoom Lock (`src/ui/viewer_prefetch_cache.py`, `src/ui/media_viewer.py`, `src/ui/ribbon_toolbar.py`):**
  - Added `ViewerPrefetchCache` (`max_entries=7`, `max_bytes=192 MB`, 1-thread pool, `100 ms` debounce, off-thread `1280px`/`960px` proxies, cloud-only/video skipping), `render_display_proxy_fast()` with full-res promotion, `navigate_single_viewer_fast()` (`120 ms` settle timer), `resolve_logical_image_size()` Fit-to-Window scaling, `btn_lock_zoom` (`toggle_lock_zoom`), and neutral-mode double-click `1:1 ↔ Fit`.
- **Single-Instance IPC (`src/ui/single_instance.py`, `main.py`, `src/ui/main_window.py`):**
  - Added per-user `QLocalServer`/`QLocalSocket` handoff (`SingleInstanceServer`, `try_handoff_to_running_instance()`) with stale-socket recovery and `PYTEST_CURRENT_TEST` / `EPG_ALLOW_MULTI_INSTANCE=1` bypass.
- **Dynamic Album Covers & Filmstrip Backfill (`src/workers/album_cover_worker.py`, `src/ui/albums_view.py`, `src/ui/bottom_filmstrip_dock.py`, `src/db/repository.py`, `src/core/picasa_importer.py`):**
  - Aligned `get_smart_album_preview_media_ids()` with `count_smart_album_matches()`, added `AlbumCoverBackfillWorker` and `_FilmstripThumbWorker` (center-out + `±6` lookahead, cloud-only guards, WebP caching), removed synchronous filmstrip disk reads, and seeded `cover_media_id` in `apply_picasa_import()`.
- **Batch People, Icons & Info Pane (`src/ui/batch_people_view.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/right_tag_dock.py`):**
  - Added contextual `btn_confirm_selected` / `btn_reject_selected` header actions in `_PersonGroupSectionWidget`, distinct `open_with` / `open_file_location` / `go_to_folder` icons across Aero/Fluent/Minimalist packs, and filename right-click **Rename** / **Copy file path** on `TagAndCaptionDock`.

</details>

---

## Essentials Photo Gallery v0.30.0

**Essentials Photo Gallery 0.30.0** redesigns the **Folder Manager** with per-folder AI search controls, upgrades **Smart & Semantic Search** with `NOT`/`OR` queries, exact phrases, and one-click Smart Album saving, makes **Lens** and **Film / Profile** metadata searchable and clickable throughout the app, and hardens **Batch People Tag** stability.

### What's New

- **Redesigned Folder Manager & AI Search Toggle:** Opens collapsed by default with **Expand** / **Collapse** controls, hides internal backup folders, adds clickable **Faces**, **OCR**, **AI**, and **Private** icon columns (turning off **AI** excludes a folder and removes its semantic index), and cascades changes to subfolders by default.
- **Boolean `NOT` / `-term`, `AND`, `OR` & Exact Phrases:** Exclude people, places, dates, ratings, media types, or visual concepts, combine alternatives with `OR`, wrap exact literal phrases in quotes, and benefit from multi-prompt visual encoding without re-indexing.
- **Richer Dates, Ratings, EXIF & Size Queries:** Search calendar dates/ranges (`18 December`, `14-16 March 2025`, `2025-12-18`), ratings (`>3 stars`, `rated`, `NOT unrated`), flexible dates (`last 30 days`, `2020..2023`, `since 2022`), camera specs (`ISO > 3200`, `<= f/2.8`, `24-70mm`, `>20MP`), and file sizes (`>50MB`, `>1.5GB`), with colour-coded pills and **Save as Smart Album…**.
- **Search, Filter, Group & Pivot by Lens and Film / Profile:** Search lens names and film profiles with autocomplete, filter via **Find → Camera & EXIF**, **Group by: Lens** or **Film / Profile** (hidden when unused), click **Camera**, **Lens**, or **Film / Profile** links in the Right Info Pane to filter, and view video camera make/model in **Properties → General** when ExifTool is installed.

### Improvements & Fixes

- **Batch People Tag & Shutdown Stability:** Updated **Batch People Tag** sections in place with a `"Loading face suggestions…"` status, prevented rapid tagging stalls by moving rematch math outside the DB write lock, fixed packaged suggestion loading, moved missing right-pane face crop loading off the UI thread, and fixed avatar/metadata worker exit errors.
- **Navigation, Filmstrip & About Fixes:** Turning on **Show Cameras** populates **Cameras** immediately without restarting, cached film-profile checks speed up folder switches, filmstrip stepping is smoother, Smart Search avoids stale empty person records before multi-word names, and **About** displays the active runtime Qt version.

<details>
<summary>Full Technical Changelog</summary>

- **Per-Folder `scan_semantic` & Folder Manager UI (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/workers/semantic_worker.py`, `src/ui/folder_manager_dialog.py`, `src/ui/left_nav_dock.py`):**
  - Added `folders.scan_semantic` (`DEFAULT 1`), `get_media_ids_in_folders()`, `int` return counts on `delete_vectors()`, and `COALESCE(f.scan_semantic, 1) = 1` filtering in `SemanticIndexWorker`.
  - Rebuilt `FolderManagerDialog` with 5-column `_CenteredIconDelegate`, `_ElidedPathLabel`, `QSplitter`, `chk_auto_cascade` (`ui/folder_manager_auto_cascade`), `.OriginalFiles` filtering, and 4-theme styling; refreshed `cameras` immediately on `set_navigation_sections_visibility(False -> True)`; and moved `recalculate_signatures_and_rematch()` NumPy math outside `write_lock`.
- **Smart & Semantic Search v2 (`src/core/query_parser.py`, `src/core/semantic_engine.py`, `src/core/smart_search_to_album.py`, `src/db/hybrid_sql_filters.py`, `src/ui/query_interpretation_bar.py`):**
  - Added quoted phrases, `NOT`/`-term` exclusions, `AND`/`OR` connectors, natural calendar/range/relative dates, `KB/MB/GB` byte bounds, rating comparisons, and unit-anchored `ISO`/`f/`/`mm`/`MP` filters.
  - Added `encode_text_ensemble()`, `score_visual_boolean_query()`, and `query_boolean_vectors()`; extracted `HybridFilterSpecMixin` + `append_hybrid_sql_filters()` in `src/db/hybrid_sql_filters.py`; and added `parsed_query_to_smart_album_rules()`.
- **Interactive ExifTool Metadata (`src/core/exiftool_service.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/smart_album_dialog.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`):**
  - Extended `read_video_metadata()` for camera make/model on `PropertiesDialog`, added `lens_model`/`film_mode` search, Smart Album rules, `Find → Camera & EXIF` submenus, grouping, and `wire_exif_scope_and_pivot_signals()` clickable Right Dock pivots.
- **Batch People, Filmstrip & Stability (`src/ui/batch_people_view.py`, `src/ui/face_crop_async_helper.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/about_dialog.py`):**
  - Added in-place `_apply_suggestions_payload()`, async `_SuggestionsFetchWorker`, `5 ms` yield in `update_suggested_matches()`, cached `_get_restricted_person_ids()`, deferred people nav refreshes, and extracted async `_FaceCropRunnable` / `_SaveFaceThumbRunnable` into `src/ui/face_crop_async_helper.py`; added skip-reset fast path in `BottomFilmstripDock.refresh_items()`, cached `has_any_film_mode()`, filtered stale empty persons in `build_catalog_entity_index()`, and used dynamic `qVersion()` in `AboutDialog`.

</details>

---

## Essentials Photo Gallery v0.29.0

**Essentials Photo Gallery 0.29.0** introduces the optional **ExifTool** add-on for enthusiast camera metadata, searchable file properties, and expanded in-file write-back, alongside a virtualized **People Directory** canvas, resizable **Batch People Tag** tiles, actual-photo face crops in the Info Pane, and broad responsiveness fixes.

### What's New

- **Optional ExifTool Add-on:** Install or update ExifTool in **Options → Add-ons** with zero startup cost; skips OneDrive cloud-only files, enriches new RAWs and videos automatically, and offers a pausable **Scan existing library** action.
- **Lens, Film / Profile & Shutter Count:** Reads lens models, 35 mm equivalent focal lengths, film simulations, and shutter counts, surfacing **Lens** and **Film / Profile** in the Right Info Pane and highlighting differences in **Compare View**.
- **Two-Tab Properties Dialog:** Themed **General** summary and searchable **All Metadata** tab with one-click copy actions and a built-in fallback when ExifTool is not installed.
- **Expanded In-File Write-Back & Video GPS:** Embeds ratings, captions, tags, GPS, capture dates, and confirmed still-image faces inside **HEIC/HEIF/AVIF/JXL, TIFF, DNG, and MP4/MOV/M4V** files while preserving local video capture times and locations.
- **Virtualized People Directory & Resizable Batch People Tag:** Smooth scrolling, resizing, drag-to-merge, and theme switching in **People Directory**; scale **Batch People Tag** tiles (`88–220 px`) with the zoom slider, View ribbon, or `Ctrl+Wheel`; and double-click tiles to step through the batch with `Left`/`Right`.
- **Actual-Photo Face Crops, Go to Folder & Edge-to-Edge Split View:** Shows exact per-photo face crops in the Right Info Pane, adds **Go to Folder in Gallery** to photo context menus, lets the Fine Tune before/after curtain drag from `0%` to `100%` (auto-closing on exit/switch), and prioritizes exact/prefix/most-tagged people in autocomplete.

### Improvements & Fixes

- **Navigation & Responsiveness:** Faster photo flipping and theme switching in People View, lower hidden-person filter overhead, skipped histogram work while hidden, off-thread OCR backend detection, chunked face-suggestion saves, disabled **Gallery Layout** while in People View, and a fix for updating Face Recognition add-on status in Options.

<details>
<summary>Full Technical Changelog</summary>

- **ExifTool Service & Tier-2 Write-Back (`src/core/exiftool_service.py`, `src/workers/addon_download_worker.py`, `src/workers/xmp_sync_worker.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/properties_dialog.py`):**
  - Implemented `ExifToolService` with cached zero-boot path resolution, numeric `-execute<seq>` `-stay_open` framing, `8.0 s` timeout recovery, `180 s` idle shutdown, cloud-only guards, SHA-256 SourceForge downloader, and `read_enthusiast_summary()` / `read_all_metadata()` / `read_video_metadata()` / `write_metadata()`.
  - Added `media.film_mode`, `media.shutter_count`, `media.exiftool_enriched` (never setting `metadata_dirty = 1`), `150 ms` debounced enrichment, `PropertiesDialog`, Tier-2 `EXIFTOOL_WRITABLE_EXTS` routing, video lock deferral, `LibraryExifToolBackfillWorker`, and fixed `apply_face_addon_status()`.
- **Virtualized People Canvas & Batch People Zoom (`src/ui/people_grid_canvas.py`, `src/ui/people_directory_view.py`, `src/ui/batch_people_view.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/right_tag_dock.py`):**
  - Added `VirtualizedPeopleGridCanvas` (`O(1)` layout/hit-testing, viewport-clipped painting, drag-to-merge) + `_AvatarDecodeWorker`, `BatchPeopleView.set_card_size()` (`88–220 px`, `ui/batch_people_thumb_size`), album-style viewer navigation, and strict per-photo crop priority in `get_media_detail()` and `TagAndCaptionDock`.
- **Performance & Workflow Helpers (`src/db/filmstrip_queries.py`, `src/core/af_area_parser.py`, `src/ui/people_autocomplete.py`, `src/ui/split_curtain.py`, `src/core/ocr_engine.py`, `src/db/repository.py`):**
  - Added `fetch_filmstrip_records_by_ids()`, `idx_media_people_person_state_media`, `compute_restricted_person_ids()`, `_extract_exiftool_af_areas()`, `Go to Folder in Gallery`, edge-to-edge `SplitCurtainState`, `RankedPeopleCompleter`, idempotent viewer theme methods, chunked `update_suggested_matches()` (`250`-row commits), `OcrEngine.peek_available_backend()`, and hidden `HistogramWidget` short-circuiting.

</details>

---

## Essentials Photo Gallery v0.28.0

**Essentials Photo Gallery 0.28.0** adds **Guided Upright** 4-line perspective correction in Crop, automatic full-resolution RAW demosaicing when zooming to `100%+`, standalone **"Open with..."** viewing without polluting your catalog, and lossless in-file XMP embedding for **JPEG, PNG, and WebP**, alongside major navigation and responsiveness improvements.

### What's New

- **Guided Upright Perspective in Crop:** Draw 2 to 4 vertical or horizontal reference lines along tilted architecture (right-click to undo) for automatic perspective correction with live preview.
- **Automatic Full-Resolution RAW Zoom:** Zooming to `100%` or closer on a RAW photo with a low-resolution embedded preview decodes full sensor detail in the background automatically.
- **Standalone "Open with..." Mode:** Opening an external image launches directly in the viewer with `Next`/`Prev` folder browsing and an optional **Add folder to library...** button without adding folders like `Downloads` or `Desktop` to your catalog. The installer also offers opt-in **Open with** and **Default Apps** registration.
- **Multi-Select `OR` Default & Toggleable Separator:** Multi-selecting People or Descriptive Tags defaults to **ANY (`OR`)**; clicking the `+` / `/` separator in the search bar toggles between **ANY (`OR`)** and **ALL (`AND`)**.
- **Saved View Preferences:** **Group by** / **Sort by** directions, zoom levels up to `420 px`, visible card details, and **Show Index** persist across restarts.

### Improvements & Fixes

- **Cleaner Metadata Write-Back & Lossless PNG/WebP XMP:** Embeds ratings, captions, tags, confirmed people, and geotags inside **JPEG**, **PNG**, and **WebP** files with zero sidecars on other formats. Camera RAW `.xmp` sidecars remain opt-in (`Write XMP sidecars for Camera RAW files`), and moves, flags, or unconfirmed suggestions no longer trigger spurious writes.
- **Faster Navigation & People Views:** Skips rebuilding unchanged Navigation Pane sections, speeds up tag trees up to 3×, eliminates the `"No people found"` flash and jitter in People Directory, caches repeat visits, fixes shifted close-up face crops, and keeps Batch People Tag responsive.
- **Reliable Clipboard, Imports & Editing:** Fixed Windows `Ctrl+X` cut-state clears, added **Cut**/**Paste** context actions, preserved `.xmp` sidecars on copy, guarded shortcuts inside text fields, recovered interrupted nested-folder imports, prioritized newest-first EXIF enrichment, preserved grid scroll across saves, cleared uncommitted tag drafts on selection change, and ensured clean mid-import shutdown.

<details>
<summary>Full Technical Changelog</summary>

- **Guided Upright & Full-Res RAW Zoom (`src/imaging/guided_upright.py`, `src/ui/guided_upright_controller.py`, `src/imaging/raw_zoom_helper.py`, `src/ui/crop_tool.py`):**
  - Added `solve_guided_upright()` damped Gauss-Newton homography solver across 2–4 user-drawn lines with right-click undo and overlays, plus background `rawpy` full demosaicing in `raw_zoom_helper.py` when zooming `>= 100%` on previews `< 60%` of sensor dimensions.
- **View Persistence, External Open & Escape Navigation (`src/ui/app_state_helper.py`, `src/ui/external_open_helper.py`, `src/ui/main_window_nav_helpers.py`, `installer.iss`):**
  - Decoupled `sort_reverse` from `group_reverse`, persisted zoom up to `420 px`, added standalone `"Open with"` sibling browsing with Info-pane **Add folder to library...**, section-scoped `_nav_dirty_sections`, `handle_hierarchical_escape()`, and opt-in Windows **Open with** / **Default Apps** installer registration.
- **Lossless PNG/WebP XMP & Clean Write-Back (`src/utils/xmp_parser.py`, `src/workers/xmp_sync_worker.py`, `src/db/repository.py`):**
  - Added PNG `iTXt` (`XML:com.adobe.xmp`) and WebP `XMP ` RIFF chunk extraction and lossless embedding; kept BMP/GIF/HEIC/HEIF/AVIF/JXL/TIFF/videos catalog-only; gated RAW sidecars behind `metadata/write_raw_sidecars` with `has_writable_user_metadata()`; and stopped setting `metadata_dirty = 1` on moves, flags, favourites, or unconfirmed faces.
- **Navigation, People, Clipboard & Watcher (`src/ui/people_directory_view.py`, `src/ui/batch_people_view.py`, `src/workers/thumb_scheduler.py`, `src/ui/folder_clipboard_ops.py`, `src/workers/folder_watcher.py`):**
  - Optimized `get_tag_tree()`, added dirty-flag People caching and off-thread Batch People reloads, added `compute_centered_face_crop_rect()` / `decode_crisp_face_crop_qimage()`, made `+`/`/` clickable in `SearchScopeBar`, fixed `WM_CLIPBOARDUPDATE` cut-state race and `.xmp` copy preservation, added `_timestamp_from_filename()`, newest-first EXIF enrichment, and shutdown checkpoints.

</details>

---

## Essentials Photo Gallery v0.27.0

**Essentials Photo Gallery 0.27.0** expands the offline **Places** gazetteer to 275,000+ cities and 48,000+ landmarks, overhauls online geotag search, adds **multi-select albums** and **People sorting**, and fixes large-selection freezes, theme-switching stalls, and Windows file-locking issues.

### What's New

- **Expanded Offline Gazetteer:** Expanded from ~12,800 entries to **275,630 populated places** and **48,985 landmarks** with improved high-latitude accuracy, showing `<Landmark>, <City>, <State>, <Country>` on photos while keeping the **Places** tree clean (`Country → State → City`).
- **Overhauled Geotag Search & Location Refresh:** Suggests library places first, followed by **Komoot Photon** autocomplete and **OpenStreetMap Nominatim** fallback; adds **Refine Location (Online)** (with `Ctrl+Z` undo) and **Refresh Place Names (Offline)** in **Options → Database**.
- **Multi-Select Albums, Range Selection & Larger Thumbnails:** `Ctrl`/`Shift`-click multiple albums to view or delete together, use `Ctrl+Shift+Click` for additive range selection, raise max gallery zoom from `320 px` to `420 px`, and persist Sort dropdowns in **People Directory** and **Review Face Suggestions**.

### Improvements & Fixes

- **Streamlined Options, Setup & Fresh Start:** Combined **Save & Originals**, unified optional AI downloads under **Options → Add-ons** and Setup Wizard Step 3, made maintenance buttons run immediately, and made **Fresh Start** clean leftover catalog/cache files while keeping photos and downloaded add-ons.
- **Theme Speed & Leaner Face Storage:** Eliminated an 11–13 s freeze when switching themes, halved new face-recognition storage (with compaction in **Optimize Databases**), and cleared stored data for ignored/dismissed faces.
- **Windows File Locks, Freezes & Face Safety:** Released video handles before delete/rename/move, switched Windows folder watching to root-only monitoring, fixed blank tiles after large Explorer deletions, eliminated 60+ s multi-selection restore stalls, moved Picasa import and Smart Search vector scoring off the UI thread, prevented boxless tags from snapping onto the wrong face, skipped duplicate Picasa faces, persisted Navigation Pane folder expansion, added **All** to **Find → Media type**, and fixed `Shift`-click album crashes.

<details>
<summary>Full Technical Changelog</summary>

- **Two-Tier Offline Gazetteer (`src/core/geotag_resolver.py`, `src/db/geotag_ops.py`, `src/ui/options_dialog.py`, `src/ui/geotag_dialog.py`):**
  - Bundled GeoNames-backed `places.tsv.gz` (`275,630` entries) and `landmarks.tsv.gz` (`48,985` entries), added `cos(lat)` scaling to `_NumPyCoordTree`, `reverse_geocode_cache` (~100 m grid), `search_places_online_status()` (Photon + Nominatim + `saved_places`), `reverse_geocode_online()`, and `refresh_offline_place_names()`.
- **File Locking, Watcher & Video Teardown (`src/workers/win32_dir_watcher.py`, `src/workers/folder_watcher.py`, `src/workers/scanner_thumb_worker.py`, `src/ui/media_viewer.py`):**
  - Added `Win32SubtreeWatcher` (`ReadDirectoryChangesW` with `FILE_SHARE_DELETE` and overflow reconciliation), `compute_minimal_watch_roots()`, `file_missing` thumbnail handling, `QMediaPlayer.setSource(QUrl())` teardown before file operations, `BoundedVideoWidget`, and `video_playback.log`.
- **Float16 Face Storage & Mismatch Guards (`src/core/face_matcher.py`, `src/workers/face_worker.py`, `src/core/picasa_importer.py`, `src/db/connection.py`, `src/db/repository.py`):**
  - Switched to `1024 B` float16 embeddings (`serialize_face_embedding()`), WebP quality `74`, cleared embeddings/crops on ignore/dismiss, added `compact_face_storage()`, blocked unsafe 1-to-1 boxless snapping via `centroid_similarity()`, and deduplicated overlapping face rows in `deduplicate_media_people()`.
- **Selection, Theme Speed & Fresh Start (`src/ui/grid_view.py`, `src/ui/left_nav_dock.py`, `src/ui/theme_tokens.py`, `src/ui/options_dialog.py`, `src/db/connection.py`):**
  - Raised `MAX_THUMB_SIZE` to `420`, added `Qt.ControlModifier | Qt.ShiftModifier` additive ranges, coalesced `set_selected_media_ids()` into `QItemSelectionRange` runs, added `build_album_filter_sql()`, persisted folder expand/collapse states, removed global `app.setStyleSheet()` in favor of lazy menu styling, merged **Save & Originals** / **Add-ons**, and expanded `reset_all_databases()` + `run_fresh_start_extra_cleanup()`.

</details>

---

## Essentials Photo Gallery v0.26.0

**Essentials Photo Gallery 0.26.0** speeds up cold startup via lazy loading, splits **Documents & Receipts** from **Screenshots** with sticky clutter hiding and overrides, adds **Side-by-Side Split-Curtain Compare (`Y`)**, and unifies optional AI add-on downloads onto a cancellable background downloader.

### What's New

- **Faster Cold Startup:** Loads secondary views, AI engines, and next-gen codecs on demand while indexing subjects in the background.
- **Separate Documents & Screenshots Filters:** Filter by **All Docs & Screenshots**, **Documents & Receipts**, or **Screenshots** across Quick Filter, **Find → Media type**, **Smart Search**, and **Smart Albums**, plus 6 optional **Documents** sub-categories in **AI Subjects**.
- **Sticky `Hide Docs & Screenshots` & Manual Overrides:** Persists hiding clutter across browsing views (automatically paused when viewing a Docs/Screenshots filter), detects screenshots and receipts locally without AI, and adds right-click **Not a Document / Screenshot**, **Mark as Document**, **Mark as Screenshot**, and **Reset to Automatic**.
- **Split-Curtain Compare (`Y`):** Press **`Y`** or click **Split View (Y)** in **Fine Tune**, **Depth & Light**, or **Crop** to drag a live **Original / Edited** divider across the photo (double-click to reset to 50%).
- **Unified Add-on Downloads:** All optional AI add-ons share one background downloader with live progress, resumable retries, working **Cancel Download**, and streaming integrity checks.

<details>
<summary>Full Technical Changelog</summary>

- **Cold-Start Lazy Loading (`src/ui/secondary_view_factory.py`, `src/imaging/recipe_constants.py`, `src/core/semantic_engine.py`, `main.py`):**
  - Extracted lazy secondary view builders into `src/ui/secondary_view_factory.py` and lightweight constants into `src/imaging/recipe_constants.py`, deferred `cv2` / `FaceEngine` / `register_nextgen_codecs`, deduplicated `apply_theme()` QSS, and moved `ensure_subject_vectors()` onto background `_SubjectsCountWorker`.
- **Docs & Screenshots Split (`src/db/connection.py`, `src/core/screenshot_detector.py`, `src/core/subject_catalog.py`, `src/core/query_parser.py`, `src/ui/grid_view.py`):**
  - Added `media_signatures.doc_screen_score`, `media.doc_override` (`idx_media_doc_override`), `get_semantic_doc_screenshot_split()`, mode-aware `screenshot_doc_sql_clause()`, `FilterQuerySpec.hide_docs_screenshots` with `should_bypass_hide_docs()`, 6 unpinned Document subject presets, and `populate_doc_override_context_menu()`.
- **Split-Curtain & Unified Downloader (`src/ui/split_curtain.py`, `src/utils/downloader.py`, `src/workers/addon_download_worker.py`):**
  - Extracted shared `SplitCurtainState` / `SplitCurtainGraphicsOverlay` and `FineTuneCompareBar` (`B` | `Y`); added streaming SHA-256 verification and `AddonDownloadThread` across all add-on download sites.

</details>

---

## Essentials Photo Gallery v0.25.0

**Essentials Photo Gallery 0.25.0** introduces the **Smart Search** engine, upgrades optional Semantic Search to **MobileCLIP2-S2**, adds AI-boosted **Docs & Screenshots** detection, brings folder drag-and-drop and context **Paste** to the Navigation Pane, adds 5-second video skip shortcuts, and unifies global tooltips.

### What's New

- **Smart Search:** Type everyday queries (such as `evening photos rated 5 stars` or `May in Dover 5 stars`) to combine **People**, **Places**, **Dates**, **Ratings**, **Flags**, **Media Types**, and **Orientation** alongside captions, filenames, tags, and OCR text—with clickable filter pills and disambiguation dropdowns.
- **MobileCLIP2-S2 Semantic Search:** Upgraded optional local ONNX semantic search from **MobileCLIP-S1** to **MobileCLIP2-S2** with calibrated cosine scoring, text + AI Reciprocal Rank Fusion, a live **Broader / Stricter** slider, and one-click upgrade in **Options → Add-ons**.
- **AI-Boosted Docs & Screenshots Detection:** When Semantic Search is installed, unions high-confidence `documents`, `screenshots`, and `receipts` AI matches with metadata heuristics to catch camera photos of receipts and printed documents.
- **Navigation Pane Drag-and-Drop & Context Paste:** Drag folders onto other folders (`Ctrl` to copy), right-click drag photos/folders to choose **Move here** or **Copy here**, and use **Paste** (`Ctrl+V`) in folder context menus.
- **Video 5-Second Skip (`Ctrl+Left` / `Ctrl+Right`):** Skip backward or forward 5 seconds during video playback in Single Image View.

### Improvements & Fixes

- **Smooth Typing & Global Tooltip Polish:** Moved Stage 1 SQL/FTS queries onto a single-thread background worker, stopped trailing spaces from being eaten while typing, consolidated filters into a compact 2-row Search bar, unified global tooltips/menus to fix black-on-black and clipped labels, fixed right-click dragging photos onto folders, capped Quick Preview at 100% native size for small images, and increased Find Duplicates label height to stop descender clipping.

<details>
<summary>Full Technical Changelog</summary>

- **Smart Hybrid Search (`src/core/query_parser.py`, `src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/db/repository.py`):**
  - Added pure-Python `CatalogEntityIndex`, `ParsedSearchQuery`, and `parse_hybrid_query()`, 2-row `SearchScopeBar` + `QueryInterpretationBar`, and async `HybridSearchController` (`_Stage1QueryRunnable`, cached floor vector scrubbing, `format_match_count()`, and ungrouped auto Relevance sorting).
- **MobileCLIP2-S2 & Layer 3 Docs (`src/core/semantic_engine.py`, `src/workers/semantic_worker.py`, `src/core/screenshot_detector.py`):**
  - Added `SEMANTIC_MODEL_SPECS` for `mobileclip2_s2` (`256×256`, `model_id` isolation), `get_model_threshold_bounds()`, boosted `fuse_semantic_and_fts_scores()`, one-click S1 → S2 upgrade in **Options → Add-ons**, and `get_semantic_doc_screenshot_ids()` unioned via `FilterQuerySpec.screenshot_boost_ids`.
- **Global Tooltips, Folder Ops & Video Seek (`src/ui/theme_tokens.py`, `src/db/folder_tree_ops.py`, `src/ui/folder_clipboard_ops.py`, `src/ui/quick_preview_dialog.py`, `src/ui/media_viewer.py`):**
  - Wired `install_universal_tooltip_filter(app)` in `apply_theme()`, removed redundant inline `QToolTip`/`QMenu` overrides, extracted `folder_tree_ops.py` and `folder_clipboard_ops.py`, capped Quick Preview zoom at 100%, and added `SingleMediaViewer.seek_video_relative()`.

</details>

---

## Essentials Photo Gallery v0.24.0

**Essentials Photo Gallery 0.24.0** trims initial window startup overhead, fixes **View → Theme ▾** switching (adding an **Icons** picker), introduces **Auto-Clean Double-Tagged Outliers**, expands **AI Subjects** to 64 customizable concepts plus custom topics, and adds zero-AI **Docs & Screenshots** detection.

### What's New

- **Faster Startup & Deferred Imports:** Eliminated duplicate startup stylesheet passes, deferred codec registration and tooltip filters until after paint, lazy-loaded World Map and OpenCV video imports, and cached ribbon font metrics.
- **View Ribbon `Theme ▾` & Icon Pack Switcher:** Moved **Photo stacks ▾** next to **Badges** in **Show details**, fixed **Light Modern** and **Dark Studio** switching, added an **Icons** picker (*Classic Aero*, *Fluent*, *Minimalist*) inside **Theme ▾**, and fixed missing Fluent icons for **Albums** and **Camera**.
- **Gallery Stacks Context Menus & Stack-Aware Counts:** Added a **Stacks ▸** submenu to photo and background right-click menus, and updated status-bar counts, group headers, Index Scrubber tooltips, and Info pane summaries to count all photos inside collapsed stacks.
- **Navigation Pane Inline Tag Creation, `F2` Rename & Drag-to-Organize:** Added inline **Add new tag**, `F2` inline rename for tags/albums/folders, and floating `Add to <album>` / `Apply <tag>` badges when dragging photos onto the Navigation Pane.
- **Double-Tagged Detection & Auto-Clean:** **Review Outliers** now surfaces **Double-tagged** faces with a filter strip (**All**, **Wrong person**, **Low match**, **Double-tagged**, **No face**), marks overlaps with `Dup (XX%)`, adds one-click **Auto-Clean Overlapping Duplicates** (`IoU ≥ 0.70`), highlights sibling frames in `Space` preview, and marks existing people with `Already in photo` when tagging.
- **Expanded AI Subjects & Zero-AI Docs/Screenshots Filter:** Expanded subjects from 12 to 64 built-in concepts plus custom topics (with **Group by category**, **Customize Subjects...**, and **Hide from Subjects**), and added metadata-only **Docs & Screenshots** detection to Quick Filter, **Find → Media type**, and Smart Albums.

### Improvements & Fixes

- **Navigation, Stack & Theme Fixes:** Fixed right-clicking a tag jumping the Navigation Pane to the top, refreshed Info pane tags on drop, reconciled stale burst/RAW+JPEG stacks when auto-stacking is disabled, fixed checkmarks in checkable trees across all four themes, and fixed `&` mnemonic rendering on ribbon menus.

<details>
<summary>Full Technical Changelog</summary>

- **Startup Latency & Theme Switcher (`main.py`, `src/ui/theme_tokens.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/right_tag_dock.py`):**
  - Added `defer_startup_hooks=True`, deferred codec registration and tooltip filter installation post-show, skipped duplicate startup `apply_theme` passes via `defer_stylesheet=True`, cached `_large_btn_fm`, lazy-loaded `WorldMapView` / `QtWebEngineWidgets`, and deferred `cv2` to video extraction paths.
  - Added `"light_modern"` / `"dark_studio"` aliases, `"theme"` icon, and `build_view_theme_menu()` with exclusive **Theme** / **Icons** actions.
- **Double-Tagged Outliers, Subjects & Docs/Screenshots (`src/ui/batch_people_view.py`, `src/ui/tag_someone_dialog.py`, `src/core/subject_catalog.py`, `src/ui/customize_subjects_dialog.py`, `src/core/screenshot_detector.py`):**
  - Added `_query_double_tagged_outliers()`, `outlier_filter_bar`, `btn_auto_clean_double` (`IoU >= 0.70`), sibling box preview, and `already_tagged_ids` indicator.
  - Added 64-concept `SubjectPreset` catalog (`subjects_prefs.json`), `CustomizeSubjectsDialog`, and `screenshot_doc_sql_clause()` / `is_screenshot_or_document()` wired into `FilterQuerySpec` and Smart Albums.
- **Stack Counts & Navigation Pane UX (`src/ui/grid_model.py`, `src/ui/grid_view.py`, `src/ui/left_nav_dock.py`):**
  - Added stack-aware `_record_photo_count()` / `selected_photo_count()`, **Stacks ▸** menus, inline tag creation / `F2` rename, drag-drop assignment badges, and right-click scroll fix.

</details>

---

## Essentials Photo Gallery v0.23.0

**Essentials Photo Gallery 0.23.0** adds the right-edge **Index Scrubber**, **Quick Filter / Sort / Group dropdowns** in the Search bar, **streamlined Home & View ribbons**, **35mm-equivalent focal length** calculation and grouping, **Smart Album EXIF range slider** improvements, and **automatic People avatar backfilling**.

### What's New

- **Index Scrubber:** Slim navigation bar beside the Gallery scrollbar replacing the old Table of Contents; adapts to every **Group by** mode (years/months, A–Z, rating/optical labels, colour swatches) with a live group and count callout on hover or drag. Toggle via **Show Index** in the right-click menu or **View → Group by ▾**.
- **Search Bar Quick Filter, Sort & Group Dropdowns:** Added **Filter**, **Sort**, and **Group by** dropdowns directly on the Search bar mirroring the right-click menu and ribbon.
- **Streamlined Home & View Ribbons:** Merged **People tag** and **Batch people tag** into **People tag ▾**, replaced the wide **Arrange list** box with compact **Group by ▾**, **Sort by ▾**, and **Reverse sort**, merged **Photo layout** into **Gallery Layout ▾** (moving **Photo stacks ▾** onto **View → Views**), and improved narrow-window compaction.
- **35mm-Equivalent Focal Length & Granular EXIF Grouping:** Calculates 35mm-equivalent focal lengths (protecting interchangeable-lens fisheyes), displays them in the Info pane (`5.8 mm (35 mm eq.)`), backfills existing libraries in the background, and expands **ISO**, **Aperture**, and 5-bucket **Focal Length** grouping.

### Improvements & Fixes

- **Smart Album EXIF Sliders & Counts:** Added open-ended edge stops (`≤10mm` / `600mm+`, `≤ISO 50` / `ISO 25600+`, `≤f/1.2` / `f/22+`), fixed operator-switch range carryover, and aligned Smart Album counts with visible grid items (excluding collapsed stack children and Live Photo companions).
- **Navigation, Avatars, Fresh Start & Logging Fixes:** Fixed **Group by: Month** being overridden, deduplicated camera manufacturer prefixes, refreshed the blank-space **View ▸** menu with icons and **Show Index**, fixed dropdown arrow alignment on 2-line ribbon buttons, launched the First-Run Setup Wizard automatically after **Fresh Start**, backfilled missing People avatar crops after scans, and silenced noisy FFmpeg/OpenCV H.264 console warnings.

<details>
<summary>Full Technical Changelog</summary>

- **Index Scrubber & Responsive Ribbon (`src/ui/group_scrubber_rail.py`, `src/ui/search_scope_bar.py`, `src/ui/ribbon_toolbar.py`, `src/ui/grid_view.py`):**
  - Added `GroupScrubberRail` + `_ScrubberCallout` + `O(G)` `compute_rail_markers()` with 4-theme `ThemeTokens` styling and `"ui/show_group_index"` persistence.
  - Added `btn_quick_filter`, `btn_quick_sort`, `btn_quick_group`, `_zoom_compact_widget`, `btn_views_collapsed`, fixed `Gallery\nLayout ▾` split button text, and progressive narrow-width cascades across **View** and **Find**.
- **35mm-Equivalent Resolver & EXIF Backfill (`src/utils/media_metadata.py`, `src/workers/focal35_backfill_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/smart_album_dialog.py`):**
  - Added `compute_focal_length_35mm()`, `extract_focal_length_35mm_from_file()`, `format_camera_display_name()`, `media.focal_length_35mm` (`idx_media_focal35`), `recheck_focal35_sub10mm_v1` migration, and `Focal35BackfillWorker` with DB fallback for cloud stubs.
  - Added open-ended `SteppedRangeSlider` bounds, operator-switch coercion, `count_smart_album_matches()` alignment, and granular EXIF/camera SQL grouping.
- **Fresh Start, Avatars & Logging (`src/ui/main_window.py`, `main.py`):**
  - Cleared `first_run_setup_completed` on Fresh Start, triggered `_start_async_avatar_backfill()` on `on_sync_finished()`, and suppressed noisy FFmpeg/OpenCV H.264 logs via `OPENCV_FFMPEG_CAPTURE_OPTIONS` and `QT_LOGGING_RULES`.

</details>

---

## Essentials Photo Gallery v0.22.0

**Essentials Photo Gallery 0.22.0** adds **Automatic Trip & Event Clustering**, an **Axial Defringe** slider in Fine Tune, **Scheduled Automatic Catalog Backups**, a **Find similar** ribbon button, and polish across editing, Markup, Collage, Options, and the filmstrip.

### What's New

- **Automatic Trip & Event Clustering:** Group by **Events / Trips** to separate local events and merge multi-day travel into named trips (e.g. *Trip to Paris — 12–16 Jun 2025*), and right-click any group header to **Save Trip / Event as Album...**.
- **Axial Defringe Slider:** New slider in **Fine Tune (Advanced) → Adjust Detail** to reduce purple and green colour fringes along high-contrast backlit edges.
- **Scheduled Automatic Catalog Backups:** Optional Daily, Weekly, or Monthly catalog backups in **Options → Database** (off by default) with automatic rotation (keep 1–20 backups) and a custom folder.
- **Modernized Options → Import & Find Similar Button:** Streamlined device import defaults feeding the Import Wizard directly, and added **Find similar** to the **Find** ribbon tab.

### Improvements & Fixes

- **Filmstrip, Save as Copy & Collage Fixes:** Keeps the selected photo centered in the filmstrip, refreshes/highlights newly saved copies without spurious unsaved prompts, merges duplicate slash-variant folders on startup, scales **Then & Now** collage borders proportionally, and stacks portrait canvases vertically.
- **Markup, Options, Ribbon & Framing Polish:** Removed the redundant dropdown arrow on the Markup text-size stepper, fixed foreground/background colour swapping on reselected items, eliminated the blank flash when opening Options, unified dropdown arrows and group borders across themes, disabled **Edit** ribbon tools with no selection, restored 4-edge window resizing, refined **Esc**/double-click navigation, and renamed Home **Geotag** to **Map**.

<details>
<summary>Full Technical Changelog</summary>

- **Trip Clustering, Defringe & Scheduled Backups (`src/core/trip_clustering.py`, `src/imaging/opencv_engine.py`, `src/core/scheduled_backup.py`, `src/ui/options_dialog.py`):**
  - Added `O(N)` temporal/geo clustering (`Δt > 6h` event split, `≤ 36h` away-from-home trip merging), `group_mode == "trips"` SQL path, and `save_group_as_album()`.
  - Added `defringe` / `apply_axial_defringe()` (CIE Lab Sobel edge-masked chroma suppression) and `ScheduledBackupConfig` / `run_scheduled_backup()` with `catalog_auto_*.db` rotation.
- **Save as Copy, Folder Deduplication & UI Polish (`src/ui/media_viewer.py`, `src/db/repository.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/theme_tokens.py`, `src/ui/win32_frame.py`):**
  - Flushed active markup before `save_as_copy()`, normalized paths in `upsert_folder()` / `get_media_id_by_file_path()`, added startup `deduplicate_slash_folders()`, centered `BottomFilmstripDock._center_active_media()`, unified `build_combobox_qss()`, moved Options add-on probes off-thread, added `btn_find_similar` and `set_edit_grid_selection_enabled()`, and fixed Win32 DWM resize framing.

</details>

---

## Essentials Photo Gallery v0.21.0

**Essentials Photo Gallery 0.21.0** introduces a 4th visual theme (**Dark Modern**), **Hover Previews** for GIFs and videos in Grid View, faster flicker-free startup, and under-the-hood cleanup.

### What's New

- **Dark Modern Theme & Live Setup Preview:** A Windows 11-style dark theme with flat borderless tabs, subtle blue active underlines, and paired Fluent icons. The First-Run Setup Wizard offers all 4 themes with live preview.
- **Hover Preview for GIFs & Videos:** Hovering over an animated GIF, animated WebP, or video in Grid View previews it in place without triggering OneDrive cloud downloads.
- **Faster, Flicker-Free Startup:** Opens directly into the themed Ribbon and a `"Loading..."` view at your saved window size before populating your library.

### Improvements & Fixes

- Automatically pairs Classic Aero icons with Light Aero / Dark Studio and Fluent icons with Light Modern / Dark Modern.
- Fixed People Directory header and section title contrast in dark themes, improved narrow-window View and Edit ribbon compaction, smoothed filmstrip open/close animation, and reduced thumbnail flicker.

<details>
<summary>Full Technical Changelog</summary>

- **Architecture Boundaries & Module Extractions (`src/ui/wlpg_icons.py`, `src/utils/xmp_parser.py`, `src/utils/media_metadata.py`, `src/ui/create_studio/workers.py`):**
  - Extracted procedural Aero icon rendering into `src/ui/wlpg_icons.py`, shared XMP parsing into `src/utils/xmp_parser.py`, EXIF/IPTC/MP4 helpers into `src/utils/media_metadata.py`, and Create Studio workers into `src/ui/create_studio/workers.py` (retiring legacy `src/ui/create_studio_dialogs.py`).
  - Moved `install_universal_tooltip_filter` out of `src/utils/scan_logger.py` into `src/ui/theme_tokens.py` and added AST architecture boundary checks.
- **ThemeTokens & Hover Preview (`src/ui/theme_tokens.py`, `src/ui/hover_preview_controller.py`, `src/ui/win32_frame.py`):**
  - Expanded `ThemeTokens` with `style_family`, `icon_theme`, radius/header/banner/scrollbar tokens, and shared QSS builders; added `DARK_MODERN_TOKENS` (`dark_modern`).
  - Added `HoverPreviewController` (`QMovie` for GIF/WebP, `_VideoStripWorker` for videos), `defer_initial_load` startup shell, and `WM_ERASEBKGND` suppression.

</details>

---

## Essentials Photo Gallery v0.20.1

**Essentials Photo Gallery 0.20.1** fixes OneDrive `Pictures` folder detection on first launch and improves View ribbon compaction at 150% Windows DPI scaling.

### Improvements & Fixes

- Automatically detects OneDrive-redirected `Pictures` folders during first-run setup, folder management, and imports instead of defaulting to an empty local folder.
- Improved View ribbon compaction on 1080p screens at 150% Windows DPI scaling and narrower windows so `Arrange list`, `Show details`, and `Compare` never overlap.

<details>
<summary>Full Technical Changelog</summary>

- **Windows Known Folder Helper (`src/utils/paths.py`, `src/ui/main_window.py`, `src/ui/dialogs.py`, `src/ui/folder_manager_dialog.py`):**
  - Added `get_user_pictures_dir()` (`SHGetKnownFolderPath(FOLDERID_Pictures)`) preferring the first populated directory across Windows Known Folders and OneDrive roots.
- **View Ribbon Compaction (`src/ui/ribbon_toolbar.py`):**
  - Adjusted View tab breakpoints and added zero-overlap cascade fallback in `_sync_page_group_widths()`.

</details>

---

## Essentials Photo Gallery v0.20.0

**Essentials Photo Gallery 0.20.0** introduces a **3-step First-Run Setup Wizard**, **Camera, EXIF & Dominant Colour filtering**, **Smart Album range sliders**, and **Copy / Paste Edit Adjustments**.

### What's New

- **First-Run Setup Wizard:** New installs launch a 3-step wizard to choose your theme, watched folders, metadata write-back safety, and optional Face Recognition (revisit anytime from **Options → General**).
- **Camera, EXIF & Dominant Colour Filters:** Filter from **Find → File details** by Camera, ISO, Aperture, Focal length, 10 dominant colour swatches, or Favourites, and group by **ISO**, **Aperture**, **Focal length**, or **Colour**.
- **Smart Albums EXIF Rules & Range Sliders:** Build Smart Albums using Lens, ISO, Aperture, and Focal Length with dual-handle range sliders.
- **Copy & Paste Edit Adjustments (`Ctrl+Shift+C` / `Ctrl+Shift+V`):** Copy Fine Tune and geometry adjustments onto another photo or a batch selection in Grid View with automatic backups and undo.

### Improvements & Fixes

- Replaced the unsaved-edits prompt with a themed **Save Changes** dialog (**Don't Save**, **Keep Editing**, **Save as Copy**, **Save**).
- Upgraded group header arrows in Grid View to sharper chevrons.

<details>
<summary>Full Technical Changelog</summary>

- **Onboarding & Save Changes (`src/ui/dialogs.py`, `src/ui/media_viewer.py`):**
  - Added `FirstRunSetupWizard` (3-step `QStackedWidget` with live theme preview, root-folder loading, write-back toggle, and optional `buffalo_l` download) and `UnsavedChangesDialog` replacing `QMessageBox`.
- **Indexed EXIF, Colour Mask & Smart Album Sliders (`src/db/connection.py`, `src/db/repository.py`, `src/core/duplicate_finder.py`, `src/workers/signature_backfill_worker.py`, `src/ui/smart_album_dialog.py`):**
  - Added `media.lens_model`, `idx_media_exif_filter(iso, focal_length, f_number)`, `media_signatures.color_mask` (`idx_media_signatures_color`), `compute_dominant_color_mask()`, and `SteppedRangeSlider` dual-handle stops.
- **Copy / Paste Adjustments (`src/imaging/opencv_engine.py`, `src/ui/dialogs.py`, `src/ui/grid_view.py`):**
  - Added `describe_recipe_changed_groups()`, `merge_recipe_groups()`, `PasteAdjustmentsDialog`, `apply_pasted_recipe()`, batch grid paste with backups, and vector group header chevrons in `MediaCardDelegate`.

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

- Added unified **Hold-to-Compare (`B`)** across Spot Fix, Fine Tune, and Depth & Light, plus **`Z` / `X`** Pick/Reject culling shortcuts.
- Made optional AI add-on downloads resumable with integrity verification, and added content-sniffed decoding for misnamed PNG/WebP files.
- Added a notice banner in **People** when Face Recognition models aren't downloaded yet, refined default Options settings and plain-English tooltips, and improved video handling in Quick Preview, Compare, and Immersive (`F4`) mode.

<details>
<summary>Full Technical Changelog</summary>

- **Crop & Perspective Pipeline (`src/imaging/opencv_engine.py`, `src/ui/crop_tool.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`):**
  - Added `perspective_v`/`perspective_h`/`flip_h`/`flip_v`, `build_perspective_homography()`, `apply_geometry_transform()`, `estimate_auto_perspective()`, 5-group contextual `tab_crop`, and `DEFAULT_AUTO_ADJUST_OPTIONS` (7 persisted passes).
- **Markup Studio & Editing Workflow (`src/ui/markup_overlay.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`):**
  - Added `_AdaptiveStackedWidget`, live border-draggable/in-place editable text boxes with Undo/Redo snapshots, `flatten_markup_element_roi()`, `PixelArrayUndoCommand.from_roi_patch()`, `Shift+Drag` straight-line healing, global `Key_B` Hold-to-Compare, `Key_Z`/`Key_X` culling, and `closeEvent()` unsaved-edits guard.
- **Storage Reliability, Downloads & Format Sniffing (`src/utils/downloader.py`, `src/db/connection.py`, `src/utils/paths.py`, `src/imaging/image_loader.py`):**
  - Extracted `download_file_resumable()` (`Range` resume, `X-Linked-Etag` SHA-256 check, HTML guard); added `quick_check_db()`, `migrate_database_directory()`, offline-volume recovery, and `sniff_image_format()` with `setDecideFormatFromContent(True)`.
- **Auto-Updates, Release Notes & Video Polish (`src/version.py`, `src/ui/dialogs.py`, `src/ui/people_directory_view.py`, `src/ui/bottom_filmstrip_dock.py`, `photogallery.spec`):**
  - Added `sanitize_release_notes_markdown()`, `load_local_release_notes()`, configurable update checks, `PeopleFaceModelBanner`, updated defaults (`jpeg_quality=90`, `auto_group_raw_jpeg=True`, `retention_days=180`), `VideoUnavailablePage`, and smooth `BottomFilmstripDock.animate_visible()`.

</details>

---

## Essentials Photo Gallery v0.18.0

**Essentials Photo Gallery 0.18.0** delivers major **startup and large-library speedups**, **non-blocking Find Similar**, **Semantic Smart Albums**, **Photo Stacks** improvements, and **Video Frame Capture**.

### What's New

- **Much Faster Launch & Browsing:** Cut cold startup on large libraries from ~14 s to ~3 s, sped up Navigation pane updates and **Batch People Tagging**, and moved People Directory loading and large Retouch strokes off the UI thread.
- **Non-Blocking Find Similar:** Right-click any photo to find visual and AI-semantic matches with progressive background results and a Stop button—plus quiet background signature indexing from existing thumbnails (zero disk or OneDrive reads).
- **Semantic Smart Albums:** Add **Subject / Semantic Search (AI)** rules to Smart Albums using built-in Subjects or natural-language queries.
- **Photo Stacks & Monochrome Tag Badges:** Filter by **View stacks only**, see stack filenames on hover, delete/move/rename RAW+JPEG pairs and bursts together, and optionally show monochrome **Geotagged**, **Descriptive tagged**, and **People tagged** badges.
- **Video Frame Capture:** Save any still frame from a video as a photo directly from Single Image View.

### Improvements & Fixes

- Upgraded **Auto Exposure** and **Auto Color** for safer highlights and more natural white balance, and aligned Exposure/Color 3×3 preset grids.
- Added Flag squircle badges in Mosaic/Tiles/Masonry layouts, widened the gallery scrollbar, and made **Favourites** always enabled.
- Improved **World Map View** so visible cluster thumbnails generate in parallel and clicking a cluster filters directly.
- Unified the right-click photo menu across Grid View and Single Image View, and sped up **Find Duplicates** by reusing cached visual signatures and sharpness.

<details>
<summary>Full Technical Changelog</summary>

- **Duplicate Finder, Semantic `Find Similar` & Smart Albums (`src/core/duplicate_finder.py`, `src/ui/smart_album_dialog.py`, `src/workers/signature_backfill_worker.py`):**
  - Reused cached `laplacian_sharpness` from `media_signatures`, blended MobileCLIP-S1 (`0.45`) with visual similarity (`0.55`) in `find_similar_to_photo()`, vectorized `_score_batch()` in NumPy, replaced blocking progress dialogs with streaming `partial_cb`, added `SignatureBackfillWorker` (thumbnail-only, zero disk reads), and added `"semantic_subject"` Smart Album rules.
- **Startup, Indexing & Navigation SQL (`src/db/connection.py`, `src/db/repository.py`, `src/ui/people_directory_view.py`, `src/core/semantic_engine.py`):**
  - Guarded `confirmed_count` migration with `schema_flags` (`migrate_confirmed_people_v1`), deferred `deduplicate_media_people()`, lazily initialized `QMediaPlayer`/FFmpeg, added covering partial indexes (`idx_media_rating_active`, `idx_media_date_active`, `idx_media_places_active`, `idx_media_people_pending_*`), vectorized `SemanticVectorRepository.load_matrix()`, and moved `PeopleDirectoryView` loading off-thread.
- **Badges, Stacks, Editing & Video Frame Capture (`src/ui/grid_view.py`, `src/ui/right_tag_dock.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`, `src/imaging/video_frame_capture.py`):**
  - Added default-off monochrome tag badges (`annotate_tag_badges()`), togglable Motion badge, always-on Favourites, Mosaic/Tiles/Masonry Flag badges, `View stacks only` filter, stack-aware delete/move/rename, unified Grid/Viewer context menus, middle-elided Info Pane folder paths, async large Retouch and AI Straighten/Expand workers, upgraded `analyze_auto_adjust()`, 2-column `TagHierarchyDialog` with `Alt+1..9` badges, and JPEG still-frame extraction in `video_frame_capture.py`.

</details>

---

## Essentials Photo Gallery v0.17.0

**Essentials Photo Gallery 0.17.0** introduces **Tiles** and **Masonry** gallery layouts, local **AI Subjects & Semantic Search**, **automatic Photo Grouping**, **multi-select navigation**, **Batch People Tagging** and **Create Studio** upgrades, and broad freeze-elimination fixes.

### New Gallery Views (`Grid`, `Mosaic`, `Tiles` & `Masonry`)

- **Four Ways to Browse Your Library:** Alongside classic **Grid** and landscape **Mosaic**, switch to **Tiles** (clean square tiles) or **Masonry** (portrait-priority waterfall layout) via the **View mosaic ▾** button on the **View** ribbon.
- **Stay Right Where You Were:** Switching layouts or resizing the window keeps your selection and viewport anchor intact instead of jumping back to the top.
- **Cleaner Badges & Controls:** Unified rating/favourite badges, filmstrip borders on video tiles, a crisp Motion Photo icon, and a **Badges ▾** menu to toggle overlays individually or all at once.

![New clean Tiles view in gallery mode](docs/images/release-0.17.0/tiles-gallery-view.jpg)

### New Way to Find Photos: AI Subjects & Local Semantic Search

- **Browse by Visual Subject:** Turn on **Subjects** in **File → Options → General** to filter across 12 built-in categories with live counts and multi-select support.
- **Private, 100% Local Search:** Powered by the optional **MobileCLIP-S1** add-on (**File → Options → Add-ons**), running offline using your thumbnail cache and blending with keywords, tags, and OCR text.

![AI Subjects filtering in the Navigation pane](docs/images/release-0.17.0/subjects-ai-search.jpg)

### Photo Grouping, Multi-Select Navigation & Picasa Polish

- **Automatic Photo Grouping (Bursts & RAW+JPEG):** Use **Photo grouping ▾** on the **Home** ribbon to group bursts and RAW+JPEG pairs, pick the sharpest cover, expand/collapse with **`S`**, or press **`C`** to compare side by side.
- **Multi-Select Across the Navigation Pane:** Ctrl/Shift-select multiple **Folders**, **Places**, **Cameras**, **Tags**, **Dates**, or **Subjects** with subtree highlighting and an optional **Cameras** section.
- **Cleaner Filters & Picasa Folder Manager:** Simplified **Flagged** and **Media type** filters, **Include subfolders** in Picasa prompts, and **View Picasa Folders...** in **Options → Import**.

### Create Studio, Editor & Batch People Tagging

- **Create Collage & Editor Polish:** Grid default with gap-free fill, drag-and-drop photo strip, **Polaroid Border Captions**, canvas rotation (`-45°` to `+45°`), and fixes for **Colour Pop**, **Depth & Light** Reset, **Spot Fix** Object Eraser, and **Fine Tune** Straighten.
- **Batch People Tagging Improvements:** Right-click any person to jump to their photos, keep your person filter when inspecting a photo, preserve lower-confidence suggestions on partial actions, restore the Navigation pane on Back, and eliminate idle flicker.
- **Keyboard Shortcuts (`F1`) & Quick-Tag Hotkeys (`Alt+1..9`):** Searchable shortcuts guide via **`F1`**, configurable `Alt+1..9` hotkeys, clickable **Folder** link in the Info pane, and cleaner motion-photo playback.

### Smoother & More Reliable

- **Major Freeze & Crash Fixes:** Eliminated UI freezes across folder watching, People view, Batch People Tagging, AI Object Eraser, Save as Copy, and Map pre-warming, plus capped freeze and native crash logs.

<details>
<summary>Full Technical Changelog</summary>

- **Visual Signatures & Auto-Stacking (`src/workers/thumbnail_worker.py`, `src/db/repository.py`, `src/ui/grid_view.py`):**
  - Computed `phash64`, `dhash64`, `laplacian_sharpness`, and `lab_haar` during thumbnail decode (`media_signatures`); hardened `auto_stack_raw_jpeg_pairs()` / `auto_stack_bursts()` with `Ctrl+Z` undo and `reconcile_stack_after_delete()`.
- **4-Mode Layout Engine (`src/ui/grid_model.py`, `src/ui/grid_view.py`, `src/ui/ribbon_toolbar.py`):**
  - Added `"tiles"` and `"masonry"` layouts alongside `"wlpg_grid"` and `"mosaic"`, viewport anchor/selection preservation, and `Badges ▾` split menu.
- **Local Semantic Search & AI Subjects (`src/core/semantic_engine.py`, `src/workers/semantic_worker.py`, `src/ui/left_nav_dock.py`):**
  - Added `SemanticEngine` (MobileCLIP-S1 FP16 ONNX), `SemanticVectorRepository` (`semantic_vectors.db`), `SemanticIndexWorker`, RRF fusion, and `_SubjectsCountWorker`.
- **Navigation, Picasa, Editor & Diagnostics (`src/ui/left_nav_dock.py`, `src/ui/picasa_import_dialog.py`, `src/ui/media_viewer.py`, `src/ui/create_studio/`, `src/utils/freeze_watchdog.py`):**
  - Added multi-select navigation with subtree highlighting, `PicasaFoldersDialog`, async Object Eraser worker, Collage overhaul, Batch People context menus/filter persistence, `MainThreadFreezeWatchdog` (`logs/freeze_traces.log`), and `faulthandler` (`logs/crash.log`).

</details>

---

## Essentials Photo Gallery v0.16.0

**Essentials Photo Gallery 0.16.0** delivers faster **World Map View** and thumbnail grid browsing, fullscreen **Quick Preview (`Space`)**, a **draggable Filmstrip**, an overhauled **Export / Resize** dialog, **Favourites & Tri-State Culling Flags**, and an **auto-detecting Google Picasa importer**.

### Much Faster Map View, Grid & RAW Browsing

- **Offline World Map:** World Map View and Adjust Location open offline with Web Worker pin clustering, responsive panning/zooming, and a **Current View / Entire Library** toggle.
- **Faster Thumbnails & RAW Previews:** Cached thumbnails load in batches without waiting on slow RAW or video decodes, and camera RAW files extract embedded previews directly.
- **Sharper HiDPI & Panorama Thumbnails:** Higher-resolution thumbnail caching with dedicated panorama sizing and **Rebuild Thumbnail Cache** in **Options → Database**.

### Quick Preview & Draggable Filmstrip

- **Fullscreen Quick Preview (`Space`):** Borderless full-screen preview with floating filename, star rating, and Pick/Reject/Favourite controls (`←`/`→` browse, `0–5` rate, `P`/`X`/`U` flag, `F` favourite, `Shift` to auto-advance).

![Spacebar Quick Preview fullscreen lightbox](docs/images/release-0.16.0/quick-preview-spacebar.jpg)

- **Draggable Filmstrip & Pull-Tab:** Sleek headerless filmstrip in Single Image View with a bottom-left show/hide tab; drag its top edge taller (up to `148px`) to scale thumbnails smoothly.

![Draggable filmstrip and Zoom Minimap in Single Image View](docs/images/release-0.16.0/filmstrip-updated.jpg)

### Upgraded Export / Resize & Culling Tools

- **Overhauled Export / Resize Dialog:** Defaults to **Original size**, with expandable **Fit within**, **Exact W × H**, **Percentage**, custom saved presets, and filename templates with live preview.

![Updated Export and Resize dialog](docs/images/release-0.16.0/export-resize-dialog.png)

- **Zoom Minimap, Batch Rename (`F2`) & Camera AF Overlay (`A`):** Pan zoomed-in photos with a corner minimap, rename selections using templates (`{name}`, `{date}`, `{seq}`, `{camera}`) with sidecar syncing, and press **`A`** to view camera autofocus points.

### Favourites, Tri-State Flags & Google Picasa Import

- **Separate Favourites & Culling Flags:** Keep permanent **Favourites** (`F`) separate from **Pick / Neutral / Reject** flags (`P`/`X`/`U`), backed by live-counted **Smart Albums**.
- **Auto-Detecting Google Picasa Importer:** Spots `.picasa.ini` and `contacts.xml` files when scanning folders to import stars, captions, tags, face regions, and albums non-destructively.
- **Welcome Screen & Auto-Closing Updater:** 3-card Welcome screen for empty libraries, Dark Theme fixes, and an update installer that closes the app cleanly when upgrading.

<details>
<summary>Full Technical Changelog</summary>

- **World Map Overhaul (`src/ui/map_view.py`, `resources/leaflet/`):** Bundled Leaflet `1.9.4` + Web Worker clustering (`map_clusters_worker.js`), `gallerythumb://` scheme handler, `query_map_overview_cells()`, `media_rtree`-backed bounds, incremental marker diffing, and idle pre-warm.
- **Thumbnail & RAW Pipeline (`src/workers/thumb_scheduler.py`, `src/db/repository.py`, `src/imaging/image_loader.py`):** Split `BatchThumbCacheWorker` from disk decodes, added `ThumbnailWriteCoalescer`, `BatchFaceCropWorker` prefetching, `extract_tiff_embedded_jpeg()` RAW fast-path, `ScanCrashTrace`, and raised `THUMB_MAX_DIM` to `384` (WebP quality `85`).
- **Culling, Filmstrip & Export (`src/ui/quick_preview.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/export_dialog.py`, `src/ui/batch_rename_dialog.py`):** Added `Space` Quick Preview, resizable `BottomFilmstripDock`, Zoom Minimap, two-phase atomic Batch Rename with sidecar sync, and MakerNote AF point overlay (`A`).
- **Favourites, Flags & Picasa (`src/core/picasa_importer.py`, `src/ui/picasa_import_dialog.py`, `src/ui/welcome_overlay.py`):** Added `is_favourite` and `is_rejected` columns, built-in Smart Albums, `.picasa.ini`/`contacts.xml` importer, `WelcomeEmptyOverlay`, and auto-closing updater.

</details>

---

## Essentials Photo Gallery v0.15.0

**Essentials Photo Gallery 0.15.0** introduces integrated full-window **Create Studio** workspaces, **Depth & Light 2.0 (3D Relight)**, a unified **Crop & Straighten** bar, an upgraded **Resize & Export** dialog, and **OneDrive** and third-party XMP safety improvements.

### Revamped Create Studio (Full-Window Workspaces)

- **Integrated Studio Experience:** **Collage**, **Photo Fuse**, **Panorama**, **Colour Pop**, and **3D Cinematic** open as full-window workspaces with a contextual Ribbon tab, right-hand inspector, zoomable canvas, and bottom photo strip.
- **Collage:** Blended, Grid, Polaroid, and Then & Now layouts with social/print presets, background colours, per-photo pan/zoom, and drag-and-drop reordering.
- **Photo Fuse:** Full-canvas group expression swapping with **Compare Original**.
- **Panorama:** Interactive stitching with optional **AI Fill Gaps** for uneven borders.
- **Colour Pop:** Quick Style colour swatches (**Red**, **Blue**, **Green**, **Warm**, **Cool**) and edge-snapping selection brushes.
- **3D Cinematic:** 2.5D depth-parallax motion presets with MP4 export.
- **Collapsible Bottom Filmstrip:** Toggle a sleek bottom filmstrip in Single Image View to jump between photos quickly.

![Create Studio Collage workspace](docs/images/release-0.15.0/create-studio-collage.jpg)

### Depth & Light 2.0: 3D Relight Studio

- **Interactive 3D Virtual Lights:** Add up to 3 independent **Point**, **Spot**, or **Rim** lights with draggable orbs and aim handles, adjusting temperature (`1800K–10000K`), intensity, softness, distance, spot cone, gloss, and gobo shadows.
- **One-Click Relight Looks:** Six lighting sphere presets (**Warm Streetlamp**, **Golden Rim**, **Rembrandt**, **Dual Neon**, **Moonlit**, **Window Gobo**).

![Depth and Light 3D Relight studio with virtual lights](docs/images/release-0.15.0/depth-3d-relight.jpg)

### Unified Crop & Straighten + Resize & Export

- **Draw-a-Line Straighten & Aspect Ratios:** Draw a horizon line, fine-tune with `-15°..+15°` (double-click to reset), or click **Auto**; use **↻ Flip (`X`)**, cycle composition grids (`G`), and preview **AI Expand** fill zones.
- **Flexible Resize & Export:** Export using **Fit within**, **Exact W × H**, or **Percentage**, with custom presets, live file-size estimates, `JPEG`/`WebP`/`PNG` quality controls, and **Strip GPS & EXIF metadata**.

### Safety, Reliability & Everyday Polish

- **OneDrive Files On-Demand Protection:** Background scanners, thumbnailers, OCR, and face detection skip cloud-only OneDrive placeholders to avoid triggering downloads.
- **Third-Party XMP Preservation:** Preserves edits made in Lightroom, Camera Raw, or darktable when file write-back is enabled.
- **Context Menus & On-Demand OCR:** Cleaner right-click menus with an **AI & Scan ▸** submenu including **Scan for text (OCR)**.

<details>
<summary>Full Technical Changelog</summary>

- **Create Studio & Filmstrip (`src/ui/create_studio/`, `src/ui/bottom_filmstrip_dock.py`):** Migrated Collage, Photo Fuse, Panorama, Colour Pop, and 3D Cinematic from modal dialogs to integrated main-window workspaces with contextual Ribbon tabs and `BottomFilmstripDock`.
- **Depth & Light 2.0 (`src/imaging/creative_effects.py`, `src/ui/right_tag_dock.py`):** Added joint-guided depth refinement, multi-scale Scharr + hemispherical subject normals, optional ONNX normal-map models, linear-light ambient dimming, up to 3 virtual 3D lights, and 6 presets.
- **Crop, Export & Theme Architecture (`src/ui/crop_tool.py`, `src/ui/export_dialog.py`, `src/ui/theme_tokens.py`):** Unified Crop & Straighten bar and `ThemeTokens` + semantic `uiRole` properties across Aero/Fluent/Dark Studio.
- **Safety & Worker Hardening (`src/workers/`, `src/metadata/xmp_writer.py`, `src/ui/main_window.py`):** Added Windows `st_file_attributes` OneDrive cloud-only guards across background workers, surgical `merge_wlpg_xmp_packet()` namespace preservation, clean Fresh Start shutdown, and pooled Map cluster thumbnails.

</details>

---

## Essentials Photo Gallery v0.14.0

**Essentials Photo Gallery 0.14.0** introduces **Advanced Fine Tune** with **Automatic Regional Masks**, a **revamped Duplicates Finder** paired with **Find Similar Photos**, and **Companion Phone GPS Matching** for automatic geotagging.

### Fine Tune Advanced Mode & Automatic Regional Masks

- **Advanced Fine Tune:** Switch from **Basic** to **Advanced** for a live RGB histogram, **Smart Enhance**, **Whites** & **Blacks**, **Structure**, **Tone Curve** (`RGB` + individual channels), **White Balance Eyedropper**, **8-Band Color Mixer (HSL)**, **Orton Glow / Golden Hour**, and **Film Grain**.

![Fine Tune Advanced mode with Tone Curve and RGB Histogram](docs/images/release-0.14.0/fine-tune-advanced-curve.jpg)

- **Automatic Regional Masks (`Whole | Subject | Background | Sky`):** Isolate and adjust **Subject**, **Background**, or **Sky**, refine edges with the **Add (+) / Subtract (-)** brush, and inspect a live region histogram.

![Automatic Sky regional mask in Fine Tune](docs/images/release-0.14.0/fine-tune-regional-sky-mask.jpg)

### Revamped Duplicates Finder & New Find Similar Photos

- **Revamped Duplicates & Bursts Workspace:** Dedicated **Duplicates** Ribbon tab with **Compare Selected**, **Info Pane**, **Auto-Pick** rules, **Metadata Merge** on delete, **Move Duplicates...**, and customizable card details.

![Revamped Find Duplicates workspace](docs/images/release-0.14.0/duplicates-finder-revamped.jpg)

- **New Find Similar Photos:** Right-click any photo and choose **Find Similar** to discover visually matching shots with a live similarity slider (`70%–98%`).

![Find Similar Photos results with similarity slider](docs/images/release-0.14.0/find-similar-results.jpg)

### Auto-Geotagging from Phone Photos or GPX Tracks

- **Match Locations from Timed Photos (`Home → Geotag ▾`):** Copy GPS locations from phone photos or a `.gpx` track onto camera photos taken around the same time, with side-by-side previews, optional clock sync, and Undo (`Ctrl+Z`).

![Match Locations from Timed Photos side-by-side preview](docs/images/release-0.14.0/gps-match-locations.jpg)

### Other Notable Improvements

- **Fresh Start Reset & Faster Library Management:** Added **Fresh Start (Reset Catalog & Thumbnails)** in **Options → Database**, faster Face Recognition startup, snappier **Folder Manager** opening, and smoother large-folder indexing.
- **Everyday Polish & Fixes:** Click anywhere on the video seek bar to jump, keep the title bar visible in **Immersive Mode (`F4`)**, true A–Z folder sorting, and fixes for Object Eraser, the 99% LaMa download hang, and Private Folder persistence.

<details>
<summary>Full Technical Changelog</summary>

- **Fine Tune Advanced & Regional Masking (`src/ui/right_tag_dock.py`, `src/imaging/opencv_engine.py`, `src/imaging/creative_effects.py`):** Added Basic/Advanced Fine Tune toggle, live RGB histogram, `Smart Enhance`, `Whites`/`Blacks`, `Structure`, `Tone Curve`, WB Eyedropper, 8-band HSL mixer, Sharpen Masking, Color Noise, Vignette Feather, Orton Glow, Film Grain, and `DepthAndMatteEngine` automatic Subject/Background/Sky masks.
- **Duplicates & Visual Similarity (`src/ui/duplicates_workspace.py`, `src/core/duplicate_engine.py`):** Redesigned Duplicates workspace with contextual Ribbon tab, Auto-Pick, metadata merge on delete, and Find Similar Photos (LAB color palette + perceptual hash matching with live `70%–98%` slider).
- **GPS Matching (`src/ui/gps_match_dialog.py`):** Added timestamp-based companion phone GPS matching and `.gpx` track interpolation with 2-photo clock offset calibration and `Ctrl+Z` undo.
- **Performance & Fixes (`src/core/face_engine.py`, `src/ui/folder_manager_dialog.py`, `src/ui/main_window.py`):** Session-cached `FaceEngine` (`["detection", "recognition"]`), grouped `media_count` queries, Fresh Start Reset, and fixes for LaMa download hang and Private Folder/Places persistence.

</details>

---

## Essentials Photo Gallery v0.13.0

**Essentials Photo Gallery 0.13.0** upgrades the core imaging and UI runtime (**OpenCV 5.0**, **Qt 6.12**, **NumPy 2.5**, **Pillow 13**), adds **Folder Manager & Private Folders**, opt-in **Offline Text-in-Photo Search (OCR)**, and improved **AI Inpainting** across **Crop AI Expand** and **Object Eraser**.

### Core Stack Upgrade, Faster RAWs & Cleaner Highlights

- **Faster RAW Browsing & Thumbnails:** Camera RAW files extract embedded JPEG previews for thumbnails and opening, deferring full 16-bit demosaicing until editing sliders are used.
- **Natural Highlight Roll-Off:** Pushing **Exposure**, **Highlights**, or **Auto-Adjust** desaturates extreme highlights smoothly toward white instead of clipping harshly.

### Inpainting: Crop AI Expand & Object Eraser

- **Cleaner Crop AI Expand & Straighten:** Expanding canvases or straightening horizons blends into edges and corners without dark seam artifacts.
- **Contextual AI Object Eraser:** Painting over unwanted objects offers a one-time prompt to download optional **LaMa Neural Inpainting** (~208 MB) while keeping basic inpainting built in.

![Object Eraser removing a boat with AI inpainting](docs/images/release-0.13.0/inpainting-object-eraser.jpg)

### Offline Text-in-Photo Search (OCR)

- **Opt-In Per Folder:** Turn on text recognition per folder in **Folder Manager** (or run **Scan Folder for Text Now**), with one-click **RapidOCR (~15 MB)** download or **Tesseract** / **Windows Native OCR** support in **Options → Add-ons**.
- **Search & Copy:** Extracted text is indexed locally for search and Smart Albums, and is selectable/copyable in the **Information** pane.

![Text-in-Photo OCR reading text from a station sign](docs/images/release-0.13.0/ocr-text-in-photo.jpg)

### Folder Manager & Private Folders

- **Folder Manager:** Add or remove catalog folders, filter the tree, switch between **Scan Always**, **Scan Once**, and **Exclude from catalog**, toggle Face Recognition and OCR per folder, and cascade settings to subfolders.
- **Private Folders & Flexible Unlock:** Hide sensitive folders' photos, people, tags, and places until unlocked from the **File** menu using a **PIN / Passcode**, **Windows Login / Windows Hello**, or 1-click unlock, with optional idle auto-lock.

![Folder Manager with scan policies and Private Folders](docs/images/release-0.13.0/folder-manager.jpg)

### Other Notable Improvements

- **USB Smartphone & Camera Import:** Native Windows **MTP/PTP** import with thumbnail previews, duplicate detection, and streamed transfers.
- **Auto Collage Polish:** Manual photo reordering across all styles, **Hand** tool crop framing, draggable **Polaroids**, and count-aware Grid layouts.
- **Add-ons & In-App Update Check:** Renamed **Options → Add-ons** and added **Check for Updates...** in **About**.

<details>
<summary>Full Technical Changelog</summary>

- **Folder Manager, Private Mode & Recovery (`src/ui/folder_manager_dialog.py`, `src/workers/folder_watcher.py`, `src/db/repository.py`):** Added `FolderManagerDialog` (`monitor_mode`, `scan_faces`, `scan_ocr`, `is_private`), PBKDF2 PIN / Windows Hello unlock, idle auto-lock, missing-folder *Locate* / *Remove* prompt, and `release_watched_subtree()` for Windows inline folder renames.
- **Offline OCR & Add-ons (`src/core/ocr_engine.py`, `src/workers/ocr_worker.py`, `src/ui/dialogs.py`, `src/version.py`):** Added multi-backend OCR (`rapidocr`, `pytesseract`, `windows_media_ocr`), FTS5 `media_ocr_fts` indexing, Smart Album `OCR Text` rule, contextual LaMa/RapidOCR prompts, and GitHub Releases update checking.
- **RAW Fast-Path, Highlight Roll-Off & Polish (`src/imaging/image_loader.py`, `src/imaging/opencv_engine.py`, `src/ui/crop_tool.py`, `src/imaging/create_tools.py`):** Added `decode_raw_embedded_preview()` + async full demosaic, CIE Lab highlight roll-off, fixed AI straighten/expand seams, added count-aware collage grids and draggable Polaroids, and added Revert to original to undo/redo.
- **Core Stack & Installer (`photogallery.spec`, `installer.iss`):** Upgraded to **OpenCV 5.0**, **NumPy 2.5**, **PySide6 / Qt 6.12**, and **Pillow 13**; switched alignment to `cv2.USAC_MAGSAC`; and hardened `installer.iss` with `AppMutex` and `CloseApplications=yes`.

</details>

---

## Essentials Photo Gallery v0.12.0

**Essentials Photo Gallery 0.12.0** adds **Albums & Smart Albums** for organizing collections without duplicating files, a **Compare & Light Table Mode** for picking keepers side by side, smoother live editing, a smarter **Photo Fuse**, a contextual World Map ribbon, and native Windows snapping.

### Albums & Smart Albums

![Albums view with My Albums and Smart Albums](docs/images/release-0.12.0/albums-view.jpg)

- **My Albums:** Group photos into non-destructive collections from the right-click menu (`Add to Album` or `New Album from Selection...`) with custom **Album Covers** and stacked card browsing.
- **Smart Albums:** Build live rule-based collections using 17+ metadata dimensions with a **Live Preview** count and built-in presets (*On This Day*, *4+ Star & Flagged Favorites*, *All Videos*).

![Smart Album rule builder](docs/images/release-0.12.0/smart-album-builder.jpg)

### Multi-Photo Compare & Light Table Mode

![Compare Mode side-by-side light table](docs/images/release-0.12.0/compare-mode.jpg)

- **Flexible Layouts & Wipe Slider:** Compare 2-up side-by-side, 2-up top/bottom, 3-up columns, 2×2 quad grid, or an interactive **Wipe Slider**.
- **Pin Champion & Cycle Challengers:** Pin a favorite and step through candidates via arrow keys or the bottom filmstrip with optional **Auto-Advance**.
- **Inspect Every Detail:** Synchronized pan/zoom, **Zoom to Face (`F`)**, **Focus Peaking**, **Clipping Warnings**, amber EXIF differences, and `★ Sharpest` badges.
- **RAW & High-Bit-Depth Support:** Compare JPEGs, camera RAWs, and raw-sensor TIFFs side by side with inline rating, rotation, and dismissal.

### Smoother Editing & Photo Fuse Upgrade

- **Fluid Live Adjustments:** Heavy adjustment passes run in the background with stage caching and a drag proxy so sliders stay responsive.
- **Photo Fuse:** Aligns burst shots, detects faces, and swaps expressions per person with clean blending.

![Photo Fuse expression picker](docs/images/release-0.12.0/photo-fuse.jpg)

### Other Notable Improvements

- **Contextual World Map Ribbon & People View:** Dedicated map styles, location search, year/person/rating filters, and People View switcher/suggestion fixes.
- **Native Windows Framing & Aero Snap:** Restored Win32/DWM window snapping, drop shadows, and Windows 11 rounded corners.

<details>
<summary>Full Technical Changelog</summary>

- **Editor & Colour Pop Performance (`src/ui/media_viewer.py`, `src/imaging/opencv_engine.py`, `src/imaging/creative_effects.py`):** Added background master render worker, bounded `_STAGE_CACHE`, two-tier adaptive proxy (`960px`/`1280px`), and `compute_multi_color_similarity_mask()`.
- **Photo Fuse & Panorama (`src/imaging/create_tools.py`):** Added InsightFace `det_10g` + Haar fallback, ECC/homography burst alignment with caching, `cv2.seamlessClone` blending, and disabled OpenCL during stitching to prevent driver crashes.
- **Compare Mode, Albums & Framing (`src/ui/compare_view.py`, `src/ui/albums_view.py`, `src/ui/smart_album_dialog.py`, `src/ui/batch_people_view.py`):** Added multi-photo light table, `AlbumsView`, 17-dimension `SmartAlbumDialog`, contextual Map ribbon, Win32/DWM Aero Snap, and `None` `outlier_reason` guards.

</details>

---

## Essentials Photo Gallery v0.11.0

**Essentials Photo Gallery 0.11.0** upgrades **Depth & Light** with one-click subject cutouts, adds group navigation tools, expands modern image format support, and introduces static fullscreen viewing (`F12`) alongside Fluent styling and Map View refinements.

### Highlights

- **Depth & Light & Subject Cutout Tools:** Added 1-click **Copy Subject** and **Remove Background** (to transparent PNG) with **Boundary shift**, **Boundary feather**, and live mask preview, plus atmospheric 3D haze/mist alongside Portrait Bokeh and 3D Depth Relighting.

![Depth and Light subject cutout and bokeh controls](docs/images/release-0.11.0/depth-light-cutout.jpg)

- **New Group Tools & Scroll Indicator:** Displays a floating group & date indicator badge while scrolling, and adds **Collapse Group**, **Collapse all groups**, and **Select All Group Items** to group header context menus.

![Floating group scroll indicator badge](docs/images/release-0.11.0/group-scroll-indicator.png)

- **Extended Image Format Support:** Native viewing and thumbnail generation for `AVIF`, `WebP`, `HEIC`/`HEIF`, and additional camera RAW formats.
- **Static Slideshow (`F12`):** Distraction-free static fullscreen viewer alongside the animated pan-and-zoom slideshow.

### Other Notable Improvements

- **Fluent Style & Map View Refinements:** Polished Fluent icons, Ribbon controls, and theme switching, with smoother Map View zooming, reliable offline tile caching, and cluster pin navigation.
- **Filtering, Faces & Lighter Packaging:** Added Landscape/Portrait orientation filtering, full-library Face Rescan, Spot Fix / AI Object Eraser improvements, and removed `scipy` and `scikit-image` dependencies for a smaller installer and faster startup.

<details>
<summary>Full Technical Changelog</summary>

- **Depth & Light & Inpainting:** Added 1-click Subject Cutout (`Copy Subject`, `Remove Background` PNG), mask boundary shift/feather, atmospheric 3D haze engine, and LaMa AI Object Eraser alongside smart healing and red-eye correction.
- **Formats, Map & Faces:** Added native `AVIF`/`WebP`/`HEIC`/`HEIF` and extended RAW decoding, offline map tile caching with cluster pin navigation, full-library Face Rescan, and improved face thumbnail caching.
- **UI, Groups & Packaging:** Added Orientation filter, persistent selection across refreshes, `F12` static slideshow, floating group scroll indicator, group context menu actions, updated Fluent icons, removed `scipy`/`scikit-image`, and fixed PyInstaller ONNX model bundling.

</details>

---

## Essentials Photo Gallery v0.10.0

**Essentials Photo Gallery 0.10.0** overhauls the **World Map** view, introduces the offline **Places** browser in the navigation pane, and adds a **Fluent** theme option for Windows 11 with a title-bar Quick Access Toolbar.

### Highlights

- **World Map Overhaul:** Rebuilt with multiple map styles (`Clean (Light)`, `Street (OSM)`, `Satellite`, `Carto Dark`, and `Stamen Terrain`), clustered photo pins with thumbnail preview bubbles, and responsive zoom.

![World Map view with clustered photo pins](docs/images/release-0.10.0/world-map-clusters.jpg)

- **Places & Offline Reverse Geotagging:** Added an offline world gazetteer covering 25,000+ cities and regions and a **Places** tree (`Country / State / City`) in the Left Navigation pane.

![Places hierarchy in the Navigation pane](docs/images/release-0.10.0/places-nav-filter.jpg)

- **New Fluent UI Option & Title Bar QAT:** Added a Windows 11 **Fluent** light theme and icon style alongside Classic Aero and Dark modes, plus a Quick Access Toolbar (`Back`, `Forward`, `Undo`, `Redo`) in the title bar.

![Fluent UI ribbon icons and title bar Quick Access Toolbar](docs/images/release-0.10.0/fluent-ribbon-icons.png)

### Other Notable Improvements

- **Batch People Tagging & Face Health:** Added `Review Outliers`, `Missing Face Boxes` auditing, and XMP face region recovery directly from disk, alongside a dedicated Batch People Tagging ribbon.
- **RAW, Video & Navigation Polish:** Expanded camera RAW decoding (`DNG`, `CR2`, `CR3`, `NEF`, `ARW`, `RW2`, `ORF`, `PEF`), video thumbnailing/metadata (`MP4`, `MOV`, `WMV`, `AVI`, `MKV`, `M4V`), and back/forward history navigation across views.

<details>
<summary>Full Technical Changelog</summary>

- **Places & World Map Overhaul:** Offline 25,000+ city gazetteer, `Country / State / City` Places tree, multi-style map switcher, clustered thumbnail pins, and responsive zoom.
- **Batch People, Fluent Theme & QAT:** `Review Outliers` centroid checks, `Missing Face Boxes` audit, XMP face region recovery, Fluent light theme, and title-bar QAT (`Back`, `Forward`, `Undo`, `Redo`).
- **Media Pipeline & Navigation:** Expanded RAW/video decoding, EXIF orientation normalization, color profile preservation, back/forward history across views, dock auto-hide fixes, and Gallery arrow-key navigation fixes.

</details>

---

## Essentials Photo Gallery v0.9.0 (Beta)

The first public beta of **Essentials Photo Gallery** — a 64-bit photo manager featuring a classic Ribbon interface, large-library performance, updated local facial recognition, and Dark Mode.

> **Important (Development Beta):** This project is in active development. File write-back is turned off by default, and we recommend leaving it turned off when using existing photo libraries so tag and metadata updates stay in the local database rather than modifying original files. Always keep backups of important photos.

### Highlights

- **Classic Ribbon, Thumbnail Grid & Single Image View:** Familiar Ribbon (`Home`, `Edit`, `Find`, `Create`, `View`), Left Navigation pane, Right Info/Tagging pane, thumbnail grid browsing, and dedicated single-image viewer.

![Classic WLPG thumbnail grid view](docs/images/release-0.9.0/thumbnail-grid-view.jpg)

![Single image view in Light mode](docs/images/release-0.9.0/single-view-light.jpg)

- **Hierarchical Tagging:** Nested descriptive tags, star ratings, flags, captions, and fast multi-tag filtering.
- **64-Bit Large-Library Architecture:** Eliminates 32-bit out-of-memory crashes and stays responsive across 500,000+ photo libraries.
- **Updated Facial Recognition & People View:** Local SCRFD + ArcFace (ONNX) face detection, a dedicated **People** view (`Named People` & `People to Name`), face crops view, and batch confirmation.

![People view with Named People and People to Name](docs/images/release-0.9.0/people-view.jpg)

- **Dark Mode:** Full Light and Dark theme support across the Ribbon, navigation panes, grid, and single-image viewer.

![Single image view in Dark mode](docs/images/release-0.9.0/single-view-dark.jpg)

### Other Notable Improvements

- **Early Preview Tools:** Includes initial work-in-progress versions of Portrait blur & relighting, interactive Markup, Duplicate & burst photo finder, creation tools, and Map view.
