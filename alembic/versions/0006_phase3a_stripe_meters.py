"""phase3a stripe billing meters

Revision ID: 0006_phase3a_stripe_meters
Revises: 0005_phase2d_reconciliation_integrity
Create Date: 2026-12-03 02:30:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0006_phase3a_stripe_meters"
down_revision = "0005_phase2d_reconciliation_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stripe_customer_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id"),
        sa.UniqueConstraint("stripe_customer_id"),
    )
    op.create_index(
        op.f("ix_stripe_customer_mappings_customer_id"),
        "stripe_customer_mappings",
        ["customer_id"],
        unique=True,
    )

    op.create_table(
        "stripe_meter_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dimension", sa.String(length=64), nullable=False),
        sa.Column("stripe_meter_id", sa.String(length=255), nullable=False),
        sa.Column("stripe_meter_event_name", sa.String(length=255), nullable=False),
        sa.Column("stripe_price_id", sa.String(length=255), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("pricing_policy_version", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dimension",
            "currency",
            "pricing_policy_version",
            name="uq_stripe_meter_dim_curr_ver",
        ),
    )

    op.create_table(
        "stripe_usage_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reconciliation_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=255), nullable=False),
        sa.Column("dimension", sa.String(length=64), nullable=False),
        sa.Column("meter_event_name", sa.String(length=255), nullable=False),
        sa.Column("identifier", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("usage_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=512), nullable=True),
        sa.Column("stripe_response_ref", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 0", name="ck_stripe_export_non_negative_qty"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.ForeignKeyConstraint(["reconciliation_id"], ["margin_reconciliations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("identifier"),
        sa.UniqueConstraint(
            "reconciliation_id", "dimension", name="uq_stripe_export_rec_dim"
        ),
    )
    op.create_index(
        op.f("ix_stripe_usage_exports_customer_id"),
        "stripe_usage_exports",
        ["customer_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_stripe_usage_exports_identifier"),
        "stripe_usage_exports",
        ["identifier"],
        unique=True,
    )
    op.create_index(
        op.f("ix_stripe_usage_exports_reconciliation_id"),
        "stripe_usage_exports",
        ["reconciliation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_stripe_usage_exports_reconciliation_id"), table_name="stripe_usage_exports")
    op.drop_index(op.f("ix_stripe_usage_exports_identifier"), table_name="stripe_usage_exports")
    op.drop_index(op.f("ix_stripe_usage_exports_customer_id"), table_name="stripe_usage_exports")
    op.drop_table("stripe_usage_exports")
    op.drop_table("stripe_meter_mappings")
    op.drop_index(op.f("ix_stripe_customer_mappings_customer_id"), table_name="stripe_customer_mappings")
    op.drop_table("stripe_customer_mappings")
