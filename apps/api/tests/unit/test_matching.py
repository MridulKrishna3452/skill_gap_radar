"""Matching: the scoring formula (hand-computed), levels, location, nDCG, embeddings."""

import json
import math
from pathlib import Path

import pytest

from app.services.matching.embeddings import HashingEmbedder, posting_text, resume_text
from app.services.matching.evaluation import dcg, load_relevance_set, ndcg_at_k
from app.services.matching.scoring import (
    WEIGHTS,
    CandidateProfile,
    JobProfile,
    JobSkill,
    candidate_level,
    job_level,
    score,
)

JOB = JobProfile(
    id=7,
    title="Data Engineer",
    location="Bangalore",
    skills=(
        JobSkill("python", "Python", "required"),
        JobSkill("spark", "Apache Spark", "required"),
        JobSkill("airflow", "Airflow", "nice_to_have"),
        JobSkill("sql", "SQL", "unspecified", implied=True),
    ),
    level="entry",
)
CAND = CandidateProfile(
    skills=frozenset({"python", "airflow", "sql"}),
    level="entry",
    location_preference="bangalore",
    open_to_remote=False,
)


def test_score_matches_hand_computation() -> None:
    m = score(JOB, CAND, semantic=0.6)
    # Weights: python 1.0, spark 1.0, airflow 0.4, sql (implied, unspecified) 0.7 * 0.5 = 0.35.
    # Matched: python + airflow + sql = 1.75 of 2.75. Shrunk with the prior (2 x 0.5):
    # (1.75 + 1) / (2.75 + 2) = 2.75 / 4.75.
    overlap = (1.75 + 1.0) / (2.75 + 2.0)
    assert m.components["skills"] == pytest.approx(overlap, abs=1e-4)
    assert m.components == {
        "semantic": 0.6,
        "skills": round(overlap, 4),
        "seniority": 1.0,
        "location": 1.0,
    }
    expected = 0.60 * 0.6 + 0.20 * overlap + 0.10 * 1.0 + 0.10 * 1.0
    assert m.score == pytest.approx(expected, abs=1e-4)
    assert [s["slug"] for s in m.missing] == ["spark"]  # implied skills are never "missing"
    assert [s["slug"] for s in m.matched] == ["python", "sql", "airflow"]  # required first
    assert len(m.reasons) == 4
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_score_edges() -> None:
    no_skills = JobProfile(1, "Analyst", None, (), "mid")
    m = score(no_skills, CAND, semantic=1.7)
    assert m.components["skills"] == 0.5  # neutral when the posting lists no skills
    assert m.components["semantic"] == 1.0  # clipped
    assert m.components["seniority"] == 0.5  # entry vs mid: one level apart
    assert m.components["location"] == 0.5  # posting location unknown
    far = JobProfile(2, "Senior Data Engineer", "Pune", (), "senior")
    m = score(far, CAND, semantic=-0.2)
    assert (m.components["semantic"], m.components["seniority"], m.components["location"]) == (
        0.0,
        0.0,
        0.0,
    )


def test_country_level_locations_are_neutral() -> None:
    nationwide = JobProfile(4, "Data Engineer", "India", (), "entry")
    assert score(nationwide, CAND, 0.5).components["location"] == 0.5
    elsewhere = JobProfile(5, "Data Engineer", "Pune", (), "entry")
    assert score(elsewhere, CAND, 0.5).components["location"] == 0.0


def test_remote_roles_fit_candidates_open_to_remote() -> None:
    remote = JobProfile(3, "Data Engineer (Remote)", "Pune", (), "entry", remote=True)
    open_cand = CandidateProfile(frozenset(), "entry", "Delhi", open_to_remote=True)
    assert score(remote, open_cand, 0.5).components["location"] == 1.0
    closed = CandidateProfile(frozenset(), "entry", "Delhi", open_to_remote=False)
    assert score(remote, closed, 0.5).components["location"] == 0.0


