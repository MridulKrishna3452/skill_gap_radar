"""Forecast runs over stored postings: idempotence, publishability, insufficient-data
honesty, access control and the read API. External services are never called."""

import asyncio
import hashlib
import random
from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import (
    AuditLog,
    ForecastPoint,
    ForecastRun,
    JobPosting,
    PostingSkill,
    Role,
    Skill,
    SkillForecast,
)
from app.services.analytics.demand import refresh_monthly_demand
from app.services.forecasting.series import add_months
from app.services.forecasting.service import run_forecast
from app.services.ingestion.runner import get_or_create_source
from tests.integration.conftest import RecordingQueue

pytestmark = pytest.mark.integration
API = "/api/v1"
TODAY = date(2026, 12, 6)
Factory = async_sessionmaker[AsyncSession]


async def load_months(
    factory: Factory,
    *,
    first: date,
    months: int,
    per_month: int = 40,
    trend_skill: str = "python",
    noise_skill: str = "sql",
    synthetic: bool = False,
    key: str = "fixture",
    role_slug: str | None = None,
) -> None:
    """Postings for `months` consecutive months. `trend_skill` rises from about 20 % to 55 %
    of postings; `noise_skill` is random; every other skill is absent."""
    rng = random.Random(7)
    async with factory() as s:
        source = await get_or_create_source(
            s, key, kind="file", is_synthetic=synthetic, licence="test fixture"
        )
        skills = {
            slug: sid
            for slug, sid in (await s.execute(select(Skill.slug, Skill.id))).all()
            if slug in {trend_skill, noise_skill}
        }
        role_id = (
            await s.scalar(select(Role.id).where(Role.slug == role_slug)) if role_slug else None
        )
        for m in range(months):
            month = add_months(first, m)
            trend_n = round(per_month * (0.2 + 0.35 * m / max(1, months - 1)))
            for i in range(per_month):
                tag = f"{key}-{month.isoformat()}-{i}"
                posting = JobPosting(
                    source_id=source.id,
                    external_id=tag,
                    content_hash=hashlib.sha256(tag.encode()).hexdigest(),
                    title="Engineer",
                    description=f"Role {tag}",
                    posted_at=datetime(month.year, month.month, 1 + i % 25, tzinfo=UTC),
                    extraction_status="done",
                    role_id=role_id,
                )
                s.add(posting)
                await s.flush()
                if i < trend_n:
                    s.add(
                        PostingSkill(
                            posting_id=posting.id,
                            skill_id=skills[trend_skill],
                            requirement="required",
                            confidence=0.9,
                        )
                    )
                if rng.random() < 0.25:
                    s.add(
                        PostingSkill(
                            posting_id=posting.id,
                            skill_id=skills[noise_skill],
                            requirement="required",
                            confidence=0.9,
                        )
                    )
        await refresh_monthly_demand(s)
        await s.commit()


async def runs(factory: Factory) -> list[ForecastRun]:
    async with factory() as s:
        return list((await s.scalars(select(ForecastRun).order_by(ForecastRun.id))).all())


