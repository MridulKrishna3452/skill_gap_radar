"""Learning resources, prerequisite edges and versioned student roadmaps."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SkillPrerequisite(Base):
    """A reviewed directed edge from the prerequisite skill to the skill it unlocks."""

    __tablename__ = "skill_prerequisites"
    __table_args__ = (
        UniqueConstraint("prerequisite_skill_id", "target_skill_id"),
        CheckConstraint("prerequisite_skill_id <> target_skill_id", name="not_self"),
        CheckConstraint("source IN ('curated', 'cooccurrence')", name="source"),
        CheckConstraint("review_status IN ('pending', 'approved', 'rejected')", name="review"),
        CheckConstraint("evidence_count IS NULL OR evidence_count >= 0", name="evidence_count"),
        CheckConstraint(
            "evidence_window_start IS NULL OR evidence_window_end IS NULL "
            "OR evidence_window_start <= evidence_window_end",
            name="evidence_window",
        ),
        Index("ix_skill_prerequisites_review", "review_status", "source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prerequisite_skill_id: Mapped[int] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    target_skill_id: Mapped[int] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(20))
    evidence_count: Mapped[int | None] = mapped_column(Integer)
    evidence_window_start: Mapped[date | None] = mapped_column(Date)
    evidence_window_end: Mapped[date | None] = mapped_column(Date)
    review_status: Mapped[str] = mapped_column(String(20), server_default="pending")
    rationale: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearningResource(Base):
    """A verified or pending catalog item; only approved resources are recommended."""

    __tablename__ = "learning_resources"
    __table_args__ = (
        UniqueConstraint("canonical_url"),
        CheckConstraint(
            "resource_type IN ('course', 'documentation', 'tutorial', 'certification', "
            "'book', 'exercise', 'project', 'editorial')",
            name="resource_type",
        ),
        CheckConstraint(
            "difficulty IS NULL OR difficulty IN ('beginner', 'intermediate', 'advanced')",
            name="difficulty",
        ),
        CheckConstraint("estimated_hours IS NULL OR estimated_hours > 0", name="estimated_hours"),
        CheckConstraint("pricing_status IN ('free', 'paid', 'unknown')", name="pricing_status"),
        CheckConstraint("cost_amount IS NULL OR cost_amount >= 0", name="cost_amount"),
        CheckConstraint(
            "(pricing_status <> 'paid' OR (cost_amount IS NOT NULL AND currency IS NOT NULL)) "
            "AND (pricing_status <> 'free' OR cost_amount IS NULL OR cost_amount = 0)",
            name="pricing_consistency",
        ),
        CheckConstraint(
            "review_status IN ('pending', 'approved', 'rejected', 'disabled')", name="review"
        ),
        Index("ix_learning_resources_review", "review_status", "resource_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    provider: Mapped[str] = mapped_column(String(160))
    canonical_url: Mapped[str] = mapped_column(String(2000))
    resource_type: Mapped[str] = mapped_column(String(30))
    difficulty: Mapped[str | None] = mapped_column(String(20))
    estimated_hours: Mapped[float | None] = mapped_column(Numeric(7, 2))
    pricing_status: Mapped[str] = mapped_column(String(20), server_default="unknown")
    cost_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    description: Mapped[str | None] = mapped_column(Text)
    provenance: Mapped[str] = mapped_column(String(300))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_status: Mapped[str] = mapped_column(String(20), server_default="pending")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SkillLearningResource(Base):
    __tablename__ = "skill_learning_resources"
    __table_args__ = (
        UniqueConstraint("skill_id", "resource_id"),
        CheckConstraint("relevance >= 0 AND relevance <= 1", name="relevance"),
        Index("ix_skill_learning_resources_skill", "skill_id", "relevance"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("learning_resources.id", ondelete="CASCADE")
    )
    relevance: Mapped[float] = mapped_column(Numeric(4, 3), server_default="1")
    rationale: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LearningRoadmap(Base):
    __tablename__ = "learning_roadmaps"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "target_key", "revision", name="uq_learning_roadmap_target_revision"
        ),
        UniqueConstraint("user_id", "request_key", name="uq_learning_roadmap_request_key"),
        CheckConstraint("target_type IN ('role', 'job')", name="target_type"),
        CheckConstraint(
            "(target_type = 'role' AND target_role_id IS NOT NULL AND target_job_id IS NULL) OR "
            "(target_type = 'job' AND target_job_id IS NOT NULL AND target_role_id IS NULL)",
            name="one_target",
        ),
        CheckConstraint("status IN ('active', 'superseded', 'archived')", name="status"),
        CheckConstraint("revision >= 1", name="revision"),
        Index("ix_learning_roadmaps_user_status", "user_id", "status", "created_at"),
        Index(
            "uq_learning_roadmaps_one_active",
            "user_id",
            "target_key",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(String(12))
    target_role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id", ondelete="RESTRICT"))
    target_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="RESTRICT")
    )
    target_key: Mapped[str] = mapped_column(String(120))
    resume_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="SET NULL")
    )
    cowork_session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="SET NULL")
    )
    revision: Mapped[int] = mapped_column(Integer)
    parent_roadmap_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("learning_roadmaps.id", ondelete="SET NULL")
    )
    request_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(20), server_default="active")
    is_stale: Mapped[bool] = mapped_column(Boolean, server_default="false")
    input_snapshot_hash: Mapped[str] = mapped_column(String(64))
    gap_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    demand_window: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RoadmapMilestone(Base):
    __tablename__ = "roadmap_milestones"
    __table_args__ = (UniqueConstraint("roadmap_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    roadmap_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("learning_roadmaps.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(180))
    objective: Mapped[str] = mapped_column(Text)
    estimated_hours: Mapped[float | None] = mapped_column(Numeric(7, 2))
    target_date: Mapped[date | None] = mapped_column(Date)


class RoadmapItem(Base):
    __tablename__ = "roadmap_items"
    __table_args__ = (
        UniqueConstraint("roadmap_id", "skill_id"),
        CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed', 'skipped')", name="status"
        ),
        CheckConstraint(
            "importance IN ('required', 'nice_to_have', 'unspecified', 'role_core')",
            name="importance",
        ),
        CheckConstraint("gap_fraction >= 0 AND gap_fraction <= 1", name="gap_fraction"),
        CheckConstraint("priority_weight >= 0", name="priority_weight"),
        CheckConstraint(
            "start_date IS NULL OR target_date IS NULL OR start_date <= target_date",
            name="date_order",
        ),
        Index("ix_roadmap_items_roadmap_status", "roadmap_id", "status", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    roadmap_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("learning_roadmaps.id", ondelete="CASCADE"), index=True
    )
    milestone_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roadmap_milestones.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id", ondelete="RESTRICT"))
    position: Mapped[int] = mapped_column(Integer)
    importance: Mapped[str] = mapped_column(String(20))
    evidence_state: Mapped[str] = mapped_column(String(24))
    gap_fraction: Mapped[float] = mapped_column(Numeric(4, 3))
    priority_weight: Mapped[float] = mapped_column(Numeric(12, 8))
    priority_explanation: Mapped[str] = mapped_column(Text)
    learning_objective: Mapped[str] = mapped_column(Text)
    prerequisites: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    estimated_hours: Mapped[float | None] = mapped_column(Numeric(7, 2))
    status: Mapped[str] = mapped_column(String(20), server_default="not_started")
    is_required: Mapped[bool] = mapped_column(Boolean, server_default="true")
    start_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RoadmapItemResource(Base):
    __tablename__ = "roadmap_item_resources"
    __table_args__ = (UniqueConstraint("roadmap_item_id", "resource_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roadmap_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roadmap_items.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("learning_resources.id", ondelete="RESTRICT")
    )
    position: Mapped[int] = mapped_column(Integer)
    recommendation_reason: Mapped[str] = mapped_column(Text)


class RoadmapProgressEvent(Base):
    __tablename__ = "roadmap_progress_events"
    __table_args__ = (
        CheckConstraint(
            "from_status IS NULL OR from_status IN "
            "('not_started', 'in_progress', 'completed', 'skipped')",
            name="from_status",
        ),
        CheckConstraint(
            "to_status IN ('not_started', 'in_progress', 'completed', 'skipped')", name="to_status"
        ),
        UniqueConstraint("roadmap_item_id", "request_key"),
        Index("ix_roadmap_progress_events_item_time", "roadmap_item_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    roadmap_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roadmap_items.id", ondelete="CASCADE")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    start_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SkillDevelopmentEvidence(Base):
    """A privacy-minimised reference to new skill evidence; no resume text is copied."""

    __tablename__ = "skill_development_evidence"
    __table_args__ = (
        UniqueConstraint("user_id", "skill_id", "source_key"),
        CheckConstraint("source_type IN ('resume', 'cowork', 'self_reported')", name="source_type"),
        CheckConstraint(
            "evidence_state IN "
            "('self_declared', 'resume_supported', 'supported', 'related', 'missing')",
            name="evidence_state",
        ),
        Index("ix_skill_development_evidence_user_time", "user_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(20))
    source_key: Mapped[str] = mapped_column(String(160))
    resume_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="SET NULL")
    )
    cowork_session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="SET NULL")
    )
    evidence_state: Mapped[str] = mapped_column(String(24))
    previous_state: Mapped[str | None] = mapped_column(String(24))
    proficiency_snapshot: Mapped[int | None] = mapped_column(Integer)
    previous_proficiency_snapshot: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
