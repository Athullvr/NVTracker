"""phase2b allocation unique constraint

Revision ID: 0003_phase2b_allocation_unique
Revises: 0002_phase2a_integrations
Create Date: 2026-12-03 01:16:00.000000
"""

from alembic import op

revision = "0003_phase2b_allocation_unique"
down_revision = "0002_phase2a_integrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cost_allocations") as batch_op:
        batch_op.create_unique_constraint(
            "uq_cost_allocations_window_cust_method_ver",
            [
                "infrastructure_cost_window_id",
                "customer_id",
                "allocation_method",
                "calculation_version",
            ],
        )


def downgrade() -> None:
    with op.batch_alter_table("cost_allocations") as batch_op:
        batch_op.drop_constraint(
            "uq_cost_allocations_window_cust_method_ver",
            type_="unique",
        )
