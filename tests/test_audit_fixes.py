"""Regression tests for independent audit findings (spreads, crops, EXIF, EPUB, batch)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tessera.compiler.kfx import KfxCompiler
from tessera.cv.backends.contour import ContourBackend
from tessera.exporters import CbzPanelsExporter, EpubExporter, KfxExporter
from tessera.extractor import ArchiveExtractor
from tessera.metadata import BookMetadata, write_comic_info_xml
from tessera.models import (
    ConversionConfig,
    DetectorConfig,
    DetectorKind,
    DeviceProfile,
    ImageFormat,
    OutputFormat,
    PageAsset,
    PanelBox,
    ReadingDirection,
    SpreadMode,
    is_double_page_spread,
)
from tessera.pipeline import ConversionPipeline
from tessera.platform import PlatformDiscovery
from tessera.preprocessor import ColorPillowBackend, ImagePreprocessor


def test_is_double_page_spread_rejects_banners_and_nearly_square() -> None:
    assert is_double_page_spread(2600, 2000) is True   # 1.30
    assert is_double_page_spread(2000, 1400) is True   # 1.43
    assert is_double_page_spread(1600, 1000) is True   # 1.60
    assert is_double_page_spread(400, 200) is True     # 2.00
    assert is_double_page_spread(720, 177) is False    # 4.07 banner/credit
    assert is_double_page_spread(2400, 2034) is False  # 1.18 near-square splash
    assert is_double_page_spread(1050, 1000) is False  # 1.05 slightly wide
    assert is_double_page_spread(992, 1373) is False   # 0.72 portrait
    assert is_double_page_spread(0, 100) is False


def test_exif_rotated_portrait_jpeg_is_not_treated_as_spread(tmp_path: Path) -> None:
    # Raw stored pixels are landscape 1200x800, EXIF orientation=6 rotates 90 deg to 800x1200 portrait
    img_path = tmp_path / "exif_portrait.jpg"
    im = Image.new("RGB", (1200, 800), (40, 120, 200))
    exif = im.getexif()
    exif[274] = 6
    im.save(img_path, format="JPEG", exif=exif)

    cbz_path = tmp_path / "exif.cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.write(img_path, arcname="001.jpg")

    pages = ArchiveExtractor().extract(cbz_path, tmp_path / "ext")
    assert len(pages) == 1
    assert (pages[0].width, pages[0].height) == (800, 1200)
    assert pages[0].is_spread is False

    cfg = ConversionConfig(
        input_path=cbz_path,
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("ipad"),
        spread_mode=SpreadMode.SPLIT,
    )
    processed = ColorPillowBackend().process(pages, tmp_path / "prep", cfg)
    assert len(processed) == 1
    assert processed[0].width < processed[0].height


def test_cover_spread_stretch_crops_front_half_instead_of_squashing(tmp_path: Path) -> None:
    cover_path = tmp_path / "cover_spread.png"
    spread = Image.new("RGB", (1600, 1000), (0, 0, 0))
    draw = ImageDraw.Draw(spread)
    draw.rectangle([0, 0, 799, 999], fill=(220, 30, 30))     # Left = Red
    draw.rectangle([800, 0, 1599, 999], fill=(30, 30, 220))  # Right = Blue
    spread.save(cover_path, format="PNG")
    pages = [
        PageAsset(
            index=0,
            source_path=cover_path,
            width=1600,
            height=1000,
            is_cover=True,
            is_spread=True,
        )
    ]
    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.kfx",
        profile=DeviceProfile.from_name("kindle-color"),
        direction=ReadingDirection.RTL,
        spread_mode=SpreadMode.SPLIT,
    )
    processed = ImagePreprocessor().process(pages, tmp_path / "work", cfg)
    assert len(processed) == 2
    assert (processed[0].width, processed[0].height) == (1600, 2560)
    with Image.open(processed[0].processed_path) as cov:
        # RTL front cover half is the right (blue) half, not a squashed red+blue composite
        assert cov.getpixel((100, 100))[2] > 180
        assert cov.getpixel((1500, 100))[2] > 180


def test_macosx_comicinfo_does_not_hijack_real_comicinfo(tmp_path: Path) -> None:
    real_xml = write_comic_info_xml(BookMetadata(title="Real Title", series="Real Series"))
    img_path = tmp_path / "001.png"
    Image.new("RGB", (400, 600), (255, 255, 255)).save(img_path)

    cbz_path = tmp_path / "mac.cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("__MACOSX/._001.png", b"\x00\x05\x16\x07junk")
        zf.writestr("__MACOSX/ComicInfo.xml", b"\x00\x05\x16\x07binary-resource-fork")
        zf.write(img_path, arcname="001.png")
        zf.writestr("ComicInfo.xml", real_xml)

    pages, captured = ArchiveExtractor().extract_with_metadata(cbz_path, tmp_path / "work")
    assert len(pages) == 1
    assert captured == real_xml


def test_contour_backend_ignores_tiny_text_strips(tmp_path: Path) -> None:
    page_path = tmp_path / "credits.png"
    img = Image.new("RGB", (720, 400), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Draw several small ~120x24 text-line blocks (would pass 3% relative area on small pages)
    for y in (40, 100, 160, 220):
        draw.rectangle([40, y, 200, y + 24], fill=(0, 0, 0))
    img.save(page_path, format="PNG")

    result = ContourBackend().detect(page_path)
    assert result.panels == []


def test_cbz_panels_deduplicates_single_splash_and_drops_tiny_crops(tmp_path: Path) -> None:
    p0 = tmp_path / "000.png"
    p1 = tmp_path / "001.png"
    Image.new("RGB", (1000, 1400), (20, 40, 60)).save(p0)
    Image.new("RGB", (1000, 1400), (200, 120, 40)).save(p1)

    pages = [
        PageAsset(index=0, source_path=p0, processed_path=p0, width=1000, height=1400, is_cover=True),
        PageAsset(
            index=1,
            source_path=p1,
            processed_path=p1,
            width=1000,
            height=1400,
            panels=[
                PanelBox(x=10, y=10, w=980, h=1380, ordinal=1),  # single 96.6% splash
                PanelBox(x=50, y=50, w=120, h=20, ordinal=2),     # tiny <64px height crop
            ],
        ),
    ]
    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("iphone"),
        include_full_page=True,
    )
    out = CbzPanelsExporter().export(
        pages,
        BookMetadata(title="Splash Test"),
        cfg,
        tmp_path / "out.cbz",
        tmp_path / "work",
    )
    with zipfile.ZipFile(out, "r") as zf:
        imgs = [n for n in zf.namelist() if n != "ComicInfo.xml"]
        # Cover + 1 deduplicated splash page = 2 images (no duplicate splash or tiny crop)
        assert len(imgs) == 2


def test_kfx_exporter_handles_windows_unsafe_title_chars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_calibre = tmp_path / "calibre-debug"
    fake_calibre.write_text("#!/bin/sh\n")
    monkeypatch.setattr(PlatformDiscovery, "find_calibre", lambda self, override=None: fake_calibre)
    monkeypatch.setattr(
        KfxCompiler,
        "compile_and_verify",
        lambda self, kpf_path, output_kfx: (output_kfx.write_bytes(b"KFX"), output_kfx)[1],
    )

    img_path = tmp_path / "000.jpg"
    Image.new("RGB", (800, 1200), (100, 150, 200)).save(img_path, format="JPEG")
    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.kfx",
        profile=DeviceProfile.from_name("kindle-color"),
    )
    out = KfxExporter().export(
        [PageAsset(index=0, source_path=img_path, processed_path=img_path, width=800, height=1200, is_cover=True)],
        BookMetadata(title="Spider-Man: Homecoming / Vol. 1?"),
        cfg,
        tmp_path / "out.kfx",
        tmp_path / "work",
        book_name="Spider-Man: Homecoming / Vol. 1?",
    )
    assert out.is_file()


def test_epub_exporter_coerces_webp_sets_cover_spread_center_and_rich_metadata(
    tmp_path: Path,
) -> None:
    webp_path = tmp_path / "000.webp"
    Image.new("RGB", (800, 1200), (10, 150, 220)).save(webp_path, format="WEBP")
    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.epub",
        profile=DeviceProfile.from_name("android-tablet"),
        output_format=OutputFormat.EPUB,
    )
    # _apply_profile_defaults must coerce WEBP -> JPEG for EPUB
    assert cfg.image_format == ImageFormat.JPEG

    meta = BookMetadata(
        title="Saga #001",
        series="Saga",
        number="001",
        year=2012,
        author="Brian K. Vaughan",
        publisher="Image Comics",
    )
    out = EpubExporter().export(
        [PageAsset(index=0, source_path=webp_path, processed_path=webp_path, width=800, height=1200, is_cover=True)],
        meta,
        cfg,
        tmp_path / "out.epub",
        tmp_path / "work",
    )
    with zipfile.ZipFile(out, "r") as zf:
        assert "OEBPS/images/page_0000.jpg" in zf.namelist()
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        assert 'media-type="image/webp"' not in opf
        assert 'properties="rendition:page-spread-center"' in opf
        assert "<dc:publisher>Image Comics</dc:publisher>" in opf
        assert "<dc:date>2012</dc:date>" in opf
        assert 'property="group-position">001</meta>' in opf


def test_run_batch_respects_comicinfo_title(tmp_path: Path) -> None:
    batch_dir = tmp_path / "batch"
    batch_dir.mkdir()
    img_path = tmp_path / "000.png"
    Image.new("RGB", (600, 900), (80, 120, 200)).save(img_path)

    xml_bytes = write_comic_info_xml(BookMetadata(title="Custom XML Title", series="Hero"))
    cbz_path = batch_dir / "ugly_filename_01.cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.write(img_path, arcname="000.png")
        zf.writestr("ComicInfo.xml", xml_bytes)

    out_dir = tmp_path / "out"
    cfg = ConversionConfig(
        input_path=batch_dir,
        output_path=out_dir,
        profile=DeviceProfile.from_name("ipad"),
        detector=DetectorConfig(kind=DetectorKind.CONTOUR),
    )
    outputs = ConversionPipeline().run_batch(cfg)
    assert len(outputs) == 1
    with zipfile.ZipFile(outputs[0], "r") as zf:
        root = ET.fromstring(zf.read("ComicInfo.xml"))
        assert root.findtext("Title") == "Custom XML Title"
        assert root.find("Pages/Page[@Image='0']").attrib["Type"] == "FrontCover"
