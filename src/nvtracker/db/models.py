import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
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
    gross_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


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
    gross_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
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
    gross_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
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
    gross_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    allocation_calculation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
