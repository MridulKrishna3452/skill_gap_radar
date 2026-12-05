"""Append privacy-minimised skill evidence references from existing Phase 2-4 records."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CoworkRequirement,
    CoworkSession,
    Resume,
    Skill,
    SkillDevelopmentEvidence,
    UserSkill,
)


async def record_resume_skill_evidence(session: AsyncSession, resume: Resume) -> int:
    """Record direct extracted skills without copying source text or implying proficiency."""
    skills = [item for item in (resume.skills or []) if not item.get("implied")]
    if not skills:
        return 0
    skill_ids = {item.get("skill_id") for item in skills if isinstance(item.get("skill_id"), int)}
    by_slug: dict[str, int] = {}
    if len(skill_ids) != len(skills):
        slugs = {str(item.get("slug")) for item in skills if item.get("slug")}
        by_slug = {
            slug: skill_id
            for skill_id, slug in (
                await session.execute(select(Skill.id, Skill.slug).where(Skill.slug.in_(slugs)))
            ).all()
        }
    resolved = {
        int(item["skill_id"]) for item in skills if isinstance(item.get("skill_id"), int)
    } | {by_slug[str(item["slug"])] for item in skills if item.get("slug") in by_slug}
    if not resolved:
        return 0

    existing = set(
        (
            await session.scalars(
                select(SkillDevelopmentEvidence.skill_id).where(
                    SkillDevelopmentEvidence.user_id == resume.user_id,
                    SkillDevelopmentEvidence.source_key == f"resume:{resume.id}",
                )
            )
        ).all()
    )
    last_states: dict[int, str] = {}
    for skill_id, state in (
        await session.execute(
            select(SkillDevelopmentEvidence.skill_id, SkillDevelopmentEvidence.evidence_state)
            .where(
                SkillDevelopmentEvidence.user_id == resume.user_id,
                SkillDevelopmentEvidence.skill_id.in_(resolved),
            )
            .order_by(SkillDevelopmentEvidence.observed_at.desc())
        )
    ).all():
        last_states.setdefault(skill_id, state)
    inventory = {
        skill_id: source
        for skill_id, source in (
            await session.execute(
                select(UserSkill.skill_id, UserSkill.source).where(
                    UserSkill.user_id == resume.user_id,
                    UserSkill.skill_id.in_(resolved),
                )
            )
        ).all()
    }
    made = 0
    for skill_id in sorted(resolved - existing):
        session.add(
            SkillDevelopmentEvidence(
                user_id=resume.user_id,
                skill_id=skill_id,
                source_type="resume",
                source_key=f"resume:{resume.id}",
                resume_id=resume.id,
                evidence_state="resume_supported",
                previous_state=(
                    "self_declared"
                    if inventory.get(skill_id) == "self_declared"
                    else last_states.get(skill_id)
                ),
                observed_at=resume.parsed_at,
            )
        )
        made += 1
    return made


async def record_cowork_skill_evidence(
    session: AsyncSession, cowork: CoworkSession, user_id: uuid.UUID
) -> int:
    """Store fit states and foreign-key references only; never copy resume excerpts."""
    requirements = list(
        (
            await session.scalars(
                select(CoworkRequirement).where(
                    CoworkRequirement.session_id == cowork.id,
                    CoworkRequirement.skill_id.is_not(None),
                )
            )
        ).all()
    )
    # Several requirements can name one skill; record the strongest fit once.
    rank = {"missing": 0, "related": 1, "supported": 2}
    fits: dict[int, str] = {}
    for req in requirements:
        if req.skill_id is None:
            continue
        if req.skill_id not in fits or rank[req.fit] > rank[fits[req.skill_id]]:
            fits[req.skill_id] = req.fit

    made = 0
    for skill_id, fit in sorted(fits.items()):
        source_key = f"cowork:{cowork.id}:{skill_id}:{fit}"
        exists = await session.scalar(
            select(SkillDevelopmentEvidence.id).where(
                SkillDevelopmentEvidence.user_id == user_id,
                SkillDevelopmentEvidence.skill_id == skill_id,
                SkillDevelopmentEvidence.source_key == source_key,
            )
        )
        if exists:
            continue
        previous = await session.scalar(
            select(SkillDevelopmentEvidence.evidence_state)
            .where(
                SkillDevelopmentEvidence.user_id == user_id,
                SkillDevelopmentEvidence.skill_id == skill_id,
            )
            .order_by(SkillDevelopmentEvidence.observed_at.desc())
            .limit(1)
        )
        session.add(
            SkillDevelopmentEvidence(
                user_id=user_id,
                skill_id=skill_id,
                source_type="cowork",
                source_key=source_key,
                resume_id=cowork.resume_id,
                cowork_session_id=cowork.id,
                evidence_state=fit,
                previous_state=previous,
                observed_at=datetime.now(UTC),
            )
        )
        made += 1
    return made
