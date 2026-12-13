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

