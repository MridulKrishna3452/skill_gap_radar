"""Per-user and global budgets for the assistant, safe under concurrent requests.

Every model request first *reserves* its worst-case size in the usage ledger, inside a
transaction that holds one database advisory lock, so two simultaneous requests cannot both
slip under a limit. When the request ends the reservation is finalised to the real usage, or
released if no model call was made. Limits are per UTC day: 20 messages and 150,000 tokens
per user by default, and a global dollar ceiling for everyone together.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import AssistantUsage

LOCK_KEY = 7_320_061
MIN_USEFUL_TOKENS = 2000  # below this a request cannot produce a useful answer
LIVE = ("reserved", "finalised")


class BudgetExceededError(AppError):
    status_code = 429
    code = "assistant_budget_exceeded"


@dataclass(frozen=True)
class BudgetStatus:
    day: str
    messages_used: int
    messages_limit: int
    tokens_used: int
    tokens_limit: int
    global_spend_usd: float
    global_limit_usd: float
    resets_at: datetime

    @property
    def messages_remaining(self) -> int:
        return max(0, self.messages_limit - self.messages_used)

    @property
    def tokens_remaining(self) -> int:
        return max(0, self.tokens_limit - self.tokens_used)


def cost_micro_usd(settings: Settings, input_tokens: int, output_tokens: int) -> int:
    """Cost in millionths of a dollar, rounded up so estimates never undercount."""
    micro = (
        input_tokens * settings.ASSISTANT_PRICE_INPUT_PER_MTOK
        + output_tokens * settings.ASSISTANT_PRICE_OUTPUT_PER_MTOK
    )
    return math.ceil(micro)  # price per MTok == micro-dollars per token


def _day(now: datetime) -> tuple[object, datetime]:
    today = now.astimezone(UTC).date()
    return today, datetime(today.year, today.month, today.day, tzinfo=UTC) + timedelta(days=1)


async def _sums(session: AsyncSession, user_id: object, day: object) -> tuple[int, int, int]:
    tokens = case(
        (AssistantUsage.status == "reserved", AssistantUsage.reserved_tokens),
        else_=AssistantUsage.input_tokens + AssistantUsage.output_tokens,
    )
    cost = case(
        (AssistantUsage.status == "reserved", AssistantUsage.reserved_cost_micro_usd),
        else_=AssistantUsage.cost_micro_usd,
    )
    user_row = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(tokens), 0)).where(
                AssistantUsage.user_id == user_id,
                AssistantUsage.day == day,
                AssistantUsage.status.in_(LIVE),
            )
        )
    ).one()
    global_cost = await session.scalar(
        select(func.coalesce(func.sum(cost), 0)).where(
            AssistantUsage.day == day, AssistantUsage.status.in_(LIVE)
        )
    )
    return int(user_row[0]), int(user_row[1]), int(global_cost or 0)


async def status(
    session: AsyncSession, user_id: object, settings: Settings, now: datetime | None = None
) -> BudgetStatus:
    day, resets = _day(now or datetime.now(UTC))
    messages, tokens, global_cost = await _sums(session, user_id, day)
    return BudgetStatus(
        day=str(day),
        messages_used=messages,
        messages_limit=settings.ASSISTANT_USER_DAILY_MESSAGES,
        tokens_used=tokens,
        tokens_limit=settings.ASSISTANT_USER_DAILY_TOKENS,
        global_spend_usd=global_cost / 1_000_000,
        global_limit_usd=settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD,
        resets_at=resets,
    )


def _refuse(kind: str, limit: float, used: float, resets: datetime, now: datetime) -> AppError:
    retry = max(1, int((resets - now.astimezone(UTC)).total_seconds()))
    messages = {
        "user_messages": "You have used today's message allowance for the assistant.",
        "user_tokens": "You have used today's token allowance for the assistant.",
        "global": "The assistant has reached its shared daily spending limit. Try again tomorrow.",
    }
    return BudgetExceededError(
        messages[kind],
        details={"kind": kind, "limit": limit, "used": used, "resets_at": resets.isoformat()},
        headers={"Retry-After": str(retry)},
    )


async def reserve(
    session: AsyncSession,
    user_id: object,
    settings: Settings,
    *,
    request_id: str | None = None,
    now: datetime | None = None,
) -> AssistantUsage:
    """Atomically check every limit and record a reservation, or raise BudgetExceededError.
    The caller commits. The lock is released at commit or rollback."""
    now = now or datetime.now(UTC)
    day, resets = _day(now)
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
    messages, tokens, global_cost = await _sums(session, user_id, day)

    if messages + 1 > settings.ASSISTANT_USER_DAILY_MESSAGES:
        raise _refuse(
            "user_messages", settings.ASSISTANT_USER_DAILY_MESSAGES, messages, resets, now
        )
    remaining = settings.ASSISTANT_USER_DAILY_TOKENS - tokens
    size = min(settings.ASSISTANT_REQUEST_TOKEN_CAP, remaining)
    if size < MIN_USEFUL_TOKENS:
        raise _refuse("user_tokens", settings.ASSISTANT_USER_DAILY_TOKENS, tokens, resets, now)
    # Worst case every reserved token is billed at the output price.
    reserved_cost = cost_micro_usd(settings, 0, size)
    ceiling = int(settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD * 1_000_000)
    if global_cost + reserved_cost > ceiling:
        raise _refuse("global", ceiling / 1_000_000, global_cost / 1_000_000, resets, now)

    row = AssistantUsage(
        user_id=user_id,
        day=day,
        status="reserved",
        model=settings.ASSISTANT_MODEL,
        reserved_tokens=size,
        reserved_cost_micro_usd=reserved_cost,
        request_id=request_id,
    )
    session.add(row)
    await session.flush()
    return row


async def finalise(
    session: AsyncSession,
    usage_id: object,
    settings: Settings,
    *,
    input_tokens: int,
    output_tokens: int,
) -> None:
    row = await session.get(AssistantUsage, usage_id)
    if row is None or row.status != "reserved":
        return
    row.status = "finalised"
    row.input_tokens = max(0, input_tokens)
    row.output_tokens = max(0, output_tokens)
    row.cost_micro_usd = cost_micro_usd(settings, row.input_tokens, row.output_tokens)
    row.finished_at = datetime.now(UTC)


async def release(session: AsyncSession, usage_id: object) -> None:
    """No model call was made: the reservation costs nothing and does not count as a message."""
    row = await session.get(AssistantUsage, usage_id)
    if row is not None and row.status == "reserved":
        row.status = "released"
        row.finished_at = datetime.now(UTC)
