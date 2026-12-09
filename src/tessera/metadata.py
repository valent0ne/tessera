"""Structured comic/manga metadata models and ComicInfo.xml serialization."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from pydantic import BaseModel, Field

from tessera.models import ReadingDirection

_MANGA_NO = "No"
_MANGA_YES = "Yes"
_MANGA_RTL = "YesAndRightToLeft"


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


def write_comic_info_xml(
    metadata: BookMetadata,
    *,
    page_count: int | None = None,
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

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
