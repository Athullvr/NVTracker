import uuid
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import func, select

from benchmarks.nvbench.oracle.reference import allocate, revenue
from nvtracker.allocation.generations import create_generation
from nvtracker.allocation.service import AllocationMethod
from nvtracker.db.models import (
    Customer,
    InfrastructureCostWindow,
    PricingPolicy,
    ReconciliationRevision,
    UsageEvent,
)
from nvtracker.reconciliation.calculation import IncompatibleGenerationError, calculate_revision
from nvtracker.reconciliation.revisions import ReconciliationScope
from nvtracker.reconciliation.service import CurrencyMismatchError


async def setup_case(db, *, known=True, currency='USD'):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    a, b = Customer(name='a'), Customer(name='b')
    deployment = str(uuid.uuid4())
    db.add_all([a, b])
    await db.flush()
    for customer, suffix in ((a, 'a'), (b, 'b')):
        db.add(UsageEvent(request_id=str(uuid.uuid4()) + suffix, customer_id=customer.id,
            source='synthetic', model='model', deployment_id=deployment, input_tokens=100,
            output_tokens=0, cached_input_tokens=0, cached_tokens_known=known, duration_ms=1,
            status='completed', request_completed_at=start + timedelta(minutes=1)))
    for customer in (a, b):
        db.add(PricingPolicy(customer_id=customer.id, input_price_per_1m=Decimal(10),
            output_price_per_1m=Decimal(20), cached_price_per_1m=Decimal(2),
            currency=currency, effective_start=start, version='v1'))
    await db.flush()
    return a.id, b.id, deployment, start


async def window(db, deployment, start, currency='USD'):
    row = InfrastructureCostWindow(source='synthetic', deployment_id=deployment, window_start=start,
        window_end=start + timedelta(hours=1), total_gpu_cost=Decimal(100), currency=currency)
    db.add(row)
    await db.flush()
    return row


def scope(customer, start):
    return ReconciliationScope(customer, start, start + timedelta(hours=1), 'USD', 'v1', 'v1')


@pytest.mark.asyncio
async def test_two_customer_replay_and_oracle(db_session):
    a, b, dep, start = await setup_case(db_session)
    w = await window(db_session, dep, start)
    first_gen, _ = await create_generation(db_session, window_id=w.id)
    r1a, made = await calculate_revision(db_session, scope=scope(a, start),
                                        allocation_generation_ids=[first_gen.id])
    r1b, _ = await calculate_revision(db_session, scope=scope(b, start),
                                      allocation_generation_ids=[first_gen.id])
    assert made and r1a.financial_snapshot['allocated_infra_cost'] == '50.000000'
    assert r1b.financial_snapshot['allocated_infra_cost'] == '50.000000'
    original = deepcopy(r1a.financial_snapshot)
    same, made = await calculate_revision(db_session, scope=scope(a, start),
                                          allocation_generation_ids=[first_gen.id])
    assert not made and same.id == r1a.id
    db_session.add(UsageEvent(request_id='late-calculation', customer_id=a, source='synthetic',
        model='model', deployment_id=dep, input_tokens=200, output_tokens=0, cached_input_tokens=0,
        cached_tokens_known=True, duration_ms=1, status='completed',
        request_completed_at=start + timedelta(minutes=2)))
    await db_session.flush()
    with pytest.raises(IncompatibleGenerationError, match='Stale'):
        await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[first_gen.id])
    second_gen, _ = await create_generation(db_session, window_id=w.id)
    r2a, _ = await calculate_revision(db_session, scope=scope(a, start),
                                     allocation_generation_ids=[second_gen.id])
    r2b, _ = await calculate_revision(db_session, scope=scope(b, start),
                                     allocation_generation_ids=[second_gen.id])
    expected, _, _ = allocate('100', [{'customer': str(a), 'input': 300, 'output': 0, 'cached': 0},
        {'customer': str(b), 'input': 100, 'output': 0, 'cached': 0}], 'weighted')
    for row, customer, count in ((r2a, a, 300), (r2b, b, 100)):
        snap = row.financial_snapshot
        expected_revenue = revenue({'input': count, 'output': 0, 'cached': 0}, ('10', '20', '2'))
        expected_cost = expected[str(customer)]
        assert Decimal(snap['revenue']) == expected_revenue
        assert Decimal(snap['allocated_infra_cost']) == expected_cost
        assert Decimal(snap['gross_profit']) == expected_revenue - expected_cost
        margin = ((expected_revenue - expected_cost) / expected_revenue * 100).quantize(
            Decimal('.0001'), rounding=ROUND_HALF_UP)
        assert Decimal(snap['gross_margin_pct']) == margin
        assert row.revision_number == 2 and row.allocation_generation_ids == [str(second_gen.id)]
    assert first_gen.allocated_total + first_gen.unresolved_cost == Decimal(100)
    assert second_gen.allocated_total + second_gen.unresolved_cost == Decimal(100)
    assert r1a.financial_snapshot == original and r1b.financial_snapshot['allocated_infra_cost'] == '50.000000'


