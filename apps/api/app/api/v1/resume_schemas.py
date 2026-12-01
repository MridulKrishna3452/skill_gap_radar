"""Request and response models for resumes and job matching."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.api.v1.schemas import ORM

ResumeStatus = Literal["queued", "parsing", "parsed", "failed"]


class ResumeOut(ORM):
    id: uuid.UUID
    filename: str
    kind: Literal["pdf", "docx"]
    size_bytes: int
    status: ResumeStatus
    error: str | None
    uploaded_at: datetime
    parsed_at: datetime | None
    ats_score: int | None = Field(description="0-100, from the rule-based checks only")


class ResumeUploadOut(BaseModel):
    resume: ResumeOut
    created: bool = Field(description="False when this exact file was already uploaded")
    queued: bool


class SectionOut(BaseModel):
    name: str = Field(description="Canonical name: summary, education, experience, projects, …")
    heading: str | None
    start: int = Field(description="Character offset into `text`")
    end: int


class EvidenceOut(BaseModel):
    section: str
    start: int
    end: int
    text: str


class ResumeSkillOut(BaseModel):
    slug: str
    name: str
    implied: bool = Field(description="Only a narrower skill was found (e.g. PostgreSQL → SQL)")
    sections: list[str]
    evidence: list[EvidenceOut]


class CheckOut(BaseModel):
    id: str
    category: str
    passed: bool
    weight: int
    message: str
    advice: str | None


class FeedbackItemOut(BaseModel):
    area: str
    suggestion: str


class FeedbackOut(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = Field(
        description="When unavailable: not_configured, api_error, timeout, refused, "
        "invalid_response"
    )
    model: str | None
    summary: str | None
    strengths: list[str]
    improvements: list[FeedbackItemOut]


class ExtractionOut(BaseModel):
    method: Literal["text", "ocr", "mixed"] = Field(
        description="text: read from the PDF/DOCX text layer; ocr: every page read by OCR; "
        "mixed: some pages read by OCR"
    )
    ocr_pages: list[int] = Field(description="1-based pages read by OCR")
    ocr_confidence: float | None = Field(
        description="Character-weighted mean recognition confidence of the OCR lines (0-1)"
    )
    ocr_lines: int
    ocr_low_confidence_lines: int
    line_low_confidence_threshold: float | None = Field(
        description="An OCR line scoring below this counts as low-confidence (0.70)"
    )


class OcrLineOut(BaseModel):
    start: int = Field(description="Character offset into `text`")
    end: int
    page: int
    bbox: list[float] = Field(description="[x0, y0, x1, y1] on the page, in PDF points")
    confidence: float


class ResumeDetail(ResumeOut):
    analyzer_version: str | None
    page_count: int | None
    text: str | None = Field(description="Extracted text; offsets below point into it")
    sections: list[SectionOut] | None
    contact_flags: dict[str, bool] | None = Field(
        description="Which contact details were found (the values are not repeated here)"
    )
    skills: list[ResumeSkillOut] | None
    ats_checks: list[CheckOut] | None
    feedback: FeedbackOut | None
    extraction: ExtractionOut | None = Field(
        description="How the text was obtained; OCR-derived text is flagged here"
    )
    ocr_lines: list[OcrLineOut] | None = Field(
        description="One entry per OCR line (null for text-layer documents)"
    )


class ConfirmSkill(BaseModel):
    skill: str = Field(max_length=80, examples=["python"])
    proficiency: int = Field(ge=1, le=5, examples=[3])


class ConfirmSkillsIn(BaseModel):
    skills: list[ConfirmSkill] = Field(min_length=1, max_length=200)


class ConfirmSkillsOut(BaseModel):
    added: int
    updated: int


class PostingSummary(BaseModel):
    id: int
    title: str
    company: str | None
    location: str | None
    posted_at: datetime
    url: str | None


class MatchSkill(BaseModel):
    slug: str
    name: str
    requirement: str


class MatchExplanation(BaseModel):
    score: float = Field(description="0-1, the weighted sum of the components")
    components: dict[str, float] = Field(
        description="semantic, skills, seniority and location, each 0-1 "
        "(Candidate B weights 0.60 / 0.20 / 0.10 / 0.10)"
    )
    matched_skills: list[MatchSkill]
    missing_skills: list[MatchSkill] = Field(description="Required skills first")
    reasons: list[str]


class MatchItem(MatchExplanation):
    rank: int
    posting: PostingSummary


class MatchesOut(BaseModel):
    resume_id: uuid.UUID
    candidates_considered: int = Field(description="Postings retrieved by similarity, re-ranked")
    window_start: date | None
    items: list[MatchItem]


class SingleMatchOut(MatchExplanation):
    resume_id: uuid.UUID
    posting: PostingSummary


def detail(resume: Any) -> dict[str, Any]:
    return {
        "id": resume.id,
        "filename": resume.filename,
        "kind": resume.kind,
        "size_bytes": resume.size_bytes,
        "status": resume.status,
        "error": resume.error,
        "uploaded_at": resume.uploaded_at,
        "parsed_at": resume.parsed_at,
        "ats_score": resume.ats_score,
        "analyzer_version": resume.analyzer_version,
        "page_count": resume.page_count,
        "text": resume.text,
        "sections": resume.sections,
        "contact_flags": resume.contact_flags,
        "skills": None
        if resume.skills is None
        else [{k: v for k, v in s.items() if k != "skill_id"} for s in resume.skills],
        "ats_checks": resume.ats_checks,
        "feedback": resume.feedback,
        "extraction": resume.extraction,
        "ocr_lines": resume.ocr_spans,
    }
