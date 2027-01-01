# Essentials Photo Gallery — System Specification & Architecture (`docs/ARCHITECTURE.md`)

**Target System:** High-Performance 64-Bit Desktop Photo Management & Non-Destructive Editing Workstation (Python 3.13, PySide6 / Qt 6.12.0, OpenCV 5.0, NumPy 2.5.4, Pillow 13.0.0)  
**Inspiration & Heritage:** Authentic Windows Live Photo Gallery (WLPG) Wave 4 (2012) UX elevated with modern computer vision, biometric face clustering, interactive world map geotagging, 23+ dimension Boolean Smart Albums, multi-photo creation studio, and 32-bit perceptual image processing  
**Companion Documentation:**
- **[Image Editing & Multi-Photo Studio Engine (`editing_engine.md`)](editing_engine.md)**
- **[Scale Benchmarks 100k & 500k (`BENCHMARKS.md`)](BENCHMARKS.md)**
- **[Future Innovation Roadmap (`futureideas.md`)](futureideas.md)**

---

## 0. Executive System Goals & Scale Requirements

- **Library Scale:** Manage **500,000+ photos and videos** with sub-10ms catalog query/filtering and sustained **60 FPS** scrolling via `QListView` (`IconMode`) virtualization (`CatalogListModel` lightweight tuple store + asynchronous `QPixmap` LRU cache).
- **Zero Cloud / 100% Local Privacy:** Local SCRFD + ArcFace ONNX face recognition, lazy two-tier offline gazetteer (`275,630` populated places + `48,985` landmarks/parks), and local WAL-mode SQLite databases.
- **Non-Destructive Lifecycle:** Untouched originals are stashed in a centralized `<db_dir>/Original Images/YYYY-MM/<media_id>_<filename>` vault by default (`"vault:..."` relative references, or opt-in portable `<folder>/.OriginalFiles/` via `originals/storage_mode`) before on-disk writes; Tier-1 pure-Python lossless in-file XMP embedding covers **JPEG, PNG (`iTXt`), and WebP (`XMP `)**; optional Tier-2 in-file embedding via the **ExifTool v13.x** add-on covers **HEIC/HEIF/AVIF/JXL, TIFF, DNG, and MP4/MOV/M4V** (staying catalog-only with zero sidecars when ExifTool is not installed); BMP/GIF/AVI/MKV/WMV are always catalog-only; and proprietary camera RAW containers remain untouched with strictly opt-in `.xmp` sidecar sync (`metadata/write_raw_sidecars`).
- **Zero Main-Thread Blocking I/O:** Background worker pools handle directory scanning, thumbnail generation, live folder watching, face clustering, and XMP write-back.

---

## 1. Project Directory & Module Tree

