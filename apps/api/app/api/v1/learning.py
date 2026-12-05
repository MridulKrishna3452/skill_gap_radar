"""Student-facing gap, resource, roadmap, progress and skill-history APIs."""

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_db, require_student
from app.api.v1.learning_schemas import (
    LearningGapResponse,
    ProgressHistoryOut,
    ResourceOut,
    RoadmapCreateIn,
    RoadmapItemPatchIn,
    RoadmapListOut,
    RoadmapOut,
    RoadmapRecalculateIn,
    SkillDevelopmentHistoryOut,
)
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models import (
    LearningResource,
    Skill,
    SkillDevelopmentEvidence,
    SkillLearningResource,
    User,
)
from app.services.learning.gaps import build_gap_report
from app.services.learning.roadmaps import (
    create_roadmap,
    list_roadmaps,
    progress_history,
    recalculate_roadmap,
    roadmap_detail,
    update_roadmap_item,
)

router = APIRouter(tags=["learning"])


@router.get(
    "/gaps/me",
    response_model=LearningGapResponse,
    summary="The current student's gap for a role or job",
)
async def my_gap(
    role: str | None = Query(default=None, max_length=80),
    job_id: int | None = Query(default=None, gt=0),
    resume_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return await build_gap_report(
        session,
        user,
        settings,
        role_slug=role or ("profile" if job_id is None else None),
        job_id=job_id,
        resume_id=resume_id,
    )


async def _resource_outputs(
    session: AsyncSession, resources: list[LearningResource]
) -> list[dict[str, Any]]:
    if not resources:
        return []
    rows = (
        await session.execute(
            select(SkillLearningResource.resource_id, Skill.slug)
            .join(Skill, Skill.id == SkillLearningResource.skill_id)
            .where(SkillLearningResource.resource_id.in_([row.id for row in resources]))
            .order_by(Skill.slug)
        )
    ).all()
    slugs: dict[int, list[str]] = {}
    for resource_id, slug in rows:
        slugs.setdefault(resource_id, []).append(slug)
    return [
        {
            "id": row.id,
            "title": row.title,
            "provider": row.provider,
            "canonical_url": row.canonical_url,
            "resource_type": row.resource_type,
            "difficulty": row.difficulty,
            "estimated_hours": row.estimated_hours,
            "pricing_status": row.pricing_status,
            "cost_amount": row.cost_amount,
            "currency": row.currency,
            "description": row.description,
            "provenance": row.provenance,
            "verified_at": row.verified_at,
            "review_status": row.review_status,
            "is_active": row.is_active,
            "skill_slugs": slugs.get(row.id, []),
        }
        for row in resources
    ]


@router.get(
    "/learning/resources", response_model=list[ResourceOut], summary="Reviewed learning resources"
)
async def list_learning_resources(
    skill: str | None = Query(default=None, max_length=80),
    resource_type: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(LearningResource).where(
        LearningResource.review_status == "approved",
        LearningResource.is_active.is_(True),
        LearningResource.verified_at.is_not(None),
    )
    if skill:
        skill_id = await session.scalar(select(Skill.id).where(Skill.slug == skill))
        if skill_id is None:
            raise NotFoundError("Skill not found")
        stmt = stmt.join(
            SkillLearningResource,
            SkillLearningResource.resource_id == LearningResource.id,
        ).where(SkillLearningResource.skill_id == skill_id)
    if resource_type:
        stmt = stmt.where(LearningResource.resource_type == resource_type)
    resources = list(
        (
            await session.scalars(
                stmt.order_by(LearningResource.title, LearningResource.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return await _resource_outputs(session, resources)


@router.get(
    "/me/roadmaps", response_model=RoadmapListOut, summary="List the current student's roadmaps"
)
async def get_my_roadmaps(
    roadmap_status: str | None = Query(
        default=None, alias="status", pattern="^(active|superseded|archived)$"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await list_roadmaps(session, user, status=roadmap_status, limit=limit, offset=offset)


@router.post(
    "/me/roadmaps",
    response_model=RoadmapOut,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a role-based or job-specific learning roadmap",
)
async def post_roadmap(
    body: RoadmapCreateIn,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return await create_roadmap(
        session,
        user,
        settings,
        role_slug=body.role_slug,
        job_id=body.job_id,
        resume_id=body.resume_id,
        request_key=body.request_key,
    )


@router.get(
    "/me/roadmaps/{roadmap_id}", response_model=RoadmapOut, summary="Get a roadmap and its progress"
)
async def get_roadmap(
    roadmap_id: uuid.UUID,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await roadmap_detail(session, user, roadmap_id)


@router.post(
    "/me/roadmaps/{roadmap_id}/recalculate",
    response_model=RoadmapOut,
    summary="Create a new roadmap revision from current evidence",
)
async def post_recalculate(
    roadmap_id: uuid.UUID,
    body: RoadmapRecalculateIn | None = Body(default=None),
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return await recalculate_roadmap(
        session,
        user,
        settings,
        roadmap_id,
        role_slug=body.role_slug if body else None,
        job_id=body.job_id if body else None,
        resume_id=body.resume_id if body else None,
        request_key=body.request_key if body else None,
    )


@router.patch(
    "/roadmap-items/{item_id}",
    response_model=RoadmapOut,
    summary="Update your roadmap item progress",
)
async def patch_roadmap_item(
    item_id: uuid.UUID,
    body: RoadmapItemPatchIn,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await update_roadmap_item(session, user, item_id, body.model_dump(exclude_unset=True))


@router.get(
    "/me/roadmaps/{roadmap_id}/progress",
    response_model=ProgressHistoryOut,
    summary="Roadmap progress history",
)
async def get_progress_history(
    roadmap_id: uuid.UUID,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return {"items": await progress_history(session, user, roadmap_id)}


@router.get(
    "/me/skill-development",
    response_model=SkillDevelopmentHistoryOut,
    summary="Changes in the current student's recorded skill evidence",
)
async def get_skill_development(
    limit: int = Query(default=100, ge=1, le=250),
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(SkillDevelopmentEvidence, Skill)
            .join(Skill, Skill.id == SkillDevelopmentEvidence.skill_id)
            .where(SkillDevelopmentEvidence.user_id == user.id)
            .order_by(SkillDevelopmentEvidence.observed_at.desc(), Skill.name)
            .limit(limit)
        )
    ).all()
    return {
        "items": [
            {
                "id": evidence.id,
                "skill_id": skill.id,
                "skill_name": skill.name,
                "source_type": evidence.source_type,
                "evidence_state": evidence.evidence_state,
                "previous_state": evidence.previous_state,
                "resume_id": evidence.resume_id,
                "cowork_session_id": evidence.cowork_session_id,
                "proficiency_snapshot": evidence.proficiency_snapshot,
                "previous_proficiency_snapshot": evidence.previous_proficiency_snapshot,
                "observed_at": evidence.observed_at,
            }
            for evidence, skill in rows
        ]
    }
