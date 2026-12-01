"""The resume analysis pipeline, as a pure function: bytes in, structured analysis out.

No database, no network: the same function serves the worker task, the CLI, tests, and any
future feature that analyses a resume (e.g. a review against one chosen job).
"""

from dataclasses import dataclass, field
from typing import Any

from app.services.extraction.extractor import SkillExtractor
from app.services.resume.ats import Check, run_checks
from app.services.resume.contacts import Contacts, detect
from app.services.resume.sections import Section, segment
from app.services.resume.text import OcrSettings, ResumeText, extract_text
from app.services.resume.validation import ResumeKind

ANALYZER_VERSION = "2"  # 2: OCR for image-based PDF pages
# Skills found in these sections count as stronger evidence than a passing mention.
STRONG_SECTIONS = ("skills", "experience", "projects")


@dataclass
class ResumeSkill:
    slug: str
    name: str
    skill_id: int
    implied: bool
    sections: list[str]
    evidence: list[dict[str, Any]] = field(default_factory=list)  # {section, start, end, text}

    def as_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "skill_id": self.skill_id,
            "implied": self.implied,
            "sections": self.sections,
            "evidence": self.evidence,
        }


@dataclass
class ResumeAnalysis:
    text: str
    pages: int
    sections: list[Section]
    contacts: Contacts
    skills: list[ResumeSkill]
    checks: list[Check]
    ats_score: int
    version: str
    source: ResumeText  # how the text was obtained (text layer or OCR), with OCR line spans

    def section_dicts(self) -> list[dict[str, Any]]:
        return [
            {"name": s.name, "heading": s.heading, "start": s.start, "end": s.end}
            for s in self.sections
        ]

    def contact_flags(self) -> dict[str, bool]:
        c = self.contacts
        return {
            "email": c.email,
            "phone": c.phone,
            "linkedin": c.linkedin,
            "github": c.github,
            "other_link": c.other_link,
        }

    @property
    def direct_skill_slugs(self) -> list[str]:
        return [s.slug for s in self.skills if not s.implied]


def extract_skills(
    text: str, sections: list[Section], extractor: SkillExtractor
) -> list[ResumeSkill]:
    """Skills per section, with evidence offsets into the whole resume text."""
    found: dict[str, ResumeSkill] = {}
    for section in sections:
        if section.name in ("header", "interests", "languages"):
            continue  # names, contact lines and hobbies are not skill evidence
        chunk = section.text(text)
        for item in extractor.extract([("description", chunk)], with_requirement=False):
            skill = extractor.skills[item.skill_id]
            entry = found.get(item.slug)
            if entry is None:
                entry = found[item.slug] = ResumeSkill(
                    item.slug, skill.name, item.skill_id, item.implied, []
                )
            entry.implied = entry.implied and item.implied
            if section.name not in entry.sections:
                entry.sections.append(section.name)
            for ev in item.evidence[:5]:
                entry.evidence.append(
                    {
                        "section": section.name,
                        "start": section.start + ev.start,
                        "end": section.start + ev.end,
                        "text": ev.text,
                    }
                )
    order = {name: i for i, name in enumerate(STRONG_SECTIONS)}
    return sorted(
        found.values(),
        key=lambda s: (s.implied, min(order.get(n, 9) for n in s.sections), s.name.lower()),
    )


def analyse(
    data: bytes,
    kind: ResumeKind,
    extractor: SkillExtractor,
    *,
    max_pages: int,
    max_unzipped: int,
    ocr_settings: OcrSettings | None = None,
) -> ResumeAnalysis:
    """Raises InvalidResumeError (including OcrQualityError) before producing anything, so a
    refused file never yields partial skills or scores."""
    doc = extract_text(data, kind, max_pages, max_unzipped, ocr_settings)
    sections = segment(doc.text)
    contacts = detect(doc.text)
    skills = extract_skills(doc.text, sections, extractor)
    checks, score = run_checks(doc.text, sections, contacts, doc.pages)
    return ResumeAnalysis(
        doc.text, doc.pages, sections, contacts, skills, checks, score, ANALYZER_VERSION, doc
    )
