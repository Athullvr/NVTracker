"""Staged, caller-transaction-owned shared-window allocation generations.

No staged generation is consumed by reconciliation or billing in this phase.
"""
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.allocation.service import (
    COST_QUANTUM,
    WEIGHT_QUANTUM,
    AllocationMethod,
    WorkloadWeights,
    _compute_event_weight,
)
from nvtracker.db.models import (
    AllocationGeneration,
    GenerationAllocation,
    InfrastructureCostWindow,
    UsageEvent,
)
from nvtracker.financial.coordination import acquire_financial_lock


@dataclass(frozen=True)
class CalculatedShare:
    customer_id: uuid.UUID
    share: Decimal
    cost: Decimal


def _decimal(value: Decimal) -> str:
    return format(value.normalize(), 'f') if value else '0'


def _time(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec='microseconds')


def collect_evidence(window, events, method, version, weights):
    """Canonical, versioned input record; includes all financially relevant event fields."""
    return {'schema': 1, 'window': {'source': window.source, 'deployment': window.deployment_id,
        'model': window.model, 'start': _time(window.window_start), 'end': _time(window.window_end),
        'cost': _decimal(window.total_gpu_cost), 'currency': window.currency},
        'method': method.value, 'calculation_version': version,
        'weights': {k: _decimal(getattr(weights, k)) for k in ('alpha', 'beta', 'gamma')},
        'events': sorted([{'request_id': e.request_id, 'customer_id': str(e.customer_id),
            'input': e.input_tokens, 'output': e.output_tokens, 'cached': e.cached_input_tokens,
            'cached_known': e.cached_tokens_known,
            'completed_at': _time(e.request_completed_at or e.created_at)} for e in events],
            key=lambda e: (e['request_id'], e['customer_id']))}


def fingerprint(evidence):
    return hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode()).hexdigest()


def calculate(window, events, method, weights):
    """Use the RC1 workload formula, rounding and residual rule without persistence."""
    cost = window.total_gpu_cost
    if not events:
        return 'unallocated_no_usage', [], cost
    if method == AllocationMethod.WORKLOAD_WEIGHTED and any(not e.cached_tokens_known for e in events):
        return 'unallocated_missing_cached_telemetry', [], cost
    by_customer = {}
    for event in events:
        by_customer[event.customer_id] = by_customer.get(event.customer_id, Decimal(0)) + (
            _compute_event_weight(event, method, weights))
    total = sum(by_customer.values(), Decimal(0))
    if total <= 0:
        return 'unallocated_zero_workload', [], cost
    rows = [CalculatedShare(cid, (w / total).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP),
            (cost * w / total).quantize(COST_QUANTUM, rounding=ROUND_HALF_UP))
            for cid, w in sorted(by_customer.items(), key=lambda x: str(x[0]))]
    residual = cost - sum((r.cost for r in rows), Decimal(0))
    if residual:
        winner = max(by_customer, key=lambda cid: (by_customer[cid], str(cid)))
        rows = [CalculatedShare(r.customer_id, r.share, r.cost + residual)
                if r.customer_id == winner else r for r in rows]
    return 'allocated', rows, Decimal(0)


