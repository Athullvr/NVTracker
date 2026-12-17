"""Financial transaction coordination against an explicitly dedicated test database."""
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nvtracker.allocation.generations import create_generation, validate_generation_evidence
from nvtracker.db.models import Customer, IdentityMapping, InfrastructureCostWindow
from nvtracker.financial.coordination import (
    FINANCIAL_LOCK_NAMESPACE,
    FINANCIAL_LOCK_RESOURCE,
    acquire_financial_lock,
)
from nvtracker.integrations.schemas import CanonicalInfrastructureCostWindow, CanonicalUsageEvent
from nvtracker.integrations.service import ingest_infrastructure_cost_window, ingest_usage_event
from nvtracker.reconciliation.service import create_pricing_policy

URL = os.getenv('NVTRACKER_GENERATION_PG_TEST_URL')
pytestmark = pytest.mark.skipif(not URL, reason='requires dedicated PostgreSQL test database')


async def can_acquire(db):
    return await db.scalar(text('SELECT pg_try_advisory_xact_lock(:a, :b)'),
        {'a': FINANCIAL_LOCK_NAMESPACE, 'b': FINANCIAL_LOCK_RESOURCE})


@pytest.mark.asyncio
async def test_writers_and_generation_hold_same_transaction_lock():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex
    now = datetime(2026, 1, 1, tzinfo=UTC)
    async with factory.begin() as s:
        customer = Customer(name='coordinator-test')
        s.add(customer)
        await s.flush()
        cid = customer.id
        s.add(IdentityMapping(customer_id=cid, source='coord-test', external_identity_type='team_id',
                              external_identity_value=tag))
        window = InfrastructureCostWindow(source='coord-test', deployment_id=tag,
            window_start=now, window_end=now + timedelta(hours=1), total_gpu_cost=Decimal(10),
            currency='USD')
        s.add(window)
        await s.flush()
        wid = window.id

    async def check_lock(operation):
        async with factory() as writer, factory() as rival:
            async with writer.begin():
                await operation(writer)
                assert not await can_acquire(rival)
                await rival.rollback()
            assert await can_acquire(rival)
            await rival.rollback()

    usage = CanonicalUsageEvent(request_id=tag, source='coord-test', external_customer_id=tag,
        model='model', deployment_id=tag, prompt_tokens=100, completion_tokens=1, cached_tokens=0,
        latency_ms=1, request_completed_at=now)
    await check_lock(lambda s: ingest_usage_event(s, usage, commit=False))
    async with factory() as s:
        record, made = await ingest_usage_event(s, usage)
        assert not made and record.request_id == tag
    async with factory.begin() as s:
        with pytest.raises(ValueError, match='Conflicting usage'):
            await ingest_usage_event(s, usage.model_copy(update={'completion_tokens': 999}), commit=False)
        async with factory() as rival:
            assert not await can_acquire(rival)
            await rival.rollback()
    cost = CanonicalInfrastructureCostWindow(source='coord-test', deployment_id=tag + '-other',
        window_start=now, window_end=now + timedelta(hours=1), total_gpu_cost=Decimal(2))
    await check_lock(lambda s: ingest_infrastructure_cost_window(s, cost, commit=False))
    await check_lock(lambda s: create_pricing_policy(s, customer_id=cid, model='model',
        input_price_per_1m=Decimal(1), output_price_per_1m=Decimal(2),
        cached_price_per_1m=Decimal(1), currency='USD', effective_start=now,
        effective_end=None, version=tag, commit=False))
    await check_lock(lambda s: create_generation(s, window_id=wid))
    async with factory() as writer, factory() as rival:
        await acquire_financial_lock(writer)
        assert not await can_acquire(rival)
        await rival.rollback()
        await writer.rollback()
        assert await can_acquire(rival)
        await rival.rollback()
    async with factory() as s:
        assert (await s.execute(select(Customer).where(Customer.id == cid))).scalar_one().id == cid
    await engine.dispose()


