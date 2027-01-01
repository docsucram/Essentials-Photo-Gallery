# Scale Benchmark Results: Before vs. After Optimization (100,000 & 500,000 Items)

**Benchmark Script:** [`tests/benchmark_scale.py`](../tests/benchmark_scale.py)  
**Baseline JSON Data:** [`tests/benchmark_results_100k_500k.json`](../tests/benchmark_results_100k_500k.json)  
**Post-Fix JSON Data:** [`tests/benchmark_results_100k_500k_after.json`](../tests/benchmark_results_100k_500k_after.json)
*Measured: 2026-10-27*

---

## 1. Executive Summary: Verified Before vs. After Improvements

All bottlenecks identified in the 100,000- and 500,000-item scale benchmark have been resolved and verified:

- **Thumbnail Arrival UI Stall Eliminated (`408×` to `4,500×` faster):**
  - **100,000 items:** `1× notify_pixmap_ready()` dropped from **`940.3 ms` -> `2.30 ms`** (`40×` viewport dropped from **`37.6 s` -> `92.1 ms`**).
  - **500,000 items:** `1× notify_pixmap_ready()` dropped from **`4,589.3 ms` -> `1.02 ms`** (`40×` viewport dropped from **`183.6 s` -> `40.8 ms`**).
- **Zero Scroll Hitches at 100k & 500k Items (`60+ FPS` sustained):**
  - Scrolling while thumbnails decode and arrive dropped from **`953.6 ms` max frame (4 hitches) -> `10.49 ms` max frame (0 hitches)** at 100k, and from **`4,448.7 ms` max frame -> `13.89 ms` max frame (0 hitches)** at 500k.
  - Contended scrolling with active background workers dropped from **`111.2 ms` -> `14.40 ms` (0 hitches)** at 100k, and from **`300.9 ms` -> `19.49 ms` (0 hitches >50ms)** at 500k.
- **Catalog Load & Layout (`set_records` + `query_media_records` + Mosaic):**
  - `set_records() + endResetModel()` at 500k dropped from **`4,541.4 ms` -> `25.7 ms` (`176× faster`)**.
  - `query_media_records()` dropped from **`551.1 ms` -> `212.9 ms` (`2.6× faster`)** at 100k, and **`3,712.0 ms` -> `1,123.3 ms` (`3.3× faster`)** at 500k.
  - `compute_mosaic_geometry()` dropped from **`185.6 ms` -> `45.7 ms` (`4.1× faster`)** at 100k, and **`1,267.9 ms` -> `243.4 ms` (`5.2× faster`)** at 500k.
- **Cold Viewport First-Thumbnail Latency Cut in Half (`~2.2× faster`):**
  - Emitting `thumbnail_ready` immediately after JPEG decode (before WebP encode & DB commit) + keeping worker SQLite connections alive cut cold first-thumbnail latency from **`46.0 ms` -> `28.4 ms`** at 100k and **`176.9 ms` -> `78.1 ms`** at 500k (with zero UI freeze afterward).

---

## 2. Before vs. After Benchmark Tables (100,000 & 500,000 Items)

### A. Model & Qt `QListView` Virtualization Layer

| Metric | 100k Before | 100k After | 500k Before | 500k After | Speedup |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`set_records()` + Qt `endResetModel()`** | `1,510.4 ms` | **`557.8 ms`** | `4,541.4 ms` | **`25.7 ms`** | **2.7× – 176.7× faster** |
| **1× `notify_pixmap_ready()` UI Cost** | `940.3 ms` | **`2.30 ms`** | `4,589.3 ms` | **`1.02 ms`** | **408× – 4,500× faster** |
| **40× `notify_pixmap_ready()` (1 Viewport)** | `37,611.8 ms` | **`92.1 ms`** | `183,571.0 ms` | **`40.8 ms`** | **408× – 4,500× faster** |
| **Mosaic Layout `compute_mosaic_geometry()`** | `185.6 ms` | **`45.7 ms`** | `1,267.9 ms` | **`243.4 ms`** | **4.1× – 5.2× faster** |
| **Lazy `_ensure_id_index()` dict build** | `6.17 ms` | **`5.83 ms`** | `34.74 ms` | **`33.17 ms`** | $O(1)$ amortized lookup |

---

### B. Continuous Scroll Frame Times (200 Steps Across Entire Catalog)

| Scroll Scenario | 100k Before (p95 / Max / Hitches) | 100k After (p95 / Max / Hitches) | 500k Before (p95 / Max / Hitches) | 500k After (p95 / Max / Hitches) |
| :--- | :---: | :---: | :---: | :---: |
| **1. Empty Cache Scroll** | `10.25 / 12.03 ms` (0) | **`9.88 / 11.49 ms` (0)** | `10.44 / 12.78 ms` (0) | **`10.30 / 12.66 ms` (0)** |
| **2. Warm `256×256` Pixmap Scroll** | `14.26 / 16.28 ms` (0, 2 >16.6ms) | **`11.08 / 13.01 ms` (0, 0 >16.6ms)** | `14.74 / 17.44 ms` (0, 4 >16.6ms) | **`11.20 / 15.52 ms` (0, 0 >16.6ms)** |
| **3. Contended Scroll (BG Workers)** | `13.29 / 111.23 ms` (**1 hitch**) | **`11.15 / 14.40 ms` (0 hitches)** | `14.90 / 300.90 ms` (**1 hitch**) | **`11.58 / 19.49 ms` (0 hitches)** |
| **4. Scroll + Thumbnail Arrivals** | `907.7 / 953.6 ms` (**4 hitches**) | **`8.82 / 10.49 ms` (0 hitches)** | `4,399 / 4,448 ms` (**4 hitches**) | **`11.56 / 13.89 ms` (0 hitches)** |

---

### C. SQLite Query & Navigation Refresh Latencies (`CatalogRepository`)

| SQL Operation | 100k Before | 100k After | 500k Before | 500k After | Speedup |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`query_media_records` (All Items, Date Sort)** | `551.1 ms` | **`212.9 ms`** | `3,712.0 ms` | **`1,123.3 ms`** | **2.6× – 3.3× faster** |
| **`query_media_records` (Folder + 100 Subfolders)** | `503.5 ms` | **`227.5 ms`** | `3,957.5 ms` | **`1,516.7 ms`** | **2.2× – 2.6× faster** |
| **`get_date_tree_counts()` (Nav Tree Refresh)** | `64.7 ms` | **`45.8 ms`** | `281.5 ms` | **`74.1 ms`** | **1.4× – 3.8× faster** |
| **`get_rating_counts()` (Nav Tree Refresh)** | `6.4 ms` | **`5.9 ms`** | `47.3 ms` | **`46.4 ms`** | Raw tuple cursor |
| **Total `refresh_navigation_and_autocomplete` SQL** | `71.3 ms` | **`51.9 ms`** | `329.1 ms` | **`120.7 ms`** | **1.4× – 2.7× faster** |
| **Scroll Path Lookup (`_ensure_media_path_lookup`)** | `0.18 ms` (SQL) | **`0.00 ms` (In-Memory)** | `0.24 ms` (SQL) | **`0.00 ms` (In-Memory)** | **Zero main-thread SQL** |

---

### D. Thumbnail Decode & Cache Pipeline (40 Visible Items = 1 Full Viewport)

| Thumbnail Pipeline Metric | 100k Before | 100k After | 500k Before | 500k After | Improvement |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **40× Worker SQLite Reads** | `106.54 ms` (close/reopen) | **`0.26 ms` (persistent)** | `112.14 ms` (close/reopen) | **`0.25 ms` (persistent)** | **410× – 448× faster** |
| **Cold 40-Item Viewport (First Thumbnail Ready)** | `46.0 ms` (+940ms UI stall) | **`28.4 ms` (+0ms stall)** | `176.9 ms` (+4.5s UI stall) | **`78.1 ms` (+0ms stall)** | **~2.2× faster worker + no UI stall** |
| **Cold 40-Item Viewport (All 40 Decoded)** | `258.1 ms` | **`204.1 ms`** | `182.0 ms` | **`120.2 ms`** | **1.3× – 1.5× faster** |
| **Warm 40-Item Viewport (Batched SQL Read)** | `23.8 ms` | **`19.6 ms`** | `16.7 ms` | **`12.4 ms`** | **Sub-20ms full viewport** |

---

## 3. v0.12.0 Verification Run & Editor/Colour Pop Micro-Benchmarks

*Measured: 2026-11-13 (`QT_QPA_PLATFORM=offscreen`, `tests/benchmark_scale.py` + v0.12.0 pipeline micro-benchmarks)*

### A. 100,000 & 500,000 Item Scale Regression Check (`tests/benchmark_scale.py`)

| Metric | 100k (v0.12.0) | 500k (v0.12.0) | Status |
| :--- | :---: | :---: | :--- |
| **`set_records()` + Qt `endResetModel()`** | `13.3 ms` | `37.4 ms` | Pass (no regression) |
| **1× `notify_pixmap_ready()` / 40× Est.** | `1.1 ms` / `45.7 ms` | `1.8 ms` / `70.1 ms` | Pass (direct update `3.53 ms` / `6.50 ms`) |
| **Mosaic Layout `compute_mosaic_geometry()`** | `44.3 ms` | `293.3 ms` | Pass |
| **SQL `query_all` / `query_folder` / `nav_refresh`** | `205.2 / 235.2 / 50.3 ms` | `1,389.5 / 1,880.2 / 148.1 ms` | Pass |
| **Scroll: Empty / Warm `p95`** | `10.34 / 12.84 ms` | `10.25 / 12.71 ms` | Pass (`60+ FPS`) |
| **Scroll: Contended / Arrival Max** | `15.27 / 11.17 ms` | `17.07 / 10.62 ms` | Pass (0 hitches) |
| **Cold 40-Item Viewport (First / Total)** | `24.3 ms` / `211.6 ms` | `26.5 ms` / `116.9 ms` | Pass |
| **Warm 40-Item Viewport (Workers / Batched SQL)** | `45.8 ms` / `22.6 ms` | `45.6 ms` / `23.0 ms` | Pass |

