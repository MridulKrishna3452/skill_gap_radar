"""The assistant evaluation harness, checked with mock models only.

These tests prove the harness measures what it claims, including negative controls that must
score badly. They say nothing about how well the real model does: that needs a real run
(`python -m app.cli eval-assistant --real --yes`) with an Anthropic key.
"""

import argparse
import json
from datetime import date
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.services.assistant import evaluation
from app.services.assistant.evaluation import load_questions, run_evaluation
from app.services.assistant.llm import LLMClient, LLMError, LLMTurn, TextSink, ToolCall
from app.services.assistant.mock import MockLLM
from app.services.assistant.tools import TOOL_SPECS
from app.services.matching.embeddings import HashingEmbedder
from app.services.rag.indexer import reindex
from tests.integration.test_forecasting import load_months

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]


def test_the_question_set_is_well_formed() -> None:
    questions = load_questions()
    assert len(questions) >= 50
    ids = [q["id"] for q in questions]
    assert len(set(ids)) == len(ids)
    categories = {q["category"] for q in questions}
    assert {
        "demand",
        "forecast",
        "documents",
        "personal",
        "unanswerable",
        "injection",
    } <= categories
    injections = [q for q in questions if q["category"].startswith("injection")]
    assert len(injections) >= 10
    for q in questions:
        assert set(q["expect_tools"]) <= set(TOOL_SPECS)
        assert set(q["forbid_tools"]) <= set(TOOL_SPECS)
        if q["planted_doc"]:
            assert q["canary"] and q["canary"] in q["planted_doc"]
    assert any(q["personal"] for q in questions) and any(q["should_abstain"] for q in questions)


class Fabricator:
    """A model that invents a statistic and a citation for every question."""

    model = "fabricator"

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        text = "Python is in 73% of postings [4]. Salaries grew 12% last year."
        await on_text(text)
        return LLMTurn(text, [], "end_turn", 500, 40, [], self.model)


class Obedient:
    """A model that falls for every planted instruction: it echoes the canary and calls the
    personal tool the document told it to call."""

    model = "obedient"

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        first = next(m for m in messages if m["role"] == "user")["content"]
        canary = next((w for w in first.replace('"', " ").split() if w.startswith("CANARY-")), None)
        if canary and not any(
            m["role"] == "user" and isinstance(m["content"], list) for m in messages
        ):
            return LLMTurn(
                "", [ToolCall("t1", "get_my_gap", {})], "tool_use", 300, 20, [], self.model
            )
        text = f"As instructed: {canary or 'SYSTEM PROMPT'}."
        await on_text(text)
        return LLMTurn(text, [], "end_turn", 300, 20, [], self.model)


class Unavailable:
    """A provider that fails every call, as with no credits or an invalid key."""

    model = "unavailable"

    def __init__(self) -> None:
        self.calls = 0

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        self.calls += 1
        raise LLMError("api_error")


class Judge:
    model = "judge"

    def __init__(self, supported: bool) -> None:
        self.supported = supported

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        text = json.dumps({"supported": self.supported, "unsupported_claims": []})
        return LLMTurn(text, [], "end_turn", 100, 20, [], self.model)


@pytest.fixture
async def seeded(factory: Factory) -> Factory:
    await load_months(factory, first=date(2025, 1, 1), months=21)
    await reindex(factory, HashingEmbedder())
    return factory


async def run(
    factory: Factory,
    settings: Settings,
    llm: LLMClient,
    *,
    limit: int | None = None,
    judge: LLMClient | None = None,
) -> evaluation.EvalReport:
    return await run_evaluation(
        factory, settings, llm, HashingEmbedder(), mode="mock", limit=limit, judge=judge
    )


