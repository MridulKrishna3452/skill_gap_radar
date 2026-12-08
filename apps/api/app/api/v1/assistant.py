"""The career assistant: consent, conversations, streamed answers and usage.

Everything is scoped to the signed-in user (another user's conversation is a 404). Answers
stream as server-sent events. Personal data reaches the model only with an active consent.
See docs/assistant.md for the design and threat model.
"""

import itertools
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    current_user,
    expensive_rate_limit,
    get_app_settings,
    get_db,
    get_task_queue,
    require_admin,
)
from app.api.v1.assistant_schemas import (
    AdminUsageOut,
    AssistantStatus,
    BudgetOut,
    ConsentOut,
    MessageIn,
    MessageOut,
    ReindexAccepted,
    SessionDetail,
    SessionOut,
    UsageDay,
    UsageOut,
)
from app.core.config import Settings
from app.core.errors import ConflictError, InvalidInputError, NotFoundError, ServiceUnavailableError
from app.core.logging import request_id_ctx
from app.models import (
    AssistantConsent,
    AssistantMessage,
    AssistantSession,
    AssistantUsage,
    User,
)
from app.models.assistant import CONSENT_SCOPE
from app.services import audit
from app.services.assistant import budget
from app.services.assistant.engine import ReplyRequest, budget_payload, run_reply
from app.services.assistant.llm import LLMClient, make_llm
from app.services.matching.embeddings import get_embedder
from app.workers.queue import TaskQueue

logger = logging.getLogger(__name__)
router = APIRouter(tags=["assistant"])
admin_router = APIRouter(tags=["assistant"], dependencies=[Depends(require_admin)])
STALE_AFTER = timedelta(minutes=10)


def get_llm(request: Request, settings: Settings = Depends(get_app_settings)) -> LLMClient | None:
    """The model client. Tests install a scripted one on app.state.assistant_llm."""
    override: LLMClient | None = getattr(request.app.state, "assistant_llm", None)
    if override is not None:
        return override
    cached = getattr(request.app.state, "assistant_llm_cached", None)
    if cached is None:
        cached = make_llm(settings)
        request.app.state.assistant_llm_cached = cached
    client: LLMClient | None = cached
    return client


async def _active_consent(session: AsyncSession, user_id: uuid.UUID) -> AssistantConsent | None:
    row: AssistantConsent | None = await session.scalar(
        select(AssistantConsent).where(
            AssistantConsent.user_id == user_id, AssistantConsent.withdrawn_at.is_(None)
        )
    )
    return row


def _consent_out(row: AssistantConsent | None) -> ConsentOut:
    return ConsentOut(
        active=row is not None,
        granted_at=row.granted_at if row else None,
        scope=CONSENT_SCOPE,
    )


def _budget_out(status_: budget.BudgetStatus) -> BudgetOut:
    return BudgetOut(**budget_payload(status_))


async def _owned_session(
    session: AsyncSession, user: User, session_id: uuid.UUID
) -> AssistantSession:
    row = await session.scalar(
        select(AssistantSession).where(
            AssistantSession.id == session_id, AssistantSession.user_id == user.id
        )
    )
    if row is None:
        raise NotFoundError("Conversation not found")
    return row


@router.get(
    "/assistant/status",
    response_model=AssistantStatus,
    summary="Assistant availability, your consent and your remaining budget",
)
async def get_status(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMClient | None = Depends(get_llm),
) -> AssistantStatus:
    consent = await _active_consent(session, user.id)
    bstatus = await budget.status(session, user.id, settings)
    return AssistantStatus(
        available=llm is not None,
        reason=None if llm is not None else "not_configured",
        model=llm.model if llm is not None else None,
        consent=_consent_out(consent),
        budget=_budget_out(bstatus),
    )


@router.put(
    "/assistant/consent",
    response_model=ConsentOut,
    summary="Allow the assistant to use your gap report and roadmap",
    description="Explicit, revocable consent. Without it the assistant cannot read personal "
    "data and none is sent to Anthropic. Granting twice is a no-op.",
)
async def grant_consent(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_db)
) -> ConsentOut:
    existing = await _active_consent(session, user.id)
    if existing is None:
        existing = AssistantConsent(user_id=user.id, scope=CONSENT_SCOPE)
        session.add(existing)
        audit.record(session, "assistant.consent.grant", actor=user, target_type="user")
        await session.commit()
        await session.refresh(existing)
    return _consent_out(existing)


