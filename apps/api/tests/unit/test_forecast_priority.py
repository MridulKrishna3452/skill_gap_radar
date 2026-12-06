"""Forecast growth in the role priority: unchanged without a forecast, bounded with one."""

import itertools

import pytest

from app.services.learning.algorithms import (
    GROWTH_CAP,
    IMPORTANCE_WEIGHT,
    growth_term,
    priority_weight,
)


def phase5_value(importance: str, gap: float, demand: float | None) -> float:
    """The Phase 5 role formula, written out independently of the implementation."""
    return round(gap * (IMPORTANCE_WEIGHT[importance] + (demand or 0.0)), 8)


def test_without_a_forecast_every_priority_is_exactly_the_phase_5_value() -> None:
    gaps = [0.0, 0.2, 0.5, 0.6, 0.75, 1.0]
    demands = [None, 0.0, 0.03, 0.2, 0.61, 1.0]
    for importance, gap, demand in itertools.product(IMPORTANCE_WEIGHT, gaps, demands):
        got = priority_weight(
            target_type="role", importance=importance, gap=gap, demand_share=demand
        )
        explicit_none = priority_weight(
            target_type="role",
            importance=importance,
            gap=gap,
            demand_share=demand,
            forecast_growth=None,
        )
        assert got == explicit_none == phase5_value(importance, gap, demand)


def test_growth_adds_half_its_size_before_the_gap_is_applied() -> None:
    # gap 1, required (1.0), demand 0.2, growth +0.10 -> 1 * (1 + 0.2 + 0.5 * 0.10)
    value = priority_weight(
        target_type="role", importance="required", gap=1.0, demand_share=0.2, forecast_growth=0.10
    )
    assert value == pytest.approx(1.25)
    half = priority_weight(
        target_type="role", importance="required", gap=0.5, demand_share=0.2, forecast_growth=0.10
    )
    assert half == pytest.approx(0.625)


def test_only_rising_demand_counts_and_it_is_capped() -> None:
    base = priority_weight(target_type="role", importance="required", gap=1, demand_share=0.2)
    falling = priority_weight(
        target_type="role", importance="required", gap=1, demand_share=0.2, forecast_growth=-0.2
    )
    assert falling == base
    huge = priority_weight(
        target_type="role", importance="required", gap=1, demand_share=0.2, forecast_growth=5.0
    )
    assert huge == pytest.approx(base + 0.5 * GROWTH_CAP)
    assert growth_term(None) == 0.0 and growth_term(0.0) == 0.0


def test_the_weight_is_configurable_and_job_targets_ignore_growth() -> None:
    low = priority_weight(
        target_type="role",
        importance="required",
        gap=1,
        demand_share=0.2,
        forecast_growth=0.1,
        growth_weight=0.0,
    )
    assert low == priority_weight(
        target_type="role", importance="required", gap=1, demand_share=0.2
    )
    job = priority_weight(
        target_type="job", importance="required", gap=1, demand_share=0.9, forecast_growth=0.2
    )
    assert job == 1.0
