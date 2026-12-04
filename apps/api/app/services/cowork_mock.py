"""Deterministic Anthropic stand-in for isolated tests and browser E2E only."""

import json
from collections.abc import Callable
from typing import Any

from app.core.config import Settings


class MockProviderError(RuntimeError):
    """A stable provider failure used to exercise safe worker error handling."""


def mock_model_call(settings: Settings) -> Callable[[str, str], str] | None:
    """Return a deterministic model callable only when explicitly enabled in test settings."""
    scenario = settings.COWORK_AI_MOCK_SCENARIO
    if scenario is None:
        return None
    if settings.ENV != "test":
        # Defense in depth in case Settings construction is bypassed or later refactored.
        raise RuntimeError("Cowork mock provider requires ENV=test")

    def call(_system: str, prompt: str) -> str:
        if scenario == "provider_error":
            raise MockProviderError("simulated provider failure")
        if scenario == "malformed":
            return "{not-json"

        payload: Any = json.loads(prompt)
        evidence_rows = payload.get("evidence") if isinstance(payload, dict) else None
        if not isinstance(evidence_rows, list):
            return json.dumps({"suggestions": []})

        if scenario == "unsupported":
            count = 1
        elif scenario == "multiple":
            count = 3
        else:
            count = 1

        suggestions: list[dict[str, str]] = []
        for evidence in evidence_rows[:count]:
            if not isinstance(evidence, dict):
                continue
            span_id = evidence.get("span_id")
            requirement_id = evidence.get("requirement_id")
            quote = evidence.get("evidence")
            if (
                not isinstance(span_id, str)
                or not isinstance(requirement_id, str)
                or not isinstance(quote, str)
            ):
                continue
            replacement = (
                f"In {quote}" if scenario != "unsupported" else f"In {quote}, led 999% growth"
            )
            suggestions.append(
                {
                    "span_id": span_id,
                    "requirement_id": requirement_id,
                    "replacement": replacement,
                    "reason": "Rephrases only the selected source evidence.",
                }
            )
        return json.dumps({"suggestions": suggestions}, ensure_ascii=False)

    return call
