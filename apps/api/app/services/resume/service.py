"""Resume storage and processing (database side). The analysis itself is the pure
`analysis.analyse`; this module stores uploads, runs the analysis in the worker, adds
feedback and an embedding, and merges confirmed skills into the user's inventory."""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import Resume, Role, Skill, StudentProfile, User, UserSkill
from app.services.analytics.demand import resolve_window, window_demand
from app.services.extraction.taxonomy import get_extractor
from app.services.learning.evidence import record_resume_skill_evidence
from app.services.learning.roadmaps import mark_user_roadmaps_stale
from app.services.matching.embeddings import Embedder, resume_text
from app.services.resume import feedback
from app.services.resume.analysis import ResumeAnalysis, analyse
from app.services.resume.text import OcrSettings
from app.services.resume.validation import InvalidResumeError, check_upload

logger = logging.getLogger(__name__)
MAX_RESUMES_PER_USER = 10
# Everything the analysis writes; cleared whenever a resume fails.
ANALYSIS_COLUMNS = (
    "analyzer_version",
    "page_count",
    "text",
    "sections",
    "contact_flags",
    "skills",
    "ats_checks",
    "ats_score",
    "feedback",
    "embedding",
    "embedding_model",
    "extraction",
    "ocr_spans",
)
ROLE_TOP_SKILLS = 10


async def create_resume(
    session: AsyncSession, user: User, data: bytes, filename: str | None, settings: Settings
) -> tuple[Resume, bool]:
    """Store an upload (after the cheap checks in the API process). Returns (resume, created).
    The same file uploaded again is the same resume; a failed one is queued again."""
    checked = check_upload(data, filename, settings.RESUME_MAX_BYTES)
    digest = hashlib.sha256(data).hexdigest()
    existing = await session.scalar(
        select(Resume).where(Resume.user_id == user.id, Resume.sha256 == digest)
    )
    if existing is not None:
        return existing, False
    count = await session.scalar(
        select(func.count()).select_from(Resume).where(Resume.user_id == user.id)
    )
    if (count or 0) >= MAX_RESUMES_PER_USER:
        raise ConflictError(
            f"You can keep at most {MAX_RESUMES_PER_USER} resumes; delete one first"
        )
    resume = Resume(
        id=uuid.uuid4(),
        user_id=user.id,
        filename=checked.filename,
        kind=checked.kind,
        sha256=digest,
        size_bytes=len(data),
        content=data,
        status="queued",
    )
    session.add(resume)
    await session.flush()
    return resume, True


async def owned_resume(session: AsyncSession, user: User, resume_id: uuid.UUID) -> Resume:
    """Another user's resume is reported as not found, so ids cannot be probed."""
    resume = await session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise NotFoundError("Resume not found")
    return resume


async def latest_parsed(session: AsyncSession, user_id: uuid.UUID) -> Resume | None:
    resume: Resume | None = await session.scalar(
        select(Resume)
        .where(Resume.user_id == user_id, Resume.status == "parsed")
        .order_by(Resume.parsed_at.desc())
        .limit(1)
    )
    return resume


async def _role_context(
    session: AsyncSession, user_id: uuid.UUID, have: set[str]
) -> tuple[str | None, list[str], list[str]]:
    """The student's target role, its most demanded skills, and those not on the resume."""
    profile = await session.get(StudentProfile, user_id)
    if profile is None or profile.target_role_id is None:
        return None, [], []
    role = await session.get(Role, profile.target_role_id)
    if role is None:
        return None, [], []
    window = await resolve_window(session, 6, None)
    if window is None:
        return role.name, [], []
    _, demand = await window_demand(session, window, role.id)
    top_ids = [d.skill_id for d in sorted(demand, key=lambda d: -d.postings_with_skill)]
    top_ids = top_ids[:ROLE_TOP_SKILLS]
    rows = (await session.execute(select(Skill.id, Skill.slug).where(Skill.id.in_(top_ids)))).all()
    names: dict[int, str] = {int(r[0]): str(r[1]) for r in rows}
    top = [names[i] for i in top_ids if i in names]
    return role.name, top, [s for s in top if s not in have]


def _section_texts(analysis: ResumeAnalysis) -> dict[str, str]:
    out: dict[str, str] = {}
    for s in analysis.sections:
        out[s.name] = (out.get(s.name, "") + "\n" + s.text(analysis.text)).strip()
    return out


async def _fail(
    factory: async_sessionmaker[AsyncSession], resume_id: uuid.UUID, message: str
) -> Resume:
    async with factory() as session:
        resume = await session.get(Resume, resume_id)
        if resume is None:
            raise LookupError(f"resume {resume_id} not found")
        resume.status, resume.error, resume.parsed_at = "failed", message, datetime.now(tz=UTC)
        # A failed resume carries no analysis at all: nothing partial, nothing stale.
        for column in ANALYSIS_COLUMNS:
            setattr(resume, column, None)
        await session.commit()
        return resume


