"""Student-specific, source-transparent skill gap analysis."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import (
    CoworkRequirement,
    CoworkSession,
    JobPosting,
    LearningResource,
    LearningRoadmap,
    PostingSkill,
    Resume,
    RoadmapItem,
    Role,
    RoleSkill,
    Skill,
    SkillLearningResource,
    StudentProfile,
    User,
    UserSkill,
)
from app.services.analytics.demand import resolve_window, window_demand
from app.services.extraction.service import extract_postings
from app.services.forecasting.service import published_growth
from app.services.learning.algorithms import gap_fraction, priority_weight

GAP_FORMULA = (
    "Role: gap_fraction * (role_weight + observed_demand_share + 0.5 * forecast growth), where "
    "forecast growth counts only for a published forecast and only when positive; "
    "job: gap_fraction * requirement_weight. Supported resume mentions retain a 0.5 "
    "learning gap because a mention is not proof of mastery; related=0.75; no recorded "
    "evidence=1. Self-reported proficiency uses max(0.2, (5-proficiency)/5). "
    "Low-sample demand is omitted, not treated as zero."
)


async def _resume_for_user(
    session: AsyncSession, user: User, resume_id: uuid.UUID | None
) -> Resume | None:
    if resume_id is None:
        return cast(
            Resume | None,
            await session.scalar(
                select(Resume)
                .where(Resume.user_id == user.id, Resume.status == "parsed")
                .order_by(Resume.parsed_at.desc())
                .limit(1)
            ),
        )
    resume = await session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise NotFoundError("Resume not found")
    if resume.status != "parsed":
        raise ConflictError("Resume must finish parsing before gap analysis")
    return resume


async def student_skill_state(
    session: AsyncSession, user: User, resume: Resume | None
) -> tuple[dict[int, UserSkill], set[int]]:
    rows = (
        (await session.execute(select(UserSkill).where(UserSkill.user_id == user.id)))
        .scalars()
        .all()
    )
    inventory = {row.skill_id: row for row in rows}
    resume_ids: set[int] = set()
    if resume is not None:
        by_slug = {
            slug: skill_id
            for skill_id, slug in (await session.execute(select(Skill.id, Skill.slug))).all()
        }
        for item in resume.skills or []:
            skill_id = item.get("skill_id")
            if not isinstance(skill_id, int):
                skill_id = by_slug.get(item.get("slug"))
            if isinstance(skill_id, int) and not item.get("implied", False):
                resume_ids.add(skill_id)
    return inventory, resume_ids


async def build_gap_report(
    session: AsyncSession,
    user: User,
    settings: Settings,
    *,
    role_slug: str | None = None,
    job_id: int | None = None,
    resume_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    if (role_slug is None) == (job_id is None):
        raise InvalidInputError("Provide exactly one target: role or job_id")
    resume = await _resume_for_user(session, user, resume_id)
    inventory, resume_ids = await student_skill_state(session, user, resume)

    demand_window: dict[str, Any] = {"months": settings.ANALYTICS_DEFAULT_WINDOW_MONTHS}
    demand_by_skill: dict[int, tuple[float, int]] = {}
    demand_total = 0
    role: Role | None = None
    posting: JobPosting | None = None
    cowork: CoworkSession | None = None
    candidate_rows: list[tuple[Skill, str, int | None]] = []
    low_sample = True

    if role_slug is not None:
        if role_slug == "profile":
            profile = await session.get(StudentProfile, user.id)
            role = (
                await session.get(Role, profile.target_role_id)
                if profile and profile.target_role_id
                else None
            )
        else:
            role = await session.scalar(select(Role).where(Role.slug == role_slug))
        if role is None:
            if role_slug == "profile":
                raise InvalidInputError("Choose a target role in your profile or select a role")
            raise NotFoundError("Target role not found")
        core_rows = (
            await session.execute(
                select(RoleSkill, Skill)
                .join(Skill, Skill.id == RoleSkill.skill_id)
                .where(RoleSkill.role_id == role.id)
                .order_by(RoleSkill.position, Skill.id)
            )
        ).all()
        core = {skill.id: row.position for row, skill in core_rows}
        window = await resolve_window(session, settings.ANALYTICS_DEFAULT_WINDOW_MONTHS, None)
        if window:
            demand_total, demand_rows = await window_demand(session, window, role.id)
            demand_window.update(
                start=window.start.isoformat(),
                end_exclusive=window.end.isoformat(),
                postings=demand_total,
            )
            low_sample = demand_total < settings.ANALYTICS_MIN_POSTINGS
            for item in demand_rows:
                demand_by_skill[item.skill_id] = (
                    item.postings_with_skill / demand_total if demand_total else 0.0,
                    item.postings_with_skill,
                )
        else:
            demand_window.update(start=None, end_exclusive=None, postings=0)
        ids = set(core)
        if not low_sample:
            ids.update(demand_by_skill)
        skills = {
            row.id: row
            for row in (await session.scalars(select(Skill).where(Skill.id.in_(ids)))).all()
        }
        candidate_rows = [
            (skills[sid], "role_core" if sid in core else "unspecified", core.get(sid))
            for sid in ids
            if sid in skills
        ]
        target = {"type": "role", "id": role.id, "slug": role.slug, "name": role.name}
    else:
        posting = await session.scalar(
            select(JobPosting)
            .where(JobPosting.id == job_id)
            .options(selectinload(JobPosting.company))
        )
        if posting is None:
            raise NotFoundError("Job posting not found")
        rows = (
            await session.execute(
                select(PostingSkill, Skill)
                .join(Skill, Skill.id == PostingSkill.skill_id)
                .where(PostingSkill.posting_id == posting.id)
                .order_by(PostingSkill.requirement, Skill.id)
            )
        ).all()
        if not rows and posting.extraction_status != "done":
            await extract_postings(session, [posting])
            await session.flush()
            rows = (
                await session.execute(
                    select(PostingSkill, Skill)
                    .join(Skill, Skill.id == PostingSkill.skill_id)
                    .where(PostingSkill.posting_id == posting.id)
                    .order_by(PostingSkill.requirement, Skill.id)
                )
            ).all()
        candidate_rows = [(skill, row.requirement, None) for row, skill in rows]
        if posting.role_id:
            role = await session.get(Role, posting.role_id)
            window = await resolve_window(session, settings.ANALYTICS_DEFAULT_WINDOW_MONTHS, None)
            if window:
                demand_total, demand_rows = await window_demand(session, window, posting.role_id)
                demand_window.update(
                    start=window.start.isoformat(),
                    end_exclusive=window.end.isoformat(),
                    postings=demand_total,
                )
                low_sample = demand_total < settings.ANALYTICS_MIN_POSTINGS
                if not low_sample:
                    demand_by_skill = {
                        item.skill_id: (
                            item.postings_with_skill / demand_total,
                            item.postings_with_skill,
                        )
                        for item in demand_rows
                    }
            else:
                demand_window.update(start=None, end_exclusive=None, postings=0)
        target = {
            "type": "job",
            "id": posting.id,
            "title": posting.title,
            "company": posting.company.name if posting.company else None,
            "url": posting.url,
            "role": role.slug if role else None,
        }
        if resume is not None:
            candidate_cowork = await session.scalar(
                select(CoworkSession)
                .where(
                    CoworkSession.owner_id == user.id,
                    CoworkSession.resume_id == resume.id,
                    CoworkSession.job_posting_id == posting.id,
                    CoworkSession.status == "succeeded",
                )
                .order_by(CoworkSession.updated_at.desc())
                .limit(1)
            )
            if candidate_cowork is not None:
                resume_text_val = (
                    await session.scalar(select(Resume.text).where(Resume.id == resume.id)) or ""
                )
                job_hash = hashlib.sha256(posting.description.encode("utf-8")).hexdigest()
                text_hash = hashlib.sha256(resume_text_val.encode("utf-8")).hexdigest()
                if (
                    candidate_cowork.job_description_hash == job_hash
                    and candidate_cowork.source_text_hash == text_hash
                ):
                    cowork = candidate_cowork

    target_ids = {skill.id for skill, _, _ in candidate_rows}
    skill_rows = {
        skill.id: skill
        for skill in (
            await session.scalars(select(Skill).where(Skill.parent_id.is_not(None)))
        ).all()
    }
    if target_ids - set(skill_rows):
        skill_rows.update(
            {
                skill.id: skill
                for skill in (
                    await session.scalars(
                        select(Skill).where(Skill.id.in_(target_ids - set(skill_rows)))
                    )
                ).all()
            }
        )
    profile_skill_ids = resume_ids | set(inventory)
    related_targets = {
        skill_id
        for skill_id in target_ids
        if skill_id in skill_rows
        and (
            skill_rows[skill_id].parent_id in profile_skill_ids
            or any(
                candidate_id in skill_rows and skill_rows[candidate_id].parent_id == skill_id
                for candidate_id in profile_skill_ids
            )
        )
    }
    cowork_fit: dict[int, str] = {}
    if cowork:
        cowork_fit = {
            req.skill_id: req.fit
            for req in (
                await session.scalars(
                    select(CoworkRequirement).where(
                        CoworkRequirement.session_id == cowork.id,
                        CoworkRequirement.skill_id.is_not(None),
                    )
                )
            ).all()
            if req.skill_id is not None
        }

    growth_by_skill: dict[int, float] = {}
    if role is not None:
        growth_by_skill = await published_growth(session, role.id, sorted(target_ids))

    # Shown beside each gap. It never changes the weight: a hole in our catalog must not
    # demote a skill the target needs.
    count_rows = await session.execute(
        select(SkillLearningResource.skill_id, func.count())
        .join(LearningResource, LearningResource.id == SkillLearningResource.resource_id)
        .where(
            SkillLearningResource.skill_id.in_(target_ids),
            LearningResource.review_status == "approved",
            LearningResource.is_active.is_(True),
            LearningResource.verified_at.is_not(None),
        )
        .group_by(SkillLearningResource.skill_id)
    )
    resource_counts: dict[int, int] = {skill_id: count for skill_id, count in count_rows.all()}
    # Self-reported progress from the student's active roadmaps. Shown beside the gap; it is
    # not evidence, so it never changes the state, gap fraction or priority.
    status_rank = {"not_started": 0, "skipped": 1, "in_progress": 2, "completed": 3}
    status_rows = await session.execute(
        select(RoadmapItem.skill_id, RoadmapItem.status)
        .join(LearningRoadmap, LearningRoadmap.id == RoadmapItem.roadmap_id)
        .where(
            LearningRoadmap.user_id == user.id,
            LearningRoadmap.status == "active",
            RoadmapItem.skill_id.in_(target_ids),
        )
    )
    learning: dict[int, str] = {}
    for skill_id, status in status_rows.all():
        if status_rank[status] >= status_rank.get(learning.get(skill_id, ""), 0):
            learning[skill_id] = status
    mapped: list[dict[str, Any]] = []
    for skill, importance, core_position in candidate_rows:
        user_skill = inventory.get(skill.id)
        resume_has = skill.id in resume_ids
        fit = cowork_fit.get(skill.id)
        if fit == "supported":
            state = "supported"
            sources = ["cowork_resume_comparison"]
            if user_skill:
                sources.append(
                    "confirmed_skill_inventory"
                    if user_skill.source == "resume"
                    else "self_declared_inventory"
                )
            prof = user_skill.proficiency if user_skill else None
        elif resume_has:
            state = "resume_supported"
            sources = ["parsed_resume_evidence"]
            if user_skill:
                sources.append(
                    "confirmed_skill_inventory"
                    if user_skill.source == "resume"
                    else "self_declared_inventory"
                )
            prof = user_skill.proficiency if user_skill else None
        elif user_skill:
            state = "self_declared" if user_skill.source == "self_declared" else "resume_supported"
            sources = [
                "self_declared_inventory"
                if user_skill.source == "self_declared"
                else "confirmed_skill_inventory"
            ]
            prof = user_skill.proficiency
        elif fit in {"related", "missing"}:
            state = fit
            sources = ["cowork_resume_comparison"]
            prof = None
        elif skill.id in related_targets:
            state = "related"
            sources = ["related_skill_in_taxonomy"]
            prof = None
        else:
            state = "no_recorded_evidence"
            sources = []
            prof = None

        gap = gap_fraction(state, prof)
        demand_entry = demand_by_skill.get(skill.id) if not low_sample else None
        demand_share = demand_entry[0] if demand_entry else None
        demand_count = demand_entry[1] if demand_entry else None
        growth = growth_by_skill.get(skill.id) if target["type"] == "role" else None
        weight = priority_weight(
            target_type=str(target["type"]),
            importance=importance,
            gap=gap,
            demand_share=demand_share,
            forecast_growth=growth,
            growth_weight=settings.FORECAST_GROWTH_WEIGHT,
        )
        if state == "self_declared":
            explanation = (
                f"You self-reported proficiency {prof}/5. This affects learning priority "
                "but is not resume-verified evidence."
            )
        elif state == "resume_supported":
            explanation = (
                "The selected resume or confirmed inventory contains this skill; a mention "
                "does not establish mastery."
            )
        elif state == "supported":
            explanation = (
                "Cowork found direct, anchored resume evidence for this requirement. Evidence "
                "presence does not establish mastery."
            )
        elif state == "related":
            explanation = (
                "Cowork or taxonomy hierarchy matched a related skill, but direct evidence for "
                "this target skill was not found."
            )
        elif state == "missing":
            explanation = (
                "Cowork comparison found no anchored evidence for this requirement; this "
                "does not establish that you have no knowledge."
            )
        else:
            explanation = (
                "No matching skill record was found in the selected profile and resume; this "
                "does not establish that you have no knowledge."
            )
        if importance == "required":
            explanation += " The target marks it required."
        elif importance == "nice_to_have":
            explanation += " The target marks it nice to have."
        if demand_share is not None:
            explanation += (
                f" It appears in {demand_count} of {demand_window['postings']} postings "
                f"({demand_share:.1%}) in the recorded window."
            )
        elif target["type"] == "role" and low_sample:
            explanation += (
                " Market demand is below the configured sample minimum, so demand was not "
                "used in the priority."
            )
        if growth is not None and growth > 0:
            explanation += (
                f" A published forecast expects its share of postings to rise by about "
                f"{growth * 100:.1f} percentage points, which raises its priority."
            )
        mapped.append(
            {
                "skill_id": skill.id,
                "slug": skill.slug,
                "name": skill.name,
                "importance": importance,
                "evidence_state": state,
                "evidence_sources": sources,
                "self_reported_proficiency": prof if "inventory" in " ".join(sources) else None,
                "demand_share": demand_share,
                "demand_postings": demand_count,
                "gap_fraction": gap,
                "priority_weight": weight,
                "forecast_growth": growth,
                "explanation": explanation,
                "core_skill_position": core_position,
                "reviewed_resource_count": resource_counts.get(skill.id, 0),
                "learning_status": learning.get(skill.id),
            }
        )
    mapped.sort(
        key=lambda item: (
            -item["priority_weight"],
            item["core_skill_position"] if item["core_skill_position"] is not None else 10**9,
            item["skill_id"],
        )
    )
    states = [item["evidence_state"] for item in mapped]
    return {
        "target": target,
        "resume_id": resume.id if resume else None,
        "cowork_session_id": cowork.id if cowork else None,
        "demand_window": demand_window,
        "low_sample": low_sample,
        "formula": GAP_FORMULA,
        "supported_count": sum(s in {"supported", "resume_supported"} for s in states),
        "related_count": states.count("related"),
        "missing_count": sum(s in {"missing", "no_recorded_evidence"} for s in states),
        "self_declared_count": states.count("self_declared"),
        "skills": mapped,
    }
