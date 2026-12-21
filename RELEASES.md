# Essentials Photo Gallery - Releases

Release history matching the published GitHub Releases (`EssentialsPhotoGallery_Setup_x64.exe`).

---

## Essentials Photo Gallery v0.40.0

**Essentials Photo Gallery 0.40.0** overhauls importing with a full-window **Import Workspace**, smarter duplicate detection, safer camera transfers, and flexible folder organisation, alongside **per-layout detail overlays in Tiles, Mosaic, and Masonry** and broad **stability & performance fixes**.

### What's New

- **Full-Window Virtualised Import Workspace & Contextual Ribbon:** Replaces the modal import wizard with a three-pane workspace featuring a Sources sidebar with an always-visible **Devices & Drives** section, collapsible groups with **Group by** (**Date**, **Month**, **Source Folder**, or **None**), inline event naming and pre-filled location suggestions, quick date filters, a newest/oldest sort toggle, a group-header right-click menu (**Select only this group**, check/uncheck, expand/collapse all), a full-height three-column **Destination Preview** (`Exists ✓` / `New` with click-to-scroll), a free disk space readout with low-space warning, GB formatting for large selections, card zoom, and a contextual **Import** Ribbon tab.
- **Persistent Import History & 3-Tier Duplicate Detection:** Tracks previously imported files so rescans distinguish new files, previously imported files (even if renamed or resized later), exact library matches, and library files modified by tagging or editing.
- **Cloud-Safe Source Discovery, Previews & Sidebar Management:** Detects connected cameras and phones, removable drives/SD cards with `DCIM` prioritised, OneDrive, Dropbox, Google Drive, iCloud Photos, pinned folders, and recent folders without downloading cloud-only placeholders during scan, and loads OneDrive cloud-only thumbnail previews automatically without downloading full files. Deduplicates redirected paths, disambiguates duplicate cloud labels cleanly, and adds a manage menu to pin folders, browse cloud drive roots, restore hidden sources, or clear recent folders.
- **RAW+JPEG Pairing & Saved Custom Folder/Filename Templates:** Pairs matching RAW and JPEG files into one card with Both / RAW only / JPEG only modes, puts single-layer presets (`YYYY_MM`, `YYYY_MM [Event]`, `YYYY-MM-DD [Event]`, Single Folder) first under **Folder Organisation**, supports case-insensitive `{YYYY}`, `{YY}`, `{MM}`, `{DD}`, `{MMM}`, and `{MMMM}` tokens, and lets you save and delete custom folder and filename presets.
- **Pre-Import Culling, Independent Review Highlight & Apply on Import:** Separates import checkmarks from review highlighting (with `Ctrl+Click` and `Shift+Click` range highlight), adds `Spacebar` Quick Preview, `Ctrl+,`/`Ctrl+.` lossless rotation, `0–5` star ratings, `Z`/`X` Pick and Reject shortcuts, right-click multi-item actions, collapsible **Apply on Import** and **More Options** sections, and background catalog ingest with a **View Imported Photos** completion banner.

### Improvements & Fixes

- **Safer MTP/PTP Camera Transfers & Disconnect Resume:** Streams camera files into a temporary sibling file with byte-size verification before moving them into place, retries once on transient read errors, removes partial temp files on failure, and shows an inline resume banner if a USB device disconnects mid-import.
- **Large Cloud Source Safety Banner:** When a scanned folder or cloud drive has more than 500 new items or over 10 GB selected, shows a non-blocking banner with a one-click **Select Last 30 Days Only** button.
- **Crisp Icons & Tooltip Contrast Across All 4 Themes:** Replaced Unicode emoji prefixes in the Sources sidebar with vector icons, added dedicated `Select None` and `Hide Imported` ribbon icons, switched the Sources manage button to a gear icon, and fixed black tooltip backgrounds on Windows 11 light themes.
- **Consistent Collapsible Chevrons:** Replaced mixed Unicode arrow characters with one crisp vector chevron across Batch People Tag, the Import grid and right pane, **Text in Photo (OCR)**, and the Fine Tune drawers (**Tone Curve**, **Colour Mixer (HSL)**, **Fine Shaping**), and softened the Fine Tune drawer headers into flat accordion rows.
- **Timeline Index Scrollbar Alignment on First Launch:** Fixed the right-edge year/group index being partially clipped behind the vertical scrollbar on initial launch before navigating away and back.
- **Faster Two-Phase MTP Scanning & Lazy Workspace Loading:** Prioritises `DCIM` folders first, skips eager thumbnail reads during scan, fetches visible thumbnails on demand across WPD/PTP camera keys, supports USB hot-plug detection while Import is open, and loads the Import Workspace only when opened.
- **Redrawn Aero Rotate Icons:** Redrew the Classic Aero **Rotate Left** and **Rotate Right** icons so they stay sharp at both small and large sizes across the app.
- **Search Bar Subject Chip & Date Popover Fixes:** Added a removable **Subject** chip to the Search bar when filtering via **Find → Subjects**, and fixed the **Find → Date taken** calendar popover reopening when clicked to close.
- **Per-Layout Detail Overlays in Tiles, Mosaic & Masonry:** **View → Show details** now keeps separate saved settings for **Grid** and **Tiles / Mosaic / Masonry** and stays in sync across both the Ribbon and right-click **View ▸** menu, the layout button updates to show **Grid / Tiles / Mosaic / Masonry layout**, and photo overlays wrap file details onto two compact lines over a higher, darker bottom gradient with softer checked borders in dark themes.
- **Exposure/Colour Menu & Large Map Cluster Crash Fixes:** Fixed crashes when opening **Edit → Exposure** or **Edit → Colour**, and fixed a database error when clicking large World Map clusters containing hundreds or thousands of photos.
- **Faster Import, 3D Cinematic & Colour Pop Opening:** Moved offline location lookup and folder collision checks off the UI thread when finishing large import scans, prevented redundant theme repaints when opening Import, and moved **3D Cinematic** depth preparation and **Colour Pop** subject detection to background workers so both workspaces open right away.
- **Smart `DCIM` Drive Scoping & Local Video Thumbnails:** Removable drives with a `DCIM` folder now open straight to `DCIM` to skip unrelated root files (with a right-click **Scan entire drive…** option when you want everything), and local videos now display Windows Shell frame thumbnails while keeping the video badge and falling back cleanly when no codec thumbnail is available.
- **Safer Upgrade Migration & Welcome Screen Fix:** Ensured existing libraries in `%LOCALAPPDATA%\PhotoGallery` still migrate cleanly even if the new folder already contains logs or an empty database, and fixed clipped welcome text on empty libraries.

<details>
<summary>Full Technical Changelog</summary>

- **Import History Ledger (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/db/import_history_ops.py`):**
  - Added idempotent `import_history` table and indexes (`idx_import_history_name_size`, `idx_import_history_size_date`).
  - Extracted `record_import_history_entry()` and `load_import_dedup_index()` into `src/db/import_history_ops.py` (`ImportHistoryRepoMixin`).
- **WPD MTP/PTP Transfer Hardening (`src/utils/wpd_mtp.py`):**
  - Added `MtpDisconnectedError` and `_is_disconnect_hresult()` for standard WPD unplug/offline HRESULTs.
  - Added `fetch_thumbnails: bool = True`, `DCIM`-first queue ordering, and `MtpDeviceSession.fetch_thumbnail()`.
  - Updated `MtpDeviceSession.copy_object_to_file()` with atomic temp-sibling staging, `os.replace()`, `capture_dt` mtime restoration, retry on transient non-disconnect errors, and guaranteed temp-file cleanup.
- **Pure-Python Import Engine (`src/core/import_engine.py`):**
  - Added strictly Qt-free, `cv2`-free models (`ImportSourceInfo` with `cloud_root` and `is_pinned`, `ImportCandidate`, `ImportPlanEntry`, `ImportTransferSummary`), `_real_path_key()`, `_disambiguate_duplicate_labels()`, `discover_import_sources(..., pinned_folders=..., hidden_source_ids=..., include_hidden=...)`, `classify_duplicate_status()`, `scan_folder_candidates()`, `pair_raw_jpeg_candidates()`, `FOLDER_TEMPLATE_PRESETS` (added `"ym"`, `"ym_event"`), case-insensitive `_TOKEN_RE` / `_substitute_tokens()` (`{YY}`, `{MMM}`, `{MMMM}`), `render_folder_template()`, `render_target_filename()`, `plan_import_destinations()`, `suggest_group_location_name()`, and `execute_import_plan()`.
- **Full-Window Import Workspace, Icons & Theme Fixes (`src/ui/import_workspace/`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/theme_tokens.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/secondary_view_factory.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/main_window.py`):**
  - Separated `_highlighted_ids` / `_highlight_anchor_id` from `cand.selected` in `ImportGridView`, added `Ctrl+Click` / `Shift+Click` range highlight, multi-item context menu, `Shift+Arrow` navigation, and `suggested_location` pre-fill in `_open_event_editor()`.
  - Updated `ImportSourcesPanel` with real `QIcon`s, gear manage menu (`import/pinned_folders`, `import/hidden_sources`, cloud root browsing), and right-click menus.
  - Updated `ImportDestinationPanel` with `"Folder Organisation:"`, single-layer-first preset ordering, saved custom folder/filename template persistence (`import/folder_template`, `import/filename_template`, `import/custom_folder_templates`, `import/custom_filename_templates`), flat accordion drawer headers, and sort-synced folder preview.
  - Updated `ImportWorkspaceView` with `btn_date_filter`, `btn_sort_order` (`import/sort_newest_first`), and the large-source safety banner (`> 500` new items / `> 10 GB`).
  - Added `"cloud"`, `"deselect_all"`, and `"hide_imported"` vector icons in `src/ui/wlpg_icons.py` and mapped `"cloud"` in `src/ui/icon_provider.py`.
  - Fixed Windows 11 black tooltip rendering in `src/ui/theme_tokens.py` by targeting `QLabel#qtooltip_label` explicitly, avoiding `QRollEffect` animation wrapper widgets via `_is_tooltip_label_widget()`, disabling `Qt.UIEffect.UI_AnimateTooltip`, and calling `setAutoFillBackground(True)` after `setStyleSheet()`.
  - Added lazy `ensure_import_workspace()`, `open_import_workspace()`, `close_import_workspace()` in `src/ui/secondary_view_factory.py` and `enter_import_zoom()` / `sync_import_zoom_slider()` in `src/ui/batch_people_zoom_helpers.py`.
