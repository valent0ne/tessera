"""Kindle KPF + Calibre KFX exporter with Guided View panel magnification."""

from __future__ import annotations

from pathlib import Path

from tessera.compiler.kfx import KfxCompilationError, KfxCompiler
from tessera.exporters.base import atomic_write_from_file
from tessera.metadata import BookMetadata
from tessera.models import ConversionConfig, OutputFormat, PageAsset
from tessera.packaging.kpf import KpfBuilder
from tessera.platform import PlatformDiscovery
from tessera.progress import (
    ConversionStage,
    NullProgressReporter,
    ProgressEvent,
    ProgressReporter,
)


class KfxExporter:
    """Packages pages & panels into KPF and compiles PDOC-tagged KFX via Calibre."""

    format: OutputFormat = OutputFormat.KFX
    file_extension: str = ".kfx"
    requires_panel_detection: bool = True

    def __init__(self, builder: KpfBuilder | None = None) -> None:
        self.builder = builder or KpfBuilder()

    def check_dependencies(
        self,
        config: ConversionConfig,
        discovery: PlatformDiscovery,
    ) -> None:
        """Verify calibre-debug is discoverable before starting KFX conversion."""
        if discovery.find_calibre(override=config.calibre_path) is None:
            raise KfxCompilationError(
                "calibre-debug not found. Install Calibre with the KFX Output plugin "
                "or pass --calibre-path."
            )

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
        """Build KPF, compile to PDOC-verified KFX via Calibre, and move atomically."""
        calibre_path = PlatformDiscovery().find_calibre(override=config.calibre_path)
        if calibre_path is None:
            raise KfxCompilationError(
                "calibre-debug not found. Install Calibre with the KFX Output plugin "
                "or pass --calibre-path."
            )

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
        kpf_path = work_dir / f"{display_name}.kpf"
        build_kwargs: dict[str, object] = {
            "pages": pages,
            "title": metadata.title,
            "config": config,
            "output_kpf": kpf_path,
            "author": metadata.author,
        }
        if metadata.language and metadata.language != "en":
            build_kwargs["language"] = metadata.language
        self.builder.build(**build_kwargs)

        reporter.on_book_stage(
            ProgressEvent(item_id, display_name, ConversionStage.COMPILING)
        )
        compiler = KfxCompiler(calibre_path)
        staged_kfx = work_dir / f"{display_name}.kfx"
        compiled = compiler.compile_and_verify(kpf_path, staged_kfx)
        return atomic_write_from_file(compiled, output_path)
