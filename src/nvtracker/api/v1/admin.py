import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.allocation.service import AllocationMethod, WorkloadWeights, allocate_cost_window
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


class AllocateWindowRequest(BaseModel):
    method: AllocationMethod = AllocationMethod.WORKLOAD_WEIGHTED
    calculation_version: str = "v1"
    alpha: Decimal = Decimal("1.0")
    beta: Decimal = Decimal("2.0")
    gamma: Decimal = Decimal("0.25")


@router.post("/cost-windows/{window_id}/allocate")
async def allocate_cost_window_endpoint(
    window_id: uuid.UUID,
    payload: AllocateWindowRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        result = await allocate_cost_window(
            db,
            window_id=window_id,
            method=payload.method,
            calculation_version=payload.calculation_version,
            weights=WorkloadWeights(alpha=payload.alpha, beta=payload.beta, gamma=payload.gamma),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return {
        "window_id": str(result.window_id),
        "method": result.method.value,
        "calculation_version": result.calculation_version,
        "status": result.status,
        "created": result.created,
        "total_gpu_cost": str(result.total_gpu_cost),
        "allocated_total": str(result.allocated_total),
        "unallocated_cost": str(result.unallocated_cost),
        "allocations": [
            {
                "id": str(a.id),
                "customer_id": str(a.customer_id),
                "workload_weight": str(a.workload_weight),
                "allocated_cost": str(a.allocated_cost),
                "currency": a.currency,
            }
            for a in result.allocations
        ],
    }
