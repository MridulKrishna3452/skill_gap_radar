"""Written feedback on a resume from Claude, grounded only in the extracted structure.

What Claude receives: the section names that were found, the skills extracted, the
rule-based check results and, when the student has set one, the target role with its most
demanded skills. It never receives the resume text or any contact details. Scores are
computed deterministically elsewhere; Claude only writes suggestions.

Feedback is optional. Without an API key, or on any API error, timeout, refusal or malformed
reply, the result says "unavailable" with a reason, and the rest of the analysis is
unaffected.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import anthropic
from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings

logger = logging.getLogger(__name__)
FeedbackStatus = Literal["ok", "unavailable"]
MAX_ITEMS = 6
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = (
    "You review student resumes for technology jobs in India. You are given only a structured "
    "summary of one resume: which sections it has, which skills were extracted from it, the "
    "results of automated checks, and optionally the student's target role and the skills "
    "employers ask for most in that role. You do not see the resume text. Base every "
    "statement on the summary; do not invent experience, employers, numbers or skills that "
    "are not listed. Do not give a score. Write short, specific, actionable sentences in plain "
    "English, addressed to the student. When text_source is 'ocr' or 'mixed', the text was read "
    "from an image, so do not comment on spelling or formatting."
)


class FeedbackItem(BaseModel):
    area: str = Field(description="Which part of the resume this is about, e.g. 'Projects'")
    suggestion: str = Field(description="One concrete change, in one or two sentences")


class FeedbackOut(BaseModel):
    summary: str = Field(description="Two sentences at most on the resume's overall state")
    strengths: list[str] = Field(description="What already works, grounded in the summary")
    improvements: list[FeedbackItem] = Field(description="Most important changes first")


@dataclass
class FeedbackResult:
    status: FeedbackStatus
    reason: str | None = None  # not_configured | api_error | timeout | refused | invalid_response
    model: str | None = None
    summary: str | None = None
    strengths: list[str] = field(default_factory=list)
    improvements: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "model": self.model,
            "summary": self.summary,
            "strengths": self.strengths,
            "improvements": self.improvements,
        }


@dataclass(frozen=True)
class FeedbackInput:
    """Everything Claude may see. Built from the analysis; contains no free text from the
    resume."""

    sections: list[str]
    skills: list[str]
    checks: list[dict[str, Any]]
    target_role: str | None = None
    role_top_skills: list[str] = field(default_factory=list)
    missing_role_skills: list[str] = field(default_factory=list)
    text_source: str = "text"  # text | ocr | mixed: OCR text may contain recognition errors

    def as_prompt(self) -> str:
        payload = {
            "sections_found": self.sections,
            "skills_extracted": self.skills,
            "checks": [
                {"id": c["id"], "passed": c["passed"], "found": c["message"]} for c in self.checks
            ],
            "target_role": self.target_role,
            "role_most_demanded_skills": self.role_top_skills,
            "role_skills_not_on_resume": self.missing_role_skills,
            "text_source": self.text_source,
        }
        return (
            "Resume summary (JSON):\n"
            + json.dumps(payload, ensure_ascii=False, sort_keys=True)
            + f"\n\nGive at most {MAX_ITEMS} strengths and {MAX_ITEMS} improvements."
        )


class MessagesClient(Protocol):
    """The part of the Anthropic client used here (replaced by a fake in tests)."""

    @property
    def beta(self) -> Any: ...


def _schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "strengths": {"type": "array", "items": {"type": "string"}},
            "improvements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"area": {"type": "string"}, "suggestion": {"type": "string"}},
                    "required": ["area", "suggestion"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["summary", "strengths", "improvements"],
        "additionalProperties": False,
    }


def make_client(settings: Settings) -> MessagesClient | None:
    # The test-only Cowork mock enables suggestions for Cowork sessions but must
    # never enable the unrelated resume-analysis Anthropic client.
    if not settings.ANTHROPIC_API_KEY.get_secret_value():
        return None
    client: MessagesClient = anthropic.AsyncAnthropic(
        api_key=settings.ANTHROPIC_API_KEY.get_secret_value(),
        timeout=settings.FEEDBACK_TIMEOUT_SECONDS,
        max_retries=2,
    )
    return client


async def generate(
    client: MessagesClient | None, settings: Settings, data: FeedbackInput
) -> FeedbackResult:
    if client is None:
        return FeedbackResult("unavailable", reason="not_configured")
    model = settings.ANTHROPIC_MODEL
    try:
        response = await client.beta.messages.create(
            model=model,
            max_tokens=4000,
            # On a policy decline the API re-runs the request on a fallback model it picks.
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": _schema()},
            },
            system=SYSTEM,
            messages=[{"role": "user", "content": data.as_prompt()}],
        )
    except anthropic.APITimeoutError:
        logger.warning("Resume feedback timed out")
        return FeedbackResult("unavailable", reason="timeout", model=model)
    except anthropic.APIError as exc:
        logger.warning("Resume feedback failed: %s", type(exc).__name__)
        return FeedbackResult("unavailable", reason="api_error", model=model)
    served_by = getattr(response, "model", model)
    if getattr(response, "stop_reason", None) == "refusal":
        return FeedbackResult("unavailable", reason="refused", model=served_by)
    text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
    try:
        parsed = FeedbackOut.model_validate(json.loads(text or ""))
    except (json.JSONDecodeError, ValidationError):
        logger.warning("Resume feedback reply did not match the schema")
        return FeedbackResult("unavailable", reason="invalid_response", model=served_by)
    return FeedbackResult(
        "ok",
        model=served_by,
        summary=parsed.summary.strip()[:600],
        strengths=[s.strip()[:300] for s in parsed.strengths if s.strip()][:MAX_ITEMS],
        improvements=[
            {"area": i.area.strip()[:60], "suggestion": i.suggestion.strip()[:400]}
            for i in parsed.improvements
            if i.suggestion.strip()
        ][:MAX_ITEMS],
    )
