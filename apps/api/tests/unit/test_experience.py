"""Career stage from a resume: internships vs full-time roles, graduation year, final level."""

import pytest

from app.services.matching.scoring import candidate_level
from app.services.resume.experience import Experience, experience, graduation_year
from app.services.resume.sections import segment


def _parse(text: str) -> tuple[str, list[dict[str, object]]]:
    secs = [
        {"name": s.name, "heading": s.heading, "start": s.start, "end": s.end}
        for s in segment(text)
    ]
    return text, secs


def _level(text: str, profile_year: int | None = None, year: int = 2026) -> str:
    """The same steps as matching's candidate profile."""
    body, secs = _parse(text)
    grad = profile_year or graduation_year(body, secs, year)
    work = experience(body, secs, year, 11)
    return candidate_level(grad, year, work.kind, work.full_time_years)


INTERNS = """Asha Example
EXPERIENCE
Machine Learning Intern, Example Labs
Jun 2025 - Aug 2025
- Built a classifier
Software Engineering Intern | Demo Corp | May 2024 \u2013 Jul 2024
- Wrote APIs
PROJECTS
Chatbot
"""

FULL_TIME = """Ravi Example
EXPERIENCE
Software Engineer, Example Corp
Jan 2021 - Dec 2023
- Built services
Data Analyst, Demo Ltd
Feb 2019 - Dec 2020
SKILLS
Python
"""

MIXED = """Name
EXPERIENCE
Backend Developer, Example Corp
Jul 2024 - Present
Summer Intern, Demo Ltd
Jun 2023 - Aug 2023
"""


def test_internships_only() -> None:
    body, secs = _parse(INTERNS)
    assert experience(body, secs, 2026, 11) == Experience("internships", None)
    assert _level(INTERNS) == "entry"  # was "mid" before the fix


def test_internship_heading_counts_for_its_roles() -> None:
    text = "N\nINTERNSHIP EXPERIENCE\nExample Labs\nJun 2025 - Aug 2025\nDemo Corp\n2024 - 2024\n"
    body, secs = _parse(text)
    assert experience(body, secs, 2026).kind == "internships"


def test_full_time_years_add_up() -> None:
    body, secs = _parse(FULL_TIME)
    work = experience(body, secs, 2026, 11)
    assert work.kind == "full_time"
    assert work.full_time_years == pytest.approx((36 + 23) / 12, abs=0.05)  # 4.9 years
    assert _level(FULL_TIME) == "mid"


def test_full_time_role_wins_over_internships_and_open_ranges_run_to_today() -> None:
    body, secs = _parse(MIXED)
    work = experience(body, secs, 2026, 11)
    assert work.kind == "full_time"
    assert work.full_time_years == pytest.approx(29 / 12, abs=0.05)  # Jul 2024 - Nov 2026
    assert _level(MIXED) == "mid"


def test_short_full_time_is_entry_and_long_is_senior() -> None:
    short = "N\nEXPERIENCE\nAnalyst, Example\nJan 2026 - Jun 2026\n"
    long = "N\nEXPERIENCE\nEngineer, Example\n2012 - 2025\n"
    assert _level(short) == "entry"
    assert _level(long) == "senior"


def test_no_experience_section() -> None:
    text = "N\nEDUCATION\nB.Tech Computer Science\nPROJECTS\nA project\n"
    body, secs = _parse(text)
    assert experience(body, secs, 2026) == Experience("none", None)
    assert _level(text) == "entry"


def test_experience_without_dates() -> None:
    interns = "N\nEXPERIENCE\nData Science Intern at Example Labs\n- Built dashboards\n"
    worked = "N\nEXPERIENCE\nSoftware Engineer at Example Corp\n- Built services\n"
    assert _level(interns) == "entry"
    body, secs = _parse(worked)
    assert experience(body, secs, 2026) == Experience("full_time", None)
    assert _level(worked) == "mid"  # full-time with no readable dates: as before


def test_graduation_year_from_education() -> None:
    text = (
        "N\nEDUCATION\nB.Tech, Example Institute 2022 - 2026\nClass XII, Example School 2022\n"
        "EXPERIENCE\nSoftware Engineer\n2010 - 2012\n"
    )
    body, secs = _parse(text)
    assert graduation_year(body, secs, 2026) == 2026  # latest year in education only
    assert graduation_year(body, secs, 2026) != 2012
    expected = "N\nEDUCATION\nB.E. Computer Engineering (expected 2028)\n"
    assert graduation_year(*_parse(expected), 2026) == 2028
    implausible = "N\nEDUCATION\nB.Tech 2022 - 2040\n"
    assert graduation_year(*_parse(implausible), 2026) == 2022  # 2040 is too far ahead
    assert graduation_year(*_parse("N\nPROJECTS\nX 2024\n"), 2026) is None


def test_graduation_year_decides_over_experience() -> None:
    # A student still studying with a long-looking full-time range is entry.
    text = "N\nEDUCATION\nB.Tech 2023 - 2027\nEXPERIENCE\nDeveloper, Example\n2019 - 2025\n"
    assert _level(text) == "entry"
    # The profile's year wins over the resume's.
    assert _level(text, profile_year=2020) == "senior"


def test_no_graduation_year_and_internships_is_entry() -> None:
    assert _level(INTERNS) == "entry"
    assert graduation_year(*_parse(INTERNS), 2026) is None


def test_ongoing_degree_means_still_studying() -> None:
    # Found on real resumes: the degree is written "2023 - Present" above school years.
    text = (
        "N\nEDUCATION\n2023 - PRESENT Bachelor of Technology, Example University\n"
        "2023 Class 12th CBSE (8.2/10)\n2021 Class 10th CBSE\n"
    )
    body, secs = _parse(text)
    assert graduation_year(body, secs, 2026) == 2026  # not 2023
    assert _level(text) == "entry"
    en_dash = "N\nEDUCATION\nB.Tech Computer Engineering 2023 \u2013 Present\nSchool 2022-2023\n"
    assert graduation_year(*_parse(en_dash), 2026) == 2026
    pursuing = "N\nEDUCATION\nPursuing B.E. Computer Science, started 2022\n"
    assert graduation_year(*_parse(pursuing), 2026) == 2026
    # An expected year after this one still wins.
    later = "N\nEDUCATION\nB.Tech 2024 - Present (expected 2028)\n"
    assert graduation_year(*_parse(later), 2026) == 2028


def test_title_two_lines_after_the_dates() -> None:
    # Found on real resumes: dates, then the company line, then the role.
    text = (
        "N\nEXPERIENCE\nJun 2025 - Aug 2025\nExample Labs - Remote, India\n"
        "Research Intern (ML) \u2022 Built a model\n"
        "\u2022 Improved recall\n"
        "Jan 2025 - Mar 2025\nDemo Corp\nSoftware Intern\n"
    )
    body, secs = _parse(text)
    assert experience(body, secs, 2026, 11) == Experience("internships", None)


def test_description_is_not_taken_for_the_title() -> None:
    # "interns" in a bullet below a full-time role must not make it an internship.
    text = (
        "N\nEXPERIENCE\nSoftware Engineer, Example Corp\nJan 2022 - Dec 2024\n"
        "\u2022 Mentored two interns\n"
    )
    body, secs = _parse(text)
    work = experience(body, secs, 2026, 11)
    assert work.kind == "full_time" and work.full_time_years == 3.0
