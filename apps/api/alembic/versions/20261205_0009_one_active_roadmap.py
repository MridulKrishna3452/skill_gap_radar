"""Allow only one active roadmap revision per student and target.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Keep the newest active revision if an earlier build left more than one.
    op.execute(
        """
        UPDATE learning_roadmaps AS older SET status = 'superseded'
        WHERE older.status = 'active' AND EXISTS (
            SELECT 1 FROM learning_roadmaps AS newer
            WHERE newer.user_id = older.user_id AND newer.target_key = older.target_key
              AND newer.status = 'active' AND newer.revision > older.revision
        )
        """
    )
    op.create_index(
        "uq_learning_roadmaps_one_active",
        "learning_roadmaps",
        ["user_id", "target_key"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index("uq_learning_roadmaps_one_active", table_name="learning_roadmaps")
