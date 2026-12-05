"""Persisted, deterministic roadmap revisions and privacy-safe serializers."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.models import (
    JobPosting,
    LearningContent,
    LearningResource,
    LearningRoadmap,
    Resume,
    RoadmapItem,
    RoadmapItemResource,
    RoadmapMilestone,
    RoadmapProgressEvent,
    Role,
    Skill,
    SkillLearningResource,
    SkillPrerequisite,
    User,
    UserSkill,
)
from app.services.learning.algorithms import (
    gap_fraction,
    prerequisite_depths,
    priority_weight,
    topological_order,
)
from app.services.learning.gaps import GAP_FORMULA, build_gap_report, student_skill_state


async def mark_user_roadmaps_stale(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(
        select(LearningRoadmap)
        .where(LearningRoadmap.user_id == user_id, LearningRoadmap.status == "active")
        .with_for_update()
    )
    rows = list(result.scalars().all())
    for row in rows:
        row.is_stale = True
    return len(rows)


_REVIEWED = (
    LearningResource.review_status == "approved",
    LearningResource.is_active.is_(True),
    LearningResource.verified_at.is_not(None),
)


def _state_for_prerequisite(
    skill_id: int, resume_ids: set[int], inventory: dict[int, UserSkill]
) -> tuple[str, int | None, list[str]]:
    user_skill = inventory.get(skill_id)
    if skill_id in resume_ids:
        sources = ["parsed_resume_evidence"]
        if user_skill:
            sources.append(
                "confirmed_skill_inventory"
                if user_skill.source == "resume"
                else "self_declared_inventory"
            )
        return "resume_supported", user_skill.proficiency if user_skill else None, sources
    if user_skill:
        state = "self_declared" if user_skill.source == "self_declared" else "resume_supported"
        source = (
            "self_declared_inventory"
            if user_skill.source == "self_declared"
            else "confirmed_skill_inventory"
        )
        return state, user_skill.proficiency, [source]
    return "no_recorded_evidence", None, []


def _snapshot_hash(gap: dict[str, Any], edges: list[tuple[int, int]]) -> str:
    payload = {
        "target": gap["target"],
        "resume_id": str(gap["resume_id"]) if gap["resume_id"] else None,
        "cowork_session_id": str(gap["cowork_session_id"]) if gap["cowork_session_id"] else None,
        "demand_window": gap["demand_window"],
        "skills": [
            {
                "skill_id": item["skill_id"],
                "state": item["evidence_state"],
                "gap": item["gap_fraction"],
                "priority": item["priority_weight"],
            }
            for item in gap["skills"]
        ],
        "prerequisites": sorted(edges),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


async def _expand_prerequisites(
    session: AsyncSession,
    gap: dict[str, Any],
    resume_ids: set[int],
    inventory: dict[int, UserSkill],
) -> tuple[dict[int, dict[str, Any]], list[tuple[int, int]]]:
    items = {item["skill_id"]: dict(item) for item in gap["skills"]}
    edges: list[tuple[int, int]] = []
    frontier = set(items)
    visited_targets: set[int] = set()
    while frontier:
        targets = frontier - visited_targets
        if not targets:
            break
        visited_targets.update(targets)
        rows = list(
            (
                await session.scalars(
                    select(SkillPrerequisite).where(
                        SkillPrerequisite.review_status == "approved",
                        SkillPrerequisite.target_skill_id.in_(targets),
                    )
                )
            ).all()
        )
        frontier = set()
        for edge in rows:
            edges.append((edge.prerequisite_skill_id, edge.target_skill_id))
            if edge.prerequisite_skill_id not in items:
                skill = await session.get(Skill, edge.prerequisite_skill_id)
                if skill is None:
                    continue
                state, proficiency, sources = _state_for_prerequisite(
                    skill.id, resume_ids, inventory
                )
                gap_value = gap_fraction(state, proficiency)
                importance = "unspecified"
                if state == "self_declared":
                    prereq_explanation = (
                        "This skill is an approved prerequisite for another skill in the plan. "
                        f"You self-reported proficiency {proficiency}/5; this is not "
                        "resume-verified evidence."
                    )
                elif state == "resume_supported":
                    prereq_explanation = (
                        "This skill is an approved prerequisite for another skill in the plan. "
                        "Your resume or confirmed inventory mentions it; a mention does not "
                        "establish mastery."
                    )
                else:
                    prereq_explanation = (
                        "This skill is an approved prerequisite for another skill in the plan; "
                        "direct evidence for it was not found."
                    )
                items[skill.id] = {
                    "skill_id": skill.id,
                    "slug": skill.slug,
                    "name": skill.name,
                    "importance": importance,
                    "evidence_state": state,
                    "evidence_sources": sources,
                    "self_reported_proficiency": proficiency
                    if "self_declared_inventory" in sources
                    else None,
                    "demand_share": None,
                    "demand_postings": None,
                    "gap_fraction": gap_value,
                    "priority_weight": priority_weight(
                        target_type=gap["target"]["type"],
                        importance=importance,
                        gap=gap_value,
                        demand_share=None,
                    ),
                    "explanation": prereq_explanation,
                    "core_skill_position": None,
                }
                frontier.add(skill.id)

    # Validate this target's complete prerequisite closure before generating any items.
    try:
        topological_order(
            {skill_id: item["priority_weight"] for skill_id, item in items.items()}, edges
        )
    except ValueError as exc:
        raise ConflictError(
            "The approved prerequisite graph for this roadmap contains a cycle"
        ) from exc
    return items, edges


async def _target_record(
    session: AsyncSession, target_type: str, target_role_id: int | None, target_job_id: int | None
) -> dict[str, Any]:
    if target_type == "role" and target_role_id is not None:
        role = await session.get(Role, target_role_id)
        return {
            "type": "role",
            "id": target_role_id,
            "slug": role.slug if role else None,
            "name": role.name if role else "Role",
        }
    if target_job_id is not None:
        posting = await session.scalar(
            select(JobPosting)
            .where(JobPosting.id == target_job_id)
            .options(selectinload(JobPosting.company))
        )
        return {
            "type": "job",
            "id": target_job_id,
            "title": posting.title if posting else "Job posting",
            "company": posting.company.name if posting and posting.company else None,
            "url": posting.url if posting else None,
        }
    return {"type": target_type}


async def roadmap_summary(session: AsyncSession, row: LearningRoadmap) -> dict[str, Any]:
    items = list(
        (await session.scalars(select(RoadmapItem).where(RoadmapItem.roadmap_id == row.id))).all()
    )
    required = [item for item in items if item.is_required]
    completed = sum(item.status == "completed" for item in required)
    return {
        "id": row.id,
        "parent_roadmap_id": row.parent_roadmap_id,
        "target_type": row.target_type,
        "target": await _target_record(
            session, row.target_type, row.target_role_id, row.target_job_id
        ),
        "revision": row.revision,
        "status": row.status,
        "is_stale": row.is_stale,
        "overall_progress": round(completed / len(required), 4) if required else 0.0,
        "total_items": len(required),
        "completed_items": completed,
        "generated_at": row.generated_at,
    }


async def list_roadmaps(
    session: AsyncSession,
    user: User,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    stmt = select(LearningRoadmap).where(LearningRoadmap.user_id == user.id)
    if status is not None:
        stmt = stmt.where(LearningRoadmap.status == status)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        (
            await session.scalars(
                stmt.order_by(
                    LearningRoadmap.created_at.desc(),
                    LearningRoadmap.revision.desc(),
                    LearningRoadmap.id,
                )
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return {
        "items": [await roadmap_summary(session, row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def _roadmap_item_out(
    session: AsyncSession,
    item: RoadmapItem,
    skills: dict[int, Skill],
    previous_skill_ids: set[int] | None,
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(RoadmapItemResource, LearningResource)
            .join(LearningResource, LearningResource.id == RoadmapItemResource.resource_id)
            # A link made earlier is hidden once its resource is edited, rejected or disabled.
            .where(RoadmapItemResource.roadmap_item_id == item.id, *_REVIEWED)
            .order_by(RoadmapItemResource.position)
        )
    ).all()
    resources = [
        {
            "id": resource.id,
            "title": resource.title,
            "provider": resource.provider,
            "canonical_url": resource.canonical_url,
            "resource_type": resource.resource_type,
            "difficulty": resource.difficulty,
            "estimated_hours": resource.estimated_hours,
            "pricing_status": resource.pricing_status,
            "cost_amount": resource.cost_amount,
            "currency": resource.currency,
            "provenance": resource.provenance,
            "verified_at": resource.verified_at,
            "is_active": resource.is_active,
            "review_status": resource.review_status,
            "recommendation_reason": link.recommendation_reason,
        }
        for link, resource in rows
    ]
    editorial = await session.scalar(
        select(LearningContent).where(LearningContent.skill_id == item.skill_id)
    )
    return {
        "id": item.id,
        "skill_id": item.skill_id,
        "skill_slug": skills[item.skill_id].slug,
        "skill_name": skills[item.skill_id].name,
        "position": item.position,
        "importance": item.importance,
        "evidence_state": item.evidence_state,
        "gap_fraction": float(item.gap_fraction),
        "priority_weight": float(item.priority_weight),
        "priority_explanation": item.priority_explanation,
        "learning_objective": item.learning_objective,
        "prerequisites": item.prerequisites or [],
        "resources": resources,
        "editorial_guidance": (
            {
                "difficulty": editorial.difficulty,
                "estimated_weeks": editorial.estimated_weeks,
                "steps": editorial.steps,
                "content_source": editorial.content_source,
            }
            if editorial
            else None
        ),
        "estimated_hours": item.estimated_hours,
        "status": item.status,
        "is_required": item.is_required,
        "change": (
            "no_longer_required"
            if not item.is_required
            else None
            if previous_skill_ids is None
            else "carried"
            if item.skill_id in previous_skill_ids
            else "new"
        ),
        "start_date": item.start_date,
        "target_date": item.target_date,
        "completed_at": item.completed_at,
    }


async def _changes_against_parent(
    session: AsyncSession, roadmap: LearningRoadmap, current_items: list[RoadmapItem]
) -> dict[str, list[str]] | None:
    if roadmap.parent_roadmap_id is None:
        return None
    old = await session.get(LearningRoadmap, roadmap.parent_roadmap_id)
    if old is None:
        return None
    old_items = list(
        (await session.scalars(select(RoadmapItem).where(RoadmapItem.roadmap_id == old.id))).all()
    )
    old_by_skill = {item.skill_id: item for item in old_items if item.is_required}
    current_required = {item.skill_id: item for item in current_items if item.is_required}
    no_longer = [item for item in current_items if not item.is_required]
    all_skill_ids = (
        set(old_by_skill) | set(current_required) | {item.skill_id for item in no_longer}
    )
    if not all_skill_ids:
        return {
            "new_items": [],
            "existing_items": [],
            "completed_items": [],
            "no_longer_required": [],
            "newly_supported": [],
            "newly_missing": [],
        }
    skills = {
        skill.id: skill
        for skill in (await session.scalars(select(Skill).where(Skill.id.in_(all_skill_ids)))).all()
    }
    old_states = {item["skill_id"]: item["evidence_state"] for item in old.gap_snapshot}
    current_states = {item["skill_id"]: item["evidence_state"] for item in roadmap.gap_snapshot}
    old_ids = set(old_by_skill)
    current_ids = set(current_required)
    newly_supported = [
        skills[sid].name
        for sid in sorted(old_states.keys() & current_states.keys())
        if sid in skills
        and old_states[sid] in {"missing", "no_recorded_evidence", "related"}
        and current_states[sid] in {"supported", "resume_supported", "self_declared"}
    ]
    newly_missing = [
        skills[sid].name
        for sid in sorted(current_states.keys() & old_states.keys())
        if sid in skills
        and old_states[sid] in {"supported", "resume_supported", "self_declared"}
        and current_states[sid] in {"missing", "no_recorded_evidence"}
    ]
    return {
        "new_items": [skills[sid].name for sid in sorted(current_ids - old_ids) if sid in skills],
        "existing_items": [
            skills[sid].name for sid in sorted(current_ids & old_ids) if sid in skills
        ],
        "completed_items": [
            skills[sid].name
            for sid in sorted(old_by_skill)
            if sid in skills and old_by_skill[sid].status == "completed"
        ],
        "no_longer_required": [
            skills[item.skill_id].name for item in no_longer if item.skill_id in skills
        ],
        "newly_supported": newly_supported,
        "newly_missing": newly_missing,
    }


async def roadmap_detail(
    session: AsyncSession, user: User, roadmap_id: uuid.UUID
) -> dict[str, Any]:
    roadmap = await session.scalar(
        select(LearningRoadmap).where(
            LearningRoadmap.id == roadmap_id,
            LearningRoadmap.user_id == user.id,
        )
    )
    if roadmap is None:
        raise NotFoundError("Roadmap not found")
    summary = await roadmap_summary(session, roadmap)
    milestones = list(
        (
            await session.scalars(
                select(RoadmapMilestone)
                .where(RoadmapMilestone.roadmap_id == roadmap.id)
                .order_by(RoadmapMilestone.position)
            )
        ).all()
    )
    all_items = list(
        (
            await session.scalars(
                select(RoadmapItem)
                .where(RoadmapItem.roadmap_id == roadmap.id)
                .order_by(RoadmapItem.position)
            )
        ).all()
    )
    skill_ids = {item.skill_id for item in all_items}
    skills = {
        skill.id: skill
        for skill in (await session.scalars(select(Skill).where(Skill.id.in_(skill_ids)))).all()
    }
    by_milestone: dict[uuid.UUID, list[RoadmapItem]] = defaultdict(list)
    for item in all_items:
        by_milestone[item.milestone_id].append(item)
    previous_skill_ids: set[int] | None = None
    if roadmap.parent_roadmap_id is not None:
        previous_skill_ids = set(
            (
                await session.scalars(
                    select(RoadmapItem.skill_id).where(
                        RoadmapItem.roadmap_id == roadmap.parent_roadmap_id,
                        RoadmapItem.is_required.is_(True),
                    )
                )
            ).all()
        )
    out_milestones: list[dict[str, Any]] = []
    for milestone in milestones:
        milestone_items = by_milestone[milestone.id]
        required = [item for item in milestone_items if item.is_required]
        completed = sum(item.status == "completed" for item in required)
        out_milestones.append(
            {
                "id": milestone.id,
                "position": milestone.position,
                "title": milestone.title,
                "objective": milestone.objective,
                "estimated_hours": milestone.estimated_hours,
                # A milestone is due when its last dated item is due.
                "target_date": max(
                    (item.target_date for item in required if item.target_date), default=None
                ),
                "progress": round(completed / len(required), 4) if required else 0.0,
                "completed_items": completed,
                "total_items": len(required),
                "items": [
                    await _roadmap_item_out(session, item, skills, previous_skill_ids)
                    for item in milestone_items
                ],
            }
        )
    return {
        **summary,
        "user_id": roadmap.user_id,
        "resume_id": roadmap.resume_id,
        "cowork_session_id": roadmap.cowork_session_id,
        "input_snapshot_hash": roadmap.input_snapshot_hash,
        "formula": GAP_FORMULA,
        "milestones": out_milestones,
        "changes": await _changes_against_parent(session, roadmap, all_items),
    }


async def _resource_ids_for_skill(session: AsyncSession, skill_id: int) -> list[LearningResource]:
    return list(
        (
            await session.scalars(
                select(LearningResource)
                .join(
                    SkillLearningResource,
                    SkillLearningResource.resource_id == LearningResource.id,
                )
                .where(
                    SkillLearningResource.skill_id == skill_id,
                    *_REVIEWED,
                )
                .order_by(
                    SkillLearningResource.relevance.desc(),
                    case(
                        {"beginner": 0, "intermediate": 1, "advanced": 2},
                        value=LearningResource.difficulty,
                        else_=3,
                    ),
                    LearningResource.id,
                )
                .limit(3)
            )
        ).all()
    )


async def _create_or_recalculate(
    session: AsyncSession,
    user: User,
    settings: Settings,
    *,
    role_slug: str | None,
    job_id: int | None,
    resume_id: uuid.UUID | None,
    request_key: uuid.UUID | None,
    previous_roadmap: LearningRoadmap | None = None,
) -> dict[str, Any]:
    # Serialize this owner's generation first, so concurrent retries see each other's result.
    await session.scalar(select(User.id).where(User.id == user.id).with_for_update())
    if request_key is not None:
        prior_roadmap = await session.scalar(
            select(LearningRoadmap).where(
                LearningRoadmap.user_id == user.id,
                LearningRoadmap.request_key == request_key,
            )
        )
        if prior_roadmap is not None:
            return await roadmap_detail(session, user, prior_roadmap.id)
    gap = await build_gap_report(
        session, user, settings, role_slug=role_slug, job_id=job_id, resume_id=resume_id
    )
    if not gap["skills"]:
        raise ConflictError(
            "Not enough data to build a roadmap for this target: it has no listed skills "
            "and demand data is below the minimum sample"
        )
    if gap["target"]["type"] == "role":
        role = await session.get(Role, gap["target"]["id"])
        target_role_id, target_job_id = (role.id if role else None), None
        target_key = f"role:{role.slug}" if role else f"role:{gap['target']['id']}"
    else:
        target_role_id, target_job_id = None, int(gap["target"]["id"])
        target_key = f"job:{target_job_id}"

    existing_for_target = await session.scalar(
        select(LearningRoadmap)
        .where(
            LearningRoadmap.user_id == user.id,
            LearningRoadmap.target_key == target_key,
        )
        .order_by(LearningRoadmap.revision.desc())
        .limit(1)
        .with_for_update()
    )
    # A target planned before keeps its progress even if that revision is no longer active.
    old = previous_roadmap or existing_for_target
    old_items = (
        list(
            (
                await session.scalars(select(RoadmapItem).where(RoadmapItem.roadmap_id == old.id))
            ).all()
        )
        if old
        else []
    )
    old_by_skill = {old_item.skill_id: old_item for old_item in old_items}
    resume = await session.get(Resume, gap["resume_id"]) if gap["resume_id"] else None
    inventory, resume_ids = await student_skill_state(session, user, resume)

    item_data, all_edges = await _expand_prerequisites(session, gap, resume_ids, inventory)
    active_ids = set(item_data)
    edges = [(a, b) for a, b in all_edges if a in active_ids and b in active_ids]
    try:
        ordered = topological_order(
            {skill_id: row["priority_weight"] for skill_id, row in item_data.items()}, edges
        )
    except ValueError as exc:
        raise ConflictError(
            "The approved prerequisite graph for this roadmap contains a cycle"
        ) from exc
    depths = prerequisite_depths(ordered, edges)
    skill_ids = set(item_data)
    skills = {
        skill.id: skill
        for skill in (await session.scalars(select(Skill).where(Skill.id.in_(skill_ids)))).all()
    }
    next_revision = (existing_for_target.revision + 1) if existing_for_target else 1
    # Retire the replaced revisions first: only one may be active per target.
    for replaced in (old, existing_for_target):
        if replaced is not None and replaced.status == "active":
            replaced.status = "superseded"
            replaced.is_stale = False
    await session.flush()
    roadmap = LearningRoadmap(
        user_id=user.id,
        target_type=gap["target"]["type"],
        target_role_id=target_role_id,
        target_job_id=target_job_id,
        target_key=target_key,
        resume_id=gap["resume_id"],
        cowork_session_id=gap["cowork_session_id"],
        revision=next_revision,
        parent_roadmap_id=old.id if old else None,
        request_key=request_key,
        status="active",
        is_stale=False,
        input_snapshot_hash=_snapshot_hash(gap, edges),
        gap_snapshot=[item_data[skill_id] for skill_id in ordered],
        demand_window=gap["demand_window"],
    )
    session.add(roadmap)
    await session.flush()

    by_depth: dict[int, list[int]] = defaultdict(list)
    for skill_id in ordered:
        by_depth[depths[skill_id]].append(skill_id)
    milestone_for_depth: dict[int, RoadmapMilestone] = {}
    for position, depth in enumerate(sorted(by_depth)):
        ids = by_depth[depth]
        names = [skills[sid].name for sid in ids]
        title = (
            "Priority skills"
            if len(by_depth) == 1
            else "Stage 1: Start here"
            if position == 0
            else f"Stage {position + 1}: Builds on stage {position}"
        )
        objective = "Build learning evidence for " + ", ".join(names) + "."
        milestone = RoadmapMilestone(
            roadmap_id=roadmap.id,
            position=position,
            title=title,
            objective=objective,
        )
        session.add(milestone)
        milestone_for_depth[depth] = milestone
    await session.flush()

    milestone_hours: dict[uuid.UUID, float] = defaultdict(float)
    milestone_has_hours: set[uuid.UUID] = set()
    item_position = 0
    for skill_id in ordered:
        data = item_data[skill_id]
        skill = skills[skill_id]
        previous_item = old_by_skill.get(skill_id)
        resources = await _resource_ids_for_skill(session, skill_id)
        estimated_hours = next(
            (
                resource.estimated_hours
                for resource in resources
                if resource.estimated_hours is not None
            ),
            None,
        )
        prereq_objects = [
            {"skill_id": a, "slug": skills[a].slug, "name": skills[a].name}
            for a, b in edges
            if b == skill_id and a in skills
        ]
        objective = (
            skill.description.strip()
            if skill.description and skill.description.strip()
            else f"Develop and document evidence of {skill.name} in a relevant task or project."
        )
        milestone_id = milestone_for_depth[depths[skill_id]].id
        if estimated_hours is not None:
            milestone_hours[milestone_id] += float(estimated_hours)
            milestone_has_hours.add(milestone_id)
        item = RoadmapItem(
            roadmap_id=roadmap.id,
            milestone_id=milestone_id,
            skill_id=skill_id,
            position=item_position,
            importance=data["importance"],
            evidence_state=data["evidence_state"],
            gap_fraction=data["gap_fraction"],
            priority_weight=data["priority_weight"],
            priority_explanation=data["explanation"],
            learning_objective=objective,
            prerequisites=prereq_objects,
            estimated_hours=estimated_hours,
            status=previous_item.status if previous_item else "not_started",
            is_required=True,
            start_date=previous_item.start_date if previous_item else None,
            target_date=previous_item.target_date if previous_item else None,
            completed_at=previous_item.completed_at if previous_item else None,
        )
        session.add(item)
        await session.flush()
        for position, resource in enumerate(resources):
            session.add(
                RoadmapItemResource(
                    roadmap_item_id=item.id,
                    resource_id=resource.id,
                    position=position,
                    recommendation_reason=(
                        f"Reviewed resource associated with {skill.name}; selected for its "
                        f"{data['evidence_state'].replace('_', ' ')} learning need."
                    ),
                )
            )
        item_position += 1

    for milestone in milestone_for_depth.values():
        if milestone.id in milestone_has_hours:
            milestone.estimated_hours = round(milestone_hours[milestone.id], 2)

    no_longer = [item for item in old_items if item.skill_id not in active_ids]
    if no_longer:
        milestone = RoadmapMilestone(
            roadmap_id=roadmap.id,
            position=len(by_depth),
            title="No longer required",
            objective=(
                "These earlier items remain in your history but are not in the current gap plan."
            ),
        )
        session.add(milestone)
        await session.flush()
        no_longer_skills = {
            skill.id: skill
            for skill in (
                await session.scalars(
                    select(Skill).where(Skill.id.in_({item.skill_id for item in no_longer}))
                )
            ).all()
        }
        for old_item in no_longer:
            historical_skill = no_longer_skills.get(old_item.skill_id)
            if historical_skill is None:
                continue
            session.add(
                RoadmapItem(
                    roadmap_id=roadmap.id,
                    milestone_id=milestone.id,
                    skill_id=historical_skill.id,
                    position=item_position,
                    importance=old_item.importance,
                    evidence_state=old_item.evidence_state,
                    gap_fraction=old_item.gap_fraction,
                    priority_weight=0,
                    priority_explanation=(
                        "This skill is no longer in the current gap report; "
                        "previous progress is retained."
                    ),
                    learning_objective=old_item.learning_objective,
                    prerequisites=old_item.prerequisites,
                    estimated_hours=old_item.estimated_hours,
                    status=old_item.status,
                    is_required=False,
                    start_date=old_item.start_date,
                    target_date=old_item.target_date,
                    completed_at=old_item.completed_at,
                )
            )
            item_position += 1

    await session.flush()
    detail = await roadmap_detail(session, user, roadmap.id)
    if old is None:
        detail["changes"] = {
            "new_items": [skills[sid].name for sid in ordered],
            "existing_items": [],
            "completed_items": [],
            "no_longer_required": [],
            "newly_supported": [],
            "newly_missing": [],
        }
    return detail


async def create_roadmap(
    session: AsyncSession,
    user: User,
    settings: Settings,
    *,
    role_slug: str | None,
    job_id: int | None,
    resume_id: uuid.UUID | None,
    request_key: uuid.UUID | None,
) -> dict[str, Any]:
    return await _create_or_recalculate(
        session,
        user,
        settings,
        role_slug=role_slug,
        job_id=job_id,
        resume_id=resume_id,
        request_key=request_key,
    )


async def recalculate_roadmap(
    session: AsyncSession,
    user: User,
    settings: Settings,
    roadmap_id: uuid.UUID,
    *,
    role_slug: str | None = None,
    job_id: int | None = None,
    resume_id: uuid.UUID | None = None,
    request_key: uuid.UUID | None = None,
) -> dict[str, Any]:
    old = await session.scalar(
        select(LearningRoadmap).where(
            LearningRoadmap.id == roadmap_id,
            LearningRoadmap.user_id == user.id,
        )
    )
    if old is None:
        raise NotFoundError("Roadmap not found")
    if old.status != "active":
        raise ConflictError("Only the active roadmap revision can be recalculated")
    if role_slug is None and job_id is None:
        role = await session.get(Role, old.target_role_id) if old.target_role_id else None
        effective_role_slug = role.slug if role else None
        effective_job_id = old.target_job_id
    else:
        effective_role_slug = role_slug
        effective_job_id = job_id
    return await _create_or_recalculate(
        session,
        user,
        settings,
        role_slug=effective_role_slug,
        job_id=effective_job_id,
        resume_id=resume_id,
        request_key=request_key,
        previous_roadmap=old,
    )


async def update_roadmap_item(
    session: AsyncSession,
    user: User,
    item_id: uuid.UUID,
    values: dict[str, Any],
) -> dict[str, Any]:
    # Same owner lock as generation: a recalculation cannot copy items mid-update.
    await session.scalar(select(User.id).where(User.id == user.id).with_for_update())
    item = await session.scalar(
        select(RoadmapItem)
        .join(LearningRoadmap, LearningRoadmap.id == RoadmapItem.roadmap_id)
        .where(RoadmapItem.id == item_id, LearningRoadmap.user_id == user.id)
        .with_for_update()
    )
    if item is None:
        raise NotFoundError("Roadmap item not found")
    roadmap = await session.scalar(
        select(LearningRoadmap).where(LearningRoadmap.id == item.roadmap_id).with_for_update()
    )
    if roadmap is None:
        raise NotFoundError("Roadmap item not found")
    if roadmap.status != "active" or not item.is_required:
        raise ConflictError("Only required items in the active roadmap can be updated")
    request_key = values.pop("request_key", None)
    if request_key is not None:
        prior_event = await session.scalar(
            select(RoadmapProgressEvent).where(
                RoadmapProgressEvent.roadmap_item_id == item.id,
                RoadmapProgressEvent.request_key == request_key,
            )
        )
        if prior_event:
            return await roadmap_detail(session, user, roadmap.id)

    old_status = item.status
    old_start_date = item.start_date
    old_target_date = item.target_date
    old_completed_at = item.completed_at
    next_status = values.get("status", item.status)
    transitions = {
        "not_started": {"not_started", "in_progress", "completed", "skipped"},
        "in_progress": {"not_started", "in_progress", "completed", "skipped"},
        "completed": {"completed", "in_progress"},
        "skipped": {"skipped", "not_started", "in_progress"},
    }
    if next_status not in transitions[item.status]:
        raise InvalidInputError("This roadmap item status transition is not allowed")
    start_date = values.get("start_date", item.start_date)
    target_date = values.get("target_date", item.target_date)
    if next_status == "in_progress" and start_date is None:
        today = datetime.now(UTC).date()
        start_date = min(today, target_date) if target_date else today
    if start_date and target_date and start_date > target_date:
        raise InvalidInputError("Start date must not be after target date")
    completed_at = item.completed_at
    if next_status == "completed" and old_status != "completed":
        completed_at = datetime.now(UTC)
    elif next_status != "completed":
        completed_at = None
    item.status = next_status
    item.start_date = start_date
    item.target_date = target_date
    item.completed_at = completed_at
    if (next_status, start_date, target_date, completed_at) != (
        old_status,
        old_start_date,
        old_target_date,
        old_completed_at,
    ):
        session.add(
            RoadmapProgressEvent(
                roadmap_item_id=item.id,
                actor_id=user.id,
                from_status=old_status,
                to_status=next_status,
                start_date=start_date,
                target_date=target_date,
                completed_at=completed_at,
                request_key=request_key,
            )
        )
    await session.flush()
    return await roadmap_detail(session, user, roadmap.id)


async def progress_history(
    session: AsyncSession, user: User, roadmap_id: uuid.UUID
) -> list[dict[str, Any]]:
    roadmap = await session.scalar(
        select(LearningRoadmap).where(
            LearningRoadmap.id == roadmap_id,
            LearningRoadmap.user_id == user.id,
        )
    )
    if roadmap is None:
        raise NotFoundError("Roadmap not found")
    chain_ids: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    cursor: LearningRoadmap | None = roadmap
    while cursor is not None and cursor.id not in seen:
        seen.add(cursor.id)
        chain_ids.append(cursor.id)
        cursor = (
            await session.get(LearningRoadmap, cursor.parent_roadmap_id)
            if cursor.parent_roadmap_id
            else None
        )
    rows = (
        await session.execute(
            select(RoadmapProgressEvent, RoadmapItem, Skill, LearningRoadmap.revision)
            .join(RoadmapItem, RoadmapItem.id == RoadmapProgressEvent.roadmap_item_id)
            .join(Skill, Skill.id == RoadmapItem.skill_id)
            .join(LearningRoadmap, LearningRoadmap.id == RoadmapItem.roadmap_id)
            .where(RoadmapItem.roadmap_id.in_(chain_ids))
            .order_by(RoadmapProgressEvent.occurred_at.desc())
        )
    ).all()
    return [
        {
            "id": event.id,
            "roadmap_item_id": event.roadmap_item_id,
            "skill_id": skill.id,
            "skill_slug": skill.slug,
            "skill_name": skill.name,
            "revision": revision,
            "from_status": event.from_status,
            "to_status": event.to_status,
            "start_date": event.start_date,
            "target_date": event.target_date,
            "completed_at": event.completed_at,
            "occurred_at": event.occurred_at,
        }
        for event, _item, skill, revision in rows
    ]
