"""Deterministic stand-in for Claude, used only when ENV=test and ASSISTANT_MOCK is set
(isolated browser E2E). It still goes through the real engine, tools and validators: it asks
for tools, then writes an answer by copying values out of the tool results."""

import json
import re
from typing import Any

from app.services.assistant.llm import LLMTurn, TextSink, ToolCall

_SKILLS = ("python", "sql", "docker", "kubernetes", "react", "java", "aws")


class MockLLM:
    model = "mock-assistant"

    async def turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        on_text: TextSink,
    ) -> LLMTurn:
        offered = {t["name"] for t in tools}
        results = _tool_results(messages)
        question = _question(messages)
        if not results:
            calls = [ToolCall("t1", "search_sources", {"query": question[:200] or "skills"})]
            lowered = question.lower()
            skill = next((s for s in _SKILLS if s in lowered), None)
            if skill and "forecast" in lowered:
                calls.append(ToolCall("t2", "get_forecast", {"skill": skill}))
            elif skill:
                calls.append(ToolCall("t2", "get_skill_demand", {"skill": skill}))
            if "gap" in lowered and "get_my_gap" in offered:
                calls.append(ToolCall("t3", "get_my_gap", {}))
            return LLMTurn("", calls, "tool_use", 120, 30, [], self.model)
        text = _compose(results)
        await on_text(text)
        return LLMTurn(
            text, [], "end_turn", 150 + len(text) // 4, 20 + len(text) // 4, [], self.model
        )


def _question(messages: list[dict[str, Any]]) -> str:
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], str):
            match = re.search(r"Student question:\n(.*?)(?:\n\n|$)", m["content"], re.S)
            return match.group(1) if match else m["content"]
    return ""


def _tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for block in m["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    try:
                        out.append(json.loads(block["content"]))
                    except (ValueError, TypeError):
                        continue
    return out


def _compose(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for r in results:
        if r.get("results"):
            top = r["results"][0]
            lines.append(f"{top['title']} is relevant to your question [{top['n']}].")
        elif "share_percent" in r and "skill" in r:
            lines.append(
                f"{r['skill']} appears in {r['share_percent']}% of postings in the last "
                f"{r['window_months']} months."
            )
        elif r.get("status") == "published":
            first = r["forecast"][0]
            lines.append(
                f"{r['skill']} is forecast at {first['predicted_share_percent']}% "
                f"(between {first['lower_percent']}% and {first['upper_percent']}%) "
                f"in {first['month']}."
            )
        elif r.get("status") in {"insufficient_data", "not_publishable"}:
            lines.append(
                f"There is no forecast for {r['skill']}: it needs "
                f"{r['required_months']} months of history."
            )
        elif r.get("top_priority_skills"):
            lines.append(f"Your top priority skill is {r['top_priority_skills'][0]['skill']}.")
        elif "note" in r:
            lines.append(str(r["note"]))
    return " ".join(lines) or "I do not have information on that."