### B. Editor Stage Cache & Colour Pop Multi-Pick Speedups (`v0.12.0`)

| Pipeline Benchmark (`1280×853` Proxy, `960×640` Scrub) | Baseline / Cold | v0.12.0 Optimized | Speedup |
| :--- | :---: | :---: | :--- |
| **Editor `render_adjusted_image` (`1280px` cold, Denoise+Dehaze+LAB+Vignette)** | `270.3 ms` | — | Baseline |
| **Editor `dd_img` Stage Cache Hit (adjusting Exposure/LAB)** | `270.3 ms` | **`81.5 ms`** | **3.3× faster** |
| **Editor `tl_img` Stage Cache Hit (adjusting Vignette/Preset)** | `270.3 ms` | **`25.8 ms`** | **10.5× faster** |
| **Editor `960px` Active Scrub Proxy (cold)** | `270.3 ms` | **`87.0 ms`** | **3.1× faster** |
| **Colour Pop 4-Colour Mask (active tolerance scrub)** | `112.1 ms` | **`32.6 ms`** | **3.4× faster** |
| **Colour Pop 4-Colour Mask (released, `guided_filter_matte`)** | `112.1 ms` | **`43.9 ms`** | **2.6× faster** |

---

## 4. v0.16.0 P1/P2 & New Subsystem Micro-Benchmarks (20,000-Item Catalog)

*Measured: 2026-11-21 (Temporary SSD `DualDatabaseEngine`, 20,000 geotagged rows)*

| Operation (v0.16.0) | Measured Latency | Throughput / Notes |
| :--- | :---: | :--- |
| **`query_media_records()` (20k rows + `_annotate_media_records`)** | **`43.01 ms`** | Scales linearly with `100k` (`212.9 ms` in §2C) — zero regression from stacking/offline/live-photo annotations |
| **`query_map_cluster_media_ids()` (lazy click, 2,040 IDs)** | **`1.47 ms`** | Replaces upfront `GROUP_CONCAT` string splitting across all clusters |
| **`put_webp_blobs_batch()` (256 × 4 KB blobs)** | **`3.39 ms`** | Batched single-transaction commits (`ThumbnailWriteCoalescer`) |
| **`get_webp_blobs_batch()` (256 cached blobs)** | **`0.27 ms`** | **~1.05 µs/thumb** (vs `23.8 ms` for 40× individual reads in §2D baseline) |
| **`extract_tiff_embedded_jpeg()` (Tier-0 RAW fast-path)** | **`0.291 ms/file`** | `14.56 ms` for 50 files — avoids `rawpy.imread()` completely |
| **`detect_motion_photo_offset()` (EOI/XMP tail scan)** | **`0.277 ms/file`** | `27.73 ms` for 100 JPEGs |
| **`query_map_overview_cells()` (20k *distinct* 0.01° cells)** | `84.17 ms` | Worst-case 1-item-per-cell spread; runs **once** on map load, 0 SQL on pan/zoom |


---

## 5. v0.17.0 Pre-Release Benchmarks & Architecture Review

*Measured: 2026-11-25 (`QT_QPA_PLATFORM=offscreen`, `tests/benchmark_scale.py`, `tests/benchmark_scale_v2.py`, and v0.17.0 subsystem micro-benchmarks on Windows CPU / SSD)*

### A. 100,000 & 500,000 Item Scale Regression Check (`tests/benchmark_scale.py`)

| Metric | 100k (v0.12.0) | 100k (v0.17.0-pre) | 500k (v0.12.0) | 500k (v0.17.0-pre) | Trend / Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`set_records()` + Qt `endResetModel()`** | `13.3 ms` | `26.9 ms` | `37.4 ms` | `44.8 ms` | Pass (sub-50ms at 500k) |
| **1× `notify_pixmap_ready()` / 40× Est.** | `1.1 / 45.7 ms` | `1.6 / 62.9 ms` | `1.8 / 70.1 ms` | `4.4 / 177.9 ms` | Direct update: `4.04 ms` / `7.15 ms` |
| **Mosaic Layout `compute_mosaic_geometry()`** | `44.3 ms` | `51.6 ms` | `293.3 ms` | `330.9 ms` | +13% vs v0.12.0 |
| **SQL `query_all` (Date Sort)** | `205.2 ms` | `246.3 ms` | `1,389.5 ms` | `1,720.8 ms` | +20–24% (extra `media` columns/annotations) |
| **SQL `query_folder` (100 Subfolders)** | `235.2 ms` | `277.9 ms` | `1,880.2 ms` | `2,348.3 ms` | +18–25% vs v0.12.0 |
| **SQL `nav_refresh_sql` (Nav Tree Counts)** | `50.3 ms` | **`98.8 ms`** | `148.1 ms` | **`665.8 ms`** | **Watchlist (~2×–4.5× vs v0.12.0)** |
| **Scroll: Empty / Warm `p95`** | `10.34 / 12.84 ms` | `10.67 / 12.77 ms` | `10.25 / 12.71 ms` | `15.69 / 13.05 ms` | Pass (`60+ FPS`) |
| **Scroll: Contended / Arrival Max** | `15.27 / 11.17 ms` | `16.06 / 11.16 ms` | `17.07 / 10.62 ms` | `15.58 / 7.18 ms` | Pass (0 hitches) |
| **Cold 40-Item Viewport (First / Total)** | `24.3 / 211.6 ms` | `63.7 / 457.3 ms` | `26.5 / 116.9 ms` | `40.0 / 228.8 ms` | Varies with CPU thermal/background load |
| **Warm 40-Item Viewport (Workers / Batched SQL)** | `45.8 / 22.6 ms` | `53.7 / 39.1 ms` | `45.6 / 23.0 ms` | `49.6 / 33.1 ms` | Persistent conn: `0.24–0.25 ms` vs `95 ms` reopen |

---

### B. People Directory & Batch People Tagging (`tests/benchmark_scale_v2.py`)

| Operation | 50,000 Images (33k Faces) | 500,000 Images (333k Faces) | Notes |
| :--- | :---: | :---: | :--- |
| **`get_total_media_count()`** | `10.91 ms` | `229.60 ms` | Full table count without cached summary |
| **`get_folders()`** | `0.20 ms` | `1.02 ms` | 26 / 251 folders |
| **`get_date_tree_counts()`** | `11.32 ms` | `149.16 ms` | 2 / 7 date buckets |
| **`get_people_directory_data()`** | `20.75 ms` | `252.54 ms` | 100 / 300 named people |
| **`get_pending_face_suggestions(limit=5000)`** | `50.98 ms` | **`275.57 ms`** | Uses `idx_media_people_state` + `USE TEMP B-TREE FOR ORDER BY` |
| **Avatar Picker Strip Query** | `0.54 ms` | `0.36 ms` | Fast PK `IN (...)` lookup |

---

### C. v0.17.0 Subsystem Micro-Benchmarks (20k Catalog, Semantic AI, Editor, Colour Pop, LaMa)

| Subsystem / Operation | Measured Latency | Notes |
| :--- | :---: | :--- |
| **`query_media_records()` (20k rows)** | `43.67 ms` | Flat vs v0.16.0 (`43.01 ms`) |
| **`query_media_records()` Multi-Select (5 folders + 3 cameras, 20k)** | `15.34 ms` | 800 matching rows |
| **`get_places_hierarchy()` / `get_date_tree_counts()` (20k)** | `11.91 ms` / `3.51 ms` | Fast at 20k; grows linearly at 500k |
| **`query_map_overview_cells()` (20k distinct 0.01° cells)** | `85.83 ms` | Flat vs v0.16.0 (`84.17 ms`) |
| **`put_webp_blobs_batch(256)` / `get_webp_blobs_batch(256)`** | `2.44 ms` / `0.61 ms` | ~2.4 µs/thumb cached read |
| **`detect_motion_photo_offset()` (100 JPEGs)** | `0.721 ms/file` | `72.09 ms` total |
| **Semantic AI `load_matrix()` (20k / 100k fp16 vectors)** | `118.94 ms` / **`675.95 ms`** | One-time cold load into RAM; keep off GUI thread |
| **Semantic AI `compute_subject_counts()` (12 presets, 20k / 100k)** | **`2.62 ms`** / **`11.36 ms`** | Batched `mat @ subj_mat.T` after matrix load |
| **Semantic AI `query_by_vector()` (20k / 100k)** | **`0.54 ms`** / **`4.10 ms`** | Sub-5ms semantic search at 100k photos |
| **Editor `render_adjusted_image` (`1280×853` cold / `dd_img` / `tl_img`)** | `282.61` / `92.13` / `24.44 ms` | Consistent with v0.12.0 stage cache |
| **Colour Pop Quick Styles (`1280×853`, `style_red` / `style_warm`)** | `57.54 ms` / `56.53 ms` | Interactive single-click response |
| **LaMa Object Eraser (`inpaint_object_lama`, 4K ROI, warm CPU)** | **`1,427.22 ms`** | Runs asynchronously off GUI thread in Spot Fix |

---

### D. Candidate Improvements, Further Testing & Trade-Offs (Pre-Release Review)