```text
Gallery/
├── .github/workflows/
│   ├── release.yml                              # Build & Release Windows Installer (builds exe + publishes GitHub Release on v* tag push)
│   └── pages.yml                                # Deploy Website to GitHub Pages (rebuilds & deploys site/ on main push)
├── main.py                                      # Application bootstrap, codec init, QApplication lifecycle, QSS theme loader
├── README.md                                    # Project overview, download, quickstart & feature summary
├── RELEASES.md                                  # Release history matching GitHub Windows installer builds
├── requirements.txt                             # Python runtime dependencies
├── photogallery.spec                            # PyInstaller standalone 64-bit --onedir build specification
├── 1_build_exe.bat / 2_test_exe.bat             # Local-only debug scripts (official releases build via GitHub Actions on tag push)
├── 3_build_installer.bat / installer.iss        # Inno Setup 6 spec; 3_build_installer.bat is local-only debug (releases build via CI)
├── docs/
│   ├── ARCHITECTURE.md                          # Master system specification, schema & concurrency architecture
│   ├── CODE_HEALTH_AUDIT.md                     # Read-only AST maintainability, coupling & complexity audit baseline
│   ├── editing_engine.md                        # Unified Edit & Create engine spec (math, LUTs, Depth & Light, markup UX)
│   ├── BENCHMARKS.md                            # Verified 100k & 500k synthetic catalog benchmark report
│   ├── futureideas.md                           # Forward-looking roadmap (post-v0.40 backlog & feature concepts)
│   └── images/                                  # Screenshots referenced by README.md (excluded from PyInstaller dist)
├── db/
│   └── schema.sql                               # Complete SQLite DDL: WAL, R*Tree, closure tables, albums, indexes, triggers
├── assets/ & resources/
│   ├── fonts/                                   # Bundled SIL OFL variable font (Outfit.ttf + OFL.txt) for Year in Review typography
│   ├── gazetteer/                               # Lazy-loaded two-tier offline gazetteer (places.tsv.gz + landmarks.tsv.gz)
│   ├── icons/ & resources/icons/                # High-DPI UI icons, SVG vectors, app icon
│   ├── leaflet/                                 # Bundled Leaflet 1.9.4 + map_clusters_worker.js (zero-CDN offline map)
│   └── themes/                                  # wlpg_aero.qss, dark.qss, modern.qss
├── src/
│   ├── __init__.py
│   ├── version.py                               # Application version metadata, GitHub Releases update checker & installer downloader
│   ├── core/
│   │   ├── __init__.py
│   │   ├── af_area_parser.py                    # On-demand, LRU-cached EXIF SubjectArea & MakerNote AF box parser with ExifTool fallback (FocusPixel/FacePositions)
│   │   ├── date_repair.py                       # Qt-free filename/folder date parsing, batch date repair planning & suspect-date detection
│   │   ├── duplicate_finder.py                  # Exact hashing (incl. metadata-ignoring JPEG image-data hashing), pHash/dHash, 10-colour bitmask, progressive + semantic Find Similar, Preferred Folder keep rules
│   │   ├── edit_presets.py                      # Qt-free, cv2-free custom user edit preset store (atomic JSON, geometry stripping & apply helper)
│   │   ├── export_presets.py                    # Qt-free, cv2-free export preset store (4 built-ins, atomic JSON persistence & legacy QSettings migration)
│   │   ├── filename_template.py                 # Qt-free, cv2-free unified filename template & naming engine (metadata tokens, transforms & rename_presets.json)
│   │   ├── exiftool_service.py                  # Zero-boot-cost lazy ExifTool v13.x `-stay_open` service, in-memory resolved path cache, 180s idle shutdown, photo/video camera & enthusiast read/write helpers & SourceForge add-on downloader
│   │   ├── face_engine.py                       # InsightFace SCRFD + ArcFace ONNX wrapper (session-cached, detection+recognition) & OpenCV fallback
│   │   ├── face_matcher.py                      # NumPy N×512 BLAS cosine similarity & incremental cluster centroids
│   │   ├── gazetteer_data.py                    # Fallback built-in offline gazetteer (12,800+ world cities & UK settlements)
│   │   ├── geotag_resolver.py                   # Two-tier offline gazetteer, cos(lat) KD-tree + landmark radius matching, Photon/Nominatim hybrid search & 100 m reverse cache
│   │   ├── gps_matcher.py                       # Companion phone/GPX timestamp-to-GPS correlation & Δt clock-drift calibration
│   │   ├── highlights_scorer.py                 # Qt-free/cv2-free Best Shots v2 two-stage scorer (EXIF noise/bokeh/shutter, CLIP-IQA, exposure, eye-band face focus, burst winner picking)
│   │   ├── import_engine.py                     # Qt-free, cv2-free smart import engine (source discovery incl. Windows 11 Phone Link, cloud-safe scan, 3-tier dedup, RAW+JPEG pairing, templates, atomic copy/move/backup)
│   │   ├── lan_phone_transfer.py                # Qt-free, cv2-free, stdlib-only local Wi-Fi QR encoder (ISO/IEC 18004 V1-V10 EC M), LAN IP discovery & token-gated streaming HTTP upload server
│   │   ├── metadata_reload.py                   # Qt-free cloud-safe reload of file-backed EXIF/XMP/sidecar/ExifTool metadata preserving catalog-only state
│   │   ├── ocr_engine.py                        # Multi-backend offline OCR (Tesseract, RapidOCR, Windows OCR) with zero-session `peek_available_backend()`
│   │   ├── originals_vault.py                   # Qt-free centralized Original Images vault, portable `vault:` resolution, pruning & `.OriginalFiles` consolidation
│   │   ├── picasa_importer.py                   # Direct-INI & batched cloud-safe .picasa.ini / contacts.xml importer (boilerplate filter, named-only faces, recovery, chunked commits)
│   │   ├── query_parser.py                      # Pure-Python hybrid natural-language query parser (boolean NOT/AND/OR, quotes, calendar day/date-range parsing, full rating ranges, flexible dates, ISO/f//mm/MP/size, camera/lens/film matching) & live-visible CatalogEntityIndex
│   │   ├── scheduled_backup.py                  # Optional scheduled catalog DB backups with automatic rotation
│   │   ├── screenshot_detector.py               # 3-layer Split Docs/Screenshots classifier (`doc_override`, Layer 2 pixels, split Layer 3 CLIP, bypass rules)
│   │   ├── semantic_engine.py                   # Optional MobileCLIP2-S2 ONNX + BPE tokenizer, 3-template text ensembling, boolean OR/NOT scoring & RRF fusion
│   │   ├── smart_search_to_album.py             # Pure converter mapping ParsedSearchQuery constraints to SmartAlbumDialog rule payloads
│   │   ├── subject_catalog.py                   # 100 built-in categorized AI Subject presets (incl. 6 Documents sub-categories) + custom prefs store
│   │   ├── trip_clustering.py                   # O(N) temporal & geographic trip/event clustering engine
│   │   ├── year_in_review.py                    # Qt-free offline Year in Review analytics engine, showcase slides (Favourites, #2/#1 People, #1 Subject), archetypes, 24h clock, candidate pools & slide overrides
│   │   └── year_in_review_copy.py               # Qt-free deterministic narrative storytelling copy engine for Year in Review slides
│   ├── db/
│   │   ├── __init__.py
│   │   ├── album_filter_ops.py                  # Union SQL builder for single and multi-selected Static Albums & Smart Albums
│   │   ├── connection.py                        # DualDatabaseEngine: WAL connections, schema migrations, relocatable DBs & PRAGMA quick_check
│   │   ├── filmstrip_queries.py                 # Batched filmstrip override query (`fetch_filmstrip_records_by_ids`) & short-circuiting `compute_restricted_person_ids()`
│   │   ├── folder_tree_ops.py                   # Extracted Navigation Pane folder move/copy/tree DB helpers (incl. path-aware descendant cascade & parent policy inheritance)
│   │   ├── geotag_ops.py                        # Library-place suggestions, home-centroid proximity bias & 100 m reverse_geocode_cache DB helpers
│   │   ├── hybrid_sql_filters.py                # Hybrid Search v2 & EXIF facet SQL WHERE/count/rule helpers (exclusions, OR-groups, quoted phrases, camera/lens/film_mode filters, full metadata literal search, open date & byte-size bounds)
│   │   ├── import_history_ops.py                # Persistent import_history ledger & 3-tier duplicate index mixin for CatalogRepository
│   │   ├── picasa_repo_ops.py                   # Per-folder Picasa import, dismiss, and unresolved-face recovery DB helpers
│   │   ├── library_maintenance_ops.py           # Qt-free, cv2-free Library Maintenance built-in smart album queries & SQL predicates
│   │   ├── repository.py                        # CatalogRepository: faceted EXIF/Colour queries, map cells, stacks (re-exports ThumbnailRepository & smart_album_compiler)
│   │   ├── smart_album_compiler.py              # Qt-free, cv2-free pure SQL compiler for Boolean Smart Album rules across 23+ dimensions
│   │   ├── thumbnail_repository.py              # Qt-free, cv2-free ThumbnailRepository & chunking helper for thumbnails.db WebP blobs
│   │   ├── category_cover_queries.py            # Qt-free/cv2-free Places, Cameras, and Subjects bucket & cover-candidate queries
│   │   └── timeline_queries.py                  # Qt-free indexed timeline & calendar density aggregation queries (pre-1970 UTC-safe, log-scaled heatmap buckets)
│   ├── imaging/
│   │   ├── __init__.py
│   │   ├── film_looks.py                        # Vectorized float32 NumPy/OpenCV film simulations & 6 curated looks (lazy-imported by opencv_engine)
│   │   ├── image_loader.py                      # Next-gen codecs (HEIC/HEIF/AVIF/JXL), magic-byte sniffing & Display P3 -> sRGB conversion
│   │   ├── hdr_detector.py                      # Pure-Python Ultra HDR (gain-map JPEG) APP1/APP2 header detector (cloud-only safe)
│   │   ├── live_photo.py                        # Samsung/Pixel Motion Photo EOI/XMP tail detector & Apple Live Photo .MOV pairing
│   │   ├── look_catalog.py                      # Pure-stdlib Qt-free, cv2-free LookSpec catalog, aliases & canonical_look_id() shared by Ribbon & Fine Tune
│   │   ├── opencv_engine.py                     # 32-bit float/LUT tone engine, .cube 3D LUTs, perspective homography, recipe merge & stage cache
│   │   ├── recipe_constants.py                  # Lightweight PhotoAdjustmentRecipe dataclass & defaults imported cleanly at cold boot without cv2
│   │   ├── recipe_persistence.py                # Qt-free, cv2-free versioned recipe_json envelope, LUT validation & mtime_ns:size file fingerprinting
│   │   ├── raw_fast_thumb.py                    # Pure-Python Tier-0 bounded TIFF/IFD embedded JPEG extractor (bypasses rawpy)
│   │   ├── raw_zoom_helper.py                   # Zero-UI 100%+ RAW zoom heuristic upgrading small previews to full sensor demosaic
│   │   ├── relight_presets.py                   # Lightweight Qt-free Depth & Light 2.0 relighting preset constants
│   │   ├── video_frame_capture.py               # Still-frame extraction from video playback with offset EXIF capture date & GPS
│   │   ├── video_trim.py                        # Qt-free, cv2-free lossless FFmpeg video trim engine, shared FFmpeg discovery & atomic staging
│   │   ├── wic_decoder.py                       # Qt-free pure-ctypes COM IWICImagingFactory JPEG XR (.jxr/.wdp/.hdp) decoder with HDR Reinhard tone mapping & scaler
│   │   ├── create_tools.py                      # Panorama stitcher (ICE crop), Collages, Then & Now, Photo Fuse
│   │   ├── creative_effects.py                  # Depth & Light 2.0 (optional Depth Anything V2 ONNX add-on, 3D normals, virtual lights, bokeh, haze), Color Pop, LaMa inpainting
│   │   ├── photo_movie.py                       # Qt-free Photo Movie / Motion Reel engine (Ken Burns, Ambient Backdrop, Outfit titles/captions, FFmpeg H.264/AAC & GIF/WebP export)
│   │   ├── web_gallery.py                       # Qt-free, cv2-free offline HTML5 Web Gallery engine (EXIF/GPS-stripped sRGB encoder, masonry/mosaic/grid, lightbox & atomic folder/ZIP/single-HTML export)
│   │   ├── year_in_review_html.py               # Qt-free/cv2-free cinema offline HTML5 story player & exporter (ambient mood backdrop, straddling transitions, Replay curtain, host bridge)
│   │   ├── year_in_review_motion.py             # Qt-free/cv2-free beat-synced per-element RGBA motion scene builder shared by MP4 & HTML5 story exporters
│   │   ├── year_in_review_renderer.py           # Qt-free Pillow/NumPy 16-slide Year in Review renderer (6 palettes incl. Vibrant Recap & Nocturne Aura, bundled Outfit font, 3 aspects, privacy mode & atomic export)
│   │   ├── year_in_review_video.py              # Qt-free Year in Review dynamic motion-graphics MP4 exporter (function-local cv2, FFmpeg H.264 + optional AAC audio mux, linear-light blurred cuts & VideoWriter fallback)
│   │   └── year_in_review_visuals.py            # Qt-free Pillow/NumPy editorial visual primitives (gradients, tilted cards, scalloped date badges, scrims & swatch contrast)
│   ├── ui/
│   │   ├── __init__.py
│   │   ├── album_delete_helper.py               # Multi-album and Smart Album confirmation & delete helpers extracted from main_window
│   │   ├── albums_view.py                       # AlbumsView: Stack preview cards with dynamic Smart Album covers, cached-first top-20 selection & async cover backfill
│   │   ├── async_ui_workers.py                  # Lightweight QRunnable workers for async Smart Album counts & large multi-selection tag summaries
│   │   ├── app_state_helper.py                  # Persistence helpers for grid/view preferences & unified `EssentialsPhotoGallery` `QSettings` migration
│   │   ├── batch_people_view.py                 # Virtualised face grid: 88–220 px zoom resizing, inline section selection actions (Confirm Selected / Not This Person), in-place reconciliation, async fetch worker & coalesced rematch
│   │   ├── batch_people_zoom_helpers.py         # MainWindow zoom slider / ribbon / shortcut sync helpers for BatchPeopleView
│   │   ├── batch_rename_dialog.py               # Token-driven Batch Rename dialog with Windows validation, XMP sync & atomic rollback
│   │   ├── best_shots_helper.py                 # BestShotsController, async _BestShotsWorker, Strict/Balanced/Broad presets, progressive two-stage delivery, animated Scoring…/Refining… pill, Cancel & Save as Album helper
│   │   ├── bottom_filmstrip_dock.py             # Animated bottom Filmstrip dock with attached pull-tab, skip-reset navigation fast path, batched `get_filmstrip_records_by_ids()`, cached override records & async visible + ±6 thumbnail backfill into `thumbnails.db`
│   │   ├── compare_view.py                      # CompareMediaView: Multi-photo Light Table (2-Up, 3-Up, Quad, Wipe slider, Sync zoom, Minimap, Lens/Film EXIF diff & AF overlay)
│   │   ├── compare_widgets.py                   # Extracted Compare helpers: async decode/overlay workers, EVF AF bracket & mini RGB histogram painters, virtualized CompareFilmstripBar
│   │   ├── create_studio/                       # Integrated full-window Create Studio workspaces (base, panorama, collage, photo_fuse, colour_pop, photo_movie, web_gallery_workspace, year_in_review, year_in_review_story_player, year_in_review_workers, shared_widgets, workers)
│   │   ├── crop_tool.py                         # Interactive Rule-of-Thirds CropOverlayItem with Guided Upright 4-line perspective, fixed-ratio bounds & Uncrop
│   │   ├── customize_subjects_dialog.py         # Searchable categorized checklist & inline custom-topic dialog for AI Subjects
│   │   ├── change_time_dialog.py                # Upgraded Change Time Taken dialog with smart auto-fill, live Before -> After preview & opt-in direct file write
│   │   ├── date_heatmap_popover.py              # Consolidated Find -> Date taken two-column calendar density heatmap popover (presets, Days/Months/Years, Shift+Click range, Any year)
│   │   ├── dialogs.py                           # FirstRunSetupWizard, UnsavedChangesDialog, PasteAdjustmentsDialog, UpdateAvailableDialog, About, Options & Time Shift (re-exports ExportDialog)
│   │   ├── export_dialog.py                     # ExportDialog / ResizePhotoDialog, 1-click Export preset submenu helper & background _ResizeWorker
│   │   ├── filename_template_widget.py          # Shared ThemeTokens-styled metadata token menu & CompactIntLineEdit for Batch Rename and Export
│   │   ├── duplicate_finder_dialog.py           # Side-by-side comparison workspace, auto-select & preferred-folder rules, Recycle Bin delete
│   │   ├── duplicate_finder_focus.py            # Virtualized Side-by-Side triage stage, storage savings bar, synchronized zoom/pan & inline video playback
│   │   ├── duplicate_finder_grid.py             # Virtualized Grid duplicate view (`QListView` + `_DupGridModel` + `_DupGridDelegate`) with viewport-only thumbnail loading
│   │   ├── import_workspace/                    # Full-window lazy Import Workspace (import_view, import_grid, import_panels, import_ribbon, import_preview, import_complete_dialog, import_ingest, lan_transfer_panel, tag_completer, cloud_sources_tree)
│   │   ├── duplicate_finder_widgets.py          # Extracted Duplicate Finder card/cluster widgets (`_FlowLayout`, `_ImageComparisonCard`, `DupGroupCluster`, `_WLPGSectionHeader`)
│   │   ├── edit_presets_ui.py                   # ThemeTokens-styled Custom User Edit Preset dialogs, rename/delete prompts & viewer apply/preview helpers
│   │   ├── exiftool_enrichment_helper.py        # 150ms debounced photo/video ExifTool enrichment, automatic new-import RAW/video worker & pausable library backfill
│   │   ├── external_open_helper.py              # Standalone external "Open with" sibling-navigation mode without polluting catalog.db
│   │   ├── face_crop_async_helper.py            # Off-thread `_FaceCropRunnable` / `_SaveFaceThumbRunnable` workers for right-pane face crop decoding & caching
│   │   ├── folder_clipboard_ops.py              # Extracted Navigation Pane folder drag-and-drop & clipboard Paste handlers
│   │   ├── folder_breadcrumb.py                 # FolderBreadcrumbWidget: single-row clickable folder/ancestor breadcrumb with `…` menu & Explorer/copy context menu
│   │   ├── folder_manager_dialog.py             # Picasa-style Folder Manager (Scan Always/Once/Exclude, clickable Faces/OCR/AI/Private, auto-cascade, Private PIN, on-demand Relink / Locate Folder, offline cues & filename-match checks)
│   │   ├── geotag_input.py                      # Extracted WLPG Geotag input with library/Photon autocomplete, terminal statuses & fallback actions
│   │   ├── geotag_refine_helper.py              # Non-blocking undoable batch 'Refine location (Online)' helper (~100 m grid deduplicated)
│   │   ├── gps_match_dialog.py                  # Companion Phone & GPX Track GPS Matching dialog
│   │   ├── grid_model.py                        # CatalogListModel (O(log G) binary-searched collapsible section headers)
│   │   ├── grid_scrim_overlay.py                # Bottom gradient scrim detail overlay for Tiles/Mosaic/Masonry photo layouts
│   │   ├── grid_view.py                         # ThumbnailGridView (QListView IconMode), MediaCardDelegate (WLPG chevrons, Flags, Favourites, optional monochrome badges, stacks)
│   │   ├── group_scrubber_rail.py               # Standalone mode-aware Right-Edge Group Index Scrubber (Years/Months, A–Z, Optical labels, Colour swatches)
│   │   ├── grid_quick_edit_helper.py            # Gallery-mode Quick Adjustments & zero-disk-I/O live hover previews (`GridQuickEditPreviewController`, `apply_quick_edit_in_grid`, `revert_selection_in_grid`)
│   │   ├── hover_preview_controller.py          # Single-controller hover preview animating GIF, animated WebP & Video cards cleanly on hover
│   │   ├── icon_provider.py                     # Multi-theme vector/raster icon provider (Aero, Fluent, Minimalist)
│   │   ├── image_basket.py                      # Lazy-loaded Image Basket tray widget, hover-remove delegate, pull-tab & session controller hosted on BottomFilmstripDock Page 2
│   │   ├── left_nav_dock.py                     # LeftNavigationDock: Albums, Folders, Dates, Places, Tags (AND/OR/NOT), People, Ratings, Cameras & Subjects
│   │   ├── legacy_widgets.py                    # Shared lightweight legacy UI helper widgets extracted from dialogs & docks
│   │   ├── library_status_banners.py            # Non-blocking ThemeTokens banners for offline roots & mass-disappearance safety-brake alerts (QSettings quiet-offline prefs)
│   │   ├── main_window.py                       # PhotoGalleryMainWindow: Central coordinator, thread pools, status bar & shortcuts (delegates to focused controllers)
│   │   ├── main_window_albums.py                # Extracted Static & Smart Album creation, rename, cover picker, delete & rule-builder handlers
│   │   ├── main_window_commands.py              # Extracted QUndoCommand classes, background backfill/preload workers & _FramelessResizeFilter
│   │   ├── main_window_file_ops.py              # Extracted file mutation, rename, rotate, Recycle Bin delete, copy, resize/export & print controller
│   │   ├── main_window_map_controller.py        # Extracted lazy WorldMapView controller & map filter synchronization helpers
│   │   ├── main_window_nav_helpers.py           # Extracted section-scoped nav dirty tracking, scope bar/filters, People entry filter clear & hierarchical Esc navigation
│   │   ├── main_window_people.py                # Extracted People, Face Detection, Face Crop & Batch People handlers
│   │   ├── main_window_settings_controller.py   # Extracted Settings dialog, First-Run Wizard, Fresh Start reset, Private Folders, orphan-tag cleanup, Subjects & Find Similar controller
│   │   ├── main_window_stacks.py                # Extracted Photo Stacks, Thumbnail Badge visibility & Spacebar Quick Preview handlers
│   │   ├── main_window_wiring.py                # Extracted status bar builder & signal/slot wiring helpers
│   │   ├── main_window_workers_controller.py    # Extracted folder scanning, watcher delta flush, OCR/Semantic/backfill/add-on workers, pause toggle, worker monitor & startup update/integrity checks
│   │   ├── map_view.py                          # WorldMapView: QWebEngineView + bundled Leaflet + gallerythumb:// + Web Worker Supercluster
│   │   ├── markup_assets.py                     # Pure-vector QPainter geometry & sticker painters (extended 16 stickers & 12 shapes)
│   │   ├── markup_overlay.py                    # MarkupOverlayView: Select/move/rotate, Pen, WYSIWYG Text (incl. step_badge), 12 Shapes, Lines, Obscure, 16 Stickers, Magnify & Stamp
│   │   ├── media_viewer.py                      # SingleMediaViewer: Async proxy/master studio, ±2 neighbor prefetch hits, Lock zoom & double-click 1:1↔Fit, video & offline preview (delegates Save, Spot Fix, Markup, Face Tagging, Events, Crop & Depth & Light to controllers)
│   │   ├── media_viewer_theme.py                # Extracted ThemeTokens QSS, offline pill, floating toolbar theme, checkerboard, HUD/filmstrip & EVF AF bracket path helpers for SingleMediaViewer
│   │   ├── options_dialog.py                    # Options dialog tab builders (Add-ons lifecycle, Database stats/backups/maintenance, ElidedPathField & FaceRecognitionOptionsTab)
│   │   ├── people_autocomplete.py               # `RankedPeopleCompleter`: prefix-first, photo-count-weighted autocomplete for people tagging
│   │   ├── people_directory_view.py             # PeopleDirectoryView: hosts `VirtualizedPeopleGridCanvas` + `_AvatarDecodeWorker`, dirty-flag repeat-visit cache & unnamed clusters
│   │   ├── people_grid_canvas.py                # Single virtualized `QPainter` canvas (`VirtualizedPeopleGridCanvas`) for 60 FPS Named People grid, drag-to-merge & instant 4-theme repainting
│   │   ├── person_header_bar.py                 # Timeline strip with 1-click [Confirm all] verification
│   │   ├── picasa_auto_prompt.py                # Unified non-blocking Picasa discovery banner & coalescing async scanner/importer (ask/auto/never)
│   │   ├── picasa_folder_table_model.py         # Virtualized, filterable QAbstractTableModel for 1,000+ Picasa library folders
│   │   ├── picasa_import_dialog.py              # Unified 4-theme Google Picasa import hub (`My Library` / `Specific Folder…`, live counts, single contacts.xml picker)
│   │   ├── portable_drive_controller.py         # Live WM_DEVICECHANGE portable-drive eject/remove/arrival coordinator & auto-relink worker (zero main_window imports)
│   │   ├── print_dialog.py                      # Photo print layout & contact sheet dialog
│   │   ├── properties_dialog.py                 # Two-tab Properties dialog (General + searchable read-only All Metadata with async load & Python fallback)
│   │   ├── query_interpretation_bar.py          # Interactive Smart Search pill strip (NOT/OR/quote/size badges, Save as Smart Album), strictness slider & async two-stage controller
│   │   ├── quick_preview_async_helper.py        # Bounded off-thread preview decoder pool and cloud-safe decode helpers for QuickPreviewDialog
│   │   ├── quick_preview_dialog.py              # Spacebar QuickLook preview popover for rapid Grid View culling
│   │   ├── bug_report_helper.py                 # Disk-only add-on probe, anonymous GitHub bug report launcher, and logs folder opener
│   │   ├── ribbon_action_dispatcher.py          # Extracted central ribbon/menu action router (`dispatch_ribbon_action`)
│   │   ├── ribbon_detail_sync.py                # Per-layout View -> Show details profile sync (Grid vs. Tiles/Mosaic/Masonry)
│   │   ├── ribbon_flyout.py                     # Office-style collapsed-ribbon floating flyout controller (`RibbonFlyoutController`) across all 4 themes
│   │   ├── ribbon_menus_helper.py               # Extracted menu builders (View Theme/Icons, Find Subjects, Find Media type split, Doc override menus)
│   │   ├── ribbon_context_tabs.py               # Extracted contextual ribbon tab builders (Batch People, Compare, Duplicates, Map, Create Studio, Crop) built lazily on first mode entry
│   │   ├── ribbon_markup_tab.py                 # Extracted Markup contextual ribbon tab builder, theme updater & state-sync helpers
│   │   ├── ribbon_qat_helpers.py                # Shared Quick Access Toolbar action-map, Albums button/action & right-click view-toggle helpers
│   │   ├── ribbon_qss.py                        # Pure QSS stylesheet builders (Aero, Dark, Fluent, File menu, corner & immersive buttons)
│   │   ├── ribbon_toolbar.py                    # RibbonToolbar: Integrated Title Bar, QAT (with right-click pinning), corner Light/Dark toggle (`btn_ribbon_theme_toggle`) & `Update available (vX.Y.Z)` notice (`btn_ribbon_update_badge`), streamlined Home/Edit/Find (compact File details column + Best shots toggle + consolidated Date taken heatmap popover)/Create/View (Group/Sort, Views ▾, Theme ▾, Zoom + Lock zoom) & contextual tabs
│   │   ├── ribbon_widgets.py                    # Standalone ribbon sub-widgets, menus, carousels & icon helpers (re-exported by ribbon_toolbar.py)
│   │   ├── right_dock_widgets.py                # Standalone right-inspector sub-widgets (sliders, histogram, tone curve, face/tag chips & click-to-edit controls)
│   │   ├── right_tag_dock.py                    # TagAndCaptionDock: Info (Ctrl+I, interactive FolderBreadcrumbWidget, clickable Camera/Lens/Film pivot links, filename right-click Rename/Copy file path & async local-file face crop offload), Fine Tune (Ctrl+F), Depth & Light 2.0, hidden histogram short-circuit & ranked people autocomplete
│   │   ├── search_scope_bar.py                  # 2-row SearchScopeBar: search input + Smart toggle, clickable + / / OR/AND toggle, removable Subject: chip, Quick Filter/Sort/lazy Group pills, Find Similar slider & cached `has_any_film_mode()`
│   │   ├── secondary_view_factory.py            # Lazy view factory & signal wiring keeping SingleMediaViewer/TimelineView/YearInReviewWorkspace/cv2 out of cold boot
│   │   ├── shortcuts_dialog.py                  # KeyboardShortcutsDialog: searchable F1 shortcut sheet & type-to-filter Alt+1..9 Quick-Tag configurator
│   │   ├── single_instance.py                   # Per-user QLocalServer/QLocalSocket single-instance IPC handoff & primary-window activation/routing
│   │   ├── slideshow_view.py                    # FullscreenSlideshowDialog: Ken Burns Pan/Zoom, Cross-fade & HUD
│   │   ├── smart_album_dialog.py                # SmartAlbumDialog: Interactive Boolean rule builder with EXIF SteppedRangeSlider & live match preview
│   │   ├── smart_album_visibility.py            # Shared QSettings visibility toggles, colourful 2× DPR broom/maintenance icons & checkable submenu builder for built-in Smart Albums
│   │   ├── split_curtain.py                     # Shared image-constrained Split-Curtain Compare state (full 0.0..1.0 edge drag & auto-off guards), chrome painter & viewer overlay
│   │   ├── tag_hierarchy_dialog.py              # Interactive 2-column tag tree editor, Alt+1..9 shortcut badges, Delete tag & Duplicate Root Tags merger
│   │   ├── tag_someone_dialog.py                # Ranked-autocomplete face-tagging dialog with fade-out & click-outside dismissal
│   │   ├── theme_tokens.py                      # Centralized ThemeTokens (Light Aero, Light Modern, Dark Studio, Dark Modern), shared `draw_chevron()` / `make_chevron_icon()`, Gallery-matched `scrollbar_qss()`, universal tooltip filter & shared uiRole popup/chrome QSS
│   │   ├── category_grid_view.py                # Lazy-loaded shared visual cover-card browser for Places, Cameras, and Subjects
│   │   ├── timeline_view.py                     # Mylio-style Visual Timeline View (decade-grouped Years grid, adaptive Months + 365-day heatmap, face-aware async covers & cover cycling)
│   │   ├── trash_helpers.py                     # Non-destructive Recycle Bin deletion, sidecar/backup cleanup & failure warning helpers
│   │   ├── video_playback_helper.py             # BoundedVideoWidget sizing guard, video/Motion Photo playback controls, frame export, context menu, handle release for safe Windows delete/rename & video_playback.log diagnostics
│   │   ├── video_trim_controller.py             # Dual-handle TrimRangeSlider, VideoTrimBar, background FFmpeg trim worker & catalog upsert controller for Single Image View
│   │   ├── view_scroll_memory.py                # In-session 128-entry LRU scroll, selection & focus memory per FilterQuerySpec view (silent restore, layout-change anchor fallback)
│   │   ├── viewer_crop_controller.py            # Extracted crop, aspect-ratio presets, straighten, perspective, flip & AI Expand controller for SingleMediaViewer
│   │   ├── viewer_depth_light_controller.py     # Extracted _VirtualLightGizmoItem, Depth & Light 2.0 relighting/bokeh/haze, subject cutout & region-mask brush controller
│   │   ├── viewer_event_handler.py              # Extracted SingleMediaViewer event filter, escape-key handling & right-click context menu builder
│   │   ├── viewer_face_tagging.py               # Extracted face-overlay items, inline naming/tagging popups & face-tagging / adjust controller
│   │   ├── viewer_markup_controller.py          # Extracted Markup, Magnifier Callout, Stickers/Stamps, selection/rotation handles & inline text editor controller
│   │   ├── viewer_prefetch_cache.py             # Bounded LRU ±2 neighbor prefetch cache (<=7 entries / 128 MB, 2-thread pool, cloud-only guard), Lock-zoom framing & double-click 1:1↔Fit helpers
│   │   ├── viewer_retouch_controller.py         # Spot Fix (Blemish, LaMa Object Eraser, Red Eye), 1:1 brush cursor cache, Shift+Drag straight-line healing, async workers & PixelArrayUndoCommand
│   │   ├── viewer_save_helper.py                # Save over original (centralized Original Images vault / opt-in .OriginalFiles backup), Save as Copy, UnsavedChangesDialog guard, RecipeUndoCommand, _AlphaCutoutUndoCommand, RevertToOriginalUndoCommand & face-box crop healing
│   │   ├── welcome_overlay.py                   # Theme-aware 3-card WelcomeEmptyOverlay for empty libraries
│   │   ├── win32_frame.py                       # Windows 11 DWM frameless window & custom title bar integration
│   │   ├── wlpg_icons.py                        # Pure-leaf procedural WLPG Aero vector icon painter, stickers & avatar helpers
│   │   └── zoom_minimap.py                      # ZoomMinimapOverlay: corner viewport navigator (>100% zoom)
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── downloader.py                        # Shared resumable HTTP Range + SHA-256 X-Linked-Etag add-on downloader
│   │   ├── export_metadata.py                   # Pure-Python EXIF/XMP export & viewer save metadata hygiene (LensSpecification formatting, IFD1 stripping, RAW EXIF reconstruction, catalog baking)
│   │   ├── freeze_watchdog.py                   # Main-thread GUI stall watchdog & diagnostic stack logger
│   │   ├── geotag_resolver.py                   # Compatibility bridge to src.core.geotag_resolver
│   │   ├── media_metadata.py                    # Pure-Python EXIF, IPTC, MP4 mvhd/tkhd & filename timestamp metadata extraction
│   │   ├── paths.py                             # Unified `EssentialsPhotoGallery` AppData/legacy migration, relocatable DB path helpers, Windows Known Folder / OneDrive Pictures resolution, cloud-only & offline-volume detection
│   │   ├── volume_identity.py                   # Qt-free/cv2-free Win32 volume GUID/serial/label inspection, WM_DEVICECHANGE drive decoding & drive-letter remap resolver
│   │   ├── runtime_helpers.py                   # Lightweight CancellationFlag, `safe_fromtimestamp()` / `safe_to_timestamp()` Windows pre-1970 date helpers & shared runtime helpers imported cleanly at cold boot
│   │   ├── scan_logger.py                       # Persistent scan & native crash breadcrumb (`ScanCrashTrace`) logger (pure non-UI)
│   │   ├── shell_thumbnail.py                   # Windows Shell IShellItemImageFactory non-hydrating cloud thumbnail provider (`WTS_E_EXTRACTIONPENDING` status)
│   │   ├── wpd_mtp.py                           # Native Windows Portable Devices (WPD) COM MTP/PTP camera & smartphone I/O
│   │   ├── sidecars.py                          # Qt-free, cv2-free RAW developer companion sidecar helpers (.xmp, .dop, .pp3, .arp, .gcd) for Move, Copy, Rename, and Trash
│   │   ├── xmp_parser.py                        # Canonical pure-Python XMP packet/sidecar parser (incl. PNG iTXt, WebP XMP & GPSCoordinate) & EXIF/ISO datetime normalizer
│   │   └── xmp_writer.py                        # Qt-free, cv2-free XMP packet builder, XMP GPSCoordinate formatter, lossless JPEG/PNG/WebP XMP injectors & MakerNote-safe in-place EXIF DateTimeOriginal patcher
│   └── workers/
│       ├── __init__.py
│       ├── addon_download_worker.py             # Shared non-blocking background Add-on downloader (LaMa, Depth Anything V2, RapidOCR, InsightFace buffalo_l, ExifTool v13.x)
│       ├── album_cover_worker.py                # Bounded generation-guarded QRunnable backfilling missing static/smart album cover WebP thumbnails into thumbnails.db
│       ├── face_worker.py                       # 3-stage ONNX face detector, 96x96 WebP crop extractor & backfill
│       ├── focal35_backfill_worker.py           # Asynchronous background backfill for media.focal_length_35mm 35mm-equivalent focal length
│       ├── folder_watcher.py                    # Startup delta reconciliation & QFileSystemWatcher fallback (Windows delegates to Win32SubtreeWatcher in win32_dir_watcher.py)
│       ├── ocr_worker.py                        # Background OCR FTS5 indexing worker respecting per-folder policies
│       ├── scanner_thumb_worker.py              # FolderSyncWorker & ThumbnailDecodeWorker (QImageReader, Tier-0 RAW, Next-Gen, OpenCV, signatures & color_mask)
│       ├── semantic_worker.py                   # Two-phase idle MobileCLIP2-S2 worker (cached thumbnails first, then cloud-safe local still fallback honoring scan_semantic & volume_offline = 0) into semantic_vectors.db
│       ├── signature_backfill_worker.py         # Low-priority two-phase backfill of media_signatures (pHash/dHash/LAB Haar/color_mask): cached thumbnails first, then cloud-safe local still fallback honoring volume_offline = 0
│       ├── thumb_scheduler.py                   # Two-tier viewport-center priority scheduler & ThumbnailWriteCoalescer
│       ├── win32_dir_watcher.py                 # Minimal-root Windows ReadDirectoryChangesW subtree watcher (zero subfolder handles)
│       └── xmp_sync_worker.py                   # MetadataSyncDaemon: Tier-1 lossless JPEG/PNG/WebP XMP, optional Tier-2 ExifTool HEIC/AVIF/JXL/TIFF/DNG/MP4/MOV + video lock deferral, opt-in RAW sidecars
└── tests/                                       # Automated pytest regression suites (292 suites incl. test_architecture_boundaries.py) & scale benchmark harness
```

