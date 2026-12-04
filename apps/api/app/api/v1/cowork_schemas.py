"""Schemas for Cowork session analysis and consent; all source text is owner-private."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CoworkSessionCreate(BaseModel):
    resume_id: uuid.UUID
    job_posting_id: int = Field(gt=0)


class CoworkSessionCreated(BaseModel):
    id: uuid.UUID
    resume_id: uuid.UUID
    job_posting_id: int | None
    status: Literal["queued", "processing", "succeeded", "failed"]
    current_version_id: uuid.UUID | None

    model_config = ConfigDict(from_attributes=True)


class CoworkSessionListItem(CoworkSessionCreated):
    job_snapshot: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CoworkVersionOut(BaseModel):
    id: uuid.UUID
    revision: int
    parent_version_id: uuid.UUID | None
    text: str
    text_hash: str
    actor_id: uuid.UUID | None
    change_summary: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CoworkSuggestionActionIn(BaseModel):
    expected_version_id: uuid.UUID


class CoworkSuggestionEditIn(CoworkSuggestionActionIn):
    suggested_replacement: str = Field(min_length=1, max_length=5000)


class CoworkUndoIn(CoworkSuggestionActionIn):
    target_version_id: uuid.UUID


class CoworkPdfExportIn(BaseModel):
    version_id: uuid.UUID


class CoworkSuggestionActionOut(BaseModel):
    status: Literal["accepted", "rejected", "edited"]
    version: CoworkVersionOut | None = None


class CoworkDiffHunk(BaseModel):
    kind: Literal["insert", "delete", "replace"]
    before_start: int
    before_end: int
    after_start: int
    after_end: int
    before_text: str
    after_text: str


class CoworkDiffOut(BaseModel):
    from_version_id: uuid.UUID
    to_version_id: uuid.UUID
    hunks: list[CoworkDiffHunk]


class CoworkRequirementOut(BaseModel):
    id: uuid.UUID
    key: str
    label: str
    importance: Literal["required", "nice_to_have", "unspecified"]
    fit: Literal["supported", "related", "missing"]
    source_field: str | None
    source_excerpt: str | None
    source_start: int | None
    source_end: int | None
    source_hash: str
    extractor_version: str | None
    explanation: str
    importance_weight: float
    eligible_for_score: bool
    resume_evidence: list["CoworkRequirementEvidenceOut"]

    model_config = ConfigDict(from_attributes=True)


class CoworkRequirementEvidenceOut(BaseModel):
    version_id: uuid.UUID
    start: int
    end: int
    quote: str
    anchor_hash: str
    color: Literal["green", "yellow"]
    page_refs: list[dict[str, Any]]


class CoworkMatchScoreOut(BaseModel):
    score: float | None
    reason: Literal["insufficient_requirements", "no_resume_evidence"] | None
    requirements_evaluated: int
    supported_count: int
    related_count: int
    missing_count: int
    formula: str


class CoworkAnnotationOut(BaseModel):
    id: uuid.UUID
    version_id: uuid.UUID
    requirement_id: uuid.UUID
    color: Literal["green", "yellow", "red"]
    start: int | None = Field(ge=0, description="Half-open Python Unicode code-point offset")
    end: int | None = Field(gt=0)
    quote: str | None
    anchor_hash: str | None
    reason: str
    evidence_strength: Literal["strong", "partial", "none"]
    page_refs: list[dict[str, Any]]

    model_config = ConfigDict(from_attributes=True)


class CoworkSessionDetail(BaseModel):
    id: uuid.UUID
    resume_id: uuid.UUID
    job_posting_id: int | None
    job: dict[str, Any]
    status: Literal["queued", "processing", "succeeded", "failed"]
    error_code: str | None
    ai_status: Literal[
        "idle", "queued", "processing", "succeeded", "unavailable", "failed", "revoked"
    ]
    ai_error_code: str | None
    current_version: CoworkVersionOut | None
    requirements: list[CoworkRequirementOut]
    match_score: CoworkMatchScoreOut
    annotations: list[CoworkAnnotationOut]
    suggestions: list["CoworkSuggestionOut"]
    anthropic_consent: bool
    consent_policy_version: str
    created_at: datetime
    updated_at: datetime


class CoworkSuggestionOut(BaseModel):
    id: uuid.UUID
    base_version_id: uuid.UUID
    kind: Literal["rewrite", "clarification", "gap"]
    start: int | None
    end: int | None
    original_text: str | None
    anchor_hash: str | None
    suggested_replacement: str | None
    reason: str
    evidence_strength: Literal["strong", "partial", "none"]
    status: Literal["pending", "accepted", "rejected", "edited", "stale"]
    requirement: CoworkRequirementOut | None
    evidence: list[dict[str, Any]]

    model_config = ConfigDict(from_attributes=True)


class CoworkSuggestionRequestOut(BaseModel):
    ai_status: Literal["queued", "unavailable"]
    message: str


class CoworkConsentIn(BaseModel):
    policy_version: str = Field(min_length=1, max_length=40)


class CoworkConsentOut(BaseModel):
    consented: bool
    scope: Literal["send_resume_excerpts_to_anthropic"]
    policy_version: str
    recorded_at: datetime
