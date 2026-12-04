"""Cowork sessions, immutable working versions, evidence and consent records."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CoworkSession(Base):
    __tablename__ = "cowork_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resume_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resumes.id", ondelete="CASCADE"), index=True
    )
    job_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL"), index=True
    )
    source_content_hash: Mapped[str] = mapped_column(String(64))
    source_text_hash: Mapped[str] = mapped_column(String(64))
    analyzer_version: Mapped[str | None] = mapped_column(String(20))
    job_description_hash: Mapped[str] = mapped_column(String(64))
    job_extractor_version: Mapped[str | None] = mapped_column(String(40))
    job_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    ai_status: Mapped[str] = mapped_column(String(20), server_default="idle")
    ai_error_code: Mapped[str | None] = mapped_column(String(40))
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cowork_versions.id", use_alter=True, ondelete="SET NULL")
    )
    error_code: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint("status IN ('queued','processing','succeeded','failed')", name="status"),
        CheckConstraint(
            "ai_status IN ('idle','queued','processing','succeeded','unavailable','failed',"
            "'revoked')",
            name="ai_status",
        ),
    )


class CoworkConsent(Base):
    __tablename__ = "cowork_consents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(10))
    policy_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("scope = 'send_resume_excerpts_to_anthropic'", name="scope"),
        CheckConstraint("action IN ('grant','revoke')", name="action"),
    )


class CoworkVersion(Base):
    __tablename__ = "cowork_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_versions.id", ondelete="SET NULL")
    )
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    change_summary: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("session_id", "revision"),)


class CoworkRequirement(Base):
    __tablename__ = "cowork_requirements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[int | None] = mapped_column(ForeignKey("skills.id", ondelete="SET NULL"))
    key: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(255))
    importance: Mapped[str] = mapped_column(String(20))
    fit: Mapped[str] = mapped_column(String(20))
    source_field: Mapped[str | None] = mapped_column(String(20))
    source_excerpt: Mapped[str | None] = mapped_column(Text)
    source_start: Mapped[int | None] = mapped_column(Integer)
    source_end: Mapped[int | None] = mapped_column(Integer)
    source_hash: Mapped[str] = mapped_column(String(64))
    extractor_version: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (
        UniqueConstraint("session_id", "key"),
        CheckConstraint(
            "importance IN ('required','nice_to_have','unspecified')", name="importance"
        ),
        CheckConstraint("fit IN ('supported','related','missing')", name="fit"),
    )


class CoworkAnnotation(Base):
    __tablename__ = "cowork_annotations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_versions.id", ondelete="CASCADE"), index=True
    )
    requirement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_requirements.id", ondelete="CASCADE"), index=True
    )
    color: Mapped[str] = mapped_column(String(10))
    start: Mapped[int | None] = mapped_column(Integer)
    end: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    anchor_hash: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    evidence_strength: Mapped[str] = mapped_column(String(10))
    page_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("color IN ('green','yellow','red')", name="color"),
        CheckConstraint(
            "evidence_strength IN ('strong','partial','none')", name="evidence_strength"
        ),
        CheckConstraint(
            "(color = 'red' AND start IS NULL AND \"end\" IS NULL AND quote IS NULL "
            "AND anchor_hash IS NULL) OR "
            "(color IN ('green','yellow') AND start IS NOT NULL AND \"end\" IS NOT NULL AND "
            'start >= 0 AND "end" > start AND quote IS NOT NULL AND anchor_hash IS NOT NULL)',
            name="range",
        ),
    )


class CoworkUserFact(Base):
    __tablename__ = "cowork_user_facts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_requirements.id", ondelete="SET NULL")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CoworkSuggestion(Base):
    __tablename__ = "cowork_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_sessions.id", ondelete="CASCADE"), index=True
    )
    base_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_versions.id", ondelete="CASCADE")
    )
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_requirements.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(20))
    start: Mapped[int | None] = mapped_column(Integer)
    end: Mapped[int | None] = mapped_column(Integer)
    original_text: Mapped[str | None] = mapped_column(Text)
    anchor_hash: Mapped[str | None] = mapped_column(String(64))
    suggested_replacement: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    evidence_strength: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint("kind IN ('rewrite','clarification','gap')", name="kind"),
        CheckConstraint(
            "status IN ('pending','accepted','rejected','edited','stale')", name="status"
        ),
    )


class CoworkSuggestionEvidence(Base):
    __tablename__ = "cowork_suggestion_evidence"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    suggestion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_suggestions.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_versions.id", ondelete="CASCADE")
    )
    start: Mapped[int | None] = mapped_column(Integer)
    end: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    anchor_hash: Mapped[str | None] = mapped_column(String(64))
    user_fact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_user_facts.id", ondelete="CASCADE")
    )

    __table_args__ = (
        CheckConstraint("(version_id IS NULL) <> (user_fact_id IS NULL)", name="one_source"),
        CheckConstraint(
            '(version_id IS NOT NULL AND start IS NOT NULL AND "end" IS NOT NULL AND '
            'start >= 0 AND "end" > start AND quote IS NOT NULL AND anchor_hash IS NOT NULL) OR '
            '(user_fact_id IS NOT NULL AND start IS NULL AND "end" IS NULL AND quote IS NULL '
            "AND anchor_hash IS NULL)",
            name="evidence_location",
        ),
    )


class CoworkSuggestionEvent(Base):
    __tablename__ = "cowork_suggestion_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    suggestion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cowork_suggestions.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(20))
    previous_status: Mapped[str | None] = mapped_column(String(12))
    new_status: Mapped[str] = mapped_column(String(12))
    resulting_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cowork_versions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