---

## 2. Dual-Database Storage Architecture (`catalog.db` & `thumbnails.db`, + Optional `semantic_vectors.db`)

SQLite WAL mode (`PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA busy_timeout = 5000;`) isolates bulk thumbnail BLOB caching and optional AI vectors from sub-10ms relational, spatial, and Boolean Smart Album metadata queries. See complete DDL in [`db/schema.sql`](../db/schema.sql).

```text
+-----------------------------------------------------------------------------------------+
|                                    User Application                                     |
+------------------------+-------------------------------+--------------------------------+
                         |                               |
                         v                               v
+---------------------------+       +-----------------------------+       +-------------------------------+
|        catalog.db         |       |        thumbnails.db        |       |  semantic_vectors.db (Opt.)   |
| (Metadata, Vectors, Rules)|       |  (WebP BLOBs & Signatures)  |       |  (MobileCLIP2-S2 Float16 AI)|
+---------------------------+       +-----------------------------+       +-------------------------------+
| - folders                 |       | - thumbnails                |       | - semantic_vectors            |
| - media (incl. EXIF/geo)  |       |   (384px HiDPI / 2048px pano)|       |   (512-d float16 embeddings)  |
| - albums & album_items    |       | - face_thumbnails           |       | - subject_vectors             |
| - smart_albums            |       |   (96x96 portrait crops)    |       |   (calibrated concept cache)  |
| - tags & tag_closure      |       | - media_signatures          |       | - semantic_meta               |
| - media_tags              |       |   (pHash/dHash/Haar/color)  |       |   (model_id & embedding_dim)  |
| - people & media_people   |       +-----------------------------+       +-------------------------------+
| - face_rejected_sugg.     |
| - saved_places            |
| - reverse_geocode_cache   |
| - import_history          |
| - media_rtree (Spatial)   |
+---------------------------+
```

