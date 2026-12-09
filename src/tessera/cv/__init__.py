"""OpenCV panel detection, spatial sorting, and Unicode-safe image I/O."""

from tessera.cv.backends import (
    ContourBackend,
    DetectionResult,
    PanelDetectorBackend,
)
from tessera.cv.detector import PanelDetector, compute_iou
from tessera.cv.io import read_image_bgr, write_image
from tessera.cv.merger import PanelMerger
from tessera.cv.preview import PanelPreviewRenderer
from tessera.cv.sorter import PanelSorter

__all__ = [
    "ContourBackend",
    "DetectionResult",
    "PanelDetector",
    "PanelDetectorBackend",
    "PanelMerger",
    "PanelPreviewRenderer",
    "PanelSorter",
    "compute_iou",
    "read_image_bgr",
    "write_image",
]
