"""Forecast growth in role roadmaps, and roadmaps flagged stale when their inputs change."""

import uuid
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import Role, Skill, SkillForecast
from app.services.forecasting.service import run_forecast
from tests.integration.test_forecasting import TODAY, load_months

pytestmark = pytest.mark.integration
API = "/api/v1"
ROLE = "backend-developer"
Factory = async_sessionmaker[AsyncSession]


async def gap(api: AsyncClient, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    response = await api.get(f"{API}/gaps/me", params={"role": ROLE}, headers=headers)
    assert response.status_code == 200, response.text
    return {row["slug"]: row for row in response.json()["skills"]}


async def role_growth(factory: Factory, slug: str) -> float | None:
    async with factory() as s:
        row = await s.scalar(
            select(SkillForecast.growth)
            .join(Skill, Skill.id == SkillForecast.skill_id)
            .join(Role, Role.id == SkillForecast.role_id)
            .where(Skill.slug == slug, Role.slug == ROLE, SkillForecast.status == "published")
        )
        return None if row is None else float(row)


async def test_a_published_forecast_raises_priority_and_nothing_else_changes(
    api: AsyncClient, factory: Factory, test_settings: Settings, make_user: Any
) -> None:
    student = await make_user("student")
    await load_months(factory, first=date(2025, 1, 1), months=21, role_slug=ROLE)
    before = await gap(api, student.headers)
    assert before["python"]["forecast_growth"] is None  # no run yet: exactly Phase 5

    await run_forecast(factory, test_settings, today=TODAY)
    growth = await role_growth(factory, "python")
    assert growth is not None and growth > 0
    after = await gap(api, student.headers)

    expected = before["python"]["gap_fraction"] * 0.5 * min(growth, 0.25)
    assert after["python"]["priority_weight"] - before["python"]["priority_weight"] == (
        pytest.approx(expected, abs=1e-7)
    )
    assert after["python"]["forecast_growth"] == pytest.approx(growth)
    assert "published forecast expects" in after["python"]["explanation"]
    # Skills without a publishable forecast keep their Phase 5 priority exactly.
    for slug, row in before.items():
        if slug != "python" and after[slug]["forecast_growth"] is None:
            assert after[slug]["priority_weight"] == row["priority_weight"]


async def test_without_a_publishable_forecast_priorities_equal_phase_5_exactly(
    api: AsyncClient, factory: Factory, test_settings: Settings, make_user: Any
) -> None:
    student = await make_user("student")
    # Too little history to forecast: a run is made, and every row is insufficient_data.
    await load_months(factory, first=date(2026, 3, 1), months=7, role_slug=ROLE)
    before = await gap(api, student.headers)
    await run_forecast(factory, test_settings, today=TODAY)
    after = await gap(api, student.headers)
    assert before.keys() == after.keys() and before
    for slug, row in before.items():
        assert after[slug]["priority_weight"] == row["priority_weight"]
        assert after[slug]["forecast_growth"] is None


async def _roadmap(api: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    created = await api.post(
        f"{API}/me/roadmaps",
        json={"role_slug": ROLE, "request_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _is_stale(api: AsyncClient, headers: dict[str, str], roadmap_id: str) -> bool:
    response = await api.get(f"{API}/me/roadmaps/{roadmap_id}", headers=headers)
    return bool(response.json()["is_stale"])


async def test_roadmaps_are_flagged_stale_when_resources_prerequisites_or_forecasts_change(
    api: AsyncClient, factory: Factory, test_settings: Settings, make_user: Any
) -> None:
    admin, student = await make_user("admin"), await make_user("student")
    await load_months(factory, first=date(2025, 1, 1), months=21, role_slug=ROLE)
    roadmap = await _roadmap(api, student.headers)
    rid = roadmap["id"]
    in_plan = {item["skill_slug"] for m in roadmap["milestones"] for item in m["items"]}
    assert {"python", "sql"} <= in_plan and "rust" not in in_plan
    assert roadmap["is_stale"] is False

    def resource(slug: str, url: str) -> dict[str, Any]:
        return {
            "title": f"Guide to {slug}",
            "provider": "Fixture",
            "canonical_url": url,
            "resource_type": "tutorial",
            "provenance": "test fixture",
            "skill_slugs": [slug],
        }

    # A resource for a skill that is NOT in the plan: nothing to flag.
    other = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json=resource("rust", "https://example.test/rust"),
    )
    await api.patch(
        f"{API}/admin/learning/resources/{other.json()['id']}/review",
        headers=admin.headers,
        json={"status": "approved"},
    )
    assert await _is_stale(api, student.headers, rid) is False

    # Approving a resource for a skill in the plan flags it.
    mine = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json=resource("python", "https://example.test/python"),
    )
    assert (
        await _is_stale(api, student.headers, rid)
    ) is False  # pending: students see nothing yet
    await api.patch(
        f"{API}/admin/learning/resources/{mine.json()['id']}/review",
        headers=admin.headers,
        json={"status": "approved"},
    )
    assert await _is_stale(api, student.headers, rid) is True

    # Recalculating clears it; then a prerequisite touching the plan flags it again.
    recalculated = await api.post(f"{API}/me/roadmaps/{rid}/recalculate", headers=student.headers)
    new_id = recalculated.json()["id"]
    assert recalculated.json()["is_stale"] is False
    edge = await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={"prerequisite_skill": "sql", "target_skill": "python", "source": "curated"},
    )
    assert await _is_stale(api, student.headers, new_id) is False  # pending edges change nothing
    await api.patch(
        f"{API}/admin/learning/prerequisites/{edge.json()['id']}/review",
        headers=admin.headers,
        json={"status": "approved"},
    )
    assert await _is_stale(api, student.headers, new_id) is True

    # A forecast run that publishes new growth for this role flags it; a repeat does not.
    again = await api.post(f"{API}/me/roadmaps/{new_id}/recalculate", headers=student.headers)
    latest = again.json()["id"]
    assert again.json()["is_stale"] is False
    first = await run_forecast(factory, test_settings, today=TODAY)
    assert first["status"] == "created"
    assert await _is_stale(api, student.headers, latest) is True
    final = await api.post(f"{API}/me/roadmaps/{latest}/recalculate", headers=student.headers)
    again_run = await run_forecast(factory, test_settings, today=TODAY)
    assert again_run["status"] == "unchanged"
    assert await _is_stale(api, student.headers, final.json()["id"]) is False