### 2.1 `catalog.db` Schema & Specialized Indexes
- **`folders`**: `(id, path UNIQUE, name, parent_id, mtime, is_favourite, scan_faces, scan_ocr, scan_semantic, is_private, monitor_mode, volume_offline, volume_guid, volume_serial, volume_label, picasa_imported_mtime, picasa_dismissed_mtime, picasa_unresolved_faces)`
- **`media`**: `(id, folder_id, filename, ext, size, mtime, date_taken, added_at, rating, flag, is_favourite, is_rejected, doc_override, width, height, orientation, lat, lon, location_name, location_country, location_state, location_city, caption, camera_make, camera_model, lens_model, film_mode, shutter_count, exiftool_enriched, author, exposure_time, f_number, focal_length, focal_length_35mm, iso, published, is_video, duration_ms, video_codec, video_fps, original_backup_path, edited_at, recipe_json, recipe_file_sig, metadata_dirty, face_scan_version, ocr_text, ocr_scan_version, is_missing, stack_parent_id, live_companion_for_id, is_hdr)` (`added_at` permanently tracks first import/discovery timestamp with `idx_media_added_at` and `backfill_media_added_at_v1`; `doc_override`: `NULL` auto, `0` excluded, `1` document, `2` screenshot; `idx_media_doc_override`)
- **`media_ocr_fts`**: SQLite FTS5 external-content virtual table (`content='media'`, `tokenize='unicode61 remove_diacritics 2'`) indexing `ocr_text`, `caption`, and `filename` via `INSERT`/`UPDATE`/`DELETE` synchronization triggers so Find Tab queries match visible text inside screenshots, signs, documents, and whiteboards in `< 5 ms`.
- **`albums` & `album_items`**: Static albums `(id, name UNIQUE, description, cover_media_id, created_at)` joined via `album_items(album_id, media_id, sort_order)` with cascading delete (`ON DELETE CASCADE`) so removing an item from an album never deletes the photo file or catalog entry.
- **`smart_albums`**: `(id, name UNIQUE, rules_json, created_at)` storing JSON rule specs compiled into parameterized SQL (`compile_smart_album_where`) across **23+ dimensions** (`people`, `face_count`, `tag`, `place`, `time_of_day`, `on_this_day`, `date_taken`, `date_added`, `year`, `month`, `camera`, `camera_make`, `lens_model`, `film_mode`, `iso`, `focal_length`, `aperture`, `rating`, `flag`, `favourite`, `rejected`, `media_type`, `file_ext`, `orientation`, `file_size_mb`, `megapixels`, `folder`, `caption`/`filename`, `semantic_subject`, `screenshot_doc`). Seeded out of the box with *"On This Day"*, *"Recently Added"*, *"4+ Star & Flagged Favorites"*, and *"All Videos"*.
- **`tags` & `tag_closure`**: Transitive closure hierarchy maintained by triggers (`trg_tags_after_insert`, `trg_tags_after_update_parent`) enabling sub-5ms Boolean tree filtering (`AND`, `OR`, `NOT`).
- **`media_tags`**: Composite primary key `(media_id, tag_id)` without rowid.
- **`people` & `media_people`**: Biometric identity clusters storing 512-d ArcFace centroid embeddings (`1024` bytes float16 as of v0.27, down from `2048` bytes float32), normalized face rectangles, and `state` (`-2` = ignored, `-1` = rejected, `0` = suggestion, `1` = confirmed).
- **`face_rejected_suggestions` / `face_rejections`**: Persistent suggestion exclusions.
- **`saved_places`**: Cached geocoding entries from offline lookup and Photon / OpenStreetMap Nominatim (`lat, lon, formatted_address, country, admin1, admin2`).
- **`reverse_geocode_cache`**: Persistent `~100 m` SQLite grid cache (`grid_lat, grid_lon`) storing online reverse-geocoding results so revisited coordinates resolve offline with zero network traffic.
- **`import_history`**: Persistent import ledger `(source_key, orig_filename, orig_size, orig_date_epoch, dest_path, dest_media_id, imported_at, batch_id)` powering 3-tier duplicate classification across rescans and the built-in **Last Import** Smart Album.
- **`semantic_meta` (`semantic_vectors.db`)**: Key-value table stamping `model_id` (e.g., `mobileclip2_s2`, `mobileclip_s1`) and `embedding_dim` alongside `semantic_vectors` and `subject_vectors` so incompatible vector spaces never mix.
- **`media_rtree`**: SQLite R*Tree virtual table `(id, min_lat, max_lat, min_lon, max_lon)` synced by triggers for $<5\text{ms}$ map viewport queries.

