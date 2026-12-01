"""Contact details: which kinds are present (for the ATS checks) and where they are (so they
can be masked before any text leaves the platform). The values themselves are never stored
outside the resume text."""

import re
from dataclasses import dataclass

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# International (+91 98765 43210, +1 (555) 123-4567) or 10-digit national numbers.
PHONE = re.compile(
    # Bounded by non-digits (not word boundaries): OCR can run a number straight into the next
    # word ("+91-9876543210name@mail.com").
    r"(?<![\d+])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?\d{3,5}[\s.-]?\d{3,4}[\s.-]?\d{0,4}(?!\d)"
)
LINKEDIN = re.compile(r"(?i)\b(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/[^\s,;|]+")
GITHUB = re.compile(r"(?i)\b(?:https?://)?github\.com/[^\s,;|]+")
URL = re.compile(r"(?i)\bhttps?://[^\s,;|]+|\bwww\.[^\s,;|]+")


@dataclass(frozen=True)
class Contacts:
    email: bool
    phone: bool
    linkedin: bool
    github: bool
    other_link: bool
    spans: tuple[tuple[int, int], ...]  # every detected contact value, for masking


def _phone_like(value: str) -> bool:
    digits = sum(c.isdigit() for c in value)
    return 10 <= digits <= 15


def detect(text: str) -> Contacts:
    spans: list[tuple[int, int]] = []
    found = {}
    for key, pattern in (("email", EMAIL), ("linkedin", LINKEDIN), ("github", GITHUB)):
        matches = list(pattern.finditer(text))
        found[key] = bool(matches)
        spans.extend(m.span() for m in matches)
    phones = [m for m in PHONE.finditer(text) if _phone_like(m.group())]
    spans.extend(m.span() for m in phones)
    taken = set(spans)
    others = [
        m for m in URL.finditer(text) if not any(m.start() < e and s < m.end() for s, e in taken)
    ]
    spans.extend(m.span() for m in others)
    return Contacts(
        email=found["email"],
        phone=bool(phones),
        linkedin=found["linkedin"],
        github=found["github"],
        other_link=bool(others),
        spans=tuple(sorted(set(spans))),
    )


def mask(text: str, spans: tuple[tuple[int, int], ...]) -> str:
    """Replace contact values with placeholders (length is not preserved)."""
    out, last = [], 0
    for start, end in sorted(spans):
        if start < last:
            continue
        out.append(text[last:start])
        out.append("[contact]")
        last = end
    out.append(text[last:])
    return "".join(out)
