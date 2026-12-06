"""Rolling-origin backtest, model selection, final holdout and publishability for one series.

Protocol, for a history `y` of n valid months:

    selection region  y[: n - holdout]   models are compared here, by rolling origin
    final holdout     y[n - holdout :]   never seen during selection

1. For every origin t from `min_train` to (n - holdout - horizon) each model is fitted on
   y[:t] and asked for `horizon` steps; the actuals are y[t : t + horizon]. The training window
   only grows (expanding window), so no model ever sees a value from its own test window.
2. Models are ranked by pooled sMAPE over every (origin, step). Ties go to the simpler model.
3. The chosen model is refitted on the selection region only and scored once on the holdout.
   That number, not the selection score, decides publication.
4. A forecast is publishable only if the chosen model is not the baseline, its holdout sMAPE is
   at most `max_smape`, it beats seasonal naive on both the selection backtest and the
   holdout, and there are enough backtest errors to build intervals.
5. Intervals come from the empirical absolute errors of the chosen model at each step ahead
   (selection backtest plus holdout).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.services.forecasting.metrics import mae, smape
from app.services.forecasting.models import BASELINE, MODELS, Forecaster


@dataclass(frozen=True)
class ForecastConfig:
    min_history_months: int = 18
    min_postings: int = 30
    horizon: int = 3
    holdout: int = 3
    min_train: int = 10  # statsmodels' heuristic ETS start needs 10 points
    max_smape: float = 30.0
    interval_level: float = 0.8
    min_errors_per_step: int = 4
    output_months: int = 3

    def __post_init__(self) -> None:
        if self.holdout < 1 or self.horizon < 1 or self.output_months > self.horizon:
            raise ValueError("invalid forecast configuration")
        if self.min_history_months < self.min_train + self.holdout + self.horizon:
            raise ValueError("history requirement leaves no room for a backtest")


@dataclass(frozen=True)
class BacktestPoint:
    origin: int  # index of the first month that was not in the training window
    step: int  # 1 = next month
    actual: float
    forecast: float


@dataclass
class ModelScore:
    name: str
    smape: float
    mae: float
    points: list[BacktestPoint] = field(default_factory=list)


@dataclass
class SeriesResult:
    status: str  # published | not_publishable | insufficient_data
    reason: str | None
    history_months: int
    model_name: str | None = None
    selection_smape: float | None = None
    selection_mae: float | None = None
    baseline_selection_smape: float | None = None
    holdout_smape: float | None = None
    holdout_mae: float | None = None
    baseline_holdout_smape: float | None = None
    backtest_errors: int = 0
    models_evaluated: tuple[str, ...] = ()
    growth: float | None = None
    forecast: list[tuple[float, float, float]] = field(default_factory=list)  # point, lo, hi

    @property
    def publishable(self) -> bool:
        return self.status == "published"


def rolling_origin(
    y: Sequence[float], forecaster: Forecaster, *, start: int, end: int, horizon: int
) -> list[BacktestPoint] | None:
    """Score `forecaster` on y[:end] with origins start..end-horizon. None if the model cannot
    be fitted on one of the windows."""
    points: list[BacktestPoint] = []
    for origin in range(start, end - horizon + 1):
        train = y[:origin]  # strictly earlier than every month it is asked to predict
        try:
            predicted = forecaster(train, horizon)
        except ValueError:
            return None
        for step in range(1, horizon + 1):
            points.append(BacktestPoint(origin, step, y[origin + step - 1], predicted[step - 1]))
    return points


def _score(name: str, points: list[BacktestPoint]) -> ModelScore:
    actual = [p.actual for p in points]
    predicted = [p.forecast for p in points]
    return ModelScore(name, smape(actual, predicted), mae(actual, predicted), points)


def _quantile_error(errors: list[float], level: float) -> float:
    ordered = sorted(errors)
    rank = min(len(ordered), math.ceil(level * (len(ordered) + 1)))
    return ordered[rank - 1]


def evaluate_series(y: Sequence[float], config: ForecastConfig) -> SeriesResult:
    n = len(y)
    if n < config.min_history_months:
        return SeriesResult("insufficient_data", "history_too_short", n)

    selection_end = n - config.holdout
    scores: dict[str, ModelScore] = {}
    for name, forecaster in MODELS.items():
        points = rolling_origin(
            y, forecaster, start=config.min_train, end=selection_end, horizon=config.horizon
        )
        if points:
            scores[name] = _score(name, points)
    baseline = scores[BASELINE]
    # dict order is the tie-break order (simplest first); min() keeps the first of equals.
    best = min(scores.values(), key=lambda s: s.smape)
    result = SeriesResult(
        "not_publishable",
        None,
        n,
        model_name=best.name,
        selection_smape=best.smape,
        selection_mae=best.mae,
        baseline_selection_smape=baseline.smape,
        models_evaluated=tuple(scores),
    )

    train = y[:selection_end]
    holdout_actual = list(y[selection_end:])
    base_holdout = MODELS[BASELINE](train, config.holdout)
    result.baseline_holdout_smape = smape(holdout_actual, base_holdout)
    chosen = MODELS[best.name]
    try:
        chosen_holdout = chosen(train, config.holdout)
    except ValueError:  # selected on windows it could fit, but not on this one
        result.reason = "model_failed_on_holdout"
        return result
    result.holdout_smape = smape(holdout_actual, chosen_holdout)
    result.holdout_mae = mae(holdout_actual, chosen_holdout)

    if best.name == BASELINE:
        result.reason = "baseline_not_beaten"
        return result
    if best.smape >= baseline.smape:  # cannot happen after min(), kept as a safety net
        result.reason = "baseline_not_beaten"
        return result
    if result.holdout_smape > config.max_smape:
        result.reason = "smape_above_threshold"
        return result
    if result.holdout_smape >= result.baseline_holdout_smape:
        result.reason = "baseline_not_beaten_on_holdout"
        return result

    errors_by_step: dict[int, list[float]] = {s: [] for s in range(1, config.output_months + 1)}
    for p in best.points:
        if p.step in errors_by_step:
            errors_by_step[p.step].append(abs(p.actual - p.forecast))
    for step in range(1, config.output_months + 1):
        errors_by_step[step].append(abs(holdout_actual[step - 1] - chosen_holdout[step - 1]))
    result.backtest_errors = min(len(v) for v in errors_by_step.values())
    if result.backtest_errors < config.min_errors_per_step:
        result.reason = "insufficient_backtest_errors"
        return result

    try:
        final = chosen(y, config.output_months)
    except ValueError:
        result.reason = "model_failed_on_full_history"
        return result
    result.forecast = []
    for step, value in enumerate(final, start=1):
        width = _quantile_error(errors_by_step[step], config.interval_level)
        result.forecast.append((value, max(0.0, value - width), min(1.0, value + width)))
    recent = list(y[-config.output_months :])
    result.growth = sum(final) / len(final) - sum(recent) / len(recent)
    result.status, result.reason = "published", None
    return result