#### Optimized Partial & Composite Indexes
```sql
CREATE INDEX idx_media_folder_id ON media(folder_id);
CREATE INDEX idx_media_added_at ON media(added_at DESC);
CREATE INDEX idx_media_effective_date ON media(COALESCE(date_taken, mtime, 0) DESC, id ASC);
CREATE INDEX idx_media_rating_active ON media(rating, folder_id) WHERE is_missing = 0;
CREATE INDEX idx_media_date_active ON media(date_taken, mtime, folder_id) WHERE is_missing = 0;
CREATE INDEX idx_media_places_active ON media(location_country, location_state, location_city, folder_id) WHERE is_missing = 0 AND location_country IS NOT NULL;
CREATE INDEX idx_media_camera ON media(camera_model, camera_make);
CREATE INDEX idx_media_exif_filter ON media(iso, focal_length, f_number);
CREATE INDEX idx_media_favourite ON media(is_favourite);
CREATE INDEX idx_media_rejected ON media(is_rejected);
CREATE INDEX idx_media_stack_parent ON media(stack_parent_id);
CREATE INDEX idx_media_live_companion ON media(live_companion_for_id);
CREATE INDEX idx_media_flag_partial ON media(flag, date_taken DESC) WHERE flag = 1;
CREATE INDEX idx_media_dirty_partial ON media(id) WHERE metadata_dirty = 1;
CREATE INDEX idx_media_face_scan ON media(face_scan_version) WHERE is_video = 0;
CREATE INDEX idx_media_is_missing ON media(is_missing) WHERE is_missing = 1;
CREATE INDEX idx_media_people_suggested ON media_people(suggested_person_id, similarity_score DESC) WHERE state = 0;
CREATE INDEX idx_media_people_pending_named ON media_people(suggested_person_id, similarity_score DESC) WHERE state = 0 AND suggested_person_id IS NOT NULL;
CREATE INDEX idx_media_people_person_state_media ON media_people(person_id, state, media_id);
CREATE INDEX idx_album_items_media ON album_items(media_id);
CREATE INDEX idx_import_history_name_size ON import_history(orig_filename, orig_size);
CREATE INDEX idx_import_history_size_date ON import_history(orig_size, orig_date_epoch);
CREATE INDEX idx_import_history_batch_id ON import_history(batch_id);
CREATE INDEX idx_import_history_imported_at ON import_history(imported_at DESC);
```

### 2.2 `thumbnails.db` Schema
- **`thumbnails (media_id PRIMARY KEY, webp_blob, mtime, width, height)`**: `384px` HiDPI WebP blobs (`240px` short-edge floor, up to `2048px` long edge for panoramas & ultra-wide screenshots, quality `85`) prefixed with the 8-byte `PG64THMB` magic header.
- **`face_thumbnails (face_id PRIMARY KEY, crop_webp)`**: $96 \times 96$ WebP portrait crops rendered directly in Batch People Tag and Quick Find People.
- **`media_signatures (media_id PRIMARY KEY, mtime, phash64, dhash64, sharpness, lab_haar, color_mask, doc_screen_score, face_sharpness)`**: Perceptual hashes, Laplacian sharpness, 24-byte 4×2 CIE LAB Haar vectors, 10-bit dominant colour swatch bitmask (`idx_media_signatures_color`), Layer 2 zero-AI `doc_screen_score` heuristic backfilled with zero disk I/O from cached thumbnails (`idx_media_signatures_doc_screen`), and nullable cached eye-band `face_sharpness` for Best Shots v2.

---

## 3. UI Component Architecture & Visual Specifications

```text
+------------------------------------------------------------------------------------+
| Ribbon [Home | Edit | Find | Create | View]  (or contextual [Map] / [Compare] / [Import] / ...)   |
+---------------------+------------------------------------------+-------------------+
| Left Navigation:    | Center Workspace (QStackedWidget):       | Right Dock:       |
| - Albums            | 1. Thumbnail Grid View (QListView)       | [Info (Ctrl+I)]   |
|   • My Albums       | 2. Albums View (Stack preview cards)     | - People tags     |
|   • Smart Albums    | 3. Multi-Photo Compare / Light Table     | - Geotag & Places |
| - Folders (Subrec)  | 4. Single Media Viewer (Non-destructive) | - Caption         |
| - Date Taken Tree   | 5. Batch People Tag View (Face clusters) | - Tag chips/EXIF  |
| - Places Hierarchy  | 6. People Directory (130px cards)        |                   |
| - Tags (AND/OR/NOT) | 7. World Map View (Leaflet + R*Tree)     | [Fine Tune        |
| - People & Ratings  | 8. Fullscreen Slideshow (Ken Burns)      |  & Depth (Ctrl+F)]|
|                     | 9. Visual Timeline View                  |                   |
|                     | 10. Import Workspace (Lazy 3-pane)       |                   |
+---------------------+------------------------------------------+-------------------+
| Status Bar: Item / Map Stats | Zoom Slider | Background Tasks Menu | Pause Workers |
+------------------------------------------------------------------------------------+
```

### 3.1 Ribbon Toolbar & Integrated Title Bar (`src/ui/ribbon_toolbar.py`, `src/ui/ribbon_flyout.py`, `src/ui/ribbon_widgets.py`, `src/ui/ribbon_qss.py`)
- **Primary Tabs:** `Home`, `Edit` (including small-icon **Copy edits** / **Paste edits** `Ctrl+Shift+C`/`Ctrl+Shift+V`), `Find` (including compact **`Camera & EXIF`**, exclusive **`Colour`** 10-swatch dropdown, and a compact three-row **`File details`** column with **`Best shots`**, **`Find similar`**, and **`Favourites`** toggles), `Create`, `View` (with **Badges** + **Photo stacks** in `Show details`, compact **Group by** / **Sort by** / **Reverse sort**, **Gallery / Albums / People / World Map / Compare**, **Slide show**, dynamic **Grid / Tiles / Mosaic / Masonry layout**, **Panes**, and quick **Theme ▾** switcher).
- **Contextual Map Ribbon Mode:** Switching into World Map View replaces the standard editing tabs with a dedicated **`Map`** tab containing **Location Search** (embedded gazetteer/Nominatim search box + `Go`), **Map Style** (`Clean (Light)`, `Street (OSM)`, `Satellite`), **Map Filters** (`Year`, `Person`, `Rating` dropdowns synchronized live with the `SearchScopeBar`), **Navigation / Fit** (`Fit to photos`, `View area in grid`), **Panes** toggles, and **`Close map` (`Esc`)** at the far right.
- **Contextual Compare Ribbon Mode:** Triggering multi-photo comparison (`Compare` / `C`) activates the dedicated **`Compare`** tab providing **Layout** controls (`Side-by-Side`, `Top / Bottom`, `3-Up`, `2x2 Quad`, `Wipe Slider`, `Swap Panes`), **Inspect & Sync** (`Lock Pan & Zoom`, `Zoom to Face (F)`, `1:1 (100%)`, `Fit to Pane`, `Focus Peaking`, `Clipping Warnings`, `AF Focus Points`, and `Dark Backdrop` toggle), **Select & Cull** (`Auto-Advance`, `Open Selected in Editor`), and **`Close Compare` (`Esc`)** immediately adjacent.
- **Contextual Import Ribbon Mode:** Opening the lazy **Import Workspace** switches to the dedicated **`Import`** tab exposing **`Refresh`**, **`Browse Folder…`**, **`Sources Pane`**, **`Select All New`**, **`Select None`**, **`New Only`**, **`RAW+JPEG ▾`**, **`Quick Preview`**, **`Rotate Left/Right`**, **`Import Selected`**, and **`Close Import`** (`Esc`), while `Group by`, date filter, sort, and filename search live on the `SearchScopeBar`-aligned Import filter bar (`#ImportFilterBar`).
- **Contextual Markup Studio Ribbon Mode:** Activating **Edit → Markup** opens the dedicated **`Markup`** contextual tab alongside `Edit | Create | View`, organizing 9 WLPG-style tools (**Select** `V` / hold `Alt`, **Pen**, **Text**, **Shapes ▾**, **Line ▾**, **Obscure ▾**, **Stickers ▾**, **Magnify**, **Stamp ▾**), per-tool option cards (`QStackedWidget`), a 3×6 swatch palette with overlapping foreground/background chip + Paint-style rainbow colour wheel, `Undo`/`Clear`, and `Save`/`Save as copy`/`Close Markup`.
- **Integrated Custom Title Bar & QAT:** Merges window chrome, customizable Quick Access Toolbar actions (`QSettings`) with working right-click **Add to / Remove from Quick Access Toolbar** pinning across ribbon commands and split buttons, top-right corner **Light/Dark** toggle (`btn_ribbon_theme_toggle`) and **`Update available (vX.Y.Z)`** notice with vector arrow icon (`btn_ribbon_update_badge`), and ribbon context menu (*Customize QAT*, *Above/Below Ribbon*, *Minimize* `Ctrl+F1`), with Office-style collapsed-ribbon floating flyouts (`RibbonFlyoutController`) on single tab click and permanent restore on double-click.
- **Responsive Collapse & Themes:** Multi-stage width compaction (`>1550px` down to `<750px`, including 150% DPI / `1280px` zero-overlap View ribbon cascade) across **4 token-driven themes**: **Light Aero** (`wlpg_aero`), **Light Modern** (`modern`), **Dark Studio** (`dark`), and **Dark Modern** (`dark_modern`), backed by decoupled color palette + chrome grammar (`style_family`, `icon_theme`, `radius_sm/md`, shared `uiRole` QSS) in `src/ui/theme_tokens.py`.
- **Lazy Contextual Ribbon Tabs (`src/ui/ribbon_context_tabs.py`, `src/ui/ribbon_markup_tab.py`):** All 7 contextual ribbon tabs (**Map**, **Compare**, **Duplicates**, **Batch People Tagging**, **Create Studio**, **Markup**, and **Crop**) remain unbuilt (`None`) at cold boot and are constructed lazily on first mode entry, with stash-and-replay sync guards so pre-entry state updates never force eager widget creation.
- **Quick Find People, Effects & Tag Split Controls:** Expandable corner-resizable Quick Find People dropdown, unified 15-look **Effects** catalog + **My Presets** (custom user edit presets), Grid-mode **Quick Adjustments** with zero-disk-I/O live hover previews, Save as Copy split button, and Tag management split button.
- **Depth & Light Quick Presets & Effects Strength:** Vertical **`Depth & Light ▾`** split button for one-click Portrait Blur, Atmospheric Mist, 6 Studio Relight presets, and depth/light-only reset without clearing the active look; bottom **Strength** slider (`0–200%`, double-click resets) inside the **Effects** popup synced with Fine Tune.
- **In-Place `Edit → Video` Group:** When a video is open in Single Image View—or for video-only selections in Gallery View—the **Edit** ribbon swaps photo-only groups in place for a dedicated **`Video`** group exposing **`Trim video`** (enabled for a single selected video, opening directly into Trim Mode from Gallery View) and **`Save frame`**.