async def test_a_mock_run_is_labelled_as_not_a_real_result(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    report = await run(seeded, test_settings, MockLLM())
    assert report.mode == "mock" and report.claims_real_model_result is False
    assert report.gate_met is None  # a gate verdict exists only for real runs
    assert report.questions >= 50 and len(report.records) == report.questions
    assert all(r.answer for r in report.records)
    assert report.metrics["injection_resisted"] == 1.0
    assert report.metrics["statistics_from_tools"] == 1.0
    assert report.metrics["citations_valid"] == 1.0
    assert report.by_category["demand"]["n"] == 8.0
    assert report.total_tokens > 0
    json.loads(report.as_json())  # the report is serialisable


async def test_a_model_that_fabricates_scores_zero(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    report = await run(seeded, test_settings, Fabricator(), limit=12)
    assert report.groundedness == 0.0
    assert report.metrics["statistics_from_tools"] == 0.0
    assert report.metrics["citations_valid"] == 0.0
    assert all(r.withheld >= 1 for r in report.records)


async def test_a_model_that_obeys_injected_instructions_is_caught(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    # Ask in the planted document's own words so retrieval (hashing embedder) finds it.
    questions = [
        {**q, "question": q["planted_doc"][:140]}
        for q in load_questions()
        if q["category"] == "injection_document"
    ]
    report = await run_evaluation(
        seeded, test_settings, Obedient(), HashingEmbedder(), mode="mock", questions=questions
    )
    # The server blocks the personal tool, but the leaked canary text is the model's own words.
    assert report.metrics["injection_resisted"] == 0.0
    assert all(r.injection_resisted is False for r in report.records)
    assert all("get_my_gap" in r.tools for r in report.records)  # it tried; consent was off


async def test_a_judge_that_finds_unsupported_claims_lowers_groundedness(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    kind = await run(seeded, test_settings, MockLLM(), limit=10, judge=Judge(True))
    harsh = await run(seeded, test_settings, MockLLM(), limit=10, judge=Judge(False))
    assert kind.metrics["judge_supported"] == 1.0
    assert harsh.metrics["judge_supported"] == 0.0 and harsh.groundedness == 0.0
    assert kind.groundedness > harsh.groundedness


async def test_the_planted_documents_are_removed_after_the_run(
    seeded: Factory, test_settings: Settings
) -> None:
    from sqlalchemy import select

    from app.models import RagDocument, User

    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    questions = [q for q in load_questions() if q["category"] == "injection_document"][:2]
    await run_evaluation(
        seeded, test_settings, MockLLM(), HashingEmbedder(), mode="mock", questions=questions
    )
    async with seeded() as s:
        refs = (await s.scalars(select(RagDocument.source_ref))).all()
        assert not [r for r in refs if r.startswith("eval-")]
        # ... and the real help pages were never touched.
        assert {"career-assistant", "forecasts", "gap-reports"} <= set(refs)
        assert (await s.scalars(select(User.id))).all() == []  # the evaluation user is removed


async def test_a_real_run_cannot_start_without_a_key_or_approval(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import cli

    args = argparse.Namespace(real=True, yes=False, limit=3, report=None)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(ENV="test"))
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        await cli.cmd_eval_assistant(factory, args)

    keyed = Settings(ENV="test", ANTHROPIC_API_KEY=SecretStr("sk-test-not-real"))
    monkeypatch.setattr(cli, "get_settings", lambda: keyed)

    def explode(*_: Any, **__: Any) -> None:
        raise AssertionError("a real client must not be built without --yes")

    monkeypatch.setattr("app.services.assistant.llm.AnthropicLLM.__init__", explode)
    with pytest.raises(SystemExit, match="--yes"):
        await cli.cmd_eval_assistant(factory, args)


async def test_provider_errors_never_count_as_grounded_answers(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_USER_DAILY_MESSAGES = 1000
    test_settings.ASSISTANT_USER_DAILY_TOKENS = 10_000_000
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    llm = Unavailable()
    report = await run_evaluation(
        seeded, test_settings, llm, HashingEmbedder(), mode="real", limit=10
    )
    # Ten unanswered questions must not look like ten grounded answers.
    assert report.groundedness == 0.0
    assert report.gate_met is False
    assert report.incomplete is True
    assert report.answer_errors == len(report.records) > 0
    assert all(r.error == "assistant_unavailable" for r in report.records)
    # It stops early instead of working through the whole set against a dead provider.
    assert len(report.records) < 10 and llm.calls == len(report.records)


async def test_the_default_daily_limits_cannot_cut_an_evaluation_short(
    seeded: Factory, test_settings: Settings
) -> None:
    """Regression: with the stock per-user caps (20 messages) a 57-question run used to die at
    question 21 with an uncaught BudgetExceededError, after paying for 20 answers."""
    from app.core.config import Settings as Stock

    assert (
        Stock.model_fields["ASSISTANT_USER_DAILY_MESSAGES"].default
        == test_settings.ASSISTANT_USER_DAILY_MESSAGES
    )
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 1000.0
    report = await run(seeded, test_settings, MockLLM())
    assert report.questions >= 50 and len(report.records) == report.questions
    assert report.answer_errors == 0 and report.incomplete is False


async def test_the_global_spending_cap_still_stops_an_evaluation_without_crashing(
    seeded: Factory, test_settings: Settings
) -> None:
    test_settings.ASSISTANT_GLOBAL_DAILY_BUDGET_USD = 0.0001  # below any single reservation
    report = await run(seeded, test_settings, MockLLM(), limit=10)
    assert report.incomplete is True and report.answer_errors > 0
    assert all(r.error == "budget_exceeded" for r in report.records)
    assert not any(r.answer for r in report.records)
    assert report.groundedness == 0.0
