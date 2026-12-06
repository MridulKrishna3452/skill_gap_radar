"""Run forecasts over the stored demand series, persist them, and read them back.

A run is reproducible and idempotent: its `input_hash` covers the thresholds, the model
version and every number the models see. Running again over unchanged data does nothing.
Only one run executes at a time (a partial unique index), so concurrent triggers cannot
produce two conflicting result sets.
"""

import asyncio
import hashlib
import json
import logging
import platform
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import (
    ForecastPoint,
    ForecastRun,
    Role,
    Skill,
    SkillDemandMonthly,
    SkillForecast,
)
from app.services.analytics.demand import monthly_totals
from app.services.forecasting.backtest import ForecastConfig, SeriesResult, evaluate_series
from app.services.forecasting.series import ScopeHistory, add_months, scope_history, share_series
from app.services.learning.staleness import mark_role_roadmaps_stale

logger = logging.getLogger(__name__)
MODEL_VERSION = "forecast-1"
STALE_RUN_AFTER = timedelta(hours=2)
CHART_MONTHS = 24


def config_from_settings(settings: Settings) -> ForecastConfig:
    return ForecastConfig(
        min_history_months=settings.FORECAST_MIN_HISTORY_MONTHS,
        min_postings=settings.FORECAST_MIN_POSTINGS,
        max_smape=settings.FORECAST_MAX_SMAPE,
    )


def library_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        **{name: version(name) for name in ("numpy", "scipy", "scikit-learn", "statsmodels")},
    }


@dataclass
class ScopeInput:
    role_id: int | None
    role_slug: str | None
    history: ScopeHistory
    totals: dict[date, int]


@dataclass
class ForecastInputs:
    scopes: list[ScopeInput]
    counts: dict[tuple[int | None, int], dict[date, int]]  # (role_id, skill_id) -> month -> n
    skill_ids: list[int]


async def load_inputs(session: AsyncSession, config: ForecastConfig, today: date) -> ForecastInputs:
    roles = (await session.execute(select(Role.id, Role.slug).order_by(Role.id))).all()
    scopes: list[ScopeInput] = []
    for role_id, slug in [(None, None), *[(r[0], r[1]) for r in roles]]:
        totals = await monthly_totals(session, role_id)
        history = scope_history(totals, min_postings=config.min_postings, today=today)
        scopes.append(ScopeInput(role_id, slug, history, totals))
    counts: dict[tuple[int | None, int], dict[date, int]] = {}
    rows = await session.execute(
        select(
            SkillDemandMonthly.role_id,
            SkillDemandMonthly.skill_id,
            SkillDemandMonthly.month,
            SkillDemandMonthly.postings_with_skill,
        )
    )
    for role_id, skill_id, month, n in rows.all():
        counts.setdefault((role_id, skill_id), {})[month] = int(n)
    skill_ids = list((await session.scalars(select(Skill.id).order_by(Skill.id))).all())
    return ForecastInputs(scopes, counts, skill_ids)


def input_hash(inputs: ForecastInputs, config: ForecastConfig) -> str:
    """Hash of everything a model can see, so equal hashes mean equal results."""
    payload: dict[str, Any] = {"config": asdict(config), "version": MODEL_VERSION, "scopes": []}
    for scope in inputs.scopes:
        months = scope.history.months
        entry: dict[str, Any] = {
            "role": scope.role_id,
            "months": [m.isoformat() for m in months],
            "totals": [scope.totals[m] for m in months],
            "valid": scope.history.valid_months,
            "last": scope.history.last_complete_month.isoformat()
            if scope.history.last_complete_month
            else None,
            "skills": {
                str(sid): [inputs.counts.get((scope.role_id, sid), {}).get(m, 0) for m in months]
                for sid in inputs.skill_ids
                if any(inputs.counts.get((scope.role_id, sid), {}).get(m, 0) for m in months)
            }
            if scope.history.valid_months >= config.min_history_months
            else {},
        }
        payload["scopes"].append(entry)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@dataclass
class ComputedForecast:
    role_id: int | None
    skill_id: int
    history: ScopeHistory
    result: SeriesResult
    last_share: float | None


