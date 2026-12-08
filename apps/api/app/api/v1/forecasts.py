"""Skill demand forecasts. Reads are public market data (per-IP limit); running is admin only.

A forecast is shown with prediction intervals only when it passed every publishability check
(docs/forecasting.md). Otherwise the response says why, and carries no predicted values.
"""

from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Pagination,
    get_app_settings,
    get_db,
    get_task_queue,
    pagination,
    require_admin,
)
from app.api.v1.forecast_schemas import (
    REASON_TEXT,
    ForecastDetail,
    ForecastList,
    ForecastMetrics,
    ForecastOut,
    ForecastPointOut,
    ForecastRunAccepted,
    ForecastRunAdminOut,
    ForecastRunOut,
    HistoryPoint,
    RoleRef,
    ScopeStatus,
    SkillRef,
)
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models import ForecastRun, Role, Skill, SkillDemandMonthly, SkillForecast, User
from app.services import audit
from app.services.analytics.demand import monthly_totals
from app.services.forecasting import service as forecasting
from app.workers.queue import TaskQueue

router = APIRouter(tags=["forecasts"])
admin_router = APIRouter(tags=["forecasts"], dependencies=[Depends(require_admin)])


def _run_out(run: ForecastRun, counts: dict[str, int]) -> ForecastRunOut:
    required = int(run.config.get("min_history_months", 0))
    scopes = [
        ScopeStatus(
            role_slug=s["role_slug"],
            valid_months=s["valid_months"],
            required_months=required,
            first_month=s["first_month"],
            last_complete_month=s["last_complete_month"],
            low_sample_months=s["low_sample_months"],
        )
        for s in run.summary.get("scopes", [])
    ]
    return ForecastRunOut(
        id=run.id,
        trigger=run.trigger,
        finished_at=run.finished_at,
        data_through=run.data_through,
        model_version=run.model_version,
        config=run.config,
        counts=counts,
        scopes=scopes,
    )


def _forecast_out(
    row: SkillForecast,
    skill: Skill,
    role: Role | None,
    run: ForecastRun,
    points: list[Any],
) -> ForecastOut:
    published = row.status == "published"
    return ForecastOut(
        skill=SkillRef(id=skill.id, slug=skill.slug, name=skill.name),
        role=RoleRef(id=role.id, slug=role.slug, name=role.name) if role else None,
        status=row.status,
        reason=row.reason,
        reason_text=REASON_TEXT.get(row.reason or "") if row.reason else None,
        history_months=row.history_months,
        required_months=int(run.config.get("min_history_months", 0)),
        first_month=row.first_month,
        last_month=row.last_month,
        last_actual_share=row.last_actual_share,
        model_name=row.model_name,
        model_version=run.model_version,
        interval_level=float(run.config.get("interval_level", 0.8)) if published else None,
        metrics=ForecastMetrics(
            selection_smape=row.selection_smape,
            selection_mae=row.selection_mae,
            baseline_selection_smape=row.baseline_selection_smape,
            holdout_smape=row.holdout_smape,
            holdout_mae=row.holdout_mae,
            baseline_holdout_smape=row.baseline_holdout_smape,
            backtest_errors=row.backtest_errors,
        )
        if row.model_name
        else None,
        growth=row.growth if published else None,
        points=[
            ForecastPointOut(month=p.month, predicted=p.predicted, lower=p.lower, upper=p.upper)
            for p in points
        ]
        if published
        else [],
    )


async def _role(session: AsyncSession, slug: str | None) -> Role | None:
    if not slug:
        return None
    role = await session.scalar(select(Role).where(Role.slug == slug))
    if role is None:
        raise NotFoundError(f"Role '{slug}' not found")
    return role


@router.get(
    "/forecasts",
    response_model=ForecastList,
    summary="Demand forecasts from the latest run",
    description="Share of postings that will mention each skill over the next months, with "
    "prediction intervals. By default only published forecasts are listed. A skill is "
    "published only if its history is long enough and the model beat the seasonal-naive "
    "baseline on months it had not seen, with a holdout sMAPE under the threshold. "
    "`run.scopes` shows how much usable history each role has, so an empty list can be "
    "explained.",
)
async def list_forecasts(
    role: str | None = Query(None, description="Role slug; omit for all roles"),
    status_filter: Literal["published", "not_publishable", "insufficient_data", "all"] = Query(
        "published", alias="status"
    ),
    page: Pagination = Depends(pagination),
    session: AsyncSession = Depends(get_db),
) -> ForecastList:
    role_row = await _role(session, role)
    run = await forecasting.latest_run(session)
    if run is None:
        return ForecastList(
            run=None,
            items=[],
            total=0,
            limit=page.limit,
            offset=page.offset,
            message=REASON_TEXT["no_forecast_run"],
        )
    conds = [SkillForecast.run_id == run.id]
    conds.append(
        SkillForecast.role_id.is_(None)
        if role_row is None
        else SkillForecast.role_id == role_row.id
    )
    if status_filter != "all":
        conds.append(SkillForecast.status == status_filter)
    total = int(
        await session.scalar(select(func.count()).select_from(SkillForecast).where(*conds)) or 0
    )
    rows = (
        await session.execute(
            select(SkillForecast, Skill)
            .join(Skill, Skill.id == SkillForecast.skill_id)
            .where(*conds)
            .order_by(SkillForecast.growth.desc().nulls_last(), Skill.slug)
            .limit(page.limit)
            .offset(page.offset)
        )
    ).all()
    points = await forecasting.points_for(session, [r.id for r, _ in rows])
    counts = await forecasting.count_by_status(session, run.id)
    items = [_forecast_out(r, s, role_row, run, points.get(r.id, [])) for r, s in rows]
    message = None
    if not items and status_filter == "published":
        message = (
            "No skill has a publishable forecast yet. See run.scopes for the history available."
        )
    return ForecastList(
        run=_run_out(run, counts),
        items=items,
        total=total,
        limit=page.limit,
        offset=page.offset,
        message=message,
    )