async def create_generation(db: AsyncSession, *, window_id: uuid.UUID,
                            method: AllocationMethod = AllocationMethod.WORKLOAD_WEIGHTED,
                            calculation_version: str = 'v1',
                            weights: WorkloadWeights | None = None):
    """Persist one staged generation in caller's transaction, never commit or rollback.

    PostgreSQL READ COMMITTED or stronger: window row lock serializes creators; one
    event SELECT sees one statement snapshot. Concurrent later ingestion is not
    claimed to be included. Higher isolation can raise serialization errors, which
    the caller must retry as a whole transaction.
    """
    if not db.in_transaction():
        raise RuntimeError('Caller must begin a transaction before creating a generation')
    if not isinstance(method, AllocationMethod) or not calculation_version or len(calculation_version) > 32:
        raise ValueError('Invalid allocation method or calculation version')
    await acquire_financial_lock(db)
    active = weights or WorkloadWeights()
    if any(not x.is_finite() or x < 0 for x in (active.alpha, active.beta, active.gamma)):
        raise ValueError('Weights must be finite and non-negative')
    window = await db.scalar(select(InfrastructureCostWindow).where(
        InfrastructureCostWindow.id == window_id).with_for_update())
    if window is None:
        raise ValueError('Infrastructure cost window not found')
    timestamp = func.coalesce(UsageEvent.request_completed_at, UsageEvent.created_at)
    events = (await db.execute(select(UsageEvent).where(
        UsageEvent.deployment_id == window.deployment_id, UsageEvent.status == 'completed',
        timestamp >= window.window_start, timestamp < window.window_end))).scalars().all()
    evidence = collect_evidence(window, events, method, calculation_version, active)
    digest = fingerprint(evidence)
    existing = await db.scalar(select(AllocationGeneration).where(
        AllocationGeneration.infrastructure_cost_window_id == window_id,
        AllocationGeneration.evidence_fingerprint == digest))
    if existing is not None:
        return existing, False
    previous = await db.scalar(select(AllocationGeneration).where(
        AllocationGeneration.infrastructure_cost_window_id == window_id).order_by(
        AllocationGeneration.generation_number.desc()).limit(1))
    status, shares, unresolved = calculate(window, events, method, active)
    allocated = sum((x.cost for x in shares), Decimal(0))
    if allocated + unresolved != window.total_gpu_cost or any(x.cost < 0 for x in shares):
        raise ValueError('Allocation does not conserve cost')
    generation = AllocationGeneration(infrastructure_cost_window_id=window_id,
        generation_number=previous.generation_number + 1 if previous else 1,
        previous_generation_id=previous.id if previous else None, evidence_fingerprint=digest,
        evidence_json=evidence, allocation_method=method.value, calculation_version=calculation_version,
        total_cost=window.total_gpu_cost, allocated_total=allocated, unresolved_cost=unresolved,
        currency=window.currency, status=status)
    db.add(generation)
    await db.flush()
    db.add_all([GenerationAllocation(generation_id=generation.id, customer_id=x.customer_id,
                                      workload_weight=x.share, allocated_cost=x.cost) for x in shares])
    await db.flush()
    return generation, True


async def validate_generation_evidence(db: AsyncSession, generation_id: uuid.UUID) -> bool:
    """Check staged evidence under the transaction lock; caller must keep it until commit.

    This validates cooperating database writers only; it does not establish external
    source completeness and does not activate a generation.
    """
    if not db.in_transaction():
        raise RuntimeError('Caller must begin a transaction before validating evidence')
    await acquire_financial_lock(db)
    generation = await db.get(AllocationGeneration, generation_id)
    if generation is None:
        raise ValueError('Allocation generation not found')
    window = await db.scalar(select(InfrastructureCostWindow).where(
        InfrastructureCostWindow.id == generation.infrastructure_cost_window_id).with_for_update())
    if window is None:
        raise ValueError('Infrastructure cost window not found')
    timestamp = func.coalesce(UsageEvent.request_completed_at, UsageEvent.created_at)
    events = (await db.execute(select(UsageEvent).where(
        UsageEvent.deployment_id == window.deployment_id, UsageEvent.status == 'completed',
        timestamp >= window.window_start, timestamp < window.window_end))).scalars().all()
    weights = generation.evidence_json.get('weights')
    if not isinstance(weights, dict) or set(weights) != {'alpha', 'beta', 'gamma'}:
        raise ValueError('Generation weights missing')
    try:
        params = WorkloadWeights(**{k: Decimal(v) for k, v in weights.items()})
        method = AllocationMethod(generation.allocation_method)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ValueError('Generation evidence invalid') from exc
    return fingerprint(collect_evidence(window, events, method, generation.calculation_version,
                                        params)) == generation.evidence_fingerprint
