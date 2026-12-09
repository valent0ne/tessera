# Tessera Phased Refactoring & Implementation Plan

**Date:** 2026-12-09  
**Design Spec:** [2026-12-09-tessera-architecture-design.md](../specs/2026-12-09-tessera-architecture-design.md)  

## Phases

1. **Phase 0 — Repo Bootstrap & Docs (`main` -> `develop`):**
   - Initialize git (`main`, remote `origin`), add `LICENSE`, `.gitignore`, `AGENTS.md`, spec, and plan.
   - Create `develop` integration branch.

2. **Phase 1 — Package, CLI & README Rename (`feat/rename-tessera`):**
   - Migrate `src/manga2kindle` -> `src/tessera` and `tests/` -> `tests/`.
   - Rename package, CLI entry point (`tessera`), temp prefixes, cache appname, and `pyproject.toml` (`0.1.0`).
   - Add 8 target profiles (`kindle-bw`, `kindle-scribe`, `kindle-color`, `ipad`, `iphone`, `android-tablet`, `android-phone`, `apple-books`, `custom`) + legacy aliases (`KPW6`, `KPW5`, `KS`, `OASIS`, `KCS`).
   - Write `README.md` including "Why *Tessera*?".
   - Verify with `uv sync --extra dev` and `uv run pytest -q`.

3. **Phase 2 — Color & Western Comic Support (`feat/color-western-comics`):**
   - Split `preprocessor.py` into `EinkKccBackend`, `EinkPillowBackend`, and `ColorPillowBackend`.
   - Upgrade `ContourBackend` for dark/colored gutters & full-bleed pages.
   - Ensure `BackendRegistry` re-sorts via `PanelSorter(direction=LTR)` for `MagiBackend` in LTR mode and `PanelMerger._partition_halves` respects `ReadingDirection`.
   - Add unit tests for color preservation, WebP/JPEG encoding, 5.6 MP cap, dark-gutter contours, and LTR sorting/merging.

4. **Phase 3 — Pluggable Output Exporters (`feat/pluggable-exporters`):**
   - Implement `src/tessera/exporters/` (`base.py`, `kfx.py`, `cbz.py`, `cbz_panels.py`, `epub.py`, `__init__.py`).
   - Refactor `ConversionPipeline`, `progress.py`, and `cli.py` to use `OutputExporter`, protect against in-place source archive overwrite, skip unused detection/Calibre checks, and update `tessera doctor`.
   - Add unit + E2E tests for all 4 exporters.

5. **Phase 4 — Metadata & Naming (`feat/metadata-naming`):**
   - Implement `src/tessera/metadata.py` (`BookMetadata`, `parse_filename_metadata`, `read_comic_info_xml`, `write_comic_info_xml`, `resolve_book_metadata`).
   - Update `beautify.py` and `extractor.py` to preserve `ComicInfo.xml` and handle Western comic naming (`#001`, `TPB`, `Vol.`, `(YYYY)`).
   - Wire `BookMetadata` into all 4 exporters and add `--series` CLI option.
   - Add unit + E2E tests for metadata parsing, `ComicInfo.xml` round-trip, and all `--profile` presets.

6. **Phase 5 — Final Verification & Release Prep:**
   - Run full `uv run pytest -v`, CLI smoke checks, and public-repo `git ls-files` audit.
   - Merge `develop` -> `main` and tag `v0.1.0`.
