import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.db.models import (
    Customer,
    IdentityMapping,
    InfrastructureCostWindow,
    UsageEvent,
)
from nvtracker.financial.coordination import acquire_financial_lock
from nvtracker.integrations.schemas import (
    CanonicalIdentityMapping,
    CanonicalInfrastructureCostWindow,
    CanonicalUsageEvent,
)


class UnmappedIdentityError(Exception):
    """Raised when an external identity cannot be resolved to an active NVTracker customer."""


class DuplicateIdentityMappingError(Exception):
    """Raised when an external identity is already mapped."""


async def create_identity_mapping(
    db: AsyncSession, payload: CanonicalIdentityMapping
) -> IdentityMapping:
    await acquire_financial_lock(db)
    customer = await db.scalar(select(Customer).where(Customer.id == payload.customer_id))
    if customer is None:
        raise ValueError("Customer not found")

    mapping = IdentityMapping(
        customer_id=payload.customer_id,
        source=payload.source,
        external_identity_type=payload.external_identity_type,
        external_identity_value=payload.external_identity_value,
        active=payload.active,
        metadata_json=payload.metadata or None,
    )
    db.add(mapping)
    try:
        await db.commit()
        await db.refresh(mapping)
        return mapping
    except IntegrityError as exc:
        await db.rollback()
        raise DuplicateIdentityMappingError(
            "External identity is already mapped"
        ) from exc


async def resolve_customer_id(
    db: AsyncSession,
    *,
    source: str,
    external_identity_type: str,
    external_identity_value: str,
) -> uuid.UUID:
    stmt = (
        select(IdentityMapping.customer_id)
        .join(Customer, IdentityMapping.customer_id == Customer.id)
        .where(
            IdentityMapping.source == source,
            IdentityMapping.external_identity_type == external_identity_type,
            IdentityMapping.external_identity_value == external_identity_value,
            IdentityMapping.active.is_(True),
            Customer.is_active.is_(True),
        )
    )
    customer_id = await db.scalar(stmt)
    if customer_id is None:
        raise UnmappedIdentityError(
            f"No active mapping for {source}:{external_identity_type}={external_identity_value}"
        )
    return customer_id


async def ingest_usage_event(
    db: AsyncSession, payload: CanonicalUsageEvent, *, commit: bool = True
) -> tuple[UsageEvent, bool]:
    """Ingest a canonical usage event idempotently. Returns (event, created)."""
    await acquire_financial_lock(db)
    customer_id = await resolve_customer_id(
        db,
        source=payload.source,
        external_identity_type=payload.external_identity_type,
        external_identity_value=payload.external_customer_id,
    )

    event = UsageEvent(
        request_id=payload.request_id,
        customer_id=customer_id,
        api_key_id=None,
        source=payload.source,
        external_customer_id=payload.external_customer_id,
        external_api_key_id=payload.external_api_key_id,
        model=payload.model,
        deployment_id=payload.deployment_id,
        input_tokens=payload.prompt_tokens,
        output_tokens=payload.completion_tokens,
        cached_input_tokens=payload.cached_tokens,
        cached_tokens_known=payload.cached_tokens_known,
        request_started_at=payload.request_started_at,
        request_completed_at=payload.request_completed_at,
        duration_ms=payload.latency_ms,
        status="completed",
        metadata_json=payload.metadata or None,
    )
    try:
        async with db.begin_nested():
            db.add(event)
            await db.flush()
        if commit:
            await db.commit()
            await db.refresh(event)
        return event, True
    except IntegrityError:
        existing = await db.scalar(
            select(UsageEvent).where(UsageEvent.request_id == payload.request_id)
        )
        if existing is not None:
            if existing.customer_id != customer_id:
                raise ValueError("request_id already used by another customer")
            if (
                existing.model != payload.model
                or existing.input_tokens != payload.prompt_tokens
                or existing.output_tokens != payload.completion_tokens
                or existing.cached_input_tokens != payload.cached_tokens
            ):
                raise ValueError("Conflicting usage data for existing request_id")
            if commit:
                await db.commit()
            return existing, False
        raise


async def ingest_infrastructure_cost_window(
    db: AsyncSession, payload: CanonicalInfrastructureCostWindow, *, commit: bool = True
) -> tuple[InfrastructureCostWindow, bool]:
    """Ingest an infrastructure cost window idempotently. Returns (window, created)."""
    await acquire_financial_lock(db)
    window = InfrastructureCostWindow(
        source=payload.source,
        deployment_id=payload.deployment_id,
        model=payload.model,
        window_start=payload.window_start,
        window_end=payload.window_end,
        total_gpu_cost=payload.total_gpu_cost,
        currency=payload.currency,
        gpu_hours=payload.gpu_hours,
        metadata_json=payload.metadata or None,
    )
    try:
        async with db.begin_nested():
            db.add(window)
            await db.flush()
        if commit:
            await db.commit()
            await db.refresh(window)
        return window, True
    except IntegrityError:
        existing = await db.scalar(
            select(InfrastructureCostWindow).where(
                InfrastructureCostWindow.source == payload.source,
                InfrastructureCostWindow.deployment_id == payload.deployment_id,
                InfrastructureCostWindow.window_start == payload.window_start,
                InfrastructureCostWindow.window_end == payload.window_end,
            )
        )
        if existing is not None:
            existing_components = (existing.metadata_json or {}).get("component_costs")
            incoming_components = (payload.metadata or {}).get("component_costs")
            if (
                existing.total_gpu_cost != payload.total_gpu_cost
                or existing.currency != payload.currency
                or existing.gpu_hours != payload.gpu_hours
                or existing.model != payload.model
                or existing_components != incoming_components
            ):
                raise ValueError("Conflicting infrastructure cost data for existing window")
            if commit:
                await db.commit()
            return existing, False
        raise
