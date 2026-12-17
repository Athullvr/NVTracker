"""phase2c pricing and margin reconciliation

Revision ID: 0004_phase2c_pricing_reconciliation
Revises: 0003_phase2b_allocation_unique
Create Date: 2026-12-03 01:23:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_phase2c_pricing_reconciliation"
down_revision = "0003_phase2b_allocation_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pricing_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("input_price_per_1m", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("output_price_per_1m", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("cached_price_per_1m", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("effective_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_price_per_1m >= 0", name="ck_pricing_input_non_negative"),
        sa.CheckConstraint("output_price_per_1m >= 0", name="ck_pricing_output_non_negative"),
        sa.CheckConstraint("cached_price_per_1m >= 0", name="ck_pricing_cached_non_negative"),
        sa.CheckConstraint(
            "effective_end IS NULL OR effective_end > effective_start",
            name="ck_pricing_valid_effective_range",
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_pricing_policies_customer_id"), "pricing_policies", ["customer_id"], unique=False
    )
    op.create_index(op.f("ix_pricing_policies_model"), "pricing_policies", ["model"], unique=False)
    op.create_index(
        op.f("ix_pricing_policies_version"), "pricing_policies", ["version"], unique=False
    )

    op.create_table(
        "margin_reconciliations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revenue", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("allocated_infra_cost", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("gross_profit", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("gross_margin_pct", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("allocation_calculation_version", sa.String(length=32), nullable=False),
        sa.Column("pricing_policy_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "period_start",
            "period_end",
            "allocation_calculation_version",
            "pricing_policy_version",
            "currency",
            name="uq_margin_reconciliation_key",
        ),
    )
    op.create_index(
        op.f("ix_margin_reconciliations_customer_id"),
        "margin_reconciliations",
        ["customer_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_margin_reconciliations_customer_id"), table_name="margin_reconciliations"
    )
    op.drop_table("margin_reconciliations")
    op.drop_index(op.f("ix_pricing_policies_version"), table_name="pricing_policies")
    op.drop_index(op.f("ix_pricing_policies_model"), table_name="pricing_policies")
    op.drop_index(op.f("ix_pricing_policies_customer_id"), table_name="pricing_policies")
    op.drop_table("pricing_policies")
