"""Flag active roadmaps stale when something they were built from changes.

Flagging never edits a roadmap or its progress. The student sees "out of date" and chooses to
recalculate, which creates a new revision. Kept free of other learning imports so the gap
report, the forecast service and the admin endpoints can all use it without import cycles.
"""

from collections.abc import Iterable

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LearningRoadmap, RoadmapItem


async def mark_roadmaps_stale_for_skills(session: AsyncSession, skill_ids: Iterable[int]) -> int:
    """Active roadmaps that contain an item for any of these skills (a resource or a
    prerequisite touching that skill changed). Returns how many were newly flagged."""
    ids = set(skill_ids)
    if not ids:
        return 0
    affected = select(RoadmapItem.roadmap_id).where(RoadmapItem.skill_id.in_(ids))
    result = await session.execute(
        update(LearningRoadmap)
        .where(
            LearningRoadmap.status == "active",
            LearningRoadmap.is_stale.is_(False),
            LearningRoadmap.id.in_(affected),
        )
        .values(is_stale=True)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def mark_role_roadmaps_stale(session: AsyncSession, role_ids: Iterable[int]) -> int:
    """Active role-target roadmaps for these roles (their forecast growth changed)."""
    ids = set(role_ids)
    if not ids:
        return 0
    result = await session.execute(
        update(LearningRoadmap)
        .where(
            LearningRoadmap.status == "active",
            LearningRoadmap.is_stale.is_(False),
            LearningRoadmap.target_type == "role",
            LearningRoadmap.target_role_id.in_(ids),
        )
        .values(is_stale=True)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
