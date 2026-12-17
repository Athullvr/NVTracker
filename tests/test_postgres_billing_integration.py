import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nvtracker.allocation.service import AllocationMethod, allocate_cost_window
from nvtracker.billing.service import (
    ExportPreconditionError,
    execute_reconciliation_export,
    retry_failed_export,
)
from nvtracker.billing.stripe_client import (
    MeterEventResult,
    MeterSummaryResult,
    StripeClientError,
)
from nvtracker.db.models import (
    CostAllocation,
    Customer,
    InfrastructureCostWindow,
    MarginReconciliation,
    StripeCustomerMapping,
    StripeMeterMapping,
    StripeUsageExport,
    UsageEvent,
)

PG_TEST_URL = os.getenv(
    "NVTRACKER_PG_TEST_URL",
    "postgresql+asyncpg://nvtracker:nvtracker@localhost:5433/nvtracker_test",
)


class _DeterministicMockStripe:
    def __init__(self, *, entered_event: asyncio.Event | None = None) -> None:
        self.events: list[dict[str, object]] = []
        self.fail_transient = False
        self.fail_definite = False
        self.summary_value = 0
        self.entered_event = entered_event
        self.proceed_event: asyncio.Event | None = None

    def create_meter_event(
        self,
        *,
        event_name: str,
        stripe_customer_id: str,
        value: int,
        identifier: str,
        timestamp: datetime,
    ) -> MeterEventResult:
        if self.entered_event is not None:
            self.entered_event.set()
        if self.fail_definite:
            self.fail_definite = False
            raise StripeClientError("Definite Stripe error", transient=False)
        if self.fail_transient:
            self.fail_transient = False
            raise StripeClientError("Timeout after acceptance", transient=True)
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
        return MeterSummaryResult(meter_id=meter_id, aggregated_value=self.summary_value)


