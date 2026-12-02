from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import settings
from nvtracker.db.models import MarginReconciliation

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


async def _setup_customer(client: AsyncClient, name: str, team_id: str) -> str:
    cust_resp = await client.post("/v1/admin/customers", json={"name": name}, headers=ADMIN_HEADERS)
    assert cust_resp.status_code == 201
    cust_id = cust_resp.json()["id"]

    map_resp = await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": team_id,
        },
    )
    assert map_resp.status_code == 201
    return cust_id


@pytest.mark.asyncio
async def test_pricing_cached_no_double_count_and_margin_reconciliation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cust_a = await _setup_customer(client, "cust-a", "team-a")
    cust_b = await _setup_customer(client, "cust-b", "team-b")

    # Global v1 policy: $10/1M input, $20/1M output, $2/1M cached
    p1 = await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.000000",
            "output_price_per_1m": "20.000000",
            "cached_price_per_1m": "2.000000",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v1",
        },
    )
    assert p1.status_code == 201

    # Customer B override v1: cheaper pricing -> negative gross profit if infra cost is high
    p2 = await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_b,
            "input_price_per_1m": "1.000000",
            "output_price_per_1m": "2.000000",
            "cached_price_per_1m": "0.500000",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v1",
        },
    )
    assert p2.status_code == 201

    # Customer A: 1,000,000 input (500,000 cached -> 500,000 non-cached), 500,000 output
    # Revenue A = 0.5*10 + 0.5*20 + 0.5*2 = 5 + 10 + 1 = 16.000000
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "rec-a1",
            "source": "litellm",
            "external_customer_id": "team-a",
            "external_identity_type": "team_id",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "deployment_id": "vllm-rec-1",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 500_000,
            "cached_tokens": 500_000,
            "request_completed_at": "2026-12-03T00:15:00Z",
            "latency_ms": 500,
        },
    )

    # Customer B: 1,000,000 input (0 cached), 500,000 output
    # Revenue B = 1.0*1 + 0.5*2 = 2.000000
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "rec-b1",
            "source": "litellm",
            "external_customer_id": "team-b",
            "external_identity_type": "team_id",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "deployment_id": "vllm-rec-1",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 500_000,
            "cached_tokens": 0,
            "request_completed_at": "2026-12-03T00:30:00Z",
            "latency_ms": 500,
        },
    )

    # Cost window: $10.000000 shared across A and B
    win = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-rec-1",
            "window_start": "2026-12-03T00:00:00Z",
            "window_end": "2026-12-03T01:00:00Z",
            "total_gpu_cost": "10.000000",
            "currency": "USD",
        },
    )
    win_id = win.json()["id"]

    await client.post(
        f"/v1/admin/cost-windows/{win_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "TOKEN_PROPORTIONAL", "calculation_version": "v1"},
    )

    rec_a = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_a,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    assert rec_a.status_code == 200
    body_a = rec_a.json()
    assert Decimal(body_a["revenue"]) == Decimal("16.000000")
    assert Decimal(body_a["allocated_infra_cost"]) == Decimal("5.000000")
    assert Decimal(body_a["gross_profit"]) == Decimal("11.000000")
    assert Decimal(body_a["gross_margin_pct"]) == Decimal("68.7500")

    rec_b = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_b,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    assert rec_b.status_code == 200
    body_b = rec_b.json()
    assert Decimal(body_b["revenue"]) == Decimal("2.000000")
    assert Decimal(body_b["allocated_infra_cost"]) == Decimal("5.000000")
    assert Decimal(body_b["gross_profit"]) == Decimal("-3.000000")
    assert Decimal(body_b["gross_margin_pct"]) == Decimal("-150.0000")

    # Duplicate reconciliation is idempotent
    rec_dup = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_a,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    assert rec_dup.status_code == 200
    assert rec_dup.json()["created"] is False

    rows = (await db_session.execute(select(MarginReconciliation))).scalars().all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_zero_revenue_currency_mismatch_and_unallocated_costs(
    client: AsyncClient,
) -> None:
    cust_z = await _setup_customer(client, "zero-rev", "team-z")

    # Zero revenue reconciliation
    rec_z = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_z,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    assert rec_z.status_code == 200
    assert Decimal(rec_z.json()["revenue"]) == Decimal(0)
    assert rec_z.json()["gross_margin_pct"] is None

    # Currency mismatch
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_z,
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "currency": "EUR",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v-eur",
        },
    )
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "eur-1",
            "source": "litellm",
            "external_customer_id": "team-z",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "request_completed_at": "2026-12-03T00:20:00Z",
            "latency_ms": 100,
        },
    )
    mismatch = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_z,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "pricing_policy_version": "v-eur",
            "currency": "USD",
        },
    )
    assert mismatch.status_code == 422

    # Unallocated cost window
    await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-idle",
            "window_start": "2026-12-03T00:00:00Z",
            "window_end": "2026-12-03T01:00:00Z",
            "total_gpu_cost": "7.500000",
            "currency": "USD",
        },
    )
    unalloc = await client.get(
        "/v1/admin/unallocated-costs",
        headers=ADMIN_HEADERS,
        params={
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
        },
    )
    assert unalloc.status_code == 200
    assert len(unalloc.json()) == 1
    assert Decimal(unalloc.json()[0]["unallocated_cost"]) == Decimal("7.500000")
