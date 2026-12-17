"""phase2d reconciliation integrity

Revision ID: 0005_phase2d_reconciliation_integrity
Revises: 0004_phase2c_pricing_reconciliation
Create Date: 2026-12-03 01:29:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_phase2d_reconciliation_integrity"
down_revision = "0004_phase2c_pricing_reconciliation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("margin_reconciliations") as batch_op:
        batch_op.add_column(
            sa.Column("status", sa.String(length=64), nullable=False, server_default="complete")
        )
        batch_op.add_column(sa.Column("snapshot_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("margin_reconciliations") as batch_op:
        batch_op.drop_column("snapshot_json")
        batch_op.drop_column("status")
