from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import settings
from nvtracker.db.models import InfrastructureCostWindow, UsageEvent
from nvtracker.integrations.adapters import (
    LiteLLMUsageAdapter,
    OpenCostAdapter,
    VLLMMetricsAdapter,
)

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


async def _create_customer(client: AsyncClient, name: str) -> str:
    resp = await client.post("/v1/admin/customers", json={"name": name}, headers=ADMIN_HEADERS)
    assert resp.status_code == 201
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_integration_endpoints_require_admin_auth(client: AsyncClient) -> None:
    resp = await client.post("/v1/integrations/usage", json={})
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_identity_mapping_and_usage_ingestion_idempotency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cust_id = await _create_customer(client, "litellm-cust")

    map_resp = await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-alpha",
        },
    )
    assert map_resp.status_code == 201

    usage_payload = {
        "request_id": "litellm-req-001",
        "source": "litellm",
        "external_customer_id": "team-alpha",
        "external_identity_type": "team_id",
        "external_api_key_id": "sk-litellm-123",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "deployment_id": "vllm-prod-1",
        "prompt_tokens": 120,
        "completion_tokens": 45,
        "cached_tokens": 20,
        "latency_ms": 340,
    }
    r1 = await client.post("/v1/integrations/usage", headers=ADMIN_HEADERS, json=usage_payload)
    assert r1.status_code == 200
    assert r1.json()["created"] is True
    assert r1.json()["customer_id"] == cust_id

    r2 = await client.post("/v1/integrations/usage", headers=ADMIN_HEADERS, json=usage_payload)
    assert r2.status_code == 200
    assert r2.json()["created"] is False

    events = (await db_session.execute(select(UsageEvent))).scalars().all()
    assert len(events) == 1
    assert events[0].cached_input_tokens == 20


@pytest.mark.asyncio
async def test_unmapped_external_identity_is_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "litellm-req-unknown",
            "source": "litellm",
            "external_customer_id": "unknown-team",
            "external_identity_type": "team_id",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "latency_ms": 50,
        },
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_infrastructure_cost_window_validation_and_decimal_precision(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    invalid_resp = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-prod-1",
            "window_start": "2026-12-03T01:00:00Z",
            "window_end": "2026-12-03T00:00:00Z",
            "total_gpu_cost": "12.345678",
        },
    )
    assert invalid_resp.status_code == 422

    valid_payload = {
        "source": "opencost",
        "deployment_id": "vllm-prod-1",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "window_start": "2026-12-03T00:00:00Z",
        "window_end": "2026-12-03T01:00:00Z",
        "total_gpu_cost": "12.345678",
        "currency": "USD",
        "gpu_hours": "1.0000",
    }
    r1 = await client.post(
        "/v1/integrations/infrastructure-costs", headers=ADMIN_HEADERS, json=valid_payload
    )
    assert r1.status_code == 200
    assert r1.json()["created"] is True
    assert r1.json()["total_gpu_cost"] == "12.345678"

    r2 = await client.post(
        "/v1/integrations/infrastructure-costs", headers=ADMIN_HEADERS, json=valid_payload
    )
    assert r2.status_code == 200
    assert r2.json()["created"] is False

    windows = (await db_session.execute(select(InfrastructureCostWindow))).scalars().all()
    assert len(windows) == 1
    assert windows[0].total_gpu_cost == Decimal("12.345678")


def test_fixture_adapters_parse_correctly() -> None:
    litellm_event = LiteLLMUsageAdapter().parse_event(
        {
            "request_id": "call-abc",
            "team_id": "team-1",
            "model": "llama-3-8b",
            "prompt_tokens": 50,
            "completion_tokens": 25,
            "startTime": "2026-12-03T00:00:00+00:00",
            "endTime": "2026-12-03T00:00:01+00:00",
        }
    )
    assert litellm_event.latency_ms == 1000
    assert litellm_event.external_customer_id == "team-1"

    opencost_window = OpenCostAdapter().parse_cost_window(
        {
            "deployment_id": "vllm-1",
            "window": {"start": "2026-12-03T00:00:00Z", "end": "2026-12-03T01:00:00Z"},
            "gpuCost": "4.500000",
            "gpuHours": "1.0",
        }
    )
    assert opencost_window.total_gpu_cost == Decimal("4.500000")

    vllm_metrics = VLLMMetricsAdapter().parse_metrics(
        {
            "deployment_id": "vllm-1",
            "model": "llama-3-8b",
            "timestamp": "2026-12-03T00:05:00Z",
            "num_requests_running": 4,
            "num_requests_waiting": 1,
            "gpu_cache_usage_perc": 0.42,
        }
    )
    assert vllm_metrics.requests_running == 4
