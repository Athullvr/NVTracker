"""Populate and compare a dedicated PostgreSQL legacy migration fixture."""
import asyncio
import hashlib
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nvtracker.db.models import (
    CostAllocation,
    Customer,
    IdentityMapping,
    InfrastructureCostWindow,
    MarginReconciliation,
    PricingPolicy,
    StripeCustomerMapping,
    StripeMeterMapping,
    StripeUsageExport,
    UsageEvent,
)

MODELS = (Customer, IdentityMapping, UsageEvent, InfrastructureCostWindow, CostAllocation,
          PricingPolicy, MarginReconciliation, StripeCustomerMapping, StripeMeterMapping,
          StripeUsageExport)
BASELINE = Path('/tmp/nvtracker_5b2b_legacy_before.json')


async def main():
    url = os.environ['DATABASE_URL']
    if url.rsplit('/', 1)[-1] != 'nvtracker_5b2b_legacy':
        raise ValueError('Only dedicated nvtracker_5b2b_legacy test database is permitted')
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    if sys.argv[1] == 'seed':
        async with factory.begin() as s:
            version = await s.scalar(text('SELECT version_num FROM alembic_version'))
            if version != '0008_phase3c1h_cached_tokens_known':
                raise ValueError('Expected pristine 0008 database')
            if await s.scalar(select(Customer.id).limit(1)) is not None:
                raise ValueError('Expected empty dedicated test database')
            start = datetime(2026, 1, 1, tzinfo=UTC)
            customer = Customer(id=uuid.uuid4(), name='synthetic legacy')
            window = InfrastructureCostWindow(id=uuid.uuid4(), source='synthetic',
                deployment_id='migration-fixture', window_start=start,
                window_end=start + timedelta(hours=1), total_gpu_cost=Decimal(100), currency='USD')
            s.add_all([customer, window])
            await s.flush()
            usage = UsageEvent(id=uuid.uuid4(), request_id='legacy-request', customer_id=customer.id,
                source='synthetic', model='fixture', deployment_id=window.deployment_id,
                input_tokens=1000, output_tokens=500, cached_input_tokens=200,
                cached_tokens_known=True, request_completed_at=start, duration_ms=1, status='completed')
            allocation = CostAllocation(id=uuid.uuid4(), customer_id=customer.id,
                infrastructure_cost_window_id=window.id, allocation_method='TOKEN_PROPORTIONAL',
                workload_weight=Decimal(1), allocated_cost=Decimal(100), currency='USD',
                calculation_version='v1')
            policy = PricingPolicy(id=uuid.uuid4(), customer_id=customer.id, model=None,
                input_price_per_1m=Decimal(10), output_price_per_1m=Decimal(20),
                cached_price_per_1m=Decimal(2), currency='USD', effective_start=start, version='v1')
            rec = MarginReconciliation(id=uuid.uuid4(), customer_id=customer.id,
                period_start=start, period_end=start + timedelta(hours=1), revenue=Decimal('0.0184'),
                allocated_infra_cost=Decimal(100), gross_profit=Decimal('-99.9816'),
                gross_margin_pct=Decimal('-543378.2609'), currency='USD',
                allocation_calculation_version='v1', pricing_policy_version='v1', status='complete',
                snapshot_json={'usage_event_ids': [str(usage.id)], 'cost_allocation_ids': [str(allocation.id)],
                    'total_prompt_tokens': 1000, 'total_output_tokens': 500,
                    'known_cached_tokens': 200, 'cached_telemetry_complete': True})
            s.add_all([usage, allocation, policy, rec, IdentityMapping(customer_id=customer.id,
                source='synthetic', external_identity_type='team', external_identity_value='fixture'),
                StripeCustomerMapping(customer_id=customer.id, stripe_customer_id='cus_fixture'),
                StripeMeterMapping(dimension='input_tokens', stripe_meter_id='m_fixture',
                    stripe_meter_event_name='e_fixture', stripe_price_id='p_fixture', currency='USD',
                    pricing_policy_version='v1')])
            await s.flush()
            s.add(StripeUsageExport(reconciliation_id=rec.id, customer_id=customer.id,
                stripe_customer_id='cus_fixture', dimension='input_tokens', meter_event_name='e_fixture',
                identifier='synthetic-export', quantity=800, usage_timestamp=start, status='accepted'))
    async with factory() as s:
        rows = {}
        for model in MODELS:
            objects = (await s.execute(select(model).order_by(model.id))).scalars().all()
            rows[model.__tablename__] = [{c.name: getattr(obj, c.key) for c in model.__table__.columns}
                                         for obj in objects]
        serialized = json.dumps(rows, sort_keys=True, default=str, separators=(',', ':'))
        digest = hashlib.sha256(serialized.encode()).hexdigest()
        if sys.argv[1] == 'seed':
            BASELINE.write_text(serialized)
        elif sys.argv[1] == 'verify':
            assert BASELINE.read_text() == serialized
            print('legacy evidence SHA256:', digest, 'tables:', len(rows), 'unchanged')
        else:
            raise ValueError('expected seed or verify')
    await engine.dispose()


if __name__ == '__main__':
    asyncio.run(main())
