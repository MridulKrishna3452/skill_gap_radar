"""Plain text from a resume file (worker only). Offsets into `ResumeText.text` are what every
later step (sections, skill evidence, future inline highlights) refers to.

PDF pages are read from their text layer. Pages with almost no extractable text and either an
embedded image or dense, text-like vector drawings are recognised with RapidOCR (`ocr.py`),
and every OCR line keeps its offsets, page, bounding box and confidence. Text-layer pages and
DOCX files are read exactly as before OCR existed.
"""

import re
import statistics
import xml.etree.ElementTree as ET  # input is pre-screened by read_xml_member
from dataclasses import dataclass, field
from math import floor
from typing import Any, Literal

import pymupdf

from app.services.resume import ocr
from app.services.resume.validation import (
    InvalidResumeError,
    ResumeKind,
    check_docx_archive,
    read_xml_member,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SPACES = re.compile("[ \t\u00a0]+")  # spaces, tabs and no-break spaces
# A page whose text layer has fewer non-space characters than this may need OCR.
IMAGE_PAGE_MAX_TEXT = 30
# Vector-text pages commonly contain hundreds of small drawing paths arranged on repeated
# baselines. Requiring both density and repeated rows avoids OCR on blank pages and ordinary
# diagrams while detecting outlined text, which has neither a text layer nor an image object.
VECTOR_TEXT_MIN_DRAWINGS = 80
VECTOR_TEXT_MIN_GLYPH_DRAWINGS = 60
VECTOR_TEXT_MIN_BASELINES = 3
VECTOR_TEXT_MIN_DRAWINGS_PER_BASELINE = 6
VECTOR_BASELINE_BIN_PT = 3.0
GLYPH_MIN_WIDTH_PT = 0.5
GLYPH_MAX_WIDTH_PT = 35.0
GLYPH_MIN_HEIGHT_PT = 2.0
GLYPH_MAX_HEIGHT_PT = 35.0
NO_TEXT = "Almost no text found. Scanned resumes need OCR; upload a text-based PDF or DOCX."
Method = Literal["text", "ocr", "mixed"]
PageMethod = Literal["text", "ocr", "none"]


class OcrQualityError(InvalidResumeError):
    """OCR ran but its result is not reliable enough to analyse."""


@dataclass(frozen=True)
class OcrSettings:
    enabled: bool = True
    dpi: int = 300
    max_side_px: int = 2000
    intra_op_threads: int = 2
    min_text_height_px: float = 12.0
    min_confidence: float = 0.80
    min_chars: int = 200
    max_low_confidence_share: float = 0.30
    line_low_confidence: float = ocr.LINE_LOW_CONFIDENCE

    @classmethod
    def from_settings(cls, settings: Any) -> "OcrSettings":
        return cls(
            enabled=settings.OCR_ENABLED,
            dpi=settings.OCR_DPI,
            max_side_px=settings.OCR_MAX_SIDE_PX,
            intra_op_threads=settings.OCR_INTRA_OP_THREADS,
            min_text_height_px=settings.OCR_MIN_TEXT_HEIGHT_PX,
            min_confidence=settings.OCR_MIN_CONFIDENCE,
            min_chars=settings.OCR_MIN_CHARS,
            max_low_confidence_share=settings.OCR_MAX_LOW_CONFIDENCE_SHARE,
        )


@dataclass(frozen=True)
class ResumeText:
    text: str
    pages: int  # PDF pages; for DOCX an estimate (about 500 words per page)
    method: Method = "text"
    ocr_pages: tuple[int, ...] = ()  # 1-based page numbers that were recognised by OCR
    ocr_confidence: float | None = None  # character-weighted mean over OCR lines
    ocr_lines: int = 0
    ocr_low_confidence_lines: int = 0
    # One entry per OCR line: offsets into `text`, page, bbox (PDF points), confidence.
    spans: list[dict[str, Any]] = field(default_factory=list)
    source_text_height_px: float | None = None  # median OCR line height in the scan's pixels
    # Per-page PDF source. `none` identifies a blank/non-text page skipped by OCR.
    page_methods: tuple[PageMethod, ...] = ()

    def extraction(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "page_methods": list(self.page_methods),
            "ocr_pages": list(self.ocr_pages),
            "ocr_confidence": None
            if self.ocr_confidence is None
            else round(self.ocr_confidence, 4),
            "ocr_lines": self.ocr_lines,
            "ocr_low_confidence_lines": self.ocr_low_confidence_lines,
            "line_low_confidence_threshold": ocr.LINE_LOW_CONFIDENCE if self.ocr_lines else None,
            "source_text_height_px": None
            if self.source_text_height_px is None
            else round(self.source_text_height_px, 1),
        }


def _assemble(
    entries: list[tuple[str, dict[str, Any] | None]],
) -> tuple[str, list[dict[str, Any]]]:
    """Join lines the same way for every source (spaces collapsed, runs of blank lines kept to
    one, trailing blanks dropped) while recording offsets of lines that carry metadata."""
    out: list[str] = []
    spans: list[dict[str, Any]] = []
    offset = 0
    for raw, meta in entries:
        line = _SPACES.sub(" ", raw).strip()
        if not (line or (out and out[-1])):
            continue
        if out:
            offset += 1  # the newline before this line
        if meta is not None and line:
            spans.append({"start": offset, "end": offset + len(line), **meta})
        out.append(line)
        offset += len(line)
    return "\n".join(out).strip(), spans


def _clean(lines: list[str]) -> str:
    return _assemble([(line, None) for line in lines])[0]


def _has_vector_text(page: "pymupdf.Page") -> bool:
    """Detect dense, repeated small vector paths characteristic of outlined text.

    A vector illustration can contain many paths, so path count alone is not enough. Outlined
    glyphs also have compact bounds and recur along several horizontal baselines.
    """
    drawings = page.get_drawings()
    if len(drawings) < VECTOR_TEXT_MIN_DRAWINGS:
        return False

    baseline_counts: dict[int, int] = {}
    glyph_count = 0
    for drawing in drawings:
        rect = drawing["rect"]
        if not (
            GLYPH_MIN_WIDTH_PT <= rect.width <= GLYPH_MAX_WIDTH_PT
            and GLYPH_MIN_HEIGHT_PT <= rect.height <= GLYPH_MAX_HEIGHT_PT
        ):
            continue
        glyph_count += 1
        baseline = floor(rect.y1 / VECTOR_BASELINE_BIN_PT + 0.5)
        baseline_counts[baseline] = baseline_counts.get(baseline, 0) + 1

    repeated_baselines = sum(
        count >= VECTOR_TEXT_MIN_DRAWINGS_PER_BASELINE for count in baseline_counts.values()
    )
    return (
        glyph_count >= VECTOR_TEXT_MIN_GLYPH_DRAWINGS
        and repeated_baselines >= VECTOR_TEXT_MIN_BASELINES
    )


def _needs_ocr(page: "pymupdf.Page", text: str) -> bool:
    if len("".join(text.split())) >= IMAGE_PAGE_MAX_TEXT:
        return False
    if page.get_images():  # type: ignore[no-untyped-call]
        return True
    return _has_vector_text(page)


def _document_method(page_methods: tuple[PageMethod, ...]) -> Method:
    sources = set(page_methods) - {"none"}
    if sources == {"ocr"}:
        return "ocr"
    if sources == {"text", "ocr"}:
        return "mixed"
    return "text"


def _pdf(data: bytes, max_pages: int, settings: OcrSettings | None) -> ResumeText:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")  # type: ignore[no-untyped-call]
    except Exception as exc:  # pymupdf raises several types for corrupt files
        raise InvalidResumeError("The file is not a readable PDF") from exc
    with doc:
        if doc.needs_pass:
            raise InvalidResumeError("The PDF is password protected")
        if doc.page_count > max_pages:
            raise InvalidResumeError(
                f"The PDF has {doc.page_count} pages; resumes are limited to {max_pages}"
            )
        entries: list[tuple[str, dict[str, Any] | None]] = []
        ocr_pages: list[int] = []
        page_methods: list[PageMethod] = []
        ocr_found: list[ocr.OcrLine] = []
        heights: list[float] = []  # OCR line heights in the scan's own pixels
        for page_no in range(doc.page_count):
            page = doc.load_page(page_no)  # type: ignore[no-untyped-call]
            layer = page.get_text("text")
            if settings is not None and settings.enabled and _needs_ocr(page, layer):
                image, scale = ocr.render(page, settings.dpi, settings.max_side_px)
                source_scale = ocr.source_px_per_pt(page)
                try:
                    boxes = ocr.recognise(image, scale, settings.intra_op_threads)
                except ocr.OcrEngineError as exc:
                    raise InvalidResumeError(
                        "Text recognition failed on this file; upload a text-based PDF or DOCX"
                    ) from exc
                lines = ocr.read_order(boxes, page.rect.width)
                ocr_pages.append(page_no + 1)
                page_methods.append("ocr")
                ocr_found.extend(lines)
                if source_scale is not None:
                    heights.extend((ln.bbox[3] - ln.bbox[1]) * source_scale for ln in lines)
                for line in lines:
                    meta = {
                        "page": page_no + 1,
                        "bbox": [round(v, 1) for v in line.bbox],
                        "confidence": round(line.confidence, 4),
                    }
                    entries.append((line.text, meta))
                entries.append(("", None))  # page break
            else:
                page_methods.append("text" if layer.strip() else "none")
                entries.extend((line, None) for line in layer.splitlines())
        text, spans = _assemble(entries)
        page_methods_tuple = tuple(page_methods)
        method = _document_method(page_methods_tuple)
        if not ocr_pages:
            return ResumeText(text, doc.page_count, method=method, page_methods=page_methods_tuple)
        height = statistics.median(heights) if heights else None
        return _gated(
            text,
            doc.page_count,
            method,
            ocr_pages,
            ocr_found,
            spans,
            settings,
            height,
            page_methods_tuple,
        )


def _gated(
    text: str,
    pages: int,
    method: Method,
    ocr_pages: list[int],
    lines: list[ocr.OcrLine],
    spans: list[dict[str, Any]],
    settings: OcrSettings | None,
    text_height_px: float | None = None,
    page_methods: tuple[PageMethod, ...] = (),
) -> ResumeText:
    """Refuse OCR output that is too short or too uncertain to analyse reliably."""
    if settings is None:  # only called after OCR ran, which needs settings
        raise RuntimeError("OCR quality gate called without OCR settings")
    chars = sum(len("".join(line.text.split())) for line in lines)
    weight = sum(len(line.text) for line in lines) or 1
    confidence = sum(line.confidence * len(line.text) for line in lines) / weight if lines else 0.0
    low = sum(1 for line in lines if line.confidence < settings.line_low_confidence)
    share = low / len(lines) if lines else 1.0
    if chars < settings.min_chars:
        raise OcrQualityError(
            f"The scan contains too little readable text ({chars} characters recognised; at "
            f"least {settings.min_chars} needed). Upload a text-based PDF or a clearer scan."
        )
    if text_height_px is not None and text_height_px < settings.min_text_height_px:
        raise OcrQualityError(
            f"The scan's text is too small or low-resolution to read reliably (lines about "
            f"{text_height_px:.0f} pixels tall; at least {settings.min_text_height_px:.0f} "
            "needed). Upload a text-based PDF or a higher-resolution scan."
        )
    if confidence < settings.min_confidence:
        raise OcrQualityError(
            f"The scan is too unclear to read reliably (recognition confidence {confidence:.2f}; "
            f"at least {settings.min_confidence:.2f} needed). Upload a text-based PDF or a "
            "clearer scan."
        )
    if share > settings.max_low_confidence_share:
        raise OcrQualityError(
            f"Too much of the scan is uncertain ({share:.0%} of lines below "
            f"{settings.line_low_confidence:.2f} confidence; at most "
            f"{settings.max_low_confidence_share:.0%} allowed). Upload a text-based PDF or a "
            "clearer scan."
        )
    return ResumeText(
        text,
        pages,
        method,
        tuple(ocr_pages),
        confidence,
        len(lines),
        low,
        spans,
        text_height_px,
        page_methods,
    )


def _docx(data: bytes, max_pages: int, max_unzipped: int) -> ResumeText:
    archive = check_docx_archive(data, max_unzipped)
    with archive:
        raw = read_xml_member(archive, "word/document.xml", max_unzipped)
    try:
        root = ET.fromstring(raw)  # noqa: S314 - DTDs refused in read_xml_member
    except ET.ParseError as exc:
        raise InvalidResumeError("The DOCX file is damaged") from exc
    lines = []
    for para in root.iter(f"{W}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W}tab":
                parts.append(" ")
            elif node.tag in (f"{W}br", f"{W}cr"):
                parts.append("\n")
        lines.extend("".join(parts).split("\n"))
    text = _clean(lines)
    pages = max(1, -(-len(text.split()) // 500))
    if pages > max_pages:
        raise InvalidResumeError(f"The document is about {pages} pages; the limit is {max_pages}")
    return ResumeText(text, pages)


def extract_text(
    data: bytes,
    kind: ResumeKind,
    max_pages: int,
    max_unzipped: int,
    ocr_settings: OcrSettings | None = None,
) -> ResumeText:
    """Without `ocr_settings` (or with OCR disabled), image pages contribute no text and a
    scanned resume fails with the "needs OCR" message, as before OCR existed."""
    if kind == "pdf":
        result = _pdf(data, max_pages, ocr_settings)
    else:
        result = _docx(data, max_pages, max_unzipped)
    if len(result.text) < 50:
        raise InvalidResumeError(NO_TEXT)
    return result
