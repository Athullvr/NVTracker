"""Coarse database-wide financial writer coordination.

All cooperating PostgreSQL paths must acquire this before financial row locks.
SQLite has no cross-process advisory lock and provides no equivalent guarantee.
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Two int32 keys reserve a stable application-specific advisory-lock namespace.
FINANCIAL_LOCK_NAMESPACE = 0x4E5654
FINANCIAL_LOCK_RESOURCE = 1


async def acquire_financial_lock(db: AsyncSession) -> None:
    """Hold the global transaction-scoped lock until the caller commits or rolls back."""
    if db.get_bind().dialect.name == 'postgresql':
        level = await db.scalar(text('SHOW transaction_isolation'))
        if level != 'read committed':
            raise RuntimeError('Financial coordination requires PostgreSQL READ COMMITTED')
        await db.execute(text('SELECT pg_advisory_xact_lock(:namespace, :resource)'), {
            'namespace': FINANCIAL_LOCK_NAMESPACE, 'resource': FINANCIAL_LOCK_RESOURCE})
