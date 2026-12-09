"""The Anthropic adapter, driven through the real SDK against a mocked HTTP stream.

The SDK's HTTP layer is httpx2, which respx does not intercept, so every client here is given a
mock transport: nothing can leave the machine. tests/conftest.py additionally points the SDK at
a closed local port as a backstop for any client built without one.
"""

import json
import os
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.assistant.llm import AnthropicLLM, LLMError, LLMTurn, make_llm

Handler = Callable[[httpx2.Request], httpx2.Response]
Event = tuple[str, dict[str, Any]]


def settings(**kw: Any) -> Settings:
    return Settings(ENV="test", ANTHROPIC_API_KEY=SecretStr("sk-test-not-real"), **kw)


def llm_with(handler: Handler) -> tuple[AnthropicLLM, list[httpx2.Request]]:
    seen: list[httpx2.Request] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return handler(request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(record))
    return AnthropicLLM(settings(), http_client=client), seen


def sse(*events: Event) -> bytes:
    return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events).encode()


def stream_response(body: bytes) -> Handler:
    return lambda _: httpx2.Response(
        200, content=body, headers={"content-type": "text/event-stream"}
    )


def message_start(input_tokens: int = 25) -> Event:
    return (
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": input_tokens, "output_tokens": 1},
            },
        },
    )


def text_block(index: int, *pieces: str) -> list[Event]:
    start = {"type": "text", "text": ""}
    events: list[Event] = [
        (
            "content_block_start",
            {"type": "content_block_start", "index": index, "content_block": start},
        )
    ]
    for piece in pieces:
        delta = {"type": "text_delta", "text": piece}
        events.append(
            ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta})
        )
    events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    return events


def finish(stop: str, output_tokens: int) -> list[Event]:
    delta = {"stop_reason": stop, "stop_sequence": None}
    return [
        (
            "message_delta",
            {"type": "message_delta", "delta": delta, "usage": {"output_tokens": output_tokens}},
        ),
        ("message_stop", {"type": "message_stop"}),
    ]


async def collect(llm: AnthropicLLM) -> tuple[list[str], LLMTurn]:
    got: list[str] = []

    async def sink(piece: str) -> None:
        got.append(piece)

    turn = await llm.turn(
        system="s",
        messages=[{"role": "user", "content": "hi"}],
        tools=[],
        max_tokens=100,
        on_text=sink,
    )
    return got, turn


async def test_streams_text_and_reports_usage() -> None:
    body = sse(message_start(), *text_block(0, "Hello ", "world."), *finish("end_turn", 12))
    llm, seen = llm_with(stream_response(body))
    got, turn = await collect(llm)
    assert got == ["Hello ", "world."]
    assert turn.text == "Hello world." and turn.stop_reason == "end_turn"
    assert turn.input_tokens == 25 and turn.output_tokens == 12
    assert len(seen) == 1 and seen[0].url.path == "/v1/messages"
    request = json.loads(seen[0].content)
    assert request["model"] == "claude-sonnet-5-5" and request["stream"] is True
    assert request["max_tokens"] == 100 and request["system"] == "s"
    assert "temperature" not in request  # sampling parameters are rejected by current models
    assert seen[0].headers["x-api-key"] == "sk-test-not-real"


async def test_tool_use_blocks_are_returned_for_the_loop() -> None:
    tool_start = {"type": "tool_use", "id": "toolu_1", "name": "get_forecast", "input": {}}
    body = sse(
        message_start(40),
        *text_block(0, "Checking."),
        (
            "content_block_start",
            {"type": "content_block_start", "index": 1, "content_block": tool_start},
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": '{"skill": "py'},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": 'thon"}'},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 1}),
        *finish("tool_use", 30),
    )
    llm, _ = llm_with(stream_response(body))
    _, turn = await collect(llm)
    assert turn.stop_reason == "tool_use"
    assert [(c.id, c.name, c.input) for c in turn.tool_calls] == [
        ("toolu_1", "get_forecast", {"skill": "python"})
    ]
    assert len(turn.assistant_content) == 2  # text + tool_use, replayable unchanged


async def test_a_refusal_stop_reason_is_surfaced() -> None:
    body = sse(message_start(), *text_block(0, "No."), *finish("refusal", 3))
    llm, _ = llm_with(stream_response(body))
    _, turn = await collect(llm)
    assert turn.stop_reason == "refusal"


async def test_server_errors_become_a_generic_unavailable_error() -> None:
    llm, seen = llm_with(lambda _: httpx2.Response(500, json={"error": {"message": "boom SECRET"}}))
    with pytest.raises(LLMError) as exc:
        await collect(llm)
    assert exc.value.code == "api_error" and "SECRET" not in str(exc.value)
    assert len(seen) == 2  # one retry, then give up


async def test_timeouts_are_reported_as_timeouts() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    llm, _ = llm_with(slow)
    with pytest.raises(LLMError) as exc:
        await collect(llm)
    assert exc.value.code == "timeout"


def test_no_key_means_no_client_and_the_mock_is_test_only() -> None:
    assert make_llm(Settings(ENV="test")) is None
    assert make_llm(Settings(ENV="development")) is None
    assert isinstance(make_llm(settings()), AnthropicLLM)
    mock = make_llm(Settings(ENV="test", ASSISTANT_MOCK=True))
    assert mock is not None and mock.model == "mock-assistant"
    with pytest.raises(ValueError):
        Settings(ENV="development", ASSISTANT_MOCK=True)
    with pytest.raises(LLMError):
        AnthropicLLM(Settings(ENV="test"))


def test_the_suite_cannot_reach_the_real_api() -> None:
    assert os.environ["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:9"
