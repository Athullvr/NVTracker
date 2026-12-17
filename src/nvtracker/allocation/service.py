import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.db.models import CostAllocation, InfrastructureCostWindow, UsageEvent
from nvtracker.financial.coordination import acquire_financial_lock

COST_QUANTUM = Decimal("0.000001")
WEIGHT_QUANTUM = Decimal("0.00000001")


class AllocationMethod(StrEnum):
    TOKEN_PROPORTIONAL = "TOKEN_PROPORTIONAL"
    WORKLOAD_WEIGHTED = "WORKLOAD_WEIGHTED"


@dataclass(frozen=True)
class WorkloadWeights:
    alpha: Decimal = Decimal("1.0")  # newly processed prompt tokens
    beta: Decimal = Decimal("2.0")   # generated output tokens
    gamma: Decimal = Decimal("0.25") # cached prompt tokens


@dataclass(frozen=True)
class AllocationRunResult:
    window_id: uuid.UUID
    method: AllocationMethod
    calculation_version: str
    total_gpu_cost: Decimal
    allocated_total: Decimal
    unallocated_cost: Decimal
    status: str
    created: bool
    allocations: list[CostAllocation]


def _compute_event_weight(
    event: UsageEvent,
    method: AllocationMethod,
    weights: WorkloadWeights,
) -> Decimal:
    new_prompt = Decimal(max(0, event.input_tokens - event.cached_input_tokens))
    generated = Decimal(max(0, event.output_tokens))
    cached = Decimal(max(0, event.cached_input_tokens))

    if method == AllocationMethod.TOKEN_PROPORTIONAL:
        return new_prompt + generated + cached
    return (weights.alpha * new_prompt) + (weights.beta * generated) + (weights.gamma * cached)


async def allocate_cost_window(
    db: AsyncSession,
    *,
    window_id: uuid.UUID,
    method: AllocationMethod = AllocationMethod.WORKLOAD_WEIGHTED,
    calculation_version: str = "v1",
    weights: WorkloadWeights | None = None,
) -> AllocationRunResult:
    """Deterministically allocate an InfrastructureCostWindow across customers.

    Attribution policy for boundary-crossing requests:
    Events are attributed to the window containing their completion timestamp
    (`request_completed_at` if present, otherwise `created_at`) in
    `[window_start, window_end)`.
    """
    await acquire_financial_lock(db)
    window = await db.scalar(
        select(InfrastructureCostWindow).where(InfrastructureCostWindow.id == window_id)
    )
    if window is None:
        raise ValueError(f"InfrastructureCostWindow {window_id} not found")

    existing = (
        await db.execute(
            select(CostAllocation)
            .where(
                CostAllocation.infrastructure_cost_window_id == window_id,
                CostAllocation.allocation_method == method.value,
                CostAllocation.calculation_version == calculation_version,
            )
            .order_by(CostAllocation.customer_id)
        )
    ).scalars().all()

    if existing:
        allocated_total = sum((a.allocated_cost for a in existing), Decimal(0))
        return AllocationRunResult(
            window_id=window_id,
            method=method,
            calculation_version=calculation_version,
            total_gpu_cost=window.total_gpu_cost,
            allocated_total=allocated_total,
            unallocated_cost=window.total_gpu_cost - allocated_total,
            status="allocated",
            created=False,
            allocations=list(existing),
        )

    effective_ts = func.coalesce(UsageEvent.request_completed_at, UsageEvent.created_at)
    events = (
        await db.execute(
            select(UsageEvent).where(
                UsageEvent.deployment_id == window.deployment_id,
                UsageEvent.status == "completed",
                effective_ts >= window.window_start,
                effective_ts < window.window_end,
            )
        )
    ).scalars().all()

    if not events:
        return AllocationRunResult(
            window_id=window_id,
            method=method,
            calculation_version=calculation_version,
            total_gpu_cost=window.total_gpu_cost,
            allocated_total=Decimal(0),
            unallocated_cost=window.total_gpu_cost,
            status="unallocated_no_usage",
            created=False,
            allocations=[],
        )

    if method == AllocationMethod.WORKLOAD_WEIGHTED and any(
        not ev.cached_tokens_known for ev in events
    ):
        return AllocationRunResult(
            window_id=window_id,
            method=method,
            calculation_version=calculation_version,
            total_gpu_cost=window.total_gpu_cost,
            allocated_total=Decimal(0),
            unallocated_cost=window.total_gpu_cost,
            status="unallocated_missing_cached_telemetry",
            created=False,
            allocations=[],
        )

    active_weights = weights or WorkloadWeights()
    customer_weights: dict[uuid.UUID, Decimal] = {}
    for ev in events:
        w = _compute_event_weight(ev, method, active_weights)
        customer_weights[ev.customer_id] = customer_weights.get(ev.customer_id, Decimal(0)) + w

    total_weight = sum(customer_weights.values(), Decimal(0))
    if total_weight <= Decimal(0):
        return AllocationRunResult(
            window_id=window_id,
            method=method,
            calculation_version=calculation_version,
            total_gpu_cost=window.total_gpu_cost,
            allocated_total=Decimal(0),
            unallocated_cost=window.total_gpu_cost,
            status="unallocated_zero_workload",
            created=False,
            allocations=[],
        )

    # Deterministic ordering by customer_id
    ordered_customers = sorted(customer_weights.items(), key=lambda item: str(item[0]))
    allocations: list[CostAllocation] = []
    running_total = Decimal(0)

    for cust_id, cust_weight in ordered_customers:
        share = (cust_weight / total_weight).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)
        cost = (window.total_gpu_cost * cust_weight / total_weight).quantize(
            COST_QUANTUM, rounding=ROUND_HALF_UP
        )
        running_total += cost
        allocations.append(
            CostAllocation(
                customer_id=cust_id,
                infrastructure_cost_window_id=window.id,
                allocation_method=method.value,
                workload_weight=share,
                allocated_cost=cost,
                currency=window.currency,
                calculation_version=calculation_version,
            )
        )

    # Reconcile rounding residual onto the largest-workload customer (tie-broken by customer_id)
    residual = window.total_gpu_cost - running_total
    if residual != Decimal(0) and allocations:
        largest_idx = max(
            range(len(ordered_customers)),
            key=lambda i: (ordered_customers[i][1], str(ordered_customers[i][0])),
        )
        allocations[largest_idx].allocated_cost += residual

    db.add_all(allocations)
    await db.commit()
    for alloc in allocations:
        await db.refresh(alloc)

    allocated_total = sum((a.allocated_cost for a in allocations), Decimal(0))
    return AllocationRunResult(
        window_id=window_id,
        method=method,
        calculation_version=calculation_version,
        total_gpu_cost=window.total_gpu_cost,
        allocated_total=allocated_total,
        unallocated_cost=window.total_gpu_cost - allocated_total,
        status="allocated",
        created=True,
        allocations=allocations,
    )
