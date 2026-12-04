from decimal import Decimal

import pytest
from httpx import AsyncClient

from nvtracker.config import settings
from nvtracker.integrations.adapters import LiteLLMUsageAdapter

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


def test_litellm_adapter_cached_token_variants() -> None:
    adapter = LiteLLMUsageAdapter()

    # 1. Explicit zero -> known=True
    ev_zero = adapter.parse_event(
        {
            "request_id": "c-zero",
            "team_id": "t1",
            "model": "m1",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "cached_tokens": 0,
        }
    )
    assert ev_zero.cached_tokens == 0
    assert ev_zero.cached_tokens_known is True

    # 2. Missing cached_tokens -> known=False
    ev_missing = adapter.parse_event(
        {
            "request_id": "c-miss",
            "team_id": "t1",
            "model": "m1",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "cache_hit": "True",
        }
    )
    assert ev_missing.cached_tokens == 0
    assert ev_missing.cached_tokens_known is False

    # 3. Malformed / negative / exceeding prompt_tokens -> rejected
    with pytest.raises(ValueError):
        adapter.parse_event(
            {
                "request_id": "c-bad",
                "team_id": "t1",
                "model": "m1",
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cached_tokens": "not-an-int",
            }
        )
    with pytest.raises(ValueError):
        adapter.parse_event(
            {
                "request_id": "c-exceed",
                "team_id": "t1",
                "model": "m1",
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "cached_tokens": 150,
            }
        )


@pytest.mark.asyncio
async def test_missing_cached_telemetry_allocation_and_reconciliation(
    client: AsyncClient,
) -> None:
    cust = await client.post(
        "/v1/admin/customers", json={"name": "telemetry-c"}, headers=ADMIN_HEADERS
    )
    cust_id = cust.json()["id"]
    await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-tel",
        },
    )
    # Ingest usage WITHOUT cached_tokens -> cached_tokens_known=False
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "tel-req-1",
            "source": "litellm",
            "external_customer_id": "team-tel",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "deployment_id": "vllm-tel-1",
            "prompt_tokens": 1_000_000,
            "completion_tokens": 500_000,
            "request_completed_at": "2026-12-03T00:15:00Z",
            "latency_ms": 100,
        },
    )
    win = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-tel-1",
            "window_start": "2026-12-03T00:00:00Z",
            "window_end": "2026-12-03T01:00:00Z",
            "total_gpu_cost": "5.000000",
            "currency": "USD",
        },
    )
    win_id = win.json()["id"]

    # WORKLOAD_WEIGHTED refuses to guess cached split
    alloc_ww = await client.post(
        f"/v1/admin/cost-windows/{win_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v1"},
    )
    assert alloc_ww.status_code == 200
    assert alloc_ww.json()["status"] == "unallocated_missing_cached_telemetry"

    # TOKEN_PROPORTIONAL succeeds
    alloc_tp = await client.post(
        f"/v1/admin/cost-windows/{win_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "TOKEN_PROPORTIONAL", "calculation_version": "v1"},
    )
    assert alloc_tp.status_code == 200
    assert alloc_tp.json()["status"] == "allocated"

    # Case A: different cached vs input price -> partial_missing_cached_telemetry
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "cached_price_per_1m": "2.0",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v-diff",
        },
    )
    rec_diff = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v-diff",
        },
    )
    assert rec_diff.status_code == 200
    assert rec_diff.json()["status"] == "partial_missing_cached_telemetry"
    assert rec_diff.json()["gross_margin_pct"] is None

    # Case B: equal cached and input price -> complete, snapshot records incomplete telemetry
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "cached_price_per_1m": "10.0",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v-eq",
        },
    )
    rec_eq = await client.post(
        "/v1/admin/reconciliations",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "period_start": "2026-12-03T00:00:00Z",
            "period_end": "2026-12-03T01:00:00Z",
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v-eq",
        },
    )
    assert rec_eq.status_code == 200
    assert rec_eq.json()["status"] == "complete"
    assert Decimal(rec_eq.json()["revenue"]) == Decimal("20.000000")
    assert rec_eq.json()["snapshot"]["cached_telemetry_complete"] is False
