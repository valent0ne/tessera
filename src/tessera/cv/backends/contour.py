"""OpenCV morphological contour backend for manga and Western comic panel detection."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from tessera.cv.backends.base import DetectionResult
from tessera.cv.boxes import (
    DEFAULT_BLEED_MARGIN,
    DEFAULT_CONTAINMENT_THRESHOLD,
    DEFAULT_IOU_THRESHOLD,
    DEFAULT_MAX_MERGED_AREA_RATIO,
    DEFAULT_MIN_FILL_RATIO,
    DEFAULT_PADDING,
    DEFAULT_PANEL_OVERLAP_THRESHOLD,
    Rect,
    finalize_panel_boxes,
)
from tessera.cv.io import read_image_bgr
from tessera.models import DetectorKind

_MAX_PANEL_AREA_RATIO = 0.98
_MAX_ASPECT_RATIO = 8.0
_MIN_INK_RATIO = 0.02
_MAX_INK_RATIO = 0.98
_MIN_PANEL_DIM_PX = 64
_MIN_PAGE_FOR_DIM_GUARD_PX = 256
_UNIFORM_BORDER_MAX_STD = 20.0
_BRIGHT_GUTTER_MIN_LUMA = 220.0
_COLOR_GUTTER_MIN_CHROMA = 15.0
_BLANK_DIST_P99_THRESHOLD = 15.0


class ContourBackend:
    """Detects comic/manga panels across white, dark, colored, and full-bleed gutters."""

    kind: DetectorKind = DetectorKind.CONTOUR

    def __init__(
        self,
        min_panel_area: float = 0.03,
        padding: float = DEFAULT_PADDING,
        iou_threshold: float = DEFAULT_IOU_THRESHOLD,
        containment_threshold: float = DEFAULT_CONTAINMENT_THRESHOLD,
        min_ink_ratio: float = _MIN_INK_RATIO,
        max_ink_ratio: float = _MAX_INK_RATIO,
        merge_bridged_panels: bool = True,
        panel_overlap_threshold: float = DEFAULT_PANEL_OVERLAP_THRESHOLD,
        max_merged_area_ratio: float = DEFAULT_MAX_MERGED_AREA_RATIO,
        min_fill_ratio: float = DEFAULT_MIN_FILL_RATIO,
    ) -> None:
        self.min_panel_area = min_panel_area
        self.padding = padding
        self.iou_threshold = iou_threshold
        self.containment_threshold = containment_threshold
        self.min_ink_ratio = min_ink_ratio
        self.max_ink_ratio = max_ink_ratio
        self.merge_bridged_panels = merge_bridged_panels
        self.panel_overlap_threshold = panel_overlap_threshold
        self.max_merged_area_ratio = max_merged_area_ratio
        self.min_fill_ratio = min_fill_ratio

    @staticmethod
    def _sample_border_pixels(image: np.ndarray) -> np.ndarray:
        """Collect pixels from the 4 outer perimeter strips to characterize the gutter."""
        page_h, page_w = image.shape[:2]
        strip = min(6, max(1, min(page_h, page_w) // 40))
        top = image[:strip, :].reshape(-1, image.shape[2] if image.ndim == 3 else 1)
        bottom = image[-strip:, :].reshape(-1, image.shape[2] if image.ndim == 3 else 1)
        left = image[:, :strip].reshape(-1, image.shape[2] if image.ndim == 3 else 1)
        right = image[:, -strip:].reshape(-1, image.shape[2] if image.ndim == 3 else 1)
        return np.vstack((top, bottom, left, right))

    def _segment_foreground_mask(
        self,
        image: np.ndarray,
        *,
        is_rgb: bool = False,
    ) -> tuple[np.ndarray, bool]:
        """Return (binary_foreground_mask, allow_solid_fill) adapting to gutter color."""
        if image.ndim == 2:
            gray = image
            color_img = image[:, :, np.newaxis]
        else:
            code = cv2.COLOR_RGB2GRAY if is_rgb else cv2.COLOR_BGR2GRAY
            gray = cv2.cvtColor(image, code)
            color_img = image

        border_pixels = self._sample_border_pixels(color_img)
        border_median = np.median(border_pixels, axis=0)
        border_std = float(np.max(np.std(border_pixels.astype(np.float32), axis=0)))
        border_luma = float(np.mean(border_median))
        border_chroma = float(np.max(border_median) - np.min(border_median))

        # Standard bright white gutter (classic B&W manga or white-gutter comics).
        if border_std <= _UNIFORM_BORDER_MAX_STD and (
            border_luma >= _BRIGHT_GUTTER_MIN_LUMA and border_chroma <= _COLOR_GUTTER_MIN_CHROMA
        ):
            filtered = cv2.bilateralFilter(gray, 9, 75, 75)
            _, binary = cv2.threshold(
                filtered, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU
            )
            return binary, False

        # Dark/black or solid colored gutters: segment foreground by distance from gutter color.
        if border_std <= _UNIFORM_BORDER_MAX_STD:
            blurred = cv2.bilateralFilter(image, 9, 75, 75) if image.ndim == 3 else cv2.bilateralFilter(gray, 9, 75, 75)
            if blurred.ndim == 2:
                diff = np.abs(blurred.astype(np.float32) - float(border_median[0]))
            else:
                diff = np.linalg.norm(
                    blurred.astype(np.float32) - border_median.astype(np.float32),
                    axis=2,
                )
                diff = np.clip(diff / np.sqrt(3.0), 0.0, 255.0)
            if float(np.percentile(diff, 99)) < _BLANK_DIST_P99_THRESHOLD:
                return np.zeros_like(gray, dtype=np.uint8), True
            dist_u8 = diff.astype(np.uint8)
            _, binary = cv2.threshold(
                dist_u8, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
            )
            return binary, True

        # High-variance border (full-bleed artwork): edge-guided fallback.
        filtered = cv2.bilateralFilter(gray, 9, 75, 75)
        edges = cv2.Canny(filtered, 40, 120)
        edge_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        return cv2.dilate(edges, edge_kernel), True

    def detect_raw_rects(
        self,
        image: np.ndarray,
        *,
        is_rgb: bool = False,
    ) -> list[Rect]:
        """Extract filtered (unpadded, pre-NMS) panel rectangles from an in-memory image."""
        page_h, page_w = image.shape[:2]
        binary, allow_solid_fill = self._segment_foreground_mask(image, is_rgb=is_rgb)

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return self._filter_contours(
            contours,
            binary,
            page_w,
            page_h,
            allow_solid_fill=allow_solid_fill,
        )

    def detect(self, image_path: Path) -> DetectionResult:
        """Detect panels on a single page; returns panels=[] when no contours survive."""
        image = read_image_bgr(image_path)
        page_h, page_w = image.shape[:2]
        candidates = self.detect_raw_rects(image, is_rgb=False)
        panels, _ = finalize_panel_boxes(
            candidates,
            page_w,
            page_h,
            text_boxes=(),
            scores=None,
            iou_threshold=self.iou_threshold,
            containment_threshold=self.containment_threshold,
            padding=self.padding,
            bleed_margin=DEFAULT_BLEED_MARGIN,
            preserve_order=False,
            merge_bridged_panels=self.merge_bridged_panels,
            panel_overlap_threshold=self.panel_overlap_threshold,
            max_merged_area_ratio=self.max_merged_area_ratio,
            min_fill_ratio=self.min_fill_ratio,
        )
        return DetectionResult(
            panels=panels,
            ordered=False,
            backend=self.kind,
            page_width=page_w,
            page_height=page_h,
        )

    def detect_batch(
        self,
        image_paths: Sequence[Path],
        workers: int = 1,
    ) -> list[DetectionResult]:
        """Detect panels across multiple pages, optionally using a thread pool."""
        if not image_paths:
            return []
        if workers <= 1 or len(image_paths) <= 1:
            return [self.detect(path) for path in image_paths]

        max_workers = min(workers, len(image_paths))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            return list(executor.map(self.detect, image_paths))

    def _filter_contours(
        self,
        contours: tuple[np.ndarray, ...] | list[np.ndarray],
        binary: np.ndarray,
        page_w: int,
        page_h: int,
        *,
        allow_solid_fill: bool = False,
    ) -> list[Rect]:
        """Filter raw OpenCV contours by area ratio, minimum size, aspect ratio, and ink density."""
        page_area = page_w * page_h
        max_ink = 1.0 if allow_solid_fill else self.max_ink_ratio
        enforce_min_dim = min(page_w, page_h) >= _MIN_PAGE_FOR_DIM_GUARD_PX
        candidates: list[Rect] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w <= 0 or h <= 0:
                continue
            if enforce_min_dim and (w < _MIN_PANEL_DIM_PX or h < _MIN_PANEL_DIM_PX):
                continue

            area_ratio = (w * h) / page_area
            if not (self.min_panel_area <= area_ratio <= _MAX_PANEL_AREA_RATIO):
                continue

            aspect_ratio = max(w / h, h / w)
            if aspect_ratio > _MAX_ASPECT_RATIO:
                continue

            roi = binary[y : y + h, x : x + w]
            ink_ratio = cv2.countNonZero(roi) / (w * h)
            if not (self.min_ink_ratio <= ink_ratio <= max_ink):
                continue

            candidates.append((x, y, w, h))
        return candidates