@pytest.mark.parametrize(
    ("title", "experience", "level"),
    [
        ("Senior Data Engineer", None, "senior"),
        ("Lead Software Developer", None, "senior"),
        ("Data Engineering Intern", None, "entry"),
        ("Graduate Trainee - Software", None, "entry"),
        ("Associate Software Engineer", None, "entry"),
        ("Data Engineer", "0-1 years", "entry"),
        ("Data Engineer", "3-5 years", "mid"),
        ("Data Engineer", "8+ years", "senior"),
        ("Data Engineer", "3+ yrs", "mid"),
        ("Data Engineer", None, None),  # not stated: unknown, not assumed mid
        ("Full Stack Developer", "", None),
    ],
)
def test_job_level(title: str, experience: str | None, level: str | None) -> None:
    assert job_level(title, experience) == level


def test_candidate_level_from_graduation_year() -> None:
    # A graduation year decides, whatever the experience.
    assert candidate_level(2027, 2026, "internships") == "entry"  # still studying
    assert candidate_level(2027, 2026, "full_time", 3.0) == "entry"  # still studying
    assert candidate_level(2026, 2026, "none") == "entry"  # graduating this year
    assert candidate_level(2025, 2026, "full_time", 1.0) == "entry"  # one year out
    assert candidate_level(2024, 2026) == "mid"  # two years out
    assert candidate_level(2023, 2026, "internships") == "mid"
    assert candidate_level(2020, 2026) == "senior"  # six years out
    assert candidate_level(2015, 2026, "full_time", None) == "senior"


def test_candidate_level_without_graduation_year() -> None:
    assert candidate_level(None, 2026) == "entry"  # no experience
    assert candidate_level(None, 2026, "none") == "entry"
    assert candidate_level(None, 2026, "internships") == "entry"  # the evaluation's case
    assert candidate_level(None, 2026, "full_time", 0.5) == "entry"
    assert candidate_level(None, 2026, "full_time", 1.9) == "entry"
    assert candidate_level(None, 2026, "full_time", 2.0) == "mid"
    assert candidate_level(None, 2026, "full_time", 5.9) == "mid"
    assert candidate_level(None, 2026, "full_time", 6.0) == "senior"
    assert candidate_level(None, 2026, "full_time", None) == "mid"  # roles without dates


def test_unknown_job_level_is_neutral() -> None:
    unknown = JobProfile(8, "Software Developer", None, (), None)
    for level in ("entry", "mid", "senior"):
        cand = CandidateProfile(frozenset(), level, None, False)  # type: ignore[arg-type]
        m = score(unknown, cand, 0.5)
        assert m.components["seniority"] == 0.5
        assert m.reasons[2] == f"Role level not stated, yours {level}"
    # A stated level still scores as before.
    assert score(JobProfile(9, "Intern", None, (), "entry"), CAND, 0.5).components["seniority"] == 1
    mid = JobProfile(10, "Engineer", None, (), "mid")
    assert score(mid, CAND, 0.5).components["seniority"] == 0.5
    senior = JobProfile(11, "Senior Engineer", None, (), "senior")
    assert score(senior, CAND, 0.5).components["seniority"] == 0.0


def _job(*slugs: str, requirement: str = "required") -> JobProfile:
    return JobProfile(
        1, "Engineer", None, tuple(JobSkill(s, s, requirement) for s in slugs), "entry"
    )


