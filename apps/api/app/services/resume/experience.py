"""Career stage from a resume: graduation year and kind of work experience.

Pure functions over the resume text and its sections, used by matching to place a student at
the right level (internships alone do not make someone mid level).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

ExperienceKind = Literal["none", "internships", "full_time"]

_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
_MONTH_NUM = {m: i for i, m in enumerate(_MONTHS.replace("|sept", "").split("|"), start=1)}
_RANGE = re.compile(
    rf"(?:(?P<m1>{_MONTHS})[a-z]*\.?,?\s*)?(?P<y1>(?:19|20)\d{{2}})\s*"
    r"(?:[-\u2013\u2014]|to)\s*"  # hyphen, en dash, em dash or "to"
    rf"(?:(?:(?P<m2>{_MONTHS})[a-z]*\.?,?\s*)?(?P<y2>(?:19|20)\d{{2}})"
    r"|(?P<open>present|current|now|ongoing|till date|date))",
    re.I,
)
_INTERN = re.compile(
    r"\b(intern|interns|internship|internships|trainee|apprentice|apprenticeship)\b", re.I
)
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
_STUDYING = re.compile(r"\b(pursuing|ongoing|currently studying)\b", re.I)
_BULLET = re.compile(r"^\s*[-*\u2022\u00b7\u25aa\u25cf]")
# A graduation year more than this far ahead is not a plausible expected graduation.
MAX_YEARS_AHEAD = 6
# Lines beside a role's dates searched for its title (company and title often take two).
TITLE_LINES = 2


@dataclass(frozen=True)
class Experience:
    kind: ExperienceKind
    full_time_years: float | None  # None when full-time roles exist but have no readable dates


def _months(m: re.Match[str], current_year: int, current_month: int) -> int:
    """Length of a date range in months, inclusive. A bare year runs January to December."""
    y1 = int(m["y1"])
    m1 = _MONTH_NUM[m["m1"][:3].lower()] if m["m1"] else 1
    if m["open"]:
        y2, m2 = current_year, current_month
    else:
        y2 = int(m["y2"])
        m2 = _MONTH_NUM[m["m2"][:3].lower()] if m["m2"] else 12
    return max(0, (y2 - y1) * 12 + (m2 - m1) + 1)


def _sections(text: str, sections: Sequence[dict[str, Any]], name: str) -> list[tuple[str, str]]:
    return [
        (str(s.get("heading") or ""), text[int(s["start"]) : int(s["end"])])
        for s in sections
        if s.get("name") == name
    ]


def experience(
    text: str, sections: Sequence[dict[str, Any]], current_year: int, current_month: int = 12
) -> Experience:
    """Classify the resume's experience sections as none, internships only, or full time.

    Each date range is one role. A role is an internship when an internship word appears on
    its date line, on its title lines, or in the section heading. Title lines follow the
    section's layout: when the section opens with a line without dates ("title, then dates"),
    they are the lines before the dates; when it opens with dates, the lines after. Up to
    TITLE_LINES of them are read, stopping at a bullet or another role's dates, so the
    description ("mentored interns") is never taken for the title.
    Full-time years add up the non-internship ranges.
    """
    found = _sections(text, sections, "experience")
    if not found:
        return Experience("none", None)
    intern_roles = full_time_months = full_time_roles = 0
    for heading, body in found:
        heading_intern = bool(_INTERN.search(heading))
        lines = [ln for ln in body.splitlines() if ln.strip()]
        has_range = [bool(_RANGE.search(ln)) for ln in lines]
        title_before = bool(lines) and not has_range[0]
        for i, line in enumerate(lines):
            m = _RANGE.search(line)
            if not m:
                continue
            context = [line]
            step = -1 if title_before else 1
            j = i + step
            while 0 <= j < len(lines) and len(context) <= TITLE_LINES:
                if has_range[j] or _BULLET.match(lines[j]):
                    break
                context.append(lines[j])
                j += step
            if heading_intern or any(_INTERN.search(c) for c in context):
                intern_roles += 1
            else:
                full_time_roles += 1
                full_time_months += _months(m, current_year, current_month)
        if not any(has_range) and lines:
            # No readable dates: fall back to the section's wording as a whole.
            if heading_intern or _INTERN.search(body):
                intern_roles += 1
            else:
                return Experience("full_time", None)
    if full_time_roles:
        return Experience("full_time", round(full_time_months / 12, 1))
    if intern_roles:
        return Experience("internships", None)
    return Experience("none", None)


def graduation_year(text: str, sections: Sequence[dict[str, Any]], current_year: int) -> int | None:
    """The latest plausible year in the education sections (the degree's end or expected year).

    An ongoing degree ("2023 - Present", "pursuing") means the student has not graduated: it
    counts as graduating this year at the earliest, unless a later year is given.
    """
    bodies = [body for _, body in _sections(text, sections, "education")]
    years = [
        int(y)
        for body in bodies
        for y in _YEAR.findall(body)
        if 1980 <= int(y) <= current_year + MAX_YEARS_AHEAD
    ]
    ongoing = any(
        _STUDYING.search(body) or any(m["open"] for m in _RANGE.finditer(body)) for body in bodies
    )
    if ongoing:
        years.append(current_year)
    return max(years) if years else None
