"""Rule-based ATS checks. Deterministic: the same resume always gets the same score, and the
score is never produced by an LLM.

Each check has a weight; the score is the weighted share of passed checks, 0-100. The rules
and weights are documented in docs/decisions.md ("Phase 3 design choices").
"""

import re
from dataclasses import asdict, dataclass
from typing import Any

from app.services.resume.contacts import Contacts
from app.services.resume.sections import Section

BULLET = re.compile(r"^\s*(?:[-*•▪◦●‣·]|\d{1,2}[.)])\s+")
# A quantified bullet names a number: 30%, 2M, 1,200, ₹5L, 3x, $10k, 15 users.
NUMBER = re.compile(r"\d")
MIN_WORDS, MAX_WORDS = 250, 1000
QUANTIFIED_SHARE = 0.3
MIN_BULLETS = 3


@dataclass(frozen=True)
class Check:
    id: str
    category: str  # contact | sections | content | length
    passed: bool
    weight: int
    message: str  # what was found, in plain words
    advice: str | None  # what to change, when it failed

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _bullets(text: str, sections: list[Section], names: set[str]) -> list[str]:
    """Achievement lines in the given sections: lines with a bullet marker when the section
    uses markers; otherwise lines of six or more words (prose written without markers)."""
    out: list[str] = []
    for s in sections:
        if s.name not in names:
            continue
        lines = [line.strip() for line in s.text(text).splitlines() if line.strip()]
        marked = [line for line in lines if BULLET.match(line)]
        out.extend(marked or [line for line in lines if len(line.split()) >= 6])
    return out


def run_checks(
    text: str, sections: list[Section], contacts: Contacts, pages: int
) -> tuple[list[Check], int]:
    names = {s.name for s in sections}
    words = len(text.split())
    bullets = _bullets(text, sections, {"experience", "projects"})
    quantified = [b for b in bullets if NUMBER.search(b)]
    share = len(quantified) / len(bullets) if bullets else 0.0
    checks = [
        Check(
            "contact_email",
            "contact",
            contacts.email,
            10,
            "Email address found" if contacts.email else "No email address found",
            None if contacts.email else "Add a professional email address at the top.",
        ),
        Check(
            "contact_phone",
            "contact",
            contacts.phone,
            10,
            "Phone number found" if contacts.phone else "No phone number found",
            None if contacts.phone else "Add a phone number with the country code.",
        ),
        Check(
            "contact_profile",
            "contact",
            contacts.linkedin or contacts.github,
            5,
            "LinkedIn or GitHub link found"
            if contacts.linkedin or contacts.github
            else "No LinkedIn or GitHub link found",
            None
            if contacts.linkedin or contacts.github
            else "Add a LinkedIn or GitHub profile link.",
        ),
        Check(
            "section_education",
            "sections",
            "education" in names,
            15,
            "Education section found" if "education" in names else "No Education section",
            None if "education" in names else "Add an 'Education' section with a clear heading.",
        ),
        Check(
            "section_experience",
            "sections",
            bool(names & {"experience", "projects"}),
            15,
            "Experience or Projects section found"
            if names & {"experience", "projects"}
            else "No Experience or Projects section",
            None
            if names & {"experience", "projects"}
            else "Add 'Experience' or 'Projects' with what you built and the result.",
        ),
        Check(
            "section_skills",
            "sections",
            "skills" in names,
            15,
            "Skills section found" if "skills" in names else "No Skills section",
            None
            if "skills" in names
            else "Add a 'Skills' section that lists your tools and languages.",
        ),
        Check(
            "quantified_bullets",
            "content",
            len(bullets) >= MIN_BULLETS and share >= QUANTIFIED_SHARE,
            20,
            f"{len(quantified)} of {len(bullets)} experience/project lines include a number",
            None
            if len(bullets) >= MIN_BULLETS and share >= QUANTIFIED_SHARE
            else "Quantify results: users, % improvement, time saved, data size.",
        ),
        Check(
            "length",
            "length",
            MIN_WORDS <= words <= MAX_WORDS and pages <= 2,
            10,
            f"{words} words on {pages} page(s)",
            None
            if MIN_WORDS <= words <= MAX_WORDS and pages <= 2
            else f"Aim for {MIN_WORDS}-{MAX_WORDS} words on one or two pages.",
        ),
    ]
    total = sum(c.weight for c in checks)
    score = round(100 * sum(c.weight for c in checks if c.passed) / total)
    return checks, score
