# Phase 6: Demand forecasting

Forecasts the share of job postings that will mention a skill over the next three months, for
all roles together and for each role. Everything is deterministic and computed from the stored
demand series. No AI model and no external service is involved, and **a forecast is shown only
when it has earned it**.

Code: `apps/api/app/services/forecasting/`. API: `app/api/v1/forecasts.py`. Page: `/forecasts`.
Tests: `tests/unit/test_forecasting.py`, `tests/integration/test_forecasting.py`.

## What counts as usable history

The series for a skill is the share of a scope's postings that mention it, month by month. A
scope is "all roles" or one role. Owner-approved rules (2026-12-06):

| Rule | Why |
|---|---|
| A month with fewer than **30 postings** is *missing*, never zero | 2 mentions of 3 postings is 67 % of nothing. Treating a thin month as zero would invent a collapse. |
| The **latest month with data** is excluded, as is any month not yet over | We cannot tell how much of it was collected. |
| History is the longest run of **consecutive** valid months ending at the last complete month | A gap breaks the series; older runs are not stitched on. |
| At least **18** such months are needed | Below that there is no honest way to backtest and hold out. |
| Synthetic sources never count | Same rule as all analytics. |

If the history is shorter than 18 months the result is `insufficient_data` and **no model is
run and no number is predicted**.

## Models, backtest and selection

Three candidates, all deterministic, all clipped to 0–1:

- **Seasonal naive** (the baseline): repeat the value from a year ago; with under a year of
  history, repeat the last value.
- **ETS** (statsmodels Holt–Winters): additive damped trend, plus a yearly additive season only
  with two full years. It needs 10 observations (statsmodels' heuristic start), so the
  smallest training window is 10 months.
- **Gradient boosting** (scikit-learn) on lag features (last three values, last two changes,
  their mean), predicting next month's *change* and rolling forward.

Protocol, for `n` valid months (`backtest.py` documents it in code):

```
selection region = first n-3 months     final holdout = last 3 months
```

1. **Rolling origin.** For each origin from month 10 to `n-3-3`, every model is fitted on the
   months before the origin only (expanding window) and predicts 3 steps. The training slice
   never contains a month it is asked to predict. Tests prove this by spying on the training
   data and by showing that changing the holdout cannot change which model is selected.
2. **Selection.** Models are ranked by pooled sMAPE over all (origin, step) pairs. Ties go to
   the simpler model. A model that cannot be fitted on a window is dropped, and the run records
   which models were actually evaluated (`models_evaluated`), so a skipped model cannot go
   unnoticed. This caught a real bug: ETS was silently skipped at 9 months.
3. **Final holdout.** The chosen model is refitted on the selection region only and scored once
   on the last 3 months. That score, not the selection score, decides publication.
4. **Prediction intervals.** The 80 % interval at each step ahead is the empirical 80th
   percentile of the chosen model's absolute backtest errors at that step (selection backtest
   plus holdout), applied to the final forecast and clipped to 0–1. At least 4 errors per step
   are needed.

sMAPE is `mean(200·|a−f| / (|a|+|f|))` in percent (0–200). A point where both are zero counts as
0. MAE is also stored, because sMAPE is unstable for shares near zero.

## When a forecast is published

All of these must hold, otherwise the status is `not_publishable` with a reason:

1. at least 18 consecutive usable months (else `insufficient_data`);
2. the selected model is not seasonal naive (`baseline_not_beaten`);
3. holdout sMAPE ≤ **30 %** (`smape_above_threshold`);
4. holdout sMAPE is strictly below the baseline's (`baseline_not_beaten_on_holdout`);
5. enough backtest errors to build intervals (`insufficient_backtest_errors`).

A skill never mentioned in any usable month is `not_publishable` / `no_mentions`. Only
`published` rows have points; for every other status the API returns the reason and no values.

## Runs, reproducibility and scheduling

- A run stores its configuration, library versions, the data-through month, per-series results
  and a summary. `input_hash` covers the thresholds, the model version and every number the
  models see: running again over unchanged data is a **no-op** (`unchanged`).
- One run at a time (a partial unique index), so concurrent triggers cannot produce conflicting
  results; a run stuck for 2 hours is marked failed. A failed run is recorded and does not
  block the next.
- `forecast.run` (Celery) first refreshes the demand series from stored postings, then runs.
  A `scheduler` service (Celery beat) runs it **weekly (Monday 03:00 UTC)**. It reads the
  database only. **Recurring Adzuna ingestion is not scheduled**; a test fails if an
  ingestion task is ever added to the schedule. `FORECAST_SCHEDULE_ENABLED=false` turns the
  weekly run off.
- Manual: `python -m app.cli run-forecast` or `POST /api/v1/admin/forecasts/runs` (admin).

## API

| Route | Access | Returns |
|---|---|---|
| `GET /forecasts?role=&status=&limit=&offset=` | public | latest run, per-scope history status, published forecasts (default) |
| `GET /forecasts/{skill_slug}?role=` | public | status, reason, metrics, points (published only) and recent monthly history with unusable and partial months flagged |
| `GET /admin/forecasts/runs` | admin | run history |
| `POST /admin/forecasts/runs` | admin | queues a run (202) |

## Roadmap priorities

For **role** targets only: `gap × (role weight + demand share + 0.5 × clamp(growth, 0, 0.25))`,
where growth is the published forecast's mean prediction minus the mean of the last three actual
months, in share points. Without a published forecast the term is absent and **the priority is
exactly the Phase 5 value** (a test compares them over a grid). Job targets are unchanged.
Active role roadmaps are flagged stale when a run changes the published growth of their role.
Weight: `FORECAST_GROWTH_WEIGHT` (default 0.5).

## Data limitations (measured on the real database, 2026-12-06)

The stored Adzuna data cannot support any forecast yet. Evaluated read-only on the development
database: every one of the 1,888 (skill, role) series is `insufficient_data`. For all roles
there are **3 usable months** (August to October 2026) against 18 required; 27 other months
have fewer than 30 postings and are treated as missing; November 2026 is excluded as partial.
All 11 ingestion runs happened on one day (2026-11-18), so the monthly curve mostly reflects
the age of ads that were still live that day, not how demand changed.

To get real forecasts you need history, from one of:

- monthly ingestion over the next 18 or more months (needs your approval; not enabled), or
- a licensed historical dataset (licence, date range and India coverage must be checked; none
  has been chosen).

The forecasting code is tested on synthetic series and on synthetic postings in the test
database. Those tests prove the logic, not forecast accuracy on real demand, and no real
forecast error has been recorded.
