"""OCR for image-based PDF pages (worker only), with RapidOCR on ONNX Runtime.

The models ship inside the `rapidocr` package, so recognition runs offline. Every recognised
line keeps its confidence and its bounding box on the page (in PDF points), so text derived
from OCR can be flagged, quality-gated and later highlighted on the original page.

Reading order: boxes are grouped into rows (vertical-centre overlap) and each row's boxes are
joined left to right. When the page has a clear vertical gutter (two columns), each column is
read top to bottom in turn, after any full-width lines above the columns.
"""

import statistics
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pymupdf

from app.services.resume.sections import heading_name

# A line whose recognition score is below this is "low-confidence" (fixed before any real
# resume was measured; see docs/decisions.md).
LINE_LOW_CONFIDENCE = 0.70
_GUTTER_SEARCH = (0.25, 0.75)  # where a column gutter may sit, as a share of page width
_MIN_COLUMN_BOXES = 6


@dataclass(frozen=True)
class OcrBox:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    score: float

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float  # character-weighted mean of its boxes' scores
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points


class OcrEngineError(Exception):
    pass


_engine: Any = None
_engine_threads: int | None = None
_lock = threading.Lock()


def _get_engine(intra_op_threads: int) -> Any:
    global _engine, _engine_threads
    if _engine is None or _engine_threads != intra_op_threads:
        from rapidocr import RapidOCR  # heavy import, only in the worker

        # Keep every line (text_score 0): the quality gate needs the low-confidence ones too;
        # RapidOCR's default would silently drop lines scored under 0.5. Cap ONNX Runtime's
        # per-session thread pools because RapidOCR has separate detector/classifier/recognizer
        # sessions and Celery can run multiple tasks in the same worker.
        _engine = RapidOCR(
            params={
                "Global.text_score": 0.0,
                "Global.log_level": "warning",
                "EngineConfig.onnxruntime.intra_op_num_threads": intra_op_threads,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )
        _engine_threads = intra_op_threads
    return _engine


def render(page: "pymupdf.Page", dpi: int, max_side_px: int) -> tuple[np.ndarray, float]:
    """Render a page to RGB pixels with the longer side at most max_side_px.
    Returns (image, PDF points per pixel)."""
    rect = page.rect
    # An exact zoom (pixels per point): dpi/72, reduced so the longer side fits max_side_px.
    # No lower bound, so the cap holds however large the page claims to be.
    zoom = min(dpi / 72, max_side_px / max(rect.width, rect.height, 1e-6))
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom),  # type: ignore[no-untyped-call]
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return image, rect.width / pix.width


def recognise(image: np.ndarray, scale: float, intra_op_threads: int = 2) -> list[OcrBox]:
    """Run OCR; boxes in PDF points. Raises OcrEngineError on any engine failure."""
    with _lock:
        try:
            out = _get_engine(intra_op_threads)(image)
        except Exception as exc:  # the engine raises many types (ONNX, OpenCV, shapes)
            raise OcrEngineError(type(exc).__name__) from exc
    boxes = getattr(out, "boxes", None)
    texts = getattr(out, "txts", None)
    scores = getattr(out, "scores", None)
    if boxes is None or texts is None or scores is None:
        return []
    result = []
    for box, text, score in zip(boxes, texts, scores, strict=True):
        xs = [float(p[0]) * scale for p in box]
        ys = [float(p[1]) * scale for p in box]
        if str(text).strip():
            result.append(OcrBox(min(xs), min(ys), max(xs), max(ys), str(text), float(score)))
    return result