async def test_published_skip_idempotence_and_change_detection(
    factory: Factory, test_settings: Settings
) -> None:
    # 21 months of data: the 21st (2026-09) is the latest month and is treated as partial.
    await load_months(factory, first=date(2025, 1, 1), months=21)
    first = await run_forecast(factory, test_settings, today=TODAY)
    assert first["status"] == "created"

    async with factory() as s:
        python = await s.scalar(select(Skill.id).where(Skill.slug == "python"))
        row = await s.scalar(
            select(SkillForecast).where(
                SkillForecast.run_id == first["run_id"],
                SkillForecast.skill_id == python,
                SkillForecast.role_id.is_(None),
            )
        )
        assert row is not None
        assert row.history_months == 20 and row.last_month == date(2026, 8, 1)
        # A clean rising trend with 20 usable months must pass every publishability check.
        assert row.status == "published", row.reason
        if row.status == "published":
            points = (
                await s.scalars(
                    select(ForecastPoint)
                    .where(ForecastPoint.forecast_id == row.id)
                    .order_by(ForecastPoint.month)
                )
            ).all()
            assert [p.month for p in points] == [
                date(2026, 9, 1),
                date(2026, 10, 1),
                date(2026, 11, 1),
            ]
            assert all(0 <= p.lower <= p.predicted <= p.upper <= 1 for p in points)
            assert row.holdout_smape is not None and row.holdout_smape <= 30.0
            assert row.baseline_holdout_smape is not None
            assert row.holdout_smape < row.baseline_holdout_smape
        # A skill that was never mentioned has no forecast, and says why.
        unused = await s.scalar(select(Skill.id).where(Skill.slug == "rust"))
        none_row = await s.scalar(
            select(SkillForecast).where(
                SkillForecast.run_id == first["run_id"],
                SkillForecast.skill_id == unused,
                SkillForecast.role_id.is_(None),
            )
        )
        assert none_row is not None
        assert none_row.status == "not_publishable" and none_row.reason == "no_mentions"
        # Points exist only for published rows.
        published = int(
            await s.scalar(
                select(func.count())
                .select_from(SkillForecast)
                .where(SkillForecast.status == "published")
            )
            or 0
        )
        point_count = int(await s.scalar(select(func.count()).select_from(ForecastPoint)) or 0)
        assert point_count == 3 * published

    # Same data: nothing new is written.
    again = await run_forecast(factory, test_settings, today=TODAY)
    assert again == {"status": "unchanged", "run_id": first["run_id"]}
    assert len(await runs(factory)) == 1

    # New data changes the hash, so a new run is made and the old one is kept.
    await load_months(factory, first=date(2026, 10, 1), months=1, key="later")
    changed = await run_forecast(factory, test_settings, today=date(2026, 12, 6))
    assert changed["status"] == "created" and changed["run_id"] != first["run_id"]
    assert [r.status for r in await runs(factory)] == ["succeeded", "succeeded"]


async def test_insufficient_history_publishes_nothing_and_says_so(
    factory: Factory, test_settings: Settings, api: AsyncClient
) -> None:
    # Three recent months only, like the stored Adzuna data: no consecutive 18.
    await load_months(factory, first=date(2026, 6, 1), months=5)
    result = await run_forecast(factory, test_settings, today=TODAY)
    assert result["status"] == "created"
    async with factory() as s:
        statuses = set((await s.scalars(select(SkillForecast.status))).all())
        assert statuses == {"insufficient_data"}
        assert int(await s.scalar(select(func.count()).select_from(ForecastPoint)) or 0) == 0

    listing = await api.get(f"{API}/forecasts")
    body = listing.json()
    assert listing.status_code == 200
    assert body["items"] == [] and "No skill has a publishable forecast" in body["message"]
    all_scope = next(s for s in body["run"]["scopes"] if s["role_slug"] is None)
    assert all_scope["valid_months"] == 4 and all_scope["required_months"] == 18

    detail = await api.get(f"{API}/forecasts/python")
    d = detail.json()
    assert detail.status_code == 200
    assert d["status"] == "insufficient_data" and d["points"] == []
    assert d["reason"] == "history_too_short" and d["reason_text"]
    assert d["history_months"] == 4 and d["required_months"] == 18
    assert d["interval_level"] is None and d["growth"] is None
    # The chart data flags the partial latest month rather than presenting it as complete.
    assert d["history"][-1]["partial"] is True and d["history"][-1]["usable"] is False
    assert any(h["usable"] for h in d["history"])


async def test_low_sample_months_break_the_run_instead_of_becoming_zero(
    factory: Factory, test_settings: Settings
) -> None:
    await load_months(factory, first=date(2025, 1, 1), months=10, per_month=40, key="a")
    await load_months(factory, first=date(2025, 11, 1), months=1, per_month=5, key="gap")
    await load_months(factory, first=date(2025, 12, 1), months=10, per_month=40, key="b")
    await run_forecast(factory, test_settings, today=TODAY)
    async with factory() as s:
        row = await s.scalar(select(SkillForecast).where(SkillForecast.role_id.is_(None)).limit(1))
        assert row is not None
        # 2025-12 .. 2026-08 is nine usable months after the gap; 2026-09 is partial.
        assert row.history_months == 9 and row.status == "insufficient_data"


async def test_synthetic_sources_never_feed_a_forecast(
    factory: Factory, test_settings: Settings
) -> None:
    await load_months(factory, first=date(2025, 1, 1), months=21, synthetic=True, key="fake")
    await run_forecast(factory, test_settings, today=TODAY)
    async with factory() as s:
        assert set((await s.scalars(select(SkillForecast.status))).all()) == {"insufficient_data"}


