import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.db.models import (
    CostAllocation,
    InfrastructureCostWindow,
    MarginReconciliation,
    PricingPolicy,
    UsageEvent,
)
from nvtracker.financial.coordination import acquire_financial_lock

ONE_MILLION = Decimal(1000000)
COST_QUANTUM = Decimal("0.000001")
PCT_QUANTUM = Decimal("0.0001")


class PricingPolicyNotFoundError(Exception):
    """Raised when no matching pricing policy exists for a usage event."""


class OverlappingPricingPolicyError(Exception):
    """Raised when a new pricing policy overlaps an existing active policy."""


class AmbiguousPricingPolicyError(Exception):
    """Raised when multiple pricing policies match at the same specificity tier."""


class CurrencyMismatchError(Exception):
    """Raised when revenue and allocated infrastructure cost use different currencies."""


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def create_pricing_policy(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID | None,
    model: str | None,
    input_price_per_1m: Decimal,
    output_price_per_1m: Decimal,
    cached_price_per_1m: Decimal,
    currency: str,
    effective_start: datetime,
    effective_end: datetime | None,
    version: str,
    commit: bool = True,
) -> PricingPolicy:
    await acquire_financial_lock(db)
    start_utc = _ensure_utc(effective_start)
    end_utc = _ensure_utc(effective_end) if effective_end else None

    overlap_stmt = select(PricingPolicy).where(
        PricingPolicy.version == version,
        PricingPolicy.is_active.is_(True),
        PricingPolicy.customer_id == customer_id
        if customer_id is not None
        else PricingPolicy.customer_id.is_(None),
        PricingPolicy.model == model if model is not None else PricingPolicy.model.is_(None),
        or_(PricingPolicy.effective_end.is_(None), PricingPolicy.effective_end > start_utc),
    )
    if end_utc is not None:
        overlap_stmt = overlap_stmt.where(PricingPolicy.effective_start < end_utc)

    if await db.scalar(overlap_stmt) is not None:
        raise OverlappingPricingPolicyError(
            "An active pricing policy already exists for this scope and effective period"
        )

    policy = PricingPolicy(
        customer_id=customer_id,
        model=model,
        input_price_per_1m=input_price_per_1m,
        output_price_per_1m=output_price_per_1m,
        cached_price_per_1m=cached_price_per_1m,
        currency=currency,
        effective_start=start_utc,
        effective_end=end_utc,
        version=version,
    )
    db.add(policy)
    await db.flush()
    if commit:
        await db.commit()
        await db.refresh(policy)
    return policy


async def resolve_pricing_policy(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    model: str,
    timestamp: datetime,
    version: str,
) -> PricingPolicy:
    ts = _ensure_utc(timestamp)
    stmt = (
        select(PricingPolicy)
        .where(
            PricingPolicy.version == version,
            PricingPolicy.is_active.is_(True),
            PricingPolicy.effective_start <= ts,
            or_(PricingPolicy.effective_end.is_(None), PricingPolicy.effective_end > ts),
            or_(PricingPolicy.customer_id == customer_id, PricingPolicy.customer_id.is_(None)),
            or_(PricingPolicy.model == model, PricingPolicy.model.is_(None)),
        )
        .order_by(
            PricingPolicy.customer_id.is_(None).asc(),
            PricingPolicy.model.is_(None).asc(),
            PricingPolicy.effective_start.desc(),
        )
    )
    policies = (await db.execute(stmt)).scalars().all()
    if not policies:
        raise PricingPolicyNotFoundError(
            f"No active pricing policy for customer={customer_id}, model={model}, version={version}"
        )
    top = policies[0]
    if len(policies) > 1:
        second = policies[1]
        if (top.customer_id is not None) == (second.customer_id is not None) and (
            top.model is not None
        ) == (second.model is not None):
            raise AmbiguousPricingPolicyError(
                f"Multiple pricing policies match customer={customer_id}, model={model}, version={version}"
            )
    return top


