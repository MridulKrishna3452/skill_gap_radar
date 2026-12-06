"""Public schemas for student roadmaps and admin-managed learning data."""

import ipaddress
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ResourceType = Literal[
    "course",
    "documentation",
    "tutorial",
    "certification",
    "book",
    "exercise",
    "project",
    "editorial",
]
Difficulty = Literal["beginner", "intermediate", "advanced"]
PricingStatus = Literal["free", "paid", "unknown"]
ReviewStatus = Literal["pending", "approved", "rejected", "disabled"]
ItemStatus = Literal["not_started", "in_progress", "completed", "skipped"]
EvidenceState = Literal[
    "supported", "related", "missing", "resume_supported", "self_declared", "no_recorded_evidence"
]


def _is_internal_name(hostname: str) -> bool:
    """Single-label and reserved internal names (IPv6 literals are checked as addresses)."""
    name = hostname.lower().rstrip(".")
    if ":" in name:
        return False
    return "." not in name or name.endswith((".localhost", ".local", ".internal", ".localdomain"))


def validate_https_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or any(char.isspace() or not char.isprintable() for char in value)
        or _is_internal_name(parsed.hostname)
    ):
        raise ValueError("Resource URLs must be public HTTPS URLs without credentials")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("Resource URLs must not point to private or reserved IP addresses")
    return value


class ResourceCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    provider: str = Field(min_length=1, max_length=160)
    canonical_url: str = Field(min_length=10, max_length=2000)
    resource_type: ResourceType
    difficulty: Difficulty | None = None
    estimated_hours: Decimal | None = Field(default=None, gt=0, le=10000)
    pricing_status: PricingStatus = "unknown"
    cost_amount: Decimal | None = Field(default=None, ge=0, le=10000000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=4000)
    provenance: str = Field(min_length=3, max_length=300)
    skill_slugs: list[str] = Field(min_length=1, max_length=30)

    @field_validator("canonical_url")
    @classmethod
    def https_only(cls, value: str) -> str:
        return validate_https_url(value.strip())

    @field_validator("currency")
    @classmethod
    def currency_code(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @model_validator(mode="after")
    def price_consistency(self) -> "ResourceCreateIn":
        if self.pricing_status == "paid" and (self.cost_amount is None or self.currency is None):
            raise ValueError("Paid resources require a verified amount and currency")
        if self.pricing_status == "free" and self.cost_amount not in (None, Decimal(0)):
            raise ValueError("Free resources cannot have a non-zero price")
        if len(set(self.skill_slugs)) != len(self.skill_slugs):
            raise ValueError("Skill associations must be unique")
        return self


class ResourceUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    provider: str | None = Field(default=None, min_length=1, max_length=160)
    canonical_url: str | None = Field(default=None, min_length=10, max_length=2000)
    resource_type: ResourceType | None = None
    difficulty: Difficulty | None = None
    estimated_hours: Decimal | None = Field(default=None, gt=0, le=10000)
    pricing_status: PricingStatus | None = None
    cost_amount: Decimal | None = Field(default=None, ge=0, le=10000000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=4000)
    provenance: str | None = Field(default=None, min_length=3, max_length=300)
    skill_slugs: list[str] | None = Field(default=None, min_length=1, max_length=30)

    @field_validator("canonical_url")
    @classmethod
    def https_only(cls, value: str | None) -> str | None:
        return validate_https_url(value.strip()) if value else value

    @model_validator(mode="after")
    def require_changes(self) -> "ResourceUpdateIn":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


class ResourceReviewIn(BaseModel):
    status: Literal["approved", "rejected", "disabled"]
    rationale: str | None = Field(default=None, max_length=2000)


class ResourceOut(BaseModel):
    id: int
    title: str
    provider: str
    canonical_url: str
    resource_type: ResourceType
    difficulty: Difficulty | None
    estimated_hours: Decimal | None
    pricing_status: PricingStatus
    cost_amount: Decimal | None
    currency: str | None
    description: str | None
    provenance: str
    verified_at: datetime | None
    review_status: ReviewStatus
    is_active: bool
    skill_slugs: list[str] = []

    model_config = ConfigDict(from_attributes=True)


class ResourceListOut(BaseModel):
    items: list[ResourceOut]
    total: int
    limit: int
    offset: int


class PrerequisiteCreateIn(BaseModel):
    prerequisite_skill: str = Field(min_length=1, max_length=80)
    target_skill: str = Field(min_length=1, max_length=80)
    source: Literal["curated", "cooccurrence"]
    evidence_count: int | None = Field(default=None, ge=0)
    evidence_window_start: date | None = None
    evidence_window_end: date | None = None
    rationale: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def valid_pair(self) -> "PrerequisiteCreateIn":
        if self.prerequisite_skill == self.target_skill:
            raise ValueError("A skill cannot be its own prerequisite")
        if self.source == "curated" and self.evidence_count is not None:
            raise ValueError("Curated relationships do not take mined evidence counts")
        if (
            self.evidence_window_start is not None
            and self.evidence_window_end is not None
            and self.evidence_window_start > self.evidence_window_end
        ):
            raise ValueError("Evidence window start must not be after end date")
        return self


class PrerequisiteReviewIn(BaseModel):
    status: Literal["approved", "rejected"]
    rationale: str | None = Field(default=None, max_length=2000)


class PrerequisiteOut(BaseModel):
    id: int
    prerequisite_skill_id: int
    prerequisite_name: str
    target_skill_id: int
    target_name: str
    source: Literal["curated", "cooccurrence"]
    evidence_count: int | None
    evidence_window_start: date | None
    evidence_window_end: date | None
    review_status: Literal["pending", "approved", "rejected"]
    rationale: str | None
    created_at: datetime
    reviewed_at: datetime | None


class CooccurrenceCandidateOut(BaseModel):
    skill_a_id: int
    skill_a_name: str
    skill_b_id: int
    skill_b_name: str
    postings_together: int
    window_start: date
    window_end: date
    direction_determined: Literal[False] = False


class LearningGapSkillOut(BaseModel):
    skill_id: int
    slug: str
    name: str
    importance: Literal["required", "nice_to_have", "unspecified", "role_core"]
    evidence_state: EvidenceState
    evidence_sources: list[str]
    self_reported_proficiency: int | None
    demand_share: float | None
    demand_postings: int | None
    gap_fraction: float
    priority_weight: float
    forecast_growth: float | None = Field(
        None,
        description="Published forecast growth in share points; null without a publishable "
        "forecast (then the priority is exactly the Phase 5 value)",
    )
    explanation: str
    core_skill_position: int | None
    reviewed_resource_count: int = 0
    learning_status: ItemStatus | None = None


class LearningGapResponse(BaseModel):
    target: dict[str, Any]
    resume_id: uuid.UUID | None
    cowork_session_id: uuid.UUID | None
    demand_window: dict[str, Any]
    low_sample: bool
    formula: str
    supported_count: int
    related_count: int
    missing_count: int
    self_declared_count: int
    skills: list[LearningGapSkillOut]


class RoadmapCreateIn(BaseModel):
    role_slug: str | None = Field(default=None, min_length=1, max_length=80)
    job_id: int | None = Field(default=None, gt=0)
    resume_id: uuid.UUID | None = None
    request_key: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_target(self) -> "RoadmapCreateIn":
        if (self.role_slug is None) == (self.job_id is None):
            raise ValueError("Provide exactly one target: role_slug or job_id")
        return self


class RoadmapRecalculateIn(BaseModel):
    role_slug: str | None = Field(default=None, min_length=1, max_length=80)
    job_id: int | None = Field(default=None, gt=0)
    resume_id: uuid.UUID | None = None
    request_key: uuid.UUID | None = None

    @model_validator(mode="after")
    def at_most_one_target(self) -> "RoadmapRecalculateIn":
        if self.role_slug is not None and self.job_id is not None:
            raise ValueError("Provide at most one target override: role_slug or job_id")
        return self


class RoadmapResourceOut(BaseModel):
    id: int
    title: str
    provider: str
    canonical_url: str
    resource_type: ResourceType
    difficulty: Difficulty | None
    estimated_hours: Decimal | None
    pricing_status: PricingStatus
    cost_amount: Decimal | None
    currency: str | None
    provenance: str
    verified_at: datetime | None
    is_active: bool
    review_status: ReviewStatus
    recommendation_reason: str


class RoadmapItemOut(BaseModel):
    id: uuid.UUID
    skill_id: int
    skill_slug: str
    skill_name: str
    position: int
    importance: str
    evidence_state: EvidenceState
    gap_fraction: float
    priority_weight: float
    priority_explanation: str
    learning_objective: str
    prerequisites: list[dict[str, Any]]
    resources: list[RoadmapResourceOut]
    editorial_guidance: dict[str, Any] | None
    estimated_hours: Decimal | None
    status: ItemStatus
    is_required: bool
    change: Literal["new", "carried", "no_longer_required"] | None = None
    start_date: date | None
    target_date: date | None
    completed_at: datetime | None


class RoadmapMilestoneOut(BaseModel):
    id: uuid.UUID
    position: int
    title: str
    objective: str
    estimated_hours: Decimal | None
    target_date: date | None
    progress: float
    completed_items: int
    total_items: int
    items: list[RoadmapItemOut]


class RoadmapSummaryOut(BaseModel):
    id: uuid.UUID
    parent_roadmap_id: uuid.UUID | None
    target_type: Literal["role", "job"]
    target: dict[str, Any]
    revision: int
    status: Literal["active", "superseded", "archived"]
    is_stale: bool
    overall_progress: float
    total_items: int
    completed_items: int
    generated_at: datetime


class RoadmapChangeSummary(BaseModel):
    new_items: list[str]
    existing_items: list[str]
    completed_items: list[str]
    no_longer_required: list[str]
    newly_supported: list[str]
    newly_missing: list[str]


class RoadmapOut(RoadmapSummaryOut):
    user_id: uuid.UUID
    resume_id: uuid.UUID | None
    cowork_session_id: uuid.UUID | None
    input_snapshot_hash: str
    formula: str
    milestones: list[RoadmapMilestoneOut]
    changes: RoadmapChangeSummary | None = None


class RoadmapListOut(BaseModel):
    items: list[RoadmapSummaryOut]
    total: int
    limit: int
    offset: int


class RoadmapItemPatchIn(BaseModel):
    status: ItemStatus | None = None
    start_date: date | None = None
    target_date: date | None = None
    request_key: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "RoadmapItemPatchIn":
        if not self.model_fields_set or not (
            "status" in self.model_fields_set
            or "start_date" in self.model_fields_set
            or "target_date" in self.model_fields_set
        ):
            raise ValueError("Provide a status or date update")
        if self.start_date and self.target_date and self.start_date > self.target_date:
            raise ValueError("Start date must not be after target date")
        return self


class ProgressEventOut(BaseModel):
    id: uuid.UUID
    roadmap_item_id: uuid.UUID
    skill_id: int | None = None
    skill_slug: str | None = None
    skill_name: str | None = None
    revision: int | None = None
    from_status: ItemStatus | None
    to_status: ItemStatus
    start_date: date | None
    target_date: date | None
    completed_at: datetime | None
    occurred_at: datetime


class ProgressHistoryOut(BaseModel):
    items: list[ProgressEventOut]


class SkillDevelopmentEvidenceOut(BaseModel):
    id: uuid.UUID
    skill_id: int
    skill_name: str
    source_type: Literal["resume", "cowork", "self_reported"]
    evidence_state: EvidenceState
    previous_state: EvidenceState | None
    resume_id: uuid.UUID | None
    cowork_session_id: uuid.UUID | None
    proficiency_snapshot: int | None
    previous_proficiency_snapshot: int | None
    observed_at: datetime


class SkillDevelopmentHistoryOut(BaseModel):
    items: list[SkillDevelopmentEvidenceOut]


class CooccurrenceListOut(BaseModel):
    items: list[CooccurrenceCandidateOut]
    window_start: date
    window_end: date
    min_postings: int