#### Potential Improvements (Not Yet Implemented)
1. **Navigation Tree Refresh SQL (`nav_refresh_sql`: `98.8 ms` @ 100k, `665.8 ms` @ 500k):**
   - Investigate why `nav_refresh_sql` grew 2×–4.5× since v0.12.0 (likely additional `WHERE is_missing = 0 AND is_rejected = 0` / `folders.is_private = 0` joins or unindexed `date_taken` / `location_*` group-bys) and move full `refresh_trees()` SQL off the main thread or maintain lightweight summary counts.
2. **Covering Index for `get_pending_face_suggestions()` (`275.6 ms` @ 500k):**
   - `EXPLAIN QUERY PLAN` shows `USE TEMP B-TREE FOR ORDER BY` over all `state = 0` rows. A partial covering index on `media_people(state, suggested_person_id, similarity_score DESC) WHERE state = 0` would eliminate the temp B-tree sort at 500k scale.
3. **Full-Catalog `query_media_records()` (`1.72 s` @ 500k, `2.35 s` for 100-subfolder query):**
   - Materializing 500k Python `MediaItemRecord` objects in one synchronous call on the GUI thread causes a noticeable pause when switching views; consider incremental/background query execution or a lighter projection for the initial viewport.
4. **Semantic Matrix Cold Load (`675.95 ms` @ 100k):**
   - Ensure `SemanticVectorRepository.load_matrix()` is always warmed on a background thread (never on the first synchronous text/subject click on the GUI thread), and consider storing the matrix as a contiguous memory-mapped `.npy` sidecar or reading blobs via `np.frombuffer` without per-row Python loops.
5. **Synchronous LaMa Inpainting in Straighten (`apply_crop` → `straighten_with_ai_fill`):**
   - Like Object Eraser (`~1.43 s`), `straighten_with_ai_fill` still runs LaMa synchronously on the GUI thread (~1.4 s stall in `freeze_traces.log`); moving it to the same async worker pattern would eliminate that stall.

#### Useful Further Testing
- **Real-world cold startup & view-switch profiling (`tests/benchmark_startup_and_views.py`)** against an actual multi-100k user `catalog.db` (measuring `MainWindow.__init__`, People Directory, Person Grid, Face Crops toggle, and return to Gallery).
- **Grouped Mosaic scroll & resize benchmark** (100k items grouped by Camera / Date / Folder, measuring scroll frame `p95` and zoom slider responsiveness).
- **Concurrent background worker contention**: measure UI frame times while Face Scan + Semantic Indexer + Thumbnail Writer + Folder Watcher run simultaneously.
- **Memory footprint tracking (RSS)** at 100k & 500k items with `catalog_model`, `SemanticVectorRepository` float32 matrix (~205 MB at 100k), and `LruCache` active.

#### Compromises & Trade-Offs to Weigh
- **SQLite indexes vs. scan/write speed & DB size:** Adding composite/partial indexes speeds up `nav_refresh_sql` and `get_pending_face_suggestions`, at the cost of ~5–15% slower initial folder ingestion and larger `catalog.db` size.
- **Semantic matrix RAM (`float32` vs `float16`):** Keeping the cached matrix in `float32` gives `4.1 ms` search at 100k (~205 MB RAM); keeping `float16` halves RAM (~102 MB) but slows CPU BLAS matmul significantly because NumPy upcasts `float16` on CPU.
- **Async queries vs. UI complexity:** Moving `query_media_records` and `nav_refresh_sql` fully off the GUI thread prevents >600 ms stalls at 500k items, but requires generation-token cancellation so rapid filter clicks never display stale results.
- **LaMa CPU latency vs. quality:** `lama_fp32.onnx` on CPU takes ~1.4 s per 512×512 ROI; quantized int8 LaMa or DirectML GPU (`onnxruntime-directml`) could cut latency 3–5×, at the trade-off of model packaging size or GPU driver compatibility.


---

## 6. v0.18.0 Priority 1, 2 & 3 Optimization Results (Before vs. After)

*Measured: 2026-11-25 (`tests/benchmark_v018_targets.py`, `tests/benchmark_scale_v2.py`, and Priority 3 micro-benchmarks)*

### Summary of Changes
- **Priority 1 (Navigation Tree SQL):** Added covering partial indexes (`idx_media_rating_active`, `idx_media_date_active`, `idx_media_places_active`) and replaced unconditional `JOIN folders f` + `COALESCE(m.is_missing, 0) = 0` with `_get_hidden_folder_ids()` (`folder_id NOT IN (...)` only when excluded/private folders exist) and `is_missing = 0`, enabling pure index-only covering scans.
- **Priority 2 (Batch People Tagging):** Added leading-`state` partial indexes (`idx_media_people_pending_named`, `idx_media_people_pending_unnamed`, `idx_media_people_pending_person`) and split `get_pending_face_suggestions(include_unnamed=True)` into two index-ordered `LIMIT` queries, eliminating `USE TEMP B-TREE FOR ORDER BY`.
- **Priority 3 (Async AI Straighten/Expand & Vectorized Semantic Matrix Load):** Offloaded `straighten_with_ai_fill` / `expand_canvas_with_ai_fill` in `SingleMediaViewer.apply_crop()` to a 1-thread `QThreadPool`, vectorized `SemanticVectorRepository.load_matrix()` (`b"".join` + single `np.frombuffer` + in-place L2 normalization), and added a 2.5 s post-startup background prewarm (`_prewarm_semantic_matrix_async`).

| Operation | Scale | v0.17.0-pre (Before) | v0.18.0 (After) | Speedup / Impact |
| :--- | :---: | :---: | :---: | :--- |
| **`get_rating_counts()`** | 100k / 500k | `48.37` / `539.55 ms` | **`3.62`** / **`24.64 ms`** | **13.4× – 21.9× faster** |
| **`get_places_hierarchy()`** | 100k / 500k | `117.68` / `616.83 ms` | **`8.09`** / **`55.68 ms`** | **11.1× – 14.5× faster** |
| **`get_date_tree_counts()`** | 100k / 500k | `27.66` / `191.59 ms` | **`13.95`** / **`140.38 ms`** | **1.4× – 2.0× faster** |
| **Total Nav Tree SQL** | 100k / 500k | `194.37` / `1,348.69 ms` | **`26.16`** / **`221.42 ms`** | **6.1× – 7.4× faster** |
| **`get_pending_face_suggestions(limit=5000)`** | 50k / 500k | `50.98` / `275.57 ms` | **`19.25`** / **`27.78 ms`** | **2.6× – 9.9× faster** |
| **Semantic `load_matrix()` (cold)** | 20k / 100k | `118.94` / `675.95 ms` | **`83.21`** / **`403.20 ms`** | **1.4× – 1.7× faster + 0 ms GUI block (bg prewarm)** |
| **AI Straighten / Expand Fill (`apply_crop`)** | 4K ROI | `~1,427 ms` (GUI stall) | **`0 ms` GUI stall** | Runs asynchronously on `QThreadPool` |
| **Bulk Insert Trade-Off (500k rows + 333k faces)** | 500k | `21.76 s` | `23.17 s` | `+6.5%` one-time ingestion cost |

---

## 7. v0.26.0 Cold-Start Baseline vs. v0.28.0-dev Startup, RSS & Populated-Library Benchmarks

*Measured: 2026-12-06 (`v0.26.0` empty DB) & 2026-12-07 (`v0.28.0-dev` Before/After startup fixes on empty DB, real `525.46 MB` `db/catalog.db` via `tests/benchmark_startup_and_views.py`, and `100k`/`500k` synthetic targets via `tests/benchmark_v018_targets.py`)*

### A. Cold-Start & Working-Set RSS Comparison (Fresh Subprocess, Empty DB, `defer_initial_load=True`)

| Cold-Start Measurement | v0.26.0 (2026-12-06) | v0.28.0-dev Before Fixes | v0.28.0-dev After Fixes (2026-12-07) | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | **`546.0 ms`** | `772.2 ms` | **`721.8 ms`** | `Heavy modules loaded: ['cv2']` (`skimage`, `face_engine`, `onnxruntime`, `opencv_engine`, `media_viewer` unloaded) |
| **`create_app()` (pre-applied `popup_chrome_qss`)** | **`19.9 ms`** | `66.3 ms` | **`64.0 ms`** | Eliminates duplicate startup stylesheet repolish |
| **`DualDatabaseEngine` init** | **`33.6 ms`** | `41.1 ms` | **`40.8 ms`** | Empty catalog & thumbnail DB |
| **`MainWindow(defer_initial_load=True).__init__`** | **`733.1 ms`** | `2,520.9 ms` | `2,276.0 ms` | Lazy `face_worker` + merged `set_dark_mode` QSS; active theme/icon settings (`dark_modern`/`fluent` loads `qtawesome`) |
| **`show()` + initial events** | **`182.0 ms`** | `325.1 ms` | `340.9 ms` | First-paint window display |
| **`_complete_deferred_startup()`** | **`8.1 ms`** | `43.9 ms` | `55.0 ms` | Strictly `1× rebuild_and_run_query()` (down from `2×`) |
| **Full Cold Boot (`import main` → first paint / hydrated)** | **`1,514.7 ms` / `1,522.8 ms`** | `3,725.6 ms` / `3,769.5 ms` | `3,443.5 ms` / `3,498.5 ms` | `~282 ms` faster first paint vs. v0.28.0-dev baseline |
| **Working-Set RSS (`psutil` / `K32GetProcessMemoryInfo`)** | **`172.7 MB`** | `371.4 MB` | `370.2 MB` | Saved `QSettings` `dark_modern` + `fluent` `qtawesome` glyphs vs. `wlpg_aero` |

---

### B. Populated Real-World Catalog Startup & View Switching (`tests/benchmark_startup_and_views.py`)

*Measured: 2026-12-07 against `db/catalog.db` (`525.46 MB`, `~101k–115k` rows, `defer_initial_load=False`)*

