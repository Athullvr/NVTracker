import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from nvtracker.allocation.generations import create_generation
from nvtracker.db.models import Customer, InfrastructureCostWindow, MarginReconciliation
from nvtracker.reconciliation.revisions import (
    ReconciliationScope,
    create_revision,
    get_latest_revision,
    get_revision,
)


@pytest.mark.asyncio
async def test_revision_chain_and_preservation(db_session):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    cust = Customer(name='revision-test')
    window = InfrastructureCostWindow(source='synthetic', deployment_id=str(uuid.uuid4()),
        window_start=start, window_end=start + timedelta(hours=1), total_gpu_cost=Decimal(5), currency='USD')
    db_session.add_all([cust, window])
    await db_session.flush()
    legacy = MarginReconciliation(customer_id=cust.id, period_start=start,
        period_end=start + timedelta(hours=1), revenue=Decimal(10), allocated_infra_cost=Decimal(5),
        gross_profit=Decimal(5), gross_margin_pct=Decimal(50), currency='USD',
        allocation_calculation_version='v1', pricing_policy_version='v1', status='complete',
        snapshot_json={'legacy': 'preserve'})
    db_session.add(legacy)
    await db_session.flush()
    generation, _ = await create_generation(db_session, window_id=window.id)
    scope = ReconciliationScope(cust.id, start, start + timedelta(hours=1), 'USD', 'v1', 'v1')
    snapshot = {'revenue': '10.000000', 'tokens': {'input': 100}}
    evidence = {'usage': [{'request': 'x', 'quantity': 100}]}
    first, made = await create_revision(db_session, scope=scope, financial_evidence=evidence,
        financial_snapshot=snapshot, allocation_generation_ids=[generation.id])
    assert made and first.revision_number == 1 and first.previous_revision_id is None
    snapshot['tokens']['input'] = 999
    assert first.financial_snapshot['tokens']['input'] == 100
    same, made = await create_revision(db_session, scope=scope, financial_evidence=evidence,
        financial_snapshot={'tokens': {'input': 100}, 'revenue': '10.000000'},
        allocation_generation_ids=[generation.id])
    assert not made and same.id == first.id
    second, made = await create_revision(db_session, scope=scope,
        financial_evidence={'usage': [{'request': 'x', 'quantity': 200}]},
        financial_snapshot={'revenue': '20.000000'}, allocation_generation_ids=[generation.id])
    assert made and second.revision_number == 2 and second.previous_revision_id == first.id
    assert (await get_revision(db_session, group_id=first.group_id, revision_number=1)).id == first.id
    assert (await get_latest_revision(db_session, group_id=first.group_id)).id == second.id
    reverted, made = await create_revision(db_session, scope=scope, financial_evidence=evidence,
        financial_snapshot={'tokens': {'input': 100}, 'revenue': '10.000000'},
        allocation_generation_ids=[generation.id])
    assert made and reverted.revision_number == 3 and reverted.previous_revision_id == second.id
    assert reverted.evidence_fingerprint == first.evidence_fingerprint
    assert legacy.snapshot_json == {'legacy': 'preserve'} and legacy.revenue == Decimal(10)
    with pytest.raises(ValueError, match='reference not found'):
        await create_revision(db_session, scope=scope, financial_evidence={},
            financial_snapshot={}, allocation_generation_ids=[uuid.uuid4()])
    with pytest.raises(ValueError, match='Evidence must contain'):
        await create_revision(db_session, scope=scope, financial_evidence={'dollars': 1.2},
            financial_snapshot={}, allocation_generation_ids=[])


@pytest.mark.asyncio
async def test_orm_mutation_rejected(db_session):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    c = Customer(name='append-only')
    db_session.add(c)
    await db_session.flush()
    scope = ReconciliationScope(c.id, start, start + timedelta(hours=1), 'USD', 'v1', 'v1')
    row, _ = await create_revision(db_session, scope=scope, financial_evidence={},
                                   financial_snapshot={'a': 1}, allocation_generation_ids=[])
    with pytest.raises(ValueError, match='append-only'):
        async with db_session.begin_nested():
            row.financial_snapshot = {'a': 2}
            await db_session.flush()
