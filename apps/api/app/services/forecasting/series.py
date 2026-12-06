"""Turn monthly posting counts into the series a forecast may use.

Rules (owner-approved 2026-12-06):
- A month counts only if it has at least `min_postings` postings. A smaller month is
  *missing*, never zero: a skill's share of 30 postings means something, its share of 3 does not.
- The latest month with any data is treated as partial and excluded, because we cannot tell
  how much of it was collected. So is any month at or after `today`'s month.
- A forecastable history is the longest run of *consecutive* valid months that ends at the
  last complete month. Older runs separated by a gap are not joined to it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


@dataclass(frozen=True)
class ScopeHistory:
    """What can be said about one scope (all roles, or one role) before any model runs."""

    months: tuple[date, ...]  # the consecutive valid months, oldest first
    last_complete_month: date | None
    valid_months: int
    excluded_partial_month: date | None
    low_sample_months: int  # complete months inside the data range below the minimum

    @property
    def first_month(self) -> date | None:
        return self.months[0] if self.months else None


def scope_history(totals: Mapping[date, int], *, min_postings: int, today: date) -> ScopeHistory:
    """`totals` maps first-of-month -> postings counted in that month for the scope."""
    if not totals:
        return ScopeHistory((), None, 0, None, 0)
    current = date(today.year, today.month, 1)
    partial = max(totals)
    candidates = {m: n for m, n in totals.items() if m < current and m != partial}
    if not candidates:
        return ScopeHistory((), None, 0, partial, 0)
    last = max(candidates)
    low = sum(1 for n in candidates.values() if n < min_postings)
    run: list[date] = []
    month = last
    while candidates.get(month, 0) >= min_postings:
        run.append(month)
        month = add_months(month, -1)
    run.reverse()
    return ScopeHistory(tuple(run), last, len(run), partial, low)


def share_series(
    months: tuple[date, ...], totals: Mapping[date, int], counts: Mapping[date, int]
) -> list[float]:
    """Share of the scope's postings that mention the skill in each valid month. A month in
    which the skill was never mentioned is a real zero (the month itself is valid)."""
    return [counts.get(m, 0) / totals[m] for m in months]
