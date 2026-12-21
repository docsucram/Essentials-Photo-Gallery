# Essentials Photo Gallery — Code Health & Architectural Audit (`v0.20.0`)

**Audit Scope:** Read-only Python AST & static inspection across `src/` and `tests/` (SIG / ISO-25010 maintainability, complexity, coupling, and duplication signals).  
**Code Modified During Audit:** None (`src/` untouched).

---

## 1. Repository Scale

| Metric | Count | Notes |
| :--- | ---: | :--- |
| **`src/` Python files** | **86** | Across `core/`, `db/`, `imaging/`, `ui/`, `utils/`, `workers/` |
| **`src/` Total LOC** | **157,685** | ~144,837 executable LOC + 12,848 LOC static gazetteer data (`gazetteer_data.py`) |
| **`tests/` Pytest suites (`test_*.py`)** | **153** | 159 total `.py` files including `conftest.py` & harnesses |
| **`tests/` Total LOC** | **47,500** | 30.1% test-to-source LOC ratio |
| **Total `test_*` cases** | **979** | AST-counted `def test_*` functions/methods |

---

## 2. God-File Hotspots (`src/` Top 15 & All Files > 1,500 LOC)

**22 files** in `src/` exceed **1,500 LOC** (21 executable modules + 1 static data table). The top 6 executable files alone account for **67,181 LOC (46.4% of executable `src/`)**:

| Rank | File | LOC | Classes | Functions / Methods | Flag |
| ---: | :--- | ---: | ---: | ---: | :--- |
| 1 | `src/ui/ribbon_toolbar.py` | **16,728** | 22 | 321 | `> 1,500` (contains 2,821 LOC `_render_aero_raw` icon painter) |
| 2 | `src/ui/main_window.py` | **15,081** | 19 | 452 | `> 1,500` (central coordinator, fan-out 63) |
| 3 | `src/core/gazetteer_data.py` | **12,848** | 0 | 0 | `> 1,500` (static settlement table — low risk) |
| 4 | `src/ui/media_viewer.py` | **12,759** | 16 | 371 | `> 1,500` (viewer + Markup + Spot Fix + Crop + Video) |
| 5 | `src/ui/right_tag_dock.py` | **8,747** | 22 | 285 | `> 1,500` (Info + Fine Tune + Depth & Light 2.0) |
| 6 | `src/db/repository.py` | **8,677** | 4 | 218 | `> 1,500` (Catalog + Thumbnail + Smart Albums compiler) |
| 7 | `src/ui/dialogs.py` | **5,189** | 10 | 139 | `> 1,500` (Options, Onboarding, Save, Export, Updates, About) |
| 8 | `src/ui/grid_view.py` | **4,480** | 4 | 116 | `> 1,500` |
| 9 | `src/ui/create_studio_dialogs.py` | **4,432** | 16 | 194 | `> 1,500` (legacy dialog wrappers alongside `src/ui/create_studio/`) |
| 10 | `src/ui/left_nav_dock.py` | **4,203** | 2 | 111 | `> 1,500` |
| 11 | `src/imaging/creative_effects.py` | **3,293** | 2 | 73 | `> 1,500` |
| 12 | `src/ui/duplicate_finder_dialog.py` | **3,290** | 7 | 126 | `> 1,500` |
| 13 | `src/ui/markup_overlay.py` | **2,892** | 5 | 87 | `> 1,500` |
| 14 | `src/ui/map_view.py` | **2,857** | 9 | 109 | `> 1,500` |
| 15 | `src/ui/batch_people_view.py` | **2,768** | 8 | 86 | `> 1,500` |

**Additional files > 1,500 LOC (ranks 16–22):** `opencv_engine.py` (2,518), `create_studio/collage_workspace.py` (2,481), `scanner_thumb_worker.py` (2,205), `compare_view.py` (2,113), `people_directory_view.py` (1,896), `create_tools.py` (1,879), `duplicate_finder.py` (1,506).

---

## 3. Function Complexity Hotspots

Across `src/`, **222 functions/methods exceed 100 LOC**.

