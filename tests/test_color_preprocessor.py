"""Tests for ColorPillowBackend and color-preserving ImagePreprocessor pipelines."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw

from tessera.models import (
    ColorMode,
    ConversionConfig,
    DeviceProfile,
    ImageFormat,
    OutputFormat,
    PageAsset,
    ReadingDirection,
    SpreadMode,
)
from tessera.preprocessor import ColorPillowBackend, ImagePreprocessor


def _save_rgb(img: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def test_color_pillow_preserves_srgb_channels_and_aspect_ratio(tmp_path: Path) -> None:
    src = Image.new("RGB", (3000, 4500), (240, 200, 120))
    draw = ImageDraw.Draw(src)
    draw.rectangle([200, 200, 1400, 2000], fill=(20, 120, 220))
    draw.rectangle([1600, 200, 2800, 4200], fill=(220, 40, 60))
    p0_path = _save_rgb(src, tmp_path / "src" / "000.png")

    cfg = ConversionConfig(
        input_path=tmp_path / "comic.cbz",
        output_path=tmp_path / "comic.cbz",
        profile=DeviceProfile.from_name("ipad"),
    )
    pages = [PageAsset(index=0, source_path=p0_path, width=3000, height=4500, is_cover=True)]
    out = ColorPillowBackend().process(pages, tmp_path / "work", cfg)

    assert len(out) == 1
    assert out[0].processed_path is not None and out[0].processed_path.suffix == ".jpg"
    with Image.open(out[0].processed_path) as res:
        assert res.mode == "RGB"
        # 3000x4500 (2:3) fit inside 2048x2732 -> height=2732, width=1821
        assert res.size == (1821, 2732)
        arr = np.asarray(res)
        # Verify channels are genuinely distinct (not grayscale R==G==B)
        assert np.max(np.abs(arr[:, :, 0].astype(int) - arr[:, :, 2].astype(int))) > 100


def test_color_pillow_webp_encoding_and_no_upscale(tmp_path: Path) -> None:
    small = Image.new("RGB", (800, 1200), (50, 180, 90))
    p0_path = _save_rgb(small, tmp_path / "src" / "000.png")

    cfg = ConversionConfig(
        input_path=tmp_path / "comic.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("android-tablet"),
        output_format=OutputFormat.CBZ,
    )
    pages = [PageAsset(index=0, source_path=p0_path, width=800, height=1200, is_cover=True)]
    out = ColorPillowBackend().process(pages, tmp_path / "work", cfg)

    assert out[0].processed_path is not None
    assert out[0].processed_path.suffix == ".webp"
    with Image.open(out[0].processed_path) as res:
        assert res.format == "WEBP"
        # Should not upscale 800x1200 up to 1600x2560
        assert res.size == (800, 1200)


def test_color_pillow_cbz_panels_keeps_high_res_working_floor(tmp_path: Path) -> None:
    hi_res = Image.new("RGB", (2400, 3600), (10, 20, 30))
    p0_path = _save_rgb(hi_res, tmp_path / "src" / "000.png")

    # iphone profile width=1179, default format=cbz-panels -> working floor >= 2048
    cfg = ConversionConfig(
        input_path=tmp_path / "comic.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("iphone"),
    )
    pages = [PageAsset(index=0, source_path=p0_path, width=2400, height=3600)]
    out = ColorPillowBackend().process(pages, tmp_path / "work", cfg)

    assert out[0].width >= 2048


def test_color_pillow_enforces_apple_books_megapixel_cap(tmp_path: Path) -> None:
    # Unsplit wide spread 4000x2800 = 11.2 MP -> must scale down <= 5.6 MP
    spread = Image.new("RGB", (4000, 2800), (180, 90, 40))
    p0_path = _save_rgb(spread, tmp_path / "src" / "000.png")

    cfg = ConversionConfig(
        input_path=tmp_path / "gn.cbz",
        output_path=tmp_path / "gn.epub",
        profile=DeviceProfile.from_name("apple-books"),
        spread_mode=SpreadMode.KEEP,
    )
    pages = [
        PageAsset(index=0, source_path=p0_path, width=4000, height=2800, is_spread=True)
    ]
    out = ColorPillowBackend().process(pages, tmp_path / "work", cfg)

    assert out[0].width * out[0].height <= 5_600_000


def test_color_pillow_spread_split_respects_ltr_and_rtl(tmp_path: Path) -> None:
    spread = Image.new("RGB", (1600, 1000), (0, 0, 0))
    draw = ImageDraw.Draw(spread)
    draw.rectangle([0, 0, 799, 999], fill=(220, 20, 20))     # Left = Red
    draw.rectangle([800, 0, 1599, 999], fill=(20, 20, 220))  # Right = Blue
    src_path = _save_rgb(spread, tmp_path / "src" / "spread.png")
    pages = [PageAsset(index=0, source_path=src_path, width=1600, height=1000, is_spread=True)]

    ltr_cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("ipad"),
        direction=ReadingDirection.LTR,
        spread_mode=SpreadMode.SPLIT,
    )
    ltr_out = ColorPillowBackend().process(pages, tmp_path / "work_ltr", ltr_cfg)
    assert len(ltr_out) == 2
    with Image.open(ltr_out[0].processed_path) as first, Image.open(ltr_out[1].processed_path) as second:
        assert first.getpixel((400, 500))[0] > 180   # Red first in LTR
        assert second.getpixel((400, 500))[2] > 180  # Blue second in LTR

    rtl_cfg = ltr_cfg.model_copy(update={"direction": ReadingDirection.RTL})
    rtl_out = ColorPillowBackend().process(pages, tmp_path / "work_rtl", rtl_cfg)
    assert len(rtl_out) == 2
    with Image.open(rtl_out[0].processed_path) as first, Image.open(rtl_out[1].processed_path) as second:
        assert first.getpixel((400, 500))[2] > 180   # Blue first in RTL
        assert second.getpixel((400, 500))[0] > 180  # Red second in RTL


def test_image_preprocessor_skips_cover_stretch_for_cbz_and_stretches_for_kfx(
    tmp_path: Path,
) -> None:
    cover = Image.new("RGB", (1000, 1500), (30, 140, 200))
    cover_path = _save_rgb(cover, tmp_path / "src" / "000.png")
    pages = [PageAsset(index=0, source_path=cover_path, width=1000, height=1500, is_cover=True)]

    ipad_cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("ipad"),
    )
    ipad_out = ImagePreprocessor().process(pages, tmp_path / "work_ipad", ipad_cfg)
    # Aspect ratio 2:3 preserved (not stretched to 1600x2560)
    assert (ipad_out[0].width, ipad_out[0].height) == (1000, 1500)

    kcs_cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.kfx",
        profile=DeviceProfile.from_name("kindle-color"),
        color_mode=ColorMode.COLOR,
        image_format=ImageFormat.JPEG,
    )
    kcs_out = ImagePreprocessor().process(pages, tmp_path / "work_kcs", kcs_cfg)
    assert (kcs_out[0].width, kcs_out[0].height) == (1600, 2560)


def test_icc_profile_conversion_produces_valid_srgb(tmp_path: Path) -> None:
    srgb_prof = ImageCms.createProfile("sRGB")
    icc_bytes = ImageCms.ImageCmsProfile(srgb_prof).tobytes()
    img = Image.new("RGB", (400, 600), (100, 150, 200))
    path = tmp_path / "src" / "icc.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG", icc_profile=icc_bytes)

    cfg = ConversionConfig(
        input_path=tmp_path / "in.cbz",
        output_path=tmp_path / "out.cbz",
        profile=DeviceProfile.from_name("ipad"),
    )
    out = ColorPillowBackend().process(
        [PageAsset(index=0, source_path=path, width=400, height=600)],
        tmp_path / "work_icc",
        cfg,
    )
    assert out[0].processed_path is not None
    with Image.open(out[0].processed_path) as res:
        assert res.mode == "RGB"
        buf = io.BytesIO()
        res.save(buf, format="JPEG")
        assert len(buf.getvalue()) > 0
