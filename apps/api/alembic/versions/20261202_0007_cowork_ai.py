"""Track consent-gated Cowork suggestion generation state.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "cowork_sessions",
        sa.Column("ai_status", sa.String(20), server_default="idle", nullable=False),
    )
    op.add_column("cowork_sessions", sa.Column("ai_error_code", sa.String(40), nullable=True))
    op.create_check_constraint(
        "ck_cowork_sessions_ai_status",
        "cowork_sessions",
        "ai_status IN ('idle','queued','processing','succeeded','unavailable','failed','revoked')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_cowork_sessions_ai_status", "cowork_sessions", type_="check")
    op.drop_column("cowork_sessions", "ai_error_code")
    op.drop_column("cowork_sessions", "ai_status")
