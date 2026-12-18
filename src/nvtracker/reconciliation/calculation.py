"""Internal current-evidence reconciliation calculation; no activation or billing."""
import uuid
from datetime import UTC
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.allocation.generations import calculate, validate_generation_evidence
from nvtracker.allocation.service import AllocationMethod, WorkloadWeights
from nvtracker.db.models import (
    AllocationGeneration,
    GenerationAllocation,
    InfrastructureCostWindow,
    UsageEvent,
)
from nvtracker.financial.coordination import acquire_financial_lock
from nvtracker.reconciliation.revisions import ReconciliationScope, _scope_values, create_revision
from nvtracker.reconciliation.service import (
    CurrencyMismatchError,
    calculate_event_revenue,
    calculate_gross_profit_and_margin,
    resolve_pricing_policy,
)


class IncompatibleGenerationError(ValueError):
    """Staged evidence cannot safely support the requested scope."""


def _utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def calculate_revision(db: AsyncSession, *, scope: ReconciliationScope,
                             allocation_generation_ids: list[uuid.UUID]):
    """Calculate from current persisted evidence and append an internal revision.

    The caller owns transaction completion. This is not a historical replay or an
    activation decision. Direct/non-cooperating database writers can bypass locking.
    """
    if not db.in_transaction():
        raise RuntimeError('Caller must begin a transaction before calculation')
    values = _scope_values(scope)
    if len(set(allocation_generation_ids)) != len(allocation_generation_ids):
        raise IncompatibleGenerationError('Duplicate generation reference')
    await acquire_financial_lock(db)
    start, end = values['period_start'], values['period_end']
    ts = func.coalesce(UsageEvent.request_completed_at, UsageEvent.created_at)
    events = (await db.execute(select(UsageEvent).where(
        UsageEvent.customer_id == scope.customer_id, UsageEvent.status == 'completed',
        ts >= start, ts < end).order_by(UsageEvent.request_id))).scalars().all()
    deployment_ids = {e.deployment_id for e in events if e.deployment_id is not None}
    generations = (await db.execute(select(AllocationGeneration).where(
        AllocationGeneration.id.in_(allocation_generation_ids)))).scalars().all()
    if len(generations) != len(allocation_generation_ids):
        raise IncompatibleGenerationError('Generation not found')
    if len({g.infrastructure_cost_window_id for g in generations}) != len(generations):
        raise IncompatibleGenerationError('Multiple generations of one infrastructure window')
    windows_seen = set()
    configs = set()
    cost = Decimal(0)
    unresolved = False
    selected_windows = []
    gen_evidence = []
    for generation in sorted(generations, key=lambda g: str(g.infrastructure_cost_window_id)):
        window = await db.get(InfrastructureCostWindow, generation.infrastructure_cost_window_id)
        if window is None or window.id in windows_seen:
            raise IncompatibleGenerationError('Missing or duplicate infrastructure window')
        windows_seen.add(window.id)
        if (window.deployment_id not in deployment_ids or _utc(window.window_start) < start
                or _utc(window.window_end) > end):
            raise IncompatibleGenerationError('Generation window outside customer scope')
        if window.currency != scope.currency or generation.currency != scope.currency:
            raise CurrencyMismatchError('Generation and reconciliation currencies differ')
        if generation.calculation_version != scope.allocation_calculation_version:
            raise IncompatibleGenerationError('Allocation calculation version mismatch')
        weights = generation.evidence_json.get('weights', {})
        try:
            method = AllocationMethod(generation.allocation_method)
            params = WorkloadWeights(**{k: Decimal(weights[k]) for k in ('alpha', 'beta', 'gamma')})
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            raise IncompatibleGenerationError('Invalid generation configuration') from exc
        configs.add((method.value, str(params.alpha.normalize()), str(params.beta.normalize()),
                     str(params.gamma.normalize())))
        if not await validate_generation_evidence(db, generation.id):
            raise IncompatibleGenerationError('Stale allocation generation')
        window_events = (await db.execute(select(UsageEvent).where(
            UsageEvent.deployment_id == window.deployment_id, UsageEvent.status == 'completed',
            ts >= window.window_start, ts < window.window_end))).scalars().all()
        own_events = [e for e in window_events if e.customer_id == scope.customer_id]
        if not own_events:
            raise IncompatibleGenerationError('Generation has no customer usage evidence')
        status, expected, expected_unresolved = calculate(window, window_events, method, params)
        shares = (await db.execute(select(GenerationAllocation).where(
            GenerationAllocation.generation_id == generation.id))).scalars().all()
        actual = {row.customer_id: (row.workload_weight, row.allocated_cost) for row in shares}
        expected_map = {row.customer_id: (row.share, row.cost) for row in expected}
        if (len(actual) != len(shares) or actual != expected_map or generation.status != status
                or generation.total_cost != window.total_gpu_cost
                or generation.unresolved_cost != expected_unresolved
                or generation.allocated_total != sum((row.cost for row in expected), Decimal(0))
                or generation.allocated_total + generation.unresolved_cost != window.total_gpu_cost):
            raise IncompatibleGenerationError('Generation output is inconsistent with evidence')
        if status == 'allocated':
            if scope.customer_id not in actual:
                raise IncompatibleGenerationError('Customer allocation missing')
            cost += actual[scope.customer_id][1]
        else:
            unresolved = True
        selected_windows.append(window)
        gen_evidence.append({'generation_id': str(generation.id),
            'fingerprint': generation.evidence_fingerprint, 'window_id': str(window.id),
            'method': generation.allocation_method, 'version': generation.calculation_version,
            'status': status, 'total_cost': str(generation.total_cost),
            'allocated_total': str(generation.allocated_total), 'unresolved_cost': str(generation.unresolved_cost),
            'customer_cost': str(actual[scope.customer_id][1]) if scope.customer_id in actual else None})
    if len(configs) > 1:
        raise IncompatibleGenerationError('Incompatible allocation methods or weights')
    # Reject overlapping selected windows for the same deployment: they would double-charge cost.
    for i, a in enumerate(selected_windows):
        for b in selected_windows[i + 1:]:
            if (a.deployment_id == b.deployment_id and _utc(a.window_start) < _utc(b.window_end)
                    and _utc(b.window_start) < _utc(a.window_end)):
                raise IncompatibleGenerationError('Overlapping infrastructure windows')
    missing = unresolved or any(not any(
        e.deployment_id == w.deployment_id and _utc(w.window_start) <= _utc(e.request_completed_at or e.created_at)
        < _utc(w.window_end) for w in selected_windows) for e in events)
    # A known cost window overlapping this customer's usage cannot be silently omitted.
    known_windows = (await db.execute(select(InfrastructureCostWindow).where(
        InfrastructureCostWindow.deployment_id.in_(deployment_ids),
        InfrastructureCostWindow.window_start < end,
        InfrastructureCostWindow.window_end > start))).scalars().all()
    for window in known_windows:
        relevant = any(e.deployment_id == window.deployment_id and
            _utc(window.window_start) <= _utc(e.request_completed_at or e.created_at) < _utc(window.window_end)
            for e in events)
        if relevant and window.id not in windows_seen:
            missing = True
    revenue = Decimal(0)
    unknown = False
    unknown_differential = False
    usage_evidence = []
    policy_rates = {}
    input_total = output_total = cached_total = 0
    for event in events:
        policy = await resolve_pricing_policy(db, customer_id=scope.customer_id, model=event.model,
            timestamp=event.request_completed_at or event.created_at, version=scope.pricing_policy_version)
        if policy.currency != scope.currency:
            raise CurrencyMismatchError('Pricing policy and reconciliation currencies differ')
        rate = {'policy_id': str(policy.id), 'model': policy.model, 'currency': policy.currency,
            'version': policy.version, 'effective_start': _utc(policy.effective_start).isoformat(),
            'effective_end': _utc(policy.effective_end).isoformat() if policy.effective_end else None,
            'input': str(policy.input_price_per_1m),
            'output': str(policy.output_price_per_1m), 'cached': str(policy.cached_price_per_1m)}
        policy_rates[str(policy.id)] = rate
        revenue += calculate_event_revenue(event, policy)
        input_total += max(0, event.input_tokens - max(0, event.cached_input_tokens))
        output_total += max(0, event.output_tokens)
        cached_total += max(0, event.cached_input_tokens)
        if not event.cached_tokens_known:
            unknown = True
            unknown_differential |= policy.input_price_per_1m != policy.cached_price_per_1m
        usage_evidence.append({'id': str(event.id), 'request_id': event.request_id,
            'deployment': event.deployment_id, 'model': event.model,
            'completed_at': _utc(event.request_completed_at or event.created_at).isoformat(),
            'input': event.input_tokens, 'output': event.output_tokens,
            'cached': event.cached_input_tokens, 'cached_known': event.cached_tokens_known,
            'pricing': rate})
    if unknown_differential:
        status = 'partial_missing_cached_telemetry'
    elif missing:
        status = 'partial_missing_infra_cost'
    elif events and generations:
        status = 'complete'
    else:
        status = 'no_activity'
    financial_cost = None if missing or not generations else cost
    gross, margin = (None, None) if financial_cost is None else calculate_gross_profit_and_margin(
        revenue, financial_cost, status)
    snapshot = {'schema': 1, 'status': status, 'currency': scope.currency,
        'revenue': str(revenue), 'allocated_infra_cost': str(financial_cost) if financial_cost is not None else None,
        'known_allocated_infra_cost': str(cost), 'gross_profit': str(gross) if gross is not None else None,
        'gross_margin_pct': str(margin) if margin is not None else None,
        'billing_quantities': {'input_tokens': input_total, 'output_tokens': output_total, 'cached_tokens': cached_total},
        'cached_telemetry_complete': not unknown, 'pricing_rates': [policy_rates[k] for k in sorted(policy_rates)],
        'usage_event_ids': sorted(str(e.id) for e in events),
        'allocation_generation_ids': sorted(str(g.id) for g in generations),
        'allocation_methods': sorted({g.allocation_method for g in generations}),
        'allocation_calculation_version': scope.allocation_calculation_version,
        'pricing_policy_version': scope.pricing_policy_version}
    known_costs = sorted([{'id': str(w.id), 'deployment': w.deployment_id,
        'start': _utc(w.window_start).isoformat(), 'end': _utc(w.window_end).isoformat(),
        'cost': str(w.total_gpu_cost), 'currency': w.currency} for w in known_windows], key=lambda x: x['id'])
    evidence = {'schema': 1, 'usage': usage_evidence, 'generations': gen_evidence,
                'known_cost_windows': known_costs, 'missing_cost_or_unresolved': missing}
    return await create_revision(db, scope=scope, financial_evidence=evidence,
        financial_snapshot=snapshot, allocation_generation_ids=allocation_generation_ids)
