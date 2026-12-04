"""OCR for image-based PDFs: detection, recognition with exact offsets and page boxes, the
quality gate, reading order, engine failures, and that text PDFs and DOCX are unchanged.

These tests run the real RapidOCR models (bundled with the package; no network)."""

import sys
from functools import cache
from types import SimpleNamespace
from typing import Any

import numpy as np
import pymupdf
import pytest

from app.services.extraction.extractor import SkillExtractor
from app.services.extraction.taxonomy import specs_from_seed
from app.services.resume import ocr
from app.services.resume.analysis import analyse
from app.services.resume.text import (
    NO_TEXT,
    VECTOR_TEXT_MIN_DRAWINGS,
    OcrQualityError,
    OcrSettings,
    _assemble,
    _gated,
    _has_vector_text,
    extract_text,
)
from app.services.resume.validation import InvalidResumeError
from tests.resumes import (
    dense_vector_art_pdf,
    mixed_student_pdf,
    scanned_student_pdf,
    student_docx,
    student_pdf,
    vector_text_resume_pdf,
)

LIMITS: dict[str, Any] = {"max_pages": 6, "max_unzipped": 1 << 24}
OCR = OcrSettings()


def test_onnx_session_threads_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeRapidOCR:
        params: dict[str, Any] | None = None

        def __init__(self, *, params: dict[str, Any]) -> None:
            FakeRapidOCR.params = params

        def __call__(self, _image: np.ndarray) -> Any:
            return SimpleNamespace(boxes=[], txts=[], scores=[])

    monkeypatch.setitem(sys.modules, "rapidocr", SimpleNamespace(RapidOCR=FakeRapidOCR))
    monkeypatch.setattr(ocr, "_engine", None)
    monkeypatch.setattr(ocr, "_engine_threads", None)

    assert ocr.recognise(np.zeros((1, 1, 3), dtype=np.uint8), 1.0, 3) == []
    assert FakeRapidOCR.params is not None
    assert FakeRapidOCR.params["EngineConfig.onnxruntime.intra_op_num_threads"] == 3
    assert FakeRapidOCR.params["EngineConfig.onnxruntime.inter_op_num_threads"] == 1


@cache
def scan() -> bytes:
    return scanned_student_pdf(200)


@cache
def scan_result() -> Any:
    return extract_text(scan(), "pdf", **LIMITS, ocr_settings=OCR)


@cache
def mixed_result() -> Any:
    return extract_text(mixed_student_pdf(), "pdf", **LIMITS, ocr_settings=OCR)


# ---- text PDFs and DOCX are unchanged -------------------------------------------------


def test_text_pdfs_never_run_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any) -> Any:
        raise AssertionError("OCR ran on a text PDF")

    monkeypatch.setattr(ocr, "recognise", boom)
    pdf = student_pdf()
    with_ocr = extract_text(pdf, "pdf", **LIMITS, ocr_settings=OCR)
    without = extract_text(pdf, "pdf", **LIMITS)
    assert with_ocr.text == without.text
    assert with_ocr.method == "text" and with_ocr.spans == [] and with_ocr.ocr_confidence is None
    assert with_ocr.page_methods == ("text",)
    assert with_ocr.extraction()["page_methods"] == ["text"]


def test_docx_is_unchanged_by_ocr_settings() -> None:
    data = student_docx()
    assert extract_text(data, "docx", **LIMITS, ocr_settings=OCR) == extract_text(
        data, "docx", **LIMITS
    )


def _legacy_clean(lines: list[str]) -> str:
    """The text assembly used before OCR existed, kept to prove nothing changed."""
    import re

    spaces = re.compile("[ \t\u00a0]+")
    out: list[str] = []
    for line in lines:
        line = spaces.sub(" ", line).strip()
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


@pytest.mark.parametrize(
    "lines",
    [
        ["a", "", "", "b  c", "\t", "d\u00a0e", ""],
        ["", "", "x"],
        ["only"],
        ["  lead", "trail  ", "", "", ""],
        [],
    ],
)
def test_assembly_matches_the_pre_ocr_algorithm(lines: list[str]) -> None:
    assert _assemble([(line, None) for line in lines])[0] == _legacy_clean(lines)


