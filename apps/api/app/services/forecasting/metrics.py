"""Forecast error metrics. Shares are fractions in [0, 1]; sMAPE is reported in percent."""

from collections.abc import Sequence


def smape(actual: Sequence[float], forecast: Sequence[float]) -> float:
    """Symmetric MAPE in percent, range 0-200: mean of 200 * |a - f| / (|a| + |f|).

    A point where both values are zero is a perfect forecast and counts as 0. Raises on empty
    or mismatched input rather than returning a number that means nothing.
    """
    if len(actual) != len(forecast) or not actual:
        raise ValueError("smape needs two non-empty sequences of equal length")
    total = 0.0
    for a, f in zip(actual, forecast, strict=True):
        denominator = abs(a) + abs(f)
        total += 0.0 if denominator == 0 else 200.0 * abs(a - f) / denominator
    return total / len(actual)


def mae(actual: Sequence[float], forecast: Sequence[float]) -> float:
    """Mean absolute error, in share units (0.01 = one percentage point)."""
    if len(actual) != len(forecast) or not actual:
        raise ValueError("mae needs two non-empty sequences of equal length")
    return sum(abs(a - f) for a, f in zip(actual, forecast, strict=True)) / len(actual)
