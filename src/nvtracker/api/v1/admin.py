import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.auth.dependencies import require_admin
from nvtracker.auth.service import create_api_key, create_customer
from nvtracker.db.models import Customer, UsageEvent
from nvtracker.db.session import get_db

router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class CreateCustomerRequest(BaseModel):
    name: str


class CreateAPIKeyRequest(BaseModel):
    name: str = "default"


@router.post("/customers", status_code=status.HTTP_201_CREATED)
async def create_customer_endpoint(
    payload: CreateCustomerRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    customer = await create_customer(db, payload.name)
    return {"id": str(customer.id), "name": customer.name}


@router.post("/customers/{customer_id}/keys", status_code=status.HTTP_201_CREATED)
async def create_api_key_endpoint(
    customer_id: uuid.UUID,
    payload: CreateAPIKeyRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    customer = await db.scalar(select(Customer).where(Customer.id == customer_id))
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    api_key, raw_key = await create_api_key(db, customer_id=customer_id, name=payload.name)
    return {
        "id": str(api_key.id),
        "customer_id": str(api_key.customer_id),
        "key_prefix": api_key.key_prefix,
        "api_key": raw_key,
    }


@router.get("/customers/{customer_id}/usage")
async def list_customer_usage(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    result = await db.execute(
        select(UsageEvent)
        .where(UsageEvent.customer_id == customer_id)
        .order_by(UsageEvent.created_at.desc())
    )
    events = result.scalars().all()
    return [
        {
            "id": str(e.id),
            "request_id": e.request_id,
            "model": e.model,
            "input_tokens": e.input_tokens,
            "output_tokens": e.output_tokens,
            "cached_input_tokens": e.cached_input_tokens,
            "duration_ms": e.duration_ms,
            "status": e.status,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]
