"""Resume section segmentation with character offsets.

A line is a heading when it is short and, ignoring punctuation and case, is one of the known
heading phrases ("Work Experience", "TECHNICAL SKILLS:", "Projects"). Text before the first
heading is the header (name and contact details). Sections keep [start, end) offsets into the
resume text, so evidence and highlights can point back at the original.
"""

import re
from dataclasses import dataclass

# Canonical section -> heading phrases (lower-case, punctuation removed).
HEADINGS: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "profile",
        "professional profile",
        "objective",
        "career objective",
        "about me",
        "about",
        "career summary",
    ),
    "education": (
        "education",
        "academic background",
        "academics",
        "educational qualifications",
        "qualifications",
        "academic qualifications",
        "education and training",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "work history",
        "internships",
        "internship",
        "internship experience",
        "industry experience",
        "relevant experience",
    ),
    "projects": (
        "projects",
        "academic projects",
        "personal projects",
        "key projects",
        "project experience",
        "selected projects",
        "major projects",
    ),
    "skills": (
        "skills",
        "technical skills",
        "key skills",
        "core skills",
        "core competencies",
        "skills and tools",
        "technologies",
        "tech stack",
        "technical proficiency",
        "skill set",
        "skills summary",
        "areas of expertise",
    ),
    "certifications": (
        "certifications",
        "certificates",
        "licenses and certifications",
        "courses",
        "online courses",
        "courses and certifications",
        "certifications and courses",
        "achievements and certifications",
        "certifications and achievements",
        "awards and certifications",
    ),
    "achievements": (
        "achievements",
        "awards",
        "honors",
        "honours",
        "awards and achievements",
        "accomplishments",
        "scholarships",
        "achievements and awards",
        "leadership and achievements",
        "achievements and leadership",
        "honors and awards",
        "honours and awards",
    ),
    "publications": ("publications", "research", "papers", "research experience"),
    "activities": (
        "extracurricular activities",
        "activities",
        "leadership",
        "positions of responsibility",
        "volunteering",
        "volunteer experience",
        "extra curricular activities",
        "co-curricular activities",
    ),
    "languages": ("languages", "languages known"),
    "interests": ("interests", "hobbies", "hobbies and interests"),
}
_LOOKUP = {phrase: name for name, phrases in HEADINGS.items() for phrase in phrases}
_COMPACT = {phrase.replace(" ", ""): name for phrase, name in _LOOKUP.items()}
_STRIP = re.compile(r"[^a-z& ]+")
MAX_HEADING_CHARS = 48


@dataclass(frozen=True)
class Section:
    name: str  # canonical name, or "header" for text before the first heading
    heading: str | None  # the heading as written
    start: int  # offset of the first content character (after the heading line)
    end: int

    def text(self, document: str) -> str:
        return document[self.start : self.end]


def heading_name(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > MAX_HEADING_CHARS:
        return None
    key = " ".join(_STRIP.sub(" ", stripped.lower()).replace("&", " and ").split())
    # OCR sometimes drops the space in a heading ("TECHNICALSKILLS"): also match without spaces.
    return _LOOKUP.get(key) or _COMPACT.get(key.replace(" ", ""))


def segment(text: str) -> list[Section]:
    sections: list[Section] = []
    current_name, current_heading, current_start = "header", None, 0
    offset = 0
    for line in text.split("\n"):
        line_end = offset + len(line)
        name = heading_name(line)
        if name is not None:
            sections.append(Section(current_name, current_heading, current_start, offset))
            current_name, current_heading = name, line.strip()
            current_start = min(line_end + 1, len(text))
        offset = line_end + 1
    sections.append(Section(current_name, current_heading, current_start, len(text)))
    # Drop empty spans (e.g. no header text before the first heading).
    return [s for s in sections if text[s.start : s.end].strip() or s.heading]


def present(sections: list[Section]) -> set[str]:
    return {s.name for s in sections}