| Phase / Operation | v0.28.0-dev Before | v0.28.0-dev After | Delta / Notes |
| :--- | :---: | :---: | :--- |
| **1. Python imports (`PySide6 + MainWindow`)** | `535.08 ms` | **`513.01 ms`** | `-4.1%` |
| **2. `QApplication` creation** | `23.25 ms` | `30.44 ms` | — |
| **3. `DualDatabaseEngine` & schema checks** | `390.54 ms` | `396.82 ms` | `525.46 MB` WAL DB |
| **4. `PhotoGalleryMainWindow.__init__()` (`defer=False`)** | `8,406.50 ms` | **`6,596.82 ms`** | **`-1.81 s` (`2.87M → 1.33M` function calls)** |
| **— `query_media_records()` inside `__init__`** | `2×` (`2,638 ms`) | **`1×` (`530 ms`)** | **Duplicate startup query eliminated (`5.0×` faster)** |
| **— `setStyleSheet()` inside `__init__`** | `999×` (`826 ms`) | `998×` (**`710 ms`**) | Merged `set_dark_mode` + `dark_modern` QSS |
| **5. `window.show()` + initial `processEvents()`** | `3,216.08 ms` | **`2,532.77 ms`** | **`-683 ms` (`-21.2%`)** |
| **Phase 2: Open People Directory View** | `457.91 ms` | **`399.98 ms`** | `315.47 ms` open + `84.51 ms` render |
| **Phase 3: Open Person Grid (`24k+` photos)** | `1,292.51 ms` | `1,450.80 ms` | `'Nansumay Robinson'` |
| **Phase 4: Toggle Face Crops (`'crops'` / `'photos'`)** | `1,833.64 ms` / `483.68 ms` | **`961.61 ms` / `324.50 ms`** | **`-47.6%` faster crops switch** |
| **Phase 5: Return to full Gallery grid** | `382.88 ms` | **`336.96 ms`** | — |

---

### C. 100k & 500k Synthetic Scale Targets Comparison (`tests/benchmark_v018_targets.py`)

| Operation | Scale | v0.18.0 | v0.28.0-dev (2026-12-07) | Trend |
| :--- | :---: | :---: | :---: | :--- |
| **`get_folders()`** | 100k / 500k | — | **`0.44 ms`** / **`0.43 ms`** | Sub-millisecond |
| **`get_date_tree_counts()`** | 100k / 500k | `13.95` / `140.38 ms` | `20.17` / `147.29 ms` | Flat at 500k (`+4.9%`) |
| **`get_rating_counts()`** | 100k / 500k | `3.62` / `24.64 ms` | `6.73` / `26.63 ms` | Flat at 500k (`+8.1%`) |
| **`get_places_hierarchy()`** | 100k / 500k | `8.09` / `55.68 ms` | `13.78` / `76.32 ms` | `+37%` at 500k |
| **`get_tag_tree()` / `get_people_list()`** | 100k / 500k | — | **`0.33 / 0.19 ms`** (100k), **`0.20 / 0.11 ms`** (500k) | Sub-millisecond |
| **Total Nav Tree SQL (`total_nav_sql_ms`)** | 100k / 500k | `26.16` / `221.42 ms` | `41.64` / `250.98 ms` | `+13.3%` at 500k |
| **Grouped Mosaic 100k (`switch` / `scroll p95` / `scroll max` / `zoom`)** | 100k | — | `153.08 ms` / `17.33 ms` / `19.71 ms` / `103.09 ms` | `~60 FPS` scroll |
| **RSS Progression (`before 100k` → `after 100k recs` → `after mosaic`)** | 100k | — | `138.5 MB` → `233.2 MB` → `253.3 MB` | `+114.8 MB` for 100k records + mosaic |

---

## 8. v0.31.0 (Prerelease) Viewer Fluidity, Single-Instance Handoff & Cold-Start Benchmarks

*Measured: 2026-12-14 (`QT_QPA_PLATFORM=offscreen`, `SingleMediaViewer` end-to-end `load_media() + processEvents()` on realistic textured 12 MP & 24 MP JPEGs, cross-process `QLocalServer`/`QLocalSocket` handoff, and fresh-subprocess empty-DB cold start with `defer_initial_load=True`)*

### A. Single Image View JPEG Flip Fluidity (`ViewerPrefetchCache` Before vs. After)

Tests step sequentially through a folder of JPEGs comparing pre-v0.31.0 synchronous disk decoding against v0.31.0's bounded `ViewerPrefetchCache` (`max_entries=7`, `<= 128 MB` RAM cap, 1-thread sequential background decoder, forward-first `(1, 2, -1, -2)` priority, selective cancellation, priority-protected eviction, and off-thread `1280px`/`960px` proxy pre-computation).

| Resolution & Flip Scenario | Before (No Prefetch) Median / p95 / Max | After (v0.31.0 Prefetch) Median / p95 / Max | Cache Hits / RAM | Speedup |
| :--- | :---: | :---: | :---: | :--- |
| **12 MP (`4000×3000`, ~2.4 MB) — Interactive step (`200 ms` dwell)** | `144.9` / `148.7` / `150.3 ms` | **`47.5`** / **`53.0`** / **`72.1 ms`** | `13/13` (`103.0 MB`) | **3.05× faster** |
| **12 MP (`4000×3000`, ~2.4 MB) — Hold `→` rapid fly-through (`60 ms` cadence)** | `136.3` / `140.8` / `141.7 ms` | **`65.1`** / `196.2` / `201.9 ms` | `8/13` (`103.0 MB`) | **2.09× faster** |
| **12 MP (`4000×3000`, ~2.4 MB) — Lock zoom `150%` step (`200 ms` dwell)** | `129.2` / `136.3` / `140.7 ms` | **`48.2`** / **`60.3`** / **`68.0 ms`** | `13/13` (`103.0 MB`) | **2.68× faster** |
| **12 MP (`4000×3000`, ~2.4 MB) — Zero-dwell burst (`0 ms` cadence)** | `139.0` / `148.4` / `151.2 ms` | `165.1` / `179.1` / `180.1 ms` | `3/13` (`103.0 MB`) | `0.84×` (burst GIL overlap) |
| **24 MP (`6000×4000`, ~4.9 MB) — Interactive step (`200 ms` dwell)** | `248.5` / `255.7` / `255.7 ms` | **`138.2`** / `421.7` / `421.7 ms` | `7/9` (`68.7 MB`) | **1.80× faster** |
| **24 MP (`6000×4000`, ~4.9 MB) — Lock zoom `150%` step (`200 ms` dwell)** | `242.4` / `274.0` / `274.0 ms` | **`124.6`** / `369.5` / `369.5 ms` | `8/9` (`68.7 MB`) | **1.95× faster** |
| **24 MP (`6000×4000`, ~4.9 MB) — Hold `→` (`60 ms`) / Zero-dwell (`0 ms`)** | `240.3` / `239.4 ms` | `330.9` / `338.9 ms` | `1/9` / `0/9` (`68.7 MB`) | `0.73×` / `0.71×` (decode > cadence) |

> **Key Takeaways:**
> - For typical interactive browsing (`>= 200 ms` dwell) and `Lock zoom` burst inspection, v0.31.0 is **2.7×–3.05× faster** on 12 MP JPEGs (`~48 ms` median, `100%` hit rate) and **1.8×–1.95× faster** on 24 MP JPEGs (`~125–138 ms` median).
> - Holding `→` rapidly (`60 ms` cadence) on 12 MP JPEGs is **2.09× faster** (`136.3 ms → 65.1 ms` median).
> - When stepping faster than a single 24 MP JPEG can decode from disk (`<= 60 ms` cadence or `0 ms` synthetic bursts), the background worker cannot finish ahead of the key repeat and briefly contends with the foreground decode (`0.71×–0.84×`); once the user pauses for even `~150 ms`, the next step hits cache immediately.

### B. Single-Instance `"Open with"` IPC Handoff & Cold-Start / RSS Regression Check

| Measurement | v0.26.0 (2026-12-06) | v0.28.0-dev (2026-12-07) | v0.31.0-pre (2026-12-14) | Delta / Notes |
| :--- | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | `546.0 ms` | `721.8 ms` | `1,043.6 ms` | `Heavy modules loaded: ['cv2']` (`skimage`, `onnxruntime`, `face_engine`, `opencv_engine`, `media_viewer` remain unloaded) |
| **`create_app()`** | `19.9 ms` | `64.0 ms` | `61.3 ms` | Flat vs. v0.28.0-dev |
| **`DualDatabaseEngine` init (empty DB)** | `33.6 ms` | `40.8 ms` | `57.9 ms` | Includes schema & index checks |
| **`MainWindow(defer_initial_load=True).__init__`** | `733.1 ms` | `2,276.0 ms` | **`1,130.1 ms`** | **2.0× faster vs. v0.28.0-dev** |
| **`show()` + initial events** | `182.0 ms` | `340.9 ms` | **`303.5 ms`** | `-11%` vs. v0.28.0-dev |
| **Full Cold Boot (`import main` → first paint)** | `1,514.7 ms` | `3,443.5 ms` | **`2,596.4 ms`** | **`-847 ms` faster vs. v0.28.0-dev** |
| **Working-Set RSS (empty DB)** | `172.7 MB` | `370.2 MB` | **`174.5 MB`** | Back to v0.26.0 baseline (`-53%` vs. v0.28.0-dev) |
| **Single-Instance `"Open with"` IPC Handoff (fresh subprocess → primary)** | — | `~3,444 ms` (new process) | **`184.4 ms`** | **~14× faster** than spawning a cold second window (exits before SQLite / `MainWindow`) |


---

## 9. v0.34.0 Cold-Start, Import Hygiene & v0.32–v0.34 Subsystem Benchmarks

