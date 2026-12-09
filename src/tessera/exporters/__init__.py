"""Pluggable output exporter registry for KFX, CBZ, CBZ-Panels, and EPUB 3."""

from __future__ import annotations

from tessera.exporters.base import OutputExporter
from tessera.exporters.cbz import CbzExporter
from tessera.exporters.cbz_panels import CbzPanelsExporter
from tessera.exporters.epub import EpubExporter
from tessera.exporters.kfx import KfxExporter
from tessera.models import OutputFormat
from tessera.packaging.kpf import KpfBuilder

_OUTPUT_EXTENSIONS: dict[OutputFormat, str] = {
    OutputFormat.KFX: ".kfx",
    OutputFormat.CBZ: ".cbz",
    OutputFormat.CBZ_PANELS: ".cbz",
    OutputFormat.EPUB: ".epub",
}


def get_exporter_extension(output_format: OutputFormat) -> str:
    """Return canonical file extension (including leading dot) for an OutputFormat."""
    return _OUTPUT_EXTENSIONS[output_format]


class ExporterRegistry:
    """Resolves OutputFormat enums to concrete OutputExporter implementations."""

    def __init__(self, *, kpf_builder: KpfBuilder | None = None) -> None:
        self._exporters: dict[OutputFormat, OutputExporter] = {
            OutputFormat.KFX: KfxExporter(builder=kpf_builder),
            OutputFormat.CBZ: CbzExporter(),
            OutputFormat.CBZ_PANELS: CbzPanelsExporter(),
            OutputFormat.EPUB: EpubExporter(),
        }

    def get(self, output_format: OutputFormat) -> OutputExporter:
        """Return the registered exporter for output_format."""
        exporter = self._exporters.get(output_format)
        if exporter is None:
            raise ValueError(f"Unsupported output format: {output_format}")
        return exporter


__all__ = [
    "CbzExporter",
    "CbzPanelsExporter",
    "EpubExporter",
    "ExporterRegistry",
    "KfxExporter",
    "OutputExporter",
    "get_exporter_extension",
]