async def _history(
    session: AsyncSession,
    skill_id: int,
    role_id: int | None,
    min_postings: int,
) -> list[HistoryPoint]:
    totals = await monthly_totals(session, role_id)
    if not totals:
        return []
    cond = (
        SkillDemandMonthly.role_id.is_(None)
        if role_id is None
        else SkillDemandMonthly.role_id == role_id
    )
    counts = {
        m: int(n)
        for m, n in (
            await session.execute(
                select(SkillDemandMonthly.month, SkillDemandMonthly.postings_with_skill).where(
                    SkillDemandMonthly.skill_id == skill_id, cond
                )
            )
        ).all()
    }
    latest = max(totals)
    current = date.today().replace(day=1)
    months = sorted(m for m in totals if m < current or m == latest)[-forecasting.CHART_MONTHS :]
    return [
        HistoryPoint(
            month=m,
            postings=totals[m],
            postings_with_skill=counts.get(m, 0),
            share=counts.get(m, 0) / totals[m],
            usable=totals[m] >= min_postings and m != latest,
            partial=m == latest,
        )
        for m in months
    ]


@router.get(
    "/forecasts/{skill_slug}",
    response_model=ForecastDetail,
    summary="Forecast for one skill",
    description="Returns the forecast with intervals when published. Otherwise returns the "
    "reason and the recent monthly history, flagging months that are too small to use and "
    "the partial latest month, and never a predicted value.",
)
async def get_forecast(
    skill_slug: str,
    role: str | None = Query(None, description="Role slug; omit for all roles"),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ForecastDetail:
    skill = await session.scalar(select(Skill).where(Skill.slug == skill_slug))
    if skill is None:
        raise NotFoundError(f"Skill '{skill_slug}' not found")
    role_row = await _role(session, role)
    role_id = role_row.id if role_row else None
    history = await _history(session, skill.id, role_id, settings.FORECAST_MIN_POSTINGS)
    run = await forecasting.latest_run(session)
    row = None
    if run is not None:
        row = await session.scalar(
            select(SkillForecast).where(
                SkillForecast.run_id == run.id,
                SkillForecast.skill_id == skill.id,
                SkillForecast.role_id.is_(None)
                if role_id is None
                else SkillForecast.role_id == role_id,
            )
        )
    if run is None or row is None:
        return ForecastDetail(
            skill=SkillRef(id=skill.id, slug=skill.slug, name=skill.name),
            role=RoleRef(id=role_row.id, slug=role_row.slug, name=role_row.name)
            if role_row
            else None,
            status="not_run",
            reason="no_forecast_run",
            reason_text=REASON_TEXT["no_forecast_run"],
            history_months=0,
            required_months=settings.FORECAST_MIN_HISTORY_MONTHS,
            history=history,
        )
    points = (await forecasting.points_for(session, [row.id])).get(row.id, [])
    base = _forecast_out(row, skill, role_row, run, points)
    return ForecastDetail(**base.model_dump(), history=history)


@admin_router.get(
    "/admin/forecasts/runs",
    response_model=list[ForecastRunAdminOut],
    summary="Forecast run history (admin)",
)
async def list_runs(
    limit: int = Query(20, ge=1, le=100), session: AsyncSession = Depends(get_db)
) -> list[ForecastRun]:
    return list(
        (
            await session.scalars(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(limit))
        ).all()
    )


@admin_router.post(
    "/admin/forecasts/runs",
    response_model=ForecastRunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a forecast run (admin)",
    description="Recomputes forecasts from the stored demand series. It reads the database "
    "only and never calls an external service. Over unchanged data it is a no-op, and only "
    "one run executes at a time.",
)
async def start_run(
    session: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
    admin: User = Depends(require_admin),
) -> ForecastRunAccepted:
    audit.record(
        session,
        "forecast.run",
        actor=admin,
        target_type="forecast_run",
        details={"requested_at": datetime.now(UTC).isoformat()},
    )
    await session.commit()
    await queue.send("forecast.run", "manual")
    return ForecastRunAccepted()