def test_skill_overlap_is_shrunk_for_short_skill_lists() -> None:
    def overlap(job: JobProfile, has: set[str]) -> float:
        cand = CandidateProfile(frozenset(has), "entry", None, False)
        return score(job, cand, 0.5).components["skills"]

    ten = [f"s{i}" for i in range(10)]
    # One skill: matched 0.667, missed 0.333; never the 1.0 / 0.0 of the raw share.
    assert overlap(_job("python"), {"python"}) == pytest.approx(2 / 3, abs=1e-4)
    assert overlap(_job("python"), set()) == pytest.approx(1 / 3, abs=1e-4)
    # Two skills.
    assert overlap(_job("python", "sql"), {"python", "sql"}) == 0.75
    assert overlap(_job("python", "sql"), {"python"}) == 0.5
    assert overlap(_job("python", "sql"), set()) == 0.25
    # Many skills: the evidence dominates.
    assert overlap(_job(*ten), set(ten)) == pytest.approx(11 / 12, abs=1e-4)
    assert overlap(_job(*ten), set()) == pytest.approx(1 / 12, abs=1e-4)
    # The regression: 10 of 10 must outrank 1 of 1, and 1 of 1 must not look perfect.
    assert overlap(_job(*ten), set(ten)) > overlap(_job("python"), {"python"}) > 0.5
    # Coverage still orders postings of the same length.
    assert overlap(_job(*ten), set(ten[:8])) > overlap(_job(*ten), set(ten[:5]))
    # No skills: exactly neutral, as before.
    assert overlap(JobProfile(1, "Engineer", None, (), "entry"), {"python"}) == 0.5
    # Requirement weights still apply: one unspecified skill = (0.7 + 1) / (0.7 + 2).
    assert overlap(_job("python", requirement="unspecified"), {"python"}) == pytest.approx(
        1.7 / 2.7, abs=1e-4
    )


def test_skill_overlap_is_bounded() -> None:
    from app.services.matching.scoring import skill_overlap

    for total in (0.0, 0.2, 1.0, 3.5, 50.0, 1e6):
        for share in (0.0, 0.3, 1.0):
            v = skill_overlap(total * share, total)
            assert 0.0 <= v <= 1.0
    assert skill_overlap(0.0, 0.0) == 0.5
    assert skill_overlap(5.0, 2.0) == skill_overlap(2.0, 2.0)  # matched never exceeds total
    assert skill_overlap(-1.0, 2.0) == skill_overlap(0.0, 2.0)
    assert skill_overlap(1e6, 1e6) < 1.0


def test_ndcg_hand_computed() -> None:
    grades = {1: 3, 2: 2, 3: 0, 4: 1}
    ideal = (2**3 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3) + (2**1 - 1) / math.log2(4)
    assert dcg([3, 2, 1], 10) == pytest.approx(ideal)
    assert ndcg_at_k([1, 2, 4, 3], grades) == pytest.approx(1.0)
    got = (2**1 - 1) / math.log2(2) + (2**3 - 1) / math.log2(3)
    assert ndcg_at_k([4, 1, 99], grades) == pytest.approx(got / ideal)
    assert ndcg_at_k([1, 2], {5: 0}) == 0.0  # nothing relevant: defined as 0
    assert ndcg_at_k([3, 99], grades, k=1) == 0.0


def test_relevance_set_loading(tmp_path: Path) -> None:
    f = tmp_path / "rel.jsonl"
    f.write_text(json.dumps({"query_id": "r1", "resume_id": "x", "grades": {"5": 3}}) + "\n")
    assert load_relevance_set(f)[0].grades == {5: 3}
    f.write_text(json.dumps({"query_id": "r1", "resume_id": "x", "grades": {"5": 7}}) + "\n")
    with pytest.raises(ValueError, match="0-3"):
        load_relevance_set(f)
    row = json.dumps({"query_id": "r1", "resume_id": "x", "grades": {}})
    f.write_text(f"{row}\n{row}\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_relevance_set(f)


def test_hashing_embedder_is_deterministic_and_unit_length() -> None:
    e = HashingEmbedder()
    a, b, c = e.embed(["python spark etl", "python spark etl", "react css html"])
    assert a == b and len(a) == 384
    assert sum(x * x for x in a) == pytest.approx(1.0)
    assert sum(x * y for x, y in zip(a, c, strict=True)) < sum(
        x * y for x, y in zip(a, b, strict=True)
    )


def test_embedded_texts_leave_out_personal_details() -> None:
    text = resume_text(["Python"], {"header": "Asha a@b.c +91 98765 43210", "projects": "ETL"})
    assert "Asha" not in text and "98765" not in text and "ETL" in text
    assert posting_text("Data Engineer", "Build pipelines", ["Python"]).startswith("Data Engineer")
