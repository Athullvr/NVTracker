"""Runs only against the explicitly named, isolated 5B.2A database."""
import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nvtracker.allocation.generations import create_generation
from nvtracker.db.models import (
    AllocationGeneration,
    Customer,
    GenerationAllocation,
    InfrastructureCostWindow,
    UsageEvent,
)

PG_URL = os.getenv('NVTRACKER_GENERATION_PG_TEST_URL')
pytestmark = pytest.mark.skipif(not PG_URL, reason='requires dedicated generation test database')


def event(customer, deployment, token_count):
    return UsageEvent(request_id=str(uuid.uuid4()), customer_id=customer, source='synthetic',
        model='synthetic', deployment_id=deployment, input_tokens=token_count, output_tokens=0,
        cached_input_tokens=0, cached_tokens_known=True, status='completed', duration_ms=1,
        request_completed_at=datetime(2026, 1, 1, 0, 5, tzinfo=UTC))


@pytest.mark.asyncio
async def test_concurrency_and_caller_rollback():
    engine = create_async_engine(PG_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    deployment = str(uuid.uuid4())
    async with factory.begin() as s:
        a, b = Customer(name='generation-a'), Customer(name='generation-b')
        w = InfrastructureCostWindow(source='synthetic', deployment_id=deployment,
            window_start=datetime(2026, 1, 1, tzinfo=UTC),
            window_end=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=1),
            total_gpu_cost=Decimal(100), currency='USD')
        s.add_all([a, b, w])
        await s.flush()
        aid, bid, wid = a.id, b.id, w.id
        s.add_all([event(aid, deployment, 100), event(bid, deployment, 100)])

    async def run():
        async with factory.begin() as session:
            g, created = await create_generation(session, window_id=wid)
            return g.id, g.generation_number, created

    results = await asyncio.gather(run(), run())
    assert results[0][0] == results[1][0]
    assert sorted(r[2] for r in results) == [False, True]
    async with factory() as first, factory() as second:
        async with first.begin():
            g, made = await create_generation(first, window_id=wid)
            assert not made and g.generation_number == 1
            first.add(event(aid, deployment, 200))
            await first.flush()
            task = asyncio.create_task(create_in_second(second, wid))
            await asyncio.sleep(.05)
            assert not task.done()
        g2id, number = await task
        assert number == 2
    async with factory() as s:
        g1, g2 = (await s.execute(select(AllocationGeneration).where(
            AllocationGeneration.infrastructure_cost_window_id == wid).order_by(
            AllocationGeneration.generation_number))).scalars().all()
        assert g2.id == g2id and g2.previous_generation_id == g1.id
        rows = (await s.execute(select(GenerationAllocation).where(
            GenerationAllocation.generation_id == g2id))).scalars().all()
        assert {r.customer_id: r.allocated_cost for r in rows} == {aid: Decimal(75), bid: Decimal(25)}
        assert g1.allocated_total + g1.unresolved_cost == g2.allocated_total + g2.unresolved_cost == 100
    async with factory() as s:
        try:
            async with s.begin():
                s.add(event(bid, deployment, 100))
                await s.flush()
                g3, _ = await create_generation(s, window_id=wid)
                assert g3.generation_number == 3
                raise RuntimeError('simulate caller rollback')
        except RuntimeError:
            pass
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(AllocationGeneration).where(
            AllocationGeneration.infrastructure_cost_window_id == wid)) == 2
        assert await s.scalar(select(func.count()).select_from(GenerationAllocation).join(
            AllocationGeneration, GenerationAllocation.generation_id == AllocationGeneration.id).where(
            AllocationGeneration.infrastructure_cost_window_id == wid)) == 4
    await engine.dispose()


async def create_in_second(session, wid):
    async with session.begin():
        g, made = await create_generation(session, window_id=wid)
        assert made
        return g.id, g.generation_number


@pytest.mark.asyncio
async def test_generation_database_rejects_direct_mutations():
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    engine = create_async_engine(PG_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    deployment = str(uuid.uuid4())
    async with factory.begin() as s:
        cust = Customer(name='immutable-fixture')
        w = InfrastructureCostWindow(source='synthetic', deployment_id=deployment,
            window_start=datetime(2026, 1, 1, tzinfo=UTC),
            window_end=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=1),
            total_gpu_cost=Decimal(100), currency='USD')
        s.add_all([cust, w])
        await s.flush()
        s.add(event(cust.id, deployment, 100))
        await s.flush()
        generation, _ = await create_generation(s, window_id=w.id)
        gid = generation.id
        share = await s.scalar(select(GenerationAllocation).where(
            GenerationAllocation.generation_id == gid))
        sid = share.id
    statements = [
        ('UPDATE allocation_generations SET status = :v WHERE id = :id', {'id': gid, 'v': 'changed'}),
        ("UPDATE allocation_generations SET evidence_json = CAST(:payload AS json) WHERE id = :id",
         {'id': gid, 'payload': '{\"changed\":true}'}),
        ('DELETE FROM allocation_generations WHERE id = :id', {'id': gid}),
        ('UPDATE generation_allocations SET allocated_cost = 0 WHERE id = :id', {'id': sid}),
        ('DELETE FROM generation_allocations WHERE id = :id', {'id': sid}),
    ]
    for sql, params in statements:
        async with factory() as session:
            with pytest.raises(DBAPIError, match='allocation generation evidence is immutable'):
                await session.execute(text(sql), params)
            await session.rollback()
    async with factory() as s:
        generation = await s.get(AllocationGeneration, gid)
        share = await s.get(GenerationAllocation, sid)
        assert generation.status == 'allocated'
        assert share.allocated_cost == Decimal(100)
    await engine.dispose()
