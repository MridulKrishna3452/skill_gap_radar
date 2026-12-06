"""Response models for demand forecasts."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ForecastStatus = Literal["published", "not_publishable", "insufficient_data", "not_run"]

REASON_TEXT = {
    "history_too_short": "Not enough consecutive months with enough postings to forecast.",
    "no_mentions": "The skill was not mentioned in any usable month.",
    "baseline_not_beaten": "No model was more accurate than the seasonal-naive baseline.",
    "baseline_not_beaten_on_holdout": (
        "The best model did not beat the baseline on the final holdout months."
    ),
    "smape_above_threshold": "The forecast error on the final holdout months is too high.",
    "insufficient_backtest_errors": "Too few backtest errors to compute prediction intervals.",
    "model_failed_on_holdout": "The selected model could not be fitted on the holdout window.",
    "model_failed_on_full_history": "The selected model could not be fitted on the full history.",
    "no_forecast_run": "No forecast run has been made yet.",
}


class SkillRef(BaseModel):
    id: int
    slug: str
    name: str


class RoleRef(BaseModel):
    id: int
    slug: str
    name: str


class ForecastPointOut(BaseModel):
    month: date
    predicted: float = Field(description="Predicted share of postings mentioning the skill")
    lower: float
    upper: float


class ForecastMetrics(BaseModel):
    selection_smape: float | None = Field(
        None,
        description="Pooled sMAPE (percent) of the chosen model over the rolling-origin backtest",
    )
    selection_mae: float | None = None
    baseline_selection_smape: float | None = Field(None, description="Same, for seasonal naive")
    holdout_smape: float | None = Field(
        None, description="sMAPE (percent) on the final holdout months, unseen by model selection"
    )
    holdout_mae: float | None = None
    baseline_holdout_smape: float | None = None
    backtest_errors: int = 0


class ForecastOut(BaseModel):
    skill: SkillRef
    role: RoleRef | None = Field(None, description="Null = all roles")
    status: ForecastStatus
    reason: str | None = None
    reason_text: str | None = None
    history_months: int = Field(description="Consecutive usable months available")
    required_months: int
    first_month: date | None = None
    last_month: date | None = Field(None, description="Last complete month used")
    last_actual_share: float | None = None
    model_name: str | None = None
    model_version: str | None = None
    interval_level: float | None = Field(None, description="Coverage the interval aims for")
    metrics: ForecastMetrics | None = None
    growth: float | None = Field(
        None, description="Mean forecast minus mean of the last 3 actual months (share points)"
    )
    points: list[ForecastPointOut] = Field(
        default_factory=list, description="Empty unless status is 'published'"
    )


class HistoryPoint(BaseModel):
    month: date
    postings: int
    postings_with_skill: int
    share: float
    usable: bool = Field(description="Has enough postings to count")
    partial: bool = Field(description="Latest month with data; completeness is unknown")


class ForecastDetail(ForecastOut):
    history: list[HistoryPoint] = Field(default_factory=list)


class ScopeStatus(BaseModel):
    role_slug: str | None
    valid_months: int
    required_months: int
    first_month: date | None
    last_complete_month: date | None
    low_sample_months: int


class ForecastRunOut(BaseModel):
    id: int
    trigger: str
    finished_at: datetime | None
    data_through: date | None
    model_version: str
    config: dict[str, Any]
    counts: dict[str, int]
    scopes: list[ScopeStatus] = Field(default_factory=list)


class ForecastList(BaseModel):
    run: ForecastRunOut | None
    items: list[ForecastOut]
    total: int
    limit: int
    offset: int
    message: str | None = None


class ForecastRunAdminOut(BaseModel):
    id: int
    status: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    data_through: date | None
    model_version: str
    error_code: str | None
    summary: dict[str, Any]
    versions: dict[str, Any]


class ForecastRunAccepted(BaseModel):
    queued: bool = True
    detail: str = "Queued. Re-running over unchanged data is a no-op."