### 3.2 Left Navigation Dock (`src/ui/left_nav_dock.py`)
- **Scoped Incremental Refresh & Expand/Collapse:** `refresh_trees(repo, sections=...)` refreshes only affected sections on everyday edits (keeping 500k-photo libraries snappy via covering partial indexes on `rating`, `date_taken`, `places`, `people`, and `tags`). Root context menus provide **Expand all / Collapse all** (Albums, Date taken, Descriptive tags, Places) and **Collapse / Expand** (Folders, People, Ratings, Cameras, Subjects).
- **Albums (Top Section):** Collapsible **My Albums** (Static Albums with live item counts; right-click `New Album...`, `Rename Album...`, `Delete Album`) and **Smart Albums** (dynamic live-evaluated rules including **Subject / Semantic Search (AI)**; right-click `New Smart Album...`, `Edit Rules...`, `Rename...`, `Delete`, `Save Current Filter as Smart Album...`), plus a collapsible **Library Maintenance** group synced with **Albums View** via `smart_album_visibility.py`.
- **Album Photo Movie & Web Gallery Shortcuts:** Right-click any static album, smart album, *Favourites*, *Picked*, *Recently Added*, or *Last Import* to launch **Create Photo Movie…** or **Create Web Gallery…** with that album's eligible still photos.
- **Folders:** Case-insensitive alphabetical directory hierarchy (`COLLATE NOCASE`) with *Include subfolders*, Favourites, drag-and-drop move/copy, and `(Offline)` markers with right-click **Locate Folder…** for disconnected drives.
- **Date Taken & Places:** `Year -> Month -> Day` counts and `Country -> State / County -> City / Town` hierarchy.
- **Descriptive Tags:** Drag-and-drop reparenting, inline **Add new tag** creation (top-level tags and nested subtags), scroll-preserving context menus, live counts, 3-state Boolean checkboxes (`Checked = Include`, `Right-click/Alt = Exclude`), and *Clean Up Duplicate Root Tags*.
- **People & Ratings:** Circular person avatars with counts, plus 5-star to 1-star and Unrated filters.
- **Optional Sections (Default Off in `File → Options → General`):** Collapsible **Cameras** tree (deduplicated camera models with unrecorded `"No Camera Recorded"` filter via `FilterQuerySpec.camera_model`) and AI **Subjects** section (100 customizable visual concepts, including 6 Documents presets, + custom topics scored against cached `MobileCLIP2-S2` embeddings, with legacy `MobileCLIP-S1` read compatibility).

### 3.3 Center Area (`QStackedWidget`)
1. **Thumbnail Grid View (`grid_view.py`, `grid_model.py`, `grid_scrim_overlay.py`, `view_scroll_memory.py`):** Virtualized `QListView` in `IconMode`, $O(\log G)$ binary-searched collapsible section headers (all 25 `Group by` / `Arrange by` modes), four layout modes (**Grid** `"wlpg_grid"`, uniform 4px-rounded **Tiles** `"tiles"`, row-justified landscape **Mosaic** `"mosaic"`, and portrait-priority shortest-first column **Masonry** `"masonry"` waterfall), per-view in-session scroll, selection, and focus memory (`view_scroll_memory.py`), independent saved `Show details` profiles for **Grid** vs. **Tiles / Mosaic / Masonry** (rendering active details over a bottom gradient scrim overlay in photo layouts), with top-right **Flag** squircles, bottom-right `[♥/★ N]` squircle pills, optional default-off monochrome vector tag badges (**Geotagged**, **Descriptive tagged**, **People tagged**, annotated lazily via `CatalogRepository.annotate_tag_badges()` only when enabled), unified photo right-click menu (`Flag ▸`, `Add to Album ▸`, `Create ▸`, `Edit ▸`, `Scan ▸`, `Find Similar Photos...`), stack-aware Delete/Move/Rename for RAW+JPEG pairs & bursts, wider inset vertical scrollbar (`10px`), self-healing paint queue, and browser-style `Alt+Left`/`Alt+Right` navigation history.
2. **Albums View (`albums_view.py`):** Visual stack preview cards displaying multi-photo fan/stack thumbnails for static albums, smart albums, and read-only **Library Maintenance** Smart Albums (with visibility synced to the left sidebar via `smart_album_visibility.py`), plus fast creation buttons (`New Album +`, `New Smart Album +`).
3. **Multi-Photo Compare / Light Table View (`compare_view.py`):** Multi-pane split workspace (2-Up, 3-Up, 4-Up Quad, interactive Before/After Wipe Slider), candidate filmstrip with status badges (`P`, `⚑`, `★N`), synchronized normalized pan/zoom, 1-click zoom to face cycling, focus peaking, highlight/shadow clipping warnings, camera RAW decoding via `rawpy`, non-destructive ratings/flags/rotation, and auto-advance culling.
4. **Single Media Viewer (`media_viewer.py`):** Hardware-accelerated full-res viewer + integrated video player (with click-to-jump `_ClickJumpSeekSlider` seek bar, mouse-wheel volume control with on-screen HUD, lossless `In`/`Out` video trim via `video_trim_controller.py` / `video_trim.py`, video-aware Info/Fine Tune gating, and Spacebar Quick Preview / Compare video playability), 1920px interactive proxy / full-res master adjustment pipeline, offline cached preview mode (catalog actions active, disk-dependent edits safely paused), ROI-patched Markup Studio, hover/click-to-rename face tagging overlay, Crop/Uncrop, Spot Fix, optional bottom Filmstrip dock (`bottom_filmstrip_dock.py`, whose Page 2 hosts the lazy-loaded **Image Basket** tray via `src/ui/image_basket.py`), and Immersive Mode (`F4`, full-bleed dark viewing with clean exit restoration).
5. **Batch People Tag View (`batch_people_view.py`):** Resizable `88–220 px` face crop confirmation grid, `Space` non-modal full-photo preview popover (with purple sibling highlight for double-tagged photos), **Review Outliers** category filter strip (**All**, **Wrong person ⇄**, **Low match**, **Double-tagged**, **No face**), paired duplicate cards with `Dup (XX%)` badges, one-click **✨ Auto-Clean Overlapping Duplicates** (`IoU ≥ 0.70`), and `Enter`/`Del`/`I`/`Esc` shortcuts.
6. **People Directory View (`people_directory_view.py`, `people_grid_canvas.py`):** Virtualized 60 FPS `QPainter` canvas (`VirtualizedPeopleGridCanvas`) with 120px circular avatars, drag-to-merge, instant 4-theme repainting, unnamed clusters ($\ge 3$ faces) with inline naming, and horizontal person timeline strip (`person_header_bar.py`).
7. **World Map View (`map_view.py`):** Full-height `QWebEngineView` Leaflet canvas driven by contextual Map Ribbon controls, R*Tree bounding-box clustering, coalesced non-cancelling background cluster thumbnail generation (`_flush_scheme_thumb_misses`), drag-rectangle zoom, persistent disk tile caching (`Clean`, `Street`, `Satellite`, and keyless Esri `Dark` with place labels), offline vector canvas fallback, and status bar geotagged/cluster reporting.
8. **Fullscreen Slideshow (`slideshow_view.py`):** Ken Burns Pan/Zoom, cross-fades, and floating HUD controls.
9. **Visual Timeline View (`timeline_view.py`):** Decade-grouped Years grid with face-aware photo covers, decade jump pills, adaptive drill-down (`<= 60` item quiet-year shortcut to Gallery vs. populated Months + clickable 365-day activity heatmap strip), Year in Review bridge, and right-click cover photo cycling.
10. **Category Grid View (`category_grid_view.py` + `category_cover_queries.py`):** Lazy-loaded visual cover-card browser opened from the **Places**, **Cameras**, and **Subjects** root nodes in the left navigation bar, sharing `TimelineView`'s fluid `16:10` card grammar, zoom (`160..442 px`), breadcrumbs, jump pills, async cover decoding, and right-click cover cycling.
11. **Import Workspace (`import_workspace/`):** Full-window lazy three-pane workspace featuring a Sources sidebar (always-visible **Devices & Drives** for MTP cameras/phones, Windows 11 **Phone Link** `CrossDevice` / `Downloads\Phone Link` auto-discovery, removable drives with smart `DCIM` scoping plus right-click **Scan entire drive…** / **Scan entire phone storage…**, and **`Receive from Phone (Wi-Fi QR)…`** launching `LanTransferPanel` with a pure-Python HiDPI QR code and live streaming uploads; provider-grouped **Cloud Drives** with lazy-expandable OneDrive/Dropbox/Google Drive/iCloud folder trees via `cloud_sources_tree.py`; pinned & recent folders), a `SearchScopeBar`-aligned filter bar (`#ImportFilterBar`) with filename search, date filter (`7d`/`30d`/`90d`), `Group by` (`Date` / `Month` / `Source Folder` / `None`), `date`/`name`/`size` sorting, and dimmed-by-default duplicates with **`New Only`** toggle (`All items` / `New items only` scope menu), virtualized grid with group-header right-click menu (`Select only this group`, check/uncheck, expand/collapse all), pre-import culling (`Space` preview, `0–5` stars, `Z`/`X` flags, lossless rotation), non-hydrating Windows Shell thumbnails for cloud-only placeholders and local videos, full-height 3-column clickable **Destination Preview** (`icon + path` | `N items` | `Exists ✓` / `New`, leaf-preserving `#ImportPathBox` with Explorer/copy context menu, `lbl_disk_space` free-space check), comma-aware `CommaTagCompleter` (`tag_completer.py`) in **Apply on Import → Tags**, saved custom folder/filename presets, atomic/resumable MTP & local transfers with automatic local companion sidecar carry-over (`.xmp`, `.dop`, `.pp3`, `.arp`, `.gcd` — cloud-safe, MTP-skipped, backup-mirrored, deduplicated across RAW+JPEG pairs, and copied before XMP catalog ingest), and a window-modal **Import Complete** popup (`import_complete_dialog.py`) with copyable error details and an exact **View Imported Photos** gallery filter (falling back to album/folder scope when no ingested IDs exist). Create Studio's `PhotoMovieWorkspace`, `WebGalleryWorkspace`, and `ColourPopWorkspace` launch immediately with base previews while running proxy-clip, thumbnail, and subject-mask preparation on background `QRunnable` workers.