# ---- scanned PDFs ----------------------------------------------------------------------


def test_scanned_pdf_is_detected_and_read() -> None:
    r = scan_result()
    assert r.method == "ocr" and r.ocr_pages == (1,)
    assert r.page_methods == ("ocr",)
    assert r.ocr_confidence is not None and r.ocr_confidence >= 0.9
    for line in (
        "TECHNICAL SKILLS",
        "Python, SQL, PostgreSQL, Apache Spark, Airflow, Docker, Git",
        "B.Tech Computer Science, Example Institute of Technology, 2026, CGPA 8.4",
    ):
        assert line in r.text.splitlines()
    e = r.extraction()
    assert e["line_low_confidence_threshold"] == 0.70
    assert e["source_text_height_px"] >= OCR.min_text_height_px


def test_ocr_spans_have_exact_offsets_and_page_boxes() -> None:
    r = scan_result()
    assert len(r.spans) == r.ocr_lines
    for s in r.spans:
        segment = r.text[s["start"] : s["end"]]
        assert segment and segment == segment.strip() and "\n" not in segment
        x0, y0, x1, y1 = s["bbox"]
        assert 0 <= x0 < x1 <= 595 and 0 <= y0 < y1 <= 842  # inside the A4 page, in points
        assert s["page"] == 1 and 0 <= s["confidence"] <= 1
    starts = [s["start"] for s in r.spans]
    assert starts == sorted(starts)


def test_scanned_resume_is_analysed_end_to_end() -> None:
    a = analyse(scan(), "pdf", SkillExtractor(specs_from_seed()), **LIMITS, ocr_settings=OCR)
    assert a.source.method == "ocr"
    assert {"python", "sql", "postgresql", "spark", "airflow", "docker", "git"} <= set(
        a.direct_skill_slugs
    )
    assert [s.name for s in a.sections][:3] == ["header", "summary", "skills"]
    for skill in a.skills:
        for ev in skill.evidence:
            assert a.text[ev["start"] : ev["end"]] == ev["text"]
    assert a.ats_score >= 80


def test_mixed_pdf_only_recognises_image_pages() -> None:
    r = mixed_result()
    assert r.method == "mixed" and r.ocr_pages == (2,)
    assert r.page_methods == ("text", "ocr")
    assert r.extraction()["page_methods"] == ["text", "ocr"]
    assert all(s["page"] == 2 for s in r.spans)
    text_layer = extract_text(mixed_student_pdf(), "pdf", **LIMITS).text  # page 1 only
    assert r.text.startswith(text_layer)
    assert "EDUCATION" in r.text[len(text_layer) :]  # from the scanned page


def test_blank_page_is_recorded_without_making_ocr_document_mixed() -> None:
    output = pymupdf.open()
    output.new_page()  # genuinely blank page
    with pymupdf.open(stream=scan(), filetype="pdf") as scanned:
        output.insert_pdf(scanned)
    data = output.tobytes()
    output.close()

    result = extract_text(data, "pdf", **LIMITS, ocr_settings=OCR)
    assert result.method == "ocr"
    assert result.page_methods == ("none", "ocr")
    assert result.ocr_pages == (2,)


def test_vector_text_without_text_layer_or_images_is_ocrd_and_analysed() -> None:
    data = vector_text_resume_pdf()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        assert page.get_text("text") == ""
        assert page.get_images() == []
        assert len(page.get_drawings()) >= 80

    result = analyse(
        data,
        "pdf",
        SkillExtractor(specs_from_seed()),
        **LIMITS,
        ocr_settings=OCR,
    )
    assert result.source.method == "ocr"
    assert result.source.page_methods == ("ocr",)
    assert result.source.ocr_pages == (1,)
    assert len(result.text) >= 200 and "PYTHON" in result.text.upper()
    assert {"summary", "skills", "experience", "projects", "education"} <= {
        section.name for section in result.sections
    }
    assert len(result.skills) >= 6
    assert len(result.source.spans) >= 10
    assert all(
        result.text[evidence["start"] : evidence["end"]] == evidence["text"]
        for skill in result.skills
        for evidence in skill.evidence
    )
    assert all(span["page"] == 1 for span in result.source.spans)


