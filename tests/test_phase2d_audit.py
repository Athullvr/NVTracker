import pytest
from httpx import AsyncClient

from nvtracker.config import settings

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


@pytest.mark.asyncio
async def test_overlapping_pricing_policy_is_rejected(client: AsyncClient) -> None:
    r1 = await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "effective_end": "2026-12-10T00:00:00Z",
            "version": "v1",
        },
    )
    assert r1.status_code == 201

    r_overlap = await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "12.0",
            "output_price_per_1m": "24.0",
            "currency": "USD",
            "effective_start": "2026-12-05T00:00:00Z",
            "version": "v1",
        },
    )
    assert r_overlap.status_code == 409


@pytest.mark.asyncio
async def test_partial_reconciliation_missing_infra_cost_does_not_report_complete_margin(
    client: AsyncClient,
) -> None:
    cust = await client.post(
        "/v1/admin/customers", json={"name": "partial-cust"}, headers=ADMIN_HEADERS
    )
    cust_id = cust.json()["id"]
    await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-partial",
        },
    )
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v1",
        },
    )
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "partial-req-1",
            "source": "litellm",
            "external_customer_id": "team-partial",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "cached_tokens": 0,
            "request_completed_at": "2026-12-03T00:15:00Z",
            "latency_ms": 100,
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
    body = rec.json()
    assert body["status"] == "partial_missing_infra_cost"
    assert body["gross_margin_pct"] is None
    assert body["snapshot"]["usage_event_count"] == 1
    assert body["snapshot"]["total_prompt_tokens"] == 1000
    assert body["snapshot"]["total_output_tokens"] == 500
    assert len(body["snapshot"]["pricing_rates"]) == 1
    assert len(body["snapshot"]["usage_event_ids"]) == 1
    assert len(body["snapshot"]["pricing_policy_ids"]) == 1
    assert body["snapshot"]["cost_allocation_ids"] == []
