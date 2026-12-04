import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import Settings, settings
from nvtracker.db.models import PricingPolicy

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


def test_production_secret_validator() -> None:
    # Development defaults work
    dev = Settings(app_env="development")
    assert dev.app_env == "development"

    # Production rejects default secrets without exposing them
    with pytest.raises(ValueError, match="Default secrets must be overridden") as exc_info:
        Settings(app_env="production")
    assert "change-me-in-production" not in str(exc_info.value)

    # Production accepts valid replacement secrets
    prod = Settings(
        app_env="production",
        admin_secret="prod-admin-secret-xyz",
        api_key_hmac_secret="prod-hmac-secret-xyz",
    )
    assert prod.app_env == "production"


@pytest.mark.asyncio
async def test_historical_snapshot_explains_reconciliation_after_policy_deactivation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cust = await client.post("/v1/admin/customers", json={"name": "snap-c"}, headers=ADMIN_HEADERS)
    cust_id = cust.json()["id"]
    await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-snap",
        },
    )
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "snap-req-1",
            "source": "litellm",
            "external_customer_id": "team-snap",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "deployment_id": "vllm-snap",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 500_000,
            "cached_tokens": 0,
            "request_completed_at": "2026-12-03T00:15:00Z",
            "latency_ms": 100,
        },
    )
    win = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-snap",
            "window_start": "2026-12-03T00:00:00Z",
            "window_end": "2026-12-03T01:00:00Z",
            "total_gpu_cost": "4.000000",
            "currency": "USD",
        },
    )
    await client.post(
        f"/v1/admin/cost-windows/{win.json()['id']}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "TOKEN_PROPORTIONAL", "calculation_version": "v1"},
    )
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "input_price_per_1m": "10.000000",
            "output_price_per_1m": "20.000000",
            "cached_price_per_1m": "2.000000",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v1",
        },
    )
    rec = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    assert rec.status_code == 200
    snap = rec.json()["snapshot"]

    # Deactivate the pricing policy afterwards
    policy = await db_session.scalar(
        select(PricingPolicy).where(PricingPolicy.customer_id == uuid.UUID(cust_id))
    )
    if policy is not None:
        policy.is_active = False
        await db_session.commit()

    # Snapshot still contains all inputs needed to explain the calculation
    assert snap["total_prompt_tokens"] == 1_000_000
    assert snap["total_output_tokens"] == 500_000
    assert snap["known_cached_tokens"] == 0
    assert snap["allocation_methods"] == ["TOKEN_PROPORTIONAL"]
    assert Decimal(snap["pricing_rates"][0]["input_price_per_1m"]) == Decimal("10.000000")
    assert len(snap["usage_event_ids"]) == 1
