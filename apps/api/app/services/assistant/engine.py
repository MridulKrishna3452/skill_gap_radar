"""One assistant reply: retrieve sources, let the model call read-only tools, stream only
verified sentences, and always settle the budget and the stored message, even when the
client disconnects.

Events yielded (the API turns them into server-sent events; "ping" is a keep-alive):
    ("delta",  {"text"})                        verified text, safe to show
    ("tool",   {"name", "status"})              a tool ran (no arguments, no results)
    ("done",   {...})                           final message, citations, usage, budget
    ("error",  {"code", "message"})             the reply could not be produced
"""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import AssistantMessage, AssistantSession
from app.services.assistant import budget
from app.services.assistant.llm import LLMClient, LLMError, LLMTurn
from app.services.assistant.prompts import SYSTEM, user_message
from app.services.assistant.tools import (
    SourceRegistry,
    ToolContext,
    run_tool,
    tool_definitions,
)
from app.services.assistant.validation import Allowed, AnswerGuard, numbers_in
from app.services.matching.embeddings import Embedder
from app.services.rag.retrieval import RetrievalConfig, retrieve

logger = logging.getLogger(__name__)
Event = tuple[str, dict[str, Any]]
CHARS_PER_TOKEN = 3.5
PING_SECONDS = 10.0
NO_ANSWER = "I could not verify an answer to that from the available data."
ERROR_TEXT = {
    "not_configured": "The assistant is not configured on this server.",
    "timeout": "The assistant took too long to respond. Please try again.",
    "api_error": "The assistant is temporarily unavailable. Please try again later.",
    "declined": "The assistant could not answer this request.",
}


@dataclass
class ReplyRequest:
    user_id: Any
    session_id: uuid.UUID
    assistant_message_id: uuid.UUID
    usage_id: Any
    question: str
    history: list[dict[str, Any]]
    consent: bool
    request_id: str | None = None


@dataclass
class _State:
    input_tokens: int = 0
    output_tokens: int = 0
    model_called: bool = False
    text_parts: list[str] = field(default_factory=list)
    sent_chars: int = 0
    status: str = "complete"
    error_code: str | None = None
    model: str | None = None


def _estimate_tokens(chars: int) -> int:
    return int(chars / CHARS_PER_TOKEN) + 1


async def run_reply(
    req: ReplyRequest,
    *,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    llm: LLMClient,
    embedder: Embedder,
) -> AsyncIterator[Event]:
    allowed = Allowed(user_numbers=numbers_in(req.question))
    registry = SourceRegistry(allowed)
    ctx = ToolContext(factory, settings, embedder, req.user_id, req.consent, allowed, registry)
    guard = AnswerGuard(allowed)
    state = _State(model=llm.model)
    cap = (await _reserved_tokens(factory, req.usage_id)) or settings.ASSISTANT_REQUEST_TOKEN_CAP
    tools = tool_definitions(consent=req.consent)
    try:
        async with factory() as session:
            hits = await retrieve(session, embedder, req.question, config=RetrievalConfig(limit=4))
        numbered = [(registry.register(h), h) for h in hits]
        messages: list[dict[str, Any]] = [
            *req.history,
            {"role": "user", "content": user_message(req.question, numbered)},
        ]
        tool_calls_made = 0
        for turn_no in range(1, settings.ASSISTANT_MAX_TURNS + 1):
            used = state.input_tokens + state.output_tokens
            allowance = cap - used
            if allowance < 600:
                break
            max_tokens = min(settings.ASSISTANT_MAX_OUTPUT_TOKENS, allowance)
            state.sent_chars += len(json.dumps(messages, default=str)) + len(SYSTEM)
            state.model_called = True

            queue: asyncio.Queue[str] = asyncio.Queue()

            async def on_text(piece: str, q: asyncio.Queue[str] = queue) -> None:
                await q.put(piece)

            task = asyncio.ensure_future(
                llm.turn(
                    system=SYSTEM,
                    messages=messages,
                    tools=tools if turn_no < settings.ASSISTANT_MAX_TURNS else [],
                    max_tokens=max_tokens,
                    on_text=on_text,
                )
            )
            getter = asyncio.ensure_future(queue.get())
            try:
                while True:
                    done, _ = await asyncio.wait(
                        {getter, task}, timeout=PING_SECONDS, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not done:
                        yield "ping", {}  # keeps proxies from closing a quiet connection
                        continue
                    if getter in done:
                        for piece in guard.feed(getter.result()):
                            state.text_parts.append(piece)
                            yield "delta", {"text": piece}
                        getter = asyncio.ensure_future(queue.get())
                    if task in done:
                        break
                while not queue.empty():
                    for piece in guard.feed(queue.get_nowait()):
                        state.text_parts.append(piece)
                        yield "delta", {"text": piece}
            finally:
                getter.cancel()
                if not task.done():
                    task.cancel()
            turn: LLMTurn = task.result()
            state.input_tokens += turn.input_tokens
            state.output_tokens += turn.output_tokens
            state.model = turn.model or state.model
            for piece in guard.finish():
                state.text_parts.append(piece)
                yield "delta", {"text": piece}

            if turn.stop_reason == "refusal":
                raise LLMError("declined")
            if turn.stop_reason != "tool_use" or not turn.tool_calls:
                if turn.stop_reason == "max_tokens":
                    state.status = "complete"
                break
            if tool_calls_made + len(turn.tool_calls) > settings.ASSISTANT_MAX_TOOL_CALLS:
                break  # the model asked for more lookups than allowed: answer with what we have
            results = []
            for call in turn.tool_calls:
                tool_calls_made += 1
                result = await run_tool(ctx, call.name, call.input)
                yield "tool", {"name": ctx.calls[-1]["name"], "status": ctx.calls[-1]["status"]}
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": json.dumps(result, ensure_ascii=False, default=str),
                    }
                )
            messages = [
                *messages,
                {"role": "assistant", "content": turn.assistant_content},
                {"role": "user", "content": results},
            ]
    except LLMError as exc:
        state.status, state.error_code = "error", exc.code
        await _settle(req, factory, settings, state, ctx, guard, registry)
        yield (
            "error",
            {
                "code": "assistant_unavailable",
                "message": ERROR_TEXT.get(exc.code, ERROR_TEXT["api_error"]),
            },
        )
        return
    except (asyncio.CancelledError, GeneratorExit):
        state.status = "cancelled"
        # The client went away. Settle with what was produced, even though we are being
        # cancelled: the shield lets this finish.
        await asyncio.shield(_settle(req, factory, settings, state, ctx, guard, registry))
        raise
    except Exception:
        logger.exception("Assistant reply failed")  # no content in the log
        state.status, state.error_code = "error", "internal_error"
        await _settle(req, factory, settings, state, ctx, guard, registry)
        yield "error", {"code": "assistant_unavailable", "message": ERROR_TEXT["api_error"]}
        return

    if not "".join(state.text_parts).strip():
        state.text_parts.append(NO_ANSWER)
        yield "delta", {"text": NO_ANSWER}
    summary = await _settle(req, factory, settings, state, ctx, guard, registry)
    yield "done", summary


