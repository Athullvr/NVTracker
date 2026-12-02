import uuid
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.allocation.service import AllocationMethod, WorkloadWeights, allocate_cost_window
from nvtracker.auth.dependencies import require_admin
from nvtracker.auth.service import create_api_key, create_customer
from nvtracker.db.models import Customer, MarginReconciliation, PricingPolicy, UsageEvent
from nvtracker.db.session import get_db
from nvtracker.reconciliation.service import (
    AmbiguousPricingPolicyError,
    CurrencyMismatchError,
    OverlappingPricingPolicyError,
    PricingPolicyNotFoundError,
    create_pricing_policy,
    get_unallocated_costs,
    reconcile_customer_margin,
)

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


class CreatePricingPolicyRequest(BaseModel):
    customer_id: uuid.UUID | None = None
    model: str | None = None
    input_price_per_1m: Decimal = Field(ge=Decimal(0))
    output_price_per_1m: Decimal = Field(ge=Decimal(0))
    cached_price_per_1m: Decimal = Field(default=Decimal(0), ge=Decimal(0))
    currency: str = "USD"
    effective_start: datetime
    effective_end: datetime | None = None
    version: str = "v1"


@router.post("/pricing-policies", status_code=status.HTTP_201_CREATED)
async def create_pricing_policy_endpoint(
    payload: CreatePricingPolicyRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        policy = await create_pricing_policy(
            db,
            customer_id=payload.customer_id,
            model=payload.model,
            input_price_per_1m=payload.input_price_per_1m,
            output_price_per_1m=payload.output_price_per_1m,
            cached_price_per_1m=payload.cached_price_per_1m,
            currency=payload.currency,
            effective_start=payload.effective_start,
            effective_end=payload.effective_end,
            version=payload.version,
        )
    except OverlappingPricingPolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {
        "id": str(policy.id),
        "customer_id": str(policy.customer_id) if policy.customer_id else None,
        "model": policy.model,
        "input_price_per_1m": str(policy.input_price_per_1m),
        "output_price_per_1m": str(policy.output_price_per_1m),
        "cached_price_per_1m": str(policy.cached_price_per_1m),
        "currency": policy.currency,
        "version": policy.version,
    }


@router.get("/customers/{customer_id}/pricing-policies")
async def list_customer_pricing_policies(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await db.execute(
            select(PricingPolicy).where(
                or_(PricingPolicy.customer_id == customer_id, PricingPolicy.customer_id.is_(None))
            )
        )
    ).scalars().all()
    return [
        {
            "id": str(p.id),
            "customer_id": str(p.customer_id) if p.customer_id else None,
            "model": p.model,
            "input_price_per_1m": str(p.input_price_per_1m),
            "output_price_per_1m": str(p.output_price_per_1m),
            "cached_price_per_1m": str(p.cached_price_per_1m),
            "currency": p.currency,
            "version": p.version,
        }
        for p in rows
    ]


class RunReconciliationRequest(BaseModel):
    customer_id: uuid.UUID
    period_start: datetime
    period_end: datetime
    allocation_calculation_version: str = "v1"
    pricing_policy_version: str = "v1"
    currency: str = "USD"


@router.post("/reconciliations")
async def run_reconciliation_endpoint(
    payload: RunReconciliationRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        rec, created = await reconcile_customer_margin(
            db,
            customer_id=payload.customer_id,
            period_start=payload.period_start,
            period_end=payload.period_end,
            allocation_calculation_version=payload.allocation_calculation_version,
            pricing_policy_version=payload.pricing_policy_version,
            currency=payload.currency,
        )
    except (
        PricingPolicyNotFoundError,
        AmbiguousPricingPolicyError,
        CurrencyMismatchError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    return {
        "id": str(rec.id),
        "customer_id": str(rec.customer_id),
        "status": rec.status,
        "revenue": str(rec.revenue),
        "allocated_infra_cost": str(rec.allocated_infra_cost),
        "gross_profit": str(rec.gross_profit),
        "gross_margin_pct": str(rec.gross_margin_pct) if rec.gross_margin_pct is not None else None,
        "currency": rec.currency,
        "allocation_calculation_version": rec.allocation_calculation_version,
        "pricing_policy_version": rec.pricing_policy_version,
        "snapshot": rec.snapshot_json,
        "created": created,
    }


@router.get("/reconciliations")
async def list_reconciliations_endpoint(
    customer_id: uuid.UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    stmt = select(MarginReconciliation).order_by(MarginReconciliation.created_at.desc())
    if customer_id is not None:
        stmt = stmt.where(MarginReconciliation.customer_id == customer_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(r.id),
            "customer_id": str(r.customer_id),
            "status": r.status,
            "revenue": str(r.revenue),
            "allocated_infra_cost": str(r.allocated_infra_cost),
            "gross_profit": str(r.gross_profit),
            "gross_margin_pct": str(r.gross_margin_pct) if r.gross_margin_pct is not None else None,
            "currency": r.currency,
            "allocation_calculation_version": r.allocation_calculation_version,
            "pricing_policy_version": r.pricing_policy_version,
        }
        for r in rows
    ]


@router.get("/unallocated-costs")
async def list_unallocated_costs_endpoint(
    period_start: datetime = Query(...),
    period_end: datetime = Query(...),
    allocation_calculation_version: str = Query(default="v1"),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    return await get_unallocated_costs(
        db,
        period_start=period_start,
        period_end=period_end,
        allocation_calculation_version=allocation_calculation_version,
    )