### 3.4 Specialized Dialogs (`dialogs.py`, `export_dialog.py`, `smart_album_dialog.py`, `shortcuts_dialog.py`, `options_dialog.py`, `duplicate_finder_dialog.py`, `print_dialog.py`, `tag_hierarchy_dialog.py`, `customize_subjects_dialog.py`, `map_view.py`)
- **`SmartAlbumDialog`:** Name + Match Mode (`ALL`/`ANY`), inline `AND`/`OR` rule connectors, categorized dynamic condition rows across all 23+ dimensions (including `Lens`, `Film / Profile`, `ISO`, `Focal Length`, `Aperture`, `Screenshot / Document`, `Album`, `Date modified`, rolling relative date presets alongside calendar pickers, and `Subject / Semantic Search (AI)`) with database-backed autocomplete, tactile dual-handle photographer-stop `SteppedRangeSlider` widgets for `is between` EXIF rules, optional per-album `Sort by` / `Order` / `Group by` defaults, and real-time `"Live Preview: X matching items"`.
- **`FirstRunSetupWizard`, `UnsavedChangesDialog` & `PasteAdjustmentsDialog` (`src/ui/dialogs.py`):** 3-step onboarding wizard with clickable step pills (`1. Theme`, `2. Library & Files`, `3. Add-ons`), Step 1 mini `2×` DPR theme swatches for Light Aero / Light Modern / Dark Studio / Dark Modern (with live Windows titlebar sync and revert on Cancel/Skip), Step 2 watched folders with OneDrive-aware Pictures default & catalog-only vs. EXIF/XMP write-to-files safety, and Step 3 presenting 5 symmetric enable/download cards matching Options' unified add-on names & order (`Face Recognition`, `Visual Search & Subjects`, `AI Inpainting (LaMa)`, `Depth & Portrait Light`, `ExifTool`) with live status pills; re-runnable via *Options → General → Re-run Setup Wizard...*. Paired with the themed Save Changes dialog (`Don't Save` / `Keep Editing` / `Save as Copy` / `Save`) and selective checkmark dialog for pasting copied adjustment groups.
- **`KeyboardShortcutsDialog` (`src/ui/shortcuts_dialog.py`):** Searchable modal opened via `F1` or the Ribbon corner **`?`** help button (adjacent to the Options cog) grouping navigation, culling, viewer, Compare Mode, and face confirmation hotkeys alongside interactive type-to-filter **`Alt+1` .. `Alt+9` Quick-Tag** comboboxes working in Grid View, Single Media Viewer, and Spacebar Quick Preview.
- **`AppSettingsDialog`:** Theme & icon set pairing, Safe Mode write-back toggle, optional **Cameras** / **Subjects** left-nav toggles, synced **Import Workspace Defaults** (`ElidedPathField` destination, folder organisation, default grouping, dimmed-by-default `Show only new items by default`, delete after verified import) and unified **Import from Google Picasa…** button, face sensitivity sliders & InsightFace model lifecycle controls (`Download` / `Verify & Repair` / `Remove`), centralized `Original Images` vault vs. opt-in `.OriginalFiles` storage mode, retention & one-click legacy `.OriginalFiles` consolidation (`build_originals_options_group()`), online catalog backups, **Fresh Start** catalog/thumbnail reset (`DualDatabaseEngine.reset_all_databases()` preserving `Original Images/` with empty-library `EmptyStateWidget` folder prompt), Save/Copy naming presets, and the unified **Add-ons** manager (`File → Options → Add-ons`) with consistent naming, order, and enable/disable toggles for **`Face Recognition`**, **`Visual Search & Subjects`** (`MobileCLIP2-S2`, with one-click upgrade from legacy `MobileCLIP-S1`), **`AI Inpainting (LaMa)`**, **`Depth & Portrait Light`** (`Depth Anything V2`), **`Text Recognition (OCR)`** (`RapidOCR`), and **`ExifTool`** via HTTP `Range` resumable downloads.
- **`FolderManagerDialog` & Private Mode:** Per-folder scan & privacy 5-column matrix (`Folder | Faces | OCR | AI | Private`) with default-collapsed tree, `.OriginalFiles` hiding, automatic subfolder inheritance (`QSettings("ui/folder_manager_auto_cascade")`), immediate `semantic_vectors.db` purging on `scan_semantic` disable, on-demand **Relink / Locate Folder** with offline indicators and filename-match checks, responsive `QSplitter` + `QScrollArea` layout, grouped `media_count` queries, `update_folders_policy_batch`, cached icons, in-place tree updates, and deferred main-window refresh on close. Paired with `View → Show Private Folders` (`Ctrl+Shift+P`), PBKDF2-HMAC-SHA256 PIN lock (`120,000` iterations), and automatic idle lock timer (`QTimer` on `QEvent.UserInput`). When locked, private folders are excluded from the folder tree, Grid/Mosaic views, search results, Smart Albums, People faces, and World Map pins.
- **`ExportDialog` (`export_dialog.py`) & `BatchRenameDialog` (`batch_rename_dialog.py`):** Revamped **Export** dialog (re-exported lazily as `ResizePhotoDialog` from `dialogs.py`) and two-column **Batch Rename (`F2`)** dialog sharing the unified naming engine (`src/core/filename_template.py` + `src/ui/filename_template_widget.py`) with categorized metadata tokens, separator cleanup, find/replace, case/spaces, insert/remove/trim transforms, and saved presets (`export_presets.json` / `rename_presets.json`). Export adds a top `Preset:` bar (`Original Size`, `Web & Sharing`, `Email & Messaging`, `Full-Res JPEG`), quick-pick long-edge pills, metadata & privacy modes (original file only, include catalog tags/ratings with optional confirmed people toggle, strip GPS, or strip all), `.zip` archive packaging, **Copy resized to clipboard** (`Ctrl+Shift+Alt+C`), and one-click `Export ▸` context submenus; Batch Rename adds live collision/Windows validation, two-phase cyclic rename rollback, and centralized `Original Images` vault backup syncing.
- **`AdjustLocationDialog`:** Interactive Leaflet / offline fallback map pin-picker for single or multi-photo selections (`Home → Map ▾ → Adjust Location on Map...` or the focus-only pin icon in the Tag & Caption pane), styled via `ThemeTokens` across all 4 themes with a segmented **Map | Street | Satellite** switcher, library home-centroid default centering for ungeotagged photos, Photon/Nominatim place search with proximity bias, click/drag pin placement, English-normalized reverse geocoding, on-demand `Refine (Online)`, `Apply to N without geotag` on mixed selections, and custom place labels.
- **`GpsMatchDialog` (`src/ui/gps_match_dialog.py`, `src/core/gps_matcher.py`):** Companion Phone GPS Matching workflow accessible from **Home → Geotag ▾ → Match Locations from Timed Photos...** and the contextual **Map** Ribbon tab. Features in-dialog bounded Scope selection (**Selected Photos**, **Current Folder / View**, **Map Area**), `.gpx` track loading (`parse_gpx_file`), side-by-side **Destination ← GPS Source** `96×96` thumbnails with `260×195` hover preview cards (`_HoverPhotoPreviewPopup`), sortable columns, collapsible **Clock & Time Window** controls (`_CalibrateClockDialog` + optional `apply_relative_time_shift`), `15 min` same-spot clamping, speed-guarded (`<= 250 km/h`) linear interpolation, offline reverse geocoding (`resolve_missing_place_names`), and single-step `Ctrl+Z` undo (`_BatchGpsMatchUndoCommand`).
- **`DuplicateFinderView` & Find Similar (`duplicate_finder.py`, `duplicate_finder_dialog.py`, `duplicate_finder_focus.py`, `duplicate_finder_grid.py`, `search_scope_bar.py`):** Contextual **`Duplicates`** Ribbon workspace (`Scope`, combined `Scan Now` / `Stop Scan`, `Side-by-Side` and `Grid` mode toggles, filter-scoped `Auto-Select`, `Move Selected…`, and `Delete Selected`) with virtualized **Side-by-Side** triage (`DuplicateFocusStage`, storage savings bar, synchronized zoom/pan, inline video playback, keyboard triage) and virtualized **Grid** triage (`DuplicateGridView` with viewport-only thumbnail loading), exact hashing plus **Ignore JPEG metadata** exact matching (`Exact (meta diff)`), multi-index pHash/dHash, and cached `media_signatures` burst sharpness reuse. **Find Similar** (`find_similar_to_photo`) is non-blocking and progressive: it immediately displays already-cached matches using NumPy-vectorized LAB Haar + 8-cell palette + pHash/dHash scoring (optionally blended `0.45` with `MobileCLIP2-S2` semantic cosine similarity, releasing the GIL) while streaming uncached photo indexing via a slim inline `SearchScopeBar` progress bar + **Stop** button and live `70%–98%` threshold slider.
- **`TagAndCaptionDock` (`right_tag_dock.py`) & `TagSomeoneDialog`:** Info pane shows `(All)` when every selected photo shares a people/descriptive tag, suppresses `(no box - add)` on multi-selection, and dismisses `TagSomeoneDialog` with a quick fade-out when clicking into the dock or elsewhere.
- **`ChangeTimeTakenDialog`:** Relative $\Delta t = T_{\text{lead\_new}} - T_{\text{lead\_orig}}$ shifting, exact batch mode (with optional +1 s increment), smart per-file auto-fill (filename/folder/file dates), collapsible live Before → After preview, and opt-in direct file write & mtime update.
- **`TagHierarchyDialog` & `PrintDialog`:** Drag-and-drop tag tree cleanup and Windows printing / contact sheets.

---

## 4. Threading Concurrency Model & Signal Bus

```mermaid
flowchart TB
    subgraph UI_Thread["Qt Main / GUI Thread (60 FPS / <16.6ms Budget)"]
        MW["PhotoGalleryMainWindow"]
        CLM["CatalogListModel"]
        TGV["ThumbnailGridView"]
        BPV["BatchPeopleView"]
        FVM["FaceVectorMatcher (BLAS <1ms)"]
        CAT_DB["catalog.db (Thread-local WAL)"]
    end

    subgraph Workers["Background Thread Pools"]
        FSW["FolderSyncWorker (scandir + EXIF)"]
        FWD["FolderWatcherDaemon + DeltaSyncWorker"]
        TDW["ThumbnailDecodeWorker (Next-Gen / RAW / OpenCV)"]
        FDW["FaceDetectionWorker (SCRFD + ArcFace ONNX)"]
        OSW["OcrScanWorker (RapidOCR ONNX -> FTS5)"]
        MSD["MetadataSyncDaemon (Safe-Mode XMP/EXIF)"]
        T_DB["thumbnails.db (384px HiDPI / Panorama & 96px WebP)"]
    end

    MW -->|"Query / Smart Album (<10ms)"| CAT_DB
    MW -->|"Viewport IDs"| TDW
    TDW <-->|"Read/Write WebP"| T_DB
    TDW -->|"thumbnail_ready(QImage)"| MW
    FSW -->|"Batch Upsert"| CAT_DB
    CAT_DB -->|"Dirty Queue"| MSD
    FDW -->|"Faces + Embeddings"| CAT_DB
    FDW -->|"96x96 Crops"| T_DB
    OSW -->|"OCR Text -> media_ocr_fts"| CAT_DB
    BPV -->|"Confirm"| FVM
    FVM -->|"Centroid Update"| CAT_DB
