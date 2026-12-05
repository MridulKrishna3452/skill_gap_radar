"""Personalised learning resources, prerequisites and student roadmaps.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid() -> sa.types.TypeEngine[object]:
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "skill_prerequisites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("prerequisite_skill_id", sa.Integer(), nullable=False),
        sa.Column("target_skill_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("evidence_count", sa.Integer()),
        sa.Column("evidence_window_start", sa.Date()),
        sa.Column("evidence_window_end", sa.Date()),
        sa.Column("review_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("rationale", sa.Text()),
        sa.Column("created_by", _uuid()),
        sa.Column("reviewed_by", _uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["prerequisite_skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("prerequisite_skill_id", "target_skill_id"),
        sa.CheckConstraint("prerequisite_skill_id <> target_skill_id", name="ck_skill_prerequisites_not_self"),
        sa.CheckConstraint("source IN ('curated', 'cooccurrence')", name="ck_skill_prerequisites_source"),
        sa.CheckConstraint("review_status IN ('pending', 'approved', 'rejected')", name="ck_skill_prerequisites_review"),
        sa.CheckConstraint("evidence_count IS NULL OR evidence_count >= 0", name="ck_skill_prerequisites_evidence_count"),
        sa.CheckConstraint(
            "evidence_window_start IS NULL OR evidence_window_end IS NULL OR evidence_window_start <= evidence_window_end",
            name="ck_skill_prerequisites_evidence_window",
        ),
    )
    op.create_index("ix_skill_prerequisites_prerequisite_skill_id", "skill_prerequisites", ["prerequisite_skill_id"])
    op.create_index("ix_skill_prerequisites_target_skill_id", "skill_prerequisites", ["target_skill_id"])
    op.create_index("ix_skill_prerequisites_review", "skill_prerequisites", ["review_status", "source"])

    op.create_table(
        "learning_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("provider", sa.String(160), nullable=False),
        sa.Column("canonical_url", sa.String(2000), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("difficulty", sa.String(20)),
        sa.Column("estimated_hours", sa.Numeric(7, 2)),
        sa.Column("pricing_status", sa.String(20), server_default="unknown", nullable=False),
        sa.Column("cost_amount", sa.Numeric(10, 2)),
        sa.Column("currency", sa.String(3)),
        sa.Column("description", sa.Text()),
        sa.Column("provenance", sa.String(300), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("review_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", _uuid()),
        sa.Column("reviewed_by", _uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("canonical_url"),
        sa.CheckConstraint(
            "resource_type IN ('course', 'documentation', 'tutorial', 'certification', 'book', 'exercise', 'project', 'editorial')",
            name="ck_learning_resources_resource_type",
        ),
        sa.CheckConstraint("difficulty IS NULL OR difficulty IN ('beginner', 'intermediate', 'advanced')", name="ck_learning_resources_difficulty"),
        sa.CheckConstraint("estimated_hours IS NULL OR estimated_hours > 0", name="ck_learning_resources_estimated_hours"),
        sa.CheckConstraint("pricing_status IN ('free', 'paid', 'unknown')", name="ck_learning_resources_pricing_status"),
        sa.CheckConstraint("cost_amount IS NULL OR cost_amount >= 0", name="ck_learning_resources_cost_amount"),
        sa.CheckConstraint(
            "(pricing_status <> 'paid' OR (cost_amount IS NOT NULL AND currency IS NOT NULL)) AND "
            "(pricing_status <> 'free' OR cost_amount IS NULL OR cost_amount = 0)",
            name="ck_learning_resources_pricing_consistency",
        ),
        sa.CheckConstraint("review_status IN ('pending', 'approved', 'rejected', 'disabled')", name="ck_learning_resources_review"),
    )
    op.create_index("ix_learning_resources_review", "learning_resources", ["review_status", "resource_type"])

    op.create_table(
        "skill_learning_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=False),
        sa.Column("relevance", sa.Numeric(4, 3), server_default="1", nullable=False),
        sa.Column("rationale", sa.Text()),
        sa.Column("created_by", _uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["learning_resources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("skill_id", "resource_id"),
        sa.CheckConstraint("relevance >= 0 AND relevance <= 1", name="ck_skill_learning_resources_relevance"),
    )
    op.create_index("ix_skill_learning_resources_skill", "skill_learning_resources", ["skill_id", "relevance"])

    op.create_table(
        "learning_roadmaps",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("target_type", sa.String(12), nullable=False),
        sa.Column("target_role_id", sa.Integer()),
        sa.Column("target_job_id", sa.Integer()),
        sa.Column("target_key", sa.String(120), nullable=False),
        sa.Column("resume_id", _uuid()),
        sa.Column("cowork_session_id", _uuid()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("parent_roadmap_id", _uuid()),
        sa.Column("request_key", _uuid()),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("is_stale", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("input_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("gap_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("demand_window", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_role_id"], ["roles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_job_id"], ["job_postings.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["cowork_session_id"], ["cowork_sessions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_roadmap_id"], ["learning_roadmaps.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "user_id", "target_key", "revision", name="uq_learning_roadmap_target_revision"
        ),
        sa.UniqueConstraint("user_id", "request_key", name="uq_learning_roadmap_request_key"),
        sa.CheckConstraint("target_type IN ('role', 'job')", name="ck_learning_roadmaps_target_type"),
        sa.CheckConstraint(
            "(target_type = 'role' AND target_role_id IS NOT NULL AND target_job_id IS NULL) OR "
            "(target_type = 'job' AND target_job_id IS NOT NULL AND target_role_id IS NULL)",
            name="ck_learning_roadmaps_one_target",
        ),
        sa.CheckConstraint("status IN ('active', 'superseded', 'archived')", name="ck_learning_roadmaps_status"),
        sa.CheckConstraint("revision >= 1", name="ck_learning_roadmaps_revision"),
    )
    op.create_index("ix_learning_roadmaps_user_status", "learning_roadmaps", ["user_id", "status", "created_at"])

    op.create_table(
        "roadmap_milestones",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("roadmap_id", _uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("estimated_hours", sa.Numeric(7, 2)),
        sa.Column("target_date", sa.Date()),
        sa.ForeignKeyConstraint(["roadmap_id"], ["learning_roadmaps.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("roadmap_id", "position"),
    )
    op.create_index("ix_roadmap_milestones_roadmap_id", "roadmap_milestones", ["roadmap_id"])

    op.create_table(
        "roadmap_items",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("roadmap_id", _uuid(), nullable=False),
        sa.Column("milestone_id", _uuid(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("importance", sa.String(20), nullable=False),
        sa.Column("evidence_state", sa.String(24), nullable=False),
        sa.Column("gap_fraction", sa.Numeric(4, 3), nullable=False),
        sa.Column("priority_weight", sa.Numeric(12, 8), nullable=False),
        sa.Column("priority_explanation", sa.Text(), nullable=False),
        sa.Column("learning_objective", sa.Text(), nullable=False),
        sa.Column("prerequisites", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("estimated_hours", sa.Numeric(7, 2)),
        sa.Column("status", sa.String(20), server_default="not_started", nullable=False),
        sa.Column("is_required", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("start_date", sa.Date()),
        sa.Column("target_date", sa.Date()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["roadmap_id"], ["learning_roadmaps.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["milestone_id"], ["roadmap_milestones.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("roadmap_id", "skill_id"),
        sa.CheckConstraint("status IN ('not_started', 'in_progress', 'completed', 'skipped')", name="ck_roadmap_items_status"),
        sa.CheckConstraint("importance IN ('required', 'nice_to_have', 'unspecified', 'role_core')", name="ck_roadmap_items_importance"),
        sa.CheckConstraint("gap_fraction >= 0 AND gap_fraction <= 1", name="ck_roadmap_items_gap_fraction"),
        sa.CheckConstraint("priority_weight >= 0", name="ck_roadmap_items_priority_weight"),
        sa.CheckConstraint("start_date IS NULL OR target_date IS NULL OR start_date <= target_date", name="ck_roadmap_items_date_order"),
    )
    op.create_index("ix_roadmap_items_roadmap_id", "roadmap_items", ["roadmap_id"])
    op.create_index("ix_roadmap_items_milestone_id", "roadmap_items", ["milestone_id"])
    op.create_index("ix_roadmap_items_roadmap_status", "roadmap_items", ["roadmap_id", "status", "position"])

    op.create_table(
        "roadmap_item_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("roadmap_item_id", _uuid(), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("recommendation_reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["roadmap_item_id"], ["roadmap_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["learning_resources.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("roadmap_item_id", "resource_id"),
    )
    op.create_index("ix_roadmap_item_resources_roadmap_item_id", "roadmap_item_resources", ["roadmap_item_id"])

    op.create_table(
        "roadmap_progress_events",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("roadmap_item_id", _uuid(), nullable=False),
        sa.Column("actor_id", _uuid(), nullable=False),
        sa.Column("from_status", sa.String(20)),
        sa.Column("to_status", sa.String(20), nullable=False),
        sa.Column("start_date", sa.Date()),
        sa.Column("target_date", sa.Date()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("request_key", _uuid()),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["roadmap_item_id"], ["roadmap_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("roadmap_item_id", "request_key"),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN ('not_started', 'in_progress', 'completed', 'skipped')",
            name="ck_roadmap_progress_events_from_status",
        ),
        sa.CheckConstraint("to_status IN ('not_started', 'in_progress', 'completed', 'skipped')", name="ck_roadmap_progress_events_to_status"),
    )
    op.create_index("ix_roadmap_progress_events_item_time", "roadmap_progress_events", ["roadmap_item_id", "occurred_at"])

    op.create_table(
        "skill_development_evidence",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(20), nullable=False),
        sa.Column("source_key", sa.String(160), nullable=False),
        sa.Column("resume_id", _uuid()),
        sa.Column("cowork_session_id", _uuid()),
        sa.Column("evidence_state", sa.String(24), nullable=False),
        sa.Column("previous_state", sa.String(24)),
        sa.Column("proficiency_snapshot", sa.Integer()),
        sa.Column("previous_proficiency_snapshot", sa.Integer()),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["cowork_session_id"], ["cowork_sessions.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("user_id", "skill_id", "source_key"),
        sa.CheckConstraint("source_type IN ('resume', 'cowork', 'self_reported')", name="ck_skill_development_evidence_source_type"),
        sa.CheckConstraint(
            "evidence_state IN ('self_declared', 'resume_supported', 'supported', 'related', 'missing')",
            name="ck_skill_development_evidence_evidence_state",
        ),
    )
    op.create_index("ix_skill_development_evidence_user_time", "skill_development_evidence", ["user_id", "observed_at"])


def downgrade() -> None:
    op.drop_table("skill_development_evidence")
    op.drop_table("roadmap_progress_events")
    op.drop_table("roadmap_item_resources")
    op.drop_table("roadmap_items")
    op.drop_index(
        "ix_roadmap_milestones_roadmap_id",
        table_name="roadmap_milestones",
        if_exists=True,
    )
    op.drop_table("roadmap_milestones")
    op.drop_table("learning_roadmaps")
    op.drop_table("skill_learning_resources")
    op.drop_table("learning_resources")
    op.drop_table("skill_prerequisites")