@pytest.mark.parametrize("vector_graphics", [False, True], ids=["blank", "non-text-vector"])
def test_blank_and_non_text_vector_pages_do_not_run_ocr(
    monkeypatch: pytest.MonkeyPatch, vector_graphics: bool
) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    if vector_graphics:
        page.draw_rect(pymupdf.Rect(80, 80, 220, 200), color=(0, 0, 0))
        page.draw_line((80, 200), (220, 80), color=(0, 0, 0))
        page.draw_circle((300, 140), 40, color=(0, 0, 0))
    data = doc.tobytes()
    doc.close()

    def unexpected_ocr(*_: Any) -> Any:
        raise AssertionError("OCR should not run on blank or sparse vector artwork")

    monkeypatch.setattr(ocr, "recognise", unexpected_ocr)
    with pytest.raises(InvalidResumeError, match="Almost no text found"):
        extract_text(data, "pdf", **LIMITS, ocr_settings=OCR)


def test_dense_vector_art_without_repeated_text_baselines_does_not_run_ocr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = dense_vector_art_pdf()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        assert page.get_text("text") == ""
        assert page.get_images() == []
        assert len(page.get_drawings()) >= VECTOR_TEXT_MIN_DRAWINGS
        assert not _has_vector_text(page)

    def unexpected_ocr(*_: Any) -> Any:
        raise AssertionError("OCR should not run on dense non-text vector artwork")

    monkeypatch.setattr(ocr, "recognise", unexpected_ocr)
    with pytest.raises(InvalidResumeError, match="Almost no text found"):
        extract_text(data, "pdf", **LIMITS, ocr_settings=OCR)


# ---- poor quality and failures -----------------------------------------------------------


def test_low_resolution_scan_is_refused() -> None:
    with pytest.raises(OcrQualityError, match="too small or low-resolution"):
        extract_text(scanned_student_pdf(40), "pdf", **LIMITS, ocr_settings=OCR)


def test_blurred_noisy_scan_is_refused() -> None:
    with pytest.raises(OcrQualityError, match=r"too little readable text|too unclear|uncertain"):
        extract_text(scanned_student_pdf(60, blur=2, noise=60), "pdf", **LIMITS, ocr_settings=OCR)


def test_refused_scans_yield_no_analysis() -> None:
    with pytest.raises(OcrQualityError):
        analyse(
            scanned_student_pdf(40),
            "pdf",
            SkillExtractor(specs_from_seed()),
            **LIMITS,
            ocr_settings=OCR,
        )


def test_engine_failure_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any) -> Any:
        raise ocr.OcrEngineError("RuntimeException")

    monkeypatch.setattr(ocr, "recognise", fail)
    with pytest.raises(InvalidResumeError, match="Text recognition failed"):
        extract_text(scan(), "pdf", **LIMITS, ocr_settings=OCR)


def test_empty_recognition_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "recognise", lambda *_: [])
    with pytest.raises(OcrQualityError, match="too little readable text"):
        extract_text(scan(), "pdf", **LIMITS, ocr_settings=OCR)


def test_ocr_disabled_keeps_the_old_message() -> None:
    off = OcrSettings(enabled=False)
    with pytest.raises(InvalidResumeError, match="Scanned resumes need OCR") as info:
        extract_text(scan(), "pdf", **LIMITS, ocr_settings=off)
    assert info.value.message == NO_TEXT
    with pytest.raises(InvalidResumeError, match="Scanned resumes need OCR"):
        extract_text(scan(), "pdf", **LIMITS)  # no OCR settings at all


# ---- the quality gate, with exact thresholds -------------------------------------------