async def process_resume(
    factory: async_sessionmaker[AsyncSession],
    resume_id: uuid.UUID,
    settings: Settings,
    embedder: Embedder,
    llm: feedback.MessagesClient | None,
) -> Resume:
    """Worker task body: parse and analyse, then feedback and embedding. Idempotent."""
    async with factory() as session:
        resume = await session.get(Resume, resume_id)
        if resume is None:
            raise LookupError(f"resume {resume_id} not found")
        resume.status = "parsing"
        await session.commit()
        data = await session.scalar(select(Resume.content).where(Resume.id == resume_id))
        kind, user_id = resume.kind, resume.user_id
        extractor = await get_extractor(session)

    try:
        analysis = await asyncio.wait_for(
            asyncio.to_thread(
                analyse,
                data or b"",
                kind,  # type: ignore[arg-type]
                extractor,
                max_pages=settings.RESUME_MAX_PAGES,
                max_unzipped=settings.RESUME_MAX_UNZIPPED_BYTES,
                ocr_settings=OcrSettings.from_settings(settings),
            ),
            timeout=settings.RESUME_PARSE_SECONDS,
        )
    except InvalidResumeError as exc:
        return await _fail(factory, resume_id, exc.message)
    except TimeoutError:
        return await _fail(factory, resume_id, "Parsing took too long; try a simpler file")

    try:
        direct = analysis.direct_skill_slugs
        async with factory() as session:
            role_name, role_top, missing = await _role_context(session, user_id, set(direct))
        result = await feedback.generate(
            llm,
            settings,
            feedback.FeedbackInput(
                sections=[s.name for s in analysis.sections if s.name != "header"],
                skills=direct,
                checks=[c.as_dict() for c in analysis.checks],
                target_role=role_name,
                role_top_skills=role_top,
                missing_role_skills=missing,
                text_source=analysis.source.method,
            ),
        )
        names = [s.name for s in analysis.skills if not s.implied]
        vector = (
            await asyncio.to_thread(embedder.embed, [resume_text(names, _section_texts(analysis))])
        )[0]

        async with factory() as session:
            resume = await session.get(Resume, resume_id)
            if resume is None:
                raise LookupError(f"resume {resume_id} disappeared during processing")
            resume.status = "parsed"
            resume.error = None
            resume.parsed_at = datetime.now(tz=UTC)
            resume.analyzer_version = analysis.version
            resume.page_count = analysis.pages
            resume.text = analysis.text
            resume.sections = analysis.section_dicts()
            resume.contact_flags = analysis.contact_flags()
            resume.skills = [s.as_dict() for s in analysis.skills]
            resume.ats_checks = [c.as_dict() for c in analysis.checks]
            resume.ats_score = analysis.ats_score
            resume.feedback = result.as_dict()
            resume.embedding = vector
            resume.embedding_model = embedder.model_name
            resume.extraction = analysis.source.extraction()
            resume.ocr_spans = analysis.source.spans or None
            await record_resume_skill_evidence(session, resume)
            await mark_user_roadmaps_stale(session, user_id)
            await session.commit()
            await session.refresh(resume)
            return resume
    except Exception:
        # Never leave a half-processed resume: mark it failed with no analysis stored, then
        # re-raise so the task is retried or reported.
        logger.exception("Resume %s failed after analysis", resume_id)
        await _fail(factory, resume_id, "Processing failed; upload the file again to retry")
        raise


async def confirm_skills(
    session: AsyncSession, user: User, resume: Resume, items: Sequence[tuple[str, int]]
) -> dict[str, Any]:
    """Add skills the student confirms from a parsed resume to their inventory. Only skills
    the resume analysis found can be added this way; existing entries keep their
    proficiency unless a new one is given."""
    if resume.status != "parsed" or not resume.skills:
        raise ConflictError("The resume has not been analysed yet")
    items = list(dict(items).items())  # one entry per skill; the last proficiency wins
    found = {s["slug"] for s in resume.skills if not s.get("implied")}
    unknown = sorted({slug for slug, _ in items} - found)
    if unknown:
        raise InvalidInputError(
            f"Not found in this resume: {', '.join(unknown)}", details={"skills": unknown}
        )
    from app.models import SkillDevelopmentEvidence

    rows = (await session.execute(select(Skill.slug, Skill.id).where(Skill.slug.in_(found)))).all()
    ids: dict[str, int] = {str(r[0]): int(r[1]) for r in rows}
    added = updated = 0
    for slug, proficiency in items:
        row = await session.scalar(
            select(UserSkill).where(UserSkill.user_id == user.id, UserSkill.skill_id == ids[slug])
        )
        if row is None:
            new_row = UserSkill(
                user_id=user.id, skill_id=ids[slug], proficiency=proficiency, source="resume"
            )
            session.add(new_row)
            await session.flush()
            session.add(
                SkillDevelopmentEvidence(
                    user_id=user.id,
                    skill_id=ids[slug],
                    source_type="resume",
                    source_key=f"resume:{resume.id}:confirmed:{new_row.id}",
                    resume_id=resume.id,
                    evidence_state="resume_supported",
                    proficiency_snapshot=proficiency,
                )
            )
            added += 1
        elif row.proficiency != proficiency:
            prev_prof = row.proficiency
            prev_state = "resume_supported" if row.source == "resume" else "self_declared"
            row.proficiency = proficiency
            session.add(
                SkillDevelopmentEvidence(
                    user_id=user.id,
                    skill_id=ids[slug],
                    source_type="resume",
                    source_key=f"resume:{resume.id}:confirmed:{row.id}:{uuid.uuid4()}",
                    resume_id=resume.id,
                    evidence_state="resume_supported" if row.source == "resume" else prev_state,
                    previous_state=prev_state,
                    proficiency_snapshot=proficiency,
                    previous_proficiency_snapshot=prev_prof,
                )
            )
            updated += 1
    if added or updated:
        await mark_user_roadmaps_stale(session, user.id)
    await session.flush()
    return {"added": added, "updated": updated}
