# Tessera Architecture & Expansion Design

**Date:** 2026-12-09  
**Status:** Approved  
**Target Version:** 0.1.0  

## 1. Overview

`tessera` is the successor to `manga2kindle`: a cross-platform, headless CLI that converts comic and manga archives (`.cbz`, `.cbr`, or image directories) into panel-aware, reading-direction-aware outputs for **Kindle E-Ink**, **Kindle Colorsoft / Kindle App**, **iPad / iPhone**, **Android tablets & phones**, and **Apple Books**.

A *tessera* is a single tile in a mosaic—a metaphor for decomposing each comic page into individual, framed, ordered panels for guided reading on any screen.

---

## 2. Workstream 1: Package Rename & Target Profiles

- Package & entry point: `src/tessera/` and `tessera = "tessera.cli:app"`.
- Clean 1-flag ergonomics via `--profile` (`-p`) backed by orthogonal configuration axes on `ConversionConfig`:
  - `OutputFormat`: `kfx`, `cbz`, `cbz-panels`, `epub`
  - `ColorMode`: `grayscale`, `color`
  - `ImageFormat`: `jpeg`, `webp`, `png`
  - `ReadingDirection`: `rtl`, `ltr`
  - `DeviceSizeTier`: `compact`, `standard`, `large` (explicit per preset so modern high-DPI phones do not get misclassified as `STANDARD` by short-edge pixel heuristics)

### Target Profile Matrix

| `--profile` | Aliases | Format | Color | Image | Resolution | `size_tier` | Default Dir | Notes |
|---|---|---|---|---|---|---|---|---|
| `kindle-bw` *(default)* | `KPW6`, `KPW5`, `OASIS` | `kfx` | `grayscale` | `jpeg` (KCC) / `png` (Pillow) | `1264x1680` | `STANDARD` | `rtl` | E-ink, stretch cover `1600x2560` |
| `kindle-scribe` | `KS` | `kfx` | `grayscale` | `jpeg` / `png` | `1860x2480` | `LARGE` | `rtl` | Large e-ink, stretch cover |
| `kindle-color` | `KCS`, `colorsoft` | `kfx` | `color` | `jpeg` (q=85) | `1264x1680` | `STANDARD` | `ltr` | Full-color sRGB KFX Guided View, stretch cover |
| `ipad` | — | `cbz` | `color` | `jpeg` (q=88) | `2048x2732` | `LARGE` | `ltr` | Universal iOS comic reader compat |
| `iphone` | — | `cbz-panels` | `color` | `jpeg` (q=85) | `1179x2556` | `COMPACT` | `ltr` | Ordered panel crops + optional full page |
| `android-tablet` | — | `cbz` | `color` | `webp` (q=85) | `1600x2560` | `LARGE` | `ltr` | Mihon / Komga / CDisplayEx WebP |
| `android-phone` | — | `cbz-panels` | `color` | `webp` (q=85) | `1080x2400` | `COMPACT` | `ltr` | Ordered panel crops in WebP |
| `apple-books` | — | `epub` | `color` | `jpeg` (q=88) | `1920x2560` | `LARGE` | `ltr` | Fixed-Layout EPUB 3, `max_megapixels=5.6` |
| `custom` | `WxH` | `kfx` | `color` | `jpeg` (q=85) | user dims | heuristic | `ltr` | Requires `--custom-size` |

Explicit override flags (`--format`, `-d/--direction`, `--color`/`--grayscale`, `--image-format`, `--quality`, `--include-full-page/--no-include-full-page`) override preset defaults cleanly.

---

## 3. Workstream 2: Color & Western Comic Pipeline

1. **Decoupled Preprocessor Backends (`preprocessor.py`):**
   - `EinkKccBackend` (existing KCC pipeline, used when `color_mode == GRAYSCALE` and not `--no-kcc`).
   - `EinkPillowBackend` (existing 16-level grayscale + gamma `1.6` Pillow fallback, used when `color_mode == GRAYSCALE` and `--no-kcc`).
   - `ColorPillowBackend` (new, used when `color_mode == COLOR`):
     - EXIF orientation transpose, ICC profile -> sRGB normalization (`PIL.ImageCms`), alpha compositing onto white.
     - Direction-aware spread handling (`SPLIT` RTL `[right, left]` vs LTR `[left, right]`, `ROTATE`, `KEEP`).
     - Aspect-preserving resize to target bounds (never upscaling past source). For `OutputFormat.CBZ_PANELS`, enforces a working width floor `max(target_w, 2048)` (bounded by source resolution) so panel detection and cropping operate at crisp resolution before individual crops are scaled to the target phone/tablet bounds.
     - Post-spread `max_megapixels` enforcement using `math.floor` scaling.
     - Saves JPEG (`quality`, `optimize=True`), WebP (`quality`, `method=4`), or PNG (`optimize=True`).
   - Cover handling: non-proportional edge-to-edge stretching to `cover_size` only when `effective_stretch_cover` is `True` (default `True` for `kfx`, `False` for `cbz`/`cbz-panels`/`epub`); saves using the configured `image_format`.