def _lines(
    scores: list[float], text: str = "a reasonably long OCR line of text"
) -> list[ocr.OcrLine]:
    return [ocr.OcrLine(text, s, (10.0, 10.0, 100.0, 20.0)) for s in scores]


def _gate(lines: list[ocr.OcrLine], height: float | None = 20.0) -> Any:
    return _gated("x" * 300, 1, "ocr", [1], lines, [], OCR, height)


def test_gate_thresholds() -> None:
    assert _gate(_lines([0.80] * 10)).ocr_confidence == pytest.approx(0.80)  # at the threshold
    with pytest.raises(OcrQualityError, match="too unclear"):
        _gate(_lines([0.79] * 10))
    # 3 of 10 lines below 0.70 (30 %) passes; 4 of 10 fails, though the mean is high.
    assert _gate(_lines([0.69] * 3 + [1.0] * 7)).ocr_low_confidence_lines == 3
    with pytest.raises(OcrQualityError, match="uncertain"):
        _gate(_lines([0.69] * 4 + [1.0] * 6))
    with pytest.raises(OcrQualityError, match="too little readable text"):
        _gate(_lines([0.99] * 2, text="short"))  # 10 characters < 200
    with pytest.raises(OcrQualityError, match="too small"):
        _gate(_lines([0.99] * 10), height=11.9)
    assert _gate(_lines([0.99] * 10), height=None).ocr_lines == 10  # no source image size


# ---- reading order -------------------------------------------------------------------------


def _box(x0: float, y0: float, x1: float, text: str, h: float = 10) -> ocr.OcrBox:
    return ocr.OcrBox(x0, y0, x1, y0 + h, text, 0.99)


def test_rows_join_same_line_boxes_and_keep_right_aligned_dates() -> None:
    boxes = [
        _box(50, 100, 300, "Data Engineering Intern, Example Corp"),
        _box(480, 101, 545, "Jun 2025"),
        _box(50, 120, 400, "Built pipelines in Python and Spark for reports"),
        _box(50, 140, 300, "Teaching Assistant, Example Institute"),
        _box(480, 141, 545, "Jan 2024"),
    ] + [
        _box(50, 160 + 20 * i, 420, f"Another full width achievement line number {i}")
        for i in range(8)
    ]
    lines = ocr.read_order(boxes, 595)
    assert lines[0].text == "Data Engineering Intern, Example Corp Jun 2025"
    assert lines[2].text == "Teaching Assistant, Example Institute Jan 2024"


def test_headings_sharing_a_row_stay_separate_lines() -> None:
    # Found on real resumes: a side heading next to its content, and a heading with dates.
    boxes = [
        _box(40, 100, 110, "SKILLS"),
        _box(140, 100, 520, "Programming Languages: Python, Java, C++"),
        _box(40, 140, 140, "Experience"),
        _box(460, 141, 560, "Jun 2025 - Aug 2025"),
    ]
    assert [ln.text for ln in ocr.read_order(boxes, 595)] == [
        "SKILLS",
        "Programming Languages: Python, Java, C++",
        "Experience",
        "Jun 2025 - Aug 2025",
    ]


def test_two_column_pages_are_read_column_by_column() -> None:
    header = [_box(50, 40, 545, "Asha Example - Data Engineer - asha@example.test")]
    left = [
        _box(40, 100 + 20 * i, 280, f"Left column experience line {i} with detail")
        for i in range(8)
    ]
    right = [
        _box(320, 100 + 20 * i, 560, f"Right column skills line {i} with detail") for i in range(8)
    ]
    lines = [ln.text for ln in ocr.read_order(header + left + right, 595)]
    assert lines[0].startswith("Asha Example")
    assert lines[1:9] == [b.text for b in left] and lines[9:] == [b.text for b in right]


def test_render_caps_the_longer_side() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=3000, height=3000)
    image, scale = ocr.render(page, 300, 2000)
    assert max(image.shape[:2]) <= 2000 and image.shape[2] == 3
    assert scale == pytest.approx(3000 / image.shape[1])
