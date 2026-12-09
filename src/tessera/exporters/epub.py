"""Fixed-Layout EPUB 3 exporter (Apple Books 5.6 MP and Core Media Type compliant)."""

from __future__ import annotations

import datetime
import html
import io
import math
import uuid
import zipfile
from pathlib import Path

from PIL import Image

from tessera.exporters.base import atomic_write_from_file
from tessera.metadata import BookMetadata
from tessera.models import (
    APPLE_BOOKS_MAX_MEGAPIXELS,
    ConversionConfig,
    ImageFormat,
    OutputFormat,
    PageAsset,
    ReadingDirection,
)
from tessera.platform import PlatformDiscovery
from tessera.progress import (
    ConversionStage,
    NullProgressReporter,
    ProgressEvent,
    ProgressReporter,
)

_MEDIA_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

_CONTAINER_XML = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_STYLE_CSS = """html, body {
  margin: 0;
  padding: 0;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background-color: #000000;
}
img.page {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
"""


def _prepare_epub_image(
    img_path: Path,
    max_megapixels: float,
    image_format: ImageFormat,
    quality: int,
) -> tuple[bytes, int, int, str]:
    """Read image bytes, converting non-EPUB formats (e.g. WebP) and enforcing max_megapixels."""
    max_pixels = int(max_megapixels * 1_000_000)
    with Image.open(img_path) as im:
        w, h = im.size
        suffix = img_path.suffix.lower() or ".jpg"
        needs_reencode = suffix not in _MEDIA_TYPES
        exceeds_cap = max_pixels > 0 and (w * h > max_pixels)

        if not needs_reencode and not exceeds_cap:
            return img_path.read_bytes(), w, h, suffix

        if exceeds_cap:
            mp_scale = math.sqrt(max_pixels / float(w * h))
            new_w = max(1, math.floor(w * mp_scale))
            new_h = max(1, math.floor(h * mp_scale))
            target_img = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
        else:
            new_w, new_h = w, h
            target_img = im.copy()

        buf = io.BytesIO()
        if image_format == ImageFormat.PNG:
            target_img.save(buf, format="PNG", optimize=True)
            out_ext = ".png"
        else:
            to_save = target_img.convert("RGB") if target_img.mode not in ("RGB", "L") else target_img
            to_save.save(buf, format="JPEG", quality=quality, optimize=True)
            out_ext = ".jpg"
        target_img.close()
        return buf.getvalue(), new_w, new_h, out_ext


