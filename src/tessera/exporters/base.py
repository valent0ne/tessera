"""OutputExporter protocol and shared atomic file placement helpers."""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Protocol, runtime_checkable

from tessera.metadata import BookMetadata
from tessera.models import ConversionConfig, OutputFormat, PageAsset
from tessera.platform import PlatformDiscovery
from tessera.progress import ProgressReporter


def atomic_write_from_file(src: Path, dest: Path) -> Path:
    """Copy a staged output artifact to dest and replace atomically in dest.parent."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_name(
        f".{dest.stem}.tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}{dest.suffix}"
    )
    try:
        shutil.copy2(src, tmp_dest)
        os.replace(tmp_dest, dest)
    finally:
        tmp_dest.unlink(missing_ok=True)
    return dest


@runtime_checkable
class OutputExporter(Protocol):
    """Pluggable final packaging/compilation stage for a target OutputFormat."""

    format: OutputFormat
    file_extension: str
    requires_panel_detection: bool

    def check_dependencies(
        self,
        config: ConversionConfig,
        discovery: PlatformDiscovery,
    ) -> None:
        """Fail fast if format-specific external tools are missing."""
        ...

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
        """Package preprocessed pages and metadata into output_path."""
        ...
