"""Match scoring: pure functions over a candidate and a job, with an explanation.

    score = 0.60 * semantic + 0.20 * skill_overlap + 0.10 * seniority_fit + 0.10 * location_fit

- semantic: cosine similarity of the resume and posting embeddings, clipped to [0, 1].
- skill_overlap: share of the posting's skills the candidate has, weighted by how the
  posting asks for them (required 1.0, unspecified 0.7, nice-to-have 0.4). Implied parent
  skills count as half. The share is shrunk toward a neutral 0.5 by a prior worth
  SKILL_PRIOR_WEIGHT (two required skills):

      (matched_weight + K * 0.5) / (total_weight + K)

  so a posting listing one skill cannot score like one where all ten match (1/1 → 0.667,
  10/10 → 0.917). A posting with no extracted skills gets exactly 0.5. K is fixed a priori,
  not tuned on the relevance labels.
- seniority_fit: 1 for the same level, 0.5 one level apart or when the posting's level is
  not stated, 0 two levels apart.
- location_fit: 1 when the posting's location matches the preference (or is remote and the
  candidate accepts remote), 0.5 when either side is unknown, 0 otherwise.

`JobProfile` can be built from a stored posting or from any job description's extracted
skills, so the same scoring serves matching and any later per-job resume review.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

Level = Literal["entry", "mid", "senior"]
WEIGHTS = {"semantic": 0.60, "skills": 0.20, "seniority": 0.10, "location": 0.10}
REQUIREMENT_WEIGHT = {"required": 1.0, "unspecified": 0.7, "nice_to_have": 0.4}
IMPLIED_FACTOR = 0.5
# Prior evidence, in required-skill units, that pulls thin skill lists toward neutral.
SKILL_PRIOR_WEIGHT = 2.0
NEUTRAL = 0.5
LEVELS: tuple[Level, ...] = ("entry", "mid", "senior")
# Full-time years (when no graduation year is known) at which a candidate becomes mid / senior.
MID_YEARS, SENIOR_YEARS = 2.0, 6.0

_SENIOR = re.compile(
    r"\b(senior|sr\.?|lead|staff|principal|architect|manager|head|director|vp|expert)\b", re.I
)
_ENTRY = re.compile(
    r"\b(intern|internship|trainee|graduate|fresher|freshers|junior|jr\.?|entry[- ]level|"
    r"associate|apprentice)\b",
    re.I,
)
# Postings located only at country level; Adzuna India uses "India" when no city is given.
COUNTRY_LEVEL = frozenset({"india", "anywhere in india", "pan india", "all india"})
_REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere)\b", re.I)


@dataclass(frozen=True)
class JobSkill:
    slug: str
    name: str
    requirement: str  # required | nice_to_have | unspecified
    implied: bool = False


@dataclass(frozen=True)
class JobProfile:
    id: int | None
    title: str
    location: str | None
    skills: tuple[JobSkill, ...]
    level: Level | None  # None: the posting does not state a level
    remote: bool = False


@dataclass(frozen=True)
class CandidateProfile:
    skills: frozenset[str]  # slugs, from the resume and the confirmed inventory
    level: Level
    location_preference: str | None
    open_to_remote: bool


@dataclass
class MatchResult:
    job_id: int | None
    score: float
    components: dict[str, float]
    matched: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "score": self.score,
            "components": self.components,
            "matched_skills": self.matched,
            "missing_skills": self.missing,
            "reasons": self.reasons,
        }


def job_level(title: str, experience_text: str | None = None) -> Level | None:
    """The posting's level from its title and experience field; None when neither says."""
    text = f"{title} {experience_text or ''}"
    if _SENIOR.search(text):
        return "senior"
    if _ENTRY.search(text):
        return "entry"
    years = [
        int(y)
        for y in re.findall(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years|yrs)", text, re.I)
    ]
    if years:
        low = min(years)
        return "entry" if low <= 1 else "senior" if low >= 6 else "mid"
    return None