class EpubExporter:
    """Packages preprocessed pages into a Fixed-Layout EPUB 3 file."""

    format: OutputFormat = OutputFormat.EPUB
    file_extension: str = ".epub"
    requires_panel_detection: bool = False

    def check_dependencies(
        self,
        config: ConversionConfig,
        discovery: PlatformDiscovery,
    ) -> None:
        """EPUB export uses pure Python stdlib + Pillow."""
        return None

    def export(
        self,
        pages: list[PageAsset],
        metadata: BookMetadata,
        config: ConversionConfig,
        output_path: Path,
        work_dir: Path,
        *,
        progress: ProgressReporter | None = None,
        book_id: str = "",
        book_name: str = "",
    ) -> Path:
        """Build a valid Fixed-Layout EPUB 3 archive at output_path."""
        if not pages:
            raise ValueError("Cannot build EPUB without at least one page")

        reporter = progress or NullProgressReporter()
        display_name = book_name or metadata.title or "Untitled"
        item_id = book_id or str(config.input_path)
        reporter.on_book_stage(
            ProgressEvent(
                item_id,
                display_name,
                ConversionStage.PACKAGING,
                total=len(pages),
            )
        )

        max_mp = config.max_megapixels or APPLE_BOOKS_MAX_MEGAPIXELS
        pad = max(4, len(str(len(pages))))
        page_entries: list[tuple[int, str, str, bytes, int, int, str]] = []

        for idx, page in enumerate(pages):
            img_path = page.processed_path or page.source_path
            payload, w, h, ext = _prepare_epub_image(
                img_path,
                max_mp,
                config.image_format,
                config.image_quality,
            )
            img_href = f"images/page_{idx:0{pad}d}{ext}"
            xhtml_href = f"xhtml/page_{idx:0{pad}d}.xhtml"
            media_type = _MEDIA_TYPES.get(ext, "image/jpeg")
            page_entries.append((idx, img_href, xhtml_href, payload, w, h, media_type))

        prog_dir = "rtl" if config.direction == ReadingDirection.RTL else "ltr"
        book_uuid = f"urn:uuid:{uuid.uuid4()}"
        modified_ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        safe_title = metadata.title.strip() or "Untitled"
        escaped_title = html.escape(safe_title)
        escaped_lang = html.escape(metadata.language or "en")

        extra_meta: list[str] = []
        if metadata.author:
            extra_meta.append(f"    <dc:creator>{html.escape(metadata.author)}</dc:creator>")
        if metadata.publisher:
            extra_meta.append(f"    <dc:publisher>{html.escape(metadata.publisher)}</dc:publisher>")
        if metadata.year is not None:
            extra_meta.append(f"    <dc:date>{metadata.year}</dc:date>")
        if metadata.series:
            extra_meta.append(
                f'    <meta property="belongs-to-collection" id="series">{html.escape(metadata.series)}</meta>'
            )
            extra_meta.append(
                '    <meta refines="#series" property="collection-type">series</meta>'
            )
            if metadata.number:
                extra_meta.append(
                    f'    <meta refines="#series" property="group-position">{html.escape(metadata.number)}</meta>'
                )

        extra_meta_block = ("\n".join(extra_meta) + "\n") if extra_meta else ""

        manifest_items: list[str] = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '    <item id="css" href="css/style.css" media-type="text/css"/>',
        ]
        spine_items: list[str] = []
        nav_items: list[str] = []

        for idx, img_href, xhtml_href, _payload, _w, _h, media_type in page_entries:
            img_id = f"img_{idx:0{pad}d}"
            page_id = f"page_{idx:0{pad}d}"
            cover_prop = ' properties="cover-image"' if idx == 0 else ""
            manifest_items.append(
                f'    <item id="{img_id}" href="{img_href}" media-type="{media_type}"{cover_prop}/>'
            )
            manifest_items.append(
                f'    <item id="{page_id}" href="{xhtml_href}" media-type="application/xhtml+xml"/>'
            )
            spread_prop = ' properties="rendition:page-spread-center"' if idx == 0 else ""
            spine_items.append(f'    <itemref idref="{page_id}"{spread_prop}/>')
            label = "Cover" if idx == 0 else f"Page {idx}"
            nav_items.append(f'        <li><a href="{xhtml_href}">{label}</a></li>')

        content_opf = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="pub-id" prefix="rendition: http://www.idpf.org/vocab/rendition/#">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            f'    <dc:identifier id="pub-id">{book_uuid}</dc:identifier>\n'
            f'    <dc:title>{escaped_title}</dc:title>\n'
            f'    <dc:language>{escaped_lang}</dc:language>\n'
            f"{extra_meta_block}"
            f'    <meta property="dcterms:modified">{modified_ts}</meta>\n'
            '    <meta property="rendition:layout">pre-paginated</meta>\n'
            '    <meta property="rendition:orientation">auto</meta>\n'
            '    <meta property="rendition:spread">auto</meta>\n'
            '  </metadata>\n'
            '  <manifest>\n'
            + "\n".join(manifest_items)
            + "\n  </manifest>\n"
            + f'  <spine page-progression-direction="{prog_dir}">\n'
            + "\n".join(spine_items)
            + "\n  </spine>\n"
            '</package>\n'
        )

        nav_xhtml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">\n'
            '<head>\n'
            f'  <title>{escaped_title}</title>\n'
            '</head>\n'
            '<body>\n'
            '  <nav epub:type="toc" id="toc">\n'
            '    <ol>\n'
            + "\n".join(nav_items)
            + '\n    </ol>\n'
            '  </nav>\n'
            '</body>\n'
            '</html>\n'
        )

        work_dir.mkdir(parents=True, exist_ok=True)
        staged_epub = work_dir / "__export.epub"
        with zipfile.ZipFile(staged_epub, "w") as zf:
            # EPUB specification requires uncompressed mimetype as the very first entry.
            zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            zf.writestr("META-INF/container.xml", _CONTAINER_XML.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/css/style.css", _STYLE_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

            for idx, img_href, xhtml_href, payload, w, h, _media_type in page_entries:
                zf.writestr(f"OEBPS/{img_href}", payload, compress_type=zipfile.ZIP_STORED)
                page_xhtml = (
                    '<?xml version="1.0" encoding="utf-8"?>\n'
                    '<!DOCTYPE html>\n'
                    '<html xmlns="http://www.w3.org/1999/xhtml">\n'
                    '<head>\n'
                    f'  <title>{escaped_title} - {idx + 1}</title>\n'
                    f'  <meta name="viewport" content="width={w}, height={h}"/>\n'
                    '  <link rel="stylesheet" type="text/css" href="../css/style.css"/>\n'
                    '</head>\n'
                    '<body>\n'
                    f'  <img class="page" src="../{img_href}" alt="Page {idx + 1}"/>\n'
                    '</body>\n'
                    '</html>\n'
                )
                zf.writestr(
                    f"OEBPS/{xhtml_href}",
                    page_xhtml.encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED,
                )

        return atomic_write_from_file(staged_epub, output_path)
