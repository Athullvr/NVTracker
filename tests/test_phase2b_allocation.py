from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import settings
from nvtracker.db.models import CostAllocation

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


async def _setup_customer_with_mapping(
    client: AsyncClient, name: str, team_id: str
) -> str:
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


async def _ingest_usage(
    client: AsyncClient,
    *,
    request_id: str,
    team_id: str,
    deployment_id: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int,
    completed_at: str,
) -> None:
    resp = await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": request_id,
            "source": "litellm",
            "external_customer_id": team_id,
            "external_identity_type": "team_id",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "deployment_id": deployment_id,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cached_tokens": cached_tokens,
            "request_completed_at": completed_at,
            "latency_ms": 250,
        },
    )
    assert resp.status_code == 200


async def _ingest_cost_window(
    client: AsyncClient,
    *,
    deployment_id: str,
    total_gpu_cost: str,
    window_start: str = "2026-12-03T00:00:00Z",
    window_end: str = "2026-12-03T01:00:00Z",
) -> str:
    resp = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": deployment_id,
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "window_start": window_start,
            "window_end": window_end,
            "total_gpu_cost": total_gpu_cost,
            "currency": "USD",
            "gpu_hours": "1.0",
        },
    )
    assert resp.status_code == 200
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_two_customers_shared_window_and_rounding_reconciliation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cust_a = await _setup_customer_with_mapping(client, "alpha", "team-a")
    cust_b = await _setup_customer_with_mapping(client, "beta", "team-b")

    # Customer A: 100 prompt (0 cached), 50 completion -> TOKEN=150, WEIGHTED(1,2,0.25)=200
    await _ingest_usage(
        client,
        request_id="req-a1",
        team_id="team-a",
        deployment_id="vllm-shared-1",
        prompt_tokens=100,
        completion_tokens=50,
        cached_tokens=0,
        completed_at="2026-12-03T00:15:00Z",
    )
    # Customer B: 100 prompt (80 cached -> 20 new), 50 completion -> TOKEN=150, WEIGHTED=20+100+20=140
    await _ingest_usage(
        client,
        request_id="req-b1",
        team_id="team-b",
        deployment_id="vllm-shared-1",
        prompt_tokens=100,
        completion_tokens=50,
        cached_tokens=80,
        completed_at="2026-12-03T00:30:00Z",
    )

    window_id = await _ingest_cost_window(
        client, deployment_id="vllm-shared-1", total_gpu_cost="10.000001"
    )

    # TOKEN_PROPORTIONAL: 50/50 split -> 5.0000005 each, residual reconciled to exact 10.000001
    r_tok = await client.post(
        f"/v1/admin/cost-windows/{window_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "TOKEN_PROPORTIONAL", "calculation_version": "v1"},
    )
    assert r_tok.status_code == 200
    body_tok = r_tok.json()
    assert body_tok["status"] == "allocated"
    assert body_tok["created"] is True
    assert Decimal(body_tok["allocated_total"]) == Decimal("10.000001")
    assert Decimal(body_tok["unallocated_cost"]) == Decimal(0)

    # WORKLOAD_WEIGHTED: A=200/340, B=140/340 -> different from TOKEN_PROPORTIONAL
    r_wt = await client.post(
        f"/v1/admin/cost-windows/{window_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v1"},
    )
    assert r_wt.status_code == 200
    body_wt = r_wt.json()
    assert Decimal(body_wt["allocated_total"]) == Decimal("10.000001")
    allocs_wt = {a["customer_id"]: Decimal(a["allocated_cost"]) for a in body_wt["allocations"]}
    assert allocs_wt[cust_a] > allocs_wt[cust_b]

    # Duplicate run with same version is idempotent
    r_dup = await client.post(
        f"/v1/admin/cost-windows/{window_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v1"},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["created"] is False

    # Recalculation with new version preserves historical rows
    r_v2 = await client.post(
        f"/v1/admin/cost-windows/{window_id}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v2"},
    )
    assert r_v2.status_code == 200
    assert r_v2.json()["created"] is True

    all_rows = (await db_session.execute(select(CostAllocation))).scalars().all()
    assert len(all_rows) == 6  # 2 customers * (TOKEN v1 + WEIGHTED v1 + WEIGHTED v2)


@pytest.mark.asyncio
async def test_empty_window_and_zero_workload(client: AsyncClient) -> None:
    empty_win = await _ingest_cost_window(
        client,
        deployment_id="vllm-empty",
        total_gpu_cost="5.000000",
    )
    r_empty = await client.post(
        f"/v1/admin/cost-windows/{empty_win}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v1"},
    )
    assert r_empty.status_code == 200
    assert r_empty.json()["status"] == "unallocated_no_usage"
    assert Decimal(r_empty.json()["unallocated_cost"]) == Decimal("5.000000")

    await _setup_customer_with_mapping(client, "zero-cust", "team-zero")
    await _ingest_usage(
        client,
        request_id="req-zero",
        team_id="team-zero",
        deployment_id="vllm-zero",
        prompt_tokens=0,
        completion_tokens=0,
        cached_tokens=0,
        completed_at="2026-12-03T00:10:00Z",
    )
    zero_win = await _ingest_cost_window(
        client,
        deployment_id="vllm-zero",
        total_gpu_cost="3.000000",
    )
    r_zero = await client.post(
        f"/v1/admin/cost-windows/{zero_win}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "WORKLOAD_WEIGHTED", "calculation_version": "v1"},
    )
    assert r_zero.status_code == 200
    assert r_zero.json()["status"] == "unallocated_zero_workload"
    assert Decimal(r_zero.json()["unallocated_cost"]) == Decimal("3.000000")
