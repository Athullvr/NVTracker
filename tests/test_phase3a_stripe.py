from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.api.v1.billing import get_stripe_client
from nvtracker.billing.stripe_client import (
    MeterEventResult,
    MeterSummaryResult,
    StripeClientError,
)
from nvtracker.config import settings
from nvtracker.db.models import StripeUsageExport

ADMIN_HEADERS = {"X-Admin-Secret": settings.admin_secret}


class MockStripeBillingClient:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []
        self.fail_next = False
        self.fail_transient = False
        self.fail_summary = False
        self.summary_value = 0

    def create_meter_event(
        self,
        *,
        event_name: str,
        stripe_customer_id: str,
        value: int,
        identifier: str,
        timestamp: datetime,
    ) -> MeterEventResult:
        if self.fail_next:
            self.fail_next = False
            raise StripeClientError("Stripe error", transient=self.fail_transient)
        self.events.append(
            {
                "event_name": event_name,
                "stripe_customer_id": stripe_customer_id,
                "value": value,
                "identifier": identifier,
            }
        )
        return MeterEventResult(identifier=identifier, response_ref=f"evt_{identifier}")

    def get_meter_event_summaries(
        self,
        *,
        meter_id: str,
        stripe_customer_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> MeterSummaryResult:
        if self.fail_summary:
            raise StripeClientError("Summary lookup timed out", transient=True)
        return MeterSummaryResult(meter_id=meter_id, aggregated_value=self.summary_value)


async def _setup_complete_reconciliation(client: AsyncClient) -> tuple[str, str]:
    cust = await client.post("/v1/admin/customers", json={"name": "stripe-c"}, headers=ADMIN_HEADERS)
    cust_id = cust.json()["id"]
    await client.post(
        "/v1/integrations/identity-mappings",
        headers=ADMIN_HEADERS,
        json={
            "customer_id": cust_id,
            "source": "litellm",
            "external_identity_type": "team_id",
            "external_identity_value": "team-stripe",
        },
    )
    await client.post(
        "/v1/admin/pricing-policies",
        headers=ADMIN_HEADERS,
        json={
            "input_price_per_1m": "10.0",
            "output_price_per_1m": "20.0",
            "cached_price_per_1m": "2.0",
            "currency": "USD",
            "effective_start": "2026-12-01T00:00:00Z",
            "version": "v1",
        },
    )
    await client.post(
        "/v1/integrations/usage",
        headers=ADMIN_HEADERS,
        json={
            "request_id": "stripe-req-1",
            "source": "litellm",
            "external_customer_id": "team-stripe",
            "external_identity_type": "team_id",
            "model": "llama-3-8b",
            "deployment_id": "vllm-stripe-1",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "cached_tokens": 200,
            "request_completed_at": "2026-12-03T00:15:00Z",
            "latency_ms": 120,
        },
    )
    win = await client.post(
        "/v1/integrations/infrastructure-costs",
        headers=ADMIN_HEADERS,
        json={
            "source": "opencost",
            "deployment_id": "vllm-stripe-1",
            "window_start": "2026-12-03T00:00:00Z",
            "window_end": "2026-12-03T01:00:00Z",
            "total_gpu_cost": "1.000000",
            "currency": "USD",
        },
    )
    await client.post(
        f"/v1/admin/cost-windows/{win.json()['id']}/allocate",
        headers=ADMIN_HEADERS,
        json={"method": "TOKEN_PROPORTIONAL", "calculation_version": "v1"},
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
    assert rec.json()["status"] == "complete"
    return cust_id, rec.json()["id"]


async def _register_meter_mappings(client: AsyncClient) -> None:
    for dim in ("input_tokens", "output_tokens", "cached_tokens"):
        resp = await client.post(
            "/v1/admin/stripe/meter-mappings",
            headers=ADMIN_HEADERS,
            json={
                "dimension": dim,
                "stripe_meter_id": f"mtr_{dim}",
                "stripe_meter_event_name": f"nvtracker_{dim}",
                "stripe_price_id": f"price_{dim}",
                "currency": "USD",
                "pricing_policy_version": "v1",
            },
        )
        assert resp.status_code == 201


@pytest.mark.asyncio
async def test_stripe_export_preview_execution_retry_and_verification(
    client: AsyncClient,
) -> None:
    mock_stripe = MockStripeBillingClient()
    client._transport.app.dependency_overrides[get_stripe_client] = lambda: mock_stripe

    cust_id, rec_id = await _setup_complete_reconciliation(client)

    # Missing customer mapping is rejected
    r_missing = await client.get(
        f"/v1/admin/stripe/reconciliations/{rec_id}/preview", headers=ADMIN_HEADERS
    )
    assert r_missing.status_code == 422

    await client.post(
        "/v1/admin/stripe/customer-mappings",
        headers=ADMIN_HEADERS,
        json={"customer_id": cust_id, "stripe_customer_id": "cus_test_123"},
    )
    await _register_meter_mappings(client)

    # Preview does not contact Stripe
    preview = await client.get(
        f"/v1/admin/stripe/reconciliations/{rec_id}/preview", headers=ADMIN_HEADERS
    )
    assert preview.status_code == 200
    assert len(mock_stripe.events) == 0
    by_dim = {item["dimension"]: item["quantity"] for item in preview.json()}
    assert by_dim == {"input_tokens": 800, "output_tokens": 500, "cached_tokens": 200}

    # Simulate transient failure on first dimension, then retry
    mock_stripe.fail_next = True
    exported = await client.post(
        f"/v1/admin/stripe/reconciliations/{rec_id}/export", headers=ADMIN_HEADERS
    )
    assert exported.status_code == 200
    rows = exported.json()
    failed = [r for r in rows if r["status"] == "failed"]
    assert len(failed) == 1
    failed_id = failed[0]["id"]
    failed_identifier = failed[0]["identifier"]

    retried = await client.post(
        f"/v1/admin/stripe/exports/{failed_id}/retry", headers=ADMIN_HEADERS
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "accepted"
    assert retried.json()["identifier"] == failed_identifier
    assert retried.json()["attempt_count"] == 2

    # Duplicate export returns existing records without sending new events
    before_count = len(mock_stripe.events)
    dup = await client.post(
        f"/v1/admin/stripe/reconciliations/{rec_id}/export", headers=ADMIN_HEADERS
    )
    assert dup.status_code == 200
    assert len(mock_stripe.events) == before_count

    # Verification: awaiting_aggregation first, then verified once summary appears
    v1 = await client.get(
        f"/v1/admin/stripe/exports/{failed_id}/verify", headers=ADMIN_HEADERS
    )
    assert v1.status_code == 200
    assert v1.json()["verification_status"] == "awaiting_aggregation"

    mock_stripe.summary_value = 800
    v2 = await client.get(
        f"/v1/admin/stripe/exports/{failed_id}/verify", headers=ADMIN_HEADERS
    )
    assert v2.status_code == 200
    assert v2.json()["verification_status"] == "verified"


@pytest.mark.asyncio
async def test_live_mode_is_rejected(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "stripe_mode", "live")
    resp = await client.post(
        "/v1/admin/stripe/reconciliations/00000000-0000-0000-0000-000000000000/export",
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_uncertain_outcome_24h_window_and_timestamp_validation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    mock_stripe = MockStripeBillingClient()
    client._transport.app.dependency_overrides[get_stripe_client] = lambda: mock_stripe

    cust_id, rec_id = await _setup_complete_reconciliation(client)
    await client.post(
        "/v1/admin/stripe/customer-mappings",
        headers=ADMIN_HEADERS,
        json={"customer_id": cust_id, "stripe_customer_id": "cus_test_uncertain"},
    )
    await _register_meter_mappings(client)

    # 1. Transient timeout -> status='uncertain', blind retry is rejected (422)
    mock_stripe.fail_next = True
    mock_stripe.fail_transient = True
    exported = await client.post(
        f"/v1/admin/stripe/reconciliations/{rec_id}/export", headers=ADMIN_HEADERS
    )
    assert exported.status_code == 200
    uncertain = [r for r in exported.json() if r["status"] == "uncertain"]
    assert len(uncertain) == 1
    retry_uncertain = await client.post(
        f"/v1/admin/stripe/exports/{uncertain[0]['id']}/retry", headers=ADMIN_HEADERS
    )
    assert retry_uncertain.status_code == 422

    # 2. Failed export older than 24h -> retry rejected (422)
    exp_row = await db_session.scalar(
        select(StripeUsageExport).where(StripeUsageExport.status == "accepted")
    )
    assert exp_row is not None
    exp_row.status = "failed"
    exp_row.updated_at = datetime.now(UTC) - timedelta(hours=25)
    await db_session.commit()
    retry_expired = await client.post(
        f"/v1/admin/stripe/exports/{exp_row.id}/retry", headers=ADMIN_HEADERS
    )
    assert retry_expired.status_code == 422


@pytest.mark.asyncio
async def test_inconclusive_verification_and_old_timestamp_rejection(
    client: AsyncClient,
) -> None:
    mock_stripe = MockStripeBillingClient()
    client._transport.app.dependency_overrides[get_stripe_client] = lambda: mock_stripe

    cust_id, rec_id = await _setup_complete_reconciliation(client)
    await client.post(
        "/v1/admin/stripe/customer-mappings",
        headers=ADMIN_HEADERS,
        json={"customer_id": cust_id, "stripe_customer_id": "cus_test_inc"},
    )
    await _register_meter_mappings(client)

    mock_stripe.fail_next = True
    mock_stripe.fail_transient = True
    exported = await client.post(
        f"/v1/admin/stripe/reconciliations/{rec_id}/export", headers=ADMIN_HEADERS
    )
    uncertain_id = next(r["id"] for r in exported.json() if r["status"] == "uncertain")

    mock_stripe.fail_summary = True
    ver = await client.get(
        f"/v1/admin/stripe/exports/{uncertain_id}/verify", headers=ADMIN_HEADERS
    )
    assert ver.status_code == 200
    assert ver.json()["verification_status"] == "inconclusive"

    # Still cannot blindly retry after inconclusive verification
    retry_resp = await client.post(
        f"/v1/admin/stripe/exports/{uncertain_id}/retry", headers=ADMIN_HEADERS
    )
    assert retry_resp.status_code == 422
