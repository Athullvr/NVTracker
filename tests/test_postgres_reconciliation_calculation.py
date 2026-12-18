import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nvtracker.allocation.generations import create_generation
from nvtracker.db.models import (
    Customer,
    InfrastructureCostWindow,
    PricingPolicy,
    ReconciliationGroup,
    ReconciliationRevision,
    UsageEvent,
)
from nvtracker.reconciliation.calculation import calculate_revision
from nvtracker.reconciliation.revisions import ReconciliationScope

URL = os.getenv('NVTRACKER_GENERATION_PG_TEST_URL')
pytestmark = pytest.mark.skipif(not URL, reason='requires dedicated PostgreSQL test database')


@pytest.mark.asyncio
async def test_postgres_calculation_rollback_and_persist():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    tag = uuid.uuid4().hex
    async with factory.begin() as db:
        customer = Customer(name=tag)
        win = InfrastructureCostWindow(source='synthetic', deployment_id=tag, window_start=start,
            window_end=start + timedelta(hours=1), total_gpu_cost=Decimal(100), currency='USD')
        db.add_all([customer, win])
        await db.flush()
        cid, wid = customer.id, win.id
        db.add(UsageEvent(request_id=tag, customer_id=cid, source='synthetic', model='model',
            deployment_id=tag, input_tokens=100, output_tokens=0, cached_input_tokens=0,
            cached_tokens_known=True, duration_ms=1, status='completed', request_completed_at=start))
        db.add(PricingPolicy(customer_id=cid, input_price_per_1m=Decimal(10),
            output_price_per_1m=Decimal(20), cached_price_per_1m=Decimal(2),
            currency='USD', effective_start=start, version='v1'))
    wanted = ReconciliationScope(cid, start, start + timedelta(hours=1), 'USD', 'v1', 'v1')
    async with factory() as db:
        tx = await db.begin()
        gen, _ = await create_generation(db, window_id=wid)
        rev, _ = await calculate_revision(db, scope=wanted, allocation_generation_ids=[gen.id])
        rid = rev.id
        await tx.rollback()
    async with factory() as db:
        assert await db.get(ReconciliationRevision, rid) is None
        assert await db.scalar(select(func.count()).select_from(ReconciliationGroup).where(
            ReconciliationGroup.customer_id == cid)) == 0
    async with factory.begin() as db:
        gen, _ = await create_generation(db, window_id=wid)
        rev, created = await calculate_revision(db, scope=wanted, allocation_generation_ids=[gen.id])
        assert created and rev.financial_snapshot['allocated_infra_cost'] == '100.000000'
        assert rev.financial_snapshot['revenue'] == '0.001000'
        rid = rev.id
    async with factory() as db:
        assert (await db.get(ReconciliationRevision, rid)).financial_snapshot['status'] == 'complete'
    await engine.dispose()