async def test_concurrent_runs_do_not_duplicate(factory: Factory, test_settings: Settings) -> None:
    await load_months(factory, first=date(2025, 1, 1), months=21)
    results = await asyncio.gather(
        run_forecast(factory, test_settings, today=TODAY),
        run_forecast(factory, test_settings, today=TODAY),
        run_forecast(factory, test_settings, today=TODAY),
    )
    assert sum(r["status"] == "created" for r in results) == 1
    assert {r["status"] for r in results} <= {"created", "unchanged", "already_running"}
    succeeded = [r for r in await runs(factory) if r.status == "succeeded"]
    assert len(succeeded) == 1
    async with factory() as s:
        per_run = int(
            await s.scalar(
                select(func.count())
                .select_from(SkillForecast)
                .where(SkillForecast.run_id == succeeded[0].id)
            )
            or 0
        )
        distinct = int(
            await s.scalar(
                select(func.count()).select_from(
                    select(SkillForecast.skill_id, SkillForecast.role_id)
                    .where(SkillForecast.run_id == succeeded[0].id)
                    .distinct()
                    .subquery()
                )
            )
            or 0
        )
        assert per_run == distinct


async def test_failed_run_is_recorded_and_does_not_block_the_next(
    factory: Factory, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    await load_months(factory, first=date(2025, 1, 1), months=21)

    def boom(*_: Any) -> Any:
        raise RuntimeError("model crash")

    monkeypatch.setattr("app.services.forecasting.service.compute_forecasts", boom)
    with pytest.raises(RuntimeError):
        await run_forecast(factory, test_settings, today=TODAY)
    failed = await runs(factory)
    assert [r.status for r in failed] == ["failed"] and failed[0].error_code == "compute_error"
    monkeypatch.undo()
    ok = await run_forecast(factory, test_settings, today=TODAY)
    assert ok["status"] == "created"


async def test_forecast_data_changes_when_the_data_changes(
    factory: Factory, test_settings: Settings, api: AsyncClient
) -> None:
    """No hardcoded numbers: the shares in the API move with the stored postings."""
    await load_months(factory, first=date(2025, 1, 1), months=21)
    await run_forecast(factory, test_settings, today=TODAY)
    before = (await api.get(f"{API}/forecasts/python")).json()
    await load_months(
        factory,
        first=date(2025, 1, 1),
        months=21,
        trend_skill="sql",
        noise_skill="python",
        key="alt",
    )
    await run_forecast(factory, test_settings, today=TODAY)
    after = (await api.get(f"{API}/forecasts/python")).json()
    assert before["last_actual_share"] != after["last_actual_share"]


async def test_api_access_and_errors(
    api: AsyncClient, make_user: Any, queue: RecordingQueue, factory: Factory
) -> None:
    student = await make_user("student")
    admin = await make_user("admin")

    # Public reads work with no run, and say so.
    empty = (await api.get(f"{API}/forecasts")).json()
    assert empty["run"] is None and empty["items"] == [] and empty["message"]
    detail = (await api.get(f"{API}/forecasts/python")).json()
    assert detail["status"] == "not_run" and detail["points"] == []

    assert (await api.get(f"{API}/forecasts/not-a-skill")).status_code == 404
    assert (await api.get(f"{API}/forecasts", params={"role": "nope"})).status_code == 404
    assert (await api.get(f"{API}/forecasts", params={"status": "bogus"})).status_code == 422

    # Running is admin only.
    assert (await api.post(f"{API}/admin/forecasts/runs")).status_code == 401
    assert (
        await api.post(f"{API}/admin/forecasts/runs", headers=student.headers)
    ).status_code == 403
    assert (
        await api.get(f"{API}/admin/forecasts/runs", headers=student.headers)
    ).status_code == 403
    accepted = await api.post(f"{API}/admin/forecasts/runs", headers=admin.headers)
    assert accepted.status_code == 202
    assert ("forecast.run", ("manual",)) in queue.sent
    async with factory() as s:
        assert await s.scalar(select(AuditLog.id).where(AuditLog.action == "forecast.run"))


async def test_role_scope_has_its_own_history(
    factory: Factory, test_settings: Settings, api: AsyncClient
) -> None:
    async with factory() as s:
        role_slug = (await s.scalars(select(Role.slug).order_by(Role.id).limit(1))).one()
    await load_months(factory, first=date(2025, 1, 1), months=21, role_slug=role_slug)
    await run_forecast(factory, test_settings, today=TODAY)
    body = (await api.get(f"{API}/forecasts/python", params={"role": role_slug})).json()
    assert body["role"]["slug"] == role_slug and body["history_months"] == 20
    other = (await api.get(f"{API}/forecasts", params={"status": "all"})).json()
    assert other["run"]["scopes"][0]["role_slug"] is None
