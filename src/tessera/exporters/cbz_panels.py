"""Universal panel-by-panel Guided View CBZ exporter."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from tessera.exporters.base import atomic_write_from_file
from tessera.metadata import BookMetadata, write_comic_info_xml
from tessera.models import ConversionConfig, ImageFormat, OutputFormat, PageAsset, PanelBox
from tessera.platform import PlatformDiscovery
from tessera.progress import (
    ConversionStage,
    NullProgressReporter,
    ProgressEvent,
    ProgressReporter,
)

_IMAGE_FORMAT_EXTENSIONS: dict[ImageFormat, str] = {
    ImageFormat.JPEG: ".jpg",
    ImageFormat.WEBP: ".webp",
    ImageFormat.PNG: ".png",
}
_MIN_CROP_DIM_PX = 64
_MIN_PAGE_FOR_CROP_GUARD_PX = 256
_SINGLE_SPLASH_AREA_RATIO = 0.85


def _fit_to_target(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Aspect-preserving downscale to fit target_w x target_h without upscaling."""
    scale = min(target_w / img.width, target_h / img.height, 1.0)
    new_w = max(1, round(img.width * scale))
    new_h = max(1, round(img.height * scale))
    if (new_w, new_h) == img.size:
        return img.copy()
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def _encode_image_bytes(
    img: Image.Image,
    image_format: ImageFormat,
    *,
    quality: int,
) -> bytes:
    buf = io.BytesIO()
    if image_format == ImageFormat.JPEG:
        to_save = img.convert("RGB") if img.mode not in ("RGB", "L") else img
        to_save.save(buf, format="JPEG", quality=quality, optimize=True)
    elif image_format == ImageFormat.WEBP:
        to_save = img.convert("RGB") if img.mode not in ("RGB", "L") else img
        to_save.save(buf, format="WEBP", quality=quality, method=4)
    else:
        img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _filter_export_panels(
    panels: list[PanelBox],
    page_w: int,
    page_h: int,
    *,
    include_full_page: bool,
) -> list[PanelBox]:
    """Filter degenerate tiny crops and deduplicate single full-page splash panels."""
    if not panels:
        return []
    enforce_min_dim = min(page_w, page_h) >= _MIN_PAGE_FOR_CROP_GUARD_PX
    valid: list[PanelBox] = []
    for panel in panels:
        x1 = max(0, min(page_w - 1, panel.x))
        y1 = max(0, min(page_h - 1, panel.y))
        x2 = max(x1 + 1, min(page_w, panel.x + panel.w))
        y2 = max(y1 + 1, min(page_h, panel.y + panel.h))
        cw, ch = x2 - x1, y2 - y1
        if enforce_min_dim and min(cw, ch) < _MIN_CROP_DIM_PX:
            continue
        valid.append(panel)

    if (
        include_full_page
        and len(valid) == 1
        and page_w > 0
        and page_h > 0
        and ((valid[0].w * valid[0].h) / float(page_w * page_h)) >= _SINGLE_SPLASH_AREA_RATIO
    ):
        return []
    return valid


class CbzPanelsExporter:
    """Exports ordered panel crops (with optional full page) and ComicInfo.xml as CBZ."""

    format: OutputFormat = OutputFormat.CBZ_PANELS
    file_extension: str = ".cbz"
    requires_panel_detection: bool = True

    def check_dependencies(
        self,
        config: ConversionConfig,
        discovery: PlatformDiscovery,
    ) -> None:
        """CBZ panel export requires only built-in Python libraries and Pillow."""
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
        """Crop detected panels in reading order and stream into a Guided View CBZ."""
        if not pages:
            raise ValueError("Cannot build cbz-panels archive without at least one page")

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
        target_w, target_h = config.profile.width, config.profile.height
        ext = _IMAGE_FORMAT_EXTENSIONS[config.image_format]
        staged_cbz = work_dir / "__export_panels.cbz"

        seq = 0
        with zipfile.ZipFile(staged_cbz, "w", compression=zipfile.ZIP_STORED) as zf:
            for page in pages:
                img_path = page.processed_path or page.source_path
                with Image.open(img_path) as im:
                    export_panels = (
                        []
                        if page.is_cover
                        else _filter_export_panels(
                            page.panels,
                            im.width,
                            im.height,
                            include_full_page=config.include_full_page,
                        )
                    )
                    if page.is_cover or not export_panels:
                        fitted = _fit_to_target(im, target_w, target_h)
                        zf.writestr(
                            f"{seq:05d}{ext}",
                            _encode_image_bytes(
                                fitted, config.image_format, quality=config.image_quality
                            ),
                        )
                        fitted.close()
                        seq += 1
                        continue

                    if config.include_full_page:
                        fitted_full = _fit_to_target(im, target_w, target_h)
                        zf.writestr(
                            f"{seq:05d}{ext}",
                            _encode_image_bytes(
                                fitted_full,
                                config.image_format,
                                quality=config.image_quality,
                            ),
                        )
                        fitted_full.close()
                        seq += 1

                    ordered_panels = sorted(
                        enumerate(export_panels),
                        key=lambda item: (
                            item[1].ordinal if item[1].ordinal > 0 else item[0] + 1,
                            item[0],
                        ),
                    )
                    for _, panel in ordered_panels:
                        x1 = max(0, min(im.width - 1, panel.x))
                        y1 = max(0, min(im.height - 1, panel.y))
                        x2 = max(x1 + 1, min(im.width, panel.x + panel.w))
                        y2 = max(y1 + 1, min(im.height, panel.y + panel.h))
                        crop = im.crop((x1, y1, x2, y2))
                        fitted_crop = _fit_to_target(crop, target_w, target_h)
                        zf.writestr(
                            f"{seq:05d}{ext}",
                            _encode_image_bytes(
                                fitted_crop,
                                config.image_format,
                                quality=config.image_quality,
                            ),
                        )
                        fitted_crop.close()
                        crop.close()
                        seq += 1

            comic_info = write_comic_info_xml(metadata, page_count=seq)
            zf.writestr(
                "ComicInfo.xml",
                comic_info,
                compress_type=zipfile.ZIP_DEFLATED,
            )

        return atomic_write_from_file(staged_cbz, output_path)
