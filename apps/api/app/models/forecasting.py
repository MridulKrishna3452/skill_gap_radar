"""Stored demand forecasts. A run is one reproducible computation over the demand series;
each (skill, role) in it is either published with intervals, or explains why it is not."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status"),
        CheckConstraint("trigger IN ('manual', 'scheduled')", name="trigger"),
        # One run at a time, and one succeeded run per distinct input (idempotent re-runs).
        Index(
            "uq_forecast_runs_one_running",
            "status",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "uq_forecast_runs_input",
            "input_hash",
            unique=True,
            postgresql_where=text("status = 'succeeded'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    trigger: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_through: Mapped[date | None] = mapped_column(Date)  # last complete month used
    input_hash: Mapped[str | None] = mapped_column(String(64))
    model_version: Mapped[str] = mapped_column(String(40))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB)  # python and library versions
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    error_code: Mapped[str | None] = mapped_column(String(60))


class SkillForecast(Base):
    __tablename__ = "skill_forecasts"
    __table_args__ = (
        UniqueConstraint("run_id", "skill_id", "role_id", postgresql_nulls_not_distinct=True),
        CheckConstraint(
            "status IN ('published', 'not_publishable', 'insufficient_data')", name="status"
        ),
        CheckConstraint("history_months >= 0", name="history"),
        Index("ix_skill_forecasts_lookup", "skill_id", "role_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("forecast_runs.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(60))
    history_months: Mapped[int] = mapped_column(Integer)
    first_month: Mapped[date | None] = mapped_column(Date)
    last_month: Mapped[date | None] = mapped_column(Date)
    last_actual_share: Mapped[float | None] = mapped_column(Float)
    model_name: Mapped[str | None] = mapped_column(String(40))
    selection_smape: Mapped[float | None] = mapped_column(Float)
    selection_mae: Mapped[float | None] = mapped_column(Float)
    baseline_selection_smape: Mapped[float | None] = mapped_column(Float)
    holdout_smape: Mapped[float | None] = mapped_column(Float)
    holdout_mae: Mapped[float | None] = mapped_column(Float)
    baseline_holdout_smape: Mapped[float | None] = mapped_column(Float)
    backtest_errors: Mapped[int] = mapped_column(Integer, server_default="0")
    growth: Mapped[float | None] = mapped_column(Float)  # mean forecast minus mean of last 3 months


class ForecastPoint(Base):
    __tablename__ = "forecast_points"
    __table_args__ = (
        CheckConstraint(
            "lower >= 0 AND lower <= predicted AND predicted <= upper AND upper <= 1",
            name="ordered",
        ),
    )

    forecast_id: Mapped[int] = mapped_column(
        ForeignKey("skill_forecasts.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    predicted: Mapped[float] = mapped_column(Float)
    lower: Mapped[float] = mapped_column(Float)
    upper: Mapped[float] = mapped_column(Float)
