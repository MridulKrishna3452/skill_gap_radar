"""Job matching against stored data: embedding postings (worker), retrieving candidates by
vector similarity (pgvector HNSW), re-ranking them with `scoring.score`, and explaining each
match. The API process never loads the embedding model: it compares stored vectors."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Float, and_, cast, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.models import (
    Company,
    JobPosting,
    PostingEmbedding,
    PostingSkill,
    Resume,
    Skill,
    StudentProfile,
    User,
    UserSkill,
)
from app.services.analytics.demand import Window, counted_postings, resolve_window
from app.services.matching.embeddings import Embedder, posting_text, text_hash
from app.services.matching.scoring import (
    CandidateProfile,
    JobProfile,
    JobSkill,
    MatchResult,
    candidate_level,
    is_remote,
    job_level,
    score,
)
from app.services.resume.experience import experience, graduation_year
from app.services.resume.service import latest_parsed

logger = logging.getLogger(__name__)
EMBED_BATCH = 128


# ---- embedding postings (worker / CLI) ---------------------------------------------------


async def embed_pending_postings(
    factory: async_sessionmaker[AsyncSession], embedder: Embedder, *, limit: int | None = None
) -> int:
    """Embed postings that have no vector, or whose text or model changed. Idempotent."""
    async with factory() as session:
        rows = (
            await session.execute(
                select(
                    JobPosting.id,
                    JobPosting.title,
                    JobPosting.description,
                    PostingEmbedding.text_hash,
                    PostingEmbedding.model,
                )
                .outerjoin(PostingEmbedding, PostingEmbedding.posting_id == JobPosting.id)
                .where(counted_postings())
                .order_by(JobPosting.id)
            )
        ).all()
        skill_rows = (
            await session.execute(
                select(PostingSkill.posting_id, Skill.name)
                .join(Skill, Skill.id == PostingSkill.skill_id)
                .where(PostingSkill.implied.is_(False))
                .order_by(PostingSkill.posting_id, Skill.name)
            )
        ).all()
    skills: dict[int, list[str]] = defaultdict(list)
    for pid, name in skill_rows:
        skills[pid].append(name)
    todo: list[tuple[int, str, str]] = []
    for pid, title, description, old_hash, old_model in rows:
        text = posting_text(title, description, skills.get(pid, []))
        digest = text_hash(text)
        if old_hash != digest or old_model != embedder.model_name:
            todo.append((pid, text, digest))
    if limit is not None:
        todo = todo[:limit]
    done = 0
    for i in range(0, len(todo), EMBED_BATCH):
        batch = todo[i : i + EMBED_BATCH]
        vectors = await asyncio.to_thread(embedder.embed, [t for _, t, _ in batch])
        async with factory() as session:
            for (pid, _, digest), vector in zip(batch, vectors, strict=True):
                stmt = insert(PostingEmbedding).values(
                    posting_id=pid, embedding=vector, model=embedder.model_name, text_hash=digest
                )
                await session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=[PostingEmbedding.posting_id],
                        set_={
                            "embedding": stmt.excluded.embedding,
                            "model": stmt.excluded.model,
                            "text_hash": stmt.excluded.text_hash,
                            "created_at": datetime.now(tz=UTC),
                        },
                    )
                )
            await session.commit()
        done += len(batch)
    return done


# ---- profiles -----------------------------------------------------------------------------


async def candidate_profile(session: AsyncSession, user: User, resume: Resume) -> CandidateProfile:
    """The candidate's skills (resume and confirmed inventory), level and preferences."""
    resume_skills = {s["slug"] for s in (resume.skills or []) if not s.get("implied")}
    inventory = set(
        (
            await session.scalars(
                select(Skill.slug)
                .join(UserSkill, UserSkill.skill_id == Skill.id)
                .where(UserSkill.user_id == user.id)
            )
        ).all()
    )
    profile = await session.get(StudentProfile, user.id)
    now = datetime.now(tz=UTC)
    text = await session.scalar(select(Resume.text).where(Resume.id == resume.id)) or ""
    sections = resume.sections or []
    # The profile's graduation year wins; otherwise the resume's education section.
    grad = (profile.graduation_year if profile else None) or graduation_year(
        text, sections, now.year
    )
    work = experience(text, sections, now.year, now.month)
    level = candidate_level(grad, now.year, work.kind, work.full_time_years)
    return CandidateProfile(
        skills=frozenset(resume_skills | inventory),
        level=level,
        location_preference=profile.location_preference if profile else None,
        open_to_remote=bool(profile and profile.open_to_remote),
    )


