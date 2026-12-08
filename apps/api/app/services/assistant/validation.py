"""Server-side checks on what the model says. The model is never trusted to be honest:

- Every number is compared with the numbers the tools returned. A statistic (a percentage, or
  a count of postings) must come from a tool; other numbers may also come from retrieved
  sources or from the user's own question.
- Every citation marker [n] must name a source that was actually retrieved in this request.
- Markdown images, links, HTML and bare URLs are stripped, so a hijacked answer cannot
  smuggle data out through a URL the browser would load.

A sentence that fails a check is withheld, never edited. Pure functions, no I/O.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

CITATION = re.compile(r"\[(\d{1,3})\]")
_ORDINAL = re.compile(r"^\s*(?:[-*]\s+)?\d{1,2}[.)]\s+", re.MULTILINE)
_UNIT = r"%|percent\b|per cent\b|percentage points?\b|postings?\b|jobs?\b|listings?\b|ads\b"
NUMBER = re.compile(rf"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(\s*(?:{_UNIT}))?", re.IGNORECASE)
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\((?:[^)]*)\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# A sentence ends at . ! ? followed by space, or at a newline. A lone digit before the period
# ("1. Learn ...") is a list number, not the end of a sentence.
_BOUNDARY = re.compile(r"(?<!\b\d\.)(?<=[.!?])\s+(?=[A-Z\[\d\"'(*#-])|(?<=\n)")


def sanitize(text: str) -> str:
    """Remove everything that could make a browser fetch or run something."""
    text = _IMAGE.sub("", text)
    text = _LINK.sub(
        lambda m: m.group(1) if not CITATION.fullmatch(f"[{m.group(1)}]") else "", text
    )
    text = _TAG.sub("", text)
    text = _URL.sub("", text)
    return _CONTROL.sub("", text)


def _parse(token: str) -> tuple[float, int]:
    cleaned = token.replace(",", "")
    decimals = len(cleaned.split(".")[1]) if "." in cleaned else 0
    return float(cleaned), decimals


def numbers_in(text: str) -> set[float]:
    """Every standalone number in free text (ordinals and citation markers excluded)."""
    cleaned = _ORDINAL.sub("", CITATION.sub("", text))
    found: set[float] = set()
    for match in NUMBER.finditer(cleaned):
        value, _ = _parse(match.group(1))
        found.add(value)
    return found


def numbers_in_json(value: Any) -> set[float]:
    """Numbers in a tool result: numeric values, a percentage form of every fraction, and the
    numbers inside strings (dates, labels)."""
    found: set[float] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, int | float):
        found.add(float(value))
        if isinstance(value, float) and 0.0 <= value <= 1.0:
            found.add(value * 100.0)
        return found
    if isinstance(value, str):
        return numbers_in(value)
    if isinstance(value, dict):
        for item in value.values():
            found |= numbers_in_json(item)
    elif isinstance(value, list | tuple):
        for item in value:
            found |= numbers_in_json(item)
    return found


def _close(n: float, decimals: int, allowed: Iterable[float]) -> bool:
    tolerance = 0.5 * 10.0**-decimals + 1e-9
    return any(abs(n - v) <= tolerance for v in allowed)


@dataclass
class Allowed:
    """What the answer may rely on. The engine adds to these as tools and searches run."""

    tool_numbers: set[float] = field(default_factory=set)
    source_numbers: set[float] = field(default_factory=set)
    user_numbers: set[float] = field(default_factory=set)
    sources: set[int] = field(default_factory=set)  # citation numbers that exist


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str | None = None  # unsupported_statistic | unsupported_number | invalid_citation
    citations: tuple[int, ...] = ()


def check_sentence(sentence: str, allowed: Allowed) -> Verdict:
    cited = tuple(int(m) for m in CITATION.findall(sentence))
    if any(n not in allowed.sources for n in cited):
        return Verdict(False, "invalid_citation")
    cleaned = _ORDINAL.sub("", CITATION.sub("", sentence))
    general = allowed.tool_numbers | allowed.source_numbers | allowed.user_numbers
    for match in NUMBER.finditer(cleaned):
        value, decimals = _parse(match.group(1))
        pool = allowed.tool_numbers if match.group(2) else general
        if not _close(value, decimals, pool):
            return Verdict(
                False, "unsupported_statistic" if match.group(2) else "unsupported_number"
            )
    return Verdict(True, None, cited)


class AnswerGuard:
    """Turns the model's token stream into verified, sanitised text, one sentence at a time.

    Text is released only after its sentence is complete and has passed `check_sentence`, so
    the user never sees an unverified number, even for an instant.
    """

    def __init__(self, allowed: Allowed) -> None:
        self.allowed = allowed
        self.withheld = 0
        self.reasons: dict[str, int] = {}
        self.citations_used: list[int] = []
        self._buffer = ""

    def feed(self, delta: str) -> list[str]:
        self._buffer += delta
        released: list[str] = []
        while True:
            match = _BOUNDARY.search(self._buffer)
            if match is None or match.end() == 0:
                break
            sentence, self._buffer = self._buffer[: match.end()], self._buffer[match.end() :]
            released.extend(self._release(sentence))
        return released

    def finish(self) -> list[str]:
        rest, self._buffer = self._buffer, ""
        return self._release(rest) if rest.strip() else []

    def _release(self, raw: str) -> list[str]:
        body = raw.rstrip()
        trailing = raw[len(body) :]
        if not body:
            return [raw] if raw else []
        clean = sanitize(body)  # first: numbers inside a stripped URL must not count
        verdict = check_sentence(clean, self.allowed)
        if not verdict.ok:
            self.withheld += 1
            self.reasons[verdict.reason or "unknown"] = (
                self.reasons.get(verdict.reason or "unknown", 0) + 1
            )
            return []
        for n in verdict.citations:
            if n not in self.citations_used:
                self.citations_used.append(n)
        return [clean + trailing] if clean.strip() else []
