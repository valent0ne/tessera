"""Standard CBZ exporter with preprocessed pages and ComicInfo.xml metadata."""

from __future__ import annotations

import zipfile
from pathlib import Path

from tessera.exporters.base import atomic_write_from_file
from tessera.metadata import BookMetadata, write_comic_info_xml
from tessera.models import ConversionConfig, OutputFormat, PageAsset
from tessera.platform import PlatformDiscovery
from tessera.progress import (
    ConversionStage,
    NullProgressReporter,
    ProgressEvent,
    ProgressReporter,
)


class CbzExporter:
    """Packages preprocessed pages and ComicInfo.xml into a clean .cbz archive."""

    format: OutputFormat = OutputFormat.CBZ
    file_extension: str = ".cbz"
    requires_panel_detection: bool = False

    def check_dependencies(
        self,
        config: ConversionConfig,
        discovery: PlatformDiscovery,
    ) -> None:
        """CBZ export requires only built-in Python libraries."""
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
        """Write zero-padded pages and ComicInfo.xml into output_path."""
        if not pages:
            raise ValueError("Cannot build CBZ without at least one page")

        reporter = progress or NullProgressReporter()
        display_name = book_name or metadata.title
        item_id = book_id or str(config.input_path)
        reporter.on_book_stage(
            ProgressEvent(
                item_id,
                display_name,
                ConversionStage.PACKAGING,
                total=len(pages),
            )
        )

        work_dir.mkdir(parents=True, exist_ok=True)
        staged_cbz = work_dir / "__export.cbz"
        pad = max(4, len(str(len(pages))))
        with zipfile.ZipFile(staged_cbz, "w", compression=zipfile.ZIP_STORED) as zf:
            for idx, page in enumerate(pages):
                img_path = page.processed_path or page.source_path
                ext = img_path.suffix.lower() or ".jpg"
                zf.write(img_path, arcname=f"{idx:0{pad}d}{ext}")
            comic_info = write_comic_info_xml(
                metadata,
                page_count=len(pages),
                pages=pages,
            )
            zf.writestr(
                "ComicInfo.xml",
                comic_info,
                compress_type=zipfile.ZIP_DEFLATED,
            )

        return atomic_write_from_file(staged_cbz, output_path)
