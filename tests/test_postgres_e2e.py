import os
import uuid
from collections.abc import AsyncGenerator
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nvtracker.config import settings
from nvtracker.db.models import (
    CostAllocation,
    Customer,
    IdentityMapping,
    InfrastructureCostWindow,
    MarginReconciliation,
    PricingPolicy,
    UsageEvent,
)
from nvtracker.db.session import get_db
from nvtracker.main import create_app

PG_TEST_URL = os.getenv(
    "NVTRACKER_PG_TEST_URL",
    "postgresql+asyncpg://nvtracker:nvtracker@localhost:5433/nvtracker_test",
)
ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


@pytest.mark.asyncio
async def test_end_to_end_fastapi_workflow_on_postgresql() -> None:
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]

    app = create_app()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    cust_id: str | None = None
    win_id: str | None = None
    policy_ver = f"v-e2e-{tag}"

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://pg-test") as ac:
            health = await ac.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok"}

            cust = await ac.post(
                "/v1/admin/customers", json={"name": f"e2e-{tag}"}, headers=ADMIN_HEADERS
            )
            assert cust.status_code == 201
            cust_id = cust.json()["id"]

            m = await ac.post(
                "/v1/integrations/identity-mappings",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "source": "litellm",
                    "external_identity_type": "team_id",
                    "external_identity_value": f"team-{tag}",
                },
            )
            assert m.status_code == 201

            u = await ac.post(
                "/v1/integrations/usage",
                headers=ADMIN_HEADERS,
                json={
                    "request_id": f"e2e-req-{tag}",
                    "source": "litellm",
                    "external_customer_id": f"team-{tag}",
                    "external_identity_type": "team_id",
                    "model": "Qwen/Qwen2.5-7B-Instruct",
                    "deployment_id": f"vllm-{tag}",
                    "prompt_tokens": 1_000_000,
                    "completion_tokens": 500_000,
                    "cached_tokens": 200_000,
                    "request_completed_at": "2026-12-03T00:15:00Z",
                    "latency_ms": 150,
                },
            )
            assert u.status_code == 200

            w = await ac.post(
                "/v1/integrations/infrastructure-costs",
                headers=ADMIN_HEADERS,
                json={
                    "source": "opencost",
                    "deployment_id": f"vllm-{tag}",
                    "window_start": "2026-12-03T00:00:00Z",
                    "window_end": "2026-12-03T01:00:00Z",
                    "total_gpu_cost": "2.000000",
                    "currency": "USD",
                },
            )
            assert w.status_code == 200
            win_id = w.json()["id"]

            alloc = await ac.post(
                f"/v1/admin/cost-windows/{win_id}/allocate",
                headers=ADMIN_HEADERS,
                json={"method": "WORKLOAD_WEIGHTED", "calculation_version": policy_ver},
            )
            assert alloc.status_code == 200
            assert Decimal(alloc.json()["allocated_total"]) == Decimal("2.000000")

            pol = await ac.post(
                "/v1/admin/pricing-policies",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "input_price_per_1m": "10.000000",
                    "output_price_per_1m": "20.000000",
                    "cached_price_per_1m": "2.000000",
                    "currency": "USD",
                    "effective_start": "2026-12-01T00:00:00Z",
                    "version": policy_ver,
                },
            )
            assert pol.status_code == 201

            rec = await ac.post(
                "/v1/admin/reconciliations",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "period_start": "2026-12-03T00:00:00Z",
                    "period_end": "2026-12-03T01:00:00Z",
                    "allocation_calculation_version": policy_ver,
                    "pricing_policy_version": policy_ver,
                },
            )
            assert rec.status_code == 200
            assert rec.json()["status"] == "complete"
    finally:
        async with session_factory() as cleanup:
            if cust_id:
                cid = uuid.UUID(cust_id)
                await cleanup.execute(
                    delete(MarginReconciliation).where(MarginReconciliation.customer_id == cid)
                )
                await cleanup.execute(
                    delete(CostAllocation).where(CostAllocation.customer_id == cid)
                )
                await cleanup.execute(
                    delete(PricingPolicy).where(PricingPolicy.customer_id == cid)
                )
                await cleanup.execute(delete(UsageEvent).where(UsageEvent.customer_id == cid))
                await cleanup.execute(
                    delete(IdentityMapping).where(IdentityMapping.customer_id == cid)
                )
                await cleanup.execute(delete(Customer).where(Customer.id == cid))
            if win_id:
                await cleanup.execute(
                    delete(InfrastructureCostWindow).where(
                        InfrastructureCostWindow.id == uuid.UUID(win_id)
                    )
                )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_low_revenue_negative_margin_precision() -> None:
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    app = create_app()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    cust_id: str | None = None
    win_id: str | None = None
    ver = f"v-low-{tag}"

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://pg-test") as ac:
            cust = await ac.post(
                "/v1/admin/customers", json={"name": f"low-{tag}"}, headers=ADMIN_HEADERS
            )
            cust_id = cust.json()["id"]
            await ac.post(
                "/v1/integrations/identity-mappings",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "source": "litellm",
                    "external_identity_type": "team_id",
                    "external_identity_value": f"team-low-{tag}",
                },
            )
            await ac.post(
                "/v1/integrations/usage",
                headers=ADMIN_HEADERS,
                json={
                    "request_id": f"low-req-{tag}",
                    "source": "litellm",
                    "external_customer_id": f"team-low-{tag}",
                    "external_identity_type": "team_id",
                    "model": "Qwen/Qwen2.5-7B-Instruct",
                    "deployment_id": f"vllm-low-{tag}",
                    "prompt_tokens": 1000,
                    "completion_tokens": 500,
                    "cached_tokens": 200,
                    "request_completed_at": "2026-12-03T00:15:00Z",
                    "latency_ms": 100,
                },
            )
            w = await ac.post(
                "/v1/integrations/infrastructure-costs",
                headers=ADMIN_HEADERS,
                json={
                    "source": "opencost",
                    "deployment_id": f"vllm-low-{tag}",
                    "window_start": "2026-12-03T00:00:00Z",
                    "window_end": "2026-12-03T01:00:00Z",
                    "total_gpu_cost": "2.000000",
                    "currency": "USD",
                },
            )
            win_id = w.json()["id"]
            await ac.post(
                f"/v1/admin/cost-windows/{win_id}/allocate",
                headers=ADMIN_HEADERS,
                json={"method": "WORKLOAD_WEIGHTED", "calculation_version": ver},
            )
            await ac.post(
                "/v1/admin/pricing-policies",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "input_price_per_1m": "10.000000",
                    "output_price_per_1m": "20.000000",
                    "cached_price_per_1m": "2.000000",
                    "currency": "USD",
                    "effective_start": "2026-12-01T00:00:00Z",
                    "version": ver,
                },
            )
            rec = await ac.post(
                "/v1/admin/reconciliations",
                headers=ADMIN_HEADERS,
                json={
                    "customer_id": cust_id,
                    "period_start": "2026-12-03T00:00:00Z",
                    "period_end": "2026-12-03T01:00:00Z",
                    "allocation_calculation_version": ver,
                    "pricing_policy_version": ver,
                },
            )
            assert rec.status_code == 200
            assert Decimal(rec.json()["gross_margin_pct"]) == Decimal("-10769.5652")
    finally:
        async with session_factory() as cleanup:
            if cust_id:
                cid = uuid.UUID(cust_id)
                await cleanup.execute(
                    delete(MarginReconciliation).where(MarginReconciliation.customer_id == cid)
                )
                await cleanup.execute(
                    delete(CostAllocation).where(CostAllocation.customer_id == cid)
                )
                await cleanup.execute(
                    delete(PricingPolicy).where(PricingPolicy.customer_id == cid)
                )
                await cleanup.execute(delete(UsageEvent).where(UsageEvent.customer_id == cid))
                await cleanup.execute(
                    delete(IdentityMapping).where(IdentityMapping.customer_id == cid)
                )
                await cleanup.execute(delete(Customer).where(Customer.id == cid))
            if win_id:
                await cleanup.execute(
                    delete(InfrastructureCostWindow).where(
                        InfrastructureCostWindow.id == uuid.UUID(win_id)
                    )
                )
            await cleanup.commit()
        await engine.dispose()
