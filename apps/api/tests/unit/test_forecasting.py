"""Forecasting core: metrics, series preparation, models, backtest leakage and publishability."""

import random
from datetime import date

import pytest

from app.services.forecasting.backtest import (
    ForecastConfig,
    evaluate_series,
    rolling_origin,
)
from app.services.forecasting.metrics import mae, smape
from app.services.forecasting.models import MODELS, ets, gradient_boosting, seasonal_naive
from app.services.forecasting.series import add_months, scope_history, share_series

CFG = ForecastConfig()


def trending(n: int = 24, seed: int = 1) -> list[float]:
    rng = random.Random(seed)
    return [0.10 + 0.01 * i + rng.uniform(-0.003, 0.003) for i in range(n)]


# ---- metrics ---------------------------------------------------------------------------------


def test_smape_known_values() -> None:
    assert smape([100.0], [50.0]) == pytest.approx(200 * 50 / 150)
    assert smape([0.2, 0.4], [0.2, 0.4]) == 0.0
    assert smape([0.0], [0.0]) == 0.0  # both zero is a perfect forecast, not a division error
    assert smape([0.0], [0.1]) == pytest.approx(200.0)  # the maximum
    assert smape([0.1, 0.3], [0.2, 0.3]) == pytest.approx((200 * 0.1 / 0.3) / 2)


def test_smape_is_symmetric() -> None:
    assert smape([0.1, 0.4], [0.3, 0.2]) == pytest.approx(smape([0.3, 0.2], [0.1, 0.4]))


def test_mae_known_value_and_input_checks() -> None:
    assert mae([0.1, 0.3], [0.2, 0.1]) == pytest.approx(0.15)
    for bad in (([], []), ([0.1], [0.1, 0.2])):
        with pytest.raises(ValueError):
            smape(*bad)
        with pytest.raises(ValueError):
            mae(*bad)


# ---- series preparation ----------------------------------------------------------------------


def month(offset: int) -> date:
    return add_months(date(2025, 1, 1), offset)


def test_low_sample_months_are_missing_not_zero() -> None:
    totals = {month(i): 50 for i in range(10)}
    totals[month(4)] = 5  # below the minimum: a gap, not a zero
    history = scope_history(totals, min_postings=30, today=date(2026, 12, 6))
    # The partial last month is dropped, then the run stops at the gap: months 5..8.
    assert history.months == tuple(month(i) for i in range(5, 9))
    assert history.valid_months == 4
    assert history.low_sample_months == 1
    assert history.excluded_partial_month == month(9)


def test_latest_data_month_is_partial_and_current_month_is_excluded() -> None:
    totals = {month(i): 40 for i in range(5)}
    history = scope_history(totals, min_postings=30, today=date(2025, 5, 20))
    assert month(4) not in history.months  # latest month with data
    assert history.last_complete_month == month(3)
    # Data from months that have not finished by `today` never counts either.
    future = {month(i): 40 for i in range(3)} | {date(2026, 12, 1): 99, date(2027, 1, 1): 99}
    h2 = scope_history(future, min_postings=30, today=date(2026, 12, 6))
    assert all(m < date(2026, 12, 1) for m in h2.months)


def test_no_data_or_only_a_partial_month_has_no_history() -> None:
    assert scope_history({}, min_postings=30, today=date(2026, 12, 6)).valid_months == 0
    only = scope_history({month(0): 500}, min_postings=30, today=date(2026, 12, 6))
    assert only.valid_months == 0 and only.excluded_partial_month == month(0)


def test_the_real_data_shape_is_insufficient() -> None:
    """The shape of the stored Adzuna data (one collection day): scattered old months and
    three recent ones. Nothing near 18 consecutive months."""
    totals = {month(-30): 1, month(-12): 9, month(-6): 4, month(-3): 76, month(-2): 303}
    totals |= {month(-1): 984, month(0): 746}
    history = scope_history(totals, min_postings=30, today=date(2026, 12, 6))
    assert history.valid_months < CFG.min_history_months


def test_share_series_uses_real_zeros_for_valid_months() -> None:
    months = (month(0), month(1), month(2))
    totals = {month(0): 40, month(1): 50, month(2): 100}
    assert share_series(months, totals, {month(0): 10, month(2): 25}) == [0.25, 0.0, 0.25]


# ---- models ----------------------------------------------------------------------------------


def test_seasonal_naive_repeats_last_year_or_last_value() -> None:
    year = [float(i) / 100 for i in range(12)]
    assert seasonal_naive([*year, 0.5], 3) == [year[1], year[2], year[3]]
    assert seasonal_naive([0.1, 0.2, 0.3], 2) == [0.3, 0.3]  # under a year: last value


@pytest.mark.parametrize("name", list(MODELS))
def test_models_are_deterministic_bounded_and_the_right_length(name: str) -> None:
    y = trending(18)
    first, second = MODELS[name](y, 3), MODELS[name](y, 3)
    assert first == second
    assert len(first) == 3 and all(0.0 <= v <= 1.0 for v in first)


def test_ets_and_boosting_follow_an_upward_trend() -> None:
    y = trending(18)
    assert ets(y, 3)[0] > y[-1] - 0.01
    assert gradient_boosting(y, 3)[0] > y[-4]