@pytest.mark.asyncio
async def test_missing_cost_recovery_and_incompatibility(db_session):
    a, _, dep, start = await setup_case(db_session)
    first, _ = await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[])
    assert first.financial_snapshot['status'] == 'partial_missing_infra_cost'
    assert first.financial_snapshot['allocated_infra_cost'] is None
    assert first.financial_snapshot['gross_profit'] is None
    old = deepcopy(first.financial_snapshot)
    w = await window(db_session, dep, start)
    g, _ = await create_generation(db_session, window_id=w.id)
    recovered, _ = await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[g.id])
    assert recovered.financial_snapshot['status'] == 'complete'
    assert recovered.revision_number == 2 and first.financial_snapshot == old
    with pytest.raises(IncompatibleGenerationError, match='Duplicate generation'):
        await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[g.id, g.id])
    with pytest.raises(IncompatibleGenerationError, match='not found'):
        await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[uuid.uuid4()])
    other = ReconciliationScope(a, start, start + timedelta(hours=1), 'USD', 'other', 'v1')
    with pytest.raises(IncompatibleGenerationError, match='version mismatch'):
        await calculate_revision(db_session, scope=other, allocation_generation_ids=[g.id])
    assert await db_session.scalar(select(func.count()).select_from(ReconciliationRevision)) == 2


@pytest.mark.asyncio
async def test_unknown_cached_and_currency_mismatch(db_session):
    a, _, dep, start = await setup_case(db_session, known=False)
    w = await window(db_session, dep, start)
    g, _ = await create_generation(db_session, window_id=w.id, method=AllocationMethod.TOKEN_PROPORTIONAL)
    revision, _ = await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[g.id])
    assert revision.financial_snapshot['status'] == 'partial_missing_cached_telemetry'
    assert revision.financial_snapshot['cached_telemetry_complete'] is False
    assert revision.financial_snapshot['gross_margin_pct'] is None
    c, _, dep2, start2 = await setup_case(db_session, currency='EUR')
    w2 = await window(db_session, dep2, start2)
    g2, _ = await create_generation(db_session, window_id=w2.id)
    with pytest.raises(CurrencyMismatchError):
        await calculate_revision(db_session, scope=scope(c, start2), allocation_generation_ids=[g2.id])


@pytest.mark.asyncio
async def test_scope_currency_missing_known_window_and_duplicate_window(db_session):
    a, _, dep, start = await setup_case(db_session)
    w = await window(db_session, dep, start)
    first, _ = await create_generation(db_session, window_id=w.id)
    omitted, _ = await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[])
    assert omitted.financial_snapshot['status'] == 'partial_missing_infra_cost'
    assert omitted.financial_snapshot['allocated_infra_cost'] is None
    second, _ = await create_generation(db_session, window_id=w.id, calculation_version='v2')
    with pytest.raises(IncompatibleGenerationError, match='Multiple generations'):
        await calculate_revision(db_session, scope=scope(a, start), allocation_generation_ids=[first.id, second.id])
    eur = ReconciliationScope(a, start, start + timedelta(hours=1), 'EUR', 'v1', 'v1')
    with pytest.raises(CurrencyMismatchError):
        await calculate_revision(db_session, scope=eur, allocation_generation_ids=[first.id])
    outside = ReconciliationScope(a, start + timedelta(minutes=30), start + timedelta(hours=1),
                                  'USD', 'v1', 'v1')
    with pytest.raises(IncompatibleGenerationError, match='outside customer scope'):
        await calculate_revision(db_session, scope=outside, allocation_generation_ids=[first.id])