*Measured: 2026-12-15 (`QT_QPA_PLATFORM=offscreen`, clean second-run empty-DB cold boot with `defer_initial_load=True`, real `525.46 MB` `db/catalog.db` with `100,892` active rows / `98,721` dated rows via `tests/benchmark_startup_and_views.py`, and v0.32–v0.34 SQL/UI micro-benchmarks)*

### A. Cold-Start & Working-Set RSS Before vs. After Import Hygiene (Empty DB, `defer_initial_load=True`)

| Measurement | v0.31.0-pre | v0.34.0-pre (Before Fixes) | v0.34.0 (`wlpg_aero`) | v0.34.0 (`dark_modern`) | Delta / Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | `1,043.6 ms` | `524.0 ms` (`wlpg_aero`) / `506.2 ms` (`dark_modern`) | `564.5 ms` | **`420.2 ms`** | `~1.8×–2.5×` faster vs. v0.31.0 |
| **`create_app()`** | `61.3 ms` | `40.0` / `43.0 ms` | `43.1 ms` | `33.4 ms` | — |
| **`DualDatabaseEngine` init (empty DB)** | `57.9 ms` | `46.7` / `45.4 ms` | `45.9 ms` | `43.8 ms` | — |
| **`MainWindow(defer_initial_load=True).__init__`** | `1,130.1 ms` | `1,329.0` / `1,415.5 ms` | **`1,084.5 ms`** | `1,349.4 ms` | **`-244.5 ms`** (`wlpg_aero`) after lazy imports |
| **`show()` + initial events** | `303.5 ms` | `310.6` / `311.0 ms` | `326.6 ms` | **`202.3 ms`** | — |
| **Full Cold Boot (first paint)** | `2,596.4 ms` | `2,250.3` / `2,321.0 ms` | **`2,064.6 ms`** | **`2,049.0 ms`** | **`-532 to -547 ms` faster** vs. v0.31.0 |
| **Hydrated Total (`_complete_deferred_startup`)** | — | `2,267.5` / `2,334.8 ms` | **`2,078.2 ms`** | **`2,057.3 ms`** | — |
| **Working-Set RSS (empty DB)** | `174.5 MB` | `177.3` / `199.9 MB` | **`170.2 MB`** | **`191.9 MB`** | **`-7.1 MB`** (`wlpg_aero`) / **`-8.0 MB`** (`dark_modern`) |
| **Heavy/Lazy Modules Loaded at Boot** | `['cv2']` | `['cv2', 'PIL.ImageCms', 'exiftool_service']` | **`[]` (0 leaked)** | **`[]` (0 leaked)** | `cv2`, `skimage`, `onnxruntime`, `rawpy`, `PIL.ImageCms`, `QtWebEngineWidgets`, `exiftool_service`, `legacy_reference`, `qtawesome` (`wlpg_aero`), and all lazy views remain unloaded |

### B. Populated Real-World Catalog Startup & View Switching (`525.46 MB` `db/catalog.db`, `100,892` Active Rows)

| Phase / Operation | v0.28.0-dev After | v0.34.0-pre (Before) | v0.34.0 (After) | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **`PhotoGalleryMainWindow.__init__()` (`cProfile`)** | `6,596.8 ms` | `6,793.2 ms` | **`2,279.5 ms`** | `setStyleSheet`: `1,074` calls (`489 ms` tottime) |
| **`PhotoGalleryMainWindow.__init__()` (unprofiled)** | — | `2,325.0 ms` | **`1,913.1 ms`** | **`-412.0 ms`** (`-17.7%`) |
| **`window.show()` + `processEvents()` (unprofiled)** | `2,532.8 ms` | `316.0 ms` | **`231.1 ms`** | **`11×` faster** vs. v0.28.0-dev |
| **Startup `rebuild_and_run_query()` / `query_media_records()`** | `1×` (`530 ms`) | `1×` (`110.5` / `105.2 ms`) | **`1×` (`93.7` / `90.7 ms`)** | Strictly single startup query preserved |
| **Working-Set RSS (populated `100k` DB)** | — | `512.7 MB` | **`504.5 MB`** | `-8.2 MB` |
| **Gallery → People Directory View** | `400.0 ms` | `443.9 ms` | `470.8 ms` | `415.1 ms` open + `55.7 ms` render |
| **Person Grid (`'Nansumay Robinson'`, `25,104` photos)** | `1,450.8 ms` | `800.3 ms` | **`314.6 ms`** | **`4.6×` faster** vs. v0.28.0-dev |
| **Face Crops Toggle (`'crops'` / `'photos'`)** | `961.6` / `324.5 ms` | `119.6` / `25.3 ms` | **`99.9` / `10.6 ms`** | **`9.6×`–`30.6×` faster** vs. v0.28.0-dev |
| **Gallery → Albums → Gallery** | — | `165.9` / `50.0 ms` | **`116.9` / `36.5 ms`** | — |
| **People → Gallery** | `337.0 ms` | `54.9 ms` | **`49.0 ms`** | — |

### C. v0.32–v0.34 Interactive & SQL Paths (`db/catalog.db`, `100,892` Active Rows)

| Subsystem / Operation | Before Fixes | After Fixes | Query Plan / Notes |
| :--- | :---: | :---: | :--- |
| **`timeline_queries`: Year / All-Months / Any-Year / Daily** | `0.65 / 0.66 / 0.47 / 0.34 ms` | **`0.67 / 0.69 / 0.47 / 0.31 ms`** | `SCAN f` (`105`) → `SEARCH m USING INDEX idx_media_folder_id` → `USE TEMP B-TREE FOR GROUP BY` |
| **`DateHeatmapPopover` (first / warm reopen)** | `138.6` / `85.2 ms` | **`130.7` / `63.2 ms`** | — |
| **`TimelineView` (first / warm reopen)** | `100.2` / `8.2 ms` | **`80.2` / `7.8 ms`** | Lazy widget instantiated only on first open |
| **Best Shots (`highlights_scorer.py`, `1,846` folder / `7,683` year)** | `186.1` / `556.9 ms` | **`136.6` / `520.7 ms`** | Returns `20` / `150` diversity-spread picks |
| **Smart Search v2 `build_catalog_entity_index()`** | `142.9 ms` | `173.0 ms` | `17` people, `454` places, `781` tags, `159` cameras, `23` lenses |
| **Smart Search v2 `parse_hybrid_query()` (`5` queries)** | `75.9–107.7 ms` | **`1.95–3.64 ms`** (`14.1 ms` cold) | **~30× faster** (`dict_key not in raw_lower` pre-filter avoids `~2,385` `re.compile()` calls/query) |
| **Smart Search v2 `query_media_records()` (`portrait chef`, `vertical`, `has_faces`, `Alex NOT Ava`, `Fujifilm`, `35mm`)** | `71.0–217.2 ms` | `76.5–251.9 ms` | `SCAN m USING INDEX idx_media_effective_date` + `SCAN media_ocr_fts` + `CREATE BLOOM FILTER` |
| **Full-Metadata Literal SQL (`build_literal_term_sql('chef')`)** | `1,193.6 ms` | **`125.7 ms`** | **9.5× faster** (`LIST SUBQUERY` + `CREATE BLOOM FILTER` replacing 3× correlated scalar subqueries) |
| **Info Pane `bind_selection()` + `FolderBreadcrumbWidget` (`20` steps)** | `NameError` fixed (`os`) | **`11.31 ms` median** (`0.09 ms` SQL + `4.29 ms` bind + `6.85 ms` paint) | Zero exceptions; sub-16 ms selection stepping |

---

## 10. v0.35.0 UI Cleanup, Lazy-View Hygiene & Grid Scroll Benchmarks

*Measured: 2026-12-16 (`QT_QPA_PLATFORM=offscreen`, clean second-run subprocesses for empty-DB cold boot with `defer_initial_load=True`, real `525.46 MB` `db/catalog.db` via `tests/benchmark_startup_and_views.py` + unprofiled run, and warm grid scroll / context-menu micro-benchmarks)*

### A. Empty-DB Cold Boot (`defer_initial_load=True`) vs. Section 9 (`v0.34.0`)

| Measurement | v0.34.0 (`wlpg_aero`) | v0.35.0 (`wlpg_aero`) | v0.34.0 (`dark_modern`) | v0.35.0 (`dark_modern`) | Delta / Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | `564.5 ms` | **`423.7 ms`** | `420.2 ms` | `425.4 ms` | **`-140.8 ms`** (`wlpg_aero`) |
| **`create_app()`** | `43.1 ms` | **`29.8 ms`** | `33.4 ms` | `34.1 ms` | — |
| **`DualDatabaseEngine` init (empty DB)** | `45.9 ms` | **`43.3 ms`** | `43.8 ms` | **`42.1 ms`** | — |
| **`MainWindow(defer_initial_load=True).__init__`** | `1,084.5 ms` | **`750.4 ms`** | `1,349.4 ms` | **`851.9 ms`** | **`-334.1 ms`** (`wlpg_aero`) / **`-497.5 ms`** (`dark_modern`) |
| **`show()` + initial events** | `326.6 ms` | **`218.5 ms`** | `202.3 ms` | `207.0 ms` | **`-108.1 ms`** (`wlpg_aero`) |
| **Full Cold Boot / Hydrated Total** | `2,064.6` / `2,078.2 ms` | **`1,465.7 ms`** | `2,049.0` / `2,057.3 ms` | **`1,560.4 ms`** | **`-612.5 ms`** (`wlpg_aero`) / **`-496.9 ms`** (`dark_modern`) |
| **Working-Set RSS (empty DB)** | `170.2 MB` | **`169.8 MB`** | `191.9 MB` | `192.1 MB` | Flat vs. `v0.34.0` |
| **Loaded Modules Check (`sys.modules`)** | `[]` | `['PIL.Image', 'numpy', 'src.ui.dialogs']` | `[]` | `['PIL.Image', 'numpy', 'src.ui.dialogs', 'qtawesome']` | `cv2`, `skimage`, `onnxruntime`, `PIL.ImageCms`, `exiftool_service`, `media_viewer`, `timeline_view`, `opencv_engine`, `rawpy`, `QtWebEngineWidgets`, and `qtawesome` (under Aero) remain unloaded |