def test_models_clip_to_unit_interval() -> None:
    y = [0.9 + 0.005 * i for i in range(18)]
    assert max(ets(y, 12)) <= 1.0 and max(gradient_boosting(y, 12)) <= 1.0


def test_models_refuse_histories_that_are_too_short() -> None:
    with pytest.raises(ValueError):
        ets([0.1, 0.2, 0.3, 0.2, 0.1, 0.2, 0.3, 0.2, 0.1], 1)  # 9 points: below the minimum
    with pytest.raises(ValueError):
        gradient_boosting([0.1] * 6, 1)


# ---- backtest leakage ------------------------------------------------------------------------


def test_each_origin_trains_only_on_earlier_months() -> None:
    y = [float(i) for i in range(20)]
    seen: list[list[float]] = []

    def spy(train: list[float] | tuple[float, ...], horizon: int) -> list[float]:
        seen.append(list(train))
        return [train[-1]] * horizon

    points = rolling_origin(y, spy, start=9, end=15, horizon=3)
    assert points is not None
    for origin, train in zip(range(9, 13), seen, strict=True):
        assert train == y[:origin]  # exactly the past, never the test window
    # Nothing at or beyond `end` is ever predicted or shown.
    assert max(p.origin + p.step - 1 for p in points) == 14
    assert all(max(t) < 15 for t in seen)


def test_changing_the_holdout_cannot_change_model_selection() -> None:
    y = trending(24)
    altered = [*y[:-3], 0.9, 0.0, 0.9]  # destroy the holdout months
    a, b = evaluate_series(y, CFG), evaluate_series(altered, CFG)
    assert a.model_name == b.model_name
    assert a.selection_smape == b.selection_smape
    assert a.baseline_selection_smape == b.baseline_selection_smape
    assert a.holdout_smape != b.holdout_smape


def test_a_future_value_cannot_change_an_earlier_forecast() -> None:
    y = trending(20)
    base = rolling_origin(y, MODELS["ets"], start=10, end=17, horizon=3)
    other = rolling_origin([*y[:17], 0.99, 0.99, 0.99], MODELS["ets"], start=10, end=17, horizon=3)
    assert base is not None and other is not None
    assert [p.forecast for p in base] == [p.forecast for p in other]


# ---- publishability --------------------------------------------------------------------------


def test_short_history_is_insufficient_data_with_no_forecast() -> None:
    result = evaluate_series(trending(17), CFG)
    assert result.status == "insufficient_data" and result.reason == "history_too_short"
    assert result.forecast == [] and result.model_name is None and not result.publishable


def test_clean_trend_is_published_with_ordered_intervals() -> None:
    result = evaluate_series(trending(24), CFG)
    assert result.publishable and result.model_name != "seasonal_naive"
    assert result.holdout_smape is not None and result.holdout_smape <= CFG.max_smape
    assert result.baseline_selection_smape is not None
    assert result.selection_smape is not None
    assert result.selection_smape < result.baseline_selection_smape
    assert len(result.forecast) == CFG.output_months
    for point, low, high in result.forecast:
        assert 0.0 <= low <= point <= high <= 1.0
    assert result.growth is not None and result.growth > 0
    assert result.backtest_errors >= CFG.min_errors_per_step


def test_noise_is_never_published() -> None:
    rng = random.Random(3)
    for _ in range(10):
        result = evaluate_series([rng.uniform(0, 0.3) for _ in range(24)], CFG)
        assert not result.publishable and result.forecast == []


def test_a_series_the_baseline_wins_is_not_published() -> None:
    result = evaluate_series([0.12] * 24, CFG)  # flat: nothing beats seasonal naive
    assert result.status == "not_publishable" and result.reason == "baseline_not_beaten"


def test_error_threshold_blocks_publication() -> None:
    strict = ForecastConfig(max_smape=0.5)
    result = evaluate_series(trending(24, seed=5), strict)
    assert result.status == "not_publishable" and result.reason == "smape_above_threshold"
    assert result.forecast == []


def test_publication_requires_beating_baseline_on_the_holdout() -> None:
    # Smooth trend that bends in the holdout: the baseline's last-value guess wins there.
    y = [0.05 + 0.01 * i for i in range(21)] + [0.26, 0.26, 0.26]
    result = evaluate_series(y, CFG)
    if result.status == "not_publishable":
        assert result.reason in {
            "baseline_not_beaten",
            "baseline_not_beaten_on_holdout",
            "smape_above_threshold",
        }
    else:
        assert result.holdout_smape is not None and result.baseline_holdout_smape is not None
        assert result.holdout_smape < result.baseline_holdout_smape


def test_results_are_reproducible() -> None:
    y = trending(24)
    assert evaluate_series(y, CFG) == evaluate_series(list(y), CFG)


def test_config_rejects_an_unusable_protocol() -> None:
    with pytest.raises(ValueError):
        ForecastConfig(min_history_months=10)  # no room for train + holdout + horizon
    with pytest.raises(ValueError):
        ForecastConfig(output_months=5, horizon=3)


def test_all_three_models_are_evaluated_at_the_minimum_history() -> None:
    """A model that cannot be fitted must not drop out of the comparison unnoticed: at the
    18-month minimum every candidate runs on every origin."""
    result = evaluate_series(trending(18), CFG)
    assert result.models_evaluated == ("seasonal_naive", "ets", "gradient_boosting")
    assert result.status in {"published", "not_publishable"}
