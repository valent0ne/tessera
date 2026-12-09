"""Tests for Western comic contour detection (dark/colored gutters) and LTR sorting/merging."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from tessera.cv import ContourBackend, DetectionResult, PanelMerger, PanelSorter, write_image
from tessera.cv.backends import BackendRegistry
from tessera.models import DetectorConfig, DetectorKind, PanelBox, PanelMergeConfig, ReadingDirection


def _draw_colored_panel(
    canvas: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    fill_bgr: tuple[int, int, int],
    outline_bgr: tuple[int, int, int] | None = None,
) -> None:
    cv2.rectangle(canvas, (x, y), (x + w, y + h), fill_bgr, -1)
    if outline_bgr is not None:
        cv2.rectangle(canvas, (x, y), (x + w, y + h), outline_bgr, 4)
    cv2.circle(
        canvas,
        (x + w // 2, y + h // 2),
        max(10, min(w, h) // 5),
        (255, 255, 255),
        -1,
    )


def test_contour_backend_detects_panels_on_black_gutter_page(tmp_path: Path) -> None:
    page_w, page_h = 1000, 1400
    canvas = np.zeros((page_h, page_w, 3), dtype=np.uint8)  # Pure black gutter
    _draw_colored_panel(canvas, 60, 60, 410, 560, (180, 90, 40), (240, 240, 240))
    _draw_colored_panel(canvas, 530, 60, 410, 560, (40, 140, 210), (240, 240, 240))
    _draw_colored_panel(canvas, 60, 680, 880, 660, (70, 180, 90), (240, 240, 240))

    page_path = tmp_path / "black_gutter.png"
    write_image(page_path, canvas)

    backend = ContourBackend(min_panel_area=0.03, padding=0.02)
    result = backend.detect(page_path)

    assert len(result.panels) == 3
    sorter = PanelSorter(direction=ReadingDirection.LTR)
    ordered = sorter.sort(result.panels, page_width=page_w)
    # LTR: top-left (x ~ 60) -> top-right (x ~ 530) -> bottom
    assert ordered[0].x < ordered[1].x
    assert ordered[2].y > ordered[0].y


def test_contour_backend_detects_panels_on_colored_gutter_page(tmp_path: Path) -> None:
    page_w, page_h = 1000, 1400
    # Deep navy blue gutter
    canvas = np.full((page_h, page_w, 3), (95, 35, 15), dtype=np.uint8)
    _draw_colored_panel(canvas, 70, 80, 860, 550, (235, 215, 180))
    _draw_colored_panel(canvas, 70, 720, 860, 580, (210, 140, 130))

    page_path = tmp_path / "navy_gutter.png"
    write_image(page_path, canvas)

    backend = ContourBackend(min_panel_area=0.03, padding=0.02)
    result = backend.detect(page_path)
    assert len(result.panels) == 2


def test_contour_backend_returns_empty_on_solid_black_page(tmp_path: Path) -> None:
    page_path = tmp_path / "blank_black.png"
    write_image(page_path, np.zeros((1000, 700, 3), dtype=np.uint8))

    backend = ContourBackend()
    result = backend.detect(page_path)
    assert result.panels == []


def test_backend_registry_resorts_magi_ordered_panels_for_ltr(tmp_path: Path) -> None:
    page_path = tmp_path / "p1.png"
    write_image(page_path, np.full((1200, 800, 3), 255, dtype=np.uint8))

    # Magi emits RTL-ordered panels (top-right first, top-left second)
    rtl_panels = [
        PanelBox(x=430, y=50, w=320, h=400, ordinal=1),
        PanelBox(x=50, y=50, w=320, h=400, ordinal=2),
    ]

    class _OrderedMagiStub:
        kind = DetectorKind.MAGI

        def detect(self, image_path: Path) -> DetectionResult:
            return DetectionResult(
                panels=rtl_panels,
                ordered=True,
                backend=DetectorKind.MAGI,
                page_width=800,
                page_height=1200,
            )

        def detect_batch(self, image_paths, workers: int = 1):
            return [self.detect(p) for p in image_paths]

    registry = BackendRegistry(
        DetectorConfig(kind=DetectorKind.MAGI, allow_remote_code=True),
        backends=[_OrderedMagiStub()],
    )
    ltr_sorted = registry.detect_and_sort(
        page_path,
        PanelSorter(direction=ReadingDirection.LTR),
        page_width=800,
    )
    assert [(p.x, p.ordinal) for p in ltr_sorted] == [(50, 1), (430, 2)]

    rtl_kept = registry.detect_and_sort(
        page_path,
        PanelSorter(direction=ReadingDirection.RTL),
        page_width=800,
    )
    assert [(p.x, p.ordinal) for p in rtl_kept] == [(430, 1), (50, 2)]


def test_panel_merger_spread_partition_respects_ltr_direction() -> None:
    # Unsplit 2000x1000 spread with two mini-panels on left half and two on right half.
    panels = [
        PanelBox(x=50, y=100, w=350, h=300, ordinal=1),
        PanelBox(x=50, y=450, w=350, h=300, ordinal=2),
        PanelBox(x=1100, y=100, w=350, h=300, ordinal=3),
        PanelBox(x=1100, y=450, w=350, h=300, ordinal=4),
    ]
    merger = PanelMerger(PanelMergeConfig(enabled=True, min_subcol_panels=2))
    merged_ltr = merger.merge(
        panels,
        page_width=2000,
        page_height=1000,
        is_spread=True,
        direction=ReadingDirection.LTR,
    )
    assert len(merged_ltr) >= 1
    assert merged_ltr[0].x < 1000