### B. Populated Real-World Catalog Startup & View Switching (`525.46 MB` `db/catalog.db`)

| Phase / Operation | v0.34.0 (After) | v0.35.0 | Delta / Notes |
| :--- | :---: | :---: | :--- |
| **`PhotoGalleryMainWindow.__init__()` (`cProfile`)** | `2,279.5 ms` | **`1,933.74 ms`** | **`-345.8 ms`** (`1,042,561` calls; `setStyleSheet`: `1,290/1,213` calls, `392 ms` tottime) |
| **`PhotoGalleryMainWindow.__init__()` (unprofiled)** | `1,913.1 ms` | **`1,721.0 ms`** | **`-192.1 ms`** (`-10.0%`) |
| **Unprofiled Startup Total (`import` → `show()`)** | — | **`2,532.2 ms`** | `import`: `503.1 ms`, `QApp`: `18.3 ms`, `DB`: `42.0 ms`, `init`: `1,721.0 ms`, `show`: `247.0 ms` |
| **`query_media_records()` at startup** | `1×` (`90.7 ms`) | **`1×` (`92.5 ms`)** | Strictly single startup query preserved |
| **Working-Set RSS (populated catalog)** | `504.5 MB` | `521.0 MB` | `+16.5 MB` |
| **Lazy Views (`None` after startup + folder click + `get_active_target_ids()`)** | — | **All 6 `None`** | `_media_viewer`, `_compare_view`, `_duplicate_finder_view`, `_batch_people_view`, `_albums_view`, `_people_directory_view` all remain `None` |
| **Gallery → People Directory View** | `470.8 ms` | **`303.68 ms`** | **`-35.5%`** (`256.99 ms` open + `46.69 ms` render) |
| **Person Grid (`'Nansumay Robinson'`, `25,104` photos)** | `314.6 ms` | **`225.92 ms`** | **`-28.2%`** |
| **Face Crops Toggle (`'crops'` / `'photos'`)** | `99.9` / `10.6 ms` | `147.37` / `19.97 ms` | — |
| **People → Gallery** | `49.0 ms` | `63.47 ms` | — |
| **Gallery → Albums → Gallery (unprofiled)** | `116.9` / `36.5 ms` | `147.6` / **`1.7 ms`** | Warm return to Gallery is `1.7 ms` |

### C. Grid Scroll & Context-Menu Micro-Benchmarks

| Micro-Benchmark | Measurement | Notes |
| :--- | :---: | :--- |
| **Warm Grid Scroll (`60` frames, `sb.maximum() = 59,055`)** | **`p50: 4.08 ms` / `p95: 9.16 ms` / `max: 13.36 ms`** | All `60` frames under `16.6 ms` (`60 FPS`) |
| **`get_windows_open_with_apps("jpg")` (`16` apps) — Uncached / Cached** | **`16.911 ms`** / **`0.0009 ms`** (median, `100` calls) | **`~18,790×`** speedup on cached context-menu lookups |

---

## 11. v0.44.0 Startup Trace, Cold-Boot, Populated-Catalog & Trend Comparison

*Measured: 2026-12-24 (`QT_QPA_PLATFORM=offscreen`, clean second-run subprocesses for empty-DB cold boot with `defer_initial_load=True`, real `550.66 MB` `db/catalog.db` with `100,893` active rows / `98,721` dated rows, plus live dev startup traces from [`logs/startup_timings.log`](../logs/startup_timings.log))*

### A. Empty-DB Cold Boot (`defer_initial_load=True`) vs. Past Versions

| Measurement | v0.26.0 | v0.28.0-dev | v0.31.0-pre | v0.34.0 (`wlpg_aero`) | v0.35.0 (`wlpg_aero`) | v0.44.0 (`wlpg_aero`) | v0.44.0 (`dark_modern`) | Delta (v0.44.0 vs. v0.35.0) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | `546.0 ms` | `721.8 ms` | `1,043.6 ms` | `564.5 ms` | **`423.7 ms`** | `499.6 ms` | `555.5 ms` | `+75.9 ms` (`+17.9%`) |
| **`create_app()`** | `19.9 ms` | `64.0 ms` | `61.3 ms` | `43.1 ms` | **`29.8 ms`** | `38.8 ms` | `44.1 ms` | `+9.0 ms` |
| **`DualDatabaseEngine` init (empty DB)** | `33.6 ms` | `40.8 ms` | `57.9 ms` | `45.9 ms` | `43.3 ms` | **`41.7 ms`** | `43.3 ms` | `-1.6 ms` (flat) |
| **`MainWindow(defer_initial_load=True).__init__`** | `733.1 ms` | `2,276.0 ms` | `1,130.1 ms` | `1,084.5 ms` | **`750.4 ms`** | `1,275.3 ms` | `1,494.0 ms` | **`+524.9 ms`** (`+69.9%` `wlpg_aero`) |
| **`show()` + initial events** | `182.0 ms` | `340.9 ms` | `303.5 ms` | `326.6 ms` | **`218.5 ms`** | `258.7 ms` | `320.1 ms` | `+40.2 ms` (`+18.4%`) |
| **Full Cold Boot / Hydrated Total** | `1,514.7 / 1,522.8 ms` | `3,443.5 / 3,498.5 ms` | `2,596.4 ms` | `2,064.6 / 2,078.2 ms` | **`1,465.7 ms`** | `2,114.1 / 2,125.1 ms` | `2,456.9 / 2,469.2 ms` | **`+659.4 ms`** (`+45.0%` `wlpg_aero`); **`+908.8 ms`** (`dark_modern` vs. `1,560.4 ms`) |
| **Working-Set RSS (empty DB)** | `172.7 MB` | `370.2 MB` | `174.5 MB` | `170.2 MB` | **`169.8 MB`** | `172.8 MB` | `195.0 MB` | `+3.0 MB` (`wlpg_aero`), `+2.9 MB` (`dark_modern`) |
| **Loaded Modules (`sys.modules`)** | `['cv2']` | `['cv2']` | `['cv2']` | `[]` | `['PIL.Image', 'numpy', 'src.ui.dialogs']` | `['PIL.Image', 'numpy', 'src.ui.dialogs', 'src.ui.export_dialog', 'src.ui.folder_manager_dialog']` | same + `'qtawesome'` | **2 new eager dialog imports** (`cv2`, `skimage`, `onnxruntime`, `rawpy`, `PIL.ImageCms`, `exiftool_service`, `QtWebEngineWidgets`, and all 6 lazy views remain unloaded) |

> **Why v0.44.0 regressed on empty-DB cold boot vs. v0.35.0:**
> - `src/ui/left_nav_dock.py:90` eagerly imports `TagMergeConfirmDialog` from `src/ui/dialogs.py`, which now re-exports `src/ui/export_dialog.py` (`1,640` lines) at module import time (`src/ui/dialogs.py:2325`).
> - `src/ui/ribbon_toolbar.py:695, 2017, 2928` imports `_make_feature_icon` from `src/ui/folder_manager_dialog.py`, pulling the full Folder Manager dialog module into startup.
> - Inside `MainWindow.__init__`, stylesheet application (`theme_ribbon_done`: `624–661 ms` + `theme_right_dock_done`: `166–185 ms`) accounts for the majority of the build time.

---

### B. Populated Real-World Catalog Startup & View Switching (`550.66 MB` `db/catalog.db`, `100,893` Active Rows)

| Phase / Operation | v0.28.0-dev After | v0.34.0 (After) | v0.35.0 | v0.44.0 (`defer=False`) | Delta (v0.44.0 vs. v0.35.0) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`PhotoGalleryMainWindow.__init__()` (`cProfile`)** | `6,596.8 ms` | `2,279.5 ms` | **`1,933.7 ms`** | `2,955.8 ms` | **`+1,022.1 ms`** (`+52.9%`, `871,897` calls) |
| **`PhotoGalleryMainWindow.__init__()` (unprofiled)** | — | `1,913.1 ms` | **`1,721.0 ms`** | `2,750.0 ms` | **`+1,029.0 ms`** (`+59.8%`) |
| **Unprofiled Startup Total (`import` → `show()`)** | — | — | **`2,532.2 ms`** | `3,576.6 ms` | **`+1,044.4 ms`** (`import`: `529.7`, `QApp`: `32.1`, `DB`: `8.0`, `init`: `2,750.0`, `show`: `256.8 ms`) |
| **`query_media_records()` at startup** | `1×` (`530 ms`) | `1×` (`90.7 ms`) | `1×` (`92.5 ms`) | **`1×` (`66.4–67.6 ms`)** | **`-27%` faster** (strictly single query preserved) |
| **Working-Set RSS (populated `100k` DB)** | — | `504.5 MB` | `521.0 MB` | **`476.7–478.0 MB`** | **`-43 to -44 MB` leaner** (`-8.5%`) |
| **Lazy Views (`None` after boot)** | — | — | All 6 `None` | **All 6 `None`** | No lazy view regressions |
| **Gallery → People Directory View** | `400.0 ms` | `470.8 ms` | `303.7 ms` | **`248.1–270.3 ms`** | **`-18.3%` faster** (`228.3 ms` open + `19.8 ms` render) |
| **Person Grid (`'Nansumay Robinson'`, `25,104` photos)** | `1,450.8 ms` | `314.6 ms` | `225.9 ms` | **`209.0–215.5 ms`** | **`-7.5%` faster** (`6.9×` faster vs. v0.28.0-dev) |
| **Face Crops Toggle (`'crops'` / `'photos'`)** | `961.6 / 324.5 ms` | `99.9 / 10.6 ms` | `147.4 / 20.0 ms` | `133.4 / 24.8 ms` | Flat (`-9.5%` crops, `+4.8 ms` photos) |
| **People → Gallery** | `337.0 ms` | `49.0 ms` | `63.5 ms` | `86.7–100.9 ms` | `+23 to +37 ms` |
| **Gallery → Albums → Gallery** | — | `116.9 / 36.5 ms` | `147.6 / 1.7 ms` | **`102.5–114.1`** / `106.3–109.4 ms` | Opening Albums is faster (`-23%`); return to Gallery regressed (`1.7 → 106.3 ms`) |
| **Library Maintenance SQL (`get_library_maintenance_summaries()`)** | — | — | — | **`234.95–249.59 ms`** | New in v0.44.0 (6 built-in views; runs synchronously in `left_nav_dock.py:2543` during startup!) |
| **Warm Grid Scroll (`60` frames, `sb.maximum() = 61,733`)** | — | — | `p50: 4.08 / p95: 9.16 / max: 13.36 ms` (0 >16.6 ms) | `p50: 2.35–3.08 / p95: 10.52–10.87 / max: 55.15–80.64 ms` (`1–3` >16.6 ms) | Better median (`p50`), slightly higher `p95` and occasional single-frame hitch |

