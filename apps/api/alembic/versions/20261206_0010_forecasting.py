"""Demand forecast runs, per-skill forecasts and forecast points.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("data_through", sa.Date()),
        sa.Column("input_hash", sa.String(64)),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("config", postgresql.JSONB(), nullable=False),
        sa.Column("versions", postgresql.JSONB(), nullable=False),
        sa.Column("summary", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("error_code", sa.String(60)),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="ck_forecast_runs_status"),
        sa.CheckConstraint("trigger IN ('manual', 'scheduled')", name="ck_forecast_runs_trigger"),
    )
    op.create_index(
        "uq_forecast_runs_one_running", "forecast_runs", ["status"], unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "uq_forecast_runs_input", "forecast_runs", ["input_hash"], unique=True,
        postgresql_where=sa.text("status = 'succeeded'"),
    )

    op.create_table(
        "skill_forecasts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("role_id", sa.Integer()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(60)),
        sa.Column("history_months", sa.Integer(), nullable=False),
        sa.Column("first_month", sa.Date()),
        sa.Column("last_month", sa.Date()),
        sa.Column("last_actual_share", sa.Float()),
        sa.Column("model_name", sa.String(40)),
        sa.Column("selection_smape", sa.Float()),
        sa.Column("selection_mae", sa.Float()),
        sa.Column("baseline_selection_smape", sa.Float()),
        sa.Column("holdout_smape", sa.Float()),
        sa.Column("holdout_mae", sa.Float()),
        sa.Column("baseline_holdout_smape", sa.Float()),
        sa.Column("backtest_errors", sa.Integer(), server_default="0", nullable=False),
        sa.Column("growth", sa.Float()),
        sa.ForeignKeyConstraint(["run_id"], ["forecast_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("run_id", "skill_id", "role_id", postgresql_nulls_not_distinct=True),
        sa.CheckConstraint(
            "status IN ('published', 'not_publishable', 'insufficient_data')",
            name="ck_skill_forecasts_status",
        ),
        sa.CheckConstraint("history_months >= 0", name="ck_skill_forecasts_history"),
    )
    op.create_index("ix_skill_forecasts_run_id", "skill_forecasts", ["run_id"])
    op.create_index("ix_skill_forecasts_lookup", "skill_forecasts", ["skill_id", "role_id", "run_id"])

    op.create_table(
        "forecast_points",
        sa.Column("forecast_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("predicted", sa.Float(), nullable=False),
        sa.Column("lower", sa.Float(), nullable=False),
        sa.Column("upper", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("forecast_id", "month", name="pk_forecast_points"),
        sa.ForeignKeyConstraint(["forecast_id"], ["skill_forecasts.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "lower >= 0 AND lower <= predicted AND predicted <= upper AND upper <= 1",
            name="ck_forecast_points_ordered",
        ),
    )


def downgrade() -> None:
    op.drop_table("forecast_points")
    op.drop_table("skill_forecasts")
    op.drop_index("uq_forecast_runs_input", table_name="forecast_runs")
    op.drop_index("uq_forecast_runs_one_running", table_name="forecast_runs")
    op.drop_table("forecast_runs")
