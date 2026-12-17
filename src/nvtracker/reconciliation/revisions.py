"""Internal revision persistence. No activation, reconciliation or billing behavior."""
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.db.models import AllocationGeneration, ReconciliationGroup, ReconciliationRevision
from nvtracker.financial.coordination import acquire_financial_lock


@dataclass(frozen=True)
class ReconciliationScope:
    customer_id: uuid.UUID
    period_start: datetime
    period_end: datetime
    currency: str
    allocation_calculation_version: str
    pricing_policy_version: str


def _canonical_object(value: dict[str, object]) -> dict[str, object]:
    """Copy JSON input; prohibit float/NaN to keep caller's financial evidence exact."""
    def validate(item):
        if item is None or type(item) in (str, int, bool):
            return
        if isinstance(item, list):
            for child in item:
                validate(child)
            return
        if isinstance(item, dict) and all(type(key) is str for key in item):
            for child in item.values():
                validate(child)
            return
        raise ValueError('Evidence must contain only JSON objects, arrays, strings, integers, booleans or null')

    if not isinstance(value, dict):
        raise TypeError('Evidence and snapshot must be JSON objects')
    validate(value)
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


def _scope_values(scope: ReconciliationScope):
    if scope.period_start.tzinfo is None or scope.period_end.tzinfo is None:
        raise ValueError('Reconciliation period must be timezone-aware')
    start, end = scope.period_start.astimezone(UTC), scope.period_end.astimezone(UTC)
    if end <= start:
        raise ValueError('Reconciliation period must be nonempty')
    if (not scope.currency or len(scope.currency) > 8 or not scope.allocation_calculation_version
            or len(scope.allocation_calculation_version) > 32 or not scope.pricing_policy_version
            or len(scope.pricing_policy_version) > 32):
        raise ValueError('Invalid reconciliation scope')
    return {'customer_id': scope.customer_id, 'period_start': start, 'period_end': end,
            'currency': scope.currency, 'allocation_calculation_version': scope.allocation_calculation_version,
            'pricing_policy_version': scope.pricing_policy_version}


async def get_revision(db: AsyncSession, *, group_id: uuid.UUID, revision_number: int):
    return await db.scalar(select(ReconciliationRevision).where(
        ReconciliationRevision.group_id == group_id,
        ReconciliationRevision.revision_number == revision_number))


async def get_latest_revision(db: AsyncSession, *, group_id: uuid.UUID):
    """Latest persisted is not active or billing-eligible."""
    return await db.scalar(select(ReconciliationRevision).where(
        ReconciliationRevision.group_id == group_id).order_by(
        ReconciliationRevision.revision_number.desc()).limit(1))


async def create_revision(db: AsyncSession, *, scope: ReconciliationScope,
                          financial_evidence: dict[str, object],
                          financial_snapshot: dict[str, object],
                          allocation_generation_ids: list[uuid.UUID]):
    """Append supplied evidence if changed. Caller owns transaction and validation.

    No live usage is read. Inputs do not assert financial correctness, source coverage,
    activation, or billing eligibility. Repeating *latest* evidence is idempotent.
    """
    if not db.in_transaction():
        raise RuntimeError('Caller must begin a transaction before persisting a revision')
    values = _scope_values(scope)
    evidence, snapshot = _canonical_object(financial_evidence), _canonical_object(financial_snapshot)
    if any(not isinstance(item, uuid.UUID) for item in allocation_generation_ids):
        raise ValueError('Allocation generation references must be UUIDs')
    refs = sorted(str(item) for item in allocation_generation_ids)
    if len(refs) != len(set(refs)):
        raise ValueError('Duplicate allocation generation reference')
    encoded = json.dumps({'schema': 1, 'evidence': evidence, 'snapshot': snapshot, 'generations': refs},
                         sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    await acquire_financial_lock(db)
    if refs:
        ids = set((await db.execute(select(AllocationGeneration.id).where(
            AllocationGeneration.id.in_(allocation_generation_ids)))).scalars().all())
        if ids != set(allocation_generation_ids):
            raise ValueError('Allocation generation reference not found')
    group = await db.scalar(select(ReconciliationGroup).filter_by(**values).with_for_update())
    if group is None:
        group = ReconciliationGroup(**values)
        db.add(group)
        await db.flush()
    latest = await get_latest_revision(db, group_id=group.id)
    if latest is not None and latest.evidence_fingerprint == digest:
        return latest, False
    row = ReconciliationRevision(group_id=group.id,
        revision_number=latest.revision_number + 1 if latest else 1,
        previous_revision_id=latest.id if latest else None, evidence_fingerprint=digest,
        financial_evidence=evidence, financial_snapshot=snapshot, allocation_generation_ids=refs)
    db.add(row)
    await db.flush()
    return row, True