**`cProfile` Top Hotspots in `PhotoGalleryMainWindow.__init__()` (`defer=False`, `2,955.8 ms`, `871,897` calls):**
- `sqlite3.Connection.execute` (`292/270` calls): **`815 ms` tottime / `1,007 ms` cumtime** (`+232 ms` `fetchall` + `186 ms` `get_tag_tree`)
- `QApplication.setStyleSheet` (`1` call): **`513 ms` tottime**
- `QWidget.setStyleSheet` (`1,185/1,108` calls): **`461 ms` tottime** (combined `setStyleSheet`: **`974 ms`** vs. `392 ms` in v0.35.0 — **`+582 ms`**)

---

### C. Live Dev Startup Trace (`logs/startup_timings.log`, `550.66 MB` `catalog.db`, `wlpg_aero`)

| Run Timestamp | Context | `imports_done` | `ribbon_built` Δ | `theme_ribbon_done` Δ | `hydration_nav_done` Δ | `restore_pre_query` Δ | `restore_query_done` Δ | Total (`deferred_hydration_done`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `2026-12-23 08:42:53` | Pre-v0.44.0 (warm) | `815.3 ms` | `780.0 ms` | `669.4 ms` | `774.0 ms` | `107.6 ms` | `75.2 ms` | `4,432.1 ms` |
| **`2026-12-23 08:50:29`** | **Pre-v0.44.0 (fastest warm)** | **`522.3 ms`** | `770.1 ms` | `624.9 ms` | **`162.3 ms`** | **`74.9 ms`** | `50.2 ms` | **`3,116.5 ms`** |
| `2026-12-23 09:28:31` | Pre-v0.44.0 (cold imports) | `2,014.9 ms` | `1,609.1 ms` | `635.0 ms` | **`170.6 ms`** | `86.4 ms` | `15.0 ms` | `5,620.0 ms` |
| `2026-12-23 22:38:40` | Empty DB (`0.00 MB`, outlier) | — | `158.1 ms` | `5,785.1 ms` | `4.3 ms` | `32,131.5 ms` | `9.0 ms` | `38,861.9 ms` |
| `2026-12-24 05:33:33` | v0.44.0 dev (cold imports) | `2,399.8 ms` | `860.3 ms` | `662.1 ms` | `660.5 ms` | `87.7 ms` | `64.8 ms` | `5,893.7 ms` |
| `2026-12-24 06:00:56` | v0.44.0 dev (warm) | `565.6 ms` | `1,498.0 ms` | `623.6 ms` | `457.1 ms` | `308.8 ms` | `59.9 ms` | `4,524.8 ms` |
| **`2026-12-24 06:12:11`** | **v0.44.0 dev (warm)** | **`501.6 ms`** | **`470.0 ms`** | **`617.9 ms`** | `455.2 ms` | `309.6 ms` | `55.8 ms` | **`3,333.3 ms`** |
| **`2026-12-24 06:22:32`** | **v0.44.0 dev (warm)** | **`500.7 ms`** | **`502.4 ms`** | `624.4 ms` | `449.1 ms` | `311.1 ms` | `56.9 ms` | **`3,353.3 ms`** |
| `2026-12-24 18:16:03` | v0.44.0 (cold OS cache) | `1,920.6 ms` | `1,319.8 ms` | `660.6 ms` | `3,314.6 ms` | `2,423.9 ms` | `549.8 ms` | `11,700.6 ms` |
| `2026-12-24 18:16:23` | v0.44.0 (warm relaunch +20s) | `513.5 ms` | `631.8 ms` | `631.2 ms` | `446.0 ms` | `1,593.6 ms` | `393.6 ms` | `5,224.9 ms` |
| *Offscreen `defer=True`* | *v0.44.0 benchmark (warm)* | *`543.1 ms`* | *`286.7 ms`* | *`677.8 ms`* | *`599.8 ms`* | *`342.7 ms`* | *`92.3 ms`* | *`3,290.5 ms`* |

### D. How v0.44.0 Is Doing vs. Past Versions & Top v0.45.0 Optimization Targets

**Wins (kept or improved):**
- **Populated-catalog RSS dropped** to **`476.7–478.0 MB`** (down **`~43 MB`** vs. `v0.35.0` and **`~27 MB`** vs. `v0.34.0`).
- **Startup media query got faster:** single `query_media_records()` at boot dropped from `90.7–92.5 ms` (`v0.34–v0.35`) to **`66.4–67.6 ms`** (`v0.44.0`).
- **View switching improved across People & Albums:** People Directory **`248.1 ms`** (`-18%` vs. `v0.35.0`), Person Grid `25k` photos **`209.0 ms`** (`6.9×` faster than `v0.28.0-dev`), Gallery → Albums **`102.5–114.1 ms`** (`-23%`).
- **All 6 lazy secondary views stay `None` at boot**, and heavy CV/AI/RAW/WebEngine/ExifTool modules stay unloaded.

**Regressions to fix in v0.45.0:**
1. **Move Library Maintenance counts off synchronous startup (`~235–250 ms` regression):** `hydration_nav_done` jumped from **`162–171 ms`** on `2026-12-23` to **`446–457 ms`** on `2026-12-24` because `repo.get_library_maintenance_summaries()` runs synchronously inside `src/ui/left_nav_dock.py:2543` during boot hydration. Computing those 6 counts asynchronously (or caching them) recovers **`~250 ms`** on populated launches.
2. **Audit `restore_pre_query` (`75–108 ms → 309–311 ms` warm, spiking to `1.59–2.42 s`):** `2026-12-24` warm runs consistently spend **`+220 ms`** more between `hydration_nav_done` and `restore_pre_query` than `2026-12-23` runs.
3. **Break 2 eager dialog imports (`~76–100 ms` + cleaner module graph):** Lazy-import `src.ui.export_dialog` inside `src/ui/dialogs.py` (or use `__getattr__`), and move `_make_feature_icon` out of `src/ui/folder_manager_dialog.py` so `ribbon_toolbar.py` never imports Folder Manager at startup.
4. **Trim `setStyleSheet` overhead (`974 ms` in `cProfile` vs. `392 ms` in `v0.35.0`):** `theme_ribbon_done` consistently costs **`618–669 ms`** on every launch and is the single biggest UI-construction block during cold boot.
5. **Check warm `Albums → Gallery` return (`1.7 ms → 106.3 ms`)** and the occasional single-frame scroll hitch (`max: 55–81 ms` vs. `13.4 ms` in `v0.35.0`).

---

## 12. v0.45.0 Lazy Contextual Ribbon Tabs & Startup Recovery Benchmarks

*Measured: 2026-12-25 (`QT_QPA_PLATFORM=offscreen`, clean second-run empty-DB subprocesses with `defer_initial_load=True`, real `550.66 MB` `db/catalog.db` with `defer=False` unprofiled, and live dev startup traces from [`logs/startup_timings.log`](../logs/startup_timings.log))*

### A. Empty-DB Cold Boot (`defer_initial_load=True`) vs. v0.44.0 (§11)

| Measurement | v0.44.0 (`wlpg_aero`) | v0.45.0 (`wlpg_aero`) | v0.44.0 (`dark_modern`) | v0.45.0 (`dark_modern`) | Delta (v0.45.0 vs. v0.44.0) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`import main` + UI modules** | `499.6 ms` | **`406.1 ms`** | `555.5 ms` | **`457.4 ms`** | **`-93.5 ms`** (`wlpg_aero`) / **`-98.1 ms`** (`dark_modern`) |
| **`create_app()`** | `38.8 ms` | **`33.5 ms`** | `44.1 ms` | **`42.3 ms`** | `-5.3 ms` / `-1.8 ms` |
| **`DualDatabaseEngine` init (empty DB)** | `41.7 ms` | **`36.5 ms`** | `43.3 ms` | **`42.1 ms`** | `-5.2 ms` / `-1.2 ms` |
| **`MainWindow(defer_initial_load=True).__init__`** | `1,275.3 ms` | **`1,220.7 ms`** | `1,494.0 ms` | **`1,157.5 ms`** | **`-54.6 ms`** (`wlpg_aero`) / **`-336.5 ms`** (`dark_modern`) |
| **`show()` + initial events** | `258.7 ms` | **`167.3 ms`** | `320.1 ms` | **`184.7 ms`** | **`-91.4 ms`** (`wlpg_aero`) / **`-135.4 ms`** (`dark_modern`) |
| **Full Cold Boot / Hydrated Total** | `2,114.1 / 2,125.1 ms` | **`1,866.3 / 1,876.1 ms`** | `2,456.9 / 2,469.2 ms` | **`1,887.3 / 1,899.1 ms`** | **`-249.0 ms`** (`wlpg_aero`) / **`-570.1 ms`** (`dark_modern`) |
| **Working-Set RSS (empty DB)** | `172.8 MB` | **`156.2 MB`** | `195.0 MB` | **`155.9 MB`** | **`-16.6 MB`** (`wlpg_aero`) / **`-39.1 MB`** (`dark_modern`) |
| **Heavy / Lazy Modules Loaded (`sys.modules`)** | `export_dialog`, `folder_manager_dialog` | **`[]` (0 leaked)** | same + `qtawesome` | **`[]` (0 leaked)** | Both eager dialog imports removed; `image_basket`, `cv2`, `skimage`, `onnxruntime`, `rawpy`, `PIL.ImageCms`, `exiftool_service`, `media_viewer`, `timeline_view`, and `qtawesome` remain unloaded |
| **Contextual Ribbon Tabs Built at Boot** | 7 eager | **`[]` (0 built)** | 7 eager | **`[]` (0 built)** | All 7 (`Map`, `Compare`, `Duplicates`, `Batch People`, `Create Studio`, `Markup`, `Crop`) stay `None` until opened |

### B. Populated Real-World Catalog Startup (`550.66 MB` `db/catalog.db`, Unprofiled)

| Phase / Operation | v0.44.0 (`defer=False`) | v0.45.0 (`defer=False`) | Delta (v0.45.0 vs. v0.44.0) |
| :--- | :---: | :---: | :--- |
| **`import main` + UI modules** | `529.7 ms` | **`490.8 ms`** | **`-38.9 ms`** (`-7.3%`) |
| **`create_app()`** | `32.1 ms` | `32.3 ms` | Flat |
| **`DualDatabaseEngine` init** | `8.0 ms` | **`5.4 ms`** | `-2.6 ms` |
| **`PhotoGalleryMainWindow.__init__()` (unprofiled)** | `2,750.0 ms` | **`1,867.0 ms`** | **`-883.0 ms`** (`-32.1%`) |
| **`window.show()` + `processEvents()`** | `256.8 ms` | **`206.0 ms`** | **`-50.8 ms`** (`-19.8%`) |
| **Unprofiled Startup Total (`import` → `show()`)** | `3,576.6 ms` | **`2,601.4 ms`** | **`-975.2 ms`** (`-27.3%`) |
| **Working-Set RSS (populated catalog)** | `476.7–478.0 MB` | **`412.3 MB`** | **`-64.4 to -65.7 MB`** (`-13.5%`) |

### C. Live Dev Startup Stage Trace (`logs/startup_timings.log`, `defer=True`, `550.66 MB` `catalog.db`)

| Run Timestamp | Theme | `imports_done` | `ribbon_built` Δ | `theme_ribbon_done` Δ | `hydration_nav_done` Δ | `restore_pre_query` Δ | `restore_query_done` Δ | Total (`deferred_hydration_done`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `2026-12-24 06:12:11` (v0.44.0 warm) | `wlpg_aero` | `501.6 ms` | `470.0 ms` | `617.9 ms` | `455.2 ms` | `309.6 ms` | `55.8 ms` | `3,333.3 ms` |
| **`2026-12-24 18:43:26` (v0.45.0)** | **`dark_modern`** | **`384.0 ms`** | **`458.0 ms`** | **`260.5 ms`** | `388.7 ms` | **`102.2 ms`** | **`11.8 ms`** | **`2,713.7 ms`** |
| **`2026-12-24 19:26:29` (v0.45.0 warm)** | **`wlpg_aero`** | **`383.8 ms`** | `619.7 ms` | **`154.7 ms`** | **`156.8 ms`** | **`27.5 ms`** | **`19.2 ms`** | **`2,357.3 ms`** |
| **`2026-12-24 22:47:30` (v0.45.0 warm)** | **`wlpg_aero`** | **`374.7 ms`** | `514.7 ms` | **`157.7 ms`** | **`162.2 ms`** | **`32.2 ms`** | **`5.7 ms`** | **`2,305.7 ms`** |
| `2026-12-25 02:59:32` (v0.45.0) | `wlpg_aero` | **`370.4 ms`** | **`459.3 ms`** | **`158.5 ms`** | `653.6 ms` | **`35.8 ms`** | **`6.1 ms`** | **`2,798.1 ms`** |

> **Key Takeaways:**
> - **Lazy contextual tabs cut `theme_ribbon_done` by ~75%** (`617.9–669.4 ms → 154.7–165.4 ms` on `wlpg_aero`, `260.5 ms` on `dark_modern`).
> - **Populated `defer=False` startup dropped by `975.2 ms` (`-27.3%`)** and RSS dropped by **`~65 MB`** (`477 → 412 MB`).
> - **Background `LibraryMaintenanceCountsWorker` restored warm `hydration_nav_done` to `156.8–162.2 ms`** (down from `446–457 ms` in v0.44.0).
> - **Zero eager dialog or heavy-module leaks** at cold boot (`[]` loaded on both `wlpg_aero` and `dark_modern`).

---

## 13. v0.50.0: `RibbonToolbar` & `TagAndCaptionDock` Cold-Boot Micro-Benchmark (`wlpg_aero`)

*Measured: 2026-12-31 (`defer_stylesheet=True`, matching `MainWindow.__init__()`, Windows `QApplication`)*

### A. Before vs. After Component Startup (`wlpg_aero`)

| Component / Sub-step | Before (ms) | After (ms) | Delta | Widgets (Before → After) | `setStyleSheet()` Calls (Before → After) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`RibbonToolbar.__init__()`** | `769.6` | **`402.7`** | **`-366.9 ms` (`-47.7%`)** | `435 → 409` (`-26`) | `156 → 112` (`-44`) |
| ↳ `_build_edit_tab()` | `33.2` | **`18.5`** | **`-14.7 ms` (`-44.3%`)** | `135 → 109` (`-26`) | `80 → 36` (`-44`) |
| ↳ `_ExposureMenuWidget.__init__()` | `2.5` | **`0.0`** | **Lazy on open** | `14 → 1` | `22 → 0` |
| ↳ `_ColorMenuWidget.__init__()` | `3.2` | **`0.0`** | **Lazy on open** | `14 → 1` | `22 → 0` |
| ↳ `_index_custom_qat_sources()` | `32.0` | **`1.8`** | **`-30.2 ms` (`-94.4%`)** | — | — |
| **`RibbonToolbar.apply_theme_mode("wlpg_aero")`** | `21.2` | **`20.1`** | `-1.1 ms` | — | `116 → 92` (`-24`) |
| **`TagAndCaptionDock.__init__()`** | `96.6` | **`32.1`** | **`-64.5 ms` (`-66.8%`)** | `562 → 146` (`-416`, `-74.0%`) | `243 → 59` (`-184`, `-75.7%`) |
| **`TagAndCaptionDock.apply_theme_mode("wlpg_aero")`** | `82.2` | **`40.0`** | **`-42.2 ms` (`-51.3%`)** | — | `101 → 65` (`-36`, `-35.6%`) |
| **Combined Total (`init` + `apply_theme_mode`)** | **`969.6`** | **`494.9`** | **`-474.7 ms` (`-49.0%`)** | **`997 → 555` (`-44.3%`)** | **`616 → 328` (`-46.8%`)** |

> **Key Notes:**
> - **Lazy `page_fine_tune` and `page_depth_light`:** Skips **416 widgets** and **184 init `setStyleSheet()` calls** on `TagAndCaptionDock` at cold boot, and cuts the dock-root QSS cascade in `apply_theme_mode("wlpg_aero")` by **51.3%** (`82.2 → 40.0 ms`).
> - **Lazy `_ExposureMenuWidget` / `_ColorMenuWidget`:** Defers constructing both 3×3 preview tile grids (26 widgets, 44 `setStyleSheet()` calls) until first `aboutToShow` / `showEvent`.
> - **O(1) QAT lookup map:** Replaces 29,004 `getattr()` calls in `_get_qat_key_for_widget()` with a single `id(widget) → key` dict (`32.0 → 1.8 ms`).
> - **Cold DirectWrite font floor eliminated for `U+25BE` (`▾`):** Replacing literal `▾` glyphs in Ribbon dropdown buttons with painted vector triangles dropped fresh-process `RibbonToolbar.__init__()` from **`737.1 ms` → `162.7 ms` (`-574.4 ms`, `-77.9%`)** with **0** `U+25BE` hits in `QFontMetrics` / `QPainter.drawText()`.

### B. Fresh-Process `U+25BE` Vector Dropdown Check (`wlpg_aero`, `defer_stylesheet=True`)

| Metric | Before (ms) | After (ms) | Delta / Notes |
| :--- | :---: | :---: | :--- |
| **Fresh-process `RibbonToolbar.__init__()`** | `737.1` | **`162.7`** | **`-574.4 ms` (`-77.9%`)**, 0 `U+25BE` calls |
| **Fresh-process `SearchScopeBar.__init__()`** | — | **`10.8`** | 0 fallback glyph hits (`hits: []`) |
| **Fresh-process `MainWindow(defer_initial_load=True).__init__()`** | `1,415.6` | **`1,396.4`** | Fallback scan not shifted to `SearchScopeBar` |