### Top 15 Longest Functions / Methods
| Rank | File | Function / Method | Line | LOC | Cyclomatic (CC) |
| ---: | :--- | :--- | ---: | ---: | ---: |
| 1 | `src/ui/ribbon_toolbar.py` | `_render_aero_raw` | 95 | **2,821** | 241 |
| 2 | `src/ui/dialogs.py` | `AppSettingsDialog.__init__` | 441 | **1,147** | 46 |
| 3 | `src/ui/ribbon_toolbar.py` | `RibbonToolbar._build_markup_tab` | 12620 | **980** | 26 |
| 4 | `src/db/connection.py` | `DualDatabaseEngine._migrate_catalog_schema` | 155 | **902** | 144 |
| 5 | `src/db/repository.py` | `CatalogRepository.query_media_records` | 1138 | **897** | 323 |
| 6 | `src/imaging/opencv_engine.py` | `render_adjusted_image` | 826 | **886** | 186 |
| 7 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._build_fine_tune_page` | 3840 | **826** | 21 |
| 8 | `src/ui/media_viewer.py` | `SingleMediaViewer.eventFilter` | 11668 | **800** | 321 |
| 9 | `src/ui/main_window.py` | `PhotoGalleryMainWindow.dispatch_ribbon_action` | 9975 | **730** | **348** |
| 10 | `src/ui/main_window.py` | `PhotoGalleryMainWindow._connect_signals` | 1726 | **662** | 23 |
| 11 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._apply_stylesheet` | 8025 | **573** | 12 |
| 12 | `src/ui/ribbon_toolbar.py` | `RibbonToolbar.__init__` | 6447 | **566** | 3 |
| 13 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._build_info_page` | 3276 | **560** | 10 |
| 14 | `src/ui/ribbon_toolbar.py` | `RibbonToolbar._apply_aero_stylesheet` | 14960 | **539** | 14 |
| 15 | `src/ui/media_viewer.py` | `SingleMediaViewer.__init__` | 1777 | **529** | 10 |

### Highest Cyclomatic Complexity Hotspots (Top 10)
1. `PhotoGalleryMainWindow.dispatch_ribbon_action` (`src/ui/main_window.py:9975`) — **CC 348**, 730 LOC
2. `CatalogRepository.query_media_records` (`src/db/repository.py:1138`) — **CC 323**, 897 LOC
3. `SingleMediaViewer.eventFilter` (`src/ui/media_viewer.py:11668`) — **CC 321**, 800 LOC
4. `_render_aero_raw` (`src/ui/ribbon_toolbar.py:95`) — **CC 241**, 2,821 LOC
5. `render_adjusted_image` (`src/imaging/opencv_engine.py:826`) — **CC 186**, 886 LOC
6. `LeftNavigationDock.refresh_trees` (`src/ui/left_nav_dock.py:1315`) — **CC 165**, 429 LOC
7. `_compile_single_smart_rule` (`src/db/repository.py:8140`) — **CC 155**, 436 LOC
8. `parse_xmp_packet_bytes` (`src/workers/xmp_sync_worker.py:568`) — **CC 155**, 318 LOC *(duplicated in `scanner_thumb_worker.py:470`, CC 143, 313 LOC)*
9. `LeftNavigationDock._on_tree_selection_changed` (`src/ui/left_nav_dock.py:2338`) — **CC 152**, 282 LOC
10. `MediaCardDelegate._paint_media_card` (`src/ui/grid_view.py:1428`) — **CC 145**, 413 LOC

---

## 4. Module Coupling & Layer Boundary Audit

### 4.1 Layer Violations (`core/`, `db/`, `imaging/`, `utils/` → `ui/` or `QtWidgets`)
- **Result: 1 minor violation** across the entire non-UI stack (excellent layer discipline overall):
  - `src/utils/scan_logger.py:210` (`from PySide6.QtWidgets` inside an error-dialog helper).
- **Zero** imports of `src.ui.*` from `core/`, `db/`, `imaging/`, or `utils/`.

### 4.2 Circular Import Cycles (11 lazy cycles detected in AST)
All 11 cycles currently work at runtime only because they use function-local lazy imports:
- **`ribbon_toolbar.py` icon-hub cycles (5 cycles):** `ribbon_toolbar` ↔ `folder_manager_dialog`, `dialogs`, `grid_view`, `markup_overlay`, `slideshow_view` — caused almost entirely because `make_wlpg_icon()` lives inside `ribbon_toolbar.py` instead of `icon_provider.py`.
- **`db/` ↔ `workers/` migration cycles (4 cycles):** `db.connection` ↔ `workers.scanner_thumb_worker` ↔ `workers.xmp_sync_worker` ↔ `db.repository` — caused by schema migrations importing `_parse_iso_or_exif_datetime` from `scanner_thumb_worker.py`.
- **`dialogs` ↔ `options_dialog` (1 cycle):** `AppSettingsDialog` embeds `FaceRecognitionOptionsTab` while `options_dialog` imports helpers from `dialogs`.
- **`core.face_engine` ↔ `imaging.creative_effects` (1 cycle):** `face_engine` → `image_loader` → `opencv_engine` → `creative_effects` → `face_engine`.

### 4.3 `src/ui/` Coupling to `main_window`
- **Zero** `src/ui/` modules import `main_window.py` directly.
- Only **9 private-attribute accesses** (`main_win._*` / `mw._*`) across 2 files:
  - `src/ui/grid_view.py` (5x): `_on_face_crop_not_a_face`, `_on_face_crop_not_this_person`, `_on_face_crop_set_display_pic`, `_on_face_crop_tag_as_someone_else`, `_on_ribbon_zoom_changed`.
  - `src/ui/media_viewer.py` (4x): `_on_dismiss_face_requested`, `_on_dock_person_confirm_requested`, `_on_face_crop_set_display_pic`, `_update_revert_button_state`.

### 4.4 Fan-In / Fan-Out (Top 10)
| Top Fan-In (Most Imported) | Count | Top Fan-Out (Most Imports) | Count |
| :--- | ---: | :--- | ---: |
| `src.db.repository` | **30** | `src.ui.main_window` | **63** |
| `src.ui.ribbon_toolbar` | **24** | `src.ui.media_viewer` | **15** |
| `src.utils.paths` | **23** | `src.ui.dialogs` | **12** |
| `src.ui.theme_tokens` | **17** | `src.ui.ribbon_toolbar` | **11** |
| `src.db.connection` | **17** | `src.workers.scanner_thumb_worker` | **9** |
| `src.imaging.creative_effects` | **13** | `src.ui.right_tag_dock` | **8** |
| `src.core.geotag_resolver` | **8** | `src.ui.create_studio.panorama_workspace` | **8** |
| `src.ui.dialogs` | **7** | `src.ui.left_nav_dock` | **7** |
| `src.imaging.image_loader` | **7** | `src.ui.create_studio.photo_fuse_workspace` | **7** |
| `src.core.face_engine` | **7** | `src.ui.create_studio.collage_workspace` | **7** |

---

## 5. Near-Duplication & Sprawl Signals

1. **Inline `.setStyleSheet(` Sprawl: 1,068 calls across `src/ui/`:**
   - Top files: `ribbon_toolbar.py` (**145**), `right_tag_dock.py` (**93**), `create_studio_dialogs.py` (**87**), `dialogs.py` (**77**), `batch_people_view.py` (**74**), `duplicate_finder_dialog.py` (**69**), `people_directory_view.py` (**68**), `search_scope_bar.py` (**53**), `media_viewer.py` (**52**), `main_window.py` (**36**).
   - Many repeat identical Light/Dark scrollbar, secondary button, and info-banner QSS blocks rather than pulling from shared helpers in `theme_tokens.py`.
2. **Duplicated XMP Parser (~315 LOC × 2):**
   - `parse_xmp_packet_bytes()` is implemented twice at nearly identical size and complexity in `src/workers/xmp_sync_worker.py:568` (318 LOC, CC 155) and `src/workers/scanner_thumb_worker.py:470` (313 LOC, CC 143) — a direct drift hazard for XMP metadata safety.
3. **`QSettings` Keys (79 unique keys):**
   - **Zero** normalized-name collisions (e.g. no `theme` vs `Theme`), but mixed naming conventions coexist: flat keys (`theme`, `unsaved_edits_action`, `face_match_threshold`) alongside slash-namespaced keys (`ui/dup_metadata_mode`, `markup/watermark_text`, `db/last_thumb_quick_check_ts`). Centralizing key constants in a small `src/utils/settings_keys.py` would prevent typos.
4. **Cross-View Culling / Action Overlap (`grid_view.py`, `media_viewer.py`, `quick_preview_dialog.py`, `compare_view.py`):**
   - Rating, Flag, Favourite, Rotate, and Delete UI state/handlers are spread across `compare_view.py` (`_on_pane_rating_changed`, `_on_pane_flag_toggled`, `_on_pane_rotate_requested`, `delete_slot`), `media_viewer.py` (`_on_hud_flag_clicked`, `rotate_media`), `grid_view.py`, and `quick_preview_dialog.py` (`CullFlashHud`), though most emit signals back to `main_window.py` for DB persistence.

---

## 6. Top 5 Low-Risk De-Coupling Recommendations (for v0.21.0+)

1. **Move `_render_aero_raw` & `make_wlpg_icon` out of `ribbon_toolbar.py` into `src/ui/icon_provider.py` (with re-export shim):**
   - *Impact:* Cuts **~2,850 LOC** from `ribbon_toolbar.py`, eliminates **5 of the 11 circular import cycles**, and drops `ribbon_toolbar` fan-in from **24** to **~2**.
   - *Risk:* Very low — keep `from src.ui.icon_provider import make_wlpg_icon` re-exported in `ribbon_toolbar.py` for full backward compatibility.
2. **Deduplicate `parse_xmp_packet_bytes()` & `_parse_iso_or_exif_datetime()` into `src/utils/xmp_parser.py`:**
   - *Impact:* Eliminates **~315 LOC** of high-complexity (CC 155) duplicated XML parsing and breaks **all 4 `db/` ↔ `workers/` circular imports** at once.
   - *Risk:* Low — pure functions with existing P0 XMP safety test coverage (`test_p0_safety_and_xmp_preservation.py`).
3. **Qt Style / QSS Consolidation Pass — Part 1 (Low-Risk Shared Helpers in `theme_tokens.py`):**
   - *Impact:* Extract shared helpers for scrollbars, amber info banners, primary/secondary buttons, and dialog cards; trim **200–350** duplicated inline `.setStyleSheet()` calls across `dialogs.py`, `people_directory_view.py`, `duplicate_finder_dialog.py`, and `albums_view.py`.
   - *Risk:* Very low — purely visual CSS consolidation with zero behavioral changes.
4. **Split `dispatch_ribbon_action` (CC 348) into a Dispatch Table in `main_window.py`:**
   - *Impact:* Replaces a 730-line `if/elif` chain with a clean `dict[str, Callable]` + grouped domain handler methods (`_dispatch_edit_action`, `_dispatch_view_action`, `_dispatch_create_action`).
   - *Risk:* Low — mechanical refactor easily verified by existing ribbon tests.
5. **Retire or Thin Legacy `create_studio_dialogs.py` (4,432 LOC, 87 inline stylesheets):**
   - *Impact:* Audit which helpers in `create_studio_dialogs.py` are still imported by `src/ui/create_studio/` or tests, move shared workers/helpers into `src/ui/create_studio/shared_widgets.py`, and archive dead modal dialog code.
   - *Risk:* Low-to-moderate — verify via import graph + Create Studio pytest suite (`test_create_tools*.py`).

---

## 7. v0.21.0 Post-Refactor Verification Delta

After completing Passes 1–4 (icon extraction, XMP/metadata deduplication, `scan_logger.py` cleanup, `create_studio_dialogs.py` retirement, `ThemeTokens` chrome/QSS consolidation, 4th `Dark Modern` theme, and `HoverPreviewController`), the same AST audit was re-run:

| Metric | v0.20.0 Baseline | v0.21.0 Current | Delta |
| :--- | ---: | ---: | ---: |
| **`src/` Python files** | 86 | **90** | `+4` focused modules (`wlpg_icons`, `xmp_parser`, `media_metadata`, `create_studio/workers`, `hover_preview_controller`, `-1` retired `create_studio_dialogs`) |
| **`src/` Total LOC** | 157,685 | **154,408** | **`-3,277 LOC`** (even after adding Dark Modern + Hover Preview) |
| **`ribbon_toolbar.py` LOC / Fan-in** | 16,728 / **24** | **13,823** / **1** | **`-2,905 LOC`**, fan-in **-96%** |
| **`main_window.py` LOC** | 15,081 | **14,850** | **`-231 LOC`** |
| **Circular import cycles in `src/`** | 11 | **2** | **`-9` cycles** (locked by `test_architecture_boundaries.py`) |
| **Non-UI layer violations (`QtWidgets`/`src.ui`)** | 1 | **0** | **100% clean** |
| **Inline `.setStyleSheet(` calls (`src/ui/`)** | 1,068 | **932** | **`-136` calls** |
| **Raw theme `==` comparisons (`src/ui/` excl. `theme_tokens.py`)** | 55 | **12** | **`-43` checks** (remaining 12 are theme-picker UI buttons) |
| **`tests/` Pytest suites / test cases** | 153 / 979 | **155 / 989** | **`+2` suites, `+10` tests** |

---

## 8. v0.32.0 Snapshot & Modularization Delta

Read-only AST measurement across the `v0.32.0` working tree (reflecting `SingleMediaViewer` Save/Retouch extraction, `Year in Review`, `Best Shots`, `FolderBreadcrumbWidget`, expanded `Markup` assets, and `screenshot_detector.py` improvements):

| Metric | v0.21.0 | v0.32.0 Current | Delta |
| :--- | ---: | ---: | :--- |
| **`src/` Python files** | 90 | **144** | `+54` focused modules (incl. `year_in_review`, `highlights_scorer`, `viewer_save_helper`, `viewer_retouch_controller`, `folder_breadcrumb`, `markup_assets`) |
| **`src/` Total LOC** | 154,408 | **189,652** | `+35,244` LOC |
| **`tests/` Pytest suites / total `.py`** | 155 / — | **206 / 212** | `+51` test suites |
| **`tests/` Total LOC / `test_*` cases** | — / 989 | **64,198 / 1,275** | `+286` test cases (33.9% test-to-source LOC ratio) |
| **`src/` files > 1,500 LOC** | 21 (v0.20.0: 22) | **28** | Includes 1 static table (`gazetteer_data.py`, 12,848 LOC) |
| **`ribbon_toolbar.py` LOC** | 13,823 | **13,940** | `-2,788` LOC vs. v0.20.0 (`16,728`) |
| **`main_window.py` LOC** | 14,850 | **15,229** | `+379` LOC vs. v0.21.0 |
| **`media_viewer.py` LOC** | 12,759 (v0.20.0) | **11,294** | **`-1,465` LOC** via `viewer_save_helper.py` & `viewer_retouch_controller.py` |
| **`right_tag_dock.py` LOC** | 8,747 (v0.20.0) | **8,829** | `+82` LOC |
| **`repository.py` LOC** | 8,677 (v0.20.0) | **8,822** | `+145` LOC |
| **`left_nav_dock.py` / `dialogs.py` / `grid_view.py` / `batch_people_view.py` LOC** | — | **5,433 / 5,348 / 4,882 / 4,040** | Current top-10 remaining > 1,500 LOC |

---

## 9. `v0.35.0-pre` AST Static Health Audit & Modularization Delta

Read-only Python AST & static inspection across `src/` and `tests/` (`src/` and `tests/` untouched).

### 9.1 Total Scale (vs. `v0.32.0` Baseline)

| Metric | `v0.32.0` Baseline | `v0.35.0-pre` Current | Delta |
| :--- | ---: | ---: | :--- |
| **`src/` Python files** | 144 | **159** | `+15` focused modules |
| **`src/` Total LOC** | 189,652 | **195,534** | `+5,882` LOC (`182,686` executable + `12,848` `gazetteer_data.py`) |
| **`tests/` Pytest suites (`test_*.py`) / total `.py`** | 206 / 212 | **223 / 229** | `+17` test suites (`+17` `.py` files) |
| **`tests/` Total LOC / `test_*` cases** | 64,198 / 1,275 | **68,085 / 1,372** | `+3,887` LOC / `+97` test cases (`34.8%` test-to-source LOC ratio) |
| **`src/` files > 1,500 LOC** | 28 | **30** | Includes 1 static table (`gazetteer_data.py`, `12,848` LOC) |

### 9.2 Hub-File LOC Comparison (`v0.32.0` vs. `v0.35.0-pre` Splits)

| Hub File | `v0.32.0` LOC | `v0.35.0-pre` LOC | Delta | Notes |
| :--- | ---: | ---: | ---: | :--- |
| `src/ui/main_window.py` | 15,229 | **13,347** | **`-1,882`** | Action dispatch, commands & state helpers extracted |
| `src/ui/media_viewer.py` | 11,294 | **11,417** | `+123` | Viewer + Markup + Spot Fix + Crop + Video |
| `src/ui/ribbon_toolbar.py` | 13,940 | **9,155** | **`-4,785`** | `wlpg_icons.py` (`3,460`) & `ribbon_widgets.py` (`3,299`) extracted |
| `src/db/repository.py` | 8,822 | **8,830** | `+8` | Catalog + Thumbnail + Smart Albums compiler |
| `src/ui/right_tag_dock.py` | 8,829 | **6,395** | **`-2,434`** | Fine-tune / dock panels split |
| `src/ui/dialogs.py` | 5,348 | **4,930** | **`-418`** | Options / dialog helpers split |

### 9.3 Top 15 Largest `.py` Files in `src/`

| Rank | File | LOC | Classes | Functions / Methods |
| ---: | :--- | ---: | ---: | ---: |
| 1 | `src/ui/main_window.py` | **13,347** | 1 | 459 |
| 2 | `src/core/gazetteer_data.py` | **12,848** | 0 | 0 |
| 3 | `src/ui/media_viewer.py` | **11,417** | 14 | 375 |
| 4 | `src/ui/ribbon_toolbar.py` | **9,155** | 1 | 216 |
| 5 | `src/db/repository.py` | **8,830** | 4 | 232 |
| 6 | `src/ui/right_tag_dock.py` | **6,395** | 1 | 160 |
| 7 | `src/ui/left_nav_dock.py` | **5,390** | 4 | 159 |
| 8 | `src/ui/dialogs.py` | **4,930** | 10 | 153 |
| 9 | `src/ui/grid_view.py` | **4,847** | 4 | 129 |
| 10 | `src/ui/batch_people_view.py` | **4,040** | 10 | 131 |
| 11 | `src/ui/wlpg_icons.py` | **3,460** | 0 | 9 |
| 12 | `src/ui/duplicate_finder_dialog.py` | **3,307** | 7 | 126 |
| 13 | `src/ui/ribbon_widgets.py` | **3,299** | 21 | 123 |
| 14 | `src/imaging/creative_effects.py` | **3,183** | 2 | 72 |
| 15 | `src/ui/map_view.py` | **2,965** | 9 | 116 |

### 9.4 Complexity & Hygiene

Across `src/`, **271 functions/methods exceed 100 LOC**.

#### Top 15 Longest Functions / Methods in `src/`
| Rank | File | Function / Method | Line | LOC | Cyclomatic (CC) |
| ---: | :--- | :--- | ---: | ---: | ---: |
| 1 | `src/ui/wlpg_icons.py` | `_render_aero_raw` | 280 | **3,055** | 257 |
| 2 | `src/core/query_parser.py` | `parse_hybrid_query` | 407 | **1,783** | 685 |
| 3 | `src/db/repository.py` | `CatalogRepository.query_media_records` | 1220 | **980** | 346 |
| 4 | `src/db/connection.py` | `DualDatabaseEngine._migrate_catalog_schema` | 241 | **978** | 154 |
| 5 | `src/ui/ribbon_toolbar.py` | `RibbonToolbar._build_markup_tab` | 6633 | **975** | 27 |
| 6 | `src/imaging/opencv_engine.py` | `render_adjusted_image` | 642 | **891** | 187 |
| 7 | `src/ui/media_viewer.py` | `SingleMediaViewer.eventFilter` | 10258 | **863** | 350 |
| 8 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._build_fine_tune_page` | 1329 | **853** | 21 |
| 9 | `src/ui/ribbon_action_dispatcher.py` | `dispatch_ribbon_action` | 22 | **804** | 363 |
| 10 | `src/ui/dialogs.py` | `AppSettingsDialog.__init__` | 442 | **748** | 36 |
| 11 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._apply_stylesheet` | 5690 | **584** | 12 |
| 12 | `src/ui/ribbon_toolbar.py` | `RibbonToolbar.__init__` | 274 | **580** | 4 |
| 13 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock._build_info_page` | 749 | **576** | 10 |
| 14 | `src/ui/media_viewer.py` | `SingleMediaViewer.__init__` | 1641 | **519** | 10 |
| 15 | `src/ui/map_view.py` | `generate_leaflet_html` | 404 | **514** | 2 |

#### Top 15 Highest-Branching (Cyclomatic Complexity) Functions / Methods in `src/`
| Rank | File | Function / Method | Line | CC | LOC |
| ---: | :--- | :--- | ---: | ---: | ---: |
| 1 | `src/core/query_parser.py` | `parse_hybrid_query` | 407 | **685** | 1,783 |
| 2 | `src/ui/ribbon_action_dispatcher.py` | `dispatch_ribbon_action` | 22 | **363** | 804 |
| 3 | `src/ui/media_viewer.py` | `SingleMediaViewer.eventFilter` | 10258 | **350** | 863 |
| 4 | `src/db/repository.py` | `CatalogRepository.query_media_records` | 1220 | **346** | 980 |
| 5 | `src/ui/wlpg_icons.py` | `_render_aero_raw` | 280 | **257** | 3,055 |
| 6 | `src/imaging/opencv_engine.py` | `render_adjusted_image` | 642 | **187** | 891 |
| 7 | `src/ui/left_nav_dock.py` | `LeftNavigationDock.refresh_trees` | 1783 | **176** | 450 |
| 8 | `src/ui/left_nav_dock.py` | `LeftNavigationDock._on_tree_selection_changed` | 2915 | **166** | 299 |
| 9 | `src/db/connection.py` | `DualDatabaseEngine._migrate_catalog_schema` | 241 | **154** | 978 |
| 10 | `src/db/repository.py` | `_compile_single_smart_rule` | 8307 | **154** | 422 |
| 11 | `src/utils/xmp_parser.py` | `parse_xmp_packet_bytes` | 108 | **143** | 313 |
| 12 | `src/ui/right_tag_dock.py` | `TagAndCaptionDock.bind_selection` | 4625 | **137** | 404 |
| 13 | `src/utils/media_metadata.py` | `extract_media_metadata` | 464 | **137** | 350 |
| 14 | `src/ui/left_nav_dock.py` | `LeftNavigationDock._sync_tree_selection` | 2605 | **128** | 293 |
| 15 | `src/db/hybrid_sql_filters.py` | `append_hybrid_sql_filters` | 185 | **127** | 264 |

#### Hygiene & Architectural Checks
- **Duplicate method names in `src/ui/`:** **0** shadowed methods across all UI classes.
- **Non-UI layer violations (`core/`, `db/`, `imaging/`, `utils/` → `src.ui` / `QtWidgets`):** **0** violations.
- **Circular imports:** **0** top-level cycles; **2** lazy function-local SCCs (unchanged from `v0.21.0`):
  - `src.core.face_engine` ↔ `src.imaging.{creative_effects, image_loader, opencv_engine}`
  - `src.ui.dialogs` ↔ `src.ui.options_dialog`
- **Inline `.setStyleSheet(` sprawl in `src/ui/`:** **1,030** calls total (vs. `932` in `v0.21.0` / `1,068` in `v0.20.0`). Top 10 files:
  1. `src/ui/batch_people_view.py` (**85**)
  2. `src/ui/ribbon_widgets.py` (**78**)
  3. `src/ui/dialogs.py` (**72**)
  4. `src/ui/duplicate_finder_dialog.py` (**69**)
  5. `src/ui/right_tag_dock.py` (**68**)
  6. `src/ui/search_scope_bar.py` (**60**)
  7. `src/ui/media_viewer.py` (**57**)
  8. `src/ui/options_dialog.py` (**56**)
  9. `src/ui/ribbon_toolbar.py` (**55**)
  10. `src/ui/person_header_bar.py` (**34**)

---

## 10. `v0.41.0` AST Static Health Audit & Delta vs. `v0.35.0-pre`

Read-only Python AST & static inspection across `src/` and `tests/` (`src/` and `tests/` untouched).

### 10.1 Scale Summary

| Metric | `v0.35.0-pre` Baseline | `v0.41.0` Current | Delta |
| :--- | ---: | ---: | :--- |
| **`src/` Python files** | 159 | **187** | **`+28`** modules |
| **`src/` Total LOC** | 195,534 | **218,165** | **`+22,631`** (`205,317` exec + `12,848` `gazetteer_data.py`) |
| **`src/` files > 1,500 LOC** | 30 | **34** | `+4` |
| **`tests/` total `.py` / `test_*.py` suites** | 229 / 223 | **259 / 253** | **`+30`** suites |
| **`tests/` Total LOC / `test_*` cases** | 68,085 / 1,372 | **77,744 / 1,606** | **`+9,659`** LOC / **`+234`** tests (`35.6%` test-to-source ratio) |
| **Functions/methods > 100 LOC** | 271 | **300** | `+29` |

### 10.2 Top 15 Largest `.py` Files in `src/` & Boundary Headroom

| Rank | File | `v0.35.0` | Current LOC | Boundary Ceiling | Headroom | Top 3 Longest Functions / Methods (name, LOC) |
| ---: | :--- | ---: | ---: | ---: | ---: | :--- |
| 1 | `src/ui/main_window.py` | 13,347 | **13,538** | 13,547 | **`+9` (NEAR)** | `PhotoGalleryMainWindow.__init__` (423); `_connect_signals` (403); `_build_status_bar` (284) |
| 2 | `src/core/gazetteer_data.py` | 12,848 | **12,848** | — | — | *(static data table)* |
| 3 | `src/ui/media_viewer.py` | 11,417 | **11,124** | 11,452 | `+328` | `SingleMediaViewer.eventFilter` (863); `__init__` (519); `_init_floating_toolbars` (403) |
| 4 | `src/ui/ribbon_toolbar.py` | 9,155 | **9,307** | 9,316 | **`+9` (NEAR)** | `RibbonToolbar._build_markup_tab` (975); `__init__` (587); `_build_edit_tab` (320) |
| 5 | `src/db/repository.py` | 8,830 | **8,844** | 8,830 | **`-14` (OVER)** | `CatalogRepository.query_media_records` (956); `_compile_single_smart_rule` (404); `get_gps_matching_candidates` (182) |
| 6 | `src/ui/right_tag_dock.py` | 6,395 | **6,543** | 6,595 | **`+52` (NEAR)** | `TagAndCaptionDock._build_fine_tune_page` (869); `_build_info_page` (585); `_apply_stylesheet` (584) |
| 7 | `src/ui/left_nav_dock.py` | 5,390 | **5,433** | — | — | `LeftNavigationDock.refresh_trees` (450); `_build_context_menu` (308); `_on_tree_selection_changed` (299) |
| 8 | `src/ui/dialogs.py` | 4,930 | **5,121** | 5,350 | `+229` | `AppSettingsDialog.__init__` (798); `ResizePhotoDialog.__init__` (433); `UnsavedChangesDialog.__init__` (262) |
| 9 | `src/ui/grid_view.py` | 4,847 | **5,035** | — | — | `MediaCardDelegate._paint_media_card` (390); `ThumbnailGridView._show_card_context_menu` (349); `_show_background_context_menu` (282) |
| 10 | `src/ui/batch_people_view.py` | 4,040 | **4,220** | — | — | `BatchPeopleView._do_refresh_suggestions` (356); `_build_ui` (254); `_FaceCardDelegate.paint` (215) |
| 11 | `src/ui/wlpg_icons.py` | 3,460 | **3,585** | — | — | `_render_aero_raw` (3,180); `draw_vector_sticker` (168); `make_person_avatar_pixmap` (58) |
| 12 | `src/ui/ribbon_widgets.py` | 3,299 | **3,458** | — | — | `_WLPGPeopleDropdownPopup.__init__` (304); `_WLPGPeopleMenuWidget.__init__` (263); `_RibbonSplitToolButton.paintEvent` (201) |
| 13 | `src/ui/map_view.py` | 2,965 | **3,208** | — | — | `generate_leaflet_html` (657); `AdjustLocationDialog.__init__` (188); `WorldMapView.__init__` (132) |
| 14 | `src/imaging/creative_effects.py` | 3,183 | **3,183** | — | — | `apply_virtual_3d_relighting` (212); `render_3d_cinematic_motion_frame` (176); `estimate_subject_mask` (174) |
| 15 | `src/ui/duplicate_finder_dialog.py` | 3,307 | **2,888** | — | — | `DuplicateFinderView._init_ui` (482); `_append_groups_to_feed_inner` (152); `apply_theme_mode` (148) |

### 10.3 `tests/test_architecture_boundaries.py` Status

`python -m pytest tests/test_architecture_boundaries.py --timeout=20 --maxfail=3 --tb=short -q` → **4 passed, 1 failed**:
- **Layering (`core/`, `db/`, `imaging/`, `utils/` → `src.ui` / `PySide6.QtWidgets`):** **PASS** (0 leaks).
- **No `src/ui/` → `main_window` imports:** **PASS** (0 leaks).
- **Circular import ratchet:** **PASS** (`<= 2` lazy cycles; 0 `ribbon_toolbar` or `db <-> workers` cycles).
- **PyInstaller spec coverage:** **PASS**.
- **God-file LOC ratchet:** **FAIL** — `src/db/repository.py` is **8,844 LOC** vs. ceiling **8,830 LOC** (`-14` LOC over).
- **Within 150 LOC of ceiling:** `main_window.py` (`+9`), `ribbon_toolbar.py` (`+9`), `right_tag_dock.py` (`+52`).

### 10.4 Static Bug, Safety & Hygiene Scan (`src/`)

1. **Duplicate definitions (1):**
   - `src/ui/async_ui_workers.py`: module-level `bind_selection_summary_async` defined twice (lines **54** and **120**; second shadows the first).
2. **Confirmed undefined names / `NameError` traps (23 hits across 10 files; excluding 5 AST false positives for `@prop.setter` and class-body defaults):**
   - `src/db/repository.py:4683` (`merge_people`: `logger`)
   - `src/imaging/image_loader.py:690` (`build_save_pil_image`: `cv2`)
   - `src/ui/create_studio/panorama_workspace.py:569` (`_cv2_to_qpixmap`)
   - `src/ui/create_studio/photo_fuse_workspace.py:88` (`QScrollArea`)
   - `src/ui/dialogs.py:2028` (`_IntegrityCheckRunnable.run`: `@Slot()`)
   - `src/ui/duplicate_finder_dialog.py:2082` (`_GridThumbDecodeWorker`)
   - `src/ui/grid_view.py:4026, 4030` (`make_wlpg_icon`)
   - `src/ui/main_window.py`: `logger` (L8457, L8482, L8985, L11047, L11220, L11234), `time` (L9579, L11416), `np` (L9867), `QThread` (L11403)
   - `src/ui/media_viewer.py`: `os` (L6585, L7580, L10903), `logger` (L9840)
3. **Eager lazy-view triggers (`src/ui/main_window.py`):**
   - `hasattr(self, "duplicate_finder_view")`: **2** occurrences (L11191, L11222).
   - `getattr(self, "media_viewer", None)`: **1** occurrence (L10960).
   - Direct conditional `self.<lazy_view>` checks (mostly `self.media_viewer`): **63** occurrences (e.g., L3187, L3202, L3360, L5194, L6531–7290, L7410, L8312, L8507, L8533, L8551; note L8582/L8587 properly guard with `_is_active_lazy_view("_media_viewer")`).
4. **Worker & threading hazards:**
   - `QRunnable` using `setAutoDelete(True)`: **3** (`_CompareThumbWorker`, `_SemanticEncodeRunnable`, `_Stage1QueryRunnable`).
   - `QRunnable` omitting `setAutoDelete(False)`: **23** (incl. `SmartAlbumCountsWorker`, `SelectionSummaryWorker`, `_HousekeepingWorker`, `FaceDetectionWorker`, `DeltaSyncWorker`, `FolderSyncWorker`, `ThumbnailDecodeWorker`, `SemanticIndexWorker`, `SignatureBackfillWorker`, `BatchThumbCacheWorker`, `BatchFaceCropWorker`, `_AsyncFlushWorker`).
   - `QRunnable.run()` touching `catalog_conn()` / `thumbnails_conn()` without `close_thread_connections()`: **4** (`_FilmstripThumbWorker`, `_DbStatsWorker`, `ThumbnailDecodeWorker`, `SignatureBackfillWorker`). `QThread.run()`: **0** issues.
   - `.signals.*.connect(...)` missing `QueuedConnection`: **75** occurrences across UI/worker wiring (note: Qt `AutoConnection` queues automatically across threads, so not all are active bugs, though explicit `QueuedConnection` improves safety/clarity).
5. **Hardcoded light-only QSS / theme leaks (`src/ui/`):**
   - Total `.setStyleSheet(` calls: **1,197** (`+167` vs. `v0.35.0-pre`'s `1,030`). Top 10: `batch_people_view.py` (89), `ribbon_widgets.py` (84), `dialogs.py` (81), `right_tag_dock.py` (71), `search_scope_bar.py` (60), `options_dialog.py` (56), `media_viewer.py` (55), `ribbon_toolbar.py` (55), `import_workspace/import_panels.py` (41), `import_dialog.py` (36).
   - Hardcoded `#FFFFFF` / `#1E395B` (excl. `theme_tokens.py`, `ribbon_qss.py`): **481** hits across **44** files; top: `wlpg_icons.py` (92 — vector icons), `right_tag_dock.py` (67), `batch_people_view.py` (42), `dialogs.py` (30), `ribbon_widgets.py` (30), `media_viewer.py` (28), `markup_overlay.py` (23), `map_view.py` (18), `ribbon_toolbar.py` (18), `right_dock_widgets.py` (16).
6. **Zero-importer modules in `src/` (5):**
   - `src/ui/import_dialog.py` (**1,359 LOC**) — legacy dialog superseded by `src/ui/import_workspace/` (`test_imports=7`, `text_refs=3`).
   - `src/utils/geotag_resolver.py` (309 LOC, `test_imports=2`, `text_refs=12` — compat shim/moved to `core`).
   - `src/utils/freeze_watchdog.py` (211 LOC, `test_imports=2`, `text_refs=0` — standalone diagnostic helper).
   - `src/db/import_history_ops.py` (124 LOC, `test_imports=0`, `text_refs=1` — lazy/spec-collected helper).
   - `src/ui/main_window.py` (13,538 LOC — entry point).

### 10.5 Best Extraction Seams (Top 4 Hub Files)

| Hub File | Seam 1 (Range, Methods, ~LOC) | Seam 2 (Range, Methods, ~LOC) |
| :--- | :--- | :--- |
| **`src/db/repository.py`** (8,844) | **Smart Album SQL Compiler** → `src/db/smart_album_compiler.py` (`L8270–8844`, 6 pure functions, **~575 LOC**). Zero `self` state; re-export in `repository.py`. Restores ~560 LOC headroom under ratchet. | **`ThumbnailRepository`** → `src/db/thumbnail_repository.py` (`L7867–8267`, 1 class / 19 methods, **~401 LOC**). Uses only `thumbnails_conn()`; zero coupling to `CatalogRepository`. |
| **`src/ui/main_window.py`** (13,538) | **Signal Wiring & Status Bar** → `src/ui/main_window_wiring.py` (`L684–1371`, 2 methods, **~687 LOC**). Follows existing `main_window_commands.py` pattern taking `mw`. | **Map View Controller** → `src/ui/main_window_map_controller.py` (`L7745–8308`, ~16 methods, **~480 LOC**). Already isolated behind `_map_view` lazy backing attribute. |
| **`src/ui/media_viewer.py`** (11,124) | **Markup Controller** → `src/ui/viewer_markup_controller.py` (`L5022–7430`, ~35 methods, **~2,408 LOC**). Self-contained overlay/selection/commit/undo state machine. | **Crop & Perspective Controller** → `src/ui/viewer_crop_controller.py` (`L3874–4939`, 29 methods, **~1,066 LOC**). Zero overlap with markup or video playback. |
| **`src/ui/ribbon_toolbar.py`** (9,307) | **Markup Tab Builder / Theme / Sync** → `src/ui/ribbon_markup_tab.py` (`L6741–8651`, 3 core methods + helpers, **~1,910 LOC**). Takes ribbon host; zero cycles back. | **Contextual Mode Tab Builders** → `src/ui/ribbon_context_tabs.py` (`L4956–6021`, 5 methods, **~1,065 LOC**). Pure QWidget construction for batch people, compare, duplicates, map. |

### 10.6 Pre-Existing Failure Check (`tests/test_v016_favourites_flags_picasa.py`)

- **`test_group_by_favourites_and_permanent_smart_albums` (`heart_rect`):**
  - Test sets `dlg.favourites_enabled = False` (`tests/test_v016_favourites_flags_picasa.py:256–257`) and expects `dlg.heart_rect(card).isEmpty()`.
  - `MediaCardDelegate.heart_rect()` (`src/ui/grid_view.py:718–720`) checks `getattr(self, "show_favourite_badges", True)` instead of `self.favourites_enabled` (initialized at `src/ui/grid_view.py:584`).
- *(Additional failure observed in the same file: `test_picasa_dialog_and_ribbon_signals:135` — `dlg.btn_import.isEnabled()` returned `False` instead of `True`.)*

### 10.7 Post-Refactor Verification Delta (Passes 1–3)

| Hub File | `v0.41.0` Baseline | Post-Pass 3 LOC | Delta | New Ceiling | Headroom |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `src/ui/main_window.py` | 13,538 | **12,640** | **`-898`** | **12,840** | `+200` |
| `src/ui/ribbon_toolbar.py` | 9,307 | **7,520** | **`-1,787`** | **7,720** | `+200` |
| `src/db/repository.py` | 8,844 | **7,850** | **`-994`** | **8,050** | `+200` |

- **New extracted modules:** `smart_album_compiler.py` (`619 LOC`), `thumbnail_repository.py` (`421 LOC`), `ribbon_markup_tab.py` (`2,002 LOC`), `main_window_wiring.py` (`714 LOC`), `main_window_map_controller.py` (`320 LOC`).
- **Static & boundary status:** All 23 confirmed `NameError` traps resolved, shadowed `bind_selection_summary_async` removed, 4 worker DB connection leaks closed, `FolderBreadcrumbWidget` 1 px overflow clamped, `tests/test_architecture_boundaries.py` **5/5 passing** (0 non-UI leaks, 0 `ui -> main_window` imports, `<= 2` lazy cycles).