def _rows(boxes: Sequence[OcrBox]) -> list[OcrLine]:
    if not boxes:
        return []
    tol = statistics.median(b.height for b in boxes) * 0.5
    rows: list[list[OcrBox]] = []
    for box in sorted(boxes, key=lambda b: (b.cy, b.x0)):
        if rows and abs(box.cy - statistics.fmean(b.cy for b in rows[-1])) <= tol:
            rows[-1].append(box)
        else:
            rows.append([box])
    lines = []
    for row in rows:
        row.sort(key=lambda b: b.x0)
        # A section heading that shares its row with content ("SKILLS  Python, SQL" or
        # "Experience  Jun 2025 - Aug 2025") stays a line of its own, so it is still
        # recognised as a heading.
        if len(row) > 1 and heading_name(row[0].text) is not None:
            lines.append(_line(row[:1]))
            row = row[1:]
        lines.append(_line(row))
    return lines


def _line(row: Sequence[OcrBox]) -> OcrLine:
    text = " ".join(b.text.strip() for b in row)
    weight = sum(len(b.text) for b in row) or 1
    conf = sum(b.score * len(b.text) for b in row) / weight
    bbox = (
        min(b.x0 for b in row),
        min(b.y0 for b in row),
        max(b.x1 for b in row),
        max(b.y1 for b in row),
    )
    return OcrLine(text, conf, bbox)


def _gutter(boxes: Sequence[OcrBox], width: float) -> float | None:
    """x of a vertical gutter separating two columns, or None for single-column pages."""
    lo, hi = width * _GUTTER_SEARCH[0], width * _GUTTER_SEARCH[1]
    total_chars = sum(len(b.text) for b in boxes) or 1
    best: tuple[int, float] | None = None
    for step in range(0, 51):
        x = lo + (hi - lo) * step / 50
        crossing = sum(1 for b in boxes if b.x0 < x < b.x1)
        left = sum(1 for b in boxes if b.x1 <= x)
        right = sum(1 for b in boxes if b.x0 >= x)
        if left < _MIN_COLUMN_BOXES or right < _MIN_COLUMN_BOXES:
            continue
        # Rows that have content on both sides of x: in a two-column page, most rows do.
        side_by_side = sum(
            1
            for a in boxes
            if a.x1 <= x and any(b.x0 >= x and abs(b.cy - a.cy) < a.height for b in boxes)
        )
        # A real second column holds substantial text; right-aligned dates on a
        # single-column resume ("Jun 2025") are short and must not split the page.
        right_boxes = [b for b in boxes if b.x0 >= x]
        left_chars = sum(len(b.text) for b in boxes if b.x1 <= x)
        right_chars = sum(len(b.text) for b in right_boxes)
        substantial = (
            min(left_chars, right_chars) >= 0.25 * total_chars
            and statistics.median(len(b.text) for b in right_boxes) >= 15
        )
        columns = crossing <= 0.1 * len(boxes) and side_by_side >= 0.5 * min(left, right)
        if substantial and columns and (best is None or crossing < best[0]):
            best = (crossing, x)
    return best[1] if best else None


def source_px_per_pt(page: "pymupdf.Page") -> float | None:
    """Resolution of the page's main image, in source pixels per PDF point (None if the
    page has no placed image)."""
    best = None
    for info in page.get_images(full=True):  # type: ignore[no-untyped-call]
        xref, width = info[0], info[2]
        for rect in page.get_image_rects(xref):
            if rect.width > 0:
                scale = width / rect.width
                area = rect.width * rect.height
                if best is None or area > best[0]:
                    best = (area, scale)
    return best[1] if best else None


def read_order(boxes: Sequence[OcrBox], page_width: float) -> list[OcrLine]:
    gutter = _gutter(boxes, page_width)
    if gutter is None:
        return _rows(boxes)
    columns = [b for b in boxes if b.x1 <= gutter or b.x0 >= gutter]
    top = min(b.y0 for b in columns)
    header = [b for b in boxes if b not in columns and b.y1 <= top]
    rest = [b for b in boxes if b not in columns and b not in header]
    left = [b for b in columns if b.x1 <= gutter]
    right = [b for b in columns if b.x0 >= gutter]
    return _rows(header) + _rows(left) + _rows(right) + _rows(rest)
