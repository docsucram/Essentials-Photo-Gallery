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