async def _seed_reconciliation(
    session: AsyncSession, *, tag: str
) -> tuple[uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    period_start = now - timedelta(hours=1)
    period_end = now

    cust = Customer(name=f"pg-cust-{tag}")
    session.add(cust)
    await session.flush()

    session.add(
        StripeCustomerMapping(
            customer_id=cust.id,
            stripe_customer_id=f"cus_pg_{tag}",
        )
    )
    for dim in ("input_tokens", "output_tokens", "cached_tokens"):
        existing_meter = await session.scalar(
            select(StripeMeterMapping).where(
                StripeMeterMapping.dimension == dim,
                StripeMeterMapping.currency == "USD",
                StripeMeterMapping.pricing_policy_version == "v1",
            )
        )
        if existing_meter is None:
            session.add(
                StripeMeterMapping(
                    dimension=dim,
                    stripe_meter_id=f"mtr_{dim}",
                    stripe_meter_event_name=f"nvtracker_{dim}",
                    stripe_price_id=f"price_{dim}",
                    currency="USD",
                    pricing_policy_version="v1",
                )
            )

    session.add(
        UsageEvent(
            request_id=f"pg-req-{tag}",
            customer_id=cust.id,
            source="litellm",
            model="llama-3-8b",
            input_tokens=1000,
            output_tokens=500,
            cached_input_tokens=200,
            cached_tokens_known=True,
            request_completed_at=period_start + timedelta(minutes=15),
            duration_ms=100,
            status="completed",
        )
    )
    rec = MarginReconciliation(
        customer_id=cust.id,
        period_start=period_start,
        period_end=period_end,
        revenue=Decimal("10.000000"),
        allocated_infra_cost=Decimal("4.000000"),
        gross_profit=Decimal("6.000000"),
        gross_margin_pct=Decimal("60.0000"),
        currency="USD",
        allocation_calculation_version="v1",
        pricing_policy_version="v1",
        status="complete",
        snapshot_json={"cached_telemetry_complete": True, "total_prompt_tokens": 1000,
                       "total_output_tokens": 500, "known_cached_tokens": 200},
    )
    session.add(rec)
    await session.commit()
    return cust.id, rec.id


@pytest.mark.asyncio
async def test_postgres_concurrent_retry_with_for_update_prevents_duplicates() -> None:
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]

    try:
        async with session_factory() as setup_session:
            _, rec_id = await _seed_reconciliation(setup_session, tag=tag)

        # Export with definite failure on first dimension so one row is 'failed'
        mock_stripe = _DeterministicMockStripe()
        mock_stripe.fail_definite = True
        async with session_factory() as export_session:
            exports = await execute_reconciliation_export(
                export_session, reconciliation_id=rec_id, stripe_client=mock_stripe
            )

        failed_exp = next(e for e in exports if e.status == "failed")
        mock_stripe.events.clear()

        # Two independent sessions concurrently retry the same failed export
        async with session_factory() as s1, session_factory() as s2:
            r1, r2 = await asyncio.gather(
                retry_failed_export(s1, export_id=failed_exp.id, stripe_client=mock_stripe),
                retry_failed_export(s2, export_id=failed_exp.id, stripe_client=mock_stripe),
            )

        assert r1.status == "accepted"
        assert r2.status == "accepted"
        assert len(mock_stripe.events) == 1
        assert mock_stripe.events[0]["identifier"] == failed_exp.identifier
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(StripeUsageExport).where(
                    StripeUsageExport.stripe_customer_id == f"cus_pg_{tag}"
                )
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_partial_reconciliation_cannot_be_exported_and_concurrent_allocation() -> None:
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    now = datetime.now(UTC)

    try:
        async with session_factory() as s:
            cust = Customer(name=f"pg-audit-{tag}")
            s.add(cust)
            await s.flush()
            s.add(
                StripeCustomerMapping(
                    customer_id=cust.id, stripe_customer_id=f"cus_audit_{tag}"
                )
            )
            partial_rec = MarginReconciliation(
                customer_id=cust.id,
                period_start=now - timedelta(hours=1),
                period_end=now,
                revenue=Decimal("5.000000"),
                allocated_infra_cost=Decimal("0.000000"),
                gross_profit=Decimal("5.000000"),
                gross_margin_pct=None,
                currency="USD",
                allocation_calculation_version="v1",
                pricing_policy_version="v1",
                status="partial_missing_infra_cost",
            )
            s.add(partial_rec)
            win = InfrastructureCostWindow(
                source="opencost",
                deployment_id=f"vllm-audit-{tag}",
                window_start=now - timedelta(hours=1),
                window_end=now,
                total_gpu_cost=Decimal("4.000000"),
                currency="USD",
            )
            s.add(win)
            s.add(
                UsageEvent(
                    request_id=f"audit-req-{tag}",
                    customer_id=cust.id,
                    source="litellm",
                    model="llama-3-8b",
                    deployment_id=f"vllm-audit-{tag}",
                    input_tokens=100,
                    output_tokens=50,
                    cached_input_tokens=0,
                    request_completed_at=now - timedelta(minutes=30),
                    duration_ms=100,
                    status="completed",
                )
            )
            await s.commit()
            partial_rec_id = partial_rec.id
            win_id = win.id

        # Partial reconciliation must be rejected by Stripe export
        mock_stripe = _DeterministicMockStripe()
        async with session_factory() as exp_session:
            with pytest.raises(ExportPreconditionError):
                await execute_reconciliation_export(
                    exp_session, reconciliation_id=partial_rec_id, stripe_client=mock_stripe
                )

        # Allocation persists exactly once for the window
        async with session_factory() as a1:
            res = await allocate_cost_window(
                a1, window_id=win_id, method=AllocationMethod.TOKEN_PROPORTIONAL, calculation_version="v1"
            )
            assert res.created is True
            assert res.allocated_total == Decimal("4.000000")
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(CostAllocation).where(
                    CostAllocation.infrastructure_cost_window_id == win_id
                )
            )
            await cleanup.execute(
                delete(InfrastructureCostWindow).where(InfrastructureCostWindow.id == win_id)
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_concurrent_first_export_is_idempotent() -> None:
    engine = create_async_engine(PG_TEST_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    try:
        async with factory() as setup:
            _, rec_id = await _seed_reconciliation(setup, tag=tag)
        mock = _DeterministicMockStripe()
        async with factory() as first, factory() as second:
            a, b = await asyncio.gather(
                execute_reconciliation_export(first, reconciliation_id=rec_id, stripe_client=mock),
                execute_reconciliation_export(second, reconciliation_id=rec_id, stripe_client=mock),
            )
        assert {x.identifier for x in a} == {x.identifier for x in b}
        assert {x.dimension: x.quantity for x in a} == {
            'input_tokens': 800, 'output_tokens': 500, 'cached_tokens': 200}
        assert len(mock.events) == 3
        assert len({x['identifier'] for x in mock.events}) == 3
    finally:
        async with factory() as cleanup:
            await cleanup.execute(delete(StripeUsageExport).where(
                StripeUsageExport.stripe_customer_id == f'cus_pg_{tag}'))
            await cleanup.commit()
        await engine.dispose()