@router.delete(
    "/assistant/consent",
    response_model=ConsentOut,
    summary="Withdraw consent",
    description="Takes effect immediately: later answers no longer use personal data, and "
    "earlier answers that did are left out of the context sent to the model.",
)
async def withdraw_consent(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_db)
) -> ConsentOut:
    existing = await _active_consent(session, user.id)
    if existing is not None:
        existing.withdrawn_at = datetime.now(UTC)
        audit.record(session, "assistant.consent.withdraw", actor=user, target_type="user")
        await session.commit()
    return _consent_out(None)


@router.post(
    "/assistant/sessions",
    response_model=SessionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start a conversation",
)
async def create_session(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_db)
) -> SessionOut:
    row = AssistantSession(user_id=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return SessionOut(id=row.id, created_at=row.created_at, updated_at=row.updated_at, preview=None)


@router.get(
    "/assistant/sessions",
    response_model=list[SessionOut],
    summary="Your conversations, newest first",
)
async def list_sessions(
    user: User = Depends(current_user), session: AsyncSession = Depends(get_db)
) -> list[SessionOut]:
    rows = (
        await session.scalars(
            select(AssistantSession)
            .where(AssistantSession.user_id == user.id)
            .order_by(AssistantSession.updated_at.desc())
            .limit(50)
        )
    ).all()
    previews: dict[uuid.UUID, str] = {}
    if rows:
        first = (
            await session.execute(
                select(AssistantMessage.session_id, AssistantMessage.content)
                .where(
                    AssistantMessage.session_id.in_([r.id for r in rows]),
                    AssistantMessage.role == "user",
                )
                .order_by(AssistantMessage.created_at)
            )
        ).all()
        for sid, content in first:
            previews.setdefault(sid, content[:80])
    return [
        SessionOut(
            id=r.id, created_at=r.created_at, updated_at=r.updated_at, preview=previews.get(r.id)
        )
        for r in rows
    ]


@router.get(
    "/assistant/sessions/{session_id}",
    response_model=SessionDetail,
    summary="A conversation with its messages",
)
async def get_session(
    session_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_db),
) -> SessionDetail:
    row = await _owned_session(session, user, session_id)
    messages = (
        await session.scalars(
            select(AssistantMessage)
            .where(AssistantMessage.session_id == row.id)
            .order_by(AssistantMessage.created_at, AssistantMessage.role.desc())
        )
    ).all()
    out = [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            status=m.status,
            error_code=m.error_code,
            citations=m.citations,
            withheld_sentences=m.withheld_sentences,
            used_personal_context=m.used_personal_context,
            created_at=m.created_at,
        )
        for m in messages
    ]
    first_user = next((m.content[:80] for m in messages if m.role == "user"), None)
    return SessionDetail(
        id=row.id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        preview=first_user,
        messages=out,
    )


