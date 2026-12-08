"""The three candidate models. Each takes the history (oldest first) and a horizon and returns
that many forecasts, clipped to [0, 1]. All are deterministic.

- seasonal naive: repeat the value from one season ago (season 12 when the history is at least
  a year, otherwise the last value). This is the baseline every other model must beat.
- ETS (statsmodels Holt-Winters): additive damped trend; a yearly additive season only when
  there are at least two full years, otherwise no season.
- gradient boosting on lag features, predicting next month's *change* and rolled forward.
"""

import warnings
from collections.abc import Callable, Sequence

import numpy as np

SEASON = 12
MIN_ETS_POINTS = 10  # heuristic initialisation in statsmodels needs 10 observations
MIN_SEASONAL_ETS_POINTS = 2 * SEASON
GB_LAGS = 3
GB_MIN_ROWS = 5

Forecaster = Callable[[Sequence[float], int], list[float]]


def _clip(values: Sequence[float]) -> list[float]:
    return [float(min(1.0, max(0.0, v))) for v in values]


def seasonal_naive(history: Sequence[float], horizon: int) -> list[float]:
    if not history:
        raise ValueError("empty history")
    if len(history) < SEASON:
        return _clip([history[-1]] * horizon)
    out: list[float] = []
    for step in range(1, horizon + 1):
        # The same calendar month one (or more) year earlier, wrapping for long horizons.
        out.append(history[len(history) - SEASON + ((step - 1) % SEASON)])
    return _clip(out)


def ets(history: Sequence[float], horizon: int) -> list[float]:
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    if len(history) < MIN_ETS_POINTS:
        raise ValueError("too short for ETS")
    seasonal = "add" if len(history) >= MIN_SEASONAL_ETS_POINTS else None
    y = np.asarray(history, dtype=float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # convergence chatter on near-constant series
        model = ExponentialSmoothing(
            y,
            trend="add",
            damped_trend=True,
            seasonal=seasonal,
            seasonal_periods=SEASON if seasonal else None,
            initialization_method="estimated" if seasonal else "heuristic",
        ).fit()
        prediction = model.forecast(horizon)
    if not np.all(np.isfinite(prediction)):
        raise ValueError("ETS did not converge")
    return _clip(prediction.tolist())


def _features(levels: Sequence[float]) -> list[float]:
    """Features for predicting the step after `levels`: the last GB_LAGS levels, the last two
    changes and the mean of the last three."""
    last = list(levels[-GB_LAGS:])
    d1 = levels[-1] - levels[-2]
    d2 = levels[-2] - levels[-3]
    return [*last, d1, d2, sum(last) / len(last)]


def gradient_boosting(history: Sequence[float], horizon: int) -> list[float]:
    from sklearn.ensemble import GradientBoostingRegressor

    levels = list(history)
    rows = [
        (_features(levels[: i + 1]), levels[i + 1] - levels[i])
        for i in range(GB_LAGS, len(levels) - 1)
    ]
    if len(rows) < GB_MIN_ROWS:
        raise ValueError("too short for gradient boosting")
    x = np.asarray([r[0] for r in rows])
    y = np.asarray([r[1] for r in rows])
    model = GradientBoostingRegressor(
        n_estimators=60, learning_rate=0.05, max_depth=2, min_samples_leaf=2, random_state=0
    ).fit(x, y)
    out: list[float] = []
    for _ in range(horizon):
        step = float(model.predict(np.asarray([_features(levels)]))[0])
        nxt = min(1.0, max(0.0, levels[-1] + step))
        out.append(nxt)
        levels.append(nxt)
    return out


# Order matters: on a tie the earlier (simpler) model wins.
MODELS: dict[str, Forecaster] = {
    "seasonal_naive": seasonal_naive,
    "ets": ets,
    "gradient_boosting": gradient_boosting,
}
BASELINE = "seasonal_naive"
