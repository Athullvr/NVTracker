"""phase3c1h cached_tokens_known

Revision ID: 0008_phase3c1h_cached_tokens_known
Revises: 0007_phase3b1_widen_gross_margin_pct
Create Date: 2026-12-04 04:30:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_phase3c1h_cached_tokens_known"
down_revision = "0007_phase3b1_widen_gross_margin_pct"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.add_column(
            sa.Column(
                "cached_tokens_known",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.drop_column("cached_tokens_known")