async def _reserved_tokens(factory: async_sessionmaker[AsyncSession], usage_id: Any) -> int | None:
    from app.models import AssistantUsage

    async with factory() as session:
        row = await session.get(AssistantUsage, usage_id)
        return row.reserved_tokens if row else None


async def _settle(
    req: ReplyRequest,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    state: _State,
    ctx: ToolContext,
    guard: AnswerGuard,
    registry: SourceRegistry,
) -> dict[str, Any]:
    """Store the assistant message and finalise (or release) the budget reservation."""
    content = "".join(state.text_parts)
    citations = registry.citations(guard.citations_used)
    in_tokens, out_tokens = state.input_tokens, state.output_tokens
    if state.status == "cancelled" and in_tokens + out_tokens == 0 and state.model_called:
        # Cancelled mid-call: no usage figures yet, so count a conservative estimate.
        in_tokens = _estimate_tokens(state.sent_chars)
        out_tokens = _estimate_tokens(len(content))
    async with factory() as session:
        message = await session.get(AssistantMessage, req.assistant_message_id)
        if message is not None:
            message.content = content
            message.status = state.status
            message.error_code = state.error_code
            message.model = state.model
            message.citations = citations
            message.tool_calls = ctx.calls
            message.used_personal_context = ctx.used_personal_context
            message.withheld_sentences = guard.withheld
        chat = await session.get(AssistantSession, req.session_id)
        if chat is not None:
            chat.updated_at = datetime.now(UTC)
        failed_free = state.status == "error" and in_tokens + out_tokens == 0
        if state.model_called and not failed_free:
            await budget.finalise(
                session, req.usage_id, settings, input_tokens=in_tokens, output_tokens=out_tokens
            )
        else:
            await budget.release(session, req.usage_id)
        await session.commit()
        status = await budget.status(session, req.user_id, settings)
    logger.info(
        "assistant reply status=%s tokens_in=%d tokens_out=%d withheld=%d request_id=%s",
        state.status,
        in_tokens,
        out_tokens,
        guard.withheld,
        req.request_id,
    )
    return {
        "message_id": str(req.assistant_message_id),
        "citations": citations,
        "withheld": guard.withheld,
        "withheld_reasons": guard.reasons,
        "used_personal_context": ctx.used_personal_context,
        "tools": ctx.calls,
        "usage": {"input_tokens": in_tokens, "output_tokens": out_tokens},
        "budget": budget_payload(status),
    }


def budget_payload(status: budget.BudgetStatus) -> dict[str, Any]:
    return {
        "messages_used": status.messages_used,
        "messages_limit": status.messages_limit,
        "messages_remaining": status.messages_remaining,
        "tokens_used": status.tokens_used,
        "tokens_limit": status.tokens_limit,
        "tokens_remaining": status.tokens_remaining,
        "resets_at": status.resets_at.isoformat(),
    }
