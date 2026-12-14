# tessera

[![Version](https://img.shields.io/github/v/tag/valent0ne/tessera?label=version&sort=semver&style=flat)](https://github.com/valent0ne/tessera/tags) ![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat&logo=python&logoColor=white) [![License](https://img.shields.io/github/license/valent0ne/tessera?style=flat)](LICENSE) ![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey?style=flat) [![Sponsor](https://img.shields.io/badge/Sponsor-valent0ne-EA4AAA?style=flat&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/valent0ne)

Cross-platform headless CLI for converting `.cbz`, `.cbr`, and image folders into panel-aware, reading-direction-aware outputs for **Kindle E-Ink**, **Kindle Colorsoft / Kindle App**, **iPad & iPhone**, **Android tablets & phones**, and **Apple Books**.

## Why *Tessera*?

A *tessera* is a single tile in a mosaic. In comics and manga, every page is a visual mosaic of framed moments—`tessera` decomposes each page into individual, ordered panel tiles so you can read effortlessly on any screen, from a 6-inch phone or e-reader to a tablet.

## Target Profiles

Pass a single `-p / --profile` flag to configure output format, color pipeline, target dimensions, reading direction, and panel-merge thresholds:

| `--profile` | Aliases | Format | Color | Image | Resolution | Default Dir | Target Devices / Apps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `kindle-bw` *(default)* | `KPW6`, `KPW5`, `OASIS` | `kfx` | Grayscale E-Ink | JPEG / PNG | `1264x1680` | `rtl` | Kindle Paperwhite / Oasis (USB PDOC) |
| `kindle-scribe` | `KS` | `kfx` | Grayscale E-Ink | JPEG / PNG | `1860x2480` | `rtl` | Kindle Scribe |
| `kindle-color` | `KCS`, `colorsoft` | `kfx` | Full Color sRGB | JPEG | `1264x1680` | `ltr` | Kindle Colorsoft & Kindle iPad/iOS app |
| `ipad` | — | `cbz` | Full Color sRGB | JPEG | `2048x2732` | `ltr` | iPad readers (Panels, YACReader, Chunky) |
| `iphone` | — | `cbz-panels` | Full Color sRGB | JPEG | `1179x2556` | `ltr` | iPhone panel-by-panel reading |
| `android-tablet` | — | `cbz` | Full Color sRGB | WebP | `1600x2560` | `ltr` | Android tablets (Mihon, Komga, CDisplayEx) |
| `android-phone` | — | `cbz-panels` | Full Color sRGB | WebP | `1080x2400` | `ltr` | Android phones panel-by-panel reading |
| `apple-books` | — | `epub` | Full Color sRGB | JPEG | `1920x2560` | `ltr` | Fixed-Layout EPUB 3 (`<= 5.6 MP` compliant) |
| `custom` | `WIDTHxHEIGHT` | `kfx` | Full Color sRGB | JPEG | Custom | `ltr` | Custom target with `--custom-size` |

> [!TIP]
> Any preset axis can be overridden on the command line (e.g., `--profile ipad -d rtl` for manga on iPad, `--profile ipad --format cbz-panels` for panel crops on iPad, or `--profile android-tablet --image-format jpeg`).

## Features

- **4 Output Formats:**
  - **`kfx`:** Builds fixed-layout `.kpf` packages directly in Python (`KpfBuilder`—SQLite KDF + Amazon Ion 1.0 fragments) and compiles them to `PDOC`-tagged `.kfx` via Calibre's `KFX Output` plugin for native Guided View and USB sideloaded covers.
  - **`cbz`:** Clean, color-preserved (or e-ink) `.cbz` archives with spread handling and `ComicInfo.xml` metadata.
  - **`cbz-panels`:** Universal Guided View `.cbz` exporting each detected panel as an ordered crop (with optional full page before its panels via `--include-full-page/--no-include-full-page`) + `ComicInfo.xml`.
  - **`epub`:** Fixed-Layout EPUB 3 (`rendition:layout=pre-paginated`, LTR/RTL `page-progression-direction`, Apple Books `5.6 MP` image-size compliance).
- **Guided View Panel Detection (3-Layer Architecture):**
  - **Layer 1 (`contour`):** Built-in OpenCV gutter-agnostic contour extraction (supports white, dark/black, and colored gutters), containment pruning, IoU NMS, and recursive XY-cut spatial reading-order sorting (RTL manga, LTR Western comics, and 4-koma strips).
  - **Layer 2 (`onnx`, optional `[onnx]` extra):** ONNX Runtime YOLO panel detector (`manga109-yolo-s` default, `manga109-yolo-n`, `panel-yolo26n-1024`) with SHA-256-verified weight caching.
  - **Layer 3 (`magi`, optional `[magi]` extra):** GPU-accelerated Magi (`magiv3` / `magiv2`) for panel detection and reading order (opt-in via `--allow-remote-code`).
  - **`auto` (default):** Resolves `magi` (when GPU, cached weights, and `--allow-remote-code` are present) -> `onnx` (when `onnxruntime` and cached weights are present) -> `contour` fallback.
- **Color & E-Ink Preprocessing:** Color-preserving sRGB pipeline (EXIF orientation, ICC normalization, aspect-preserving resize, JPEG/WebP/PNG quality control) alongside KCC (`kcc-c2e`) and pure-Pillow E-Ink preprocessing (`--no-kcc`).
- **Visual QA, Benchmarking & Diagnostics:** Includes `preview-panels` (with `--compare`), `convert --preview-only`, `models list`/`fetch`, `benchmark` (PopManga, CoMix, local JSON/COCO), and `doctor`.
- **Single, Folder, and Batch Modes:** Parallel worker threads with live Rich CLI progress reporting and safe atomic output writes.

## Prerequisites

1. **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)**
2. **Calibre** + the **KFX Output** plugin *(required only for `kfx` output)*
3. **UnRAR / `unar` / 7-Zip** *(optional, required only for `.cbr` archives)*

> [!NOTE]
> **Calibre + KFX Output** is only required for `.kfx` output. The `cbz`, `cbz-panels`, and `epub` formats work out of the box with no external system dependencies.

### Installing System Dependencies

#### macOS (Homebrew)

```bash
brew install --cask calibre           # optional: needed for .kfx output
brew install unar                     # optional: needed for .cbr input
```

#### Windows (`winget` / `choco`)

```powershell
winget install calibre.calibre        # optional: needed for .kfx output
winget install 7zip.7zip              # optional: needed for .cbr input
```

#### Installing the Calibre `KFX Output` Plugin (for `.kfx`)

1. Open **Calibre** → **Preferences** → **Plugins** → **Get new plugins**.
2. Search for **KFX Output** (by jhowell), install it, and restart Calibre.
3. Verify dependency status:

```bash
uv run tessera doctor
```

## Setup

```bash
git clone https://github.com/valent0ne/tessera.git
cd tessera
uv sync
```

Optional extras for neural panel detection and benchmarking:

```bash
uv sync --extra onnx        # Layer 2: ONNX Runtime YOLO detector
uv sync --extra magi        # Layer 3: PyTorch/Transformers Magi detector (CUDA 12.8 on Win/Linux; MPS/CPU on macOS)
uv sync --extra benchmark   # PopManga / CoMix dataset evaluation
```

## Recommended Pipelines (B&W Manga vs. Full-Color Western Comics)

- **B&W Manga (`rtl`):**
  - **Kindle E-Ink (`-p kindle-bw` / `-p kindle-scribe`):** Uses KCC E-Ink dithering/contrast (or pure-Pillow `--no-kcc`), RTL spread splitting, and PDOC KFX Guided View. Pair with `--detector magi --allow-remote-code` (GPU, strongest on complex overlapping manga) or `--detector onnx` (`manga109-yolo-s` default, or `--detector-model panel-yolo26n-1024` for dense strip panels).
  - **Tablets (`-p ipad -d rtl` / `-p android-tablet -d rtl`):** Clean RTL CBZ (`JPEG` or `WebP`) with `ComicInfo.xml` `<Manga>YesAndRightToLeft</Manga>`.
- **Full-Color Western Comics (`ltr`):**
  - **Guided View / Panel-by-Panel (`-p kindle-color`, `-p iphone`, `-p android-phone`):** Uses the sRGB color-preserving pipeline, LTR sorting/spreads, and `ComicInfo.xml` / PDOC KFX metadata. Pair with **`--detector onnx`** (`manga109-yolo-s`, active by default when `[onnx]` + cached weights are installed), which performs best empirically across full-bleed, inset, and dark-gutter Western layouts without requiring GPU or `--allow-remote-code`.
  - **Full-Page Tablet & Apple Books (`-p ipad`, `-p android-tablet`, `-p apple-books`):** Automatically skips panel detection for fast, lossless-aspect sRGB conversion (`JPEG`, `WebP`, or `<= 5.6 MP` Fixed-Layout EPUB 3).

## Usage

### Check Dependencies (`doctor`)

```bash
uv run tessera doctor
```

### Preview Detected Panels (`preview-panels`)

```bash
uv run tessera preview-panels -i "Chapter 01.cbz" -p kindle-bw -d rtl -s split
uv run tessera preview-panels -i "Batman #001.cbz" -p ipad --compare contour,onnx
```

### Manage Neural Panel Models (`models`)

```bash
uv run tessera models list
uv run tessera models fetch manga109-yolo-s
uv run tessera models fetch panel-yolo26n-1024
uv run tessera models fetch magiv3
```

### Convert Comics & Manga (`convert`)

**Kindle E-Ink manga (default `kindle-bw`, RTL, PDOC KFX):**

```bash
uv run tessera convert -i "Manga Vol. 01.cbz" -o "Manga Vol. 01.kfx"
```

**Kindle Colorsoft / Kindle iPad app (color Guided View KFX, LTR):**

```bash
uv run tessera convert -i "Batman #001 (2016).cbz" -p kindle-color
```

**iPad / Android Tablet clean CBZ (with `ComicInfo.xml`):**

```bash
uv run tessera convert -i "Saga Vol. 01.cbz" -p ipad
uv run tessera convert -i "Saga Vol. 01.cbz" -p ipad --image-format webp   # compact WebP output
uv run tessera convert -i "Manga Vol. 01.cbz" -p android-tablet -d rtl
```

**iPhone / Android Phone panel-by-panel CBZ:**

```bash
uv run tessera convert -i "Spider-Man #001.cbz" -p iphone
uv run tessera convert -i "Spider-Man #001.cbz" -p android-phone --no-include-full-page
```

**Apple Books Fixed-Layout EPUB 3:**

```bash
uv run tessera convert -i "Graphic Novel.cbz" -p apple-books
```

**Batch directory conversion:**

```bash
uv run tessera convert -i ./Comics -o ./Output -p ipad -w 4 --beautify --skip-existing
```

### Batch & Benchmark (`benchmark`)

Evaluate detection accuracy (`P@50`, `R@50`, `mIoU`, `PairAcc`, `Kendall's tau`), speed, and memory against PopManga, CoMix, or a local JSON/COCO dataset:

```bash
uv run tessera benchmark --dataset popmanga --split unseen --limit 50 --backends contour,onnx,magi --allow-remote-code
uv run tessera benchmark --dataset comix --limit 50 --backends contour,onnx
uv run tessera benchmark --dataset local --pages-dir ./pages --truth ./truth.json --backends contour
```

## Kindle USB Sideloading (`PDOC`)

1. Connect your Kindle via USB.
2. Copy generated `.kfx` files into the Kindle's `documents/` folder.
3. Safely eject the Kindle. `tessera` tags and verifies every `.kfx` output as `PDOC` so covers and Guided View panel zoom work natively via USB sideloading.

## AI Assistance Notice

Parts of `tessera`'s codebase, test suite, and documentation were developed with AI coding assistance and reviewed, tested, and verified by the maintainer.

## Support

`tessera` is free, open source, and built in my spare time. If it saves you time or improves your reading experience, a small donation helps support ongoing development:

[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-Support-EA4AAA?logo=githubsponsors&logoColor=white&style=for-the-badge)](https://github.com/sponsors/valent0ne) [![Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?logo=ko-fi&logoColor=white&style=for-the-badge)](https://ko-fi.com/valent0ne) [![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-FFDD00?logo=buy-me-a-coffee&logoColor=black&style=for-the-badge)](https://www.buymeacoffee.com/valent0ne)

You can also help without donating: star the repo, report bugs, or share `tessera` with fellow readers.

## License

This project is licensed under the [GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)](LICENSE).

### Model & Dataset Licenses

Optional neural weights and benchmark datasets are not bundled with `tessera` and remain subject to their respective upstream terms:

- **`manga109-yolo-s` / `manga109-yolo-n` (`deepghs/manga109_yolo`):** Subject to Manga109-s academic/non-commercial dataset terms and the upstream model repository license.
- **`panel-yolo26n-1024` (`mednasserallah/manga-panel-detector-yolo26n-onnx`):** Apache-2.0 ONNX export of `leoxs22/manga-panel-detector-yolo26n`, trained on Manga109-s.
- **`magiv3` / `magiv2` (`ragavsachdeva/magiv3`, `ragavsachdeva/magiv2`):** Subject to non-commercial / personal / research / not-for-profit use only per the upstream model card.
- **PopManga & CoMix Benchmark Datasets:** Subject to their upstream academic/non-commercial research terms.

## Legal Notice

`tessera` is an independent, open-source conversion utility. It does not distribute, host, or provide access to copyrighted comics or manga. Users are responsible for ensuring they have the necessary rights and permissions to process the files they provide. `tessera` does not implement DRM removal, decryption, or circumvention of technological protection measures, and is not affiliated with, endorsed by, or sponsored by Amazon or Apple.
