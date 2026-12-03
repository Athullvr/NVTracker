import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nvtracker.billing.service import (
    ExportPreconditionError,
    execute_reconciliation_export,
    retry_failed_export,
    verify_export_in_stripe,
)
from nvtracker.billing.stripe_client import (
    MeterEventResult,
    MeterSummaryResult,
    StripeClientError,
)
from nvtracker.db.models import (
    Customer,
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
async def test_postgres_uncertain_export_and_verification() -> None:
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]

    try:
        async with session_factory() as setup_session:
            _, rec_id = await _seed_reconciliation(setup_session, tag=tag)

        mock_stripe = _DeterministicMockStripe()
        mock_stripe.fail_transient = True
        async with session_factory() as export_session:
            exports = await execute_reconciliation_export(
                export_session, reconciliation_id=rec_id, stripe_client=mock_stripe
            )

        uncertain_exp = next(e for e in exports if e.status == "uncertain")

        # Blind retry must be rejected
        async with session_factory() as retry_session:
            with pytest.raises(ExportPreconditionError):
                await retry_failed_export(
                    retry_session, export_id=uncertain_exp.id, stripe_client=mock_stripe
                )

        # Verification succeeds once Stripe summary reflects the quantity
        mock_stripe.summary_value = uncertain_exp.quantity
        async with session_factory() as verify_session:
            res = await verify_export_in_stripe(
                verify_session, export_id=uncertain_exp.id, stripe_client=mock_stripe
            )
        assert res["verification_status"] == "verified"
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(StripeUsageExport).where(
                    StripeUsageExport.stripe_customer_id == f"cus_pg_{tag}"
                )
            )
            await cleanup.commit()
        await engine.dispose()