def calculate_event_revenue(event: UsageEvent, policy: PricingPolicy) -> Decimal:
    """Calculate customer-facing revenue for a single UsageEvent.

    Token semantics: `event.input_tokens` includes `event.cached_input_tokens`.
    Non-cached input tokens = max(0, input_tokens - cached_input_tokens), preventing
    double-counting of cached tokens.
    """
    non_cached_input = Decimal(max(0, event.input_tokens - event.cached_input_tokens))
    output_tokens = Decimal(max(0, event.output_tokens))
    cached_tokens = Decimal(max(0, event.cached_input_tokens))

    raw = (
        (non_cached_input * policy.input_price_per_1m / ONE_MILLION)
        + (output_tokens * policy.output_price_per_1m / ONE_MILLION)
        + (cached_tokens * policy.cached_price_per_1m / ONE_MILLION)
    )
    return raw.quantize(COST_QUANTUM, rounding=ROUND_HALF_UP)


def calculate_gross_profit_and_margin(
    revenue: Decimal, allocated_cost: Decimal, status: str
) -> tuple[Decimal, Decimal | None]:
    """RC1 gross profit and infrastructure margin rules."""
    gross_profit = (revenue - allocated_cost).quantize(COST_QUANTUM, rounding=ROUND_HALF_UP)
    margin = None
    if status == "complete" and revenue > Decimal(0):
        margin = ((gross_profit / revenue) * Decimal(100)).quantize(
            PCT_QUANTUM, rounding=ROUND_HALF_UP
        )
    return gross_profit, margin


async def reconcile_customer_margin(
    db: AsyncSession,
    *,
    customer_id: uuid.UUID,
    period_start: datetime,
    period_end: datetime,
    allocation_calculation_version: str = "v1",
    pricing_policy_version: str = "v1",
    currency: str = "USD",
    commit: bool = True,
) -> tuple[MarginReconciliation, bool]:
    """Reconcile customer revenue against allocated infrastructure cost idempotently."""
    await acquire_financial_lock(db)
    start_utc = _ensure_utc(period_start)
    end_utc = _ensure_utc(period_end)

    existing = await db.scalar(
        select(MarginReconciliation).where(
            MarginReconciliation.customer_id == customer_id,
            MarginReconciliation.period_start == start_utc,
            MarginReconciliation.period_end == end_utc,
            MarginReconciliation.allocation_calculation_version == allocation_calculation_version,
            MarginReconciliation.pricing_policy_version == pricing_policy_version,
            MarginReconciliation.currency == currency,
        )
    )
    if existing is not None:
        return existing, False

    effective_ts = func.coalesce(UsageEvent.request_completed_at, UsageEvent.created_at)
    events = (
        await db.execute(
            select(UsageEvent).where(
                UsageEvent.customer_id == customer_id,
                UsageEvent.status == "completed",
                effective_ts >= start_utc,
                effective_ts < end_utc,
            )
        )
    ).scalars().all()

    total_revenue = Decimal(0)
    policy_ids: set[str] = set()
    pricing_rates_map: dict[str, dict[str, str | None]] = {}
    has_unknown_cached = False
    has_diff_cached_price = False
    total_prompt_tokens = 0
    total_output_tokens = 0
    known_cached_tokens = 0
    billed_cached_tokens = 0
    billed_input_tokens = 0
    for ev in events:
        ev_ts = ev.request_completed_at or ev.created_at
        policy = await resolve_pricing_policy(
            db,
            customer_id=customer_id,
            model=ev.model,
            timestamp=ev_ts,
            version=pricing_policy_version,
        )
        if policy.currency != currency:
            raise CurrencyMismatchError(
                f"Pricing policy currency {policy.currency} != target currency {currency}"
            )
        pid = str(policy.id)
        policy_ids.add(pid)
        if pid not in pricing_rates_map:
            pricing_rates_map[pid] = {
                "policy_id": pid,
                "model": policy.model,
                "input_price_per_1m": str(policy.input_price_per_1m),
                "output_price_per_1m": str(policy.output_price_per_1m),
                "cached_price_per_1m": str(policy.cached_price_per_1m),
                "currency": policy.currency,
            }
        total_prompt_tokens += max(0, ev.input_tokens)
        billed_cached_tokens += max(0, ev.cached_input_tokens)
        billed_input_tokens += max(0, ev.input_tokens - max(0, ev.cached_input_tokens))
        total_output_tokens += max(0, ev.output_tokens)
        if ev.cached_tokens_known:
            known_cached_tokens += max(0, ev.cached_input_tokens)
        else:
            has_unknown_cached = True
            if policy.cached_price_per_1m != policy.input_price_per_1m:
                has_diff_cached_price = True
        total_revenue += calculate_event_revenue(ev, policy)

    allocs = (
        await db.execute(
            select(CostAllocation)
            .join(
                InfrastructureCostWindow,
                CostAllocation.infrastructure_cost_window_id == InfrastructureCostWindow.id,
            )
            .where(
                CostAllocation.customer_id == customer_id,
                CostAllocation.calculation_version == allocation_calculation_version,
                InfrastructureCostWindow.window_start >= start_utc,
                InfrastructureCostWindow.window_end <= end_utc,
            )
        )
    ).scalars().all()

    total_allocated_cost = Decimal(0)
    alloc_ids: list[str] = []
    for alloc in allocs:
        if alloc.currency != currency:
            raise CurrencyMismatchError(
                f"Cost allocation currency {alloc.currency} != target currency {currency}"
            )
        alloc_ids.append(str(alloc.id))
        total_allocated_cost += alloc.allocated_cost

    if has_unknown_cached and has_diff_cached_price:
        rec_status = "partial_missing_cached_telemetry"
    elif events and allocs:
        rec_status = "complete"
    elif events and not allocs:
        rec_status = "partial_missing_infra_cost"
    elif not events and allocs:
        rec_status = "partial_missing_usage"
    else:
        rec_status = "no_activity"

    gross_profit, gross_margin_pct = calculate_gross_profit_and_margin(
        total_revenue, total_allocated_cost, rec_status
    )

    rec = MarginReconciliation(
        customer_id=customer_id,
        period_start=start_utc,
        period_end=end_utc,
        revenue=total_revenue,
        allocated_infra_cost=total_allocated_cost,
        gross_profit=gross_profit,
        gross_margin_pct=gross_margin_pct,
        currency=currency,
        allocation_calculation_version=allocation_calculation_version,
        pricing_policy_version=pricing_policy_version,
        status=rec_status,
        snapshot_json={
            "billing_quantities_version": 1,
            "billing_quantities": {
                "input_tokens": billed_input_tokens,
                "output_tokens": total_output_tokens,
                "cached_tokens": billed_cached_tokens,
            },
            "pricing_policy_ids": sorted(policy_ids),
            "pricing_rates": [pricing_rates_map[k] for k in sorted(pricing_rates_map)],
            "cost_allocation_ids": sorted(alloc_ids),
            "allocation_methods": sorted({a.allocation_method for a in allocs}),
            "usage_event_ids": sorted(str(ev.id) for ev in events),
            "usage_event_count": len(events),
            "cached_telemetry_complete": not has_unknown_cached,
            "total_prompt_tokens": total_prompt_tokens,
            "total_output_tokens": total_output_tokens,
            "known_cached_tokens": known_cached_tokens if not has_unknown_cached else None,
        },
    )
    db.add(rec)
    await db.flush()
    if commit:
        await db.commit()
        await db.refresh(rec)
    return rec, True


