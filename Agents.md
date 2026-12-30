\# Essentials Photo Gallery — Agent Rules



\## Token \& File-Reading Budget

\- DON'T read the entirety of `src/ui/main\_window.py`, `src/ui/ribbon\_toolbar.py`, `src/ui/left\_nav\_dock.py`, or `src/db/repository.py`. Use `grep` and targeted line-range reads only.

\- Extract non-trivial new helpers into small dedicated modules rather than growing large UI files.



\## Testing Rules (Strict)

\- NEVER run `pytest` on the whole `tests/` directory or invent a wider batch of "related" tests.

\- Run ONLY the exact test file(s) named in the prompt, always using:

&#x20; `python -m pytest <files> --timeout=20 --maxfail=3 --tb=short -q`

\- Do NOT inspect, debug, or touch unrelated failing or import-broken test files unless explicitly asked.

\- Keep new tests concise: test only the exact behaviour changed in the current task.



\## Architecture \& Product Invariants

\- Preserve all `tests/test\_architecture\_boundaries.py` LOC ceilings and cold-boot lazy-loading guarantees (no eager `skimage`, `onnxruntime`, `media\_viewer`, or `opencv\_engine` imports at startup).

\- Style UI changes via `ThemeTokens` across all 4 themes (`wlpg\_aero`, `modern`, `dark`, `dark\_modern`); never hardcode light-only hex colours.

\- Metadata write-back: lossless in-file XMP embedding for JPEG/PNG/WebP only; zero sidecars for BMP/GIF/HEIC/TIFF/videos; Camera RAW `.xmp` sidecars strictly opt-in (`metadata/write\_raw\_sidecars`); never set `metadata\_dirty = 1` on scans, moves, or catalog-only flags.

## Documentation & Release Notes

- In `RELEASES.md`, write the intro (1–2 short sentences), **What's New**, and **Improvements & Fixes** in plain, scannable user-facing English matching `v0.22.0` / `v0.23.0` (no source file paths, class/method names, Qt widget names, `QSettings` keys, or SQL column/index names above the fold).
- **Keep release notes short, clear, and anchored to where features live:** Target ~150–300 words above `<details>` per release and ~15–30 words per bullet (one short sentence). Always name the area or menu when a change lives inside a sub-feature (e.g., `Create → Year in Review`, `Export`, `Folder Manager`) so casual users do not confuse feature palettes with app themes or wonder what a feature belongs to. Avoid design-spec jargon and long checklist dumps; group closely related parts of one feature into a single crisp bullet.
- **No hyperbole or marketing fluff:** Never use exaggerated words like `"instantaneous"`, `"instant"`, `"blazing"`, `"seamless"`, or `"effortless"` unless backed by a measured latency. Describe changes plainly and accurately (e.g., `"faster stepping between photos"`, `"reuses your open window"`).
- **Flat single-level bullets above the fold:** Keep **What's New** and **Improvements & Fixes** strictly as flat, single-level bullet lists (matching `v0.22.0` / `v0.21.0`) — no nested/indented sub-bullets above `<details>`.
- Put all code-level, schema, module, and implementation details inside `<details><summary>Full Technical Changelog</summary>` so the About dialog's *"Show full technical changelog"* toggle separates user notes from developer notes cleanly.
- Keep `<details>` technical changelogs in `RELEASES.md` concise and state-based (net technical changes since the previous release, grouped by subsystem). Consolidate into existing subsystem bullets instead of appending "Pass 1/2/3" history, superseded intermediate steps, LOC/ratchet counts, boilerplate threading flags, or individual test/fixture names; refresh the release intro paragraph whenever headline features change.
- Update `docs/ARCHITECTURE.md` (Section 1 directory/module map) whenever adding, renaming, or removing modules under `src/`, keeping each entry concise and present-tense.
- Write concise, present-tense docstrings and comments describing what a module currently does using **Essentials Photo Gallery**; never reference `PhotoGallery64`, `SPEC.md`, `docs/reference_ui/`, or `"clone of / modeled on WLPG"`.

## Release & CI/CD

- Releases are built and published **automatically via GitHub Actions** — do NOT run or instruct the user to run `1_build_exe.bat`, `2_test_exe.bat`, `3_build_installer.bat`, or `gh release create` to cut a release.
- **Windows Installer & GitHub Release:** Pushing a tag (`git tag vX.Y.Z && git push origin vX.Y.Z`) automatically triggers **`Build & Release Windows Installer`** (`.github/workflows/release.yml`), which builds `EssentialsPhotoGallery_Setup_x64.exe`, publishes the GitHub Release using the matching section of `RELEASES.md`, and attaches the installer (~11–12 min).
- **Website:** Pushing to `main` automatically triggers **`Deploy Website to GitHub Pages`** (`.github/workflows/pages.yml`), rebuilding and deploying `site/` with the updated `RELEASES.md`.
- Local `.bat` build scripts (`1_build_exe.bat`, `2_test_exe.bat`, `3_build_installer.bat`) are strictly for optional local debugging only.

## Git Checkpoints & Release Hygiene

- **Local Milestone Checkpoints (Not Pixel Tweaks):**
  - Create a local checkpoint commit (`vX.Y.0-wip: <short milestone>`) after completing a major feature pass whose targeted tests pass, so every major step has an instant rollback point in `git log`.
  - For small follow-up visual tweaks or fixes to an already-checkpointed unpushed pass (e.g., adjusting padding, colors, or icon alignment), fold them into the latest unpushed local `wip` commit using `git commit --amend --no-edit` (ONLY when `HEAD` is strictly ahead of `origin/main` and unpushed) instead of creating noisy extra commits.
  - Keep `wip` checkpoints local until release so GitHub Pages CI does not run unnecessarily on every pass.
- **Pre-Version Clean-Tree Gate:** Before starting any new `vX.Y.0 (Pre-release)` version, run `git status --short` and `git tag --points-at HEAD`; if the prior release is uncommitted or untagged, STOP and confirm with the user before making edits.
- **Squash & Complete Release Finalization:**
  - Release prompts must explicitly finalize and ship the release:
    - Fetch/check `git log origin/main..HEAD --oneline` to verify all commits ahead of `origin/main` are unpushed local `wip` checkpoints (and `origin/main` is an ancestor of `HEAD`).
    - Squash all unpushed local `wip` commits plus final release edits into a single clean release commit: `git reset --soft origin/main`, `git add -A`, verify `git status --short` has no stray files, then `git commit -m "Release vX.Y.Z"`.
    - Create an annotated tag (`git tag -a vX.Y.Z -m "Release vX.Y.Z"`), push branch and tag (`git push origin main vX.Y.Z`), and verify both `git ls-remote --tags origin vX.Y.Z` and an empty `git status --short`.
  - Never run `git reset --soft` past `origin/main` or force-push `main`.

