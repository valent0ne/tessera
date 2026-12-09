"""Structured comic/manga metadata models, filename parser, and ComicInfo.xml I/O."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence

from pydantic import BaseModel, Field

from tessera.beautify import beautify_name
from tessera.models import PageAsset, ReadingDirection

_MANGA_NO = "No"
_MANGA_YES = "Yes"
_MANGA_RTL = "YesAndRightToLeft"

_YEAR_RE = re.compile(r"\(((?:19|20)\d{2})\)")
_ISSUE_RE = re.compile(
    r"(?:^|\s)(?:#(\d+(?:\.\d+)?)|\bIssue\s+#?(\d+(?:\.\d+)?))\b",
    re.IGNORECASE,
)
_VOLUME_RE = re.compile(
    r"(?:^|\s)\b(?:v|vol\.?|volume)\s*(\d+)\b",
    re.IGNORECASE,
)
_CHAPTER_RE = re.compile(
    r"(?:^|\s)\b(?:c|ch\.?|chapter)\s*(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_EDITION_RE = re.compile(r"\b(?:TPB|HC|OGN)\b|\((?:TPB|HC|GN)\)", re.IGNORECASE)


class BookMetadata(BaseModel):
    """Unified metadata record carried across CBZ, EPUB 3, and KFX exporters."""

    title: str
    series: str | None = None
    number: str | None = None
    volume: str | None = None
    year: int | None = None
    author: str | None = None
    publisher: str | None = None
    language: str = "en"
    direction: ReadingDirection = ReadingDirection.LTR
    page_count: int = Field(default=0, ge=0)
    is_manga: bool = False


def parse_filename_metadata(
    stem: str,
    *,
    direction: ReadingDirection = ReadingDirection.LTR,
) -> BookMetadata:
    """Parse comic/manga series, issue/chapter/volume, and year from a filename stem."""
    cleaned = beautify_name(stem)
    year: int | None = None
    year_match = _YEAR_RE.search(cleaned)
    if year_match:
        year = int(year_match.group(1))

    number: str | None = None
    volume: str | None = None
    cut_positions: list[int] = []

    if year_match:
        cut_positions.append(year_match.start())

    vol_match = _VOLUME_RE.search(cleaned)
    if vol_match:
        volume = vol_match.group(1)
        cut_positions.append(vol_match.start())

    issue_match = _ISSUE_RE.search(cleaned)
    if issue_match:
        number = issue_match.group(1) or issue_match.group(2)
        cut_positions.append(issue_match.start())
    else:
        chap_match = _CHAPTER_RE.search(cleaned)
        if chap_match:
            number = chap_match.group(1)
            cut_positions.append(chap_match.start())

    ed_match = _EDITION_RE.search(cleaned)
    if ed_match:
        cut_positions.append(ed_match.start())

    if cut_positions:
        raw_series = cleaned[: min(cut_positions)].strip()
        series = re.sub(r"[\s\-_:]+$", "", raw_series).strip() or None
    else:
        series = cleaned or None

    return BookMetadata(
        title=cleaned,
        series=series,
        number=number,
        volume=volume,
        year=year,
        direction=direction,
        is_manga=(direction == ReadingDirection.RTL),
    )


def read_comic_info_xml(xml_bytes: bytes) -> BookMetadata | None:
    """Parse ComicInfo.xml bytes into BookMetadata, returning None if malformed."""
    if not xml_bytes.strip():
        return None
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None

    def _text(tag: str) -> str | None:
        el = root.find(tag)
        if el is None or el.text is None:
            return None
        val = el.text.strip()
        return val or None

    title = _text("Title") or _text("Series") or ""
    year_val: int | None = None
    raw_year = _text("Year")
    if raw_year is not None:
        try:
            year_val = int(raw_year)
        except ValueError:
            year_val = None

    page_count = 0
    raw_pages = _text("PageCount")
    if raw_pages is not None:
        try:
            page_count = max(0, int(raw_pages))
        except ValueError:
            page_count = 0

    manga_raw = (_text("Manga") or "").lower()
    if manga_raw == _MANGA_RTL.lower():
        direction = ReadingDirection.RTL
        is_manga = True
    elif manga_raw == _MANGA_YES.lower():
        direction = ReadingDirection.LTR
        is_manga = True
    else:
        direction = ReadingDirection.LTR
        is_manga = False

    return BookMetadata(
        title=title,
        series=_text("Series"),
        number=_text("Number"),
        volume=_text("Volume"),
        year=year_val,
        author=_text("Writer") or _text("Penciller"),
        publisher=_text("Publisher"),
        language=_text("LanguageISO") or "en",
        direction=direction,
        page_count=page_count,
        is_manga=is_manga,
    )


def resolve_book_metadata(
    stem: str,
    *,
    direction: ReadingDirection,
    comic_info_xml: bytes | None = None,
    title_override: str | None = None,
    author_override: str | None = None,
    series_override: str | None = None,
    page_count: int = 0,
) -> BookMetadata:
    """Resolve metadata using precedence: CLI overrides > ComicInfo.xml > filename parser."""
    parsed = parse_filename_metadata(stem, direction=direction)
    xml_meta = read_comic_info_xml(comic_info_xml) if comic_info_xml else None

    if xml_meta is not None:
        merged = BookMetadata(
            title=(title_override or "").strip() or xml_meta.title or parsed.title,
            series=(series_override or "").strip() or xml_meta.series or parsed.series,
            number=xml_meta.number or parsed.number,
            volume=xml_meta.volume or parsed.volume,
            year=xml_meta.year if xml_meta.year is not None else parsed.year,
            author=(author_override or "").strip() or xml_meta.author,
            publisher=xml_meta.publisher,
            language=xml_meta.language or "en",
            direction=direction,
            page_count=page_count or xml_meta.page_count,
            is_manga=xml_meta.is_manga or (direction == ReadingDirection.RTL),
        )
        return merged

    return parsed.model_copy(
        update={
            "title": (title_override or "").strip() or stem,
            "series": (series_override or "").strip() or parsed.series,
            "author": (author_override or "").strip() or None,
            "page_count": page_count,
        }
    )


def write_comic_info_xml(
    metadata: BookMetadata,
    *,
    page_count: int | None = None,
    pages: Sequence[PageAsset] | None = None,
) -> bytes:
    """Serialize BookMetadata to ComicRack-compatible ComicInfo.xml bytes."""
    root = ET.Element(
        "ComicInfo",
        {
            "xmlns:xsd": "http://www.w3.org/2001/XMLSchema",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
        },
    )

    def _add(tag: str, value: str | int | None) -> None:
        if value is None:
            return
        text = str(value).strip()
        if not text:
            return
        el = ET.SubElement(root, tag)
        el.text = text

    _add("Title", metadata.title)
    _add("Series", metadata.series)
    _add("Number", metadata.number)
    _add("Volume", metadata.volume)
    _add("Year", metadata.year)
    _add("Writer", metadata.author)
    _add("Publisher", metadata.publisher)
    _add("LanguageISO", metadata.language)

    effective_pages = page_count if page_count is not None else metadata.page_count
    if effective_pages > 0:
        _add("PageCount", effective_pages)

    if metadata.direction == ReadingDirection.RTL:
        manga_flag = _MANGA_RTL
    elif metadata.is_manga:
        manga_flag = _MANGA_YES
    else:
        manga_flag = _MANGA_NO
    _add("Manga", manga_flag)

    if pages:
        pages_el = ET.SubElement(root, "Pages")
        for idx, page in enumerate(pages):
            attrs: dict[str, str] = {"Image": str(idx)}
            if page.is_cover or idx == 0:
                attrs["Type"] = "FrontCover"
            if page.is_spread:
                attrs["DoublePage"] = "true"
            if page.width > 0 and page.height > 0:
                attrs["ImageWidth"] = str(page.width)
                attrs["ImageHeight"] = str(page.height)
            ET.SubElement(pages_el, "Page", attrs)

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