def candidate_level(
    graduation_year: int | None,
    current_year: int,
    experience: str = "none",
    full_time_years: float | None = None,
) -> Level:
    """The candidate's level.

    With a graduation year: still studying or under 2 years out is entry, under 6 mid, else
    senior. Without one, the experience decides: none or internships only is entry; full-time
    roles count by their years (under 2 entry, under 6 mid, else senior), and full-time roles
    without readable dates are mid.
    """
    if graduation_year is not None:
        years_out = current_year - graduation_year
        return "entry" if years_out < MID_YEARS else "mid" if years_out < SENIOR_YEARS else "senior"
    if experience != "full_time":
        return "entry"
    if full_time_years is None:
        return "mid"
    return (
        "entry"
        if full_time_years < MID_YEARS
        else "mid"
        if full_time_years < SENIOR_YEARS
        else "senior"
    )


def is_remote(*texts: str | None) -> bool:
    return any(t and _REMOTE.search(t) for t in texts)


def _seniority_fit(job: Level | None, cand: Level) -> float:
    if job is None:
        return NEUTRAL
    gap = abs(LEVELS.index(job) - LEVELS.index(cand))
    return 1.0 if gap == 0 else 0.5 if gap == 1 else 0.0


def _location_fit(job: JobProfile, cand: CandidateProfile) -> tuple[float, str]:
    if job.remote and cand.open_to_remote:
        return 1.0, "Remote role and you are open to remote work"
    pref = (cand.location_preference or "").strip().lower()
    loc = (job.location or "").strip().lower()
    if not pref or not loc or loc in COUNTRY_LEVEL:
        # A country-wide location ("India") does not name a city: neither a match nor not.
        return 0.5, "Location not compared (no city on one side)"
    if pref in loc or loc in pref:
        return 1.0, f"Located in {job.location}, matching your preference"
    return 0.0, f"Located in {job.location}; you prefer {cand.location_preference}"


def skill_overlap(matched_weight: float, total_weight: float) -> float:
    """Weighted share of the posting's skills, shrunk toward neutral; always within [0, 1]."""
    matched_weight = max(0.0, min(matched_weight, total_weight))
    return (matched_weight + SKILL_PRIOR_WEIGHT * NEUTRAL) / (total_weight + SKILL_PRIOR_WEIGHT)


def score(job: JobProfile, cand: CandidateProfile, semantic: float) -> MatchResult:
    semantic = max(0.0, min(1.0, semantic))
    total_w = got_w = 0.0
    matched: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for s in job.skills:
        w = REQUIREMENT_WEIGHT.get(s.requirement, 0.7) * (IMPLIED_FACTOR if s.implied else 1.0)
        total_w += w
        entry = {"slug": s.slug, "name": s.name, "requirement": s.requirement}
        if s.slug in cand.skills:
            got_w += w
            matched.append(entry)
        elif not s.implied:
            missing.append(entry)
    overlap = skill_overlap(got_w, total_w)
    seniority = _seniority_fit(job.level, cand.level)
    location, location_reason = _location_fit(job, cand)
    components = {
        "semantic": round(semantic, 4),
        "skills": round(overlap, 4),
        "seniority": seniority,
        "location": location,
    }
    total = sum(WEIGHTS[k] * v for k, v in components.items())
    order = {"required": 0, "unspecified": 1, "nice_to_have": 2}
    missing.sort(key=lambda m: (order.get(m["requirement"], 1), m["name"].lower()))
    matched.sort(key=lambda m: (order.get(m["requirement"], 1), m["name"].lower()))
    reasons = [
        f"Text similarity {semantic:.2f}",
        (
            f"You have {len(matched)} of the {len(job.skills)} skills the posting mentions"
            if job.skills
            else "The posting lists no recognised skills"
        ),
        (
            f"Role level {job.level}, yours {cand.level}"
            if job.level
            else f"Role level not stated, yours {cand.level}"
        ),
        location_reason,
    ]
    return MatchResult(job.id, round(total, 4), components, matched, missing, reasons)
