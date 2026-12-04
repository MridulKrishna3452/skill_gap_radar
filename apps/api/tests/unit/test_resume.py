"""Resume analysis: upload validation, text extraction, sections, contacts, ATS rules,
skills with evidence, and LLM feedback (with a fake client)."""

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.extraction.extractor import SkillExtractor
from app.services.extraction.taxonomy import specs_from_seed
from app.services.resume import feedback
from app.services.resume.analysis import analyse
from app.services.resume.ats import run_checks
from app.services.resume.contacts import detect, mask
from app.services.resume.sections import heading_name, segment
from app.services.resume.text import extract_text
from app.services.resume.validation import (
    InvalidResumeError,
    ResumeTooLargeError,
    check_upload,
)
from tests.pdfs import make_pdf
from tests.resumes import docx_bytes, student_docx, student_pdf, zip_bomb_docx

MB = 1024 * 1024
LIMITS = {"max_pages": 6, "max_unzipped": 20 * MB}


@pytest.fixture(scope="module")
def extractor() -> SkillExtractor:
    return SkillExtractor(specs_from_seed())


# ---- upload validation (API process) ---------------------------------------------------


def test_valid_uploads_pass() -> None:
    assert check_upload(student_pdf(), "cv.pdf", 5 * MB).kind == "pdf"
    assert check_upload(student_docx(), "CV.DOCX", 5 * MB).kind == "docx"


@pytest.mark.parametrize(
    ("data", "name", "error"),
    [
        (b"x" * (5 * MB + 1), "cv.pdf", ResumeTooLargeError),
        (b"", "cv.pdf", InvalidResumeError),
        (b"%PDF-1.7 hello", "cv.txt", InvalidResumeError),  # unsupported extension
        (b"MZ\x90\x00 this is an executable", "cv.pdf", InvalidResumeError),  # renamed .exe
        (b"%PDF-1.7 not a docx", "cv.docx", InvalidResumeError),  # signature mismatch
        (b"PK\x03\x04 a zip, not a pdf", "cv.pdf", InvalidResumeError),
    ],
    ids=["oversized", "empty", "txt", "renamed-exe", "pdf-as-docx", "zip-as-pdf"],
)
def test_bad_uploads_are_rejected(data: bytes, name: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        check_upload(data, name, 5 * MB)


def test_filename_is_stripped_of_directories() -> None:
    assert check_upload(student_pdf(), "../../etc/cv.pdf", 5 * MB).filename == "cv.pdf"


# ---- text extraction (worker) ------------------------------------------------------------


def test_zip_bomb_docx_is_rejected_before_decompression() -> None:
    bomb = zip_bomb_docx(50 * MB)
    assert len(bomb) < 200_000  # tiny on disk
    with pytest.raises(InvalidResumeError, match="expands"):
        extract_text(bomb, "docx", **LIMITS)


def test_docx_with_doctype_is_rejected() -> None:
    evil = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>&lol;</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(InvalidResumeError, match="forbidden"):
        extract_text(docx_bytes([], document_xml=evil), "docx", **LIMITS)


def test_zip_that_is_not_a_word_document() -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(InvalidResumeError, match="not a Word document"):
        extract_text(buf.getvalue(), "docx", **LIMITS)


def test_page_limit_and_scanned_pdfs() -> None:
    long_pdf = make_pdf([("A line of resume text that repeats.", 10, False)] * 400)
    with pytest.raises(InvalidResumeError, match="pages"):
        extract_text(long_pdf, "pdf", max_pages=2, max_unzipped=MB)
    with pytest.raises(InvalidResumeError, match="OCR"):
        extract_text(make_pdf([("Hi", 10, False)]), "pdf", **LIMITS)
    with pytest.raises(InvalidResumeError, match="readable"):
        extract_text(b"%PDF-1.7 garbage", "pdf", **LIMITS)


def test_docx_text_matches_pdf_text_structure() -> None:
    pdf = extract_text(student_pdf(), "pdf", **LIMITS).text
    docx = extract_text(student_docx(), "docx", **LIMITS).text
    for line in ("TECHNICAL SKILLS", "Spark job that deduplicates 500k records"):
        assert line in pdf and line in docx


# ---- sections and contacts -------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("WORK EXPERIENCE", "experience"),
        ("Technical Skills:", "skills"),
        ("Projects", "projects"),
        ("Awards & Achievements", "achievements"),
        ("Education", "education"),
        ("I have experience in Python", None),  # a sentence, not a heading
        ("Skills I learned at my internship with a large company", None),
    ],
)
def test_heading_detection(line: str, name: str | None) -> None:
    assert heading_name(line) == name


def test_sections_have_exact_offsets() -> None:
    text = "Asha\nasha@x.test\nSKILLS\nPython, SQL\nEDUCATION\nB.Tech 2026"
    sections = segment(text)
    assert [(s.name, s.heading) for s in sections] == [
        ("header", None),
        ("skills", "SKILLS"),
        ("education", "EDUCATION"),
    ]
    assert sections[1].text(text) == "Python, SQL\n"
    assert sections[2].text(text) == "B.Tech 2026"


def test_contacts_are_detected_and_masked() -> None:
    text = "Asha | asha@x.test | +91 98765 43210 | linkedin.com/in/asha\nGraduating 2019 - 2023"
    c = detect(text)
    assert (c.email, c.phone, c.linkedin, c.github) == (True, True, True, False)
    masked = mask(text, c.spans)
    for value in ("asha@x.test", "98765", "linkedin.com/in/asha"):
        assert value not in masked
    assert "2019 - 2023" in masked  # a year range is not a phone number


# ---- ATS rules (deterministic) ---------------------------------------------------------


