"""Shared UTC-day budget for API and pipeline processes."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_daily_spend",
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("usd", sa.Numeric(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("llm_daily_spend")
