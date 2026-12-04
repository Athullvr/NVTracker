from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.auth.dependencies import require_admin
from nvtracker.db.session import get_db
from nvtracker.integrations.schemas import (
    CanonicalIdentityMapping,
    CanonicalInfrastructureCostWindow,
    CanonicalUsageEvent,
)
from nvtracker.integrations.service import (
    DuplicateIdentityMappingError,
    UnmappedIdentityError,
    create_identity_mapping,
    ingest_infrastructure_cost_window,
    ingest_usage_event,
)

router = APIRouter(
    prefix="/v1/integrations",
    tags=["integrations"],
    dependencies=[Depends(require_admin)],
)


@router.post("/identity-mappings", status_code=status.HTTP_201_CREATED)
async def create_identity_mapping_endpoint(
    payload: CanonicalIdentityMapping,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        mapping = await create_identity_mapping(db, payload)
    except DuplicateIdentityMappingError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return {
        "id": str(mapping.id),
        "customer_id": str(mapping.customer_id),
        "source": mapping.source,
        "external_identity_type": mapping.external_identity_type,
        "external_identity_value": mapping.external_identity_value,
        "active": mapping.active,
    }


@router.post("/usage")
async def ingest_usage_endpoint(
    payload: CanonicalUsageEvent,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        event, created = await ingest_usage_event(db, payload)
    except UnmappedIdentityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return {
        "event_id": str(event.id),
        "request_id": event.request_id,
        "customer_id": str(event.customer_id),
        "created": created,
    }


@router.post("/infrastructure-costs")
async def ingest_infrastructure_cost_endpoint(
    payload: CanonicalInfrastructureCostWindow,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        window, created = await ingest_infrastructure_cost_window(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {
        "id": str(window.id),
        "source": window.source,
        "deployment_id": window.deployment_id,
        "total_gpu_cost": str(window.total_gpu_cost),
        "currency": window.currency,
        "created": created,
    }
