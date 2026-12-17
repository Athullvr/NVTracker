import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    api_keys: Mapped[list["APIKey"]] = relationship(back_populates="customer", cascade="all, delete-orphan")


class APIKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("customers.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="default")
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    customer: Mapped["Customer"] = relationship(back_populates="api_keys")


class UsageEvent(Base):
    __tablename__ = "usage_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("customers.id"), nullable=False, index=True)
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("api_keys.id"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="direct")
    external_customer_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    external_api_key_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    deployment_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens_known: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    request_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    request_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    metadata_json: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class IdentityMapping(Base):
    __tablename__ = "identity_mappings"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_identity_type",
            "external_identity_value",
            name="uq_identity_mappings_source_type_value",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_identity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    external_identity_value: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    metadata_json: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class InfrastructureCostWindow(Base):
    __tablename__ = "infrastructure_cost_windows"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "deployment_id",
            "window_start",
            "window_end",
            name="uq_infra_cost_window_source_dep_time",
        ),
        CheckConstraint("window_end > window_start", name="ck_infra_cost_window_valid_range"),
        CheckConstraint("total_gpu_cost >= 0", name="ck_infra_cost_window_non_negative_cost"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    deployment_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_gpu_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    gpu_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    metadata_json: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class CostAllocation(Base):
    __tablename__ = "cost_allocations"
    __table_args__ = (
        CheckConstraint("allocated_cost >= 0", name="ck_cost_allocation_non_negative"),
        UniqueConstraint(
            "infrastructure_cost_window_id",
            "customer_id",
            "allocation_method",
            "calculation_version",
            name="uq_cost_allocations_window_cust_method_ver",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False, index=True
    )
    infrastructure_cost_window_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("infrastructure_cost_windows.id"), nullable=False, index=True
    )
    allocation_method: Mapped[str] = mapped_column(String(64), nullable=False)
    workload_weight: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)
    allocated_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class AllocationGeneration(Base):
    __tablename__ = "allocation_generations"
    __table_args__ = (
        UniqueConstraint("infrastructure_cost_window_id", "generation_number",
                         name="uq_alloc_gen_window_number"),
        UniqueConstraint("infrastructure_cost_window_id", "evidence_fingerprint",
                         name="uq_alloc_gen_window_fingerprint"),
        CheckConstraint("generation_number > 0", name="ck_alloc_gen_number"),
        CheckConstraint("allocated_total >= 0 AND unresolved_cost >= 0", name="ck_alloc_gen_amounts"),
        CheckConstraint("allocated_total + unresolved_cost = total_cost", name="ck_alloc_gen_conservation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    infrastructure_cost_window_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("infrastructure_cost_windows.id"), nullable=False, index=True)
    generation_number: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_generation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("allocation_generations.id"), nullable=True)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    allocation_method: Mapped[str] = mapped_column(String(64), nullable=False)
    calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    allocated_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unresolved_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class GenerationAllocation(Base):
    __tablename__ = "generation_allocations"
    __table_args__ = (
        UniqueConstraint("generation_id", "customer_id", name="uq_gen_alloc_customer"),
        CheckConstraint("allocated_cost >= 0", name="ck_gen_alloc_cost"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    generation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("allocation_generations.id"), nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False)
    workload_weight: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)
    allocated_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)


def _reject_generation_mutation(mapper, connection, target):
    raise ValueError("Staged allocation generations and shares are append-only")


for _immutable_model in (AllocationGeneration, GenerationAllocation):
    event.listen(_immutable_model, "before_update", _reject_generation_mutation)
    event.listen(_immutable_model, "before_delete", _reject_generation_mutation)


class PricingPolicy(Base):
    __tablename__ = "pricing_policies"
    __table_args__ = (
        CheckConstraint("input_price_per_1m >= 0", name="ck_pricing_input_non_negative"),
        CheckConstraint("output_price_per_1m >= 0", name="ck_pricing_output_non_negative"),
        CheckConstraint("cached_price_per_1m >= 0", name="ck_pricing_cached_non_negative"),
        CheckConstraint(
            "effective_end IS NULL OR effective_end > effective_start",
            name="ck_pricing_valid_effective_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=True, index=True
    )
    model: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    input_price_per_1m: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    output_price_per_1m: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    cached_price_per_1m: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal(0)
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    effective_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class MarginReconciliation(Base):
    __tablename__ = "margin_reconciliations"
    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "period_start",
            "period_end",
            "allocation_calculation_version",
            "pricing_policy_version",
            "currency",
            name="uq_margin_reconciliation_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False, index=True
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revenue: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    allocated_infra_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    gross_profit: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    gross_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="complete")
    snapshot_json: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class ReconciliationGroup(Base):
    """Internal identity only; carries no active or billing-eligible pointer."""
    __tablename__ = "reconciliation_groups"
    __table_args__ = (
        UniqueConstraint("customer_id", "period_start", "period_end", "currency",
                         "allocation_calculation_version", "pricing_policy_version",
                         name="uq_reconciliation_group_scope"),
        CheckConstraint("period_end > period_start", name="ck_reconciliation_group_period"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("customers.id"), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ReconciliationRevision(Base):
    """Append-only, internally persisted evidence; not an active financial record."""
    __tablename__ = "reconciliation_revisions"
    __table_args__ = (
        UniqueConstraint("group_id", "revision_number", name="uq_reconciliation_revision_number"),
        UniqueConstraint("group_id", "id", name="uq_reconciliation_revision_group_id"),
        ForeignKeyConstraint(["group_id", "previous_revision_id"],
                             ["reconciliation_revisions.group_id", "reconciliation_revisions.id"],
                             name="fk_reconciliation_revision_previous_group"),
        CheckConstraint("revision_number > 0", name="ck_reconciliation_revision_number"),
        CheckConstraint("(revision_number = 1 AND previous_revision_id IS NULL) OR "
                        "(revision_number > 1 AND previous_revision_id IS NOT NULL)",
                        name="ck_reconciliation_revision_previous"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("reconciliation_groups.id"), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    financial_evidence: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    financial_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    allocation_generation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


for _immutable_model in (ReconciliationGroup, ReconciliationRevision):
    event.listen(_immutable_model, "before_update", _reject_generation_mutation)
    event.listen(_immutable_model, "before_delete", _reject_generation_mutation)


class StripeCustomerMapping(Base):
    __tablename__ = "stripe_customer_mappings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False, unique=True, index=True
    )
    stripe_customer_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class StripeMeterMapping(Base):
    __tablename__ = "stripe_meter_mappings"
    __table_args__ = (
        UniqueConstraint(
            "dimension",
            "currency",
            "pricing_policy_version",
            name="uq_stripe_meter_dim_curr_ver",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    stripe_meter_id: Mapped[str] = mapped_column(String(255), nullable=False)
    stripe_meter_event_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stripe_price_id: Mapped[str] = mapped_column(String(255), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class StripeUsageExport(Base):
    __tablename__ = "stripe_usage_exports"
    __table_args__ = (
        UniqueConstraint(
            "reconciliation_id",
            "dimension",
            name="uq_stripe_export_rec_dim",
        ),
        CheckConstraint("quantity >= 0", name="ck_stripe_export_non_negative_qty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reconciliation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("margin_reconciliations.id"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("customers.id"), nullable=False, index=True
    )
    stripe_customer_id: Mapped[str] = mapped_column(String(255), nullable=False)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    meter_event_name: Mapped[str] = mapped_column(String(255), nullable=False)
    identifier: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    usage_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    stripe_response_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
