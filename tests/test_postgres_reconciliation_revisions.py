import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nvtracker.db.models import Customer, ReconciliationRevision
from nvtracker.reconciliation.revisions import (
    ReconciliationScope,
    create_revision,
    get_latest_revision,
)

URL = os.getenv('NVTRACKER_GENERATION_PG_TEST_URL')
pytestmark = pytest.mark.skipif(not URL, reason='requires dedicated PostgreSQL test database')


@pytest.mark.asyncio
async def test_postgres_revision_concurrency_rollback_and_database_immutability():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    start = datetime(2026, 2, 1, tzinfo=UTC)
    async with factory.begin() as s:
        cust = Customer(name=f'revision-{uuid.uuid4()}')
        s.add(cust)
        await s.flush()
        cid = cust.id
    scope = ReconciliationScope(cid, start, start + timedelta(hours=1), 'USD', 'v1', 'v1')

    async def create(value):
        async with factory.begin() as s:
            row, made = await create_revision(s, scope=scope, financial_evidence={'usage': value},
                financial_snapshot={'revenue': str(value)}, allocation_generation_ids=[])
            return row.id, row.group_id, row.revision_number, made

    one, same = await asyncio.gather(create(100), create(100))
    assert one[0] == same[0] and sorted((one[3], same[3])) == [False, True]
    changed = await asyncio.gather(create(200), create(300))
    assert sorted(row[2] for row in changed) == [2, 3]
    async with factory() as s:
        latest = await get_latest_revision(s, group_id=one[1])
        assert latest.revision_number == 3
        rows = (await s.execute(select(ReconciliationRevision).where(
            ReconciliationRevision.group_id == one[1]).order_by(
            ReconciliationRevision.revision_number))).scalars().all()
        assert rows[0].financial_snapshot == {'revenue': '100'}
        assert rows[1].previous_revision_id == rows[0].id
        assert rows[2].previous_revision_id == rows[1].id
    async with factory() as s:
        tx = await s.begin()
        row, made = await create_revision(s, scope=scope, financial_evidence={'usage': 400},
            financial_snapshot={'revenue': '400'}, allocation_generation_ids=[])
        assert made and row.revision_number == 4
        await tx.rollback()
    async with factory() as s:
        assert (await get_latest_revision(s, group_id=one[1])).revision_number == 3
    for sql, params in [
        ('UPDATE reconciliation_revisions SET financial_snapshot = CAST(:v AS json) WHERE id = :id',
         {'id': one[0], 'v': '{"revenue":"999"}'}),
        ('DELETE FROM reconciliation_revisions WHERE id = :id', {'id': one[0]}),
        ('UPDATE reconciliation_groups SET currency = :v WHERE id = :id', {'id': one[1], 'v': 'EUR'}),
        ('DELETE FROM reconciliation_groups WHERE id = :id', {'id': one[1]}),
    ]:
        async with factory() as s:
            with pytest.raises(DBAPIError, match='reconciliation revision evidence is immutable'):
                await s.execute(text(sql), params)
            await s.rollback()
    await engine.dispose()