async def job_profiles(session: AsyncSession, posting_ids: Sequence[int]) -> dict[int, JobProfile]:
    if not posting_ids:
        return {}
    postings = (
        await session.scalars(select(JobPosting).where(JobPosting.id.in_(posting_ids)))
    ).all()
    rows = (
        await session.execute(
            select(
                PostingSkill.posting_id,
                Skill.slug,
                Skill.name,
                PostingSkill.requirement,
                PostingSkill.implied,
            )
            .join(Skill, Skill.id == PostingSkill.skill_id)
            .where(PostingSkill.posting_id.in_(posting_ids))
        )
    ).all()
    skills: dict[int, list[JobSkill]] = defaultdict(list)
    for pid, slug, name, requirement, implied in rows:
        skills[pid].append(JobSkill(slug, name, requirement, implied))
    return {
        p.id: JobProfile(
            id=p.id,
            title=p.title,
            location=p.location,
            skills=tuple(sorted(skills.get(p.id, []), key=lambda s: s.slug)),
            level=job_level(p.title, p.experience_text),
            remote=is_remote(p.title, p.location_raw, p.employment_type),
        )
        for p in postings
    }


# ---- matching -----------------------------------------------------------------------------


async def _resume_for_matching(session: AsyncSession, user: User) -> Resume:
    resume = await latest_parsed(session, user.id)
    if resume is None:
        raise ConflictError("Upload a resume and wait for it to be analysed first")
    vector = await session.scalar(select(Resume.embedding).where(Resume.id == resume.id))
    if vector is None:
        raise ConflictError("The resume has no embedding yet; try again shortly")
    return resume


async def _posting_summaries(
    session: AsyncSession, ids: Sequence[int]
) -> dict[int, dict[str, Any]]:
    rows = (
        await session.execute(
            select(JobPosting, Company.name)
            .outerjoin(Company, Company.id == JobPosting.company_id)
            .where(JobPosting.id.in_(ids))
        )
    ).all()
    return {
        p.id: {
            "id": p.id,
            "title": p.title,
            "company": company,
            "location": p.location,
            "posted_at": p.posted_at,
            "url": p.url,
        }
        for p, company in rows
    }


async def rank_for_resume(
    session: AsyncSession, user: User, resume: Resume, settings: Settings
) -> tuple[list[MatchResult], Window | None]:
    """Every retrieved candidate posting, scored and sorted best first."""
    distance = PostingEmbedding.embedding.cosine_distance(
        select(Resume.embedding).where(Resume.id == resume.id).scalar_subquery()
    )
    conds = [counted_postings()]
    window = await resolve_window(session, settings.MATCH_RECENT_MONTHS, None)
    if window is not None:
        conds.append(JobPosting.posted_at >= window.start_dt)
    candidates = (
        await session.execute(
            select(PostingEmbedding.posting_id, cast(1 - distance, Float))
            .join(JobPosting, JobPosting.id == PostingEmbedding.posting_id)
            .where(and_(*conds))
            .order_by(distance)
            .limit(settings.MATCH_CANDIDATES)
        )
    ).all()
    similarity = {int(pid): float(sim) for pid, sim in candidates}
    jobs = await job_profiles(session, list(similarity))
    cand = await candidate_profile(session, user, resume)
    scored = [score(jobs[pid], cand, similarity[pid]) for pid in jobs]
    scored.sort(key=lambda m: (-m.score, m.job_id or 0))
    return scored, window


async def matches_for_user(
    session: AsyncSession, user: User, settings: Settings, limit: int
) -> dict[str, Any]:
    """Top postings for the user's latest analysed resume, best first, each explained."""
    resume = await _resume_for_matching(session, user)
    scored, window = await rank_for_resume(session, user, resume, settings)
    top = scored[:limit]
    summaries = await _posting_summaries(session, [m.job_id for m in top if m.job_id is not None])
    return {
        "resume_id": resume.id,
        "candidates_considered": len(scored),
        "window_start": window.start if window else None,
        "items": [
            {"posting": summaries[m.job_id], "rank": i + 1, **m.as_dict()}
            for i, m in enumerate(top)
            if m.job_id is not None
        ],
    }


async def match_one(session: AsyncSession, user: User, posting_id: int) -> dict[str, Any]:
    """Score and explain one posting for the user's latest analysed resume."""
    posting = await session.get(JobPosting, posting_id)
    if posting is None:
        raise NotFoundError(f"Job {posting_id} not found")
    resume = await _resume_for_matching(session, user)
    distance = PostingEmbedding.embedding.cosine_distance(
        select(Resume.embedding).where(Resume.id == resume.id).scalar_subquery()
    )
    sim = await session.scalar(
        select(cast(1 - distance, Float)).where(PostingEmbedding.posting_id == posting_id)
    )
    if sim is None:
        raise ConflictError("This posting has not been embedded yet; try again shortly")
    jobs = await job_profiles(session, [posting_id])
    cand = await candidate_profile(session, user, resume)
    result = score(jobs[posting_id], cand, float(sim))
    summary = (await _posting_summaries(session, [posting_id]))[posting_id]
    return {"posting": summary, "resume_id": resume.id, **result.as_dict()}
