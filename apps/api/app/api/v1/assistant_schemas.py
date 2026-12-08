"""Request and response models for the career assistant."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class BudgetOut(BaseModel):
    messages_used: int
    messages_limit: int
    messages_remaining: int
    tokens_used: int
    tokens_limit: int
    tokens_remaining: int
    resets_at: datetime = Field(description="Budgets reset at this UTC time")


class ConsentOut(BaseModel):
    active: bool
    granted_at: datetime | None = None
    scope: str
    description: str = (
        "Lets the assistant read your gap report and roadmap and send a summary of them to "
        "Anthropic (Claude) to answer your questions. Your resume text is never sent. You can "
        "withdraw at any time."
    )


class AssistantStatus(BaseModel):
    available: bool
    reason: Literal["not_configured"] | None = None
    model: str | None = None
    consent: ConsentOut
    budget: BudgetOut
    notice: str = (
        "Your messages are processed by Anthropic's Claude. Answers use only this platform's "
        "documents and live data, and every statistic comes from a database lookup."
    )


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    preview: str | None = Field(None, description="First question, shortened")


class CitationOut(BaseModel):
    n: int
    source_type: str
    title: str
    url: str | None = None
    excerpt: str


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["complete", "streaming", "cancelled", "error"]
    error_code: str | None = None
    citations: list[CitationOut] = Field(default_factory=list)
    withheld_sentences: int = 0
    used_personal_context: bool = False
    created_at: datetime


class SessionDetail(SessionOut):
    messages: list[MessageOut]


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=10_000)


class UsageDay(BaseModel):
    day: str
    messages: int
    input_tokens: int
    output_tokens: int


class UsageOut(BaseModel):
    budget: BudgetOut
    recent_days: list[UsageDay]


class AdminUsageOut(BaseModel):
    day: str
    requests: int
    input_tokens: int
    output_tokens: int
    spend_usd: float
    limit_usd: float
    users: int


class ReindexAccepted(BaseModel):
    queued: bool = True
    detail: Any = "Queued. Reindexing unchanged sources is a no-op."
