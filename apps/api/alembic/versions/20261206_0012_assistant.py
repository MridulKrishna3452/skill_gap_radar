"""Career assistant: consent, sessions, messages and the usage ledger.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid() -> sa.types.TypeEngine[object]:
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    now = sa.func.now()
    op.create_table(
        "assistant_consents",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("scope", sa.String(60), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "scope = 'send_personal_context_to_anthropic'", name="ck_assistant_consents_scope"
        ),
    )
    op.create_index("ix_assistant_consents_user_id", "assistant_consents", ["user_id"])
    op.create_index(
        "uq_assistant_consents_active", "assistant_consents", ["user_id"], unique=True,
        postgresql_where=sa.text("withdrawn_at IS NULL"),
    )

    op.create_table(
        "assistant_sessions",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_assistant_sessions_user_id", "assistant_sessions", ["user_id"])

    op.create_table(
        "assistant_messages",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("session_id", _uuid(), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(12), server_default="complete", nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("model", sa.String(80)),
        sa.Column("citations", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("tool_calls", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("used_personal_context", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("withheld_sentences", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["assistant_sessions.id"], ondelete="CASCADE"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_assistant_messages_role"),
        sa.CheckConstraint(
            "status IN ('complete', 'streaming', 'cancelled', 'error')",
            name="ck_assistant_messages_status",
        ),
    )
    op.create_index(
        "uq_assistant_messages_one_streaming", "assistant_messages", ["session_id"], unique=True,
        postgresql_where=sa.text("status = 'streaming'"),
    )
    op.create_index(
        "ix_assistant_messages_session_time", "assistant_messages", ["session_id", "created_at"]
    )

    op.create_table(
        "assistant_usage",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("reserved_tokens", sa.Integer(), nullable=False),
        sa.Column("reserved_cost_micro_usd", sa.BigInteger(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_micro_usd", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("request_id", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "status IN ('reserved', 'finalised', 'released')", name="ck_assistant_usage_status"
        ),
    )
    op.create_index("ix_assistant_usage_user_day", "assistant_usage", ["user_id", "day"])
    op.create_index("ix_assistant_usage_day", "assistant_usage", ["day"])


def downgrade() -> None:
    op.drop_table("assistant_usage")
    op.drop_table("assistant_messages")
    op.drop_table("assistant_sessions")
    op.drop_table("assistant_consents")