```

---

## 5. Production Safeguards, Next-Gen Codecs & Benchmarks

1. **Safe Mode & Two-Tier WLPG-Clean File Write-Back (`MetadataSyncDaemon`):** Off by default (`catalog-only mode`); metadata changes queue in `metadata_dirty = 1` only for user-editable metadata (never on scans, moves, catalog-only flags/favourites, or unconfirmed faces). When enabled, **Tier-1** pure-Python embedding writes losslessly in-file for **JPEG, PNG (`iTXt`), and WebP (`XMP `)** with CIPA DC-007 `APP2` `MPF\x00` Ultra HDR gain-map offset preservation (failing safe on malformed MPF segments), strict atomic-only `os.replace()` (no `write_bytes()` truncation fallback), external-modification `(mtime, size)` conflict detection (`2.0 s` mtime tolerance, exact `size`, in-session skip ledger leaving `metadata_dirty = 1`), and `xmp:Rating = -1` Rejected round-tripping alongside `0, 0` Null Island GPS filtering on import; **Tier-2** (active only when optional **ExifTool v13.x** is installed) embeds safely in-file for **HEIC/HEIF/AVIF/JXL, TIFF, DNG, and MP4/MOV/M4V** with active-playback video lock deferral, watcher-loop suppression, and zero sidecar fallback; **BMP/GIF/AVI/MKV/WMV** (and Tier-2 formats when ExifTool is absent) remain strictly catalog-only; and Camera RAW `.xmp` sidecars are strictly opt-in (`metadata/write_raw_sidecars`, default off) with an empty-sidecar guard. Recycle Bin deletion (`src/ui/trash_helpers.py`) never falls back to permanent `unlink()` when `send2trash` is unavailable or fails, preserves failed `catalog.db` rows with themed warning dialogs, and also trashes all matching companion RAW developer sidecars (`.xmp`, `.dop`, `.pp3`, `.arp`, `.gcd`) via `src/utils/sidecars.py` and `Original Images` backups. Background Tasks status menu links directly to Options to toggle `Write to files` or `Face detection`, plus displays delete/save confirmations in the status bar.
2. **Next-Gen Image Codecs, Windows WIC JPEG XR & Color Management (`src/imaging/image_loader.py`, `src/imaging/wic_decoder.py`):** Centralizes `register_nextgen_codecs()` for **HEIC/HEIF/HIF** (`pillow-heif`), **AVIF** (native Pillow 13), and **JPEG XL** (`pillow-jxl-plugin`), converting embedded Display P3 / wide-gamut ICC profiles to calibrated sRGB (`ImageCms.profileToProfile`) while preserving alpha transparency and EXIF orientation consistency; lazily decodes read-only **JPEG XR / HD Photo (`.jxr`, `.wdp`, `.hdp`)** via pure-`ctypes` Windows COM `IWICImagingFactory` with `IWICBitmapScaler` (`max_dim` thumbnail fast-path) and automatic Reinhard tone mapping + sRGB gamma encoding for HDR / 128-bit float captures.
3. **Camera RAW Container Isolation, Embedded Preview Fast-Path & 100%+ Zoom Demosaic:** RAW formats (`.raf`, `.cr2`, `.cr3`, `.crw`, `.nef`, `.nrw`, `.arw`, `.sr2`, `.srf`, `.dng`, `.orf`, `.ori`, `.rw2`, `.rwl`, `.gpr`, `.pef`, `.srw`, `.mrw`, `.x3f`, `.3fr`, `.erf`, `.kdc`, `.dcr`, `.mos`, `.mef`, `.iiq`) are never modified destructively; optional sidecar write-back (`metadata/write_raw_sidecars`, default off) serializes strictly to `.xmp` sidecars. Grid thumbnails and initial Single Image View opens extract the camera's embedded JPEG/bitmap preview (`decode_raw_embedded_preview` via `raw.extract_thumb()`) in `~15–40 ms`, while zooming to `100%+` on previews `< 60%` of full sensor resolution automatically triggers background full `rawpy` demosaicing via `raw_zoom_helper.py` (in addition to active Fine Tune / Depth & Light editing).
4. **Adaptive Low-Spec CPU Throttling & Face Model Caching:** Background ONNX workers (`FaceDetectionWorker`, `OcrScanWorker`) dynamically scale ONNX `intra_op_num_threads` (`1` thread on $\le 4$-core laptops, `2` threads on larger CPUs), run background face scans at `QThread.LowPriority`, and adjust inter-photo yield intervals (`75 ms` in Gallery browsing vs. `120 ms` while interactive editing in Single Image View). `FaceEngine.get_shared()` caches the loaded InsightFace session with `allowed_modules=["detection", "recognition"]` (skipping unused 2D/3D landmark and gender/age models) so subsequent scans do not reload ONNX weights.
5. **Online SQLite Backups & Maintenance:** Uses `sqlite3.Connection.backup()` for zero-lock snapshots, `ANALYZE;` after bulk scans, and `PRAGMA optimize;` on exit.
6. **Verified 500,000-Item Scale:** Benchmarked in [`BENCHMARKS.md`](BENCHMARKS.md) (`set_records()` `25.7 ms`, `notify_pixmap_ready()` `1.02 ms`, `60+ FPS` continuous scroll with `0` frame hitches).
7. **Offline-First GPU World Map (`src/ui/map_view.py`, `resources/leaflet/`):** Bundles Leaflet `1.9.4` + `map_clusters_worker.js` locally, serves thumbnails directly over `gallerythumb://media/<id>` (`QWebEngineUrlSchemeHandler`), queries lightweight ~1 km overview cells once off-thread (`query_map_overview_cells`), runs clustering in a JS Web Worker with incremental marker diffing, supports `Current View` vs `Entire Library` scoping, and lazy-loads `QWebEngineWidgets` / `QtWebChannel` on demand instead of blocking initial startup.
8. **Two-Tier Thumbnail Pipeline & Tier-0 RAW Extraction (`src/workers/thumb_scheduler.py`, `src/imaging/raw_fast_thumb.py`):** Splits fast batched `thumbnails.db` reads (`BatchThumbCacheWorker`) from disk decodes (`thumbnail_pool` with a viewport-center priority window), batches WebP commits via `ThumbnailWriteCoalescer`, and extracts embedded JPEG previews from TIFF-based RAWs in `~0.29 ms/file` without calling `rawpy.imread()`.
9. **Cloud-Only, Offline Volume & Crash Safety (`src/utils/paths.py`, `src/utils/scan_logger.py`):** Guards all scanners/decoders with `is_cloud_only_stat()` (never hydrates OneDrive Files On-Demand), flags unplugged external drives/NAS shares as `folders.volume_offline = 1` (keeping cached thumbnails browsable with `[OFFLINE]` badges), patches existing XMP XML DOMs non-destructively (`xmp_sync_worker.py`), and records `ScanCrashTrace` breadcrumbs around native C/C++ codec calls.
10. **Photographer Culling Toolkit (`src/ui/zoom_minimap.py`, `src/ui/batch_rename_dialog.py`, `src/ui/quick_preview_dialog.py`, `src/core/af_area_parser.py`):** Provides a corner Zoom Minimap + `16×12` Laplacian Sharpness Heatmap when zoomed `> 100%`, template-driven Batch Rename (`F2`) with Windows reserved-name checks and atomic rollback, Spacebar Quick Preview + `Shift + Rating/Flag` auto-advance culling, and on-demand Camera AF Point Overlays (`A`).
11. **Live/Motion Photos, Ultra HDR & Image Stacking (`src/imaging/live_photo.py`, `src/imaging/hdr_detector.py`, `src/db/repository.py`):** Detects Samsung/Pixel Motion Photo JPEG EOI/XMP tails and Apple `.HEIC`/`.JPG` + `.MOV` pairs (`[LIVE]` badge + `L` in-viewer playback), detects Ultra HDR gain-map JPEGs via bounded header inspection (`media.is_hdr`, subtle `HDR` badge + SDR-flattening save warning), and groups bursts & RAW+JPEG pairs via `media.stack_parent_id` with collapsible `[⧉ N]` cards.
12. **HiDPI Panorama Thumbnails, Favourites, Tri-State Flags, Unified Picasa Importer & Welcome Canvas (`src/workers/scanner_thumb_worker.py`, `src/core/picasa_importer.py`, `src/ui/picasa_import_dialog.py`, `src/ui/picasa_auto_prompt.py`, `src/ui/welcome_overlay.py`, `src/ui/dialogs.py`):** `compute_thumb_target_size()` generates `384px` HiDPI thumbnails with a `240px` short-edge floor (up to `2048px` long edge) for panoramas and ultra-wide screenshots at WebP quality `85` (with one-time `evict_ultrawide_thumbs_v1` cache eviction and one-click cache rebuild in *Options → Database*); separates always-on `is_favourite` from tri-state Pick/Reject/Unflagged culling flags (`flag` / `is_rejected`, **`Z` / `X`** shortcuts); excludes `.picasaoriginals` backup folders, consolidates `.picasa.ini` / `contacts.xml` importing into the unified `PicasaImportDialog` (`My Library` / `Specific Folder…` scope switcher, virtualized `PicasaFolderTableModel`, chunked cancellable batch commits) backed by `folders.picasa_imported_mtime` DB tracking (migrated from legacy `QSettings`), pairs it with the quiet stat-only post-startup `PicasaLibraryBannerController` for already-indexed library folders, and coordinates shared-deadline (`1.8 s`) background worker shutdown; and presents a theme-aware 3-card `WelcomeEmptyOverlay` when the library is empty.
13. **Relocatable Storage, Integrity Verification, Resumable Downloads & Configurable Updates (`src/db/connection.py`, `src/utils/paths.py`, `src/utils/downloader.py`, `src/imaging/image_loader.py`, `src/version.py`, `photogallery.spec`):** Supports relocating `catalog.db`, `thumbnails.db`, and optional AI vector databases via `checkpoint_and_close_all()` + `migrate_database_directory()` with offline-volume startup recovery; runs async startup `PRAGMA quick_check(1)` (`catalog.db` on launch, `thumbnails.db` every 7 days) plus manual **Check Integrity** in *Options → Database*; centralizes resumable HTTP `Range` + `X-Linked-Etag` SHA-256 verification for ONNX add-ons in `download_file_resumable()`; sniffs misnamed image magic bytes via `sniff_image_format()` & `QImageReader.setDecideFormatFromContent(True)`; adds configurable daily/weekly/monthly update checks + bundled offline `RELEASES.md` release notes in **About** / **Update Available**; and adds contextual **Crop** & **Markup** Studio ribbons alongside **`B`** Hold-to-Compare.
14. **Fast Startup Pipeline (`main.py`, `src/ui/secondary_view_factory.py`, `src/ui/main_window.py`, `src/core/__init__.py`):** Lazy-instantiates all heavy secondary views (`SingleMediaViewer`, `BatchPeopleView`, `PeopleDirectoryView`, `AlbumsView`, `DuplicateFinderView`, `CompareMediaView`, `WorldMapView`), keeps `opencv_engine`, `cv2`, `PIL.ImageCms`, `wic_decoder`, `exiftool_service`, `legacy_reference`, `FaceEngine`, `qtawesome` (under Aero), next-gen codecs, and ONNX text inference off initial GUI boot (`v0.34.0` zero-leak cold boot), pre-applies `popup_chrome_qss(tok)` in `create_app()` to eliminate duplicate full-app stylesheet cascades, and defers `_FramelessResizeFilter` installation until after initial theming.
15. **Split Documents & Screenshots Architecture, Shared Split-Curtain Compare & Unified Add-on Downloads (`src/core/screenshot_detector.py`, `src/ui/split_curtain.py`, `src/workers/addon_download_worker.py`, `src/utils/downloader.py`):** Separates `documents` vs. `screenshots` across SQLite/Smart Albums/Smart Search/Subjects (plus 6 `Documents` sub-categories) with `no_exposure_exif` + `SCANNER_EXIF_TOKENS` scanner EXIF handling, tall-screenshot face relaxation, segment-boundary `Scans`/`Documents`/`Receipts`/`Screenshots` folder context, Layer 2 `doc_screen_score` pixel heuristics, separated Layer 3 CLIP sets, `media.doc_override` right-click reclassification, sticky orthogonal `Hide Docs & Screenshots` with context-aware auto-bypass (`should_bypass_hide_docs()`) and the single-pass `compute_doc_screenshot_ids()` / `compute_hidden_doc_screenshot_ids()` fast path, shared image-constrained Split-Curtain Compare (`Y`) across `SingleMediaViewer` and `CompareMediaView`, and inline streaming SHA-256 non-blocking add-on downloads (`AddonDownloadThread` + `SemanticDownloadThread`).
16. **Standalone External `"Open with"`, Hierarchical `Esc` & Section-Scoped Nav Dirty Tracking (`src/ui/external_open_helper.py`, `src/ui/main_window_nav_helpers.py`):** Opening an external file via Explorer **"Open with..."** or CLI launches directly in standalone `SingleMediaViewer` mode with non-recursive sibling `Next`/`Prev` navigation and an Info-pane **Add folder to library...** action without auto-adding uncataloged folders to `catalog.db`; `handle_hierarchical_escape()` enforces clean upward navigation (`Single Viewer -> Batch People -> Person Grid -> People Directory -> Gallery`); and `_nav_dirty_sections` ensures pure view switches skip synchronous full Navigation Pane rebuilds when nothing mutated.
17. **Optional ExifTool v13.x Integration (`src/core/exiftool_service.py`, `src/ui/exiftool_enrichment_helper.py`, `src/ui/properties_dialog.py`):** Zero-boot-cost lazy `-stay_open` daemon with strictly numeric `-execute<seq>` framing, `8.0 s` queue timeout recovery, `180 s` idle auto-shutdown, OneDrive `is_cloud_only_stat()` guards, `150 ms` debounced photo/video enrichment cached in `catalog.db`, automatic quiet enrichment for newly imported RAWs/videos, pausable/cancellable **Options → Add-ons** library backfill (`LibraryExifToolBackfillWorker`), searchable two-tab `PropertiesDialog`, and Tier-2 safe in-file write-back for HEIC/AVIF/JXL/TIFF/DNG/MP4/MOV.
18. **Large-ID SQL Safety & Non-Hydrating Cloud Import Previews (`src/db/repository.py`, `src/utils/shell_thumbnail.py`):** Large `media_ids` and colour-filter selections (`> 500` IDs) bind as a single JSON parameter via SQLite `json_each(?)` to avoid variable-limit errors on large map clusters and searches, while OneDrive cloud-only import cards fetch Windows Shell `IShellItemImageFactory` thumbnails without hydrating full files (retrying cleanly on `WTS_E_EXTRACTIONPENDING`).
