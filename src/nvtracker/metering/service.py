import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.db.models import UsageEvent


async def record_usage_event(
    db: AsyncSession,
    *,
    request_id: str,
    customer_id: uuid.UUID,
    api_key_id: uuid.UUID,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int,
    cached_tokens_known: bool = False,
    duration_ms: int,
    status: str = "completed",
) -> UsageEvent:
    """Persist a usage event idempotently by request_id."""
    event = UsageEvent(
        request_id=request_id,
        customer_id=customer_id,
        api_key_id=api_key_id,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached_input_tokens,
        cached_tokens_known=cached_tokens_known,
        duration_ms=duration_ms,
        status=status,
    )
    db.add(event)
    try:
        await db.commit()
        await db.refresh(event)
        return event
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(UsageEvent).where(UsageEvent.request_id == request_id))
        if existing is not None:
            if existing.customer_id != customer_id:
                raise ValueError("request_id already used by another customer")
            return existing
        raise
