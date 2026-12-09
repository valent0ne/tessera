"""Tests for OutputExporter implementations, ExporterRegistry, and overwrite protection."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageDraw
from typer.testing import CliRunner

from tessera.cli import app
from tessera.exporters import (
    CbzExporter,
    CbzPanelsExporter,
    EpubExporter,
    ExporterRegistry,
    KfxExporter,
)
from tessera.metadata import BookMetadata
from tessera.models import (
    ColorMode,
    ConversionConfig,
    DeviceProfile,
    ImageFormat,
    OutputFormat,
    PageAsset,
    PanelBox,
    ReadingDirection,
)
from tessera.packaging.kpf import KpfBuilder
from tessera.pipeline import ConversionPipeline

runner = CliRunner()


def _make_color_panel_page(
    path: Path,
    width: int = 2200,
    height: int = 3300,
) -> Path:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 1000, 1500], fill=(210, 80, 60), outline=(0, 0, 0), width=10)
    draw.rectangle([1200, 100, 2100, 1500], fill=(60, 140, 210), outline=(0, 0, 0), width=10)
    draw.rectangle([100, 1700, 2100, 3150], fill=(70, 180, 90), outline=(0, 0, 0), width=10)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")
    return path


def _make_input_cbz(cbz_path: Path, *, num_pages: int = 2, width: int = 1200, height: int = 1800) -> Path:
    cbz_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = cbz_path.parent / f"__src_{cbz_path.stem}"
    tmp_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(cbz_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx in range(num_pages):
            p = _make_color_panel_page(tmp_dir / f"p_{idx:03d}.png", width=width, height=height)
            zf.write(p, arcname=p.name)
    return cbz_path


def test_exporter_registry_and_panel_detection_flags() -> None:
    registry = ExporterRegistry()
    assert isinstance(registry.get(OutputFormat.KFX), KfxExporter)
    assert isinstance(registry.get(OutputFormat.CBZ), CbzExporter)
    assert isinstance(registry.get(OutputFormat.CBZ_PANELS), CbzPanelsExporter)
    assert isinstance(registry.get(OutputFormat.EPUB), EpubExporter)

    assert registry.get(OutputFormat.KFX).requires_panel_detection is True
    assert registry.get(OutputFormat.CBZ_PANELS).requires_panel_detection is True
    assert registry.get(OutputFormat.CBZ).requires_panel_detection is False
    assert registry.get(OutputFormat.EPUB).requires_panel_detection is False


def test_cbz_exporter_skips_detection_and_calibre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cbz_in = _make_input_cbz(tmp_path / "Saga Vol. 01.cbz", num_pages=2)
    cbz_out = tmp_path / "out" / "Saga Vol. 01.cbz"

    # Neither Calibre nor panel detector should be touched for CBZ export
    monkeypatch.setattr(
        "tessera.platform.PlatformDiscovery.find_calibre",
        lambda self, override=None: None,
    )
    detect_spy = MagicMock(side_effect=AssertionError("Panel detection should be skipped"))
    monkeypatch.setattr(ConversionPipeline, "_detect_and_sort_pages", detect_spy)

    result = runner.invoke(
        app,
        ["convert", "-i", str(cbz_in), "-o", str(cbz_out), "--profile", "ipad"],
    )
    assert result.exit_code == 0, result.output
    assert cbz_out.is_file()
    detect_spy.assert_not_called()

    with zipfile.ZipFile(cbz_out, "r") as zf:
        names = zf.namelist()
        assert "ComicInfo.xml" in names
        img_names = [n for n in names if n != "ComicInfo.xml"]
        assert len(img_names) == 2
        assert all(n.endswith(".jpg") for n in img_names)
        xml_root = ET.fromstring(zf.read("ComicInfo.xml"))
        assert xml_root.findtext("Title") == "Saga Vol. 01"
        assert xml_root.findtext("PageCount") == "2"
        assert xml_root.findtext("Manga") == "No"


def test_cbz_panels_exporter_include_and_exclude_full_page_and_splash_fallback(
    tmp_path: Path,
) -> None:
    p0_path = _make_color_panel_page(tmp_path / "src" / "000.png", 2200, 3300)
    p1_path = _make_color_panel_page(tmp_path / "src" / "001.png", 2200, 3300)
    p2_path = _make_color_panel_page(tmp_path / "src" / "002.png", 2200, 3300)

    pages = [
        PageAsset(index=0, source_path=p0_path, processed_path=p0_path, width=2200, height=3300, is_cover=True),
        PageAsset(
            index=1,
            source_path=p1_path,
            processed_path=p1_path,
            width=2200,
            height=3300,
            panels=[
                PanelBox(x=100, y=100, w=900, h=1400, ordinal=1),
                PanelBox(x=1200, y=100, w=900, h=1400, ordinal=2),
            ],
        ),
        # Splash page with 0 detected panels
        PageAsset(index=2, source_path=p2_path, processed_path=p2_path, width=2200, height=3300, panels=[]),
    ]
    meta = BookMetadata(title="Batman #001", direction=ReadingDirection.LTR)

    cfg_with_full = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "with_full.cbz",
        profile=DeviceProfile.from_name("iphone"),
        include_full_page=True,
    )
    out_with_full = CbzPanelsExporter().export(
        pages, meta, cfg_with_full, tmp_path / "with_full.cbz", tmp_path / "w1"
    )
    with zipfile.ZipFile(out_with_full, "r") as zf:
        imgs = sorted(n for n in zf.namelist() if n != "ComicInfo.xml")
        # 1 cover + (1 full + 2 panels) + 1 splash = 5 images
        assert len(imgs) == 5
        xml_root = ET.fromstring(zf.read("ComicInfo.xml"))
        assert xml_root.findtext("PageCount") == "5"
        # Check panel crop preserved high resolution (fitted to iphone 1179x2556, not upscaled)
        with Image.open(zf.open(imgs[2])) as crop1:
            assert crop1.width == 900
            assert crop1.height == 1400

    cfg_no_full = cfg_with_full.model_copy(update={"include_full_page": False})
    out_no_full = CbzPanelsExporter().export(
        pages, meta, cfg_no_full, tmp_path / "no_full.cbz", tmp_path / "w2"
    )
    with zipfile.ZipFile(out_no_full, "r") as zf:
        imgs = sorted(n for n in zf.namelist() if n != "ComicInfo.xml")
        # 1 cover + 2 panels + 1 splash = 4 images
        assert len(imgs) == 4


def test_epub_exporter_valid_fxl_structure_progression_and_megapixel_cap(
    tmp_path: Path,
) -> None:
    # Oversized 3000x3000 (9.0 MP) image must be scaled <= 5.6 MP by EpubExporter
    big_path = _make_color_panel_page(tmp_path / "src" / "000.png", width=3000, height=3000)
    page2_path = _make_color_panel_page(tmp_path / "src" / "001.png", width=1600, height=2400)
    pages = [
        PageAsset(index=0, source_path=big_path, processed_path=big_path, width=3000, height=3000, is_cover=True),
        PageAsset(index=1, source_path=page2_path, processed_path=page2_path, width=1600, height=2400),
    ]
    meta = BookMetadata(title="Graphic Novel", author="Jane Doe", direction=ReadingDirection.RTL)
    cfg = ConversionConfig(
        input_path=tmp_path / "gn.cbz",
        output_path=tmp_path / "gn.epub",
        profile=DeviceProfile.from_name("apple-books"),
        direction=ReadingDirection.RTL,
    )

    out_epub = EpubExporter().export(
        pages, meta, cfg, tmp_path / "gn.epub", tmp_path / "work_epub"
    )
    assert out_epub.is_file()

    with zipfile.ZipFile(out_epub, "r") as zf:
        infos = zf.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        assert "META-INF/container.xml" in zf.namelist()
        assert "OEBPS/nav.xhtml" in zf.namelist()

        opf_text = zf.read("OEBPS/content.opf").decode("utf-8")
        assert "pre-paginated" in opf_text
        assert 'page-progression-direction="rtl"' in opf_text
        assert "Jane Doe" in opf_text
        ET.fromstring(opf_text)

        # Verify page 0 image inside EPUB respects 5.6 MP cap
        with Image.open(zf.open("OEBPS/images/page_0000.jpg")) as im0:
            assert im0.width * im0.height <= 5_600_000


def test_kpf_builder_supports_color_jpeg_ltr_and_rejects_webp(tmp_path: Path) -> None:
    color_jpg = tmp_path / "color.jpg"
    Image.new("RGB", (1264, 1680), (200, 60, 40)).save(color_jpg, format="JPEG")
    kpf_out = tmp_path / "color.kpf"

    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.kfx",
        profile=DeviceProfile.from_name("kindle-color"),
        color_mode=ColorMode.COLOR,
        image_format=ImageFormat.JPEG,
        direction=ReadingDirection.LTR,
    )
    pages = [
        PageAsset(
            index=0,
            source_path=color_jpg,
            processed_path=color_jpg,
            width=1264,
            height=1680,
            is_cover=True,
            panels=[PanelBox(x=50, y=50, w=500, h=700, ordinal=1)],
        )
    ]
    built = KpfBuilder().build(pages, "Batman #001", cfg, kpf_out, author="Writer")
    assert built.is_file()

    webp_path = tmp_path / "bad.webp"
    Image.new("RGB", (800, 1200), (10, 20, 30)).save(webp_path, format="WEBP")
    with pytest.raises(ValueError, match="Unsupported KPF image format"):
        KpfBuilder().build(
            [PageAsset(index=0, source_path=webp_path, processed_path=webp_path, width=800, height=1200)],
            "Bad WebP",
            cfg,
            tmp_path / "bad.kpf",
        )


def test_cbz_to_cbz_prevents_in_place_source_overwrite(tmp_path: Path) -> None:
    src_cbz = _make_input_cbz(tmp_path / "Batman #001.cbz", num_pages=1, width=600, height=900)
    orig_bytes = src_cbz.read_bytes()

    # Default output_path=None appends profile slug so source archive is never overwritten
    default_out = ConversionPipeline.resolve_single_output(
        src_cbz,
        None,
        output_format=OutputFormat.CBZ,
        profile_slug="ipad",
    )
    assert default_out.name == "Batman #001 [ipad].cbz"
    assert default_out.resolve() != src_cbz.resolve()

    # Explicit -o pointing to the source archive itself raises ValueError
    with pytest.raises(ValueError, match="overwrite"):
        ConversionPipeline.resolve_single_output(
            src_cbz,
            src_cbz,
            output_format=OutputFormat.CBZ,
            profile_slug="ipad",
        )

    # Batch default output_path=None uses tessera_<profile> directory
    batch_dir = tmp_path / "comics"
    batch_dir.mkdir()
    resolved_batch = ConversionPipeline.resolve_batch_output_dir(
        batch_dir,
        None,
        output_format=OutputFormat.CBZ,
        profile_slug="android-tablet",
    )
    assert resolved_batch == batch_dir / "tessera_android-tablet"

    # CLI default CBZ-to-CBZ preserves original input bytes untouched
    res = runner.invoke(app, ["convert", "-i", str(src_cbz), "--profile", "ipad"])
    assert res.exit_code == 0, res.output
    assert src_cbz.read_bytes() == orig_bytes
    assert (tmp_path / "Batman #001 [ipad].cbz").is_file()
