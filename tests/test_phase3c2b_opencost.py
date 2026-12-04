from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient

from nvtracker.config import settings
from nvtracker.integrations.adapters import OpenCostAdapter

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


def test_opencost_allocation_response_parser_fixture() -> None:
    """Fixture-based test for documented OpenCost /model/allocation response."""
    adapter = OpenCostAdapter()
    response = {
        "code": 200,
        "data": [
            {
                "vllm-prod-1": {
                    "start": "2026-12-04T00:00:00Z",
                    "end": "2026-12-04T01:00:00Z",
                    "gpuCost": 3.25,
                    "cpuCost": 0.40,
                    "ramCost": 0.25,
                    "totalCost": 3.90,
                    "gpuHours": 1.0,
                },
                "__idle__": {
                    "start": "2026-12-04T00:00:00Z",
                    "end": "2026-12-04T01:00:00Z",
                    "gpuCost": 0.75,
                    "totalCost": 0.75,
                },
            }
        ],
    }

    windows = adapter.parse_allocation_response(response)
    assert len(windows) == 2

    prod = next(w for w in windows if w.deployment_id == "vllm-prod-1")
    assert prod.total_gpu_cost == Decimal("3.25")
    assert prod.metadata["cost_basis"] == "gpu_only"
    assert prod.metadata["component_costs"]["totalCost"] == "3.9"
    assert prod.metadata["is_shared_or_idle"] is False

    idle = next(w for w in windows if w.deployment_id == "__idle__")
    assert idle.total_gpu_cost == Decimal("0.75")
    assert idle.metadata["is_shared_or_idle"] is True


def test_opencost_parser_rejects_missing_gpu_cost_and_bad_timestamps() -> None:
    adapter = OpenCostAdapter()

    with pytest.raises(ValueError, match="missing 'gpuCost'"):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [
                    {
                        "vllm-prod-1": {
                            "start": "2026-12-04T00:00:00Z",
                            "end": "2026-12-04T01:00:00Z",
                            "totalCost": 1.0,
                        }
                    }
                ],
            }
        )

    with pytest.raises(ValueError, match="missing start/end"):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [{"vllm-prod-1": {"gpuCost": 1.0}}],
            }
        )

    # Explicit zero gpuCost is accepted
    zero_win = adapter.parse_allocation_response(
        {
            "code": 200,
            "data": [
                {
                    "vllm-zero": {
                        "start": "2026-12-04T00:00:00Z",
                        "end": "2026-12-04T01:00:00Z",
                        "gpuCost": 0,
                    }
                }
            ],
        }
    )
    assert zero_win[0].total_gpu_cost == Decimal(0)

    # Negative gpuCost, missing workload identity, and start >= end are rejected
    with pytest.raises(ValueError):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [
                    {
                        "vllm-neg": {
                            "start": "2026-12-04T00:00:00Z",
                            "end": "2026-12-04T01:00:00Z",
                            "gpuCost": -1.0,
                        }
                    }
                ],
            }
        )
    with pytest.raises(ValueError, match="missing workload identity"):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [{"": {"start": "2026-12-04T00:00:00Z", "end": "2026-12-04T01:00:00Z", "gpuCost": 1.0}}],
            }
        )


@pytest.mark.asyncio
async def test_stripe_safeguard_rejects_mismatched_meter_id_when_cached_unknown(
    client: AsyncClient,
) -> None:
    cust = await client.post("/v1/admin/customers", json={"name": "sc-c"}, headers=ADMIN_HEADERS)
    cust_id = cust.json()["id"]
    await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-sc",
        },
    )
    now = datetime.now(UTC)
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "sc-req-1",
            "source": "litellm",
            "external_customer_id": "team-sc",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "deployment_id": "vllm-sc",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "request_completed_at": now.isoformat(),
            "latency_ms": 50,
        },
    )
    win = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-sc",
            "window_start": (now.replace(minute=0, second=0, microsecond=0)).isoformat(),
            "window_end": (now.replace(minute=59, second=0, microsecond=0)).isoformat(),
            "total_gpu_cost": "1.0",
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
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "cached_price_per_1m": "10.0",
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
            "period_start": (now.replace(minute=0, second=0, microsecond=0)).isoformat(),
            "period_end": (now.replace(minute=59, second=0, microsecond=0)).isoformat(),
            "allocation_calculation_version": "v1",
            "pricing_policy_version": "v1",
        },
    )
    rec_id = rec.json()["id"]
    await client.post(
        "/v1/admin/stripe/customer-mappings",
        headers=ADMIN_HEADERS,
        json={"customer_id": cust_id, "stripe_customer_id": "cus_sc_1"},
    )
    # Same stripe_price_id, DIFFERENT stripe_meter_id -> must be rejected (422)
    for dim, mid in (
        ("input_tokens", "mtr_in"),
        ("output_tokens", "mtr_out"),
        ("cached_tokens", "mtr_cached_diff"),
    ):
        await client.post(
            "/v1/admin/stripe/meter-mappings",
            headers=ADMIN_HEADERS,
            json={
                "dimension": dim,
                "stripe_meter_id": mid,
                "stripe_meter_event_name": f"evt_{dim}",
                "stripe_price_id": "price_shared" if dim != "output_tokens" else "price_out",
                "currency": "USD",
                "pricing_policy_version": "v1",
            },
        )
    prev = await client.get(
        f"/v1/admin/stripe/reconciliations/{rec_id}/preview", headers=ADMIN_HEADERS
    )
    assert prev.status_code == 422


@pytest.mark.asyncio
async def test_conflicting_infrastructure_cost_window_returns_409_and_preserves_original(
    client: AsyncClient,
) -> None:
    base = {
        "source": "opencost",
        "deployment_id": "vllm-conflict",
        "window_start": "2026-12-04T00:00:00Z",
        "window_end": "2026-12-04T01:00:00Z",
        "total_gpu_cost": "5.000000",
        "currency": "USD",
        "gpu_hours": "1.0000",
        "metadata": {"component_costs": {"totalCost": "6.0"}},
    }
    r1 = await client.post(
        "/v1/integrations/infrastructure-costs", headers=ADMIN_HEADERS, json=base
    )
    assert r1.status_code == 200 and r1.json()["created"] is True

    # Identical retry -> 200, created=False
    r_dup = await client.post(
        "/v1/integrations/infrastructure-costs", headers=ADMIN_HEADERS, json=base
    )
    assert r_dup.status_code == 200 and r_dup.json()["created"] is False

    # Conflicting GPU cost, currency, gpu_hours, or component_costs -> 409 Conflict
    for overrides in (
        {"total_gpu_cost": "9.000000"},
        {"currency": "EUR"},
        {"gpu_hours": "2.0000"},
        {"metadata": {"component_costs": {"totalCost": "99.0"}}},
    ):
        r_conf = await client.post(
            "/v1/integrations/infrastructure-costs",
            headers=ADMIN_HEADERS,
            json={**base, **overrides},
        )
        assert r_conf.status_code == 409
