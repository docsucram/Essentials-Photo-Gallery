# Essentials Photo Gallery - Releases

Release history matching the published GitHub Releases (`EssentialsPhotoGallery_Setup_x64.exe`).

---

## Essentials Photo Gallery v0.50.0

**v0.50.0** removes everyday laptop UI freezes across previewing, stepping, imports, and background tasks, upgrades **Best Shots** to a photography-aware two-stage scorer, and unifies **Add-ons** and the **Setup Wizard**.

### What's New

- **Best Shots v2 (`Find` → `Best shots` & `Create → Year in Review`):** Highlight ranking now evaluates high-ISO grain, shallow-depth-of-field portraits, slow-shutter risk, exposure balance, face sharpness, rapid burst winners, and optional local aesthetic scoring, with **Strict**, **Balanced**, and **Broad** presets, progressive two-stage results with an animated status pill and cancel button, and balanced `4★` additive weighting.
- **More compact `Find` ribbon & distinct `Best shots` icon (`Find`):** Moved **Best shots**, **Find similar**, and **Favourites** into a tidy three-row column inside **File details**, capped the **People** face strip at 8 visible faces for laptop screens, and gave **Best shots** a framed landscape photo icon with a gold sparkle badge.

### Improvements & Fixes

- **Faster Quick Preview & hidden-pane deferral (`Gallery` → `Space` & Right Pane):** Stepping with Left/Right arrows displays the cached thumbnail immediately while decoding full-size images in the background with neighbor prefetching, defers hidden Right Pane updates until preview closes, and caps background face-crop decoding to two workers.
- **Smoother Viewer & Batch People (`Single Media Viewer` & `People → Batch people tag`):** Skips redundant ribbon layout recalculations when stepping between photos in viewer mode, and streams Batch People suggestion groups incrementally so large libraries stay responsive.
- **Quieter USB events & non-blocking Wi-Fi QR (`Portable Drives` & `Import`):** Unrelated USB drives or phones with no cataloged folders no longer trigger a full catalog re-query, and **Receive from Phone (Wi-Fi QR)…** loads duplicate indexes off the UI thread so the QR panel appears right away.
- **Faster startup & non-blocking Options, dedup & updater (`Ribbon`, `Right Pane` & `Options`):** Builds Fine Tune, Depth & Light, and Exposure/Color popups only when first opened, draws ribbon dropdown arrows as vectors, runs face-model checks purely on disk, moves Add-ons probes, startup duplicate person-tag cleanup, and installer launches off the UI thread, and refines the top-right **Update available** notice with clearer wording and calmer themed styling.
- **Staggered AI catch-up & expanded Background Tasks menu (`People`, `Visual Search (AI)` & `Status Bar`):** Prevents automatic face detection and semantic indexing from competing, catches up un-browsed local photos safely (skipping cloud-only placeholders and excluded folders), lists **Visual Search (AI)**, **Visual Signatures**, and active downloads in the status-bar monitor, and hides the pending count on **Write to files** in Catalog-only mode.
- **Unified Add-ons & polished Setup Wizard (`Options → Add-ons` & `Setup Wizard`):** Standardizes add-on names, order, and enable/disable toggles (including **Visual Search & Subjects** and **ExifTool**) across **Options → Add-ons** and Step 3 of the Setup Wizard with live status pills, adds Step 1 mini theme swatches, fixes the `2. Library & Files` step label, and reverts theme previews on **Cancel**/**Skip**.
- **Persistent Import templates (`Import Workspace` & `Options`):** Folder and filename template settings now save and restore reliably across sessions.
- **Quick Access Toolbar pinning (`Ribbon`):** Right-clicking ribbon commands and split buttons now enables **Add to / Remove from Quick Access Toolbar** and updates pinned icons when switching icon packs.
- **Working Dark map style (`World Map` & `Adjust Location`):** Switched the Dark map layer to Esri Dark Gray Canvas tiles with place labels so it loads without an API key watermark.

<details>
<summary>Full Technical Changelog</summary>

- **Async Quick Preview & Face-Crop Pool Cap (`src/ui/quick_preview_async_helper.py`, `src/ui/quick_preview_dialog.py`, `src/ui/main_window_stacks.py`, `src/ui/main_window.py`, `src/ui/face_crop_async_helper.py`):**
  - Added dedicated bounded `QThreadPool` (`maxThreadCount=2`) helper `quick_preview_async_helper.py` with `QuickPreviewDecodeRunnable` (`setAutoDelete(False)`, `Qt.ConnectionType.QueuedConnection`, `is_cloud_only_stat()` guard, generation cancellation).
  - Updated `QuickPreviewDialog.show_media()` to render cached LRU (`capacity=5`, cleared on `hideEvent`) or `fallback_pixmap` immediately, decode full-resolution images/videos off-thread, prefetch previous/next neighbors, and emit `closed`.
  - Deferred `on_grid_selection_changed()` hidden dock updates while `_quick_preview_navigating` is active, running a single sync on `closed`.
  - Replaced `QThreadPool.globalInstance()` in `face_crop_async_helper.py` with a dedicated `maxThreadCount=2` pool and per-owner generation cancellation.
- **Ribbon Short-Circuit & QAT Context Menu (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_qat_helpers.py`):**
  - Tracked `_active_mode` in `RibbonToolbar.set_active_mode()` and returned early when already in `"viewer"` mode with `_edit_tab_mode == "viewer"`.
  - Moved QAT hit-testing, split-button normalization, built-in key mapping (`slideshow`, `map`, `thumbnails`), and custom-source indexing into `ribbon_qat_helpers.py`; resolved bubbled `QEvent.ContextMenu` targets via `QApplication.widgetAt` / `childAt`, applied `_apply_menu_polish`, excluded non-command chrome, `_RibbonDropdownBottomButton`, `_FaceCarouselWidget`, and `_RibbonEffectsGallery` buttons, dispatched split-button QAT clicks via `btn_top.click()`, and refreshed pinned custom QAT icons in `refresh_icons()`.
- **Portable Drive Event Filtering (`src/ui/portable_drive_controller.py`):**
  - Removed the unconditional `rebuild_and_run_query()` call in `_on_win32_volume_event("arrived")` and moved it into `apply_volumes_reconnected()`, which only runs when cataloged folders changed state or relinked.
- **Async LAN Import Dedup Loading (`src/ui/import_workspace/import_view.py`):**
  - Moved `catalog_repo.load_import_dedup_index()` in `start_lan_transfer()` onto a generation-guarded `QRunnable` with `setAutoDelete(False)`, queued callback, and `close_thread_connections()`.
- **Disk-Only Face Model Check & Async Installer Launch (`src/ui/main_window_people.py`, `src/ui/dialogs.py`):**
  - Replaced `FaceEngine.probe_status()` in `_are_face_models_installed()` with a pure-disk `importlib.util.find_spec("insightface")` + `*.onnx` glob check (no `onnxruntime`, `insightface`, or `cv2` import).
  - Offloaded `os.startfile()` / `QProcess.startDetached()` in `UpdateAvailableDialog._on_dl_done` onto a background `QThread` so Windows Defender/SmartScreen/UAC delays no longer block the GUI thread.
  - Refined `btn_ribbon_update_badge` in `ribbon_toolbar.py`, `ribbon_qss.py`, and `wlpg_icons.py` to display `Update available (vX.Y.Z)` with a cached `2×` DPR vector `make_update_badge_icon()` (`12×12`, tinted to `tok.success`) and calm emerald-tinted `QPushButton#RibbonUpdateBadge` notice QSS (`border-radius: 5px`, `#A7F3D0` dark / `#065F46` light text, `>= 5.5:1` composited contrast across all four themes).
- **Lazy Right Pane & Ribbon Startup Cuts (`src/ui/right_tag_dock.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_toolbar.py`):**
  - Deferred `page_fine_tune` and `page_depth_light` construction in `TagAndCaptionDock` via `_ensure_lazy_page(kind)` on first `set_mode()`, stashing pre-open `_pending_ft_recipe` / `_pending_dl_recipe` / `_pending_split_compare` / `_user_presets` for replay on build (stays unbuilt through `apply_theme_mode()` / `set_dark_mode()`).
  - Deferred `_ExposureMenuWidget` and `_ColorMenuWidget` tile grid construction to `aboutToShow` / `showEvent` via `ensure_built()`, stashing `_pending_theme` and `_pending_base_img`.
  - Cached `_RibbonGroupBox.sizeHint()` (`_cached_size_hint`, invalidated in `setTitle()`, `adjust_to_content()`, and `showEvent()`) and wrapped initial `tab_widget.addTab()` calls in `setUpdatesEnabled(False)` / `True`.
  - Replaced the repeated `getattr()` chain in `RibbonToolbar._get_qat_key_for_widget()` with an `id(widget) → key` lookup dict (`_qat_widget_key_map`).
  - Added `draw_dropdown_triangle()` and `_RibbonDropdownBottomButton` in `src/ui/ribbon_widgets.py` (used by `_RibbonLargeToolButton` and split-button bottoms in `src/ui/ribbon_toolbar.py`) to strip literal `U+25BE` (`▾`) from font metrics/draw calls while preserving `.text()`.
- **Incremental `BatchPeopleView` Rendering (`src/ui/batch_people_view.py`):**
  - Updated `_apply_suggestions_payload()` to reconcile existing sections in-place, mount the first `3` new sections synchronously, and stream remaining sections in mini-batches of `2` via a generation-guarded single-shot `QTimer` cancelled on refresh, `set_view_mode()`, `hideEvent()`, and `closeEvent()`.
- **Import Workspace Template Persistence (`src/core/import_engine.py`, `src/ui/dialogs.py`, `src/ui/import_workspace/import_panels.py`):**
  - Persisted and restored Import Workspace folder/filename template settings consistently across sessions.
- **Idle Local Catch-Up for Visual Signatures & Visual Search (AI) (`src/workers/scanner_thumb_worker.py`, `src/workers/signature_backfill_worker.py`, `src/workers/semantic_worker.py`, `src/ui/main_window_workers_controller.py`, `src/ui/main_window_people.py`):**
  - Added shared `decode_local_still_thumbnail_and_cache()` helper guarded by `is_cloud_only_stat()` and `S_ISREG` reusing the `384 px` still-image decode path and persisting WebP thumbnails and visual signatures.
  - Updated `SignatureBackfillWorker` (`LowestPriority`, two-phase: cached thumbnails first, then local un-thumbnailed still photos) and `SemanticIndexWorker` (`LowPriority`, cached thumbnails first, then local fallback) to honor `volume_offline = 0`, `scan_semantic = 1`, and `monitor_mode != 'excluded'` with accurate `(done, total)` progress and cooperative pause/shutdown cancellation.
  - Deferred automatic `_start_semantic_worker(force=False)` when `_face_worker` is active (and automatic `start_face_detection()` when `_active_semantic_worker` is active), triggering the deferred worker upon completion, and fixed `_build_worker_details_menu()` to check `_deferred_semantic_start`.
- **Non-Blocking Options Add-ons & Startup Dedup (`src/core/exiftool_service.py`, `src/ui/dialogs.py`, `src/ui/main_window_workers_controller.py`, `src/ui/main_window.py`):**
  - Cleared `ExifToolService._version_cache` inside `invalidate_exiftool_path_cache()`, switched `AppSettingsDialog._start_ai_downloads_probe_async()` and `_refresh_ai_downloads_tab()` to an async `QRunnable` (`setAutoDelete(False)`, `Qt.ConnectionType.QueuedConnection`, `RuntimeError`-safe) removing the synchronous `PYTEST_CURRENT_TEST` branch.
  - Offloaded `catalog_repo.deduplicate_media_people()` from `_safe_deduplicate_media_people_async()` onto `run_deduplicate_media_people_async()` (`QRunnable`, `setAutoDelete(False)`, `close_thread_connections()` in `finally:`).
- **Best Shots v2 Two-Stage Scorer (`db/schema.sql`, `src/db/connection.py`, `src/db/thumbnail_repository.py`, `src/core/highlights_scorer.py`, `src/ui/best_shots_helper.py`, `src/core/year_in_review.py`):**
  - Added nullable `face_sharpness REAL` column and idempotent migration to `media_signatures` in `thumbnails.db`, plus chunked `get_face_sharpness_batch()` / `put_face_sharpness_batch()` helpers preserving existing hash/sharpness/color/doc columns.
  - Upgraded `highlights_scorer.py` (Qt-free, `cv2`-free) to a two-stage funnel: Stage 1 metadata scoring with dominant user signals, high-ISO noise attenuation, bokeh portrait protection, conditional slow-shutter motion risk, cached `face_sharpness`, and optional zero-download CLIP-IQA aesthetic boost cached in `semantic_meta`; Stage 2 bounded shortlist + burst sibling check with thumbnail exposure/dynamic-range balance, cloud-safe Pillow/NumPy eye-band face focus (reusing `extract_tiff_embedded_jpeg()` for RAWs), and head-to-head burst winner picking.
  - Wired `thumb_repo`, optional `semantic_repo`, cooperative cancellation, and thread-connection cleanup into `_BestShotsWorker`, and connected v2 Stage 1 signals (`allow_text_encode=False`), cached `face_sharpness`, and Stage 2 shortlist refinement into `build_year_in_review()`.
  - Calibrated Best Shots v2 scoring (exclude `1★–2★` non-fav/non-pick, reserve `user_tier > 0` for `Favourite` and `5★`, make `4★` (`+22.0`), `3★` (`+12.0`), and `Pick` (`+14.0`) additive bonuses, `p95` sharpness cap at `20.0`, guarded bokeh floor requiring `sh > 0` and non-ultrashort focal length, backlit close-up face penalty, `aesthetic_*_v3_*` utility negative prompts, and `8.0` day / `3.5` multi-month diversity decay), stratified Stage 2 shortlist across populated months with a hard `max_uncached_disk_decodes=60` budget and `bisect`/stack-indexed burst-sibling lookup, raised quality-preset ceilings (`Strict <= 40`, `Balanced <= 120`, `Broad <= 400`, pool cap `400`, `Broad` floor `max(19.0, top * 0.50)`), single-pass SQLite reads for scopes `> 5,000` items (`999` chunk size below that) with doc/screenshot filtering handled once by the single-pass 3-layer filter, hoisted `safe_fromtimestamp` and tightened `score_media_rows()` lookup path, and progressive two-stage delivery (`on_stage1_ready` / `on_progress` emitting `stage1_ready` before Stage 2 refinement, skipping grid re-apply if the final order is unchanged).
  - Updated `BestShotsScopeControls` to **Strict | Balanced | Broad** with an animated `ThemeTokens`-styled `Scoring…` / `Refining…` pill, compact `Cancel` (`×`) button, `Save as Album…` enabled once Stage 1 displays, and persistent (`timeout=0`) status-bar progress until completion or cancel.
  - Compacted `Find → File details` by placing `btn_find_best_shots` (`toggle_best_shots`, synced via `ribbon.set_best_shots_checked()`), `btn_find_similar`, and `btn_find_favourites` in a 3-row compact column, capped `find_face_carousel` at `8` visible faces in `_apply_responsive_layout()` with gradual overflow collapse, and redesigned the `best_shots` icon in `wlpg_icons.py` and `icon_provider.py` as a framed landscape photo card with a gold 4-point sparkle badge across all 3 icon packs (moving `_build_exif_filter_menu()`, `_build_colour_filter_menu()`, and `_build_orientation_menu()` into `src/ui/ribbon_menus_helper.py` for LOC headroom).
- **Expanded Background Tasks Menu (`src/ui/main_window_workers_controller.py`):**
  - Added **Visual Search (AI)** (running, waiting behind Face Detection, paused, idle/not installed), **Visual Signatures**, and dynamic active ExifTool / add-on download rows to `_build_worker_details_menu()` with concise tooltips and pure-disk model detection (zero heavy imports).
  - Cleaned **Write to files: Off (Catalog-only mode)** wording to omit `- N pending` from the visible label while keeping the count in the action's tooltip.
- **Unified Add-ons & Setup Wizard (`src/core/semantic_engine.py`, `src/core/exiftool_service.py`, `src/ui/dialogs.py`, `src/ui/options_dialog.py`, `src/ui/main_window.py`, `src/ui/main_window_settings_controller.py`, `src/ui/main_window_workers_controller.py`):**
  - Added lazy-`QSettings` (Qt-free at import time, default `True`) `is_semantic_enabled()` / `set_semantic_enabled()` and `is_exiftool_enabled()` / `set_exiftool_enabled()` helpers; `get_semantic_addon_status()` and `resolve_exiftool_path()` continue reporting true on-disk presence while `SemanticEngine.is_available()` / `ExifToolService.is_available()` return `False` when disabled (`set_exiftool_enabled(False)` shuts down the persistent process; `_start_semantic_worker()` respects the toggle; added `stop_semantic_worker()`; Background Tasks menu shows `Disabled` when installed and turned off).
  - Standardized canonical names and order across `Options → Add-ons` (`Face Recognition`, `Visual Search & Subjects`, `AI Inpainting (LaMa)`, `Depth & Portrait Light`, `Text Recognition (OCR)`, `ExifTool`), added `chk_opt_face_enabled` (two-way synced with `chk_find_people`), `chk_opt_semantic_enabled`, and `chk_opt_exiftool_enabled` alongside LaMa/Depth checkboxes, and displayed clear muted `(Disabled)` statuses when installed and unchecked (switched Depth probe/toggle imports to Qt/`cv2`-free `relight_presets`).
  - Escaped `"2. Library && Files"` on the Step 2 pill, disabled `autoDefault`/`default` on step pills, added `2×` DPR `make_theme_preview_icon()` swatches on Step 1 cards, added `is_rerun: bool = False` (`"Cancel"` label when re-running from Options), and reverted `theme_preview_changed` to `_initial_theme` in `FirstRunSetupWizard.reject()`.
  - Rebuilt Step 3 (`build_wizard_addons_page()` / `update_wizard_addons_theme()`) into 5 symmetric `ThemeTokens`-styled cards (one bold title checkbox + description on the left; live `Installed` / `~X MB` / `Will download (~X MB)` pill on the right), aliased `chk_download_face_models` to `chk_find_people`, used pure-disk checks (`find_depth_model_file()`, `find_spec("insightface")`), added `semantic_enabled()`, `lama_enabled()`, `depth_enabled()`, `exiftool_enabled()`, and `download_depth_model_requested()`, and persisted all 5 enabled states and background downloads on Finish.
- **Dark Map Basemap (`src/ui/map_view.py`, `src/ui/ribbon_context_tabs.py`):**
  - Replaced CARTO DarkMatter (`basemaps.cartocdn.com`) in both World Map and Adjust Location Leaflet templates with keyless Esri `Canvas/World_Dark_Gray_Base` + `Canvas/World_Dark_Gray_Reference` overlay (`maxNativeZoom: 16`, `#222327` background), added `overlayLayers` / `currentOverlayLayer` lifecycle handling in `switchBaseLayer`, and updated the Dark map ribbon tooltip.

</details>

---

## Essentials Photo Gallery v0.49.1

**v0.49.1** unifies all diagnostic log files into one per-user folder and tidies up the default **Smart Albums** list on fresh installs and upgrades.

### Improvements & Fixes

- **Unified Logs Folder (`About → Open Logs Folder`):** All log files (crash, freeze trace, startup timing, scan error, and video playback logs) now live together in one per-user logs folder so **Open Logs Folder** always opens the exact folder containing them.
- **Cleaner Default Smart Albums (`Smart Albums` & `Albums`):** **Library Maintenance** now starts hidden on fresh installs (still one click away via right-click → **Library Maintenance**), and untouched legacy **4+ Star & Flagged Favorites** and **All Videos** defaults are no longer seeded or kept on upgrade (customised albums with the same name are preserved).

<details>
<summary>Full Technical Changelog</summary>

- **Unified Log Directory (`src/utils/paths.py`, `src/utils/scan_logger.py`, `src/utils/freeze_watchdog.py`, `src/ui/video_playback_helper.py`, `src/ui/bug_report_helper.py`):**
  - Added Qt-free/cv2-free `get_logs_dir(create: bool = False) -> Path` resolving to `%LOCALAPPDATA%/EssentialsPhotoGallery/logs` (`~/.local/share/EssentialsPhotoGallery/logs` on Linux) identically in frozen and dev builds.
  - Routed `scan_logger._get_log_dir()`, `freeze_watchdog.get_freeze_log_path()`, `video_playback_helper.get_video_playback_log_path()`, and `bug_report_helper.get_logs_dir()` through `src.utils.paths.get_logs_dir(create=True)` while preserving existing `PYTEST_CURRENT_TEST` guards.
- **Default Smart Albums Cleanup (`src/ui/smart_album_visibility.py`, `src/ui/left_nav_dock.py`, `src/db/connection.py`):**
  - Changed the default value of all 6 `smart_show_maint_*` visibility flags from `True` to `False` across `smart_album_visibility.py` and `LeftNavigationDock`.
  - Removed `"4+ Star & Flagged Favorites"` and `"All Videos"` from the default `smart_albums` seed list (retaining `"On This Day"`).
  - Added one-time `schema_flags`-guarded migration `prune_legacy_default_smart_albums_v1` in `DualDatabaseEngine._migrate_catalog_schema()` deleting those rows only when their normalized `rules_json` (`sort_keys=True`) matches the exact original factory-seeded JSON.

</details>

---

## Essentials Photo Gallery v0.49.0

**v0.49.0** streamlines Google Picasa imports with a unified discovery banner, adds the built-in **Last Import** Smart Album, cleans up the **Media type** and **Filter** menus with split **Photos** subtypes, introduces a video-aware Gallery **Edit** ribbon, adds privacy-safe **Report a bug…** and **Open Logs Folder** actions, shows a **Searching…** indicator during active searches, and delivers major responsiveness, crash, and worker-reliability fixes.

### What's New

- **Unified Picasa Discovery Banner (`Library`):** Startup and newly watched folders now share one quiet top banner above the grid with **Import All**, **Review…**, and **Dismiss** (**Dismiss these folders** / **Don't ask again**) instead of popping blocking modal dialogs.
- **Filterable Folder Review (`Import from Google Picasa`):** Added a **Filter folders…** search box, live counts on **All** / **Pending** pills, exact selected folder counts on the primary button, and a fixed-width **Status** column that no longer clips.
- **Missing `contacts.xml` Recovery (`Import from Google Picasa`):** Folders imported without `contacts.xml` now skip nameless face boxes cleanly and are flagged as **Updated** later once you provide `contacts.xml`.
- **Last Import Smart Album (`Smart Albums` & `Import`):** Added a built-in **Last Import** Smart Album tracking your most recent import batch; it hides automatically when empty, works with **Create Photo Movie…** / **Create Web Gallery…**, and is where **Import Complete → View Imported Photos** now lands.

### Improvements & Fixes

- **Skips Empty Picasa Boilerplate Files (`Library`):** Folders whose `.picasa.ini` only contains Picasa housekeeping keys or ignored faces no longer trigger discovery banners or inflate folder counts.
- **Single `contacts.xml` Picker & Clearer Warnings (`Import from Google Picasa`):** Removed the duplicate `contacts.xml` browser control, kept the folder table readable when expanding **Customize what to import**, and showed exact skipped face-tag counts with a plain-English tooltip.
- **Consistent Entry Points & Options Wiring (`Ribbon` & `Import`):** Opening **Import from Google Picasa** without a path defaults to **My Library**, refreshes face avatars after imports, and routes **Edit Options** to the live **Save & Originals** settings tab.
- **Startup, Shutdown & Worker Reliability:** Fixed a startup crash on newer Python versions caused by command-line help text, avoided Windows codec crashes when previewing RAW files in the background, eliminated duplicate gallery queries when clicking **All photos**, **Favourites**, or flag Smart Albums in the sidebar, reduced background folder-watcher refreshes to expanded sidebar sections only, sped up **Last Import** checks, avoided loading Single Image View when rating, flagging, copying, or pressing `F2` in the grid, hardened background workers against shutdown crashes and premature cleanup, disconnected download progress signals on Options close, closed worker and integrity-check database connections cleanly, and waited on active download and backup workers during exit.
- **Large-Selection Database Reliability & Theme Polish:** Handled large selections past database limits so bulk deletes, people updates, and face/OCR scans stay reliable, handled pre-1970 photo dates safely on Windows, skipped OneDrive cloud-only placeholders before copy or preview reads, themed **Tag someone** across all four themes (plus dark titlebars on Properties, Shortcuts, Subjects, and Duplicate Finder), kept the Picasa banner visible when returning to the grid from Batch People, and restored **Export** dialog height when collapsing **Custom** naming.
- **Unified Media Type & Search Bar Filter Menus (`Find → Media type` & `Search Bar → Filter`):** Matched labels and order (`All`, `Photos`, `Videos`, `Docs & Screenshots`, and a separated tick checkbox for **Hide Docs & Screenshots**), added a split **Photos | ▸** submenu that reveals **RAW**, **Live & Motion photos**, and **Ultra HDR** only when present in your library (or currently active), added distinct icons for motion photos, Ultra HDR, documents, screenshots, and **Best shots**, and made active-filter check states clear across all four themes.
- **Faster Docs & Screenshots Filtering & Quieter Startup Sync (`Library`):** Replaced slow per-row checks with a single linear pass so **Docs & Screenshots** and **Hide Docs & Screenshots** run over 10× faster on large libraries, and skipped redundant startup grid refreshes when reconciliation finds no added or removed files.
- **Video-Aware Edit Ribbon in Gallery View (`Edit → Video`):** Selecting only videos in the grid swaps photo-only groups for the **Video** group (disabling rotate, export, and save frame), keeps **Trim video** enabled for a single video to open and enter Trim Mode directly, and restores photo controls for photos, mixed, or empty selections.
- **Report a Bug & Open Logs Folder (`File → Report a bug…` & `About`):** Added a **Report a bug…** action that opens a pre-filled, anonymous GitHub issue in your browser (app/OS/Qt/theme versions and installed add-ons only, with no local paths or usernames) plus an **Open Logs Folder** button in **About** to access `crash.log` and `freeze_traces.log`.
- **Searching Indicator During Active Searches (`Search Bar` & `Gallery`):** Shows a muted **Searching…** or **Searching visually…** message while background keyword or visual searches are still running on an empty grid instead of flashing **Sorry, no items matched your search** prematurely.

<details>
<summary>Full Technical Changelog</summary>

- **Last Import Smart Album (`db/schema.sql`, `src/db/connection.py`, `src/db/import_history_ops.py`, `src/core/import_engine.py`, `src/ui/import_workspace/import_ingest.py`, `src/ui/smart_album_visibility.py`, `src/ui/left_nav_dock.py`, `src/ui/albums_view.py`, `src/ui/main_window_albums.py`, `src/ui/search_scope_bar.py`, `src/ui/secondary_view_factory.py`):**
  - Added nullable `import_history.batch_id TEXT` with `idx_import_history_batch_id` and `idx_import_history_imported_at` idempotent migrations; `execute_import_plan()` stamps one `batch_id` per run and `ingest_imported_entries()` populates `dest_media_id` by `batch_id` + normalized `dest_path`.
  - Added Qt-free/cv2-free `get_latest_import_batch_summary()` and `get_latest_import_batch_media_ids()` (with legacy `batch_id IS NULL` contiguous `600 s` `source_key` fallback), `FilterQuerySpec.last_import_only` (via `json_each(?)`), `counts["last_import"]`, and `should_bypass_hide_docs()` bypass.
  - Wired `Last Import` into `smart_album_visibility` (`smart_show_last_import`), `LeftNavigationDock` (auto-hidden when empty, movie/web gallery actions), `AlbumsView`, `SearchScopeBar` removable chip, `ViewScrollMemory`, navigation history, and `_jump_to_imported_photos()`.
- **Picasa Schema, Repository & Pure-Python Engine (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/core/picasa_importer.py`):**
  - Added nullable `picasa_dismissed_mtime INTEGER` and `picasa_unresolved_faces INTEGER DEFAULT 0` columns on `folders` with idempotent `ALTER TABLE` migrations in `DualDatabaseEngine._migrate_catalog_schema()`.
  - Updated `get_folders_with_picasa_state()` and `mark_picasa_folders_imported_db(..., unresolved_faces_by_folder=...)` (clearing `picasa_dismissed_mtime = NULL`); added transactional `mark_picasa_folders_dismissed_db()`.
  - Added `plan_has_importable_metadata()` to exclude boilerplate `.picasa.ini` files and ignored `ffffffffffffffff` faces; enforced named-only face imports in `apply_picasa_import()` / `apply_picasa_import_batch()`; tracked per-folder `folder_unresolved_faces` so previously imported folders re-flag as `"updated"` strictly when `contacts.xml` reduces `unresolved_faces_count < prev_unresolved`; pre-merged cross-chunk album definitions and counted `stats["stars"]` using unique media IDs.
- **Unified Non-Blocking Discovery Banner (`src/ui/picasa_auto_prompt.py`, `src/ui/main_window_workers_controller.py`, `src/ui/main_window.py`):**
  - Retired automatic modal popping of `PicasaAutoPromptDialog` and routed both `PicasaLibraryBannerController` and `PicasaAutoPromptController` into one shared top banner with **Import All**, **Review…**, and **Dismiss** menu (**Dismiss these folders** / **Don't ask again**), hiding/re-showing across `central_stack` switches, re-styling via `apply_theme_mode()`, and routing **Import All** to **Review…** when `contacts.xml` is missing and unresolved faces dominate.
  - Added `maybe_prompt_folders()`, moved DB state reads off the GUI thread into `_scan()`, passed shutdown `cancel_check`, and replaced the `_flush_folder_watcher_delta()` `QTimer.singleShot` loop with a single coalesced call checking only folders containing a Picasa INI.
- **Picasa Import Dialog & Entry-Point Wiring (`src/ui/picasa_import_dialog.py`, `src/ui/picasa_folder_table_model.py`, `src/ui/main_window.py`):**
  - Added `set_filter_text()`, filter-aware `select_pending()`, **Filter folders…** `QLineEdit`, `setMinimumHeight(220)` on `table_view`, screen-clamped Customize expand/collapse restoring `_collapsed_height`, fixed `110 px` **Status** column, live pill/button counts, single synced `contacts.xml` picker, exact skipped face-tag copy, single-folder progress/cancel handling, and single-row error status restoration.
  - Unified `open_picasa_import_dialog()` and `open_picasa_folders_dialog(pending_only=...)` to default to `SCOPE_LIBRARY`, refresh on `dlg.any_imported`, and trigger `_start_async_avatar_backfill()` when faces were imported.
- **Stability & Wiring Fixes (`main.py`, `src/imaging/image_loader.py`, `src/imaging/wic_decoder.py`, `src/ui/viewer_prefetch_cache.py`, `src/db/import_history_ops.py`, `src/utils/scan_logger.py`, `src/ui/main_window.py`, `src/ui/main_window_workers_controller.py`, `src/ui/dialogs.py`, `src/ui/ribbon_action_dispatcher.py`):**
  - Escaped `%%LOCALAPPDATA%%` in the `--db-dir` `argparse` help string and extracted `_build_arg_parser()` so `main()` no longer raises `ValueError: badly formed help string` on Python 3.14+.
  - Hardened `decode_wic_to_srgb()` and `wic_decoder.py` with explicit `ole32` `argtypes`/`restype`, `RPC_E_CHANGED_MODE` handling, `CoCreateInstance` factory creation, and non-null vtable checks; skipped OEM WIC RAW codecs on background threads, defaulted `decode_raw_to_srgb(allow_wic_fallback=False)` to `rawpy`-only, and restricted `decode_still_image_frame()` RAW fallback to `RAW_EXT_SET` extensions to avoid native `0xc0000002` crashes.
  - Short-circuited `get_latest_import_batch_summary()` with `SELECT 1 FROM import_history LIMIT 1;` (covering index `idx_import_history_imported_at`) and switched `_resolve_visible_media_for_history_rows()` to chunked `media.id` PK lookups when `dest_media_id` is populated (falling back to full path mapping only when needed).
  - Guarded `log_scan_error()` against writing to the real `logs/scan_errors.log` when `PYTEST_CURRENT_TEST` is set unless an explicit `log_dir` is passed.
  - Removed redundant `favourite_filter_requested` / `flag_filter_requested` emits inside `LeftNavigationDock._on_tree_selection_changed()` for `all_media`, `favourites`, and `smart_flag` so sidebar clicks trigger at most one `rebuild_and_run_query()`.
  - Partitioned watcher-delta sidebar refreshes via `_partition_nav_sections_by_expansion()` in `_flush_folder_watcher_delta()` to refresh only `folders` and currently expanded sections while marking collapsed sections dirty, and updated legacy `dest_media_id IS NULL` resolution in `_resolve_visible_media_for_history_rows()` to use indexed `folders(path)` + `idx_media_folder_id` lookups instead of scanning `media`.
  - Replaced the `0.35 s` elapsed timestamp guard for `all_media` in `LeftNavigationDock._on_item_clicked()` with a consumed `_all_media_handled_on_press` flag so slow press-time queries never trigger a duplicate `clear_all_filters()` on mouse release.
  - Checked `getattr(self, "_media_viewer", None)` on `Qt.Key_F2` to prevent eager viewer instantiation.
  - Set `_focal35_backfill_cancel` / `_face_crop_cancel` and cancelled/waited on `_addon_dl_threads` and `_auto_backup_worker` against `_rem_ms()` during `shutdown()`.
  - Wrapped `_IntegrityRunnable.run()` in `try/except/finally` closing thread connections and always emitting completion; added `deleteLater` and `_is_shutting_down` guards to background download and worker callbacks, keeping `_addon_dl_status_text` active while other downloads remain.
  - Initialized `AppSettingsDialog.rescan_unscanned_requested = False`, tracked and disconnected download signals in `_stop_background_probes()` with `RuntimeError` guards, routed `open_options_edit` to `mw._open_settings_dialog(initial_tab="save")`, and removed the duplicate unreachable `toggle_immersive` branch.
- **Audit Hardening & AST Hygiene Guards (`src/ui/`, `src/workers/`, `src/db/`, `src/core/`, `tests/test_code_hygiene_guards.py`):**
  - Replaced eager lazy-view `getattr`/`hasattr` probes with backing-attribute checks (`_media_viewer`, `_batch_people_view`) in `batch_people_zoom_helpers.py`, `folder_clipboard_ops.py`, `main_window_commands.py`, `single_instance.py`, and `viewer_prefetch_cache.py`.
  - Added `self.engine.close_thread_connections()` inside `finally:` in `AlbumCoverBackfillWorker.run()` and `_ConsolidateOriginalsRunnable.run()`.
  - Chunked dynamic SQL `IN (...)` queries (`500`-item batches / `json_each`) in `repository.py`, `main_window_file_ops.py`, `main_window_people.py`, `duplicate_finder.py`, `picasa_importer.py`, `batch_people_view.py`, `face_worker.py`, and `ocr_worker.py`.
  - Replaced unguarded `datetime.fromtimestamp()` calls with `safe_fromtimestamp()` in `exiftool_service.py`, `trip_clustering.py`, and `date_repair.py`; added `is_cloud_only_file()` guards in `folder_clipboard_ops.py`, `properties_dialog.py`, and `photo_movie_workspace.py`.
  - Initialized `_active_tag_ids`, `_saved_recipe_available`, and `_is_dark` safely; applied `apply_windows_dark_titlebar` in `showEvent` on `CustomizeSubjectsDialog`, `DuplicateFinderDialog`, `PropertiesDialog`, `KeyboardShortcutsDialog`, and `TagSomeoneDialog`; converted `TagSomeoneDialog` to full `ThemeTokens` styling (`dialog_base_qss`, `button_qss`, `scrollbar_qss`) resolving theme from `parent` / `QSettings`.
  - Fixed `show_grid_view()` to reset `_batch_people_return_target = "grid"` when exiting `BatchPeopleView` directly so it lands on `grid_view` instead of `PeopleDirectoryView`, preserved `PicasaLibraryBannerController._pending_reveal` across consecutive non-grid stack transitions, and restored `ResizePhotoDialog` height (`_pre_custom_naming_height`) when collapsing `cmb_naming` from `Custom...` back to a built-in preset.
  - Added pure-AST regression suite `tests/test_code_hygiene_guards.py` guarding duplicate defs/elifs, eager lazy-view probes, worker SQLite `close_thread_connections()` teardown, and `QRunnable` `self.setAutoDelete(False)`.
  - Hardened background worker ownership and teardown across `src/workers/` and `src/ui/`: enforced `self.setAutoDelete(False)` inside all 22 `QRunnable.__init__()` methods, wrapped worker `.emit()` calls in `try/except RuntimeError`, connected `finished.connect(worker.deleteLater)` on all 9 `AddonDownloadThread` / `SemanticDownloadThread` launch sites, and replaced bare cross-thread `.connect(lambda ...)` handlers in `duplicate_finder_dialog.py`, `exiftool_enrichment_helper.py`, and `timeline_view.py` with bound `QObject` slots using `Qt.ConnectionType.QueuedConnection`.
- **Unified Media Type & Quick Filter Menus (`src/db/repository.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/search_scope_bar.py`, `src/ui/main_window_wiring.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/theme_tokens.py`):**
  - Added Qt-free `CatalogRepository.get_media_subtype_presence(include_private=False)` using three indexed `EXISTS` queries for `raw`, `motion`, and `hdr`, lazily cached on `MainWindow._media_subtype_presence_cache` on `aboutToShow` and invalidated on scans, watcher deltas, motion backfill, and private-folder toggles.
  - Added `motion_photo`, `hdr_badge`, `document`, and `best_shots` 2× HiDPI icons across Aero, Fluent, and Minimalist icon packs, plus `QMenu::indicator:unchecked`/`checked` styling in `menu_stylesheet()`.
  - Added `_SplitPhotosMenuAction`, `apply_filter_action_state()` (accent check badge + bold active label; icon-free true checkbox on **Hide Docs & Screenshots** separated by a divider), and shared `populate_media_type_section()` wired 1:1 into both **Find → Media type** and **Search Bar → Filter** with clean plain-`QAction` fallback when no photo subtypes exist.
- **Docs & Screenshots Single-Pass Fast Path & Startup Reconciliation (`src/core/screenshot_detector.py`, `src/db/repository.py`, `src/ui/portable_drive_controller.py`):**
  - Generalized Qt-free/cv2-free `compute_doc_screenshot_ids()` (with `compute_hidden_doc_screenshot_ids()` delegating to `mode="all"`) using a single linear pass that pre-loads `folders` and `media_people` once with compiled regexes and `frozenset` boost lookups; routed both `hide_docs_screenshots` / `hide_screenshots` and `media_type` in `("docs_screenshots", "documents", "screenshots")` in `CatalogRepository.query_media_records()` through it, eliminating correlated scalar subqueries and 67 KB chunked `IN (...)` lists (`3,421 ms` → `317 ms` on 50k rows + 5k boost IDs), and added a 5 s TTL cache to `get_semantic_doc_screenshot_split()`.
  - Deduplicated `screenshot_doc_sql_clause()` for `mode="all"` and added optional `scr_folder_ids` / `doc_folder_ids` parameters.
  - Tightened `_on_startup_reconciliation_completed()` to call `rebuild_and_run_query()` only when `added > 0 or deleted > 0`.
- **Video-Aware Gallery Edit Ribbon (`src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/grid_quick_edit_helper.py`):**
  - Added `_sync_edit_video_groups()` and `video_only_selection` / `single_video_selected` kwargs on `set_edit_grid_selection_enabled()` so video-only Grid View selections swap `grp_edit_adjust` / `grp_edit_effects` / `grp_edit_revert` for `grp_edit_video`, disable `btn_edit_rot_l` / `btn_edit_rot_r` / `btn_edit_resize` / `act_file_export` / `btn_edit_save_frame`, keep `btn_edit_trim_video` enabled strictly for a single video, and short-circuit layout churn when visibility is unchanged.
  - Computed video-only selection flags in `MainWindow._update_revert_button_state()` from loaded `CatalogListModel` records with zero disk/DB I/O or eager `_media_viewer` instantiation, skipped `refresh_grid_edit_swatch_thumbnails()` for video-only selections, and wired `"trim_video"` dispatch from Grid View to open the selected video and enter Trim Mode.
- **Bug Report URL Builder & Logs Folder (`src/version.py`, `src/ui/bug_report_helper.py`, `src/ui/dialogs.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`):**
  - Added `GITHUB_OWNER`, `GITHUB_REPO`, `GITHUB_REPO_URL`, `GITHUB_ISSUES_URL`, and Qt-free/cv2-free `build_bug_report_url()` generating bounded (`< 1,800` chars) anonymous GitHub issue URLs with version, build type, OS, Python/Qt versions, theme/icon pack, and optional add-on flags.
  - Added `bug_report_helper.py` with disk-only `get_installed_addons_flags()` (zero heavy imports), `get_logs_dir()`, `open_bug_report()`, and `open_logs_folder()`; wired `btn_report_bug` / `btn_open_logs` in `AboutDialog` via `ThemeTokens` and `"report_bug"` in `RibbonToolbar.file_menu` / `dispatch_ribbon_action()`.
- **Async Search Empty-State Feedback (`src/ui/grid_view.py`, `src/ui/query_interpretation_bar.py`, `src/ui/main_window.py`):**
  - Added `EmptyStateWidget.apply_theme_mode()` (`ThemeTokens`-backed across all 4 themes), `EmptyStateWidget.set_searching()`, and `ThumbnailGridView.set_searching_state()` (hides action buttons while searching, never blanks grids with `>= 1` items, and restores `_last_empty_state` once settled).
  - Added `HybridSearchController.is_search_in_progress()`, `searching_status_message()`, and deduplicated `search_progress_changed(bool, str)` signal guarded by Stage 1 / Stage 2 generation checks, wired into `MainWindow._apply_query_records()`.

</details>

---

## Essentials Photo Gallery v0.48.0

**v0.48.0** adds offline **Web Gallery** exports in Create Studio, cable-free local Wi-Fi phone transfers via QR code, automatic Windows 11 Phone Link discovery in the **Import Workspace**, and lossless **In / Out** video trimming in **Single Image View**.

### What's New

- **Web Gallery (`Create → Web Gallery`, `Image Basket`, & Albums):** Build offline, self-contained HTML photo galleries with a cover banner, three themes (*Clean Light*, *Warm Paper*, *Dark Studio*), three layouts (*Masonry*, *Mosaic*, *Grid*), a fullscreen lightbox with slideshow playback, and metadata-stripped **Web Folder**, **ZIP Archive**, or **Single HTML File** exports.
- **Lossless Video Trim & Cleaner Video Bar (`Single Image View` & `Edit → Video`):** When viewing a video, the **Edit** ribbon replaces photo-only groups with **Trim video** and **Save frame** while the playback bar uses borderless flat buttons with a divider before the filmstrip toggle; drag **In** / **Out** handles (or press `I` / `O`), preview the selection, and save a stream-copied copy without altering the original.
- **Receive from Phone over Wi-Fi (`Import → Devices & Drives → Receive from Phone (Wi-Fi QR)…`):** Scan a QR code with your phone camera to send photos and videos straight from your mobile browser into the duplicate-checked import queue over your local Wi-Fi, with no cloud account or phone app required.
- **Adapter Picker, Progress & Safe Cleanup (`Import`):** Switch between network adapters if your PC uses a VPN or virtual interface, copy the upload link, track received item count and size live, and stop receiving while keeping uploaded items ready to import.
- **Windows 11 Phone Link Auto-Discovery (`Import → Devices & Drives`):** Connected Phone Link devices and `Phone Link` downloads appear automatically under **Devices & Drives**, with right-click **Scan entire phone storage…** and **Open in File Explorer**.

### Improvements & Fixes

- **Active Filters Limit What Gets Imported (`Import`):** Choosing a date range, media type, filename filter, or **New items only** now limits the import count, folder preview, and transfer strictly to visible items.
- **Group Ordering (`Import`):** Added **Newest / Descending** and **Oldest / Ascending** options to the **Group** menu so date, month, and folder groups can be ordered independently of item sort order.
- **Phone Link Placeholder & Move Safety (`Import`):** Scanning Phone Link folders skips opening cloud-only placeholders so browsing does not trigger unwanted downloads from your phone, and switching **Transfer Mode** to **Move** warns that moving deletes photos from your phone.
- **New Phone & Wi-Fi Icons:** Added dedicated Wi-Fi phone and Phone Link icons across the Aero, Fluent, and Minimalist icon themes.
- **Drag & Drop / Copy to External Apps:** Dragging or copying photos and folders to apps such as Quick Share now shares the actual files instead of plain-text file paths.
- **More Visible Update Pill (Ribbon):** Styled the top-right ribbon update badge as a high-contrast blue pill with clean vertical spacing inside the tab strip across all four themes.
- **Image Basket Header & Export Menu Polish (`Image Basket` & `Export`):** Left-aligned Basket actions beside the count with **Batch Rename…** promoted to the bar, replaced Unicode arrows with crisp vector chevrons, adopted borderless hover buttons with upward screen-clamped popups, added a subtle empty-strip hint, and fixed missing `&` characters in Export preset labels.

<details>
<summary>Full Technical Changelog</summary>

- **Pure-Python LAN Phone Transfer & QR Encoder (`src/core/lan_phone_transfer.py`):**
  - Added Qt-free, `cv2`-free, stdlib-only ISO/IEC 18004 Byte-mode QR encoder (`encode_qr_matrix()`, Versions 1–10, EC Level `M`, GF(256) Reed-Solomon, best-penalty mask selection).
  - Added `detect_local_lan_ips()` using non-transmitting UDP route probing (`192.0.2.1:80`) with `gethostbyname_ex()` fallback, filtering loopback/APIPA and prioritizing RFC1918 private LAN addresses.
  - Added `LanPhoneTransferServer` running `ThreadingHTTPServer` bound to `("0.0.0.0", 0)` with per-session random URL token, responsive single-file HTML5 mobile upload UI (`GET /t/<token>`), health endpoint (`GET /t/<token>/ping`), and `64 KB` streaming `POST /t/<token>/upload` with strict filename sanitization, `SUPPORTED_MEDIA_EXTS` validation (`415`), `Content-Length` bounds (`413`, `<= 4 GB`), `.part` atomic `os.replace()`, collision auto-suffixing (`_2`, `_3`), `X-Last-Modified` mtime preservation, and clean `stop(cleanup_staging=...)`.
- **Windows 11 Phone Link Discovery & Single-File Candidate Builder (`src/core/import_engine.py`):**
  - Extended `SourceKind` with `"phone_link"` and added shallow `os.scandir()` `discover_phone_link_sources()` inspecting `%USERPROFILE%\CrossDevice\<Device>\storage[\DCIM]` and non-empty `%USERPROFILE%\Downloads\Phone Link`, integrated into `discover_import_sources()`.
  - Extracted `build_single_file_candidate()` from `scan_folder_candidates()` for reuse by live Wi-Fi transfer ingestion while preserving `is_cloud_only_stat()` placeholder skipping.
- **Import Workspace Integration & Icons (`src/ui/import_workspace/lan_transfer_panel.py`, `import_panels.py`, `import_view.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`):**
  - Added `"wifi_phone"` and `"phone_link"` icons to Aero (`wlpg_icons.py`) and Fluent/Minimalist (`icon_provider.py`).
  - Added `LanTransferPanel` with strictly scoped `ThemeTokens` QSS across all 4 themes, `2×` HiDPI `render_qr_pixmap()` (`#111827` on `#FFFFFF` with `4`-module quiet zone), copy-URL button, conditional network adapter selector, live received stats, firewall hint, and stop action.
  - Listed `"phone_link"` sources and always-visible **`Receive from Phone (Wi-Fi QR)…`** row under **Devices & Drives** in `ImportSourcesPanel`, added Phone Link right-click **Scan entire phone storage…**, and showed Phone Link move warning in `ImportDestinationPanel`.
  - Wired queued-connection `_LanSignals.file_received` streaming into `ImportWorkspaceView._on_lan_file_received()` with live duplicate classification, staging retention on **Stop Receiving**, and automatic server/staging cleanup on source switch, `cleanup()`, `closeEvent()`, and `shutdown_workers()`.
  - Scoped `ImportWorkspaceView._recompute_plan_and_totals()`, `select_all_new()`, `select_none()`, and `status_summary_text()` to `_filtered_candidates()` so active date/type/filename/new-only filters govern planning, bulk selection, preview counts, and transfer without clearing hidden items' checkboxes; `set_date_filter()` also dismisses the large-source prompt banner once a date range is selected. Added independent `_group_descending` ordering (persisted in `"import/group_descending"`), `_rebuild_group_menu()`, and `set_group_order()` / `set_group_descending()` so date, month, and folder groups sort independently of `_sort_newest_first` (direction actions disabled for `"none"`).
- **Roadmap Cleanup (`docs/futureideas.md`):**
  - Reorganized **Longer-Term / Unscheduled Ideas** into four subsections (**RAW & Pro Workflows**, **Portability, Performance & Distribution**, **Import, Video & Sharing**, **Platform & Long-Term**).
- **Lossless Video Trim & `Edit → Video` Ribbon (`src/imaging/video_trim.py`, `src/ui/video_trim_controller.py`, `src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`, `src/ui/video_playback_helper.py`, `src/ui/viewer_event_handler.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/secondary_view_factory.py`, `src/ui/viewer_prefetch_cache.py`, `src/ui/shortcuts_dialog.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `photogallery.spec`):**
  - Added Qt-free, `cv2`-free `src/imaging/video_trim.py` with shared `find_ffmpeg_executable()` (frozen bundle, `PATH`, `imageio-ffmpeg`), `format_trim_time()`, collision-safe `build_trim_output_path()`, stream-copy `build_ffmpeg_trim_command()` (`-ss` input seek, `-t`, `-c copy`, `-map_metadata 0`, `-avoid_negative_ts make_zero`, conditional `-movflags +faststart` for `.mp4`/`.mov`/`.m4v`), and atomic sibling-temp `trim_video_lossless()` with `is_cloud_only_stat()` gating, overwrite protection, and cooperative `Popen` cancellation/cleanup.
  - Added `TrimRangeSlider` (dual-handle `QPainter` timeline with `handle_scrubbed` seeking and `MIN_TRIM_SPAN_MS = 250` clamping), strictly scoped 4-theme `VideoTrimBar`, `_VideoTrimWorker` (`QRunnable`, `QueuedConnection`), cancellable `_VideoTrimProgressDialog`, and catalog upsert (`metadata_dirty = 0`, offset capture date, preserved GPS/location) when saving into monitored folders.
  - Styled `QFrame#VideoTransportBar` with flat borderless ghost buttons (`28×26`, `16×16` icons) and a `1×14` `VideoTransportDivider` before `VideoFilmstripBtn` across all 4 themes; removed `btn_video_trim` from the transport bar in favor of a pre-built in-place `Edit → Video` group (`grp_edit_video`: `btn_edit_trim_video`, `btn_edit_save_frame`) swapped instantly without `QGraphicsOpacityEffect`, synced via `video_trim_mode_changed` and deferred on rapid glide settle.
  - Added `"trim_video"` icon across Aero/Fluent/Minimalist themes, context menu **Trim video…**, `I`/`O` handle shortcuts documented in `SHORTCUT_CATALOG`, `Esc` exit priority without closing Single Image View, and automatic reset/cancel on media switch, stop, hide, or close.
- **Windows OLE Drag & Clipboard File Payloads (`src/ui/grid_view.py`, `src/ui/left_nav_dock.py`, `src/ui/folder_clipboard_ops.py`):** Removed `QMimeData.setText()` from `ThumbnailGridView._start_drag()`, `_LeftNavTree._start_folder_drag()`, and `build_file_clipboard_mime()` so Windows exposes `CF_HDROP` without `CF_UNICODETEXT`/`CF_TEXT` (matching File Explorer so dual text/file targets like Quick Share receive files instead of plain-text paths).
- **Offline HTML Web Gallery (`src/imaging/web_gallery.py`, `src/ui/create_studio/web_gallery_workspace.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`, `src/ui/secondary_view_factory.py`, `src/ui/image_basket.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window_albums.py`, `src/ui/main_window_wiring.py`, `photogallery.spec`):**
  - Added Qt-free, `cv2`-free `src/imaging/web_gallery.py` with `WebGalleryPhoto`, `WebGalleryConfig`, `WEB_GALLERY_*` constants, `suggest_gallery_title()`, `compute_date_span_label()`, cloud-placeholder-safe (`is_cloud_only_stat()`) upright sRGB `encode_gallery_image_pair()` stripping all EXIF/GPS/embedded thumbnails (flattening alpha onto white), zero-CDN HTML5 `build_web_gallery_html()` (hero cover, Light/Dark reader toggle, CSS masonry / JS justified mosaic / 4:3 grid, HTML/JSON-escaped metadata, fullscreen lightbox with keyboard/swipe/4s slideshow), and atomic `export_web_gallery()` for `folder`, `zip`, and `single_html` modes with cooperative cancellation and collision-safe naming.
  - Added lazy-loaded `WebGalleryWorkspace` featuring a native `QPainter` live preview stage (`_WebGalleryPreviewCanvas`), background `_WebGalleryThumbWorker`, drag/button reorderable bottom tray with **Cover ★** selection, `StudioCardGroup` right inspector (`ThemeTokens`-styled across all 4 themes with conditional `single_html` tip at `> 40` photos and `QSettings` `"web_gallery/last_export_dir"` persistence), temporary **Preview in Browser** staging cleaned up in `cleanup()`, cancellable `_WebGalleryExportWorker`, and `_WebGalleryCompleteDialog`.
  - Wired `Create → Web Gallery` (`btn_web_gallery` / `"create_web_gallery"`), `Image Basket → Create ▸ Web Gallery`, and `LeftNavigationDock` **`Create Web Gallery…`** (`album_create_web_gallery_requested` → `create_web_gallery_from_album()` pre-filling the album title); registered both modules in `photogallery.spec`.
- **Ribbon Update Badge Polish (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_qss.py`):**
  - Named `btn_ribbon_update_badge` as `#RibbonUpdateBadge` (`20 px` fixed height, vertically centered in a `26 px` minimum-height corner strip with `2 px` top/bottom margins and `5 px` spacing) and updated `build_update_badge_qss()` to strictly scoped solid accent fills (`#2563EB` dark, `#0067C0` light) with `#FFFFFF` text (`border-radius: 10px; padding: 0px 9px; margin: 0px;`).
- **Image Basket Header & Export Menu Ampersand Escaping (`src/ui/export_dialog.py`, `src/ui/theme_tokens.py`, `src/ui/image_basket.py`):**
  - Escaped literal `&` as `&&` on preset labels in `populate_export_menu()` while keeping `ExportPreset.name` unescaped.
  - Extended `draw_chevron()` and `make_chevron_icon()` with optional `direction` (`"up"`, `"down"`, `"left"`, `"right"`) while preserving `expanded=` compatibility.
  - Rebuilt `ImageBasketWidget`'s header with `BasketHeaderDivider`, left-aligned `Compare`/`Create`/`Export`/`Save as Album…`/`Batch Rename…` (removing `btn_more`), right-anchored `Clear` + down-chevron collapse button, `_ChevronPushButton` vector arrows on `Create`/`Export`/pull-tab, strictly scoped transparent ghost-button QSS with `[menuOpen="true"]` accent highlight across all 4 themes, screen-clamped upward `_compute_popup_pos_above()` popup placement, and a low-opacity inline hint in `_BasketListView.paintEvent()` when `>= 260 px` of spare width is available.

</details>

---

## Essentials Photo Gallery v0.47.0

**v0.47.0** introduces a new **Photo Movie** creator, an optional **AI Depth Map** add-on with **Depth & Light ▾** quick presets and **Effects** strength control, **Export** metadata and privacy modes, and **Ultra HDR** badges with SDR save warnings. It also streamlines the **Import Workspace** with external RAW sidecar safety, preserves camera metadata on edited saves, and fixes **Recently Added**, viewer zoom, and tooltip contrast.

### What's New

- **Photo Movie (`Create → Photo Movie` & `Image Basket`):** Turn one or more photos into an H.264 MP4 movie, animated GIF, or WebP with Ken Burns motion, smooth transitions, aspect-ratio framing, opening titles, captions, and optional background music.
- **Optional AI Depth Map Add-on (`Options → Add-ons` & `Edit → Depth & Light`):** Download the offline Depth Anything V2 model (~99 MB) to upgrade 3D virtual lighting, occlusion shadows, depth blur, atmospheric haze, and sky masks.
- **Depth & Light Quick Presets (`Edit → Depth & Light ▾`):** Apply Portrait Blur (*Subtle*, *Medium*, *Strong*), Atmospheric Mist (*Cool Mist*, *Golden Haze*), or any of the 6 Studio Relight presets in one click without clearing your active colour look, or reset depth and lighting only.
- **Look Strength in Effects Dropdown (`Edit → Effects`):** Adjust the active look's strength (`0–200%`, double-click to reset) from a compact slider at the bottom of the **Effects** popup while keeping the ribbon strip clean.
- **Create Photo Movie from Albums (Left Navigation):** Right-click any album, smart album, *Favourites*, *Picked*, or *Recently Added* to launch **Create Photo Movie…** with that album's available still photos.
- **Export Metadata & Privacy Modes:** In **Export**, choose between keeping original file metadata only, including catalog tags/ratings (with an optional **Include confirmed people tags** toggle), stripping GPS, or stripping all metadata. Your choice is remembered and saved in export presets.
- **Ultra HDR Detection & SDR Save Warning:** Ultra HDR gain-map JPEGs show a subtle **HDR** badge in the grid, Single Image View, and Information pane, and warn before pixel-editing saves flatten them to SDR while keeping the original backed up.

### Improvements & Fixes

- **Safer Export Orientation & Privacy:** Exported portrait photos save upright with updated dimensions, stale embedded EXIF thumbnails are stripped so cropped areas do not leak, and XMP embeds losslessly on JPEG, PNG, and WebP.
- **Preserved Metadata on Edited Saves & RAW Copies:** Saving an edited photo or **Save as Copy** keeps existing XMP metadata, strips stale thumbnails, and copies camera details (make, model, lens, exposure, ISO, date, and GPS) onto JPEG copies of Camera RAW files.
- **Better GPS, Date & Keyword Compatibility:** Writes XMP GPS coordinates in standard degree-minute format, updates JPEG capture dates in place without disturbing MakerNotes, falls back to lens specification and extended ISO tags, and lets XMP keywords override stale legacy Windows keywords.
- **Year in Review Playback & Layout Polish (`Create → Year in Review`):** The year picker now defaults to the current year (or nearest previous year), fullscreen playback starts from the first slide, playback controls use crisp icons that stay unclipped at narrow sizes, and the `&` labels on the options checkboxes display properly.
- **Better Multi-Face Framing & Document Filtering (`Create → Year in Review`):** Crop framing weights foreground faces over tiny background bystanders and splits margin evenly for tight groups so heads and chins stay in view; when **Exclude screenshots & documents** is enabled, cached document-subject matches and text-heavy OCR captures are also filtered out of highlights and cover slides.
- **Duplicate Finder Zoom & Cleaner Shutdown:** Fixed status-bar zoom buttons inside **Duplicates**, and ensured startup timers, folder watchers, and background semantic indexing stop cleanly when closing the app.
- **Single Image View Zoom Slider & Fit Sync:** Dragging the status-bar zoom slider all the way left now fits tall high-resolution portrait photos cleanly without clipping, hides the zoom minimap, and stays in sync when resizing the window.
- **Quick Preview Delete Key:** Pressing `Del` in **Quick Preview** now moves the current photo to the Recycle Bin and advances to the next photo.
- **Import Workspace Polish (`Import`):** Streamlined the import grid to match the main gallery's borderless photos and blue section headers, combined **Copy / Move** into one **Transfer Mode** control with **File Naming** right under **Folder Organisation**, removed the extra **More Options** drawer, added an **Include destination folder in gallery** option (nesting subfolders cleanly under existing library folders), persisted **Apply on Import** drawer state and **RAW+JPEG** mode, checked backup free space, disabled video rotation, added an **Import Complete** popup showing copyable error details and **Open Folder**, and updated **View Imported Photos** to filter the gallery to the exact newly imported items.
- **Recently Added Smart Album Fix (Left Navigation & Albums):** Fixed **Recently Added** counts showing `0` and opening the wrong view, so clicking **Recently Added** now lists and opens items added in the last 30 days.
- **External RAW Sidecar Safety (Import, Move, Copy, Rename & Delete):** Importing from local folders or drives (skipping cameras over MTP and cloud-only placeholders), moving, copying, renaming (single or batch), or deleting a photo keeps companion `.xmp`, `.dop` (DxO PhotoLab), `.pp3` (RawTherapee), `.arp` (ART), and `.gcd` (greycard) sidecar files together with it and imports existing XMP ratings, captions, tags, and faces.
- **Tooltip Contrast & Faster Cold Boot:** Eliminated black-on-black tooltips across all four themes (including live theme switches) by directly styling tooltip windows and scoping container transparency rules, and kept the OpenCV engine unloaded during cold startup.

<details>
<summary>Full Technical Changelog</summary>

- **Pure-Python XMP Writer & Export Metadata Hygiene (`src/utils/xmp_writer.py`, `src/utils/export_metadata.py`, `src/utils/xmp_parser.py`, `src/utils/media_metadata.py`, `src/workers/xmp_sync_worker.py`):**
  - Extracted Qt-free, `cv2`-free XMP packet building, merging, and lossless JPEG/PNG/WebP injectors into `src/utils/xmp_writer.py` (re-exported by `src/workers/xmp_sync_worker.py`).
  - Formatted `exif:GPSLatitude`/`exif:GPSLongitude` as XMP `GPSCoordinate` (`DDD,MM.mmmmmN/S/E/W`), extended `parse_xmp_packet_bytes()` to parse DMS/DM/signed-decimal GPS values from elements and attributes, and added MakerNote-safe in-place 20-byte ASCII patching of `EXIF:DateTimeOriginal` (`0x9003`, plus matching `0x9004`) inside `_inject_xmp_and_exif_into_jpeg_lossless()`.
  - Added Qt-free, `cv2`-free `src/utils/export_metadata.py` with `EXPORT_META_*` constants, `normalize_export_metadata_mode()`, `format_lens_specification()`, `build_sanitized_export_exif()` (drops `IFD1` thumbnails, sets `Orientation = 1` and `ExifImageWidth`/`Height`, fills `FocalLengthIn35mmFilm`/`LensModel`, reconstructs RAW camera EXIF, bakes catalog fields and cleans stale `XP*` tags), and `embed_export_xmp()`.
  - Updated `extract_media_metadata()` with `LensSpecification` fallback, `RecommendedExposureIndex`/`StandardOutputSensitivity` ISO fallback, camera-boilerplate-filtered `EXIF:ImageDescription` caption fallback, and XMP keyword precedence over stale `XPKeywords`/IPTC tags.
- **Export Presets, Export Dialog & Viewer Save (`src/core/export_presets.py`, `src/ui/export_dialog.py`, `src/ui/viewer_save_helper.py`):**
  - Extended `ExportPreset` backward-compatibly with `metadata_mode` and `include_people_metadata` (auto-syncing legacy `strip_metadata`).
  - Replaced `chk_strip_metadata` with `cmb_metadata_mode` and conditional `chk_include_people` in `ResizePhotoDialog`, persisted `export/last_metadata_mode` and `export/last_include_people` in `QSettings`, extended `_fetch_catalog_metadata_map()` with 2 chunked batch queries for tags and confirmed people, upgraded `_process_single_resize()` for RAW/sRGB decode + sanitized EXIF + post-save XMP embedding, and fixed `run_quick_export_preset()` to forward `metadata_mode`, `include_people_metadata`, and `zip_output`.
  - Updated `save_current_image_with_backup()` and `save_as_copy()` to write sanitized EXIF (including RAW-to-JPEG EXIF reconstruction), preserve/update XMP losslessly on JPEG/PNG/WebP, and populate camera/location fields on synchronous copy upserts.
- **Year in Review Polish (`src/core/year_in_review.py`, `src/imaging/year_in_review_renderer.py`, `src/imaging/year_in_review_html.py`, `src/ui/create_studio/year_in_review_story_player.py`, `src/ui/create_studio/year_in_review_workers.py`, `src/ui/create_studio/year_in_review_workspace.py`):**
  - Added `pick_default_review_year()` and wired it into `_ReviewStatsWorker` and `_on_years_ready()` to default to the current year when present, else the nearest previous year.
  - Set `start_index=0` in `open_story_fullscreen()` and `play_slideshow()` so fullscreen playback starts from the first slide.
  - Added 2× HiDPI `make_story_hud_icon()` vector icons for `YearInReviewStoryPlayer` (`28×28` icon buttons with `QFontMetrics.elidedText()` responsive title hiding on narrow stages), replaced standalone HTML HUD button labels with inline `15×15` SVG icons (`flex-shrink: 0`), added a `ThemeTokens`-colored icon to `btn_story_fullscreen`, and escaped `&&` on `chk_privacy` and `chk_exclude_docs`.
  - Upgraded `fit_cover()` with dominant-face weighting (filtering faces `< 18%` of max face area), area-weighted horizontal/vertical fallback centroids, and 60/40 margin splitting for tight multi-face groups.
  - Extended `_score_cached_semantic_subjects()` to also return `doc_hits` for `_DOC_SUBJECT_KEYS` / `Documents` presets in the same vectorized matmul (zero model loads), fetched `LENGTH(TRIM(COALESCE(m.ocr_text, '')))` (`>= 180`), and filtered `extra_doc_ids` out of curated highlight, cover, favourite, core-memory, spotlight, and subject pools when `exclude_docs_screenshots=True` (with safe non-empty pool fallback).
- **Photo Movie Engine & Workspace (`src/imaging/photo_movie.py`, `src/ui/create_studio/photo_movie_workspace.py`, `src/ui/create_studio/workers.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`, `src/ui/image_basket.py`):**
  - Replaced legacy `3D Cinematic` (`cinematic_workspace.py` and `cv2.remap` parallax functions in `creative_effects.py`) with Qt-free, lazy-`cv2` `src/imaging/photo_movie.py` (`PhotoMovieClip`, `PhotoMovieConfig`, `PreparedMovieClip`, `compute_movie_dimensions()`, `estimate_focus_point()`, `prepare_movie_clip()`, `render_movie_clip_frame()`, `render_title_card_frame()`, `render_timeline_frame_at_time()`, `export_photo_movie_video()`, `export_photo_movie_animated()`).
  - Supports `16:9`/`9:16`/`1:1`/native aspects, `Smart Fill` (face-aware framing) and `Ambient Backdrop` framing, 4 motion styles (`ken_burns`, `push_in`, `pan_drift`, `static`), 4 transitions (`crossfade` in linear light, `dip_black`, `slide`, `cut`) with `_EPS = 1e-9` half-open boundary clamping, bundled `Outfit.ttf` title cards and captions, FFmpeg H.264 + optional AAC music export (`cv2.VideoWriter` fallback), and Pillow GIF/WebP export.
  - Built integrated `PhotoMovieWorkspace` (async `_MoviePrepWorker`, live 30 FPS scrubbing, storyboard strip reorder/add/remove, lazy `QtMultimedia` music preview, cancellable `PhotoMovieWorker`) and wired `Create → Photo Movie` (`btn_photo_movie`) and `Image Basket → Create ▸ Photo Movie`.
- **Optional Depth Anything V2 Add-on (`src/imaging/creative_effects.py`, `src/workers/addon_download_worker.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/right_dock_widgets.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window_wiring.py`, `src/ui/main_window_workers_controller.py`, `photogallery.spec`):**
  - Added `DepthAndMatteEngine` ONNX lifecycle helpers (`find_depth_model_file()`, `reload_depth_session()`, `unload_depth_session()`, `is_depth_model_enabled()`, `set_depth_model_enabled()`, `get_depth_model_status()`, `download_depth_model()`, `uninstall_depth_model()`), FP16 input auto-casting, and `1%–99%` percentile disparity normalization.
  - Added `"depth"` to `AddonDownloadThread`, an **AI Depth Map (Depth Anything V2)** card in *Options → Add-ons*, a compact `DepthAddonHintBanner` in Depth & Light 2.0 when not installed, and excluded `depth_anything*`/`midas*` ONNX weights from `photogallery.spec`.
- **Duplicate Finder Zoom & Shutdown Lifecycle (`src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`, `src/core/semantic_engine.py`, `src/workers/semantic_worker.py`):**
  - Fixed `UnboundLocalError` (`dfv` → `mw.duplicate_finder_view`) for status-bar zoom in Duplicate Finder.
  - Added `_schedule_single_shot()` in `PhotoGalleryMainWindow` to track and cancel all startup timers in `shutdown()`, removed `_resize_filter`/window event filters, disconnected `clipboard().dataChanged`, shut down `ViewerPrefetchCache`, and added cooperative `cancel_cb` to `SemanticEngine.encode_texts_batch()` / `ensure_subject_vectors()` and `SemanticIndexWorker`.
- **Depth & Light Quick Presets, Effects Strength Slider & Album Photo Movie (`src/imaging/relight_presets.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/viewer_depth_light_controller.py`, `src/ui/media_viewer.py`, `src/ui/grid_quick_edit_helper.py`, `src/ui/secondary_view_factory.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window_albums.py`, `src/ui/main_window_wiring.py`):**
  - Added Qt-free, `cv2`-free `QUICK_DEPTH_LIGHT_PRESETS` in `src/imaging/relight_presets.py` and converted `btn_edit_depth_light` into a vertical split button (`_depth_light_split_container`) with a `ThemeTokens`-styled dropdown for Portrait Blur, Atmospheric Mist, the 6 Studio Relight presets, and Reset Depth & Light; `apply_quick_depth_light_preset()` preserves `recipe.effect`, tone, colour, and crop while syncing the viewer and undo stack.
  - Added a `Strength` `QWidgetAction` slider (`0–200%`, double-click resets to `100%`) at the bottom of `_RibbonEffectsGallery._show_all_effects_menu()`, forwarded `effect_intensity_changed` through `RibbonToolbar` to `on_effect_intensity_changed()` in `grid_quick_edit_helper.py`, and kept Fine Tune's `Profile amount` slider synced bidirectionally via `secondary_view_factory.py`.
  - Added `album_create_movie_requested` and `Create Photo Movie…` to `LeftNavigationDock._build_context_menu()` for static albums, user smart albums, and built-in *Favourites* / *Picked* / *Recently Added* (skipping *Rejected* and maintenance items, disabled when count is `0`), wired to `create_photo_movie_from_album()` in `src/ui/main_window_albums.py` to filter eligible non-offline still photos and call `open_photo_movie_dialog(media_ids=...)`.
- **Ultra HDR Gain-Map Detection, Badges & SDR-Flattening Guard (`src/imaging/hdr_detector.py`, `db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/utils/media_metadata.py`, `src/workers/scanner_thumb_worker.py`, `src/workers/folder_watcher.py`, `src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`, `src/ui/right_tag_dock.py`, `src/ui/grid_view.py`, `src/ui/dialogs.py`, `src/ui/viewer_save_helper.py`, `src/ui/grid_quick_edit_helper.py`):**
  - Added Qt-free, `cv2`-free `src/imaging/hdr_detector.py` (`detect_ultra_hdr_jpeg_bytes()`, `is_ultra_hdr_jpeg()`) inspecting bounded JPEG `APP1`/`APP2` headers (up to `256 KB`) for Adobe HDR gain-map XMP (`hdrgm:Version` / `GContainer:Item`+`GainMap`), ISO 21496-1 `APP2`, and `MPF\x00` + HDR XMP signatures, guarded by `is_cloud_only_stat()`.
  - Added `media.is_hdr INTEGER NOT NULL DEFAULT 0` with idempotent migration (no startup backfill scan), `CatalogRepository.set_media_hdr_flag()` (without marking `metadata_dirty`), scan-time detection in `extract_media_metadata()`, and one-time on-open backfill in `SingleMediaViewer.load_media()`.
  - Added `ThemeTokens`-styled `HDR` pill badge in Single Image View, `· Ultra HDR` note in the Information pane, zero-I/O miniature `HDR` pill in `MediaCardDelegate`, inline SDR-flattening notice in `UnsavedChangesDialog`, shared `confirm_ultra_hdr_flatten()` guard (`QSettings` `"ui/warn_hdr_flatten"`) on viewer/grid pixel-edit saves, and automatic `is_hdr` restore on revert.
- **Tooltip Contrast Hardening, Unscoped Container QSS Sweep & Cold-Boot Fix (`src/ui/theme_tokens.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_toolbar.py`, `src/imaging/relight_presets.py`, `src/imaging/creative_effects.py`, `src/ui/right_dock_widgets.py`, `src/ui/main_window.py`):**
  - Updated `install_universal_tooltip_filter()` and `sync_app_tooltip_chrome()` to apply direct scoped `QTipLabel` instance QSS, full `QPalette` sync, `setAutoFillBackground(True)`, re-entrancy protection, and `PaletteChange` handling across all 4 themes and live switches.
  - Scoped container `background` / `background-color` `.setStyleSheet()` calls across `src/ui/` (including `EffectsViewport`, `EffectsCardsHolder`, `EffectMenuRow`, `EffectsStrengthRow`, and People dropdown grids) and registered `Depth & Light` split-button icon refresh in `_all_themed_buttons`.
  - Moved pure-disk depth add-on status helpers into `src/imaging/relight_presets.py` (re-exported by `src/imaging/creative_effects.py`) so `DepthAddonHintBanner` avoids importing `cv2` at cold boot, and guarded `removeEventFilter()` in `PhotoGalleryMainWindow.shutdown()` with `isinstance(..., QObject)`.
- **Import Workspace Ergonomics, Completion Popup & Visual Alignment (`src/ui/import_workspace/import_grid.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/import_workspace/import_view.py`, `src/ui/import_workspace/import_complete_dialog.py`, `src/ui/import_workspace/import_preview.py`, `src/ui/import_workspace/import_ingest.py`, `src/ui/secondary_view_factory.py`, `src/ui/dialogs.py`):**
  - Aligned `ImportGridView` (`_paint_header()`, `_paint_tile()`) with the main gallery: borderless `13pt` blue `Segoe UI` group headers with a single trailing divider line, and borderless unselected photo tiles (accent frame only when focused/highlighted).
  - Simplified `ImportDestinationPanel` by removing the redundant `More Options` drawer, placing **File Naming** directly under **Folder Organisation**, merging **Copy / Move** and delete-after-import into a single `cmb_transfer_mode` control (with `lbl_move_note` warning), revealing `backup_path_row` only when backup is checked, and persisting `import/apply_drawer_expanded` (default `True`) and `import/add_to_gallery` (default `True`).
  - Added `_refresh_drawer_headers()` active-option summary text on `btn_apply_drawer`, `btn_clear_apply` / `clear_apply_on_import()` (preserves `default_author`), and `lbl_backup_space` / `_update_backup_disk_space()` backup free-space checks.
  - Added `_ensure_folder_chain()` in `import_ingest.py` so subfolders of existing gallery folders nest under their parent `parent_id` chain while outside folders respect `add_to_gallery`, and wired `folder_watcher.update_watched_paths()` on `import_completed`.
  - Guarded `ImportGridView.rotate_focused()`, grid context menu rotate actions, and `ImportQuickPreviewDialog._rotate()` / `_sync_hud()` against rotating videos; persisted `import/raw_jpeg_mode`.
  - Replaced the inline import completion banner with a window-modal `ImportCompleteDialog` (`dlg.open()`) showing status badges, summary counts, copyable `summary.errors` details, **Open Folder**, **Refresh & Resume**, and **View Imported Photos**; stored `_last_imported_media_ids` and updated `_jump_to_imported_photos()` to filter the gallery via `_active_map_media_ids` (falling back to `_select_album_scope()` / `select_folder()`).
- **External RAW Developer Sidecars (`src/utils/sidecars.py`, `src/core/import_engine.py`, `src/ui/import_workspace/import_ingest.py`, `src/ui/trash_helpers.py`, `src/ui/main_window_file_ops.py`, `src/ui/batch_rename_dialog.py`, `src/ui/main_window_commands.py`, `src/ui/folder_clipboard_ops.py`, `src/ui/duplicate_finder_dialog.py`):**
  - Added Qt-free, `cv2`-free `find_sidecar_companions()` and `sidecar_target_path()` covering `<file>.<ext>` for `.xmp`, `.dop`, `.pp3`, `.arp`, and `.gcd` plus `<stem>.<ext>` for `.xmp` and `.gcd` (retaining legacy `"ext_xmp"` / `"stem_xmp"` compatibility).
  - Updated `execute_import_plan()` to automatically carry over local companion sidecars (skipping MTP and `is_cloud_only_file()` placeholders), preserve naming conventions across filename renames, deduplicate shared sidecars across RAW+JPEG pairs, mirror sidecars to Dual-Copy Backups, and defer source sidecar deletion until all referencing media files and sidecars succeed (keeping stem sidecars if a sibling media file remains).
  - Updated `ingest_imported_entries()` to ingest XMP `hierarchical_tags` and `people` regions via `_assign_tags_and_people_for_media()` after sidecars are placed at `dest_path`, letting explicit pre-import rating/flag/tags/author overrides layer cleanly on top.
  - Replaced scattered `.xmp`-only loops across Recycle Bin deletion, single rename, batch rename (two-phase swap/rollback), `_MoveFilesUndoCommand` (full redo/undo list tracking via `moved_sidecars`), clipboard copy / external drag-drop move, and Duplicate Finder move so all matching sidecars travel together without stopping at the first `.xmp`.
- **Recently Added Smart Album Fix (`src/db/repository.py`, `src/ui/albums_view.py`, `src/ui/main_window_albums.py`):**
  - Cast `strftime('%s', 'now', '-30 days')` to `INTEGER` in `get_favourite_and_flag_counts()` and `_BUILTIN_SMART_DEFS` so SQLite does not compare integer timestamps against text strings.
  - Added `_find_smart_album_id_by_name()` to replace non-existent `repo.get_smart_albums()` calls in `activate_builtin_smart_album()` and `create_photo_movie_from_album()`.
  - Updated `activate_builtin_smart_album()` for `"recently_added"` to clear conflicting scope, refresh navigation when creating the smart album row, and route through `_on_albums_view_smart_album_selected()` (with `_select_smart_album_scope()` fallback) instead of the non-existent `_on_nav_smart_album_selected()`.
- **Single Image View Zoom Slider Floor & Fit-to-Window Sync (`src/ui/batch_people_zoom_helpers.py`, `src/ui/legacy_widgets.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`):**
  - Added `slider_value_to_viewer_zoom()` and `viewer_zoom_to_slider_value()` mapping `[slider.minimum(), slider.maximum()]` dynamically from `compute_fit_scale()` (capped at `1.0` for small images) through `100%` to `4.0x`, removing the hardcoded `0.2x` slider floor that clipped high-resolution portrait photos.
  - Added `SingleMediaViewer.compute_fit_scale()` and `fit_to_window()`, updated `ImageGraphicsView._effective_min_zoom()`, `wheelEvent()`, and `SingleMediaViewer.zoom_out()` to allow scales below `0.1x` and snap to `fit_to_window()` at or below `fit_scale`, and guarded `fit_in_view_with_zoom()` against empty viewports.
  - Updated `SingleMediaViewer.resizeEvent()` and `_refit_viewport_after_pixmap_resize()` to re-run `fit_in_view_with_zoom()` (preserving slider sync and proxy-to-full-res framing), and added a `2 px` mapped-dimension tolerance in `_update_zoom_minimap()` so `ZoomMinimapOverlay` hides whenever the image fits the viewport.
- **Quick Preview Delete Key (`src/ui/quick_preview_dialog.py`, `src/ui/main_window_stacks.py`, `src/ui/main_window.py`):**
  - Added `delete_requested = Signal(int)` in `QuickPreviewDialog` for `Qt.Key.Key_Delete` and wired `_on_quick_preview_delete()` to hide the stay-on-top overlay during deletion, call `delete_selection_to_recycle_bin()`, and advance to the next remaining item (or restore on cancel/failure).

</details>

---

## Essentials Photo Gallery v0.46.0

**v0.46.0** overhauls **Create → Year in Review** with animated story playback, optional background music, and video/web exports. It also makes external and portable drives much easier to live with, and adds resized clipboard copy and `.zip` export.

### What's New

- **Year in Review Overhaul (`Create → Year in Review`):** Redesigned recap slides with two new colour styles (*Vibrant Recap* and *Nocturne Aura*), a year picker, animated in-app story playback with optional local background music (`MP3`, `WAV`, `M4A`, `OGG`, `FLAC`), and one-click photo swapping. Export your recap as an `.mp4` video or a self-contained offline `.html` story to share with family.
- **Portable Drive Reconnection & Offline Browsing:** Reconnecting a USB drive or SD card under a different drive letter automatically relinks your folders. Disconnected photos stay browsable via cached previews with an `(Offline)` label and a single dismissible banner offering **Locate Folder…** and **Folder Manager…**.
- **Safer Folder Move, Rename & Safety Brake:** Moving or renaming photos in File Explorer keeps their ratings, flags, tags, albums, edits, and thumbnails intact. If a folder suddenly loses 50+ items (and 80%+ of its photos), items are marked offline for review instead of deleted.
- **Copy Resized Photo to Clipboard:** Use `Ctrl+Shift+Alt+C` or **Export ▸ Copy resized to clipboard** to copy a correctly oriented, resized, metadata-stripped image ready for pasting.
- **Export to `.zip` Archive:** Choose **Export ▸ Export to .zip…** (or check **Package into a .zip archive** in **Export**) to bundle exported photos into a single archive.
- **Startup Update Check Option:** Added **Every startup** under **Options → General → Frequency**.

### Improvements & Fixes

- **Cleaner Create Studio Panels:** Replaced nested bordered boxes across **Create Studio** workspaces with simple dividers and a frameless preview stage across all four app themes.
- **Year in Review Fixes:** Included RAW+JPEG/burst stack covers and valid pre-1970 photos in **Year in Review** year lists and **All Time** recaps.
- **Calmer Large File Copies & Offline Sync:** Batched refreshes during large Explorer copies to avoid repeated grid reloads, and kept pending metadata edits queued safely while folders are offline.
- **Video Volume, Dark Theme & Stability Fixes:** Made mouse-wheel scrolling adjust video volume reliably with a brief on-screen indicator, fixed light-colour glitches in the dark-theme video bar, and skipped cloud-only OneDrive files during batch paste, OCR rescans, and copy operations.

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

**v0.45.0** adds an **Image Basket** for collecting photos across folders, unifies custom filename templates between **Batch Rename (`F2`)** and **Export**, and lets **Smart Search** match folder names directly.

### What's New

- **Image Basket (Cross-Folder Shortlist):** Press `Shift+B` or right-click **Add to Basket** from any folder, album, or search to gather photos in a collapsible bottom tray. Run **Compare**, **Create**, **Export**, **Save as Album**, or **Batch Rename** on your shortlist without losing your current view.
- **Unified Naming Engine (`F2` Batch Rename & Export):** Refreshed **Batch Rename** with a two-column layout, saved presets, metadata token picker, quick clean-up rules, and live preview—now shared directly with **Export** custom filenames.
- **Smart Search Folder Matching:** Search directly by folder name using `folder:<name>` (including quotes, `NOT`, and `OR`) or by typing distinctive folder names.

### Improvements & Fixes

- **Safer Batch Renames & Offline Counts:** Kept `Original Images` backups and `.xmp` sidecars in sync during renames (including cyclic name swaps), marked disconnected folders offline without deleting catalog entries, and matched **Library Maintenance** sidebar counts to the grid.
- **Faster Startup & Theme Fixes:** Delayed building contextual ribbon tabs until first use and moved **Library Maintenance** count calculation to the background. Fixed theme switching across Map, Duplicates, Crop, and Markup tabs.
- **Add-on Download & Undated Photo Fixes:** Restored background downloads in the Subjects & Semantic Search add-on prompt, and stopped metadata-edit timestamps from turning into fake capture dates on undated photos.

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

**v0.44.0** adds **Relink / Locate Folder** in **Folder Manager**, refreshes **Export** with one-click presets and a right-click submenu, and introduces **Library Maintenance** smart albums.

### What's New

- **Relink / Locate Folder (`Folder Manager`):** Update saved catalog paths when a folder moves or changes drive letter without touching files on disk. Includes offline indicators and a filename-match warning before relinking.
- **Export Presets & Context Submenu (`Export`):** Added four built-in presets (*Original Size*, *Web & Sharing*, *Email & Messaging*, *Full-Res JPEG*), saved custom presets, quick size pills, and a right-click **Export ▸** submenu in Grid View and Single Image View.
- **Library Maintenance Smart Albums:** Added six read-only maintenance views (**Ungeotagged**, **Missing Capture Date**, **Unrated**, **Untagged**, **Untagged People**, and **Offline / Missing Files**) under **Albums** and the left sidebar, with per-item show/hide toggles.

### Improvements & Fixes

- **Filmstrip & Navigation Polish:** Fixed hidden scroll arrows and matched scroll distance to filmstrip height, added a filmstrip toggle button to the video bar, and made single-clicking **Places** open the visual browser without expanding its sidebar tree.
- **Duplicate Finder & Cleanup Fixes:** Excluded locked private folders and missing items consistently, included pre-1970 photos in burst detection, moved matching `.xmp` sidecars during cleanup, and avoided reporting success when file moves fail.
- **Dialog & Theme Polish:** Styled **Export**, **Folder Manager**, and the **Choose Folder or Album** picker cleanly across all four app themes, fixed folder relinking/matching with underscores (`_`), and updated card heights immediately when toggling **Show Card Details**.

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

**v0.43.0** introduces visual **Places**, **Cameras**, and **Subjects** cover-card browsers, expands the built-in semantic subject catalog to 100 topics, and refreshes the **Adjust Photo Location** dialog.

### What's New

- **Visual Places, Cameras & Subjects Browsers:** Click **Places**, **Cameras**, or **Subjects** in the left sidebar to browse zoomable cover-card tiles with breadcrumbs, cover cycling, **Open on World Map** for places, and category jump pills for subjects.
- **100 Built-In Subjects:** Expanded the offline semantic subject catalog from 70 to 100 topics across people, nature, animals, food, travel, sports, and documents. Existing pinned subjects stay unchanged.

### Improvements & Fixes

- **Home Ribbon People Button:** Clicking the **People** button on the **Home** tab now opens **People** view directly; the dropdown arrow below it keeps batch tagging, outlier review, and missing-face tools.
- **Refreshed Adjust Photo Location Dialog:** Updated to match all four app themes with a **Map | Street | Satellite** toggle, cleaner layout, and home-area centering for ungeotagged photos.
- **Better City Search & Navigation Fixes:** Fixed major cities (such as London, Paris, Rome, and Dublin) ranking behind smaller namesakes in offline search, fixed **Back** / **Forward** history for Subjects, fixed Smart Album **Favourites** / **Flag** scope clearing, and kept sidebar counts aligned with the grid.
- **Badge, Persistence & Date Safety:** Repositioned bottom badges in Tiles, Mosaic, and Masonry layouts, made **Picasa** banner dismissals persist across restarts, preserved pending metadata edits on temporary file locks, guarded cloud-only OneDrive files, and fixed pre-1970 timestamp handling during imports and date updates.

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

**v0.42.1** fixes ascending/descending group ordering, protects pending metadata edits during rescans, adds **Recently Added** to the left sidebar, and fixes several timeline and database reliability issues.

### Improvements & Fixes

- **Group Sorting & File Type Placement:** Fixed ascending/descending order reversal when grouping by **Folder**, **Location**, **Camera**, **Lens**, or **Film Profile**. Merged dotted/dotless extensions into single groups and kept unknown or undated items at the bottom.
- **Recently Added in Sidebar:** Added **Recently Added** under **Smart Albums** in the left sidebar with a live item count and a right-click show/hide toggle.
- **Safer Rescans & Rejected Flag Sync:** Preserved pending catalog edits (date taken, GPS, location, author, and rejected status) during rescans, and synced **Rejected** flags without writing catalog-only **Pick** flags.
- **Timeline, Search & Privacy Fixes:** Included RAW+JPEG and burst stack heads in **Visual Timeline** and the calendar heatmap, excluded missing files from grid counts, aligned UTC date/weekday filters across pre-1970 dates, and excluded locked private folders from location suggestions.
- **Folder Rename & Database Reliability:** Fixed folder renames affecting sibling folders with underscores (`_`), isolated thumbnail DB writes on their own lock, skipped repeat startup location scans, and avoided reading cloud-only OneDrive files during migrations.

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

**v0.42.0** adds **Reload metadata from file**, permanent **Date added** tracking, a unified **Google Picasa** importer, provider-grouped cloud drives in **Import**, and quick ribbon toggles for theme and updates.

### What's New

- **Reload Metadata from File:** Right-click photos or videos and choose **Scan → Reload metadata from file** to pull external EXIF/XMP changes from Lightroom, darktable, or Windows Explorer without losing albums, favourites, or edit history.
- **Date Added & Recently Added:** Newly scanned and imported photos record when they were added, adding **Sort by → Date added**, a **Date added** Smart Album rule, and a built-in **Recently Added** view.
- **Unified Google Picasa Importer:** Merged the Picasa tools into one **Import from Google Picasa…** dialog with library/folder modes, a virtualized folder list, cancellable batch imports, and a quiet startup banner when indexed folders have pending Picasa metadata.
- **Quick Light/Dark & Update Ribbon Controls:** Added a corner contrast toggle (**Light ↔ Dark**) beside Help/Options and a subtle **↑ vX.Y.Z** update indicator pill when a newer release is available.

### Improvements & Fixes

- **Import Workspace & Cloud Drives:** Kept already-imported photos visible and dimmed by default (with a **New Only** filter), grouped **OneDrive**, **Dropbox**, **Google Drive**, and **iCloud** under **Cloud Drives**, improved dark-theme contrast, and added comma-aware tag autocomplete.
- **Pre-1970 Dates & Add-on Warnings:** Fixed Windows pre-1970 date handling across search, duplicates, rename tokens, slideshows, and Year in Review. Added clear prompts when Face Recognition, OCR, or Semantic Search add-ons are missing.
- **Navigation, Tooltip & Setup Wizard Polish:** Kept the **View** ribbon tab active when returning from Albums/People/Map, made **First-Run Setup Wizard** steps clickable with optional ExifTool setup, fixed empty-search overlap on narrow screens, and fixed dark tooltip contrast on light themes.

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

**v0.41.0** adds per-view scroll memory, metadata-ignoring JPEG duplicate matching, faster Google Picasa importing, and safer Recycle Bin and metadata write-back behaviour.

### What's New

- **Per-View Scroll & Focus Memory:** Switching between folders, albums, tags, people, dates, and locations remembers your scroll position, selection, and focus during the session. Clearing a search returns you to where you left off.
- **Ignore JPEG Metadata in Duplicate Finder:** Added an **Ignore JPEG metadata** toggle under **Exact** scanning to match JPEG copies with identical image pixels even when tags or EXIF differ (labeled `Exact (meta diff)`).

### Improvements & Fixes

- **Faster Google Picasa Import:** Reused scan results, batched database updates, moved Picasa dialogs to background workers with cancel controls, skipped OneDrive cloud-only placeholders, and improved accented-file decoding.
- **Import Workspace & Folder Manager Polish:** Aligned the **Import** filter bar with the main search bar, added filename and size sorting, synced **Options → Import** live, and fixed subfolder policy cascading in **Folder Manager**.
- **Safer Deletion & Metadata Write-Back:** Stopped silent permanent deletes when the Recycle Bin is unavailable, trashed matching `.xmp` sidecars and backups with deleted duplicates, preserved Ultra HDR gain-map pointers in JPEGs, and skipped files modified externally instead of overwriting them.
- **Shutdown & Stability Fixes:** Coordinated worker shutdown timeouts, fixed **Options → Database → Check Integrity** and RapidOCR download crashes, synced `-1` Rejected ratings for darktable/Lightroom, ignored blank `0, 0` GPS coordinates, and ignored `.picasaoriginals` folders.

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

**v0.40.0** replaces the modal import wizard with a full-window **Import Workspace** featuring persistent duplicate tracking, cloud-safe source discovery, and RAW+JPEG pairing, plus per-layout detail overlays in **Tiles**, **Mosaic**, and **Masonry**.

### What's New

- **Full-Window Import Workspace:** A new three-pane workspace with **Devices & Drives**, collapsible date/month/folder grouping, inline event naming, live **Destination Preview** with low-space warnings, and a contextual **Import** ribbon tab.
- **Import History & Duplicate Detection:** Tracks previously imported files so rescans clearly separate new photos, already-imported items (even if renamed or resized), and exact library matches.
- **Cloud-Safe Sources & RAW+JPEG Pairing:** Detects cameras, SD cards, and cloud folders (OneDrive, Dropbox, Google Drive, iCloud) without triggering downloads. Pairs matching RAW+JPEG files onto one card and supports custom folder/filename templates.
- **Pre-Import Culling & Apply on Import:** Adds `Spacebar` Quick Preview, lossless rotation, star ratings, `Z`/`X` Pick and Reject shortcuts, and collapsible **Apply on Import** options before copying in the background.
- **Per-Layout Detail Overlays:** **View → Show details** now saves separate preferences for **Grid** versus **Tiles / Mosaic / Masonry**, wrapping details neatly onto two lines over a dark bottom fade.

### Improvements & Fixes

- **Safer Camera Transfers:** Stages MTP/PTP camera copies in temporary files with verification and retry, supports resume after USB disconnects, and offers a **Select Last 30 Days Only** banner for large cloud sources.
- **Icons, Performance & Crash Fixes:** Replaced remaining emoji/arrow characters with vector icons, fixed black light-theme tooltips, moved import lookups and **3D Cinematic / Colour Pop** prep to background workers, fixed **Find → Date taken** popover reopening, and fixed Timeline clipping and map cluster crashes.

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

**v0.39.0** introduces **Gallery-mode Quick Adjustments** with live hover previews, a unified 15-look **Film Looks** catalog, and reusable **Custom Edit Presets**, alongside **People** view improvements and unified app data storage.

### What's New

- **Gallery Quick Adjustments & Live Hover Previews:** Use Auto adjust, Straighten, Colour, Exposure, Copy/Paste edits, Effects, and Revert directly in Grid View. Hovering looks or presets previews them live on up to 12 selected thumbnails, with originals backed up for revert.
- **Unified 15-Look Film Catalog:** Merged the **Edit** ribbon **Effects** gallery and **Fine Tune → Look** dropdown into 15 curated looks, adding *Classic Neg*, *Kodak Gold 200*, *Soft Editorial*, *Grand Pastel*, *CineStill 800T*, and *Ilford HP5 B&W*.
- **Custom User Edit Presets:** Save, rename, and delete reusable edit recipes in **Fine Tune → Presets** and apply them from **Effects → My Presets** without overwriting each photo's crop, straighten, or perspective.

### Improvements & Fixes

- **People & Masonry Fixes:** Fixed blank thumbnails while scrolling large **Single Person** Masonry/Mosaic views, kept **Full Photos / Face Crops** synced, updated suggestion and header counts live after confirm/reject actions, and styled **People Directory** and merge dialogs across all four themes.
- **Larger Zoom & Ribbon Polish:** Increased maximum card zoom by 30% in **Timeline**, **People**, and **Albums**, added **Albums** and **People** to Quick Access Toolbar menus, and fixed a ribbon height gap when toggling layouts.
- **Storage & Date Dialog Fixes:** Unified settings and local data under `%LOCALAPPDATA%\EssentialsPhotoGallery` with automatic migration, fixed Gallery **Auto Straighten** and legacy look aliases, and expanded **Change Time Taken** filename parsing with a cleaner four-theme layout.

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
