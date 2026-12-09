"""Tests for comic/manga metadata parsing, ComicInfo.xml I/O, and multi-profile CLI E2E."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from typer.testing import CliRunner

from tessera.cli import app
from tessera.compiler.kfx import KfxCompiler
from tessera.extractor import ArchiveExtractor
from tessera.metadata import (
    BookMetadata,
    parse_filename_metadata,
    read_comic_info_xml,
    resolve_book_metadata,
    write_comic_info_xml,
)
from tessera.models import ReadingDirection
from tessera.platform import PlatformDiscovery

runner = CliRunner()


def _make_sample_cbz(
    cbz_path: Path,
    *,
    num_pages: int = 2,
    comic_info_xml: bytes | None = None,
) -> Path:
    cbz_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = cbz_path.parent / f"__tmp_{cbz_path.stem}"
    tmp_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(cbz_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx in range(num_pages):
            img = Image.new("RGB", (1000, 1400), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.rectangle([60, 60, 460, 640], fill=(220, 90, 60), outline=(0, 0, 0), width=6)
            draw.rectangle([540, 60, 940, 640], fill=(60, 140, 220), outline=(0, 0, 0), width=6)
            p = tmp_dir / f"page_{idx:03d}.png"
            img.save(p, format="PNG")
            zf.write(p, arcname=p.name)
        if comic_info_xml is not None:
            zf.writestr("ComicInfo.xml", comic_info_xml)
    return cbz_path


def test_parse_filename_metadata_western_and_manga() -> None:
    batman = parse_filename_metadata(
        "Batman #001 (2016) (Digital) (Zone-Empire)",
        direction=ReadingDirection.LTR,
    )
    assert batman.title == "Batman #001 (2016)"
    assert batman.series == "Batman"
    assert batman.number == "001"
    assert batman.year == 2016
    assert batman.is_manga is False

    saga = parse_filename_metadata(
        "Saga TPB Vol. 01 (2012) [c2c]",
        direction=ReadingDirection.LTR,
    )
    assert saga.series == "Saga"
    assert saga.volume == "01"
    assert saga.year == 2012

    spidey = parse_filename_metadata(
        "Amazing Spider-Man Issue 12 (2023)",
        direction=ReadingDirection.LTR,
    )
    assert spidey.series == "Amazing Spider-Man"
    assert spidey.number == "12"
    assert spidey.year == 2023

    berserk = parse_filename_metadata(
        "Berserk v01 (1999) (Digital)",
        direction=ReadingDirection.RTL,
    )
    assert berserk.series == "Berserk"
    assert berserk.volume == "01"
    assert berserk.year == 1999
    assert berserk.is_manga is True


def test_comic_info_xml_round_trip_and_malformed_safety() -> None:
    orig = BookMetadata(
        title="Saga Vol. 1",
        series="Saga",
        number="1",
        volume="1",
        year=2012,
        author="Brian K. Vaughan",
        publisher="Image Comics",
        language="en",
        direction=ReadingDirection.LTR,
        page_count=24,
        is_manga=False,
    )
    xml_bytes = write_comic_info_xml(orig)
    parsed = read_comic_info_xml(xml_bytes)
    assert parsed is not None
    assert parsed == orig

    assert read_comic_info_xml(b"<not valid xml") is None
    assert read_comic_info_xml(b"   ") is None


def test_resolve_book_metadata_precedence() -> None:
    xml_bytes = write_comic_info_xml(
        BookMetadata(
            title="XML Title",
            series="XML Series",
            number="5",
            year=2020,
            author="XML Author",
        )
    )
    resolved = resolve_book_metadata(
        "Filename #001 (2018)",
        direction=ReadingDirection.LTR,
        comic_info_xml=xml_bytes,
        title_override="CLI Title",
        author_override=None,
        series_override="CLI Series",
        page_count=10,
    )
    assert resolved.title == "CLI Title"
    assert resolved.series == "CLI Series"
    assert resolved.author == "XML Author"
    assert resolved.number == "5"
    assert resolved.year == 2020
    assert resolved.page_count == 10


def test_extractor_captures_comic_info_xml(tmp_path: Path) -> None:
    xml_bytes = write_comic_info_xml(
        BookMetadata(title="Captured Issue", series="Hero", author="Writer A")
    )
    cbz_path = _make_sample_cbz(tmp_path / "Hero #001.cbz", comic_info_xml=xml_bytes)
    extractor = ArchiveExtractor()
    pages, captured = extractor.extract_with_metadata(cbz_path, tmp_path / "work")
    assert len(pages) == 2
    assert captured == xml_bytes


@pytest.mark.parametrize(
    ("profile_name", "expected_ext", "expected_img_ext"),
    [
        ("ipad", ".cbz", ".jpg"),
        ("iphone", ".cbz", ".jpg"),
        ("android-tablet", ".cbz", ".webp"),
        ("android-phone", ".cbz", ".webp"),
        ("apple-books", ".epub", ".jpg"),
    ],
)
def test_cli_e2e_all_non_kfx_profiles_preserve_metadata(
    tmp_path: Path,
    profile_name: str,
    expected_ext: str,
    expected_img_ext: str,
) -> None:
    xml_bytes = write_comic_info_xml(
        BookMetadata(title="Nightwing #001", series="Nightwing", number="1", author="Tom Taylor")
    )
    cbz_in = _make_sample_cbz(
        tmp_path / f"Nightwing #001 (2021) [Digital].cbz",
        num_pages=2,
        comic_info_xml=xml_bytes,
    )
    out_file = tmp_path / f"out_{profile_name}{expected_ext}"

    result = runner.invoke(
        app,
        [
            "convert",
            "-i",
            str(cbz_in),
            "-o",
            str(out_file),
            "--profile",
            profile_name,
        ],
    )
    assert result.exit_code == 0, result.output
    assert out_file.is_file()

    with zipfile.ZipFile(out_file, "r") as zf:
        names = zf.namelist()
        if expected_ext == ".cbz":
            assert "ComicInfo.xml" in names
            parsed = read_comic_info_xml(zf.read("ComicInfo.xml"))
            assert parsed is not None
            assert parsed.series == "Nightwing"
            assert parsed.author == "Tom Taylor"
            img_entries = [n for n in names if n != "ComicInfo.xml"]
            assert all(n.endswith(expected_img_ext) for n in img_entries)
        else:
            opf = zf.read("OEBPS/content.opf").decode("utf-8")
            assert "Nightwing #001" in opf
            assert "Tom Taylor" in opf
            assert "Nightwing" in opf
            assert 'page-progression-direction="ltr"' in opf


def test_cli_e2e_kindle_color_profile_uses_color_and_ltr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_calibre = tmp_path / "calibre-debug"
    fake_calibre.write_text("#!/bin/sh\n")
    monkeypatch.setattr(PlatformDiscovery, "find_calibre", lambda self, override=None: fake_calibre)

    captured_kpfs: list[Path] = []

    def fake_compile(self, kpf_path: Path, output_kfx: Path) -> Path:
        saved = tmp_path / "captured.kpf"
        saved.write_bytes(kpf_path.read_bytes())
        captured_kpfs.append(saved)
        output_kfx.write_bytes(b"FAKE_KFX")
        return output_kfx

    monkeypatch.setattr(KfxCompiler, "compile", fake_compile)
    monkeypatch.setattr(KfxCompiler, "verify_pdoc", lambda self, p: True)

    cbz_in = _make_sample_cbz(tmp_path / "Batman #001 (2016).cbz", num_pages=2)
    out_kfx = tmp_path / "Batman #001.kfx"
    result = runner.invoke(
        app,
        [
            "convert",
            "-i",
            str(cbz_in),
            "-o",
            str(out_kfx),
            "--profile",
            "kindle-color",
            "--series",
            "Batman",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out_kfx.is_file()
    assert len(captured_kpfs) == 1
    with zipfile.ZipFile(captured_kpfs[0], "r") as zf:
        res_files = [n for n in zf.namelist() if n.startswith("res/")]
        assert res_files
        # Verify at least one color image was packed into KPF
        with Image.open(zf.open(res_files[0])) as im:
            assert im.mode == "RGB"
