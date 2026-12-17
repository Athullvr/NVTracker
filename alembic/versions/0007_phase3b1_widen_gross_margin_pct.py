"""phase3b1 widen gross_margin_pct

Revision ID: 0007_phase3b1_widen_gross_margin_pct
Revises: 0006_phase3a_stripe_meters
Create Date: 2026-12-03 19:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0007_phase3b1_widen_gross_margin_pct"
down_revision = "0006_phase3a_stripe_meters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("margin_reconciliations") as batch_op:
        batch_op.alter_column(
            "gross_margin_pct",
            existing_type=sa.Numeric(precision=8, scale=4),
            type_=sa.Numeric(precision=18, scale=4),
            existing_nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("margin_reconciliations") as batch_op:
        batch_op.alter_column(
            "gross_margin_pct",
            existing_type=sa.Numeric(precision=18, scale=4),
            type_=sa.Numeric(precision=8, scale=4),
            existing_nullable=True,
        )