def compute_forecasts(inputs: ForecastInputs, config: ForecastConfig) -> list[ComputedForecast]:
    """Pure CPU work: evaluate every (scope, skill). No database access."""
    out: list[ComputedForecast] = []
    for scope in inputs.scopes:
        history = scope.history
        enough = history.valid_months >= config.min_history_months
        for skill_id in inputs.skill_ids:
            if not enough:
                result = SeriesResult(
                    "insufficient_data", "history_too_short", history.valid_months
                )
                out.append(ComputedForecast(scope.role_id, skill_id, history, result, None))
                continue
            counts = inputs.counts.get((scope.role_id, skill_id), {})
            y = share_series(history.months, scope.totals, counts)
            if not any(y):
                result = SeriesResult("not_publishable", "no_mentions", len(y))
            else:
                result = evaluate_series(y, config)
            out.append(ComputedForecast(scope.role_id, skill_id, history, result, y[-1]))
    return out


def _summary(inputs: ForecastInputs, computed: list[ComputedForecast]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    reasons: dict[str, int] = {}
    models: dict[str, int] = {}
    for item in computed:
        by_status[item.result.status] = by_status.get(item.result.status, 0) + 1
        if item.result.reason:
            reasons[item.result.reason] = reasons.get(item.result.reason, 0) + 1
        if item.result.publishable and item.result.model_name:
            models[item.result.model_name] = models.get(item.result.model_name, 0) + 1
    return {
        "series": len(computed),
        "by_status": by_status,
        "reasons": reasons,
        "published_models": models,
        "scopes": [
            {
                "role_slug": s.role_slug,
                "valid_months": s.history.valid_months,
                "first_month": s.history.first_month.isoformat() if s.history.first_month else None,
                "last_complete_month": s.history.last_complete_month.isoformat()
                if s.history.last_complete_month
                else None,
                "excluded_partial_month": s.history.excluded_partial_month.isoformat()
                if s.history.excluded_partial_month
                else None,
                "low_sample_months": s.history.low_sample_months,
            }
            for s in inputs.scopes
        ],
    }


async def _fail_stale_runs(session: AsyncSession) -> None:
    cutoff = datetime.now(UTC) - STALE_RUN_AFTER
    stale = (
        await session.scalars(
            select(ForecastRun).where(
                ForecastRun.status == "running", ForecastRun.started_at < cutoff
            )
        )
    ).all()
    for run in stale:
        run.status, run.error_code, run.finished_at = "failed", "stale_run", datetime.now(UTC)
    if stale:
        await session.commit()


async def run_forecast(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    trigger: str = "manual",
    today: date | None = None,
) -> dict[str, Any]:
    """Compute and store forecasts. Returns {status: created|unchanged|already_running, ...}."""
    config = config_from_settings(settings)
    today = today or datetime.now(UTC).date()
    async with factory() as session:
        await _fail_stale_runs(session)
        inputs = await load_inputs(session, config, today)
        digest = input_hash(inputs, config)
        existing = await session.scalar(
            select(ForecastRun.id).where(
                ForecastRun.status == "succeeded", ForecastRun.input_hash == digest
            )
        )
        if existing is not None:
            return {"status": "unchanged", "run_id": existing}
        run = ForecastRun(
            status="running",
            trigger=trigger,
            model_version=MODEL_VERSION,
            config=asdict(config),
            versions=library_versions(),
            input_hash=digest,
        )
        session.add(run)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return {"status": "already_running"}
        run_id = run.id

    try:
        computed = await asyncio.to_thread(compute_forecasts, inputs, config)
        async with factory() as session:
            await _persist(session, run_id, inputs, computed)
            await session.commit()
    except Exception:
        logger.exception("Forecast run %s failed", run_id)
        async with factory() as session:
            failed = await session.get(ForecastRun, run_id)
            if failed is not None:
                failed.status, failed.error_code = "failed", "compute_error"
                failed.finished_at = datetime.now(UTC)
                await session.commit()
        raise
    return {"status": "created", "run_id": run_id}


async def _persist(
    session: AsyncSession, run_id: int, inputs: ForecastInputs, computed: list[ComputedForecast]
) -> None:
    rows: list[tuple[SkillForecast, SeriesResult, ScopeHistory]] = []
    for item in computed:
        r, h = item.result, item.history
        row = SkillForecast(
            run_id=run_id,
            skill_id=item.skill_id,
            role_id=item.role_id,
            status=r.status,
            reason=r.reason,
            history_months=r.history_months,
            first_month=h.first_month,
            last_month=h.last_complete_month,
            last_actual_share=item.last_share,
            model_name=r.model_name,
            selection_smape=r.selection_smape,
            selection_mae=r.selection_mae,
            baseline_selection_smape=r.baseline_selection_smape,
            holdout_smape=r.holdout_smape,
            holdout_mae=r.holdout_mae,
            baseline_holdout_smape=r.baseline_holdout_smape,
            backtest_errors=r.backtest_errors,
            growth=r.growth if r.publishable else None,
        )
        session.add(row)
        rows.append((row, r, h))
    await session.flush()
    for row, r, h in rows:
        if not r.publishable or h.last_complete_month is None:
            continue
        for step, (point, low, high) in enumerate(r.forecast, start=1):
            session.add(
                ForecastPoint(
                    forecast_id=row.id,
                    month=add_months(h.last_complete_month, step),
                    predicted=point,
                    lower=low,
                    upper=high,
                )
            )
    run = await session.get(ForecastRun, run_id)
    if run is None:
        raise LookupError(f"forecast run {run_id} disappeared")
    run.status = "succeeded"
    run.finished_at = datetime.now(UTC)
    run.data_through = max(
        (s.history.last_complete_month for s in inputs.scopes if s.history.last_complete_month),
        default=None,
    )
    run.summary = _summary(inputs, computed)
    await _flag_roadmaps_after(session, run_id, computed)


def _growth_map(
    rows: list[tuple[int | None, int, float]],
) -> dict[tuple[int, int], float]:
    return {(role, skill): growth for role, skill, growth in rows if role is not None}


async def _flag_roadmaps_after(
    session: AsyncSession, run_id: int, computed: list[ComputedForecast]
) -> None:
    """If this run changes which role skills have a published growth (or its size), roadmaps
    for those roles are out of date: their priorities would now differ."""
    new = _growth_map(
        [
            (c.role_id, c.skill_id, c.result.growth)
            for c in computed
            if c.result.publishable and c.result.growth is not None
        ]
    )
    previous_id = await session.scalar(
        select(ForecastRun.id)
        .where(ForecastRun.status == "succeeded", ForecastRun.id < run_id)
        .order_by(ForecastRun.id.desc())
        .limit(1)
    )
    old: dict[tuple[int, int], float] = {}
    if previous_id is not None:
        rows = await session.execute(
            select(SkillForecast.role_id, SkillForecast.skill_id, SkillForecast.growth).where(
                SkillForecast.run_id == previous_id,
                SkillForecast.status == "published",
                SkillForecast.growth.is_not(None),
            )
        )
        old = _growth_map([(r, s, float(g)) for r, s, g in rows.all() if g is not None])
    changed_roles = {
        role
        for role, skill in set(new) | set(old)
        if abs(new.get((role, skill), 0.0) - old.get((role, skill), 0.0)) > 1e-9
    }
    await mark_role_roadmaps_stale(session, changed_roles)


# ---- reading ---------------------------------------------------------------------------------


async def latest_run(session: AsyncSession) -> ForecastRun | None:
    row: ForecastRun | None = await session.scalar(
        select(ForecastRun)
        .where(ForecastRun.status == "succeeded")
        .order_by(ForecastRun.id.desc())
        .limit(1)
    )
    return row


async def points_for(
    session: AsyncSession, forecast_ids: list[int]
) -> dict[int, list[ForecastPoint]]:
    if not forecast_ids:
        return {}
    rows = await session.scalars(
        select(ForecastPoint)
        .where(ForecastPoint.forecast_id.in_(forecast_ids))
        .order_by(ForecastPoint.forecast_id, ForecastPoint.month)
    )
    grouped: dict[int, list[ForecastPoint]] = {}
    for point in rows:
        grouped.setdefault(point.forecast_id, []).append(point)
    return grouped


async def published_growth(
    session: AsyncSession, role_id: int, skill_ids: list[int]
) -> dict[int, float]:
    """Forecast growth for the skills of one role whose latest forecast is published. Skills
    without a publishable forecast are simply absent, so callers cannot use a guess."""
    run = await latest_run(session)
    if run is None or not skill_ids:
        return {}
    rows = await session.execute(
        select(SkillForecast.skill_id, SkillForecast.growth).where(
            SkillForecast.run_id == run.id,
            SkillForecast.role_id == role_id,
            SkillForecast.skill_id.in_(skill_ids),
            SkillForecast.status == "published",
            SkillForecast.growth.is_not(None),
        )
    )
    return {int(sid): float(g) for sid, g in rows.all() if g is not None}


async def count_by_status(session: AsyncSession, run_id: int) -> dict[str, int]:
    rows = await session.execute(
        select(SkillForecast.status, func.count())
        .where(SkillForecast.run_id == run_id)
        .group_by(SkillForecast.status)
    )
    return {s: int(n) for s, n in rows.all()}
