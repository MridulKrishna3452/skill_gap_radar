"""Career assistant storage: consent, conversations and the usage ledger.

Message text is stored so a student can reopen a conversation; it is never written to logs.
The usage ledger records tokens and cost per request, and doubles as the reservation table
that makes budgets safe under concurrency (services/assistant/budget.py).
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

CONSENT_SCOPE = "send_personal_context_to_anthropic"


class AssistantConsent(Base):
    __tablename__ = "assistant_consents"
    __table_args__ = (
        CheckConstraint(f"scope = '{CONSENT_SCOPE}'", name="scope"),
        # At most one active consent per user.
        Index(
            "uq_assistant_consents_active",
            "user_id",
            unique=True,
            postgresql_where=text("withdrawn_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(60))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantSession(Base):
    __tablename__ = "assistant_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        CheckConstraint("status IN ('complete', 'streaming', 'cancelled', 'error')", name="status"),
        # One reply in flight per conversation.
        Index(
            "uq_assistant_messages_one_streaming",
            "session_id",
            unique=True,
            postgresql_where=text("status = 'streaming'"),
        ),
        Index("ix_assistant_messages_session_time", "session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assistant_sessions.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(String(12), server_default="complete")
    error_code: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(80))
    # [{"n": 1, "source_type", "title", "url", "excerpt"}] for markers [n] in the content.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    # Names and status only: tool arguments and results are never stored.
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    used_personal_context: Mapped[bool] = mapped_column(server_default="false")
    withheld_sentences: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantUsage(Base):
    """One row per model request. status 'reserved' rows count against budgets at their
    reserved size until finalised or released."""

    __tablename__ = "assistant_usage"
    __table_args__ = (
        CheckConstraint("status IN ('reserved', 'finalised', 'released')", name="status"),
        Index("ix_assistant_usage_user_day", "user_id", "day"),
        Index("ix_assistant_usage_day", "day"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)  # UTC
    status: Mapped[str] = mapped_column(String(12))
    model: Mapped[str] = mapped_column(String(80))
    reserved_tokens: Mapped[int] = mapped_column(Integer)
    reserved_cost_micro_usd: Mapped[int] = mapped_column(BigInteger)
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, server_default="0")
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