def test_ats_score_is_the_weighted_share_of_passed_checks() -> None:
    text = "Asha\nSKILLS\nPython\nEDUCATION\nB.Tech"
    checks, score = run_checks(text, segment(text), detect(text), pages=1)
    passed = {c.id for c in checks if c.passed}
    # Only Education (15) and Skills (15) pass, out of 100 points.
    assert passed == {"section_education", "section_skills"}
    assert score == 30
    failed = [c for c in checks if not c.passed]
    assert all(c.advice for c in failed)


def test_full_analysis_of_a_generated_resume(extractor: SkillExtractor) -> None:
    a = analyse(student_pdf(), "pdf", extractor, **LIMITS)
    assert a.ats_score == 100
    assert {"python", "sql", "postgresql", "spark", "airflow", "docker", "git"} <= set(
        a.direct_skill_slugs
    )
    for skill in a.skills:
        for ev in skill.evidence:
            assert a.text[ev["start"] : ev["end"]] == ev["text"]  # offsets are exact
    # Skills are never taken from the header (name, contact line) or hobbies.
    assert all(ev["section"] not in ("header", "interests") for s in a.skills for ev in s.evidence)
    same = analyse(student_pdf(), "pdf", extractor, **LIMITS)
    assert (same.ats_score, same.direct_skill_slugs) == (a.ats_score, a.direct_skill_slugs)


# ---- LLM feedback ------------------------------------------------------------------------


SETTINGS = Settings(ENV="test", ANTHROPIC_API_KEY=SecretStr("test-key"))
INPUT = feedback.FeedbackInput(
    sections=["summary", "skills", "experience"],
    skills=["python", "sql"],
    checks=[{"id": "contact_email", "passed": True, "message": "Email address found"}],
    target_role="Data Engineer",
    role_top_skills=["python", "spark"],
    missing_role_skills=["spark"],
)


class FakeClient:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result, self.error, self.calls = result, error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


def _reply(payload: Any, stop: str = "end_turn") -> SimpleNamespace:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        model="claude-sonnet-5",
        stop_reason=stop,
        content=[SimpleNamespace(type="text", text=text)],
    )


GOOD = {
    "summary": "Clear structure with relevant data skills.",
    "strengths": ["Python and SQL are listed with evidence"] * 9,
    "improvements": [{"area": "Skills", "suggestion": "Add Spark if you have used it."}],
}


async def test_feedback_ok_and_grounded_request() -> None:
    client = FakeClient(_reply(GOOD))
    result = await feedback.generate(client, SETTINGS, INPUT)
    assert result.status == "ok" and result.model == "claude-sonnet-5"
    assert len(result.strengths) == feedback.MAX_ITEMS  # truncated
    call = client.calls[0]
    assert call["model"] == "claude-sonnet-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["fallbacks"] == "default" and feedback.FALLBACK_BETA in call["betas"]
    prompt = call["messages"][0]["content"]
    assert "spark" in prompt and "Data Engineer" in prompt


def test_feedback_prompt_never_contains_resume_text_or_contacts() -> None:
    a = analyse(student_pdf(), "pdf", SkillExtractor(specs_from_seed()), **LIMITS)
    prompt = feedback.FeedbackInput(
        sections=[s.name for s in a.sections],
        skills=a.direct_skill_slugs,
        checks=[c.as_dict() for c in a.checks],
    ).as_prompt()
    for private in ("asha@example.test", "98765", "Asha Example", "Example Institute"):
        assert private not in prompt


@pytest.mark.parametrize(
    ("client", "reason"),
    [
        (None, "not_configured"),
        (FakeClient(_reply(GOOD, stop="refusal")), "refused"),
        (FakeClient(_reply("not json at all")), "invalid_response"),
        (FakeClient(_reply({"summary": "x"})), "invalid_response"),
    ],
)
async def test_feedback_degrades_gracefully(client: Any, reason: str) -> None:
    result = await feedback.generate(client, SETTINGS, INPUT)
    assert result.status == "unavailable" and result.reason == reason
    assert result.improvements == [] and result.summary is None


async def test_feedback_api_failures() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    timeout = await feedback.generate(
        FakeClient(error=anthropic.APITimeoutError(request=request)), SETTINGS, INPUT
    )
    assert (timeout.status, timeout.reason) == ("unavailable", "timeout")
    down = await feedback.generate(
        FakeClient(error=anthropic.APIConnectionError(request=request)), SETTINGS, INPUT
    )
    assert (down.status, down.reason) == ("unavailable", "api_error")
    server = anthropic.InternalServerError(
        "boom", response=httpx2.Response(500, request=request), body=None
    )
    failed = await feedback.generate(FakeClient(error=server), SETTINGS, INPUT)
    assert (failed.status, failed.reason) == ("unavailable", "api_error")


def test_no_key_means_no_client() -> None:
    assert feedback.make_client(Settings(ENV="test", ANTHROPIC_API_KEY=SecretStr(""))) is None
    assert (
        feedback.make_client(
            Settings(
                ENV="test",
                ANTHROPIC_API_KEY=SecretStr(""),
                COWORK_AI_MOCK_SCENARIO="multiple",
            )
        )
        is None
    )
    assert feedback.make_client(SETTINGS) is not None


def test_headings_and_contacts_as_ocr_writes_them() -> None:
    # Found on real scanned resumes: missing spaces in headings and between contact values.
    assert heading_name("TECHNICALSKILLS") == "skills"
    assert heading_name("ACHIEVEMENTS & CERTIFICATIONS") == "certifications"
    assert heading_name("LEADERSHIP & ACHIEVEMENTS") == "achievements"
    merged = detect("+91-9876543210asha99@example.testLinkedInGitHub")
    assert merged.phone and merged.email
    assert not detect("B.Tech 2019 - 2023, 2M rows, CGPA 8.4").phone
