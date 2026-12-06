"""The model boundary. The engine talks to `LLMClient`; production uses the official
Anthropic SDK, tests use scripted stand-ins, so no test ever calls the real API."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import anthropic

from app.core.config import Settings

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """A failure the user should hear about as 'the assistant is unavailable'."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code  # not_configured | timeout | api_error | declined


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class LLMTurn:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str  # end_turn | tool_use | max_tokens | refusal | other
    input_tokens: int
    output_tokens: int
    # Blocks to send back unchanged as the assistant turn (text, tool_use, thinking).
    assistant_content: list[Any] = field(default_factory=list)
    model: str = ""


TextSink = Callable[[str], Awaitable[None]]


class LLMClient(Protocol):
    model: str

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn: ...


class AnthropicLLM:
    """One streamed Messages API call per turn, via the official SDK."""

    def __init__(self, settings: Settings, *, http_client: Any | None = None) -> None:
        key = settings.ANTHROPIC_API_KEY.get_secret_value()
        if not key:
            raise LLMError("not_configured")
        self.model = settings.ASSISTANT_MODEL
        # `http_client` exists so tests can supply a mock transport: the SDK's own HTTP layer
        # (httpx2) is not intercepted by respx, so without it a test would reach the network.
        self._client = anthropic.AsyncAnthropic(
            api_key=key,
            timeout=settings.ASSISTANT_TIMEOUT_SECONDS,
            max_retries=1,
            http_client=http_client,
        )

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        try:
            async with self._client.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=cast(Any, messages),
                tools=cast(Any, tools),
            ) as stream:
                async for piece in stream.text_stream:
                    await on_text(piece)
                final = await stream.get_final_message()
        except anthropic.APITimeoutError as exc:
            raise LLMError("timeout") from exc
        except anthropic.APIError as exc:
            logger.warning("Assistant model call failed: %s", type(exc).__name__)
            raise LLMError("api_error") from exc
        usage = final.usage
        used_in = (
            usage.input_tokens
            + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
            + (getattr(usage, "cache_read_input_tokens", 0) or 0)
        )
        text = "".join(b.text for b in final.content if b.type == "text")
        calls = [
            ToolCall(b.id, b.name, dict(b.input) if isinstance(b.input, dict) else {})
            for b in final.content
            if b.type == "tool_use"
        ]
        stop = final.stop_reason or "other"
        return LLMTurn(
            text=text,
            tool_calls=calls,
            stop_reason=stop
            if stop in {"end_turn", "tool_use", "max_tokens", "refusal"}
            else "other",
            input_tokens=used_in,
            output_tokens=usage.output_tokens,
            assistant_content=list(final.content),
            model=getattr(final, "model", self.model),
        )


def make_llm(settings: Settings) -> LLMClient | None:
    """None when the assistant is not configured (no key and no test mock)."""
    if settings.ENV == "test" and settings.ASSISTANT_MOCK:
        from app.services.assistant.mock import MockLLM

        return MockLLM()
    if not settings.ANTHROPIC_API_KEY.get_secret_value():
        return None
    return AnthropicLLM(settings)