@pytest.mark.asyncio
async def test_generation_snapshot_excludes_blocked_ingestion_until_commit():
    import asyncio

    from nvtracker.db.models import AllocationGeneration, GenerationAllocation

    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex
    now = datetime(2026, 1, 1, tzinfo=UTC)
    async with factory.begin() as s:
        c = Customer(name='blocked-writer')
        w = InfrastructureCostWindow(source='coord-test', deployment_id=tag, window_start=now,
            window_end=now + timedelta(hours=1), total_gpu_cost=Decimal(10), currency='USD')
        s.add_all([c, w])
        await s.flush()
        cid, wid = c.id, w.id
        s.add(IdentityMapping(customer_id=cid, source='coord-test', external_identity_type='team_id',
                              external_identity_value=tag))
    payload = CanonicalUsageEvent(request_id=tag, source='coord-test', external_customer_id=tag,
        model='model', deployment_id=tag, prompt_tokens=100, completion_tokens=1, cached_tokens=0,
        latency_ms=1, request_completed_at=now)
    ready = asyncio.Event()
    pid_future = asyncio.get_running_loop().create_future()

    async def delayed_ingest():
        async with factory() as s:
            pid_future.set_result(await s.scalar(text('SELECT pg_backend_pid()')))
            ready.set()
            return await ingest_usage_event(s, payload)

    async with factory() as owner, factory() as observer:
        async with owner.begin():
            before, _ = await create_generation(owner, window_id=wid)
            assert before.status == 'unallocated_no_usage'
            task = asyncio.create_task(delayed_ingest())
            await ready.wait()
            pid = await pid_future

            async def wait_until_blocked():
                while not await observer.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid=:pid "
                    "AND locktype='advisory' AND NOT granted)"), {'pid': pid}):
                    await asyncio.sleep(.005)

            await asyncio.wait_for(wait_until_blocked(), timeout=5)
            assert not task.done()
        _, made = await asyncio.wait_for(task, timeout=5)
        assert made
    async with factory.begin() as s:
        assert not await validate_generation_evidence(s, before.id)
        after, made = await create_generation(s, window_id=wid)
        assert await validate_generation_evidence(s, after.id)
        assert made and after.generation_number == 2
        assert after.allocated_total == Decimal(10)
        assert before.id != after.id
        assert await s.scalar(select(AllocationGeneration.id).where(
            AllocationGeneration.id == before.id)) is not None
        assert await s.scalar(select(GenerationAllocation.customer_id).where(
            GenerationAllocation.generation_id == after.id)) == cid
    await engine.dispose()


@pytest.mark.asyncio
async def test_export_reservation_survives_submission_failure():
    from nvtracker.billing.service import execute_reconciliation_export
    from nvtracker.db.models import (
        MarginReconciliation,
        StripeCustomerMapping,
        StripeMeterMapping,
        StripeUsageExport,
    )

    class CrashingClient:
        def create_meter_event(self, **kwargs):
            raise RuntimeError('simulated process failure after reservation')

    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex
    now = datetime.now(UTC)
    async with factory.begin() as s:
        customer = Customer(name='billing-reservation-test')
        s.add(customer)
        await s.flush()
        s.add(StripeCustomerMapping(customer_id=customer.id, stripe_customer_id=f'cus_{tag}'))
        for dimension in ('input_tokens', 'output_tokens', 'cached_tokens'):
            s.add(StripeMeterMapping(dimension=dimension, stripe_meter_id=f'm_{tag}_{dimension}',
                stripe_meter_event_name=f'e_{tag}_{dimension}', stripe_price_id=f'p_{tag}_{dimension}',
                currency='USD', pricing_policy_version=tag))
        rec = MarginReconciliation(customer_id=customer.id, period_start=now - timedelta(hours=1),
            period_end=now, revenue=Decimal(1), allocated_infra_cost=Decimal(0),
            gross_profit=Decimal(1), gross_margin_pct=Decimal(100), currency='USD',
            allocation_calculation_version='v1', pricing_policy_version=tag, status='complete',
            snapshot_json={'cached_telemetry_complete': True, 'total_prompt_tokens': 100,
                           'total_output_tokens': 10, 'known_cached_tokens': 20})
        s.add(rec)
        await s.flush()
        rid = rec.id
    async with factory() as s:
        with pytest.raises(RuntimeError, match='simulated process failure'):
            await execute_reconciliation_export(s, reconciliation_id=rid, stripe_client=CrashingClient())
    async with factory() as s:
        rows = (await s.execute(select(StripeUsageExport).where(
            StripeUsageExport.reconciliation_id == rid))).scalars().all()
        assert len(rows) == 3
        assert {row.status for row in rows} == {'pending'}
        identifiers = {row.identifier for row in rows}
        existing = await execute_reconciliation_export(s, reconciliation_id=rid,
                                                        stripe_client=CrashingClient())
        assert {row.identifier for row in existing} == identifiers
    await engine.dispose()