2. **Gutter-Agnostic Contour Detection (`cv/backends/contour.py`):**
   - Samples 4-edge perimeter strips (`4px`) to estimate median border color and variance.
   - Low-variance border (white, black, or colored gutters): computes Euclidean RGB/BGR color distance from the border median and applies Otsu thresholding to isolate panels regardless of gutter brightness.
   - High-variance border (full-bleed pages): combines luminance Otsu + edge-guided contours as fallback.

3. **First-Class `ReadingDirection`:**
   - `BackendRegistry` forces `PanelSorter(direction=LTR)` whenever `direction == ReadingDirection.LTR`, even if a neural backend (`MagiBackend`) reports `ordered=True` (since Magi's native order is RTL-trained).
   - `PanelMerger._partition_halves` accepts `direction` and orders spread halves as `(right, left)` for RTL and `(left, right)` for LTR.

---

## 4. Workstream 3: Pluggable Output Exporters (`src/tessera/exporters/`)

`OutputExporter` protocol:
- `format: OutputFormat`
- `file_extension: str`
- `requires_panel_detection: bool`
- `check_dependencies(config: ConversionConfig, discovery: PlatformDiscovery) -> None`
- `export(pages: list[PageAsset], metadata: BookMetadata, config: ConversionConfig, output_path: Path, work_dir: Path, *, progress: ProgressReporter | None = None, book_id: str = "", book_name: str = "") -> Path`

Implementations:
1. `KfxExporter` (`exporters/kfx.py`): wraps `KpfBuilder` + `KfxCompiler`, enforces Calibre availability and JPEG/PNG page formats (rejecting WebP in `KpfBuilder`).
2. `CbzExporter` (`exporters/cbz.py`): `requires_panel_detection = False`; packages preprocessed pages + `ComicInfo.xml`.
3. `CbzPanelsExporter` (`exporters/cbz_panels.py`): `requires_panel_detection = True`; exports cover full-page, optional full-page before panels (`include_full_page=True` by default), ordered panel crops resized to fit `(profile.width, profile.height)`, splash-page fallback when `panels == []`, and `ComicInfo.xml`.
4. `EpubExporter` (`exporters/epub.py`): `requires_panel_detection = False`; pure-stdlib Fixed-Layout EPUB 3 (`mimetype` stored uncompressed first, `META-INF/container.xml`, `OEBPS/content.opf` with `rendition:layout=pre-paginated` & `page-progression-direction`, `OEBPS/nav.xhtml`, per-page XHTML with `<meta name="viewport">`, and `<= 5.6 MP` Apple Books enforcement).

Pipeline safety:
- Guard against overwriting the input archive (`input_path.resolve() == output_path.resolve()` error when `-o` is explicit; profile-suffixed default filename or `tessera_<profile>/` batch dir when `-o` is omitted and extensions collide).
- Skip panel detection and neural backend loading when `not exporter.requires_panel_detection`.
- Thread-safe atomic temp filenames (`pid` + `uuid4`).

---

## 5. Workstream 4: Metadata & Naming (`src/tessera/metadata.py`, `src/tessera/beautify.py`)

- `BookMetadata(BaseModel)`: `title`, `series`, `number`, `volume`, `year`, `author`, `publisher`, `language`, `direction`, `page_count`, `is_manga`.
- Precedence: CLI flags (`--title`, `--author`, `--series`) > existing `ComicInfo.xml` captured during extraction > `parse_filename_metadata`.
- `beautify.py`: preserves Western comic conventions (`#001`, `TPB`, `Vol.`, `(YYYY)`) alongside manga volumes/chapters while stripping release/scanlation tags.
- `BookMetadata` drives `ComicInfo.xml` (`cbz`/`cbz-panels`), OPF Dublin Core (`epub`), and `kindle_title_metadata` (`kfx`).