@router.delete(
    "/assistant/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a conversation and its messages",
)
async def delete_session(
    session_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    row = await _owned_session(session, user, session_id)
    await session.delete(row)
    await session.commit()


async def _history(
    session: AsyncSession, session_id: uuid.UUID, *, consent: bool, limit: int
) -> list[dict[str, Any]]:
    """Earlier turns as plain text. Without consent, any exchange whose answer used personal
    data is left out, so withdrawing consent also stops old personal context being re-sent."""
    if limit <= 0:
        return []
    rows = (
        await session.scalars(
            select(AssistantMessage)
            .where(AssistantMessage.session_id == session_id, AssistantMessage.status == "complete")
            .order_by(AssistantMessage.created_at.desc(), AssistantMessage.role)
            .limit(limit * 2)
        )
    ).all()
    ordered = list(reversed(rows))
    pairs: list[tuple[AssistantMessage, AssistantMessage]] = []
    for first, second in itertools.pairwise(ordered):
        if first.role == "user" and second.role == "assistant":
            pairs.append((first, second))
    out: list[dict[str, Any]] = []
    for question, answer in pairs[-limit:]:
        if answer.used_personal_context and not consent:
            continue
        out.append({"role": "user", "content": question.content})
        out.append({"role": "assistant", "content": answer.content})
    return out


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post(
    "/assistant/sessions/{session_id}/messages",
    summary="Ask a question; the answer streams as server-sent events",
    description="Events: `message` (ids), `delta` (verified text), `tool` (which lookup ran), "
    "`done` (citations, usage, remaining budget) or `error`. Only sentences that passed the "
    "number and citation checks are ever sent. Returns 429 when a budget is used up, 503 when "
    "the assistant is not configured, 409 when a reply is already in progress.",
    response_class=StreamingResponse,
    dependencies=[Depends(expensive_rate_limit)],
)
async def post_message(
    session_id: uuid.UUID,
    body: MessageIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMClient | None = Depends(get_llm),
) -> StreamingResponse:
    if llm is None:
        raise ServiceUnavailableError("The career assistant is not configured on this server")
    question = body.content.strip()
    if not question:
        raise InvalidInputError("The question is empty")
    if len(question) > settings.ASSISTANT_MAX_QUESTION_CHARS:
        raise InvalidInputError(
            f"Questions are limited to {settings.ASSISTANT_MAX_QUESTION_CHARS} characters"
        )
    chat = await _owned_session(session, user, session_id)
    consent = await _active_consent(session, user.id) is not None

    # Replies stuck in 'streaming' (a crashed worker) must not block the conversation forever.
    await session.execute(
        update(AssistantMessage)
        .where(
            AssistantMessage.session_id == chat.id,
            AssistantMessage.status == "streaming",
            AssistantMessage.created_at < datetime.now(UTC) - STALE_AFTER,
        )
        .values(status="error", error_code="stale")
    )
    history = await _history(
        session, chat.id, consent=consent, limit=settings.ASSISTANT_HISTORY_MESSAGES
    )
    user_msg = AssistantMessage(session_id=chat.id, role="user", content=question)
    reply = AssistantMessage(session_id=chat.id, role="assistant", status="streaming")
    session.add_all([user_msg, reply])
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("A reply is already in progress in this conversation") from exc
    usage = await budget.reserve(  # raises 429 and rolls back the messages with it
        session, user.id, settings, request_id=request_id_ctx.get()
    )
    ids = (user_msg.id, reply.id, usage.id)
    await session.commit()

    req = ReplyRequest(
        user_id=user.id,
        session_id=chat.id,
        assistant_message_id=ids[1],
        usage_id=ids[2],
        question=question,
        history=history,
        consent=consent,
        request_id=request_id_ctx.get(),
    )
    factory = request.app.state.session_factory
    embedder = get_embedder(settings)

    async def stream() -> AsyncIterator[str]:
        yield _sse("message", {"user_message_id": str(ids[0]), "assistant_message_id": str(ids[1])})
        async for name, data in run_reply(
            req, factory=factory, settings=settings, llm=llm, embedder=embedder
        ):
            yield ": ping\n\n" if name == "ping" else _sse(name, data)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/assistant/usage",
    response_model=UsageOut,
    summary="Your remaining budget and recent usage",
)
async def get_usage(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> UsageOut:
    bstatus = await budget.status(session, user.id, settings)
    since = datetime.now(UTC).date() - timedelta(days=13)
    rows = (
        await session.execute(
            select(
                AssistantUsage.day,
                func.count(),
                func.coalesce(func.sum(AssistantUsage.input_tokens), 0),
                func.coalesce(func.sum(AssistantUsage.output_tokens), 0),
            )
            .where(
                AssistantUsage.user_id == user.id,
                AssistantUsage.day >= since,
                AssistantUsage.status == "finalised",
            )
            .group_by(AssistantUsage.day)
            .order_by(AssistantUsage.day.desc())
        )
    ).all()
    return UsageOut(
        budget=_budget_out(bstatus),
        recent_days=[
            UsageDay(day=str(d), messages=int(n), input_tokens=int(i), output_tokens=int(o))
            for d, n, i, o in rows
        ],
    )


@admin_router.get(
    "/admin/assistant/usage",
    response_model=AdminUsageOut,
    summary="Today's assistant spend across all users (admin)",
)
async def admin_usage(
    session: AsyncSession = Depends(get_db), settings: Settings = Depends(get_app_settings)
) -> AdminUsageOut:
    day = datetime.now(UTC).date()
    row = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(AssistantUsage.input_tokens), 0),
                func.coalesce(func.sum(AssistantUsage.output_tokens), 0),
                func.coalesce(func.sum(AssistantUsage.cost_micro_usd), 0),
                func.count(func.distinct(AssistantUsage.user_id)),
            ).where(AssistantUsage.day == day, AssistantUsage.status == "finalised")
        )
    ).one()
    return AdminUsageOut(
        day=str(day),
        requests=int(row[0]),
        input_tokens=int(row[1]),
        output_tokens=int(row[2]),
        spend_usd=int(row[3]) / 1_000_000,
        limit_usd=settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD,
        users=int(row[4]),
    )


@admin_router.post(
    "/admin/assistant/reindex",
    response_model=ReindexAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Rebuild the assistant's search index (admin)",
    description="Re-reads approved resources, parsed curriculum, counted postings and the help "
    "pages. Removes content that is no longer eligible. A no-op when nothing changed.",
)
async def reindex(
    session: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
    admin: User = Depends(require_admin),
) -> ReindexAccepted:
    audit.record(session, "assistant.reindex", actor=admin, target_type="rag_index")
    await session.commit()
    await queue.send("rag.reindex")
    return ReindexAccepted()