async def get_unallocated_costs(
    db: AsyncSession,
    *,
    period_start: datetime,
    period_end: datetime,
    allocation_calculation_version: str = "v1",
) -> list[dict[str, object]]:
    start_utc = _ensure_utc(period_start)
    end_utc = _ensure_utc(period_end)

    windows = (
        await db.execute(
            select(InfrastructureCostWindow).where(
                InfrastructureCostWindow.window_start >= start_utc,
                InfrastructureCostWindow.window_end <= end_utc,
            )
        )
    ).scalars().all()

    results: list[dict[str, object]] = []
    for win in windows:
        allocated = await db.scalar(
            select(func.coalesce(func.sum(CostAllocation.allocated_cost), 0)).where(
                CostAllocation.infrastructure_cost_window_id == win.id,
                CostAllocation.calculation_version == allocation_calculation_version,
            )
        )
        allocated_dec = Decimal(str(allocated or 0))
        unallocated = win.total_gpu_cost - allocated_dec
        if unallocated > Decimal(0):
            results.append(
                {
                    "window_id": str(win.id),
                    "deployment_id": win.deployment_id,
                    "total_gpu_cost": str(win.total_gpu_cost),
                    "allocated_cost": str(allocated_dec),
                    "unallocated_cost": str(unallocated),
                    "currency": win.currency,
                }
            )
    return results
