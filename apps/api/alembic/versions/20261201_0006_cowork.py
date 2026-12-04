"""Phase 4 Cowork sessions, evidence snapshots, versions and consent.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid() -> sa.types.TypeEngine[object]:
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "cowork_sessions",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("owner_id", _uuid(), nullable=False),
        sa.Column("resume_id", _uuid(), nullable=False),
        sa.Column("job_posting_id", sa.Integer(), nullable=True),
        sa.Column("source_content_hash", sa.String(64), nullable=False),
        sa.Column("source_text_hash", sa.String(64), nullable=False),
        sa.Column("analyzer_version", sa.String(20), nullable=True),
        sa.Column("job_description_hash", sa.String(64), nullable=False),
        sa.Column("job_extractor_version", sa.String(40), nullable=True),
        sa.Column("job_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        sa.Column("current_version_id", _uuid(), nullable=True),
        sa.Column("error_code", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('queued','processing','succeeded','failed')", name="status"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE", name="fk_cowork_sessions_owner_id_users"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="CASCADE", name="fk_cowork_sessions_resume_id_resumes"),
        sa.ForeignKeyConstraint(["job_posting_id"], ["job_postings.id"], ondelete="SET NULL", name="fk_cowork_sessions_job_posting_id_job_postings"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_sessions"),
    )
    op.create_index("ix_cowork_sessions_owner_id", "cowork_sessions", ["owner_id"])
    op.create_index("ix_cowork_sessions_resume_id", "cowork_sessions", ["resume_id"])
    op.create_index("ix_cowork_sessions_job_posting_id", "cowork_sessions", ["job_posting_id"])

    op.create_table(
        "cowork_consents",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("actor_id", _uuid(), nullable=False),
        sa.Column("scope", sa.String(80), nullable=False),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("scope = 'send_resume_excerpts_to_anthropic'", name="scope"),
        sa.CheckConstraint("action IN ('grant','revoke')", name="action"),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_consents_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE", name="fk_cowork_consents_actor_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_consents"),
    )
    op.create_index("ix_cowork_consents_session_id", "cowork_consents", ["session_id"])

    op.create_table(
        "cowork_versions",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", _uuid(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("actor_id", _uuid(), nullable=True),
        sa.Column("change_summary", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_versions_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["parent_version_id"], ["cowork_versions.id"], ondelete="SET NULL", name="fk_cowork_versions_parent_version_id_cowork_versions"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL", name="fk_cowork_versions_actor_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_versions"),
        sa.UniqueConstraint("session_id", "revision", name="uq_cowork_versions_session_id"),
    )
    op.create_index("ix_cowork_versions_session_id", "cowork_versions", ["session_id"])

    op.create_table(
        "cowork_requirements",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=True),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("importance", sa.String(20), nullable=False),
        sa.Column("fit", sa.String(20), nullable=False),
        sa.Column("source_field", sa.String(20), nullable=True),
        sa.Column("source_excerpt", sa.Text(), nullable=True),
        sa.Column("source_start", sa.Integer(), nullable=True),
        sa.Column("source_end", sa.Integer(), nullable=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("extractor_version", sa.String(40), nullable=True),
        sa.CheckConstraint("importance IN ('required','nice_to_have','unspecified')", name="importance"),
        sa.CheckConstraint("fit IN ('supported','related','missing')", name="fit"),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_requirements_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="SET NULL", name="fk_cowork_requirements_skill_id_skills"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_requirements"),
        sa.UniqueConstraint("session_id", "key", name="uq_cowork_requirements_session_id"),
    )
    op.create_index("ix_cowork_requirements_session_id", "cowork_requirements", ["session_id"])

    op.create_table(
        "cowork_annotations",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("version_id", _uuid(), nullable=False),
        sa.Column("requirement_id", _uuid(), nullable=False),
        sa.Column("color", sa.String(10), nullable=False),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("anchor_hash", sa.String(64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_strength", sa.String(10), nullable=False),
        sa.Column("page_refs", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("color IN ('green','yellow','red')", name="color"),
        sa.CheckConstraint("evidence_strength IN ('strong','partial','none')", name="evidence_strength"),
        sa.CheckConstraint("(color = 'red' AND start IS NULL AND \"end\" IS NULL AND quote IS NULL AND anchor_hash IS NULL) OR (color IN ('green','yellow') AND start IS NOT NULL AND \"end\" IS NOT NULL AND start >= 0 AND \"end\" > start AND quote IS NOT NULL AND anchor_hash IS NOT NULL)", name="range"),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_annotations_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["version_id"], ["cowork_versions.id"], ondelete="CASCADE", name="fk_cowork_annotations_version_id_cowork_versions"),
        sa.ForeignKeyConstraint(["requirement_id"], ["cowork_requirements.id"], ondelete="CASCADE", name="fk_cowork_annotations_requirement_id_cowork_requirements"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_annotations"),
    )
    op.create_index("ix_cowork_annotations_session_id", "cowork_annotations", ["session_id"])
    op.create_index("ix_cowork_annotations_version_id", "cowork_annotations", ["version_id"])
    op.create_index("ix_cowork_annotations_requirement_id", "cowork_annotations", ["requirement_id"])

    op.create_table(
        "cowork_user_facts",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("requirement_id", _uuid(), nullable=True),
        sa.Column("actor_id", _uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_user_facts_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["requirement_id"], ["cowork_requirements.id"], ondelete="SET NULL", name="fk_cowork_user_facts_requirement_id_cowork_requirements"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE", name="fk_cowork_user_facts_actor_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_user_facts"),
    )
    op.create_index("ix_cowork_user_facts_session_id", "cowork_user_facts", ["session_id"])

    op.create_table(
        "cowork_suggestions",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("base_version_id", _uuid(), nullable=False),
        sa.Column("requirement_id", _uuid(), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=True),
        sa.Column("anchor_hash", sa.String(64), nullable=True),
        sa.Column("suggested_replacement", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_strength", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), server_default="pending", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('rewrite','clarification','gap')", name="kind"),
        sa.CheckConstraint("status IN ('pending','accepted','rejected','edited','stale')", name="status"),
        sa.ForeignKeyConstraint(["session_id"], ["cowork_sessions.id"], ondelete="CASCADE", name="fk_cowork_suggestions_session_id_cowork_sessions"),
        sa.ForeignKeyConstraint(["base_version_id"], ["cowork_versions.id"], ondelete="CASCADE", name="fk_cowork_suggestions_base_version_id_cowork_versions"),
        sa.ForeignKeyConstraint(["requirement_id"], ["cowork_requirements.id"], ondelete="SET NULL", name="fk_cowork_suggestions_requirement_id_cowork_requirements"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_suggestions"),
    )
    op.create_index("ix_cowork_suggestions_session_id", "cowork_suggestions", ["session_id"])

    op.create_table(
        "cowork_suggestion_evidence",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("suggestion_id", _uuid(), nullable=False),
        sa.Column("version_id", _uuid(), nullable=True),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("anchor_hash", sa.String(64), nullable=True),
        sa.Column("user_fact_id", _uuid(), nullable=True),
        sa.CheckConstraint("(version_id IS NULL) <> (user_fact_id IS NULL)", name="one_source"),
        sa.CheckConstraint("(version_id IS NOT NULL AND start IS NOT NULL AND \"end\" IS NOT NULL AND start >= 0 AND \"end\" > start AND quote IS NOT NULL AND anchor_hash IS NOT NULL) OR (user_fact_id IS NOT NULL AND start IS NULL AND \"end\" IS NULL AND quote IS NULL AND anchor_hash IS NULL)", name="evidence_location"),
        sa.ForeignKeyConstraint(["suggestion_id"], ["cowork_suggestions.id"], ondelete="CASCADE", name="fk_cowork_suggestion_evidence_suggestion_id_cowork_suggestions"),
        sa.ForeignKeyConstraint(["version_id"], ["cowork_versions.id"], ondelete="CASCADE", name="fk_cowork_suggestion_evidence_version_id_cowork_versions"),
        sa.ForeignKeyConstraint(["user_fact_id"], ["cowork_user_facts.id"], ondelete="CASCADE", name="fk_cowork_suggestion_evidence_user_fact_id_cowork_user_facts"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_suggestion_evidence"),
    )
    op.create_index("ix_cowork_suggestion_evidence_suggestion_id", "cowork_suggestion_evidence", ["suggestion_id"])

    op.create_table(
        "cowork_suggestion_events",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("suggestion_id", _uuid(), nullable=False),
        sa.Column("actor_id", _uuid(), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("previous_status", sa.String(12), nullable=True),
        sa.Column("new_status", sa.String(12), nullable=False),
        sa.Column("resulting_version_id", _uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["suggestion_id"], ["cowork_suggestions.id"], ondelete="CASCADE", name="fk_cowork_suggestion_events_suggestion_id_cowork_suggestions"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL", name="fk_cowork_suggestion_events_actor_id_users"),
        sa.ForeignKeyConstraint(["resulting_version_id"], ["cowork_versions.id"], ondelete="SET NULL", name="fk_cowork_sug_events_resulting_version_id_cowork_versions"),
        sa.PrimaryKeyConstraint("id", name="pk_cowork_suggestion_events"),
    )
    op.create_index("ix_cowork_suggestion_events_suggestion_id", "cowork_suggestion_events", ["suggestion_id"])

    op.create_foreign_key(
        "fk_cowork_sessions_current_version_id_cowork_versions",
        "cowork_sessions",
        "cowork_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        "CREATE FUNCTION cowork_version_immutable() RETURNS trigger AS $$ "
        "BEGIN RAISE EXCEPTION 'Cowork versions are immutable'; END; "
        "$$ LANGUAGE plpgsql"
    )
    op.execute(
        "CREATE TRIGGER trg_cowork_versions_immutable BEFORE UPDATE ON cowork_versions "
        "FOR EACH ROW EXECUTE FUNCTION cowork_version_immutable()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_cowork_versions_immutable ON cowork_versions")
    op.execute("DROP FUNCTION cowork_version_immutable()")
    op.drop_constraint(
        "fk_cowork_sessions_current_version_id_cowork_versions", "cowork_sessions", type_="foreignkey"
    )
    for table in (
        "cowork_suggestion_events",
        "cowork_suggestion_evidence",
        "cowork_suggestions",
        "cowork_user_facts",
        "cowork_annotations",
        "cowork_requirements",
        "cowork_versions",
        "cowork_consents",
        "cowork_sessions",
    ):
        op.drop_table(table)
