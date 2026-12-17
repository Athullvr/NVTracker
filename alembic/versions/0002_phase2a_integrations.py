"""phase2a integrations foundation

Revision ID: 0002_phase2a_integrations
Revises: 0001_initial
Create Date: 2026-12-03 01:10:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0002_phase2a_integrations"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.alter_column("api_key_id", existing_type=sa.Uuid(), nullable=True)
        batch_op.add_column(
            sa.Column("source", sa.String(length=64), nullable=False, server_default="direct")
        )
        batch_op.add_column(
            sa.Column("external_customer_id", sa.String(length=255), nullable=True)
        )
        batch_op.add_column(
            sa.Column("external_api_key_id", sa.String(length=255), nullable=True)
        )
        batch_op.add_column(sa.Column("deployment_id", sa.String(length=255), nullable=True))
        batch_op.add_column(
            sa.Column("request_started_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("request_completed_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("metadata_json", sa.JSON(), nullable=True))
        batch_op.create_index(
            op.f("ix_usage_events_external_customer_id"), ["external_customer_id"], unique=False
        )
        batch_op.create_index(
            op.f("ix_usage_events_deployment_id"), ["deployment_id"], unique=False
        )

    op.create_table(
        "identity_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("external_identity_type", sa.String(length=64), nullable=False),
        sa.Column("external_identity_value", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "external_identity_type",
            "external_identity_value",
            name="uq_identity_mappings_source_type_value",
        ),
    )
    op.create_index(
        op.f("ix_identity_mappings_customer_id"), "identity_mappings", ["customer_id"], unique=False
    )

    op.create_table(
        "infrastructure_cost_windows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("deployment_id", sa.String(length=255), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_gpu_cost", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("gpu_hours", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("window_end > window_start", name="ck_infra_cost_window_valid_range"),
        sa.CheckConstraint("total_gpu_cost >= 0", name="ck_infra_cost_window_non_negative_cost"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "deployment_id",
            "window_start",
            "window_end",
            name="uq_infra_cost_window_source_dep_time",
        ),
    )
    op.create_index(
        op.f("ix_infrastructure_cost_windows_deployment_id"),
        "infrastructure_cost_windows",
        ["deployment_id"],
        unique=False,
    )

    op.create_table(
        "cost_allocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("infrastructure_cost_window_id", sa.Uuid(), nullable=False),
        sa.Column("allocation_method", sa.String(length=64), nullable=False),
        sa.Column("workload_weight", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("allocated_cost", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("calculation_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("allocated_cost >= 0", name="ck_cost_allocation_non_negative"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.ForeignKeyConstraint(
            ["infrastructure_cost_window_id"], ["infrastructure_cost_windows.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_cost_allocations_customer_id"), "cost_allocations", ["customer_id"], unique=False
    )
    op.create_index(
        op.f("ix_cost_allocations_infrastructure_cost_window_id"),
        "cost_allocations",
        ["infrastructure_cost_window_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_cost_allocations_infrastructure_cost_window_id"), table_name="cost_allocations"
    )
    op.drop_index(op.f("ix_cost_allocations_customer_id"), table_name="cost_allocations")
    op.drop_table("cost_allocations")

    op.drop_index(
        op.f("ix_infrastructure_cost_windows_deployment_id"),
        table_name="infrastructure_cost_windows",
    )
    op.drop_table("infrastructure_cost_windows")

    op.drop_index(op.f("ix_identity_mappings_customer_id"), table_name="identity_mappings")
    op.drop_table("identity_mappings")

    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.drop_index(op.f("ix_usage_events_deployment_id"))
        batch_op.drop_index(op.f("ix_usage_events_external_customer_id"))
        batch_op.drop_column("metadata_json")
        batch_op.drop_column("request_completed_at")
        batch_op.drop_column("request_started_at")
        batch_op.drop_column("deployment_id")
        batch_op.drop_column("external_api_key_id")
        batch_op.drop_column("external_customer_id")
        batch_op.drop_column("source")
        batch_op.alter_column("api_key_id", existing_type=sa.Uuid(), nullable=False)
