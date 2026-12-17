import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.auth.dependencies import require_admin
from nvtracker.billing.service import (
    ExportPreconditionError,
    execute_reconciliation_export,
    preview_reconciliation_exports,
    retry_failed_export,
    verify_export_in_stripe,
)
from nvtracker.billing.stripe_client import (
    LiveModeRejectedError,
    RealStripeBillingClient,
    StripeBillingClient,
)
from nvtracker.db.models import (
    StripeCustomerMapping,
    StripeMeterMapping,
    StripeUsageExport,
)
from nvtracker.db.session import get_db
from nvtracker.financial.coordination import acquire_financial_lock

router = APIRouter(
    prefix="/v1/admin/stripe",
    tags=["stripe"],
    dependencies=[Depends(require_admin)],
)


def get_stripe_client() -> StripeBillingClient:
    try:
        return RealStripeBillingClient()
    except LiveModeRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


class StripeCustomerMappingRequest(BaseModel):
    customer_id: uuid.UUID
    stripe_customer_id: str


@router.post("/customer-mappings", status_code=status.HTTP_201_CREATED)
async def create_stripe_customer_mapping(
    payload: StripeCustomerMappingRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await acquire_financial_lock(db)
    mapping = StripeCustomerMapping(
        customer_id=payload.customer_id,
        stripe_customer_id=payload.stripe_customer_id,
    )
    db.add(mapping)
    try:
        await db.commit()
        await db.refresh(mapping)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stripe customer mapping already exists",
        ) from exc
    return {
        "id": str(mapping.id),
        "customer_id": str(mapping.customer_id),
        "stripe_customer_id": mapping.stripe_customer_id,
        "active": mapping.active,
    }


class StripeMeterMappingRequest(BaseModel):
    dimension: str
    stripe_meter_id: str
    stripe_meter_event_name: str
    stripe_price_id: str
    currency: str = "USD"
    pricing_policy_version: str = "v1"


@router.post("/meter-mappings", status_code=status.HTTP_201_CREATED)
async def create_stripe_meter_mapping(
    payload: StripeMeterMappingRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await acquire_financial_lock(db)
    mapping = StripeMeterMapping(
        dimension=payload.dimension,
        stripe_meter_id=payload.stripe_meter_id,
        stripe_meter_event_name=payload.stripe_meter_event_name,
        stripe_price_id=payload.stripe_price_id,
        currency=payload.currency,
        pricing_policy_version=payload.pricing_policy_version,
    )
    db.add(mapping)
    try:
        await db.commit()
        await db.refresh(mapping)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stripe meter mapping already exists",
        ) from exc
    return {
        "id": str(mapping.id),
        "dimension": mapping.dimension,
        "stripe_meter_id": mapping.stripe_meter_id,
        "stripe_meter_event_name": mapping.stripe_meter_event_name,
        "stripe_price_id": mapping.stripe_price_id,
        "currency": mapping.currency,
        "pricing_policy_version": mapping.pricing_policy_version,
    }


@router.get("/reconciliations/{reconciliation_id}/preview")
async def preview_stripe_exports(
    reconciliation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    try:
        return await preview_reconciliation_exports(db, reconciliation_id)
    except ExportPreconditionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post("/reconciliations/{reconciliation_id}/export")
async def execute_stripe_export(
    reconciliation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    stripe_client: StripeBillingClient = Depends(get_stripe_client),
) -> list[dict[str, object]]:
    try:
        exports = await execute_reconciliation_export(
            db, reconciliation_id=reconciliation_id, stripe_client=stripe_client
        )
    except LiveModeRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ExportPreconditionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    return [
        {
            "id": str(e.id),
            "dimension": e.dimension,
            "identifier": e.identifier,
            "quantity": e.quantity,
            "status": e.status,
            "attempt_count": e.attempt_count,
            "last_error": e.last_error,
        }
        for e in exports
    ]


@router.get("/exports")
async def list_stripe_exports(
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await db.execute(select(StripeUsageExport).order_by(StripeUsageExport.created_at.desc()))
    ).scalars().all()
    return [
        {
            "id": str(e.id),
            "reconciliation_id": str(e.reconciliation_id),
            "customer_id": str(e.customer_id),
            "dimension": e.dimension,
            "identifier": e.identifier,
            "quantity": e.quantity,
            "status": e.status,
            "attempt_count": e.attempt_count,
            "last_error": e.last_error,
        }
        for e in rows
    ]


@router.post("/exports/{export_id}/retry")
async def retry_stripe_export_endpoint(
    export_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    stripe_client: StripeBillingClient = Depends(get_stripe_client),
) -> dict[str, object]:
    try:
        exp = await retry_failed_export(db, export_id=export_id, stripe_client=stripe_client)
    except LiveModeRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ExportPreconditionError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc).lower()
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return {
        "id": str(exp.id),
        "identifier": exp.identifier,
        "status": exp.status,
        "attempt_count": exp.attempt_count,
        "last_error": exp.last_error,
    }


@router.get("/exports/{export_id}/verify")
async def verify_stripe_export_endpoint(
    export_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    stripe_client: StripeBillingClient = Depends(get_stripe_client),
) -> dict[str, object]:
    try:
        return await verify_export_in_stripe(db, export_id=export_id, stripe_client=stripe_client)
    except LiveModeRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ExportPreconditionError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc).lower()
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc
