import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from benchmarks.nvbench.oracle.reference import allocate as oracle_allocate
from nvtracker.allocation.generations import create_generation
from nvtracker.allocation.service import AllocationMethod
from nvtracker.db.models import (
    AllocationGeneration,
    Customer,
    GenerationAllocation,
    InfrastructureCostWindow,
    UsageEvent,
)


async def seed(db, *, amount='100', known=True):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    a, b = Customer(name='a'), Customer(name='b')
    win = InfrastructureCostWindow(source='synthetic', deployment_id=str(uuid.uuid4()),
        window_start=start, window_end=start + timedelta(hours=1),
        total_gpu_cost=Decimal(amount), currency='USD')
    db.add_all([a, b, win])
    await db.flush()
    for cid, rid in ((a.id, 'a'), (b.id, 'b')):
        db.add(UsageEvent(request_id=str(uuid.uuid4()) + rid, customer_id=cid, source='synthetic',
            deployment_id=win.deployment_id, model='synthetic', input_tokens=100, output_tokens=0,
            cached_input_tokens=0, cached_tokens_known=known, status='completed', duration_ms=1,
            request_completed_at=start + timedelta(minutes=1)))
    await db.flush()
    return a.id, b.id, win.id, start


async def shares(db, generation):
    rows = (await db.execute(select(GenerationAllocation).where(
        GenerationAllocation.generation_id == generation.id))).scalars().all()
    return {row.customer_id: row.allocated_cost for row in rows}


@pytest.mark.asyncio
async def test_shared_reallocation_idempotency_and_oracle(db_session):
    a, b, wid, start = await seed(db_session)
    first, made = await create_generation(db_session, window_id=wid)
    assert made and first.generation_number == 1
    assert await shares(db_session, first) == {a: Decimal(50), b: Decimal(50)}
    again, made = await create_generation(db_session, window_id=wid)
    assert not made and again.id == first.id
    win = await db_session.get(InfrastructureCostWindow, wid)
    db_session.add(UsageEvent(request_id='late', customer_id=a, source='synthetic',
        deployment_id=win.deployment_id, model='synthetic', input_tokens=200, output_tokens=0,
        cached_input_tokens=0, cached_tokens_known=True, status='completed', duration_ms=1,
        request_completed_at=start + timedelta(minutes=2)))
    await db_session.flush()
    second, made = await create_generation(db_session, window_id=wid)
    actual = await shares(db_session, second)
    expected, _, _ = oracle_allocate('100', [
        {'customer': str(a), 'input': 300, 'output': 0, 'cached': 0},
        {'customer': str(b), 'input': 100, 'output': 0, 'cached': 0}], 'weighted')
    assert made and second.generation_number == 2 and second.previous_generation_id == first.id
    assert {str(k): v for k, v in actual.items()} == expected
    assert actual == {a: Decimal(75), b: Decimal(25)}
    assert await shares(db_session, first) == {a: Decimal(50), b: Decimal(50)}
    assert first.allocated_total + first.unresolved_cost == Decimal(100)
    assert second.allocated_total + second.unresolved_cost == Decimal(100)
    assert await db_session.scalar(select(func.count()).select_from(AllocationGeneration)) == 2


@pytest.mark.asyncio
async def test_unknown_cache_empty_zero_and_rounding(db_session):
    _, _, wid, _ = await seed(db_session, known=False)
    g, _ = await create_generation(db_session, window_id=wid)
    assert g.status == 'unallocated_missing_cached_telemetry' and g.unresolved_cost == 100
    start = datetime(2026, 1, 1, tzinfo=UTC)
    empty = InfrastructureCostWindow(source='s', deployment_id='empty', window_start=start,
        window_end=start + timedelta(hours=1), total_gpu_cost=Decimal(1), currency='USD')
    db_session.add(empty)
    await db_session.flush()
    g, _ = await create_generation(db_session, window_id=empty.id)
    assert g.status == 'unallocated_no_usage' and g.unresolved_cost == 1
    a, b, zero_id, _ = await seed(db_session, amount='0')
    g, _ = await create_generation(db_session, window_id=zero_id, method=AllocationMethod.TOKEN_PROPORTIONAL)
    assert await shares(db_session, g) == {a: Decimal(0), b: Decimal(0)}
    assert g.allocated_total + g.unresolved_cost == 0
    a, b, rounding_id, _ = await seed(db_session, amount='1.000001')
    g, _ = await create_generation(db_session, window_id=rounding_id)
    actual = await shares(db_session, g)
    assert sum(actual.values()) == Decimal('1.000001')
    assert actual[max((a, b), key=str)] == Decimal('0.500000')


@pytest.mark.asyncio
async def test_generation_orm_updates_are_rejected(db_session):
    _, _, wid, _ = await seed(db_session)
    g, _ = await create_generation(db_session, window_id=wid)
    with pytest.raises(ValueError, match='append-only'):
        async with db_session.begin_nested():
            g.status = 'changed'
            await db_session.flush()