- **Shared Vector Chevron Primitive, Import Banner Tones & Scrubber Alignment (`src/ui/theme_tokens.py`, `src/ui/batch_people_view.py`, `src/ui/import_workspace/`, `src/ui/right_dock_widgets.py`, `src/ui/right_tag_dock.py`, `src/ui/grid_view.py`):**
  - Added `draw_chevron()` and `@functools.lru_cache(maxsize=64)` `make_chevron_icon()` (`2×` DPR transparent `QPixmap`) in `src/ui/theme_tokens.py`.
  - Replaced Unicode `▶`/`▼`/`▸`/`▾` arrows with `draw_chevron()` / `make_chevron_icon()` in `_PersonGroupSectionWidget.btn_toggle`, `_ImportGridDelegate._paint_header()`, `ImportDestinationPanel` (`btn_apply_drawer`, `btn_more_options`), `_CollapsibleDrawer`, `_FineTuneGroup`, and `TagAndCaptionDock.btn_ocr_toggle`; softened `_CollapsibleDrawer.btn_toggle` QSS across `drawer_tone_curve`, `drawer_color_mixer`, and `dl_drawer_shaping`.
  - Added `tone` (`"info"`, `"success"`, `"warning"`) and `_style_banner()` to `ImportWorkspaceView._show_banner()` with compact `contentsMargins(12, 5, 12, 5)` so info notices use neutral `tok.bg_elevated` / `tok.border_subtle` styling instead of `tok.banner_info_bg`.
  - Fixed `ThumbnailGridView._sync_scrubber_rail()` to reserve vertical scrollbar width when `sb.isVisible() or max_scroll > 0` (matching `updateGeometries()`'s `14` px fallback) so the rail is not clipped by the scrollbar on first launch before `sb` is shown.
- **Cloud Thumbnails, Aero Icons, Import Polish & Presets (`src/utils/shell_thumbnail.py`, `src/ui/wlpg_icons.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/import_workspace/import_ingest.py`):**
  - Added `get_shell_thumbnail_bgra_status()` in `src/utils/shell_thumbnail.py` handling Windows Shell `IShellItemImageFactory` `WTS_E_EXTRACTIONPENDING` (`0x8004B205`) with non-hydrating retries for OneDrive cloud-only import previews.
  - Redrew `rotate_ccw` and `rotate_cw` vector icons in `src/ui/wlpg_icons.py` for crisp rendering at both small and large sizes.
  - Updated `import_panels.py` (`spec.name`, borderless `"Exists ✓"` / `"New folder"` preview status labels with tooltips, and GB formatting for large selections) and fixed `import_ingest.py` to apply custom presets via `get_user_preset_recipe()`.
- **Search Subject Chip, Date Popover & Layout Detail Sync (`src/ui/search_scope_bar.py`, `src/ui/date_heatmap_popover.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_detail_sync.py`, `src/ui/app_state_helper.py`):**
  - Added `subject_clear_requested` and removable `Subject:` chip rendering in `src/ui/search_scope_bar.py`.
  - Fixed **Find → Date taken** popover reopen-on-click in `src/ui/date_heatmap_popover.py` / `ribbon_toolbar.py` using `DelayedPopup` and an anchor-dismiss guard.
  - Split `RibbonToolbar` detail tracking into independent `_grid_visible_details` (persisted in `visible_details`) and `_photo_layout_visible_details` (persisted in `photo_layout_visible_details`, default empty) via `src/ui/ribbon_detail_sync.py` and `src/ui/app_state_helper.py`, keeping all 8 `Show details` buttons enabled across all layouts and switching active profiles automatically in `set_layout_mode()`. Removed the stale `_stashed_visible_details` clear in `ThumbnailGridView.set_layout_mode()` and synced `card_delegate.set_visible_details(self.ribbon.current_visible_details())` in `MainWindow._on_layout_mode_changed()`.
  - Updated `btn_layout_mosaic_drop` to display `"Grid\nlayout ▾"` / `"Tiles\nlayout ▾"` / `"Mosaic\nlayout ▾"` / `"Masonry\nlayout ▾"` in `RibbonToolbar.set_layout_mode()`, raised `chk_col1`/`chk_col2` spacing to `2 px`, and softened dark-theme `:checked` border contrast (`#2F5D99`) in `src/ui/ribbon_qss.py`.
  - Added `src/ui/grid_scrim_overlay.py` so `MediaCardDelegate` renders active details in `tiles`/`mosaic`/`masonry` as a rounded-clipped bottom `QLinearGradient` scrim overlay (`fade_headroom = 32`, alpha `0 → 165 → 225`, capped at `<= 55%` tile height) with shadowed white text, 2-line compact secondary metadata (`date_taken · size` and compact `WxH · date_modified`), interactive scrim star bar, duplicate `★N` suppression, and upward badge offset to prevent overlap.
- **Crash & GUI Freeze Fixes (`src/ui/main_window.py`, `src/db/repository.py`, `src/core/import_engine.py`, `src/ui/import_workspace/import_view.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/create_studio/`):**
  - Replaced legacy PyQt5 `.bits().setsize(...)` calls in `_on_exposure_menu_about_to_show()` and `_on_color_menu_about_to_show()` with PySide6-native `QImage.Format.Format_RGB888` + `bytes(qimg.constBits())` stride-aware NumPy conversion.
  - Replaced `> 500` `media_ids` / color-filter `IN (...)` clauses in `src/db/repository.py` with `m.id IN (SELECT CAST(value AS INTEGER) FROM json_each(?))`.
  - Added optional `existing_names` parameter to `render_target_filename()` and per-directory `os.scandir()` caching in `plan_import_destinations()` (`src/core/import_engine.py`); moved `suggest_group_location_name()` into `_ImportScanWorker.run()` and added `_applied_theme_name` early returns to `apply_theme_mode()` in `import_view.py` and `import_panels.py`.
  - Moved `prepare_3d_parallax_layers()` (`CinematicWorkspace`) and `estimate_subject_mask()` (`ColourPopWorkspace`) off `__init__()` onto retained background `QRunnable` workers delivering results via `Qt.ConnectionType.QueuedConnection` with closed-widget guards.
- **Import Workspace Pass 5 (`src/core/import_engine.py`, `src/ui/import_workspace/import_panels.py`, `src/ui/import_workspace/import_grid.py`, `src/ui/import_workspace/import_view.py`):**
  - Added optional `drive_root: Path | None = None` on `ImportSourceInfo`; `discover_import_sources()` scopes removable drives with `has_dcim=True` to `<drive>/DCIM` while keeping `drive_root` for the `"Scan entire drive (<drive>)…"` context menu action (`ImportSourcesPanel.scan_entire_drive_requested` -> `ImportWorkspaceView.scan_entire_drive()`).
  - Merged `"mtp"` and `"sd_card"` into an always-visible `"devices"` (`Devices & Drives`) section in `ImportSourcesPanel` (MTP listed before drives), showing a muted italic `"No cameras, phones, or drives connected"` placeholder when empty.
  - Added `btn_group_by` (`import/group_by`, default `"date"`) supporting `"date"`, `"month"`, `"folder"`, and `"none"` in `ImportWorkspaceView._rebuild_groups_and_refresh()`, forwarding non-date group event names into `plan_import_destinations()` via `item_id` mapping.
  - Added group-header right-click `QMenu` in `ImportGridView.mousePressEvent()` (`select_only_group()`, `set_group_checked()`, `expand_all_groups()`, `collapse_all_groups()`) and `scroll_to_item_id()`.
  - Updated `ImportDestinationPanel` to give `preview_scroll` `setMinimumHeight(150)` with stretch `1` (removing `setMaximumHeight(300)` and bottom `addStretch(1)`), middle-elide `Import To:` / backup paths via `QFontMetrics.elidedText(..., Qt.TextElideMode.ElideMiddle, ...)` on resize, render clickable 3-column `_PreviewFolderRow` entries (icon+path | `N items` | `Exists ✓` / `New`) with header folder count & `preview_folder_clicked` signal, and show `lbl_disk_space` via `shutil.disk_usage()` with `tok.danger` warning when `total_bytes > free_bytes`.
  - Updated `_LocalThumbWorker.run()` and `ImportGridView._schedule_visible_thumbnails()` to fetch local video thumbnails via `get_shell_thumbnail_bgra_status()` (retaining the `WTS_E_EXTRACTIONPENDING` retry path and `▶` badge overlay).
- **Migration, Welcome Overlay & Installer Packaging (`src/utils/paths.py`, `src/ui/welcome_overlay.py`, `photogallery.spec`):**
  - Updated `migrate_legacy_appdata_if_needed()` in `src/utils/paths.py` to merge legacy `%LOCALAPPDATA%\PhotoGallery` data even when the target folder already contains only `logs/` or an empty DB stub.
  - Fixed empty-library text centering/clipping in `src/ui/welcome_overlay.py` and updated `photogallery.spec` to bundle new `v0.40.0` modules cleanly.

</details>

---

## Essentials Photo Gallery v0.39.0

**Essentials Photo Gallery 0.39.0** adds **Gallery-mode Quick Adjustments & live hover previews**, an upgraded 15-look **Curated Film Looks** catalog with six new looks (**Grand Pastel**, **Kodak Gold 200**, **Classic Neg**, **Ilford HP5 B&W**, **Soft Editorial**, and **CineStill 800T**), reusable **Custom User Edit Presets**, Single Person View **Masonry** and **Face Crops** fixes, four-theme People Directory polish, larger secondary-view zoom, and Quick Access Toolbar updates.

### What's New

- **Gallery-Mode Quick Adjustments & Live Hover Previews:** Hid canvas-only tools (Crop, Spot fix, Markup, Fine tune, Depth & light) from the Edit ribbon in Grid View while keeping Auto adjust, Straighten, Colour, Exposure, Copy/Paste edits, Effects, and Revert to original accessible in place; hovering Effects, Exposure, Colour, or saved user presets previews changes live on up to 12 visible selected cached thumbnails without reading from disk, and applying or reverting quick edits stays in Grid View with untouched originals backed up for safe revert.
- **Curated Film Looks & Unified Catalog:** Unified the Ribbon **Effects** gallery and the Fine Tune **Look** dropdown onto one 15-look catalog—upgrading **Classic Chrome**, **Warm Portrait**, **Vivid Landscape**, **Matte Vintage**, **Acros B&W**, and **Cool Cinema** while adding **Classic Neg**, **Kodak Gold 200**, **Soft Editorial**, **Grand Pastel**, **CineStill 800T**, and **Ilford HP5 B&W**.
- **Custom User Edit Presets:** Save, rename, and delete your own reusable editing recipes right from Fine Tune → **Presets**, preview and apply them from the **My Presets** section of the Ribbon **Effects** menu (in both Single Image View and Gallery View), and preserve each photo's own crop, straighten, perspective, and selective points automatically.

### Improvements & Fixes

- **Single Person View Masonry & Face Crops Reliability:** Fixed blank thumbnails when scrolling midway through large **Masonry** or **Mosaic** galleries, refreshed visible thumbnails after the person header resizes, kept the **Full Photos** / **Face Crops** toggle synchronized with the grid when switching or refreshing a person, and cleared stale scaled thumbnail caches when toggling between modes or changing layouts.
- **Person Header Suggestion Counts & Live Sync:** Confirming or rejecting inline face suggestions in the person header now updates the photo grid, header photo count, and Left Navigation People counts together, displays the true total pending suggestion count (such as *Showing 8 of N suggestions*), and decodes cached face-crop thumbnails reliably.
- **Four-Theme People Directory & Merge Dialog Styling:** Styled the person header bar, inline suggestion cards, *View all suggestions…* link, sort dropdown, *Review Face Suggestions* button, unnamed-person context menu, and both **Merge People** confirmation dialogs across Light Aero, Light Modern, Dark Studio, and Dark Modern themes with matching dark title bars.
- **People Directory Responsiveness & Consistency:** Kept drag-to-merge responsive by recalculating merged face centroids in the background, aligned Named and Unnamed grid column spacing, cleaned up background database connections when loading the People directory, and made fallback avatar colors deterministic across restarts.
- **Larger Maximum Zoom in Timeline, People & Albums:** Raised the maximum zoom card size by 30% in the **Visual Timeline**, **People**, and **Albums** views so you can inspect larger covers and avatars with the zoom slider or `Ctrl+Wheel`.
- **Albums View & People View in Quick Access Toolbar Menus:** Added **Albums View** to the Quick Access Toolbar customize menu, linked the ribbon's **Albums** and **People** buttons to their built-in Quick Access Toolbar entries, and included **Albums View** and **People View** toggles in the Quick Access Toolbar right-click menu.
- **Gallery Quick-Edit & LUT Fixes:** Fixed Gallery **Auto Straighten** saving its detected angle, fixed Gallery **Auto Adjust** preserving every checked adjustment option, kept legacy look aliases in sync between the Ribbon and Fine Tune pane, and fixed missing `.cube` LUT file detection when reopening saved recipes.
- **Unified Settings & Local Data Storage:** Standardized settings and local app data under `EssentialsPhotoGallery` (`%LOCALAPPDATA%\EssentialsPhotoGallery`), automatically migrating existing data folders and preferences from earlier installs on first launch.
- **Change Time Taken Upgrades & Ribbon Height Fix:** Added day-first, WhatsApp, screenshot, and `FB_IMG` filename date parsing, a fixed `560 px` dialog width with a scrollable preview table (up to 500 rows), mode-accurate zero-match status text, full four-theme styling, and decoupled file modified-time-only updates; fixed a ribbon height gap when toggling layouts or removing the embedded scope bar.

<details>
<summary>Full Technical Changelog</summary>

- **Masonry / Mosaic Visibility & Face-Crop Sync (`src/ui/grid_view.py`, `src/ui/main_window.py`):**
  - Updated `ThumbnailGridView.visible_media_ids()` to ensure `_mosaic_raw` is computed before querying `visible_vrows_in_rect()`, and scaled `buf_px` with `max(cell_h, self._thumb_size)` in `"mosaic"` / `"masonry"` modes.
  - Connected `PersonHeaderBar.geometry_changed` to `_scroll_debounce.start` in `ThumbnailGridView.set_person_header_bar()`, cleared `card_delegate._scaled_pixmap_cache` and called `_emit_visible_range()` in `set_layout_mode()`, and checked missing `_face_crop_cache` entries in `paintEvent()`.
  - Added `MainWindow._prefetch_visible_thumbnails()`, cleared `card_delegate._scaled_pixmap_cache` in `_on_person_view_mode_changed()`, triggered `_prefetch_visible_thumbnails()` on view-mode and header-geometry changes, and passed `preserve_view_mode=True` in `invalidate_face_crop_ui()`.

- **`PersonHeaderBar` Signals, Counts & `ThemeTokens` Styling (`src/ui/person_header_bar.py`, `src/db/repository.py`):**
  - Added `suggestions_updated = Signal(int)` emitted on inline confirm/reject/confirm-all, and extracted `handle_person_suggestions_updated()` + `wire_person_header_signals()` in `src/ui/person_header_bar.py` to sync `MainWindow` navigation, grid, and `refresh_photo_count()`.
  - Emitted `view_mode_changed.emit("photos")` in `load_unnamed_person()` and `load_person(..., preserve_view_mode=False)`, preserving `"crops"` when `preserve_view_mode=True` for the same person.
  - Added `CatalogRepository.count_unconfirmed_suggestions_for_person()` to display true total pending counts and `"Showing X of N suggestions"` when `total > 8`.
  - Added `PersonHeaderBar.apply_theme_mode()` (delegating `set_dark_mode()` to it) using `get_theme_tokens()`, `button_qss()`, `scrollbar_qss()` on `strip_scroll`, and `tok.accent` / `tok.accent_hover` on `btn_review_all`; themed `_QuickFaceSuggestionCard` and `make_square_face_thumbnail(..., is_dark=...)`.
  - Set `setAutoDelete(False)` on `_FaceSuggestionCropWorker`, retained/released active workers via `_active_crop_workers` and `batch_finished`, connected signals with `Qt.ConnectionType.QueuedConnection`, stripped `PG64THMB` 8-byte headers in `_generate_face_crop_webp()`, and added `from collections.abc import Sequence`.

- **`PeopleDirectoryView` & `people_grid_canvas.py` Fixes (`src/ui/people_directory_view.py`, `src/ui/people_grid_canvas.py`):**
  - Styled `MergePeopleDialog` and `_MergeConfirmDialog` from `ThemeTokens` (`dialog_base_qss()`, `button_qss()`, `scrollbar_qss()`) and called `apply_windows_dark_titlebar()` in `showEvent()`.
  - Replaced the hardcoded `#FFFFFF` context menu stylesheet in `_UnnamedPersonCard.contextMenuEvent()` with `menu_stylesheet()`.
  - Styled `btn_review_suggestions` via `_apply_review_suggestions_style()` (`button_qss()`) and `cmb_sort` via `build_combobox_qss(tok.is_dark, compact=False)`.
  - Closed thread-local DB connections in `_NamedLoadWorker.run()` `finally:` and connected `sig.done` with `Qt.ConnectionType.QueuedConnection`.
  - Updated `_on_drag_merge_person()` to pass `recalculate_centroid=False` and call `_schedule_centroid_recalculation()`, aligned `_calc_cols()` spacing with `H_SPACING = 10`, and replaced `hash()` with `zlib.crc32(safe_name.encode("utf-8")) % 360` in `people_grid_canvas._initials_color()`.

- **Gallery-Mode Quick Adjustments & Hover Previews (`src/ui/grid_quick_edit_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/ribbon_widgets.py`, `src/ui/grid_view.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`):**
  - Updated `RibbonToolbar._set_edit_tab_mode()` to hide canvas-only controls (`btn_edit_crop`, `btn_edit_spot_fix`/`btn_edit_retouch`/`btn_edit_red_eye`, `btn_edit_markup`, `btn_edit_fine_tune`, `btn_edit_depth_light`) in Grid View, added `can_copy_edits` / `can_revert` flags to `set_edit_grid_selection_enabled()`, and forwarded `effect_preview_requested` / `effect_preview_cancelled` from `_RibbonEffectsGallery`.
  - Added `MediaCardDelegate._edit_preview_pixmaps` override and targeted `ThumbnailGridView.set_edit_preview_pixmaps()` / `clear_edit_preview_pixmaps()` repaints cleared automatically on hide or selection change.
  - Added `src/ui/grid_quick_edit_helper.py` with `GridQuickEditPreviewController` (zero-disk-I/O live preview on up to 12 visible selected cached cards), `apply_quick_edit_in_grid()` (background `QRunnable` with `Original Images` vault backup, recipe persistence, and EXIF/ICC preservation), `revert_selection_in_grid()`, `refresh_grid_edit_swatch_thumbnails()`, and `selection_can_copy_and_revert()`.

- **Secondary View Zoom Limits & QAT Menu Integration (`src/ui/timeline_view.py`, `src/ui/people_directory_view.py`, `src/ui/people_grid_canvas.py`, `src/ui/albums_view.py`, `src/ui/ribbon_qat_helpers.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`):**
  - Raised `MAX_CARD_SIZE` / `MAX_AVATAR_SIZE` by 30% and unified clamp bounds in `TimelineView` (`340` → `442`), `PeopleDirectoryView` / `VirtualizedPeopleGridCanvas` (`180` → `234`), and `AlbumsView` (`280` → `364`).
  - Added `src/ui/ribbon_qat_helpers.py` (`build_qat_action_map()`, `create_qat_albums_button()`, `create_qat_albums_action()`, `add_qat_view_actions_to_context_menu()`) to deduplicate QAT action-map lookups, add `btn_qat_albums` / `act_qat_albums` / `qat_albums_clicked` (wired to `MainWindow.open_albums_view()`), map `btn_view_albums` and `btn_view_people` in `_get_qat_key_for_widget()`, and expose `act_qat_albums` and `act_qat_people` directly in `_show_ribbon_context_menu()`.
  - Fixed the Ribbon height gap by setting `QSizePolicy.Fixed` vertically and calling `_sync_ribbon_height()` after initialization and scope-bar removal.

- **Unified Film Looks Catalog, Upgraded Grades & Edit Bug Fixes (`src/imaging/look_catalog.py`, `src/imaging/film_looks.py`, `src/imaging/opencv_engine.py`, `src/imaging/recipe_persistence.py`, `src/ui/grid_quick_edit_helper.py`, `src/ui/right_tag_dock.py`, `src/ui/ribbon_widgets.py`):**
  - Added pure-stdlib `src/imaging/look_catalog.py` (`LookSpec`, `LOOK_ALIASES`, `BUILTIN_LOOKS`, `canonical_look_id()`) with 15 canonical looks and legacy alias resolution (passing `cube:` / `preset:` / `lut:` prefixes through unchanged).
  - Extracted vectorized float32 NumPy/OpenCV film look math into `src/imaging/film_looks.py` (`apply_builtin_film_look()`), upgrading `classic_chrome`, `warm_portrait`, `vivid_landscape`, `matte_vintage`, `fine_art_bw`, and `cool_cinema` (deep black anchoring, skin-protected LAB vibrance, selective cyan sky shift) and adding `kodak_gold`, `classic_neg`, `ilford_hp5` (with deterministic grain via `_apply_film_grain`), `soft_editorial`, `cinestill_800t`, and `grand_pastel`; delegated `opencv_engine._apply_effect_grade()` to `film_looks`.
  - Fixed `grid_quick_edit_helper._process_single_photo()` to write `recipe.straighten_deg` (instead of `straighten_angle`) for `auto_straighten` and copy all 15 `analyze_auto_adjust()` fields for `auto_adjust`.
  - Updated `recipe_persistence.deserialize_recipe_envelope()` to check both `"cube:"` and legacy `"lut:"` prefixes for missing `.cube` LUT files.
  - Drove both `TagAndCaptionDock.cmb_look_profile`, `_RibbonEffectsGallery._effects_data`, and single-viewer (`src/ui/media_viewer.py`) look thumbnail generation from the unified 15-look `BUILTIN_LOOKS` catalog and normalized look IDs via `canonical_look_id()` in `sync_recipe()` and `set_active_effect()`.

- **Custom User Edit Presets (`src/core/edit_presets.py`, `src/ui/edit_presets_ui.py`, `src/ui/right_tag_dock.py`, `src/ui/ribbon_widgets.py`, `src/ui/grid_quick_edit_helper.py`, `src/ui/secondary_view_factory.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window.py`):**
  - Added Qt-free, `cv2`-free `src/core/edit_presets.py` persisting `UserEditPreset` records atomically to `<get_app_data_dir()>/edit_presets.json` with `sanitize_recipe_for_preset()` (stripping `crop_rect`, `straighten_deg`, `straighten_ai_fill`, `perspective_v`/`h`, `flip_h`/`v`, `selective_points`, and `region_edits[*]["mask_strokes"]`), `apply_preset_to_recipe()`, and CRUD helpers.
  - Extracted `ThemeTokens`-styled `PresetNameDialog` (using `button_qss("primary" / "secondary", ...)`), overwrite/delete confirmations, `refresh_user_presets_in_ui()`, `handle_save_user_preset()`, `apply_user_preset_to_viewer()`, and `preview_user_preset_in_viewer()` into `src/ui/edit_presets_ui.py` using `apply_windows_dark_titlebar()`.
  - Added `Save…` (`btn_save_user_preset`) and `⋯` (`btn_manage_user_presets`) controls plus `set_user_presets()` and custom preset signals to `TagAndCaptionDock`; added a themed **My Presets** section with live preview thumbnails to `_RibbonEffectsGallery._show_all_effects_menu()`.
  - Extended `GridQuickEditPreviewController.preview_effect()` and `_process_single_photo()` to support `"preset:<id>"` hover preview and in-place Gallery apply with original backups; wired lazy preset loading on Edit tab / Fine Tune entry and undoable viewer application + hover preview.

- **Unified Branding, Settings & Local Data Migration (`src/utils/paths.py`, `src/ui/app_state_helper.py`, `main.py`, `src/ui/options_dialog.py`, `installer.iss`, `README.md`):**
  - Updated canonical AppData directory resolution to `%LOCALAPPDATA%\EssentialsPhotoGallery` (`APP_DATA_DIR_NAME`) and added strictly Qt-free `migrate_legacy_appdata_if_needed()` (atomic `os.rename()` with graceful `OSError` fallback) plus `rewrite_legacy_appdata_prefix()` in `src/utils/paths.py`.
  - Added `get_app_settings()` returning `QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")` and `migrate_legacy_qsettings_if_needed()` (sentinel `migration/settings_v1_migrated`, non-destructive copy from legacy `("PhotoGallery64", "PhotoGallery64")` and `("EssentialsPhotoGallery", "MainWindow")` stores, custom DB path prefix rewrite) in `src/ui/app_state_helper.py`, skipped automatically when `PYTEST_CURRENT_TEST` is set.
  - Replaced legacy `QSettings("PhotoGallery64", "PhotoGallery64")`, `QSettings("EssentialsPhotoGallery", "MainWindow")`, `QSettings("PhotoGallery64", "ImportWizard")`, `PhotoGallery` model path, and `PhotoGallery64/1.0` User-Agent references across `src/` and `main.py`; updated `main.py` to set `organizationName="EssentialsPhotoGallery"` and `applicationName="Essentials Photo Gallery"`, and updated `run_fresh_start_extra_cleanup()` to clear both new and legacy `QSettings` stores.
  - Updated `installer.iss` (keeping `AppId` unchanged) and `README.md` to use `{localappdata}\EssentialsPhotoGallery` with optional uninstall cleanup for legacy `{localappdata}\PhotoGallery`.

- **Change Time Taken Upgrades (`src/core/date_repair.py`, `src/ui/change_time_dialog.py`, `src/workers/xmp_sync_worker.py`):**
  - Expanded filename date parsing for day-first, WhatsApp, screenshot, and `FB_IMG` patterns, locked `ChangeTimeTakenDialog` to a fixed `560 px` width with a scrollable preview table (up to 500 rows) and mode-accurate zero-match status text, applied four-theme styling, and decoupled mtime-only file timestamp updates.

</details>

---

## Essentials Photo Gallery v0.38.0

**Essentials Photo Gallery 0.38.0** introduces a photo-first **Duplicate & Burst Finder** overhaul with virtualized Side-by-Side and Grid views, a **redesigned Smart Album Builder** with rolling relative dates and per-album view defaults, **Office-style collapsed-ribbon flyouts**, **consistent Date Taken filtering** for undated files, and **USB camera (MTP/PTP) import** fixes.

### What's New

- **Redesigned Smart Album Builder:** Refreshed the Smart Album dialog across all four themes with a compact layout, a segmented **All rules (AND)** / **Any rule (OR)** match toggle, inline **AND** / **OR** connectors between rules, categorized rule fields, rolling relative date presets (such as *Today*, *Last 7 days*, *Last 30 days*, and *This year*) alongside calendar date pickers, new **Album** and **Date modified** rules, lens and album autocomplete, and optional per-album **Sort by**, **Order**, and **Group by** defaults when opening a Smart Album.

### Improvements & Fixes

- **Photo-First Duplicate & Burst Finder Overhaul:** Streamlined the **Duplicates** Ribbon with a **Scope** selector, combined **Scan Now / Stop Scan** button, **Side-by-Side** and **Grid** mode toggles, filter-scoped **Auto-Select**, and **Move Selected…** / **Delete Selected** actions; added a searchable **Choose Folder or Album** dialog and a welcoming pre-scan card; rebuilt **Side-by-Side** mode with a virtualized group list, storage savings bar, per-photo metadata headers with safe default-unchecked checkboxes and direct single-item Recycle Bin delete, synchronized mouse-wheel zoom and drag pan, inline video play/stop/replay controls, and keyboard triage (`1`/`2`, `C`, `U`, `Enter`, `Up`/`Down`); and sped up **Grid** mode with smooth virtualized scrolling and viewport-only thumbnail loading (no batch loading or scan flicker).

- **Consistent Date Taken Filtering for Undated Files:** Clicking a year or month in the **Date taken** sidebar, calendar heatmap, or Visual Timeline now shows the same undated photos and screenshots that appear under that date in the Gallery grid, while keeping the **Missing capture date** repair filter focused on files without an embedded capture date.
- **Geotag Undo, Face Outlier Review, Thumbnail Cleanup & Private Folder Isolation Fixes:** Fixed undoing geotag edits on the map, restored face-tag outlier detection for people with 10 or more confirmed photos, made thumbnail orientation cleanup safe when the library path contains apostrophes, ensured removing folders with over 1,000 items cleans up cached thumbnails reliably, and prevented locked Private Folders from appearing in map bounds, map clusters, map year filters, album covers, or Favourites/Picked/Rejected counts.
- **USB Camera (MTP/PTP) Discovery & Import Dialog Hardening:** Fixed USB camera photo and video discovery returning zero items, read camera capture timestamps accurately from PTP devices, stopped auto-scanning fixed system drives without a `DCIM` folder, made switching import sources or closing the dialog cancel active scans cleanly, and styled the Import dialog across all four themes with matching dark title bars.
- **Collapsed Ribbon Flyout & Height Fixes:** Fixed the title-bar height jump and leftover bottom strip when minimizing the ribbon; single-clicking a collapsed tab now opens a themed floating flyout on top of your photos and fades away when clicking outside, while double-clicking restores the ribbon permanently.

<details>
<summary>Full Technical Changelog</summary>

- **Repository Bugfixes, Cloud Guards & Private Folder Isolation (`src/db/repository.py`):**
  - Added missing `import sqlite3`, fixed the missing `f`-string prefix in `CatalogRepository.restore_geotag_map()`, updated `CatalogRepository.get_face_tag_outliers()` to score `(K, 512)` multi-era sub-centroids via `deserialize_embedding(..., allow_multi=True)`, chunked `IN (...)` deletes/updates in `remove_folder_tree()` and `prune_expired_backups()` with `_iter_id_chunks(..., 900)`, fixed `exclude_folder_from_catalog()` thumbnail cleanup to check `engine.thumbnails_path` under `thumb_write_lock`, and parameterized `ATTACH DATABASE ? AS cat_db;` with `finally:` `DETACH DATABASE cat_db;` in `ThumbnailRepository.purge_mismatched_orientation_thumbnails()`.
  - Added `is_cloud_only_file()` guards in `extract_face_crop_blob()` and `reparse_and_heal_face_regions_from_files()`, passed `orientation=int(...["orientation"] or 1)` to `extract_face_crop_blob()` in `backfill_missing_people_thumbnails()` and `update_face_rect()`, changed `COALESCE(scan_ocr, 1)` to `COALESCE(scan_ocr, 0)` in `apply_folder_policy_to_subfolders()` and `reset_ocr_scan_flags()`, applied `self._private_folder_clause("f")` in `get_geotag_bounds()`, `get_geotagged_years()`, `get_favourite_and_flag_counts()`, `get_album_preview_media_ids()`, `get_album_cover_candidates()`, `get_smart_album_cover_candidates()`, `query_map_clusters()`, `query_map_overview_cells()`, and `query_map_cluster_media_ids()`, standardized `RAW_EXTENSIONS` usage, and removed duplicate/dead `CatalogRepository` and `ThumbnailRepository` methods.

- **Effective Date Query & Index Alignment (`src/db/repository.py`, `src/db/timeline_queries.py`):**
  - Updated `CatalogRepository.query_media_records()` (`date_from`/`date_to`, `dates`, `date_year`/`date_month`/`date_day`, and smart-rule `on_this_day`/`year`/`month`/`date_taken` clauses), `CatalogRepository.get_date_tree_counts()`, and `src/db/timeline_queries.py` (`_visibility_where()`, `build_any_year_month_clause()`, `get_timeline_cover_candidates()`) to use `COALESCE(m.date_taken, m.mtime, 0)` matching `idx_media_effective_date`.
  - Kept `date_audit_filter == "missing_date_taken"` strictly checking `(m.date_taken IS NULL OR m.date_taken = 0)`.

- **Smart Album Dialog Overhaul, Relative Dates & View Defaults (`src/ui/smart_album_dialog.py`, `src/db/hybrid_sql_filters.py`, `src/db/repository.py`, `src/ui/main_window.py`, `src/ui/main_window_albums.py`):**
  - Styled `SmartAlbumDialog` with `ThemeTokens`, `dialog_base_qss()`, `build_combobox_qss()`, `scrollbar_qss()`, and `apply_windows_dark_titlebar()`, added `SmartAlbumDefaultsCard` (`sort_by_combo`, `sort_order_combo`, `group_by_combo`), segmented `All rules (AND)` / `Any rule (OR)` toggle, `_RuleConnectorWidget` inline `AND`/`OR` pills, categorized `SMART_FIELD_SPECS` headers, `120 ms` debounced live preview, and `get_person_names()` / `get_albums_with_counts()` / `query_lens_counts()` autocomplete loading.
  - Added `compile_smart_date_rule()` and `compile_smart_album_rule()` in `src/db/hybrid_sql_filters.py` supporting `in_relative` presets and `QDateEdit` pickers for `date_taken` and `date_modified`, plus `album` membership rules (`in_album`, `not_in_album`, `is_not_empty`, `is_empty`).
  - Added `apply_smart_album_view_defaults()` in `src/ui/main_window_albums.py` wired into `MainWindow._on_nav_filter_changed()` to apply non-null per-album `sort_by`, `sort_order`, and `group_by` defaults on single Smart Album activation.

- **Photo-First Duplicate Finder & Side-by-Side Overhaul (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/duplicate_finder_focus.py`, `src/ui/duplicate_finder_widgets.py`):**
  - Updated `RibbonToolbar._build_duplicates_tab()` and `update_duplicates_state()` with `btn_dup_scope` (`dup_open_scope_menu`, `96 px` width), combined `Scan Now` / `Stop Scan` `btn_dup_scan`, exclusive `QButtonGroup` `Side-by-Side` (`btn_dup_mode_focus`) / `Grid` (`btn_dup_mode_all`), hidden `btn_dup_compare`, `Auto-Select:` (`btn_dup_autopick` `"Select Duplicates"` with `Keep …` rules and `Clear Selection`), `Move\nSelected…`, `Delete\nSelected`, and `ThemeTokens`-styled labels across all four themes.
  - Built `DuplicateGridView` (`src/ui/duplicate_finder_grid.py`) as a virtualized `QListView` + `_DupGridModel` + `_DupGridDelegate` replacing the widget-based `QScrollArea` Grid feed, with packed cluster rows, collapsible `group_by` sections, bounded scaled-pixmap caching, hit-tested checkboxes/trash/Compare/Clean controls, scroll-preserving live scan updates, and viewport-only `get_webp_blobs_batch` + 2-thread `_GridThumbDecodeWorker` loading.
  - Rebuilt `DuplicateFocusStage` with `_FocusGroupListModel` + `_FocusGroupListView` + `_FocusGroupDelegate` (`62 px` rows, status dots, `N selected` or `N photos`), `_StorageSavingsCard` (`0 B selected` when empty), per-pane 2-line metadata headers with `Best` chip, `chk_select` (`QCheckBox`), and `btn_delete_single`, synchronized zoom/pan (`set_sync_zoom()`), clean `cv2.VideoCapture` frame decode + lazy `QtMultimedia` inline playback with `btn_video_header` (`▶ Play` / `■ Stop`) and `EndOfMedia` auto-reset, `_FocusThumbDecodeWorker` async backfill, and `chk_select` + `btn_recycle_single` + `>= 9 pt` header typography on `_ImageComparisonCard` / `DupGroupCluster`.

- **WPD MTP/PTP Camera Discovery & Import Dialog Hardening (`src/utils/wpd_mtp.py`, `src/ui/import_dialog.py`):**
  - Fixed `_get_values_guid()` COM vtable index (`22` → `28` `GetGuidValue` on `IPortableDeviceValues`), added `WPD_OBJECT_DATE_AUTHORED` (`pid=17`) and PTP ISO-basic timestamp parsing (`%Y%m%dT%H%M%S.%f`, `%Y%m%dT%H%M%S`, `%Y-%m-%d %H:%M:%S`) to `_parse_propvariant_datetime()`, and enabled container traversal when `ctype is None` and the object has no file extension.
  - Filtered `detect_available_sources()` on Windows using `GetDriveTypeW()` (`DRIVE_REMOVABLE == 2` or `has_dcim`), logged `enumerate_mtp_devices()` failures via `logger.warning()`, added `_scan_generation` / `threading.Event` cancellation, `setAutoDelete(False)` + `QueuedConnection` + `RuntimeError` signal guards in `_BackgroundScanner` / `SafeCopyWorker`, and styled `ImportMediaDialog`, `_DateGroupCard`, and `_ThumbnailItemWidget` with `ThemeTokens`, `dialog_base_qss()`, `scrollbar_qss()`, and `apply_windows_dark_titlebar()`.
- **Collapsed Ribbon Flyout, Height & Triage Polish (`src/ui/ribbon_flyout.py`, `src/ui/ribbon_toolbar.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/main_window.py`):**
  - Added `RibbonFlyoutController` in `src/ui/ribbon_flyout.py` with full `RibbonToolbar` stylesheet mirroring across all 4 themes for single-click collapsed-tab floating flyouts (fade-out on outside click; permanent restore on double-click), and fixed `RibbonToolbar.minimumSizeHint()` / `_collapsed_tab_height()` to eliminate title-bar height jumps and leftover bottom strips when minimized.
  - Added `DuplicateFinderView.stop_scan(refresh=False)`, in-place `_apply_rule_to_all_groups()`, and deferred watcher queries in `MainWindow._flush_folder_watcher_delta()`.

</details>

---

## Essentials Photo Gallery v0.37.0

**Essentials Photo Gallery 0.37.0** delivers a comprehensive overhaul of every major view and workspace across the app — **Compare / Light Table**, **World Map**, **Albums**, **People**, **Visual Timeline**, **Find Duplicates & Bursts**, **Single Image View**, **Create Studio**, **Batch People Tag**, and shared dialogs — bringing unified four-theme styling, consistent zoom controls, faster background loading, coalesced Picasa auto-import, and broad OneDrive cloud-file protection.

### What's New

- **Compare / Light Table Overhaul:** Added a live mini RGB histogram per pane, a virtualized drag-to-pane filmstrip with inline rating badges, Solo mode (`1`–`4` or `Return`) and drag-to-swap panes, smart 3-Up and 2×2 Quad auto-pull, camera-EVF autofocus brackets (`A`), and a neutral dark studio backdrop with a shared info strip.
- **Dark World Map & Left-Nav Map Scoping:** Added a Dark map style matching Dark Studio and Dark Modern themes alongside dark-themed popups and controls, live Left Navigation scoping while keeping the map open, a cluster popup **Zoom in** button, and smoother continuous panning with a low-res underlay and pole clamping.
- **Boxless Fanned Albums View & Built-in Smart Cards:** Redesigned **Albums** with boxless fanned 3-photo stacks, built-in **Favourites**, **Picked**, and **Rejected** Smart Album cards, a status-bar Zoom Slider and `Ctrl+Wheel` resizing, and asynchronous thumbnail loading.
- **People & Visual Timeline Zoom Controls:** Added status-bar Zoom Sliders and `Ctrl+Wheel` scaling across Named and Unnamed cards in **People** and year/month cards in **Visual Timeline**, plus clickable `+N` suggestion badges in **People** and `‹` / `›` year stepping in **Visual Timeline**.
- **Multi-Column Duplicate & Burst Clusters:** Redesigned **Find Duplicates & Bursts** with compact, wrapping group clusters, a slim 30 px header per group, a clear green `Keep` vs. dimmed `Remove` hierarchy, and inline highlights for differing folders, filenames, resolutions, and file sizes.
- **Collapsible Scan Scope Drawer & Card Zoom:** Added a **Scope** toggle button to collapse or expand the left folder/album tree in **Find Duplicates & Bursts**, kept nested subfolders collapsed by default, and wired the status-bar zoom slider and `Ctrl+Wheel` to resize duplicate cards smoothly.
- **EVF Corner-Bracket AF Overlay in Single Image View:** Pressing `A` in Single Image View now draws crisp camera-EVF corner brackets with a dark outer halo (green for focused points, amber for unfocused), matching Compare View.
- **Ranked People Suggestions in Tag Someone:** Typing in Single Image View's **Tag someone** popup now ranks exact, prefix, and word-boundary matches and most-tagged people first.
- **Coalesced Picasa Auto-Import & Default Policy:** Newly discovered Picasa folders are now grouped into a single summary prompt instead of repeated folder-by-folder popups, with **Import All**, **Review Folders…**, **Not Now**, a **Remember this choice** option, and a persistent **When Picasa metadata is found** setting (`Ask once`, `Import automatically`, or `Manual only`) in **Options → Import**.

### Improvements & Fixes

- **Compare View Speed, Shortcuts & Safe Delete:** Moved Compare image decoding and overlays off the UI thread with OneDrive cloud-file protection, decluttered pane chrome, and unified shortcuts and Recycle Bin delete behavior.
- **World Map Accuracy & Status Counts:** Fixed **View area in grid** filtering and status bar counts in World Map View.
- **Reliable Albums View Clicks, In-Place Refresh & Rename Fixes:** Kept existing album cards in place when refreshing unchanged album lists, fixed repeat clicks on an already-selected album so they always open Gallery Grid, and fixed album rename and dark-mode Smart Album dialog preview styling.
- **People View Portraits, Counts & Autocomplete:** Sharpened zoomed person portraits with subtle circular rings, fixed header and status bar counts, and wired ranked people autocomplete into unnamed cluster naming.
- **Visual Timeline Legend, Covers & Title Sync:** Fixed the 365-day heatmap legend, made **Year in Review** subtler, updated monthly cover cycling in place, and synced the status bar and window title when stepping between years and months.
- **Full Dark & Light Theme Support in Duplicate Finder:** Styled the entire **Find Duplicates & Bursts** workspace, group clusters, comparison cards, scrollbars, and cleanup confirmation dialog across Light Aero, Light Modern, Dark Studio, and Dark Modern themes, and hid redundant banner and footer controls in Ribbon mode.
- **Dark-Theme Tag Someone, Face-Box & Floating Toolbars:** Styled the **Tag someone** popup, person rows, search box, scrollbar, **Adjust face box** toolbar, and floating Crop / Spot Fix toolbars across Light Aero, Light Modern, Dark Studio, and Dark Modern themes.
- **Consistent Video Seek-Bar Styling:** Preserved styled seek and volume slider tracks and handles on the video transport bar when switching between light and dark themes.
- **Faster Region-Mask Previewing & Editing Fixes:** Fixed region-mask overlay caching during slider drags, fixed custom crop aspect ratio entry, ensured 3D relight gizmo toggles and syncs repaint the viewport, guarded background RAW demosaicing and AI Expand against closing the viewer mid-operation, and prevented date-stamp EXIF and RAW upgrades from downloading cloud-only OneDrive placeholders.
- **Create Studio Bottom Tray Height & Wheel Scrolling:** Auto-sized the bottom tray in Panorama, Photo Fuse, Colour Pop, and 3D Cinematic so thumbnail cards and labels are no longer clipped, and added mouse-wheel horizontal scrolling to the Panorama and Photo Fuse strips.
- **Create Studio Inspector Clipping & Themed Scrollbars:** Styled all Create Studio inspector panels, lists, and tray scrollbars across all four themes, and prevented long dropdown options in Panorama and 3D Cinematic from clipping inspector labels.
- **Smoother 3D Cinematic, Collage, Photo Fuse & Panorama Polish:** Debounced the 3D Cinematic Motion Amplitude slider for smoother dragging, fixed the Collage custom background wheel icon in dark themes, stopped pending Collage preview timers on close, let clicking empty canvas dismiss the Photo Fuse candidate popup (raising the burst limit to 8 shots), and sped up Panorama strip thumbnails while skipping cloud-only OneDrive files.
- **Unified Dark-Theme Styling & Dark Title Bars Across Dialogs:** Styled **Export / Resize**, **Tag Merge**, **About**, **Update Available**, **Save Changes**, **First-Run Setup**, **Paste Adjustments**, and database move progress dialogs consistently across all four themes with matching dark title bars and themed scrollbars.
- **Non-Blocking Database Integrity Checks & Updated Save Copy:** Moved **Options** catalog and thumbnail integrity checks onto a background worker so the dialog stays responsive, guarded **Export / Resize** against triggering OneDrive cloud-only downloads, safely stopped background threads when closing dialogs, and updated **Save Changes** backup copy to reflect your active originals storage setting.
- **Batch People Tag Fixes, Dark-Theme Polish & Upright Previews:** Fixed Outlier and Missing Face Box hover and right-click actions in **Batch People Tag**, made `Space` face previews display portrait photos upright while skipping cloud-only OneDrive downloads and resizing smoothly, styled the **Review Outliers** filter bar and unnamed-cluster name inputs across all four themes (with ranked people autocomplete), prevented invisible corner buttons on already-tagged cards, and sharpened zoomed face thumbnails.
- **Slideshow, Crop Rotation, Markup & Ribbon Polish:** Formatted Polaroid slideshow dates as readable dates, protected slideshows from downloading cloud-only OneDrive files while lowering idle CPU usage in static mode or when paused, smoothed crop rotation across the left-edge angle seam, preserved Markup text background opacity and dark-themed the Shapes menu, and removed duplicate dropdown arrows and missing hover rounding on Light and Dark Modern ribbon buttons.
- **Print Pictures, Tag Manager, GPS Matcher & Date Popover Polish:** Fixed **Print Pictures** so portrait photos preview and print upright, custom `4 × 6`, `5 × 7`, and `8 × 10` paper sizes apply to the printer, and cloud-only OneDrive files are skipped cleanly; styled **Print Pictures**, **Manage Tags**, **Match Locations from Timed Photos**, and the **Date taken** calendar popover across all four themes with dark title bars, readable shortcut and match-confidence colors, and OneDrive cloud-file guards on GPS preview loading.

<details>
<summary>Full Technical Changelog</summary>

- **Compare / Light Table Overhaul (`src/ui/compare_view.py`, `src/ui/compare_widgets.py`):**
  - Extracted async decode/overlay workers, EVF AF bracket & mini RGB histogram painters, and virtualized `CompareFilmstripBar` into `src/ui/compare_widgets.py`.
  - Added Solo mode (`1`–`4` / `Return`), drag-to-swap panes, smart 3-Up and 2×2 Quad auto-pull, `is_cloud_only_stat()` OneDrive guards, neutral dark backdrop, shared info strip, and unified shortcuts/Recycle Bin delete.
- **World Map Overhaul (`src/ui/map_view.py`, `resources/leaflet/`):**
  - Added Dark map style + 4-theme popups/controls, Left Navigation scoping while keeping `WorldMapView` open, cluster popup **Zoom in**, low-res underlay & pole clamping for continuous panning, and fixed **View area in grid** + status bar counts.
- **Albums View Overhaul (`src/ui/albums_view.py`, `src/ui/main_window.py`, `src/ui/main_window_albums.py`):**
  - Redesigned `_AlbumStackCard` with boxless fanned 3-photo stacks, built-in `favourites`/`picked`/`rejected` cards, `MIN_CARD_SIZE`/`MAX_CARD_SIZE` Zoom Slider + `Ctrl+Wheel`, async `_AlbumsDataWorker` + `AlbumCoverBackfillWorker`, `WA_TransparentForMouseEvents` on card labels, in-place `_on_data_ready()` card updates, and guaranteed `show_grid_view()` + `rebuild_and_run_query()` on repeat album clicks.
- **People & Visual Timeline Overhaul (`src/ui/people_directory_view.py`, `src/ui/people_grid_canvas.py`, `src/ui/timeline_view.py`):**
  - Added Zoom Slider & `Ctrl+Wheel` across People (Named & Unnamed) and Visual Timeline (Years & Months), clickable `+N` suggestion badges, sharper zoomed portraits with subtle rings, `RankedPeopleCompleter` on unnamed clusters, `‹` / `›` year stepping, subtler **Year in Review** link, fixed 365-day heatmap legend, in-place cover cycling, and accurate header/status/window-title counts.
- **Duplicate Finder Overhaul (`src/ui/duplicate_finder_widgets.py`, `src/ui/duplicate_finder_dialog.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/secondary_view_factory.py`, `src/ui/main_window.py`):**
  - Extracted `_FlowLayout`, `_ImageComparisonCard`, `DupGroupCluster`, and `_WLPGSectionHeader` into `src/ui/duplicate_finder_widgets.py`; removed dead `_GroupListCard`, `_make_metric_row`, `_make_metric_row_with_label`, and `_render_group_cards`.
  - Added `apply_theme_mode()` across `DuplicateFinderView`, `DuplicateFinderDialog`, `DupGroupCluster`, `_ImageComparisonCard`, and `_WLPGSectionHeader` using `get_theme_tokens()` + `scrollbar_qss()`, and wired `MainWindow.show_duplicate_finder_view()` and `ensure_duplicate_finder_view()` to sync `current_theme`.
  - Added `btn_scope_toggle` (`QSettings("ui/dup_scope_visible")`), kept nested subfolders collapsed in `_populate_scope_tree()`, added `MIN_CARD_SIZE`/`MAX_CARD_SIZE`/`DEFAULT_CARD_SIZE`/`card_size()`/`set_card_size()`/`card_size_changed` + `enter_duplicates_zoom()`/`sync_duplicates_zoom_slider()`, batch-fetched WebP blobs per feed batch, guarded disk reads with `is_cloud_only_stat()`, and closed thread DB connections in `_DuplicateScanWorker.run()` `finally:`.

- **Single Image View Polish (`src/ui/media_viewer.py`, `src/ui/media_viewer_theme.py`):**
  - Fixed `_apply_region_mask_overlay()` proxy lookup (`scrub_proxy_rgb` / `display_proxy_rgb` instead of nonexistent `preview_proxy_rgb`), replaced `self.view` with `self.graphics_view` in `set_virtual_light_gizmos_visible()`, `_clear_virtual_light_gizmos()`, and `_sync_virtual_light_gizmos()`, fixed `set_crop_custom_ratio()` to call `_on_crop_custom_text_edited()`, guarded `_upgrade_raw_to_full_demosaic_async()` and `_AiExpandWorker` (`QueuedConnection` + `RuntimeError` guards) against widget destruction, added `is_cloud_only_stat()` OneDrive guards in `resolve_markup_stamp_text()` and `_upgrade_raw_to_full_demosaic_async()`, and deduplicated `red_eye_toolbar` in `_position_floating_toolbars()`.
  - Extracted `face_adjust_toolbar_qss()`, `person_popup_row_qss()`, `tag_someone_popup_qss()`, `video_transport_qss()`, `floating_toolbar_qss()`, and `build_af_bracket_path()` into `src/ui/media_viewer_theme.py`; wired `apply_theme_mode()` across `_FaceAdjustToolbar`, `_PersonPopupRowButton`, `_TagSomeonePopup`, floating Crop/Retouch toolbars, and `SingleMediaViewer` via `ThemeTokens` + `scrollbar_qss()` while preserving `QSlider` groove/sub-page/handle styling on `video_transport`.
  - Upgraded `SingleMediaViewer._refresh_af_overlay()` to draw L-shaped EVF corner-bracket `QGraphicsPathItem`s with a dark outer halo, and updated `_TagSomeonePopup._rebuild_rows()` to rank people via `rank_people_dicts()`.
- **Create Studio & Bottom Tray Polish (`src/ui/bottom_filmstrip_dock.py`, `src/ui/create_studio/`):**
  - Updated `BottomFilmstripDock.set_tray_widget()` to compute target dock height from `widget.sizeHint().height()` + header/margins/scrollbar allowance (clamped to `[128, 176]`, `minimumHeight(124)` / `maximumHeight(184)`) and call `mw.resizeDocks()`, restoring filmstrip bounds in `set_filmstrip_mode()`.
  - Added `_HorizontalWheelScrollArea` and `configure_studio_combobox()` (`AdjustToMinimumContentsLengthWithIcon`) in `src/ui/create_studio/shared_widgets.py`, appended `scrollbar_qss()` to `build_studio_panel_qss()`, and applied them across `PanoramaWorkspace`, `PhotoFuseWorkspace`, and `CinematicWorkspace`.
  - Fixed `CollageWorkspace` `_theme_mode` → `_theme_name` references for `btn_bg_color` and added `cleanup()` to stop `_hq_preview_timer`; updated `PanoramaWorkspace._populate_frame_strip()` to use scaled `QImageReader` (`112×64`) guarded by `is_cloud_only_stat()` with elided filenames (`112×84` cards); updated `PhotoFuseWorkspace` to dismiss `candidate_popover` on empty canvas click, compact `_base_buttons` (`84×80`), and raise the shot cap to `8`; debounced `CinematicWorkspace._on_intensity_changed()` (`90 ms` single-shot `QTimer`) and used `Qt.ConnectionType.QueuedConnection` for `_worker.progress` / `_worker.finished`.
- **Coalesced Picasa Auto-Import & Modal Dialog Polish (`src/ui/picasa_auto_prompt.py`, `src/ui/dialogs.py`):**
  - Updated `PicasaAutoPromptController` with a `1200 ms` settle debounce (`_coalesce_timer`) to coalesce multi-folder `.picasa.ini` discoveries into a single `ThemeTokens`-styled `PicasaAutoPromptDialog` (elided folder preview, aggregated metadata summary, **Import All** / **Review Folders…** / **Not Now**, and **Remember this choice**), backed by `QSettings("picasa/auto_import_policy")` (`"ask"` / `"auto"` / `"never"`) and exposed via `cmb_picasa_policy` in `AppSettingsDialog` (**Options → Import**).
  - Added `_apply_dialog_dark_titlebar()` in `showEvent` across `TagMergeConfirmDialog`, `ResizePhotoDialog`, `UpdateAvailableDialog`, `UnsavedChangesDialog`, `FirstRunSetupWizard`, `PasteAdjustmentsDialog`, and `AboutDialog`, plus `style_progress_dialog()` in `AppSettingsDialog._on_relocate_db_clicked()`.
  - Styled `TagMergeConfirmDialog` and `ResizePhotoDialog` completely from `ThemeTokens` + `build_combobox_qss()` + `scrollbar_qss()`, styled secondary buttons via `button_qss()` in `AboutDialog` and `UpdateAvailableDialog`, appended `scrollbar_qss()` to `tab_save_scroll`, `tab_ai_scroll`, `AboutDialog.txt_release_notes`, and `UpdateAvailableDialog.txt_notes`, updated `AppSettingsDialog._on_apply()` to sync `self._theme_name`, and removed the duplicate `get_theme_tokens` import.
  - Updated `UnsavedChangesDialog` copy to reflect `get_originals_storage_mode()` (`Original Images` vs `.OriginalFiles/`) and `Options → Save & Originals`, updated `AppSettingsDialog.chk_show_subjects` tooltip to `MobileCLIP2-S2`, added `stop_qthread_safely()` teardown in `reject()` / `closeEvent()` for `AboutDialog`, `UpdateAvailableDialog`, and `ResizePhotoDialog`, moved `quick_check_catalog()` / `quick_check_thumbnails()` onto a `QRunnable` (`setAutoDelete(False)`, `Qt.QueuedConnection`, `RuntimeError` guard), and added `is_cloud_only_stat()` guards in `ResizePhotoDialog.__init__()` and `_process_single_resize()`.
- **Batch People Tag Fixes (`src/ui/batch_people_view.py`):**
  - Added `_PersonGroupSectionWidget._owner_view()` (and `owner_view=self` at construction sites) so `_on_delegate_confirm()`, `_on_delegate_reject()`, `_on_delegate_switch()`, and `_show_context_menu()` resolve `BatchPeopleView` instead of `scroll_content`.
  - Updated `_FaceQuickPreviewDialog` with `apply_windows_dark_titlebar(self, True)`, `is_cloud_only_stat()` OneDrive guard, `ImageOps.exif_transpose()` before RGB conversion, and cached `_highlighted_pixmap` rescaled in `resizeEvent()`.
  - Styled `outlier_filter_bar`, `_outlier_filter_buttons`, `btn_auto_clean_double`, and unnamed-cluster `txt_name` from `ThemeTokens`, wired `RankedPeopleCompleter` to `txt_name`, darkened `_FaceCardDelegate` missing-thumbnail fallback, and guarded `_FaceCardDelegate.editorEvent()` with `show_action_buttons`.
  - Increased `_flush_missing_thumb_backfill()` crop `target_size` to `180` and connected `_flush_missing_thumb_backfill()` and `_launch_rematch_worker()` signals with `Qt.ConnectionType.QueuedConnection` and `RuntimeError` guards.
- **Small UI Modules Polish (`src/ui/slideshow_view.py`, `src/ui/crop_tool.py`, `src/ui/markup_overlay.py`, `src/ui/ribbon_qss.py`, `src/ui/wlpg_icons.py`):**
  - Updated `FullscreenSlideshowDialog._get_caption_or_date()` to format numeric Unix timestamps (`> 1e11` ms normalized) via `datetime.datetime.fromtimestamp()`, added `is_cloud_only_stat()` guards in `_SlidePreloadWorker.run()` and `_load_high_res_pixmap()`, hardened `_SlidePreloadWorker` (`setAutoDelete(False)`, `parent=self`, `QueuedConnection`, `RuntimeError` guard, `_teardown_slideshow()`), paused `anim_timer` via `_sync_anim_timer()` when paused or in `"static"`/`"none"`/`"classic"` themes with `slide_timer` as single advance source, and removed `SlideshowHud`'s hardcoded `QToolTip` override.
  - Normalized `CropScene.mouseMoveEvent()` rotation `angle_delta` across the `±180°` seam and guarded `pixmap_item.setRotation()` with `not perspective_preview_active`.
  - Passed `bg_opacity` to `shifted` in `render_markup_element_pixmap()`, propagated `color_picker.set_dark_mode()` and `menu_stylesheet()` to `btn_shape.menu()` in `MarkupFloatingToolbar.set_dark_mode()`, and removed unused `end_rad` in `make_round_rotation_cursor()`.
  - Hid `LargeRibbonBtn::menu-indicator` / `LargeRibbonToolBtn::menu-indicator` in `build_fluent_ribbon_qss()`, updated `build_dark_modern_extra_qss()` to target `CompactRibbonBtn` / `CompactRibbonToolBtn`, deduplicated `RibbonTopHeader` blocks in `build_aero_ribbon_qss()` / `build_dark_ribbon_qss()`, and removed shadowed `elif` branches/keys in `_render_aero_raw()`.
- **Utility Dialogs & Popover Polish (`src/ui/print_dialog.py`, `src/ui/tag_hierarchy_dialog.py`, `src/ui/gps_match_dialog.py`, `src/ui/date_heatmap_popover.py`, `src/ui/secondary_view_factory.py`):**
  - Updated `PrintPicturesDialog._load_image_cache()` to use `QImageReader.setAutoTransform(True)` guarded by `is_cloud_only_file()`, updated `_on_paper_size_changed()` to construct real `QPageSize(QSizeF(...), QPageSize.Unit.Inch, ...)` objects for `4 x 6 in`, `5 x 7 in`, and `8 x 10 in`, and styled `PrintPicturesDialog`, `_LayoutCardButton`, and `_show_options_menu()` via `ThemeTokens` + `build_combobox_qss()` + `scrollbar_qss()` + `menu_stylesheet()` + `apply_windows_dark_titlebar()`.
  - Styled `TagHierarchyDialog`, `_TagHierarchyTree`, `lbl_shortcuts_summary`, `_drag_badge`, and `_create_tag_drag_pixmap()` via `ThemeTokens` + `scrollbar_qss()` + `apply_windows_dark_titlebar()` with `#60A5FA` / `#2B5C9B` `Alt+1..9` badge colors.
  - Styled `GpsMatchDialog`, `_CalibrateClockDialog`, and `_HoverPhotoPreviewPopup` via `dialog_base_qss()` + `scrollbar_qss()` + `apply_windows_dark_titlebar()`, added dark-mode `conf_colors` (`#4ADE80`, `#60A5FA`, `#FBBF24`, `#CBD5E1`) in `_populate_table()`, and guarded `QImageReader` in `_load_large_pixmap()` and `_load_thumb_icon()` with `is_cloud_only_file()`.
  - Appended `build_combobox_qss()` and `scrollbar_qss()` to `DateHeatmapPopover.apply_theme()`, and aligned `open_timeline_view()`'s `_push_nav_state()` payload key to `"timeline_year"`.

</details>

---

## Essentials Photo Gallery v0.36.0

**Essentials Photo Gallery 0.36.0** cuts real-world startup time roughly in half on large libraries, makes Visual Timeline loading much faster, eliminates a shutdown crash and everyday UI stalls, and introduces a complete date-repair workflow with Missing/Suspect date filters and an upgraded Change Time Taken dialog.

### What's New

- **Missing & Suspect Date Discovery Filters:** Added **Missing capture date** and **Suspect dates** presets under **Find → Date taken** (with removable filter chips and full compatibility with folder scope and **Hide Docs & Screenshots**) so undated and mismatched-year photos are easy to find.
- **Upgraded Change Time Taken Dialog:** Added a unified **Mode** dropdown supporting relative time shifts (with `-1 hr` and `+1 hr` timezone buttons), exact batch dates (with optional 1-second-per-file increment to preserve filename order), and per-file auto-fill from filenames (WhatsApp, screenshot, and camera patterns), folder names, or file timestamps — paired with a one-click folder-date fill button, a collapsible live Before/After preview table, and opt-in checkboxes to write corrected dates directly to files and update file modified timestamps.

### Improvements & Fixes

- **Startup Integrity Shutdown Fix:** Prevented an uncaught background worker error on application exit when the startup catalog integrity check finishes during shutdown.
- **Faster Visual Timeline & Header Fix:** Replaced the full-catalog cover scan with indexed per-year and per-month range queries so multi-decade libraries load much faster, added a themed loading state, and fixed the duplicate **Timeline  Timeline** header in Years view.
- **Snappier Photo Opening, People Confirm & Merge:** Skipped rebuilding the hidden filmstrip dock when opening a photo with the filmstrip turned off, deferred hidden Navigation Pane refreshes when confirming people in the Right Pane, and moved face-centroid recalculation off the UI thread when merging people.
- **Startup Stage Timing Diagnostics:** Added lightweight startup milestone timing logs for packaged builds to measure launch stages cleanly.
- **Faster Cold Startup, Theme Switching & Library Sync:** Deferred folder-watcher setup, startup database housekeeping, and collapsed Navigation Pane sections until after the gallery window appears, eliminated redundant full-app stylesheet re-polishing and startup stack re-scans, and prevented sub-2-second file timestamp drift from triggering unnecessary library refreshes on startup.
- **Navigation Pane Chevrons & Smoother Filmstrip Opening:** Restored crisp expand/collapse chevrons in the Navigation Pane across all themes and made opening photos with the filmstrip enabled avoid full-list layout stalls.
- **File-Modified Date Tooltip in Right Pane:** When a photo has no embedded capture date and displays its file modified date, the Right Pane now shows a tooltip explaining that the date came from the file's modified timestamp and can be clicked to set an exact capture date.
- **Legacy Edited-Photo Date Recovery:** Recovered capture dates from saved modification metadata on older edited JPEGs when standard camera capture and edit-history timestamps are absent.
- **Clearer Quick-Tag Hotkey Labels:** Replaced the cramped form labels in the **Keyboard Shortcuts → Quick-Tag Hotkeys (Alt+1–9)** tab with clear `Alt + 1` through `Alt + 9` keycap badges beside each tag dropdown across all themes.
- **Streamlined File Menu & Folder Manager Icon:** Removed **Back up catalog...** and **Pause file write-back** from the Ribbon **File** menu (both remain available in **Options**) and gave **Folder manager...** a dedicated folder-with-cog icon.

<details>
<summary>Full Technical Changelog</summary>

- **Startup Stage Profiler (`src/utils/scan_logger.py`, `main.py`, `src/ui/main_window.py`):**
  - Added `record_startup_timing()` and `flush_startup_timings_log()` writing `logs/startup_timings.log` (retaining the last 10 runs, skipped under `PYTEST_CURRENT_TEST`) across `main_entered`, `imports_done`, `qapp_created`, `db_engine_ready`, `folder_watcher_init`, `rhi_anchor_done`, `ribbon_built`, `grid_and_scope_built`, `docks_built`, `theme_applied` (plus `theme_ribbon_done`, `theme_left_nav_done`, `theme_right_dock_done`), `window_shown`, hydration sub-stages (`restore_pre_query`, `restore_query_done`), and `deferred_hydration_done`.
  - Drew crisp antialiased vector chevrons in `_LeftNavTree.drawBranches()` with `QPainter` (supporting `ChildIndicatorPolicy.ShowIndicator` for pending deferred sections) so chevrons never disappear under `QApplication.setStyleSheet()`.
  - Removed synchronous `unstack_by_source()` DB scans and redundant `ribbon.refresh_icons()` rebuilds from `_restore_app_state()`, and deferred `_refresh_subjects_nav_counts()` when `defer_initial_load` is active.
  - Enabled `QListView.LayoutMode.Batched` (`batchSize=64`) on `BottomFilmstripDock.filmstrip_view` and removed the redundant synchronous `doItemsLayout()` call after `filmstrip_model.set_records()`.
  - Guarded `sync_app_tooltip_chrome()` in `src/ui/theme_tokens.py` to call `QApplication.setStyleSheet()` only when the stylesheet actually changes, and added an immediate non-key/non-mouse fast-path in `PhotoGalleryMainWindow.eventFilter()`.
  - Added `abs(disk_mtime - db_mtime) > 2` tolerance for SMB/NTFS timestamp drift in `DeltaSyncWorker`, `StartupReconciliationWorker`, and `FolderWatchOverflowCheckWorker`, stopped inflating `folders_changed` with `max(1, fc)`, logged non-zero reconciliation summaries at `INFO`, and coalesced `_on_startup_reconciliation_completed()` with `_pending_watcher_delta` / `_last_watcher_delta_flush_ts`.
  - Deferred `folder_watcher.update_watched_paths()` (`600 ms` after `_complete_deferred_startup()`), backgrounded `purge_mismatched_orientation_thumbnails()` / `deduplicate_slash_folders()` (`3000 ms` `QRunnable`), staggered collapsed `LeftNavigationDock` sections (`dates`/`people`/`ratings` at `+300 ms`, `places`/`cameras`/`subjects` at `+700 ms`, with immediate on-demand population on expand), and removed duplicate stylesheet/icon passes in `RibbonToolbar.apply_theme_mode()`.
- **Startup Integrity Worker Shutdown Fix (`src/ui/main_window.py`):**
  - Retained and released `_IntegrityRunnable` and `_IntegritySig` via `_retain_pool_worker()` / `_release_pool_worker()`, added `_is_shutting_down` early-return guards, and wrapped `.emit()` in `try ... except RuntimeError: pass`.
- **Visual Timeline Query & Header Fixes (`src/db/timeline_queries.py`, `src/ui/timeline_view.py`):**
  - Rewrote `get_timeline_cover_candidates()` to run indexed `m.date_taken BETWEEN ? AND ?` queries (`idx_media_date_active`) per populated bucket with `LIMIT` (supporting optional `buckets` passthrough, pre-1970 negative timestamps, and millisecond timestamps).
  - Hid `btn_back_timeline` by default in `TimelineView.__init__` and `refresh()`, and added a themed `"Loading timeline…"` placeholder while worker data loads.
- **UI Freeze Fixes (`src/ui/main_window.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/people_directory_view.py`, `src/db/repository.py`):**
  - Skipped `bottom_dock.refresh_items()` in `open_single_viewer()` when `_filmstrip_viewer_enabled` is `False`, marking `_bottom_dock_dirty = True` until toggled open.
  - Deferred `refresh_people_navigation_and_autocomplete()` via `_mark_nav_dirty({"people"})` when `left_nav_dock.isHidden()` during `_on_dock_person_confirm_requested()`.
  - Added `recalculate_centroid: bool = True` to `CatalogRepository.merge_people()`, and updated `PeopleDirectoryView._on_merge_person()` to pass `recalculate_centroid=False` and run `recalculate_person_centroid()` on a background `QRunnable` that closes its thread connection in `finally`.
- **Undated Photo Handling & Change Time Taken (`src/db/repository.py`, `src/ui/right_tag_dock.py`, `src/utils/xmp_parser.py`, `src/ui/dialogs.py`, `src/ui/main_window.py`):**
  - Kept WLPG-faithful `COALESCE(m.date_taken, m.mtime, 0)` chronological grouping and sorting in `CatalogRepository.query_media_records()`, falling back to `"No date taken"` only when both `date_taken` and `mtime` are unset (`NULL` / `0`).
  - Updated `TagAndCaptionDock._bind_date_taken_display()` to show the effective date (`date_taken` or `mtime`) with `"File modified date (no EXIF Date taken — click to set)"` when `date_taken` is absent, or muted italic `"No date taken"` when both are `0`/`None`.
  - Added `xmp:ModifyDate` fallback in `parse_xmp_metadata()` after `stEvt:when` and ahead of `xmp:MetadataDate`, and fixed `test_mtime_preservation_on_metadata_sync` to supply `width=64, height=64` so it passes the Stage-1 stub guard.
  - Extended `ChangeTimeTakenDialog` (themed via `ThemeTokens`) with exact batch mode + 1-second increment, `±1 hr` buttons, `_parse_folder_date()` quick-fill, and `lead_has_date_taken` status text, wired to `CatalogRepository.set_exact_date_taken()` in `PhotoGalleryMainWindow.open_change_time_taken_dialog()`.
- **Date Repair Engine, Discovery Filters & Direct File Write (`src/core/date_repair.py`, `src/db/repository.py`, `src/ui/date_heatmap_popover.py`, `src/ui/change_time_dialog.py`, `src/workers/xmp_sync_worker.py`, `src/ui/main_window.py`):**
  - Added Qt-free `parse_date_from_filename()`, `parse_date_from_folder_name()`, `compute_batch_date_plan()`, and `is_suspect_date_record()` in `src/core/date_repair.py`.
  - Added `date_audit_filter` (`"missing_date_taken"` / `"suspect_dates"`) to `FilterQuerySpec` / `CatalogRepository.query_media_records()`, wired to a **Date repair** section in `DateHeatmapPopover` and removable `SearchScopeBar` date chips.
  - Extracted `ChangeTimeTakenDialog` into `src/ui/change_time_dialog.py` (re-exported in `src/ui/dialogs.py`) with a decluttered `Mode:` dropdown (relative shift, exact batch date, and per-file auto-fill modes), a collapsible live `Before → After` preview table, `write_date_taken_directly()` targeted disk/mtime write-back without unpausing `MetadataSyncDaemon`, and `CatalogRepository.set_date_taken_batch()`.
- **Quick-Tag Hotkeys Keycap Badges (`src/ui/shortcuts_dialog.py`):**
  - Replaced `QFormLayout` implicit labels in `KeyboardShortcutsDialog` Tab 2 with a 2-column `QGridLayout` pairing fixed-width `Alt + 1`..`Alt + 9` `QLabel#HotkeyBadge` badges with `_FilterableTagComboBox` dropdowns, styled via `ThemeTokens` across all 4 themes.
- **File Menu Cleanup & Folder Manager Icon (`src/ui/ribbon_toolbar.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`):**
  - Removed **Back up catalog...** (`backup_catalog`) and **Pause file write-back** (`act_pause_write_back`) from `RibbonToolbar.file_menu`.
  - Added `"folder_manager"` vector icon (folder with cog badge in `wlpg_icons.py` and `mdi6.folder-cog-outline` in `icon_provider.py`) and wired it to **Folder manager...**.

</details>

---

## Essentials Photo Gallery v0.35.0

**Essentials Photo Gallery 0.35.0** delivers a major UI polish, dark-theme consistency, and speed pass across the Ribbon, Search bar, Gallery grid, and side panes — restyling the File menu with crisp 24×24 icons, unifying dark-mode popups and tooltips, fixing face-crop EXIF orientation and search/navigation edge cases, cutting empty cold startup under 1.5 seconds, and refactoring the core UI hub modules for long-term maintainability.

### What's New

- **Restyled File Menu (`24×24` Icons):** Redesigned the Ribbon **File** menu with crisp `24×24` icons, balanced spacing, and theme-matched styling across Light Aero, Light Modern, Dark Studio, and Dark Modern.

### Improvements & Fixes

- **Unified Dark-Theme Chrome & Readable Tooltips:** Fixed dark-on-black tooltips after switching from Dark Studio or Dark Modern to Light Aero or Light Modern, and unified dark-theme styling across Ribbon popups, Navigation Pane tag/album headers, Right Pane inputs/lists/links, and inline caption editing.
- **Reliable Smart Search & Navigation Filtering:** Fixed typing a search word (such as `sunset`) after dismissing a search chip or switching folders so parsed search pills and filtered results appear consistently, preserved Camera and Subject filters when clearing a Place filter, and fixed Private folder context menus and inline renames.
- **Ribbon, Grid & Right Pane Fixes:** Fixed reverse-sort toggling and compact **Find** dropdown widths, guarded star-bar clicks outside rating mode, fixed stale hover states and `Z` Pick shortcut handling in the Gallery grid, prevented arrow keys in the Right Pane from stealing focus from text inputs, synced Geotag coordinate tooltips, and fixed face-crop EXIF orientation and person-filter resets.
- **Faster Cold Startup, Smooth Scrolling & Responsive Batch People:** Cut empty-library cold startup under 1.5 seconds (`~1.47 s` under Light Aero), deferred building the Ribbon Tags menu until opened, prevented redundant background face scans from colliding with live re-matching in Batch People, cached Windows "Open with" lookups, and kept Gallery scrolling under `13.4 ms` per frame (`60 FPS`).

<details>
<summary>Full Technical Changelog</summary>

- **Restyled File Menu & Ribbon Fixes (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_qss.py`, `tests/test_v035_ribbon_fixes.py`):**
  - Restyled the Ribbon **File** menu with `24×24` icons and theme-consistent QSS across all 4 `ThemeTokens` themes (`wlpg_aero`, `modern`, `dark`, `dark_modern`).
  - Fixed `reverse_sort` emitting `arrange_changed` cleanly without `NameError`, guarded rated-mode toggles before `rating_selected`, aligned compact **Find** dropdown widths and split-button icon sizes, and unified dark-theme Ribbon popup menus.
  - Made `WLPGTagsMenu.populate()` defer `WLPGTagsMenuWidget` / `QAction` construction until `aboutToShow` or `actions()` access (`_flush_pending_tags()`).
- **Dark → Light Tooltip Chrome, Search Trigger & Batch People Responsiveness (`src/ui/theme_tokens.py`, `src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/ui/batch_people_view.py`, `src/ui/main_window.py`):**
  - Added `sync_app_tooltip_chrome()`, `_build_tooltip_qss()`, and `_apply_tooltip_palette_roles()` in `src/ui/theme_tokens.py`, wired from `MainWindow.apply_theme()` and `install_universal_tooltip_filter()`, updating `QApplication.setStyleSheet(popup_chrome_qss(tok))`, `QToolTip.setPalette()`, and existing `qtooltip_label` top-level widgets on every theme transition.
  - Fixed `HybridSearchController` (`on_typing()`, `on_search_text_changed()` override pruning, `_inflight_stage1_runnables` lifetime, `QueryInterpretationBar.set_state(..., visual_eligible=...)`) and flushed pending debounced `SearchScopeBar` text on `MainWindow._on_nav_filter_changed()` so re-typing or switching folders reliably triggers Stage 1/2 search and renders visual pills.
  - Coalesced `BatchPeopleView._schedule_async_rematch()` (`250 ms` single-flight), skipped redundant `start_face_detection()` calls during `_on_batch_faces_confirmed()` while `BatchPeopleView` is open (running on `close_batch_people_view()` when modified), and staggered `_schedule_startup_integrity_check` (`8500 ms`) and `_maybe_start_startup_face_scan` (`9500 ms`).
- **Grid View, Left Nav, Right Dock & MainWindow Fixes (`src/ui/grid_view.py`, `src/ui/left_nav_dock.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`, `tests/test_v035_grid_view_fixes.py`, `tests/test_v035_left_nav_fixes.py`, `tests/test_v035_right_dock_fixes.py`, `tests/test_v035_main_window_fixes.py`):**
  - Guarded star-bar clicks in non-rating modes, reset delegate hover state on `leaveEvent`, checked active layout mode in background context menu, fixed `Z` Pick shortcut and `record_by_id` lookup, styled inline caption editing for dark themes, and bounded scaled pixmap cache with LRU eviction.
  - Fixed Private folder context menu real path/name, dark-theme tag states and album subheader contrast, inline folder rename cancel/lock-prefix preservation, and preserving Camera/Subject filters when clearing Place filters.
  - Guarded Right Dock arrow keys when text inputs are not focused, synced geotag coordinates/tooltips on place selection/clear, styled dark-theme Right Dock inputs/lists/link buttons, and fixed face-crop EXIF orientation and person-filter resets.
  - Fixed `NameError`s in person-face linking, dock retagging, and grid batch paste adjustments; ensured lazy views stay `None` at cold boot and on stray action dispatches; deduplicated `PhotoGalleryMainWindow` methods; and cached `get_windows_open_with_apps()`.
- **Core UI Hub Modularization & Cold-Boot / Scroll Benchmarks (`src/ui/ribbon_widgets.py`, `src/ui/ribbon_qss.py`, `src/ui/right_dock_widgets.py`, `src/ui/main_window_commands.py`, `src/ui/ribbon_action_dispatcher.py`, `src/ui/main_window_albums.py`, `docs/BENCHMARKS.md`):**
  - Extracted 6 dedicated UI modules from `ribbon_toolbar.py`, `right_tag_dock.py`, and `main_window.py` while keeping all `tests/test_architecture_boundaries.py` LOC ceilings and cold-boot lazy-loading guarantees intact.
  - Cut empty-DB cold boot to `1,465.7 ms` (`wlpg_aero`) / `1,560.4 ms` (`dark_modern`) and verified `p95: 9.16 ms` (`60 FPS`) warm grid scrolling (recorded in Section 10 of `docs/BENCHMARKS.md`).

</details>

---

## Essentials Photo Gallery v0.34.0

**Essentials Photo Gallery 0.34.0** expands format support with native Windows JPEG XR viewing (including HDR screenshots), `.jfif`, legacy videos, and additional camera RAWs, hardens cross-app XMP compatibility, sharpens ultra-wide thumbnails, polishes the Search bar, Options tabs, and dark-theme autocomplete popups, and speeds up cold startup and search parsing.

### Improvements & Fixes

- **Smarter `portrait` & `landscape` Search Disambiguation:** Searching for `portraits`, `portrait horse`, or `mountain landscape` now searches visually by default instead of restricting results to vertical or horizontal orientation, with a one-click dropdown on the search pill to switch between **Visual search**, **Has faces**, **Orientation (Vertical / Horizontal)**, or **Literal text** (while explicit terms like `vertical` and `horizontal` continue filtering by orientation).
- **Cleaner Search Bar Controls:** Moved **Save as Smart Album** to a compact `★+` icon button on the right side of the search bar, simplified the match slider with **Broad** / **Strict** labels and a separate match count in a uniform compact bar, deduplicated overlapping search pills, and upgraded the **Pin** button with a clearer active highlight and tooltip.
- **Readable Autocomplete Popups in Dark Themes:** Fixed dark text appearing on dark backgrounds in autocomplete dropdowns (such as Descriptive tags, People, and Location suggestions) under Dark Studio and Dark Modern, and unified all autocomplete popups to follow the active theme automatically.
- **Cross-App XMP Metadata Compatibility:** Improved compatibility with Lightroom, digiKam, and other photo managers by reading both `photo.xmp` and `photo.ext.xmp` sidecars, updating existing sidecars in place, defaulting new opt-in RAW sidecars to `photo.xmp`, preserving distinct third-party titles, cleanly removing cleared ratings, tags, captions, and faces on write-back, and keeping ExifTool region and keyword metadata in sync.
- **Cleaner Options → Add-ons, Database & Breadcrumb Polish:** Standardized card headers, plain-English descriptions, and **Uninstall** actions across all five add-ons (with collapsible custom OCR paths), grouped manual and scheduled backups cleanly on the **Database** tab with taller Maintenance buttons and dimmed disabled backup controls, middle-elided long folder paths, aligned the Information pane folder breadcrumb flush left with consistent menu icons, and labeled non-catalog parent folders with `(Explorer)`.
- **Sharper Ultra-Wide & Panoramic Thumbnails:** Raised the thumbnail size cap for ultra-wide screenshots and wide panoramas so they stay sharp in **Tiles** and Gallery views without changing cache size for normal photos, and automatically refreshed existing blurry ultra-wide cache entries on first launch.
- **Expanded Format Support (JPEG XR, JFIF, Legacy Videos & More RAWs):** Added read-only viewing and thumbnail support for **JPEG XR / HD Photo (`.jxr`, `.wdp`, `.hdp`)** using native Windows codecs (with automatic tone mapping for Windows 11 HDR screenshots), plus **`.jfif`** photos, legacy **`.mpg` / `.mpeg` / `.3g2` / `.asf` / `.mod`** videos, and additional camera RAW formats (**`.crw`**, **`.nrw`**, **`.sr2`**, **`.srf`**, **`.rwl`**, **`.ori`**, **`.gpr`**, **`.mrw`**, **`.x3f`**, **`.3fr`**).
- **Faster Startup, Search Parsing & Info Pane Fix:** Deferred heavy imaging and metadata imports until needed so the app opens faster with lower memory usage, sped up smart search query parsing and full-metadata text searches, and fixed an error when displaying a selected photo's folder path in the Information pane.

<details>
<summary>Full Technical Changelog</summary>

- **Portrait & Landscape Disambiguation & `Has faces` Filter (`src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `src/core/smart_search_to_album.py`, `src/ui/query_interpretation_bar.py`, `tests/test_v034_search_bar_polish.py`):**
  - Added `semantic_available: bool = True` to `parse_hybrid_query()` (wired from `HybridSearchController._is_semantic_installed()`); kept explicit orientation terms (`vertical`, `tall`, `portrait orientation`, `portrait aspect` → **Vertical**; `horizontal`, `wide`, `landscape orientation`, `landscape aspect` → **Horizontal**) as unambiguous orientation tokens with distinct vertical/horizontal frame pill icons.
  - Defaulted plural (`portraits`, `landscapes`) and multi-word visual phrases (`portrait horse`, `dog portrait`, `portrait of Alex`, `mountain landscape`) to `kind="visual"` (preserving terms in `visual_query` / `literal_fts_query`), and defaulted bare singular `portrait` / `landscape` without Semantic AI to `faces` / `orientation:landscape`, with 1-click pill dropdown alternatives (`visual`, `faces`, `orientation:portrait` / `orientation:landscape`, `literal`).
  - Added `has_faces` / `exclude_has_faces` to `ParsedSearchQuery`, `HybridFilterSpecMixin`, `append_hybrid_sql_filters()` (`EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND COALESCE(mp.state, 0) IN (0, 1))`), and `parsed_query_to_smart_album_rules()` (`face_count >= 1`).
- **Search Bar Row 2 & Pin Button UX Polish (`src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/ui/wlpg_icons.py`):**
  - Moved `btn_save_smart_album` into `right_controls_host` on the far right of Row 2 as a `26×24 px` `ThemeTokens`-styled `★+` icon button (`save_highlights_album` icon, `"Save current search as Smart Album…"` tooltip) separated from the AI match controls by a `1 px` vertical hairline divider.
  - Simplified `visual_slider_host` by removing the redundant `AI:` prefix label, unifying Row 2 controls at `11 px`, keeping **`Broad`** / **`Strict`** labels and parenthesized match count readout (`format_match_count(..., parens=True)`), deduplicating overlapping visual/disambiguation pills, and collapsing `Broad` / `Strict` on narrow widths (`< 540 px`).
  - Upgraded `_make_pin_icon()` and `wlpg_icons.py` (`pin` / `pin_active`) to a 45°-tilted outline pushpin when unpinned and an upright filled accent pushpin when pinned, added a `1 px` hairline separator before `[Pin]` `[×]`, and wired `SearchScopeBar.apply_theme_mode()` and state-aware tooltips across all 4 `ThemeTokens` themes.
- **Universal Theme-Aware `QCompleter` Popup Chrome (`src/ui/theme_tokens.py`, `src/ui/main_window.py`, `src/ui/geotag_input.py`, `src/ui/map_view.py`, `tests/test_completer_popup_theme.py`):**
  - Added `completer_popup_qss()` derived from `ThemeTokens` and extended `install_universal_tooltip_filter()` to intercept top-level `QAbstractItemView` popups (`Qt.WindowType.Popup`), syncing their stylesheet and `QPalette` (`Base`, `Window`, `Text`, `WindowText`, `Highlight`, `HighlightedText`) across all 4 themes (`wlpg_aero`, `modern`, `dark`, `dark_modern`) and live theme switches.
  - Synced `QPalette.ColorRole.Text`, `Highlight`, and `HighlightedText` on `win_pal` and `app.palette()` in `PhotoGalleryMainWindow.apply_theme()` so palette-driven popup widgets never fall back to black text on dark `Base`.
  - Removed hardcoded light-only `popup.setStyleSheet(...)` overrides from `_GeotagInput` (`src/ui/geotag_input.py`) and `MapSearchInput` (`src/ui/map_view.py`).
- **Options → Add-ons & Database UI Polish (`src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/main_window_nav_helpers.py`, `tests/test_v034_options_ui_polish.py`):**
  - Extracted `build_addons_tab()`, `build_database_tab()`, `_create_addon_card()`, `build_lama_addon_card()`, `build_ocr_addon_card()`, `build_semantic_addon_card()`, and `ElidedPathField` into `src/ui/options_dialog.py` (reducing `src/ui/dialogs.py` well below the `5,350` LOC ceiling) and styled all cards and controls via `ThemeTokens` across `wlpg_aero`, `modern`, `dark`, and `dark_modern`.
  - Standardized all 5 Add-on cards (Face Recognition, AI Inpainting (LaMa), Text Recognition (OCR), Semantic Search & Subjects, ExifTool) on a 3-row layout with plain-English descriptions, right-aligned status labels, technical details moved to tooltips, unified `Reinstall / Repair` / `Uninstall` / `Download (~X MB)` actions, and a collapsible `Custom paths ▸` section on the OCR card.
  - Updated **Options → Database** with consistent `•` separators in `Catalog & Cache Statistics`, a 2×2 `Maintenance` grid (`Optimize Databases`, `Rebuild Thumbnails`, `Check Integrity`, `Refresh Place Names (Offline)`) with taller buttons to prevent text clipping, `Back Up Now...` moved into `Catalog Backups` with disabled scheduled-backup controls dimmed, `Qt.ElideMiddle` path fields (`ElidedPathField`) with full-path tooltips, and updated Fresh Start helper text noting `Original Images` backups are never deleted.
- **Cross-App XMP Metadata Compatibility (`src/utils/xmp_parser.py`, `src/workers/xmp_sync_worker.py`, `src/core/exiftool_service.py`):**
  - Added dual-sidecar discovery reading both `photo.xmp` and `photo.ext.xmp`, updating existing sidecars in place, and defaulting newly created opt-in RAW sidecars to `photo.xmp`.
  - Preserved distinct third-party `dc:title` values, cleanly removed cleared ratings/tags/captions/faces on write-back, and aligned Tier-2 ExifTool region/keyword write-back parity.
- **Folder Breadcrumb Alignment & Menu Polish (`src/ui/folder_breadcrumb.py`, `src/ui/right_tag_dock.py`):**
  - Aligned `FolderBreadcrumbWidget` flush left (`left=0` margin), unified Explorer/Gallery/Copy menu icons, and appended ` (Explorer)` to non-catalog ancestor folder entries in the overflow menu.
- **Ultra-Wide & Panoramic Thumbnail Sharpness (`src/workers/scanner_thumb_worker.py`, `src/db/connection.py`, `tests/test_v034_ultrawide_thumbnails.py`):**
  - Raised `THUMB_PANORAMA_MAX_LONG` from `768` to `2048` in `compute_thumb_target_size()` (preserving `THUMB_MAX_DIM = 384` for normal photos and clamping strictly to `(orig_w, orig_h)`), and routed all `ThumbnailDecodeWorker` decode paths (including Pillow, JXR, RAW, and `QImageReader` fallbacks shared by `_FilmstripThumbWorker` and `AlbumCoverBackfillWorker`) through `_scale_qimage_to_thumb_target()` / `compute_thumb_target_size()`.
  - Added one-time `schema_flags` migration `evict_ultrawide_thumbs_v1` in `DualDatabaseEngine._init_thumbnails_schema()` to evict only cached thumbnails for `> 3.0:1` still images (`MAX(width, height) > 384`) in chunks of 900 without touching normal photos or decoding blobs.
- **Expanded Format Support & Native WIC JPEG XR Decoder (`src/imaging/wic_decoder.py`, `src/imaging/image_loader.py`, `src/workers/scanner_thumb_worker.py`, `src/utils/media_metadata.py`, `src/ui/viewer_prefetch_cache.py`, `src/ui/viewer_save_helper.py`, `src/ui/compare_view.py`, `src/ui/quick_preview_dialog.py`, `src/ui/external_open_helper.py`, `src/ui/import_dialog.py`, `src/workers/xmp_sync_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `installer.iss`, `tests/test_v034_expanded_formats_and_wic_jxr.py`):**
  - Added strictly Qt-free, zero-dependency `src/imaging/wic_decoder.py` (lazily imported only for `.jxr`/`.wdp`/`.hdp`) using pure `ctypes` COM `IWICImagingFactory`, `IWICBitmapScaler` (`max_dim` fast-path), and automatic highlight-safe Reinhard tone mapping + sRGB gamma encoding for HDR / 128-bit float / scRGB captures, releasing all COM pointers in `finally` blocks.
  - Added `.jfif` (standard JPEG `FF D8` in-file XMP policy), legacy videos (`.mpg`, `.mpeg`, `.3g2`, `.asf`, `.mod`; strictly catalog-only), additional LibRaw Camera RAW formats (`.crw`, `.nrw`, `.sr2`, `.srf`, `.rwl`, `.ori`, `.gpr`, `.mrw`, `.x3f`, `.3fr`; opt-in `.xmp` sidecar policy), and read-only JPEG XR (`.jxr`, `.wdp`, `.hdp`; strictly catalog-only, routed to **Save as Copy** on Edit → Save) across scanning, thumbnailing, metadata extraction, viewer, Compare Mode, Quick Preview, `"Open with"`, USB import, Smart Albums, and installer associations.
- **v0.34.0 Cold-Boot Import Hygiene, Search & Info Pane Fixes (`src/utils/runtime_helpers.py`, `src/ui/legacy_widgets.py`, `src/imaging/relight_presets.py`, `src/ui/right_tag_dock.py`, `src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `docs/BENCHMARKS.md`):**
  - Added missing `import os` in `src/ui/right_tag_dock.py` fixing a `NameError` in `TagAndCaptionDock._set_folder_display()` when binding a folder path, and added regression coverage in `tests/test_v032_breadcrumb_and_markup_expansion.py`.
  - Extracted shared helpers (`src/utils/runtime_helpers.py`, `src/ui/legacy_widgets.py`, `src/imaging/relight_presets.py`) and deferred `cv2`, `PIL.ImageCms`, and `src.core.exiftool_service` imports out of cold boot (`scanner_thumb_worker.py`, `image_loader.py`, `slideshow_view.py`, `markup_overlay.py`, `exiftool_enrichment_helper.py`), eliminating `legacy_reference.imgBrowserv13` from startup and keeping `test_startup_regression_guards.py` clean under `wlpg_aero`.
  - Added lowercase substring pre-filters before `re.compile()` loops in `parse_hybrid_query()` (`~30×` faster parsing) and replaced the three per-row correlated `EXISTS` subqueries in `build_literal_term_sql()` with uncorrelated `IN (...)` subqueries (`~9.5×` faster standalone literal search). Recorded full before/after numbers as Section 9 in `docs/BENCHMARKS.md`.

</details>

---

## Essentials Photo Gallery v0.33.0

**Essentials Photo Gallery 0.33.0** centralizes edited photo backups into a single **Original Images** folder alongside your database, adds re-editable non-destructive edits across sessions, consolidates **Find → Date taken** into a calendar density heatmap popover, and introduces a Visual Timeline view organized by decade, year, and month.

### What's New

- **Centralized Original Backups (`Original Images`):** Edited photo backups now save in a single **Original Images** folder alongside your database instead of creating hidden `.OriginalFiles` subfolders inside your photo folders (keeping synced folders clean, moving automatically when you relocate your database, and staying intact during Fresh Start).
- **Optional Portable Mode & One-Click Consolidation:** Choose between the central backups folder or per-folder `.OriginalFiles` in **Options → Save & Originals**, open the originals folder directly, and click **Consolidate .OriginalFiles into Central Folder…** to move older hidden backups cleanly into the central folder.
- **Re-Editable Non-Destructive Edits:** Reopening a photo edited with Fine Tune, Crop, Perspective, or Depth & Light restores your saved sliders and crop frame from the untouched original when you enter edit mode, avoiding repeat JPEG recompression while keeping normal photo browsing fast.
- **Consolidated `Find → Date taken` Calendar Heatmap:** Replaced the separate **Dates**, **Months**, and **Years** ribbon buttons with a single **Date taken** popover combining quick presets (*Today*, *Last 30 days*, *On This Day*, etc.), a density-shaded **Days** calendar with `Shift+Click` custom date ranges, a **Months** view with both year-grouped grids and one-click *Any year* month filters, and a compact **Years** view.
- **Visual Timeline View (`Date taken`):** Click **Date taken** in the Navigation Pane (or **Open Visual Timeline…** in the Date taken popover) to browse your library visually by decade and year (hiding empty years), click active years to view populated months alongside a clickable 365-day activity heatmap (while quiet years open directly in Gallery), jump straight into **Year in Review** for any year, or right-click any card to cycle its cover photo.

### Improvements & Fixes

- **Safe External-Edit, Pixel-Edit & Cross-Session Copy Handling:** Automatically detects if a photo was modified in another editor so external edits are never overwritten, keeps Markup and Spot Fix changes safely intact, lets **Copy edits (`Ctrl+Shift+C`)** reuse saved edits from earlier sessions, and fixes Hold-to-Compare (`B`) sticking on Original.

<details>
<summary>Full Technical Changelog</summary>

- **Centralized Originals Vault & Legacy `.OriginalFiles` Consolidation (`src/core/originals_vault.py`, `src/db/connection.py`, `src/ui/viewer_save_helper.py`, `src/ui/main_window.py`, `src/ui/batch_rename_dialog.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `tests/test_v033_originals_vault.py`):**
  - Added Qt-free `src/core/originals_vault.py` (`get_originals_vault_dir()`, `resolve_original_backup_path()`, `stash_original_before_edit()`, `delete_original_backup()`, `sync_backup_after_move_or_rename()`, `prune_expired_originals()`, and `consolidate_legacy_originals()`), supporting `originals/storage_mode` (`"central"` default with portable `"vault:YYYY-MM/<media_id>_<filename>"` references in `media.original_backup_path`, or opt-in `"per_folder"` `.OriginalFiles`).
  - Routed single-viewer save/revert (`viewer_save_helper.py`), batch paste-edit, batch adjustments, move/rename, delete, and shutdown expiration pruning (`main_window.py`), plus `migrate_database_directory()` (`Original Images/` relocation) and `reset_all_databases()` (preserving `Original Images/` during Fresh Start) through the unified vault helpers.
  - Added `build_originals_options_group()` and off-thread `_ConsolidateOriginalsRunnable` (`QRunnable`, `setAutoDelete(False)`, `QueuedConnection`) in `src/ui/options_dialog.py` for **Options → Save & Originals**, preserving all 4 `ThemeTokens` themes and keeping `dialogs.py` and `main_window.py` under `tests/test_architecture_boundaries.py` LOC ceilings.
- **True Non-Destructive Re-Editable Recipes (`src/imaging/recipe_persistence.py`, `src/imaging/recipe_constants.py`, `db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/workers/xmp_sync_worker.py`, `src/ui/viewer_save_helper.py`, `src/ui/viewer_retouch_controller.py`, `src/ui/media_viewer.py`, `src/ui/main_window.py`, `tests/test_v033_reeditable_recipes.py`):**
  - Created Qt-free and `cv2`-free `src/imaging/recipe_persistence.py` (`serialize_recipe_envelope()`, `deserialize_recipe_envelope()`, `compute_file_sig()`, `file_sig_matches()`) with `RECIPE_SCHEMA_VERSION = 1` / `RECIPE_ENGINE_VERSION = 1`, missing `.cube` LUT fallback (`missing_lut`), and `orig_face_rects` crop re-projection snapshots; moved `PhotoAdjustmentRecipe` to `src/imaging/recipe_constants.py` (re-exported by `opencv_engine.py`).
  - Added nullable `media.recipe_json` and `media.recipe_file_sig` columns (`get_media_recipe()`, `set_media_recipe()`), cleared on `clear_pixel_edit_backup()` / `prune_expired_backups()`, and refreshed `recipe_file_sig` inside `MetadataSyncDaemon._AsyncFlushWorker` after lossless in-file XMP write-backs.
  - Added pure-parametric vs. `_has_destructive_pixel_edits` gating in `save_current_image_with_backup()`, lazy `hydrate_saved_recipe_if_needed()` upon entering Fine Tune / Crop / Depth & Light / Quick Adjustments / `B` & `Y` Compare (`_is_dirty = False` baseline), and cross-session `resolve_copy_edit_recipe()` for **Copy edits (`Ctrl+Shift+C`)**.
- **Consolidated `Find → Date taken` Calendar Density Heatmap Popover (`src/db/timeline_queries.py`, `src/ui/date_heatmap_popover.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`, `src/ui/search_scope_bar.py`, `src/db/repository.py`, `tests/test_v033_date_heatmap_popover.py`):**
  - Created Qt-free `src/db/timeline_queries.py` (`get_timeline_year_counts()`, `get_timeline_month_counts()`, `get_timeline_any_year_month_counts()`, `get_timeline_daily_counts()`, `compute_heatmap_level()`, `iso_range_bounds_utc()`, `build_any_year_month_clause()`) reading indexed `idx_media_date_active` with UTC `EPOCH + timedelta` pre-1970 negative timestamp safety and unified visibility/private-folder exclusions.
  - Created `DateHeatmapPopover(QFrame)` (`ThemeTokens`-styled across all 4 themes) with quick presets (including *Last 30 days* and *On This Day*), a 3-mode **Days | Months | Years** switcher, log-scaled `0..4` intensity tiles with WCAG contrast selection, `Shift+Click` custom inclusive ranges, `"Any year"` cross-year month pills, and year-grouped `4×3` month grids hiding empty years.
  - Consolidated `RibbonToolbar`'s **Find → Date taken** group into a single `btn_find_date_taken` button (reclaiming ~110 px for the Quick Find People carousel) and wired single-day, custom range, cross-year month, and *On This Day* filtering onto `FilterQuerySpec` and `SearchScopeBar` chips.
- **Mylio-Style Visual Timeline View (`src/ui/timeline_view.py`, `src/db/timeline_queries.py`, `src/ui/secondary_view_factory.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/create_studio/year_in_review_workspace.py`, `tests/test_v033_timeline_view.py`):**
  - Extended `src/db/timeline_queries.py` with `get_timeline_cover_candidates()` (ranking non-rejected, non-screenshot still photos by `is_favourite`, `rating`, `flag`, and recency), `get_timeline_cover_face_boxes()`, and `get_timeline_media_paths()`.
  - Built `TimelineView(QWidget)` with decade-grouped Level 1 Years grid (decade jump pills, face-aware `_crop_cover_qimage()`, WCAG scrims, `QSettings("ui/timeline_covers")` **Next cover photo** / **Reset cover** context menu), adaptive Level 2 Months view (`QUIET_YEAR_ITEM_THRESHOLD = 60` shortcut, clickable `Timeline › YYYY` breadcrumb, `View all`, `Year in Review`, `_YearHeatmapStrip` 53×7 clickable 365-day heatmap), and module-level `_TimelineDataWorker` / `_TimelineCoverWorker` (`setAutoDelete(False)`, `QueuedConnection`, zero off-thread `QPixmap`).
  - Added lazy `ensure_timeline_view()` / `open_timeline_view()` in `secondary_view_factory.py`, wired `LeftNavigationDock.timeline_view_requested` (preserving child year/month tree filtering), `Esc` / deterministic Back/Forward history (`ensure_timeline_history_wired()`, `apply_timeline_nav_state()` in `main_window_nav_helpers.py`), `mark_nav_dirty("dates")` & `include_private` invalidation, `closeEvent()` worker shutdown, and `initial_year` support in `YearInReviewWorkspace`.
  - Fixed Timeline dark-theme propagation (`apply_theme_mode()` + `QFrame` divider `type(line) is QFrame` guard), top-decade `DecadeJumpPill` scroll-sync at `scroll_y == 0`, near-black cover luminance skipping (`_mean_qimage_luminance()` < 14), Left-Nav exit from `TimelineView` (`_on_nav_filter_changed()`, `_clear_scope_for_timeline_drill()`), `get_date_tree_counts()` year-count parity, `DateHeatmapPopover` Level 3/4 `#FFFFFF` WCAG AA contrast, and Hold-to-Compare (`B`) / post-save recipe baseline handling.

</details>

---

## Essentials Photo Gallery v0.32.0

**Essentials Photo Gallery 0.32.0** introduces **Create → Year in Review** (a 12-slide visual story with fullscreen slideshow playback and slide exports) and **Best Shots (Highlights)** mode for surfacing top photos across any folder or search. It also adds a clickable folder breadcrumb in the Information Pane, expands Markup with new stickers, shapes, and numbered step stamps, and improves camera/metadata search and Docs & Screenshots filtering.

### What's New

- **Best Shots (Highlights) Mode:** Pick **Best shots (Highlights)** from the Search bar's **Filter** menu, right-click any folder or group header and choose **Show Best Shots**, or type queries like `best shots 2025` or `highlights Cornwall` in Smart Search to surface your sharpest, highest-rated, favourited photos across distinct days with `Top 15` / `Top 30` / `Top 10%` controls and one-click **Save as Album…**.
- **Create → Year in Review Workspace:** Open **Year in Review** from the **Create** ribbon (available anytime, with no photo selection required) to explore any year or **All Time** across 12 visual story slides—covering your year's overview, activity heatmap and streaks, top people, places and trips, photo clock, camera and lens gear, dominant colours, photographer personality, and curated highlights.
- **Palettes, Aspect Ratios & Safe Sharing:** Switch between **Editorial Light**, **Midnight Studio**, **Warm Film**, and **Forest & Gold** palettes and **16:9 Widescreen**, **4:5 Portrait**, or **9:16 Story** layouts, toggle **Hide names & places (Share safely)** or **Exclude screenshots & documents**, uncheck individual slides, and click **Reshuffle Highlights** for a fresh selection.
- **Fullscreen Story Slideshow, Slide Export & Highlights Album:** Press `Space` or click **Play Slideshow** for a cross-fading fullscreen story deck, export the active slide or all checked slides as PNG or JPEG images, or click **Save Highlights Album** to create a Static Album from your curated highlights.
- **Clickable Folder Breadcrumb in Information Pane:** Click any folder or parent folder in the Right Information Pane's breadcrumb to jump directly to that folder in the Gallery, use the `…` button to browse hidden parent folders, or right-click to open in File Explorer or copy the folder path.
- **Expanded Markup Stickers, Shapes & Numbered Steps:** Markup now includes 16 vector stickers (adding sad, laughing, heart eyes, cool, surprised, thinking, thumbs up, cross, warning, pin, and sparkles), 12 shapes (adding block arrow, thought bubble, diamond, and octagon), and an auto-incrementing **Step Number (1, 2, 3…)** badge under **Stamp**.

### Improvements & Fixes

- **Camera & Metadata Search Across Smart and Regular Search:** Both **Smart Search** and regular text search now match camera make and model, lens, film profile, author, and folder names, with `NOT` and `OR` camera filters and **Save as Smart Album…** support in Smart Search.
- **More Reliable Docs & Screenshots Filtering:** Fixed an issue where phone screenshots, screenshots showing people (such as video calls), and flatbed-scanner or folder-organized scans were hidden when filtering by **Docs & Screenshots**, **Documents**, or **Screenshots**.
- **Viewer Save & Spot Fix Maintenance Cleanup:** Reorganized Single Image View's photo saving, copy creation, revert, and Spot Fix retouching internals into dedicated helper modules with no changes to visible behavior.

<details>
<summary>Full Technical Changelog</summary>

- **Zero-Behaviour-Change `SingleMediaViewer` Modular Split Part 1 (`src/ui/media_viewer.py`, `src/ui/viewer_save_helper.py`, `src/ui/viewer_retouch_controller.py`, `tests/test_architecture_boundaries.py`):**
  - Extracted Save, Save as Copy, `.OriginalFiles/` backup stashing, `UnsavedChangesDialog` guard, `RevertToOriginalUndoCommand` / `revert_to_original()`, and post-save face-box re-projection & `ViewerPrefetchCache.invalidate()` calls into `src/ui/viewer_save_helper.py` (`813` LOC), preserving exact `SingleMediaViewer` method signatures via concise delegating wrappers.
  - Extracted Spot Fix (Blemish, Object Eraser, Red Eye), 1:1 view-scale dual-ring brush cursor caching, `Shift+Drag` straight-line healing, LaMa contextual download/warmup, module-level `_EraseWorker` / `_RetouchWorker` (`setAutoDelete(False)`, `(media_id, generation)` cancellation guards, `QueuedConnection`, `RuntimeError` guards), and `PixelArrayUndoCommand` (with `from_roi_patch()` commits) into `src/ui/viewer_retouch_controller.py` (`1,113` LOC) with zero circular imports (`MAX_ALLOWED_CYCLES <= 2`).
  - Reduced `src/ui/media_viewer.py` from `12,908` LOC to `11,252` LOC (`-1,656` LOC) and ratcheted its `GOD_FILE_LOC_CEILINGS` limit in `tests/test_architecture_boundaries.py` from `12,910` to `11,452` LOC.
- **Offline Year in Review Analytics & Multi-Palette Slide Renderer (`src/core/year_in_review.py`, `src/imaging/year_in_review_renderer.py`, `tests/test_v032_year_in_review_engine.py`):**
  - Implemented Qt-free `year_in_review.py` (`get_available_review_years()`, `build_year_in_review()`, `pick_diverse_highlights()`, `classify_photographer_archetype()`, `build_slide_specs()`) aggregating `catalog.db` + `thumbnails.db` metrics (overview, 365-day heatmap, streaks, biggest day, confirmed people + co-occurrence pair, places & `trip_clustering.py` trips + furthest place, photo clock, camera/lens/film/`35mm` focal mix, `DOMINANT_COLOR_SWATCHES` palette, and seeded diverse highlights) while excluding private/excluded/missing/stack-child/Live-companion items and `screenshot_doc_sql_clause()` docs/screenshots.
  - Implemented Qt-free Pillow/NumPy `year_in_review_renderer.py` (`REVIEW_PALETTES` ×4, `REVIEW_ASPECTS` `widescreen`/`portrait`/`story`, `SlideImageResolver` with `is_cloud_only_stat()` guard & `PG64THMB` `thumbnails.db` / `face_thumbnails` fallback, `get_slide_text_payload()` with `privacy_mode` redaction, `render_review_slide()` across all 12 slides, and atomic `export_review_slides()`).
- **`Create → Year in Review` Integrated Studio Workspace & Slideshow (`src/ui/create_studio/year_in_review_workspace.py`, `src/ui/secondary_view_factory.py`, `src/ui/ribbon_toolbar.py`, `src/ui/main_window.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`):**
  - Implemented `YearInReviewWorkspace(CreateWorkspaceBase)` with center live slide preview (`Left`/`Right` stepping, `Space` slideshow, `Esc` close, loading & empty states), scrollable right inspector (Year/Scope combo + `All Time`, 3 aspect ratios, 4 palette swatches, `privacy_mode`, `exclude_docs_screenshots`, **Reshuffle Highlights**, checkable slide list), bottom thumbnail strip (`_SlideThumbTile`), bounded 48-entry `QImage` preview cache, and module-level `_ReviewStatsWorker` / `_SlidePreviewWorker` / `_SlideSingleExportWorker` / `_SlideBatchExportWorker` (`setAutoDelete(False)`, `QueuedConnection`, zero off-thread `QPixmap`).
  - Implemented frameless `YearInReviewSlideshowDialog` (350 ms cross-fade, 5.5 s auto-advance, off-thread next-slide pre-rendering, auto-hiding HUD), atomic single/batch slide export, collision-safe `save_highlights_album()`, `year_in_review` Aero/Fluent/Minimalist icon, `Create` ribbon `create_year_in_review` button, contextual ribbon mode (`include_default_save_button=False`), and lazy `open_year_in_review_workspace()` wiring in `secondary_view_factory.py`.
- **Interactive Info Pane Folder Breadcrumb (`src/ui/folder_breadcrumb.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`, `tests/test_v032_breadcrumb_and_markup_expansion.py`):**
  - Replaced the single-link `lbl_folder` in `TagAndCaptionDock` with `FolderBreadcrumbWidget` (`ThemeTokens`-styled across all 4 themes), dynamically fitting trailing segments with a `…` ancestor overflow menu, right-click `Open in Gallery` / `Open in File Explorer` / `Copy folder path`, and multi-selection `"Multiple folders"` display.
  - Wired `TagAndCaptionDock.folder_gallery_requested` to `PhotoGalleryMainWindow._on_right_dock_folder_gallery_requested()` to clear conflicting filters, switch to Grid View, and select the matching catalog folder in `LeftNavigationDock` (falling back to `open_folder_in_explorer()` when outside `catalog.db`).
- **Expanded Markup Vector Stickers, Shapes & Numbered Step Stamps (`src/ui/markup_assets.py`, `src/ui/markup_overlay.py`, `src/ui/wlpg_icons.py`, `src/ui/ribbon_toolbar.py`, `src/ui/media_viewer.py`):**
  - Extracted 11 new pure-vector `QPainter` stickers (`laugh`, `heart_eyes`, `cool`, `surprised`, `sad`, `thinking`, `thumbs_up`, `cross`, `warning`, `pin`, `sparkles`) and 4 new shapes (`block_arrow`, `thought_bubble`, `diamond`, `octagon`) into `src/ui/markup_assets.py`, expanding `ALL_STICKER_IDS` to 16 (`4×4` **Stickers ▾** gallery) and `ALL_SHAPE_KINDS` to 12 (`4×3` **Shapes ▾** gallery) across both live canvas rendering and `flatten_markup_element_roi()`.
  - Added `"step_number"` under **Stamp ▾** (`stamp_step` icon, `step_badge` circular badge rendering in `_draw_text_element()`) with session auto-increment (`1 → 2 → 3`), Clear/session reset, and `_before_step_counter` / `_after_step_counter` Undo/Redo tracking.
- **Smart "Best Shots / Highlights" Mode (`src/core/highlights_scorer.py`, `src/ui/best_shots_helper.py`, `src/core/year_in_review.py`, `src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `src/ui/search_scope_bar.py`, `src/ui/grid_view.py`, `src/ui/left_nav_dock.py`, `src/ui/main_window.py`, `tests/test_v032_best_shots_highlights.py`):**
  - Implemented Qt-free `src/core/highlights_scorer.py` (`score_and_select_best_shots()`, `score_and_select_best_shots_pool()`, `score_media_rows()`, `select_diverse_keepers()`) reading only indexed `catalog.db` + `thumbnails.db` metadata (favourites, star ratings, picked flags, normalized Laplacian sharpness, confirmed faces, geotags, captions, edits, and camera EXIF), excluding rejected items and `screenshot_doc_sql_clause()` docs/screenshots, suppressing temporal bursts and `dhash64` near-duplicates, and spreading keepers across days/buckets; delegated `Year in Review` `pick_diverse_highlights()` to the shared engine.
  - Added `BestShotsController`, `_BestShotsWorker` (`QRunnable`, `setAutoDelete(False)`, generation guard, `QueuedConnection`), `BestShotsScopeControls` (`Top 15` / `Top 30` / `Top 10%`, `ThemeTokens`-styled), and collision-safe `save_best_shots_as_album()` in `src/ui/best_shots_helper.py`, wired into Search bar **Filter ▾**, group-header and folder right-click **Show Best Shots**, and `parse_hybrid_query()` `best_shots` tokens (`"best shots"`, `"best photos"`, `"highlights"`).
- **Docs & Screenshots Classification Accuracy (`src/core/screenshot_detector.py`, `tests/test_screenshot_detector.py`):**
  - Fixed empty-string `exposure_time = ''` (and `<= 0` / blank numeric exposure fields) failing `no_cam_exif` in `screenshot_doc_sql_clause()` and `is_screenshot_or_document()`, restoring tall phone PNG/WebP screenshots.
  - Added `SCANNER_EXIF_TOKENS` (`deskjet`, `officejet`, `canoscan`, `epson`, `scansnap`, etc.) so flatbed/sheetfed scanner `camera_make`/`camera_model` EXIF without camera exposure metadata passes `no_cam_exif` for pixel/OCR document classification without false positives on real camera photos.
  - Relaxed the `no_faces` gate for `tall_scroll` smartphone screenshots (`320–1600` px wide, aspect ratio `>= 1.95`) and added modern Pixel/iPhone resolutions (including `1344×2992`) to `SCREEN_DIMENSIONS`.
  - Added segment-boundary folder matching (`_folder_segment_sql_clause()` / `_has_folder_segment()`) for `Scans`, `Documents`, `Receipts`, and `Screenshots` folders when camera EXIF and GPS are absent, and replaced SQLite `LIKE '%...%'` filename/scanner token checks with `INSTR(...) > 0` to avoid unescaped `_` wildcard matches (e.g., `Tuscany`/`Landscape`).
- **Camera Make/Model & Full Indexed Metadata Search (`src/core/query_parser.py`, `src/db/hybrid_sql_filters.py`, `src/db/repository.py`, `src/core/smart_search_to_album.py`, `src/ui/query_interpretation_bar.py`, `tests/test_v032_metadata_text_search.py`):**
  - Extended `CatalogEntityIndex` (`camera_models`, `camera_makes`) and `parse_hybrid_query()` to recognize camera makes, models, formatted `Make Model` names (`format_camera_display_name()`), and distinctive model tokens/sub-phrases (with `NOT`/`OR` support, `("literal", ...)` fallback alternatives, and hyphenated-model preservation), wired to `search_camera_models` / `exclude_camera_models` / `camera_or_groups` in `HybridFilterSpecMixin` / `append_hybrid_sql_filters()`, `QueryInterpretationBar` camera pills, and `parsed_query_to_smart_album_rules()`.
  - Extended `build_literal_term_sql()` (called by `_build_boolean_search_sql()`) and `_phrase_match_clause()` to match `camera_make`, `camera_model`, combined `Make Model`, `lens_model`, `film_mode`, `author`, `location_city`/`state`/`country`, and `folders.name` alongside existing filename, caption, OCR, tag, and people fields without modifying `media_ocr_fts`.

</details>

---

## Essentials Photo Gallery v0.31.0

**Essentials Photo Gallery 0.31.0** speeds up stepping through photos in Single Image View, adds **Lock zoom** and double-click **1:1** toggling, and reuses your open window when launching another image with **"Open with"**. It also backfills filmstrip and album cover thumbnails in the background, adds a filename right-click menu in the Info Pane, adds inline selection buttons in **Batch People Tag**, and differentiates right-click folder icons.

### What's New

- **Faster Photo Stepping & Key-Hold Glide:** Preloads neighboring photos in the background, renders Fit-to-Window views from a pre-scaled display proxy until you zoom in or edit, shows cached previews while holding `Left` / `Right` rapidly (upgrading to full resolution once you pause), and defers right-pane updates during rapid stepping while skipping cloud-only OneDrive placeholders.
- **Lock Zoom & Double-Click `1:1` Toggle:** Click **Lock zoom** in the **View** ribbon to keep your zoom level and pan position as you step between shots, and double-click a photo in Single Image View to toggle between **1:1 Actual Size** and **Fit to Window**.
- **Single-Instance `"Open with"` Window Reuse:** Opening another image from Windows Explorer now activates and opens in your running Essentials Photo Gallery window instead of launching a second copy.
- **Inline Selection Actions in Batch People Tag:** Selecting one or more face suggestions inside a person's section now reveals compact **Confirm Selected** and **Not This Person** buttons with live selection counts beside **Confirm All**, while toning down **Confirm All** to prevent accidental clicks.
- **Distinct Folder Context-Menu Icons:** **Open with**, **Open file location**, and **Go to Folder in Gallery** now display three distinct icons across Aero, Fluent, and Minimalist icon packs.
- **Right-Click Filename Menu in Information Pane:** Right-clicking the filename in the Right Info Pane now offers **Rename** and **Copy file path** (copying the full file path to the clipboard).

### Improvements & Fixes

- **Automatic Filmstrip Thumbnail Backfill:** Fixed blank tiles in the Single Image View bottom filmstrip for photos not yet scrolled in Grid View; visible filmstrip thumbnails (plus nearby lookahead tiles) now decode in the background into the thumbnail cache (skipping OneDrive cloud-only placeholders), which also speeds up rapid key-hold stepping.
- **Accurate Fit-to-Window Sizing for Preview & Proxy Frames:** Fixed rapid key-hold preview thumbnails and display proxies shrinking smaller than the viewport by fitting against each photo's true dimensions while keeping genuinely small images capped at 1:1.
- **Dynamic Album Covers & Automatic Thumbnail Backfill:** Fixed blank stack covers on Static Albums, Picasa-imported albums, and Smart Albums (including *On This Day* and *All Videos*). Smart Albums now always preview live matching photos, Albums View displays already-cached thumbnails across the top 20 items right away, and uncached local covers decode in the background without triggering OneDrive cloud downloads.
- **Automatic Picasa Album Cover Seeding:** Importing albums from Google Picasa now automatically sets the album cover to its first valid photo when no cover is set yet.

<details>
<summary>Full Technical Changelog</summary>

- **Fly-Through Neighbor Prefetch, Proxy-First Rendering, Rapid Key-Hold Glide, Lock Zoom & Double-Click `1:1 ↔ Fit` (`src/ui/viewer_prefetch_cache.py`, `src/ui/media_viewer.py`, `src/ui/ribbon_toolbar.py`, `src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/external_open_helper.py`, `src/ui/main_window.py`):**
  - Created `ViewerPrefetchCache` (`max_entries=7`, `max_bytes=192 MB`, `(norm_path, mtime_ns, size, orientation, metadata_dirty)` key, 1-thread sequential `QThreadPool`, `100 ms` prefetch debounce, selective cancellation, priority-protected eviction, off-thread `1280px`/`960px` proxy pre-computation, module-level `_PrefetchWorker` with `setAutoDelete(False)` and `QueuedConnection` delivery, zero off-thread `QPixmap`, skipping videos / offline volumes / `is_cloud_only_stat()` stubs, and `invalidate()` / `shutdown()` on save, revert, or close).
  - Added Fit-to-Window display-proxy-first rendering (`render_display_proxy_fast()`) with automatic full-res `QPixmap` promotion (`maybe_promote_display_proxy_for_zoom()` / `ensure_full_res_pixmap()`) when zooming past proxy scale or entering edit modes; added `navigate_single_viewer_fast()` with `thumbnails.db` WebP preview glide on cache misses during rapid key-hold (`isAutoRepeat()` or `< 140 ms` cadence) and a `120 ms` single-shot settle timer for full-res upgrade and debounced `TagAndCaptionDock.bind_selection()` / `RibbonToolbar` Effects preview updates.
  - Added checkable `btn_lock_zoom` (`toggle_lock_zoom`, `lock_zoom` icon across Aero/Fluent/Minimalist) in `RibbonToolbar` `View → Zoom` with responsive compaction, `SingleMediaViewer.set_zoom_locked()` / `is_zoom_locked()`, normalized `(zoom_factor, norm_cx, norm_cy)` carry-over across still-photo switches, and neutral-mode double-click `1:1 ↔ Fit` centered on click (`handle_viewer_double_click_zoom()`).
- **Single-Instance `"Open with"` IPC Handoff (`src/ui/single_instance.py`, `main.py`, `src/ui/main_window.py`):**
  - Implemented per-user `QLocalServer` / `QLocalSocket` IPC (`SingleInstanceServer`, `try_handoff_to_running_instance()`, `route_external_instance_request()`) with `PYTEST_CURRENT_TEST` / `EPG_ALLOW_MULTI_INSTANCE=1` bypass, stale-socket recovery (`QLocalServer.removeServer()`), early pre-DB exit on secondary launch in `main.py`, and safe window activation + catalog-vs-standalone routing via `MainWindow.handle_external_instance_request()`.
- **Dynamic Album Covers, Async Backfill & Picasa Seeding (`src/ui/albums_view.py`, `src/workers/album_cover_worker.py`, `src/db/repository.py`, `src/core/picasa_importer.py`):**
  - Updated `CatalogRepository.get_smart_album_preview_media_ids()` to join `folders` and match `count_smart_album_matches()` visibility/companion/stack filters; updated `AlbumsView.refresh()` to resolve Smart Album previews dynamically (`cover_media_id=None`), fetch up to 20 candidates per album with single-batch `get_webp_blobs_batch()` cached-first rendering, and queue missing local/online thumbnails onto `AlbumCoverBackfillWorker` (`QRunnable`, `setAutoDelete(False)`, generation-guarded, skipping `is_cloud_only_stat()` stubs and `volume_offline` folders, emitting plain `(media_id, webp_bytes)` over `QueuedConnection` to `_AlbumStackCard.update_thumbs()` with zero off-thread `QPixmap` creation); and updated `apply_picasa_import()` to seed `cover_media_id` on newly created or cover-less existing albums.
- **Batch People Section Inline Selection Actions (`src/ui/batch_people_view.py`):**
  - Added contextual `btn_confirm_selected` (`✓ Confirm Selected (K)`) and `btn_reject_selected` (`✕ Not This Person (K)`) buttons to `_PersonGroupSectionWidget` headers in Suggestions mode, emitting `confirm_faces_requested` / `reject_faces_requested` for selected `face_id`s, switching `btn_confirm_all` to a secondary `ThemeTokens` outline style while `selected_count > 0`, and disconnecting button signals cleanly in `_PersonGroupSectionWidget.cleanup()`.
- **Distinct Context-Menu Folder Icons (`src/ui/wlpg_icons.py`, `src/ui/icon_provider.py`, `src/ui/grid_view.py`, `src/ui/media_viewer.py`, `src/ui/gallery_navigation_helper.py`):**
  - Added distinct `open_with`, `open_file_location`, and `go_to_folder` icon definitions across Aero (`_render_aero_raw`) and Fluent/Minimalist (`_FLUENT_MAP`), wired into `ThumbnailGridView`, `SingleMediaViewer`, and `add_go_to_folder_action()`.
- **Filmstrip Async Thumbnail Backfill, Logical Fit-to-Window Sizing & Info Pane Filename Menu (`src/ui/bottom_filmstrip_dock.py`, `src/ui/viewer_prefetch_cache.py`, `src/ui/media_viewer.py`, `src/ui/right_tag_dock.py`):**
  - Added bounded `_FilmstripThumbWorker` (`QRunnable`, `setAutoDelete(False)`, `maxThreadCount=2`, center-out visible + `±6` lookahead priority, `is_cloud_only_stat()` and `volume_offline` guards, persisting WebP blobs to `thumbnails.db` and repainting rows via `QueuedConnection`) and removed synchronous `QImageReader` disk reads from `_FilmstripItemDelegate._resolve_pixmap()`.
  - Added `_logical_image_size` / `resolve_logical_image_size()` so `load_media_thumbnail_preview()` and `render_display_proxy_fast()` scale `pixmap_item` into true EXIF-oriented scene coordinates, preserving the `<= 1.0` no-upscale cap for genuinely small images.
  - Added `CustomContextMenu` (`_build_filename_context_menu()`, `get_current_full_file_path()`, `_copy_filename_full_path()`) on `TagAndCaptionDock.stack_filename.view_label` offering **Rename** and **Copy file path**.

</details>

---

## Essentials Photo Gallery v0.30.0

**Essentials Photo Gallery 0.30.0** redesigns the **Folder Manager** with per-folder AI search controls, upgrades **Smart & Semantic Search** with `NOT`/`OR` queries, exact phrases, and one-click Smart Album saving, makes **Lens** and **Film / Profile** metadata searchable and clickable throughout the app, and hardens stability in Batch People Tag.

### What's New

- **Exclude Folders from AI Search:** Turn off the new **AI** column on any folder in the redesigned **Folder Manager** to skip it during **Semantic Search & AI Subjects** indexing and remove its existing AI index entries.
- **Redesigned Folder Manager Layout:** Opens with top-level folders collapsed by default (with **Expand** / **Collapse** buttons and automatic expansion while filtering), hides internal backup folders, uses clickable **Faces**, **OCR**, **AI**, and **Private** icon columns with a resizable side panel, and applies changes to nested subfolders automatically by default.
- **Boolean `NOT` / `-term`, `AND`, and `OR` Search Queries:** Exclude people, places, dates, ratings, media types, or visual concepts (e.g. `Alex NOT Ava`, `England NOT London`, `2025 NOT screenshots`, `beach NOT people`, `sunset -cars`) and combine alternatives with `OR` (`London OR Dover`, `cat OR dog`).
- **Exact-Phrase Quotes & Improved Visual AI Search:** Wrap terms in quotes (`"Camp 1"`, `"May"`) for exact literal matching across filenames, captions, tags, and OCR text, while multi-prompt visual encoding improves AI search accuracy without re-indexing.
- **Richer Dates, Ratings, EXIF & File Size Search Filters:** Search by calendar dates and ranges (`18 December`, `14-16 March 2025`, `28 Mar to 2 Apr 2025`, `2025-12-18`), rating ranges (`>3 stars`, `4-5 stars`, `rated`, `NOT unrated`), flexible dates (`today`, `this week`, `last 30 days`, `between 2020 and 2023`, `2020..2023`, `since 2022`), camera specs (`ISO > 3200`, `<= f/2.8`, `24-70mm`, `>20MP`), and file sizes (`>50MB`, `10-50MB`, `>1.5GB`).
- **Save Search as Smart Album:** Recognized exclusions and connectors appear as colour-coded pills below the search box alongside a one-click **Save as Smart Album…** button.
- **Search, Filter & Group by Lens and Film / Profile:** Search by lens name or film simulation in Smart Search and Smart Albums (with autocomplete), filter via **Find → Camera & EXIF**, and **Group by: Lens** or **Film / Profile** (automatically hidden when your library has no film profiles).
- **Clickable Info Pane Links & Video Camera Info:** Click any **Camera**, **Lens**, or **Film / Profile** value in the Right Info Pane to filter matching photos in the gallery, and view camera make/model on videos in **Properties → General** when ExifTool is installed.

### Improvements & Fixes

- **Immediate Cameras Navigation Refresh:** Turning on **Show Cameras** in **Options** now populates the **Cameras** section in the Navigation Pane right away without restarting.
- **Smoother Rapid Tagging in Batch People Tag:** Confirming or rejecting faces rapidly no longer stalls while face signatures recalculate in the background.
- **Crash & Shutdown Stability Fixes:** Fixed crashes during Batch People Tag and People Directory updates, prevented background avatar or metadata workers from causing errors on exit, and moved missing right-pane face crop loading off the UI thread.
- **Faster Folder & Filter Switching:** Eliminated brief stalls when switching folders or filters by caching film-profile availability and loading camera submenus on demand.
- **Smoother Batch People Tag Updates:** Updated **Batch People Tag** sections in place after confirmations so the view no longer flashes or jumps back to the top, added a `"Loading face suggestions…"` status while loading, and fixed blank suggestion loading in packaged builds.
- **Faster Single Image View Filmstrip Navigation:** Improved responsiveness when stepping `Left` / `Right` through photos in **Single Image View** with the bottom filmstrip open.
- **Smarter Person vs. Tag Disambiguation:** Fixed Smart Search matching stale empty person records before multi-word names (while offering matching Descriptive Tag and Literal text options in the dropdown).
- **Live Runtime Qt Version:** Updated the **About** dialog to show the active runtime Qt version (`Qt 6.12`).

<details>
<summary>Full Technical Changelog</summary>

- **Per-Folder `scan_semantic` & Vector Purge (`db/schema.sql`, `src/db/connection.py`, `src/db/repository.py`, `src/core/semantic_engine.py`, `src/workers/semantic_worker.py`):**
  - Added idempotent `scan_semantic INTEGER NOT NULL DEFAULT 1` to `folders` in `db/schema.sql` and `DualDatabaseEngine._migrate_catalog_schema()`; wired `scan_semantic` through `get_folders()`, `get_all_folders_with_policies()`, `get_folder_by_id()`, `update_folder_policy()`, `update_folders_policy_batch()`, and `apply_folder_policy_to_subfolders()`; added `CatalogRepository.get_media_ids_in_folders()` and `int` return count to `SemanticVectorRepository.delete_vectors()`; and filtered `SemanticIndexWorker` queries with `COALESCE(f.scan_semantic, 1) = 1 AND COALESCE(f.monitor_mode, 'always') != 'excluded'`.
- **Folder Manager UI, `Cameras` Refresh & Rematch Lock (`src/ui/folder_manager_dialog.py`, `src/ui/left_nav_dock.py`, `src/db/repository.py`):**
  - Rebuilt `FolderManagerDialog` with 5-column `_CenteredIconDelegate` (`Qt.PointingHandCursor`), `_ElidedPathLabel`, `QSplitter` + `QScrollArea`, `chk_auto_cascade` (`QSettings("ui/folder_manager_auto_cascade")`), `chk_scan_semantic`, escaped `&&` mnemonics, `.OriginalFiles` filtering, `715` px screen-clamped default height, and `ThemeTokens` styling across all 4 themes; updated `LeftNavigationDock.set_navigation_sections_visibility()` to call `refresh_trees(self._repo, sections={"cameras"})` on `False -> True`; and moved `recalculate_signatures_and_rematch()` NumPy math (`compute_sub_centroids()`, `match_unassigned_faces()`) outside `write_lock`.
- **Smart & Semantic Search v2 (`src/core/query_parser.py`, `src/core/semantic_engine.py`, `src/core/smart_search_to_album.py`, `src/db/hybrid_sql_filters.py`, `src/db/repository.py`, `src/ui/query_interpretation_bar.py`, `src/ui/search_scope_bar.py`, `src/ui/main_window.py`):**
  - Extended `ParsedToken` (`negated`) and `ParsedSearchQuery` with `"..."` quoted phrases, `NOT`/`-term` exclusions, `AND`/`OR` connectors (`person_or_groups`, `place_or_groups`, `media_type_or_groups`, `visual_or_groups`, `exclude_visual_queries`), natural calendar day & date-range parsing (`month_day_ranges`, `exclude_month_day_ranges`, `exclude_date_ranges`, ISO/same-month/cross-month/yearless/bounded dates), flexible `last/past N days/weeks/months/years` + year ranges/bounds, and `KB/MB/GB` byte size bounds; added `SemanticEngine.encode_text_ensemble()`, `score_visual_boolean_query()`, and `query_boolean_vectors()`; extracted `HybridFilterSpecMixin` + `append_hybrid_sql_filters()` in `src/db/hybrid_sql_filters.py`; added `parsed_query_to_smart_album_rules()` in `src/core/smart_search_to_album.py`; and wired `NOT`/`OR`/size pills + `Save as Smart Album…` in `QueryInterpretationBar` and `MainWindow`.
- **Interactive ExifTool Metadata (`src/core/exiftool_service.py`, `src/core/query_parser.py`, `src/core/smart_search_to_album.py`, `src/db/hybrid_sql_filters.py`, `src/db/repository.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/smart_album_dialog.py`, `src/ui/ribbon_menus_helper.py`, `src/ui/ribbon_toolbar.py`, `src/ui/search_scope_bar.py`, `src/ui/grid_view.py`, `src/ui/group_scrubber_rail.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`):**
  - Extended `ExifToolService.read_video_metadata()` (`QuickTime`/`Keys`/`UserData`/`EXIF`/`Android` tags, never setting `metadata_dirty = 1`) and `update_exiftool_enrichment_db()` with video camera make/model extraction displayed on `PropertiesDialog` **General** tab; extended `CatalogEntityIndex`, `parse_hybrid_query()`, `HybridFilterSpecMixin`, `append_hybrid_sql_filters()`, `QueryInterpretationBar`, and `parsed_query_to_smart_album_rules()` with `lens_model` (including distinctive prefix matching), `film_mode`, upgraded rating comparisons/ranges/OR sets, `this week`/`since`/`until`/`..` date bounds, and unit-anchored `ISO`/`f/`/`mm`/`MP` filters; added `film_mode` to `SMART_FIELD_SPECS` and `_compile_single_smart_rule()`; added `lens_filter`/`film_mode_filter` scope chips, `Find → Camera & EXIF` `Lens`/`Film / Profile` submenus, and `lens`/`film_mode` grouping; and wired `wire_exif_scope_and_pivot_signals()` in `MainWindow` + `LeftNavigationDock.clear_folder_filter(emit_signal=...)` so clickable `Camera`/`Lens`/`Film / Profile` pivot links (`Qt.PointingHandCursor`) in `TagAndCaptionDock` filter via `apply_right_dock_pivot_filter()`.
- **Crash, Freeze & Polish Hardening (`src/ui/batch_people_view.py`, `src/ui/people_directory_view.py`, `src/ui/right_tag_dock.py`, `src/ui/face_crop_async_helper.py`, `src/ui/bottom_filmstrip_dock.py`, `src/ui/search_scope_bar.py`, `src/core/query_parser.py`, `src/ui/about_dialog.py`, `src/db/hybrid_sql_filters.py`, `src/db/repository.py`, `src/workers/focal35_backfill_worker.py`, `src/ui/main_window.py`):**
  - Added `BatchPeopleView` in-place `_apply_suggestions_payload()` section reconciliation, module-level `_SuggestionsFetchSignals`/`_SuggestionsFetchWorker` (`QueuedConnection`) + `"Loading face suggestions…"` state, `5 ms` inter-chunk yield in `update_suggested_matches()`, cached `_get_restricted_person_ids()`, deferred `_mark_nav_dirty("people")` in `_on_batch_faces_confirmed()`, `_PersonGroupSectionWidget.cleanup()`, `eventFilter`-based click handling, bound slots, and coalesced `_schedule_async_rematch()`; added `BottomFilmstripDock.refresh_items()` skip-reset fast path; updated `build_catalog_entity_index()` with live-visible confirmed person filtering + Pass 2a tag alternative support; added `setAutoDelete(False)` + `RuntimeError` signal guards on `_AvatarDecodeWorker` and `focal35_backfill_worker.py` / `main_window.py` `_UpdRunnable`; added cached `CatalogRepository.has_any_film_mode()` with lazy `aboutToShow` population in `SearchScopeBar`; extracted `_FaceCropRunnable` / `_SaveFaceThumbRunnable` in `src/ui/face_crop_async_helper.py` so `TagAndCaptionDock._crop_face_pixmap_from_photo()` never decodes full-res files synchronously on the GUI thread; and used dynamic `qVersion()` in `AboutDialog`.

</details>

---

## Essentials Photo Gallery v0.29.0

**Essentials Photo Gallery 0.29.0** introduces the optional **ExifTool** add-on for enthusiast camera metadata, searchable file properties, and expanded in-file write-back. It also brings a smoother **People Directory**, resizable **Batch People Tag** tiles, actual-photo face crops in the Info Pane, and wide-ranging responsiveness fixes.

### What's New

- **Optional ExifTool Add-on:** Install or update ExifTool anytime in **Options → Add-ons** with zero startup overhead; it stays idle until needed, skips OneDrive cloud-only files, enriches newly imported RAWs and videos automatically, and includes a pausable **Scan existing library** option.
- **Lens, Film / Profile & Shutter Count Metadata:** Reads lens models, 35 mm equivalent focal lengths, film simulations (including Fujifilm monochrome/Acros), and shutter counts, surfacing **Lens** and **Film / Profile** in the Right Info Pane and highlighting differences in **Compare View** (with autofocus-area fallback).
- **Two-Tab Properties Dialog:** Replaces the basic Windows popup with a themed **General** summary and a searchable **All Metadata** tab with one-click copy actions (with a built-in fallback even without ExifTool).
- **Expanded In-File Write-Back & Video GPS:** Safely embeds ratings, captions, tags, GPS, capture dates, and confirmed still-image faces directly inside **HEIC/HEIF/AVIF/JXL, TIFF, DNG, and MP4/MOV/M4V** files, while preserving accurate local video capture times and reverse-geocoded locations.
- **Virtualized People Directory Canvas:** Rebuilt the **People Directory** canvas for smooth 60 FPS scrolling, resizing, drag-to-merge, and theme switching even with hundreds of named people.
- **Resizable Batch People Tag & Album-Style Navigation:** Scale face tiles (`88–220 px`) using the zoom slider, View ribbon, or `Ctrl+Wheel`, with a matching rounded scrollbar. Double-clicking a tile now opens the viewer scoped to that batch so `Left`/`Right` steps through pending suggestions and `Esc` returns cleanly (and `Left`/`Right` also steps inside the `Space` preview).
- **Actual-Photo Face Crops in the Info Pane:** Boxed faces in the Right Info Pane now show that exact face cropped from the current photo instead of a generic silhouette or global person avatar.
- **Go to Folder in Gallery:** Right-click any cataloged photo in Grid View or Single Image View and choose **Go to Folder in Gallery** to clear active filters, jump to its parent folder, and scroll directly to that photo.
- **Edge-to-Edge Split View & Smart People Autocomplete:** Drag the Fine Tune before/after curtain all the way to either edge (`0%` or `100%`) with automatic turn-off when leaving edit modes or changing photos, plus people autocomplete that prioritizes exact/prefix matches and your most-tagged people first.

### Improvements & Fixes

- **Faster Viewer & Filmstrip Navigation:** Reduced pauses when flipping between photos in Single Image View and Batch People album navigation, and sped up theme switching in People View.
- **Faster Background & UI Responsiveness:** Reduced overhead when checking hidden-person filters, skipped histogram calculation while the histogram panel is hidden, moved OCR backend detection off the UI thread, and chunked face-suggestion saves so tagging stays responsive.
- **People View & Options Fixes:** Disabled **Gallery Layout** while in People View so it cannot accidentally switch back to the gallery, and fixed an error when updating Face Recognition add-on status in Options.

<details>
<summary>Full Technical Changelog</summary>

- **ExifTool v13.x Service, Add-on, Tier-2 Write-Back & Properties (`src/core/exiftool_service.py`, `src/workers/addon_download_worker.py`, `src/workers/xmp_sync_worker.py`, `src/db/connection.py`, `src/db/repository.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/properties_dialog.py`, `src/ui/options_dialog.py`, `src/ui/dialogs.py`, `src/ui/right_tag_dock.py`):**
  - Implemented `ExifToolService` with zero-boot path resolution + in-memory path caching (`invalidate_exiftool_path_cache()` on `set_custom_exiftool_path()`, `download_exiftool_addon()`, and `uninstall_exiftool_addon()`), numeric `-execute<seq>` `-stay_open` framing, `8.0 s` queue timeout recovery, `180 s` idle auto-shutdown, OneDrive cloud-only guards (`is_cloud_only_stat()`), `resolve_latest_exiftool_release()` SourceForge + SHA-256 downloader, `read_enthusiast_summary()`, `read_all_metadata()`, `read_video_metadata()`, and `write_metadata()`.
  - Added `media.film_mode`, `media.shutter_count`, `media.exiftool_enriched` schema columns (never setting `metadata_dirty = 1` on enrichment); 150 ms debounced enrichment (`exiftool_enrichment_helper.py`); conditional `lbl_lens` / `lbl_film_mode` rows in `TagAndCaptionDock`; `PropertiesDialog` two-tab inspector; Tier-2 `EXIFTOOL_WRITABLE_EXTS` routing + video lock deferral in `xmp_sync_worker.py` and `connection.py`; automatic new-import RAW/video enrichment; `LibraryExifToolBackfillWorker` in **Options → Add-ons**; and fixed `NameError` in `apply_face_addon_status()`.
- **Virtualized People Canvas, Batch People Zoom & Right Pane Face Crops (`src/ui/people_grid_canvas.py`, `src/ui/people_directory_view.py`, `src/ui/batch_people_view.py`, `src/ui/batch_people_zoom_helpers.py`, `src/ui/theme_tokens.py`, `src/ui/right_tag_dock.py`, `src/ui/main_window.py`):**
  - Built `VirtualizedPeopleGridCanvas` (`O(1)` layout & hit-testing, viewport-clipped `paintEvent`, drag-to-merge, instant `apply_theme`) + `_AvatarDecodeWorker`; added `BatchPeopleView.set_card_size()` (`88–220 px`, `QSettings("ui/batch_people_thumb_size")`), `Ctrl+Wheel`, `MainWindow` slider/ribbon sync, Gallery-matched `scrollbar_qss()`, and async `set_view_mode()`; enforced strict photo-crop priority for boxed faces in `get_media_detail()` and `TagAndCaptionDock._crop_face_pixmap_from_photo()`.
- **Filmstrip Batching, Restricted-Person Index, Compare AF & Freeze Fixes (`src/db/filmstrip_queries.py`, `src/ui/bottom_filmstrip_dock.py`, `src/db/connection.py`, `db/schema.sql`, `src/core/af_area_parser.py`, `src/ui/compare_view.py`, `src/ui/grid_view.py`, `src/ui/people_autocomplete.py`, `src/ui/split_curtain.py`, `src/core/ocr_engine.py`, `src/db/repository.py`):**
  - Added `fetch_filmstrip_records_by_ids()` + `BottomFilmstripDock._build_override_records()` caching; added `idx_media_people_person_state_media` + `compute_restricted_person_ids()` `EXISTS` short-circuit; cached `PersonHeaderBar` autocomplete names across `load_person()`; added `_extract_exiftool_af_areas()` + Compare `lens`/`film_mode` diffing; added `Go to Folder in Gallery`, edge-to-edge `SplitCurtainState` + auto-off guards, `RankedPeopleCompleter`, idempotent `SingleMediaViewer.set_dark_mode()` / `_apply_floating_toolbar_theme()` / `MarkupFloatingToolbar.set_dark_mode()`, skipped redundant `_render_current_recipe()` during `load_media()`, suppressed throwaway full-catalog queries in `_on_directory_unnamed_selected(emit_signal=False)`, chunked `update_suggested_matches()` (250-row commits), `OcrEngine.peek_available_backend()`, hidden `HistogramWidget` short-circuiting with NumPy stride subsampling replacing `PIL.Image.resize()`, and resolved all 6 legacy pytest collection errors (`1,167` tests collected, `0` errors).

</details>

---

## Essentials Photo Gallery v0.28.0

**Essentials Photo Gallery 0.28.0** adds **Guided Upright** 4-line perspective correction in Crop, automatic full-resolution RAW demosaicing when zooming to `100%+`, standalone **"Open with..."** viewing without cluttering your catalog, and lossless in-file XMP embedding for **JPEG, PNG, and WebP**, alongside major responsiveness and stability improvements.

### What's New

- **Guided Upright Perspective in Crop:** Enable **Guided** mode in the Crop tab to draw 2 to 4 vertical or horizontal reference lines along tilted architecture (right-click to undo the last line) for automatic perspective straightening with a live preview.
- **Automatic Full-Resolution RAW Zoom:** Zooming to `100%` or closer on a camera RAW photo with a low-resolution embedded preview automatically decodes full sensor detail in the background.
- **Standalone "Open with..." Mode & Windows Registration:** Opening an image from Windows Explorer outside your library launches directly in the viewer with `Next`/`Prev` folder browsing and an optional **Add folder to library...** button—without automatically adding folders like `Downloads` or `Desktop` to your catalog. The Windows installer now also offers opt-in **Open with** and **Default Apps** registration.
- **Multi-Select `OR` Default & Clickable `+` / `/` Toggle:** Multi-selecting People or Descriptive Tags in the Navigation Pane now defaults to **ANY (`OR`)**, and clicking the `+` or `/` separator in the search scope bar toggles between **ANY (`OR`)** and **ALL (`AND`)** live.
- **Complete View Preference Persistence:** **Group by** and **Sort by** directions, zoom levels up to `420 px`, visible card details, and **Show Index** are now saved reliably across restarts.

### Improvements & Fixes

- **Cleaner Metadata Write-Back & Lossless PNG/WebP XMP:** Ratings, captions, tags, confirmed people, and geotags now embed losslessly inside **JPEG**, **PNG**, and **WebP** files with zero `.xmp` sidecar clutter on other formats. Camera RAW `.xmp` sidecars are strictly opt-in under **Options → General** (`Write XMP sidecars for Camera RAW files`, off by default), and file moves, flags, or unconfirmed face suggestions no longer trigger unnecessary writes.
- **Zero-Stall Navigation & View Switching:** Switching views no longer rebuilds unchanged Navigation Pane sections, tag trees load up to 3× faster on large libraries, background status polling no longer blocks the UI, and drag-selection jitter in the Navigation Pane is gone.
- **Smoother People Directory & Crisp Face Crops:** Removed the `"No people found"` loading flash and card-insertion jitter in People Directory, cached repeat visits for instant reopening, fixed shifted close-up face crops in Individual Person View, and upgraded **Face Crops** mode to render crisp high-resolution crops while keeping Batch People Tag responsive.
- **Nested Subfolder Recovery & Live EXIF Enrichment:** Fixed interrupted imports leaving nested subfolders empty, used camera filename dates immediately during initial import, and prioritized newest-first EXIF enrichment with live UI updates when opening newly imported folders.
- **Reliable Cut (`Ctrl+X`), Copy (`Ctrl+C`), and Paste (`Ctrl+V`):** Fixed `Ctrl+X` state clearing unexpectedly on Windows, added **Cut** and **Paste** to gallery context menus, added `Esc` to cancel pending cuts, preserved `.xmp` sidecars when copying, and prevented shortcuts from firing inside text fields.
- **Cleaner Navigation, Editing & Shutdown Polish:** Entering People View now clears stale gallery filters, `Esc` follows a consistent upward hierarchy back to the gallery, saving edits preserves your grid scroll position and viewer selection, switching photos clears uncommitted tag drafts in the Right Pane, and closing the app mid-import shuts down cleanly.

<details>
<summary>Full Technical Changelog</summary>

- **Guided Upright & RAW Zoom (`src/imaging/guided_upright.py`, `src/ui/guided_upright_controller.py`, `src/ui/crop_tool.py`, `src/imaging/raw_zoom_helper.py`, `src/ui/media_viewer.py`):**
  - Implemented `solve_guided_upright()` damped Gauss-Newton projective homography fitting across 2–4 user-drawn vertical/horizontal lines with right-click undo and cyan/amber overlays; added automatic background full `rawpy` demosaicing in `raw_zoom_helper.py` when zooming `>= 100%` on previews `< 60%` of full sensor resolution.
- **View Preferences, External Open & Navigation Helpers (`src/ui/app_state_helper.py`, `src/ui/external_open_helper.py`, `src/ui/main_window_nav_helpers.py`, `src/ui/main_window.py`, `installer.iss`):**
  - Extracted view-state persistence (`group_reverse`, `sort_reverse` decoupled from `group_reverse`, `zoom_val` up to `420`, card details, `Show Index`); preserved vertical grid scroll position and viewer/filmstrip anchor across saves; added standalone external `"Open with"` sibling-navigation mode with Info-pane **Add folder to library...**; added section-scoped `_nav_dirty_sections`, filter clearing on People entry, and `handle_hierarchical_escape()`; updated `installer.iss` to v0.28.0 with opt-in Windows **"Open with"** / **Default Apps** registration.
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

**Essentials Photo Gallery 0.27.0** is a major stability, speed, and geotagging release. It expands the offline **Places** gazetteer to 275,000+ cities and 48,000+ landmarks, overhauls online geotag search, adds **multi-select albums** and **People sorting**, and fixes large-selection freezes, theme-switching stalls, and Windows file-locking issues.

### What's New

- **Expanded Offline Gazetteer (Cities, Towns & Landmarks):** Expanded the bundled offline place index from ~12,800 entries to **275,630 populated places** and **48,985 parks, beaches, museums, castles, and airports** with improved high-latitude accuracy; photos taken inside major landmarks display `<Landmark>, <City>, <State>, <Country>` while keeping the Navigation Pane **Places** tree clean (`Country → State → City`).
- **Overhauled Geotag Search:** Offers fast suggestions from places already in your library, followed by typo-tolerant **Komoot Photon** autocomplete and **OpenStreetMap Nominatim** fallback with clear offline/no-match states and direct **Pick on Map...** or custom place name fallbacks.
- **Online & Offline Location Refresh:** Added **Refine Location (Online)** to photo right-click **Scan**, **Home → Map**, and **Adjust Location on Map...** (with `Ctrl+Z` undo), plus **Refresh Place Names (Offline)** in **Options → Database** to re-match existing geotagged photos without internet access.
- **Multi-Select Albums & Additive Range Selection:** `Ctrl`/`Shift`-click multiple Static or Smart Albums in the Navigation Pane to view them together (or delete multiple albums at once), and use `Ctrl+Shift+Click` in the gallery to add a new range to your existing selection.
- **Larger Gallery Thumbnails & People Sorting:** Raised maximum gallery thumbnail zoom from `320 px` to `420 px` (~30% larger), and added persistent Sort dropdowns to both **People Directory** and **Review Face Suggestions**.

### Improvements & Fixes

- **Streamlined Options & Setup Wizard:** Combined **Originals** and **Save** into **Save & Originals**, unified all optional AI downloads (including Face Recognition) under **Options → Add-ons** and **Setup Wizard Step 3**, made database maintenance buttons run immediately on click, and made **Fresh Start** clean up all leftover catalog/cache files while keeping your photos and downloaded add-ons intact.
- **Faster Theme Switching & Leaner Face Storage:** Eliminated an 11–13 second freeze when switching themes in Options or the Setup Wizard, cut new face-recognition storage in half (with automatic compaction in **Optimize Databases**), and cleared stored face data for ignored or dismissed faces.
- **Fixed Windows File Locks & External Folder Sync:** Stopped played or hovered videos from locking files against delete, rename, or move in-app or in Windows Explorer; switched Windows folder watching to root-only monitoring so Explorer folder moves/renames are never blocked; and fixed missing or blank tiles after large external deletions in Explorer.
- **Eliminated Large-Selection & UI Freezes:** Fixed 60+ second stalls when restoring large multi-selections, moved Picasa face import and Smart Search vector scoring off the UI thread, and sped up gallery deletions and Navigation Pane updates.
- **Safer Face Tagging & Merging:** Prevented whole-photo person tags from snapping onto the wrong face during scans, skipped duplicate overlapping Picasa face imports, preserved real face boxes over boxless tags when merging people, and fixed a crash when clicking albums with `Shift` held.
- **Navigation, Geotag & Search Polish:** Remembered expanded Navigation Pane folders across restarts, refined Navigation Pane selection styling across all four themes, added **Apply to N without geotag** in multi-photo **Adjust Location on Map...**, fixed narrow search-bar overlap, added **All** to **Find → Media type**, reset gallery scroll to the top when switching folders, and kept filmstrip borders visible across video hover previews.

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

**Essentials Photo Gallery 0.26.0** delivers a major **Cold-Start Speedup**, splits **Documents & Receipts** from **Screenshots** with sticky clutter hiding and one-click overrides, adds **Side-by-Side Split-Curtain Compare (`Y`)** across editing tools, and unifies all optional AI add-on downloads onto a cancellable background downloader.

### What's New

- **Faster Cold Startup:** Secondary views, AI engines, and next-gen image codecs now load on demand instead of at launch, while subject indexing runs in the background so the gallery opens faster and stays responsive.
- **Separate Documents & Screenshots Filters:** Filter specifically by **All Docs & Screenshots**, **Documents & Receipts**, or **Screenshots** across Quick Filter, **Find → Media type**, **Smart Search**, and **Smart Albums**, plus 6 optional **Documents** sub-categories in **AI Subjects** (*Receipts & Bills*, *Notes & Whiteboards*, *IDs & Cards*, *Recipes & Menus*, *Books & Pages*, *Tickets & Passes*).
- **Sticky `Hide Docs & Screenshots`:** Hide clutter across **All**, **Images Only**, **Favourites**, **Folders**, and **Tags** (saved across restarts and automatically paused whenever you intentionally browse a Docs/Screenshots filter or folder).
- **Local Document Detection & One-Click Override:** Detects screenshots and receipts even without an AI add-on (including EXIF-stripped messaging images), and lets you right-click any photo to mark it **Not a Document / Screenshot**, **Mark as Document**, **Mark as Screenshot**, or **Reset to Automatic**.
- **Side-by-Side Split-Curtain Compare (`Y`) in Single Image Editor:** Press **`Y`** (even while dragging sliders in **Fine Tune** or **Depth & Light**) or click **Split View (Y)** in the compare footer or **Crop** toolbar to drag a live **Original / Edited** divider across the visible photo (double-click to reset to 50%).
- **Unified Non-Blocking Add-on Downloads:** All optional AI add-ons (**MobileCLIP2-S2**, **AI Object Eraser**, **RapidOCR**, and **Face Recognition**) now share a single background downloader with live progress, resumable retries, working **Cancel Download** controls, and streaming integrity verification that fixes 99% stalls on slower drives.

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
