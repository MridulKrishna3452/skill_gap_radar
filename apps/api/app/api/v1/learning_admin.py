"""Admin review and maintenance for learning resources and skill prerequisites."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import ValidationError
from sqlalchemy import and_, delete, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import get_db, require_admin
from app.api.v1.learning import _resource_outputs
from app.api.v1.learning_schemas import (
    CooccurrenceListOut,
    PrerequisiteCreateIn,
    PrerequisiteOut,
    PrerequisiteReviewIn,
    ResourceCreateIn,
    ResourceListOut,
    ResourceOut,
    ResourceReviewIn,
    ResourceUpdateIn,
)
from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import (
    JobPosting,
    JobSource,
    LearningResource,
    PostingSkill,
    Skill,
    SkillLearningResource,
    SkillPrerequisite,
    User,
)
from app.services import audit
from app.services.analytics.demand import add_months, month_floor, resolve_window
from app.services.learning.algorithms import topological_order
from app.services.learning.staleness import mark_roadmaps_stale_for_skills

APPROVAL_LOCK = 5_000_008  # advisory lock id for prerequisite approvals

router = APIRouter(
    prefix="/admin/learning",
    tags=["admin learning"],
    dependencies=[Depends(require_admin)],
)


async def _resource(session: AsyncSession, resource_id: int) -> LearningResource:
    resource = await session.get(LearningResource, resource_id)
    if resource is None:
        raise NotFoundError("Learning resource not found")
    return resource


async def _skill_ids(session: AsyncSession, slugs: list[str]) -> dict[str, int]:
    rows = (await session.execute(select(Skill.id, Skill.slug).where(Skill.slug.in_(slugs)))).all()
    result = {slug: skill_id for skill_id, slug in rows}
    missing = sorted(set(slugs) - result.keys())
    if missing:
        raise InvalidInputError("Unknown skill slug(s)", details={"skills": missing})
    return result


async def _prerequisite_out(session: AsyncSession, row: SkillPrerequisite) -> dict[str, Any]:
    prerequisite = await session.get(Skill, row.prerequisite_skill_id)
    target = await session.get(Skill, row.target_skill_id)
    if prerequisite is None or target is None:
        raise NotFoundError("A skill in this prerequisite relationship no longer exists")
    return {
        "id": row.id,
        "prerequisite_skill_id": row.prerequisite_skill_id,
        "prerequisite_name": prerequisite.name,
        "target_skill_id": row.target_skill_id,
        "target_name": target.name,
        "source": row.source,
        "evidence_count": row.evidence_count,
        "evidence_window_start": row.evidence_window_start,
        "evidence_window_end": row.evidence_window_end,
        "review_status": row.review_status,
        "rationale": row.rationale,
        "created_at": row.created_at,
        "reviewed_at": row.reviewed_at,
    }


@router.get(
    "/resources", response_model=ResourceListOut, summary="List learning resources for review"
)
async def admin_resources(
    review_status: str | None = Query(
        default=None, pattern="^(pending|approved|rejected|disabled)$"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(LearningResource)
    if review_status:
        stmt = stmt.where(LearningResource.review_status == review_status)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    resources = list(
        (
            await session.scalars(
                stmt.order_by(LearningResource.created_at.desc(), LearningResource.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return {
        "items": await _resource_outputs(session, resources),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/resources", response_model=ResourceOut, status_code=status.HTTP_201_CREATED)
async def create_resource(
    body: ResourceCreateIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    skills = await _skill_ids(session, body.skill_slugs)
    row = LearningResource(
        **body.model_dump(exclude={"skill_slugs"}),
        review_status="pending",
        is_active=False,
        created_by=admin.id,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
            session.add_all(
                SkillLearningResource(
                    skill_id=skill_id,
                    resource_id=row.id,
                    created_by=admin.id,
                )
                for skill_id in skills.values()
            )
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("A learning resource with this canonical URL already exists") from exc
    audit.record(
        session,
        "learning.resource.create",
        actor_id=admin.id,
        actor_role=admin.role,
        target_type="learning_resource",
        target_id=str(row.id),
        details={"skills": sorted(skills), "resource_type": row.resource_type},
    )
    return (await _resource_outputs(session, [row]))[0]


@router.patch("/resources/{resource_id}", response_model=ResourceOut)
async def update_resource(
    resource_id: int,
    body: ResourceUpdateIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await _resource(session, resource_id)
    values = body.model_dump(exclude_unset=True)
    skill_slugs = values.pop("skill_slugs", None)
    existing_slugs = list(
        (
            await session.scalars(
                select(Skill.slug)
                .join(SkillLearningResource, SkillLearningResource.skill_id == Skill.id)
                .where(SkillLearningResource.resource_id == row.id)
            )
        ).all()
    )
    merged = {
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
        "skill_slugs": skill_slugs if skill_slugs is not None else existing_slugs,
    } | values
    try:
        checked = ResourceCreateIn.model_validate(merged)
    except ValidationError as exc:
        raise InvalidInputError(
            "The edited resource would be invalid",
            details={"errors": [error["msg"] for error in exc.errors()]},
        ) from exc
    if "currency" in values:
        values["currency"] = checked.currency
    skills = await _skill_ids(session, checked.skill_slugs)
    old_skill_ids = set(
        (
            await session.scalars(
                select(SkillLearningResource.skill_id).where(
                    SkillLearningResource.resource_id == row.id
                )
            )
        ).all()
    )
    try:
        async with session.begin_nested():
            # Any change needs a fresh review before students see it again.
            row.review_status = "pending"
            row.is_active = False
            row.verified_at = None
            row.reviewed_by = None
            for key, value in values.items():
                setattr(row, key, value)
            if skill_slugs is not None:
                await session.execute(
                    delete(SkillLearningResource).where(SkillLearningResource.resource_id == row.id)
                )
                session.add_all(
                    SkillLearningResource(
                        skill_id=skill_id, resource_id=row.id, created_by=admin.id
                    )
                    for skill_id in skills.values()
                )
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("A learning resource with this canonical URL already exists") from exc
    await session.refresh(row)
    await mark_roadmaps_stale_for_skills(session, {*skills.values(), *old_skill_ids})
    audit.record(
        session,
        "learning.resource.update",
        actor_id=admin.id,
        actor_role=admin.role,
        target_type="learning_resource",
        target_id=str(row.id),
        details={"skills": sorted(skills)},
    )
    return (await _resource_outputs(session, [row]))[0]


@router.patch("/resources/{resource_id}/review", response_model=ResourceOut)
async def review_resource(
    resource_id: int,
    body: ResourceReviewIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await _resource(session, resource_id)
    row.review_status = body.status
    row.reviewed_by = admin.id
    row.is_active = body.status == "approved"
    row.verified_at = datetime.now(UTC) if body.status == "approved" else None
    await session.flush()
    linked = (
        await session.scalars(
            select(SkillLearningResource.skill_id).where(
                SkillLearningResource.resource_id == row.id
            )
        )
    ).all()
    await mark_roadmaps_stale_for_skills(session, linked)
    audit.record(
        session,
        "learning.resource.review",
        actor_id=admin.id,
        actor_role=admin.role,
        target_type="learning_resource",
        target_id=str(row.id),
        details={"status": body.status, "rationale": body.rationale},
    )
    await session.refresh(row)
    return (await _resource_outputs(session, [row]))[0]


@router.get("/prerequisites", response_model=list[PrerequisiteOut])
async def admin_prerequisites(
    review_status: str | None = Query(default=None, pattern="^(pending|approved|rejected)$"),
    limit: int = Query(default=100, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(SkillPrerequisite)
    if review_status:
        stmt = stmt.where(SkillPrerequisite.review_status == review_status)
    rows = list(
        (
            await session.scalars(
                stmt.order_by(SkillPrerequisite.created_at.desc(), SkillPrerequisite.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return [await _prerequisite_out(session, row) for row in rows]


@router.post("/prerequisites", response_model=PrerequisiteOut, status_code=status.HTTP_201_CREATED)
async def create_prerequisite(
    body: PrerequisiteCreateIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ids = await _skill_ids(session, [body.prerequisite_skill, body.target_skill])
    prerequisite_id = ids[body.prerequisite_skill]
    target_id = ids[body.target_skill]
    existing = await session.scalar(
        select(SkillPrerequisite).where(
            SkillPrerequisite.prerequisite_skill_id == prerequisite_id,
            SkillPrerequisite.target_skill_id == target_id,
        )
    )
    if existing:
        raise ConflictError("This prerequisite relationship already exists")
    if body.source == "cooccurrence" and body.evidence_count is None:
        raise InvalidInputError("Co-occurrence candidates require their observed posting count")
    row = SkillPrerequisite(
        prerequisite_skill_id=prerequisite_id,
        target_skill_id=target_id,
        source=body.source,
        evidence_count=body.evidence_count,
        evidence_window_start=body.evidence_window_start,
        evidence_window_end=body.evidence_window_end,
        rationale=body.rationale,
        review_status="pending",
        created_by=admin.id,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("This prerequisite relationship already exists") from exc
    audit.record(
        session,
        "learning.prerequisite.create",
        actor_id=admin.id,
        actor_role=admin.role,
        target_type="skill_prerequisite",
        target_id=str(row.id),
        details={"source": row.source, "pair": [prerequisite_id, target_id]},
    )
    return await _prerequisite_out(session, row)


@router.patch("/prerequisites/{prerequisite_id}/review", response_model=PrerequisiteOut)
async def review_prerequisite(
    prerequisite_id: int,
    body: PrerequisiteReviewIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await session.scalar(
        select(SkillPrerequisite).where(SkillPrerequisite.id == prerequisite_id).with_for_update()
    )
    if row is None:
        raise NotFoundError("Prerequisite relationship not found")
    if body.status == "approved":
        # One approval at a time, so two competing approvals cannot together close a cycle.
        await session.execute(select(func.pg_advisory_xact_lock(APPROVAL_LOCK)))
        edges = [
            (a, b)
            for a, b in (
                await session.execute(
                    select(
                        SkillPrerequisite.prerequisite_skill_id, SkillPrerequisite.target_skill_id
                    ).where(SkillPrerequisite.review_status == "approved")
                )
            ).all()
        ]
        priorities = {skill_id: 0.0 for pair in edges for skill_id in pair}
        priorities[row.prerequisite_skill_id] = 0.0
        priorities[row.target_skill_id] = 0.0
        try:
            topological_order(
                priorities, [*edges, (row.prerequisite_skill_id, row.target_skill_id)]
            )
        except ValueError as exc:
            raise ConflictError("Approving this edge would create a prerequisite cycle") from exc
    row.review_status = body.status
    row.reviewed_by = admin.id
    row.reviewed_at = datetime.now(UTC)
    if body.rationale is not None:
        row.rationale = body.rationale
    await session.flush()
    await mark_roadmaps_stale_for_skills(session, {row.prerequisite_skill_id, row.target_skill_id})
    audit.record(
        session,
        "learning.prerequisite.review",
        actor_id=admin.id,
        actor_role=admin.role,
        target_type="skill_prerequisite",
        target_id=str(row.id),
        details={"status": body.status},
    )
    return await _prerequisite_out(session, row)


@router.get("/prerequisites/cooccurrence-candidates", response_model=CooccurrenceListOut)
async def cooccurrence_candidates(
    months: int = Query(default=6, ge=1, le=60),
    min_postings: int = Query(default=5, ge=2, le=10000),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    window = await resolve_window(session, months, None)
    if window is None:
        now = month_floor(datetime.now(UTC).date())
        window_start = add_months(now, -(months - 1))
        window_end = add_months(now, 1)
        return {
            "items": [],
            "window_start": window_start,
            "window_end": window_end,
            "min_postings": min_postings,
        }

    left = aliased(PostingSkill)
    right = aliased(PostingSkill)
    skill_a, skill_b = aliased(Skill), aliased(Skill)
    together = func.count(func.distinct(JobPosting.id))
    rows = (
        await session.execute(
            select(left.skill_id, right.skill_id, skill_a.name, skill_b.name, together)
            .join(right, and_(right.posting_id == left.posting_id, left.skill_id < right.skill_id))
            .join(JobPosting, JobPosting.id == left.posting_id)
            .join(JobSource, JobSource.id == JobPosting.source_id)
            .join(skill_a, skill_a.id == left.skill_id)
            .join(skill_b, skill_b.id == right.skill_id)
            .where(
                JobPosting.extraction_status == "done",
                JobSource.is_synthetic.is_(False),
                left.implied.is_(False),
                right.implied.is_(False),
                JobPosting.posted_at >= window.start_dt,
                JobPosting.posted_at < window.end_dt,
            )
            .group_by(left.skill_id, right.skill_id, skill_a.name, skill_b.name)
            .having(together >= min_postings)
            .order_by(desc(together), left.skill_id, right.skill_id)
            .limit(limit)
        )
    ).all()
    return {
        "items": [
            {
                "skill_a_id": a_id,
                "skill_a_name": a_name,
                "skill_b_id": b_id,
                "skill_b_name": b_name,
                "postings_together": int(count),
                "window_start": window.start,
                "window_end": window.end,
                "direction_determined": False,
            }
            for a_id, b_id, a_name, b_name, count in rows
        ],
        "window_start": window.start,
        "window_end": window.end,
        "min_postings": min_postings,
    }
