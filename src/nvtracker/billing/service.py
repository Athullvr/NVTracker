import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.billing.stripe_client import (
    StripeBillingClient,
    StripeClientError,
    assert_test_mode,
)
from nvtracker.db.models import (
    MarginReconciliation,
    StripeCustomerMapping,
    StripeMeterMapping,
    StripeUsageExport,
)
from nvtracker.financial.coordination import acquire_financial_lock

BILLABLE_DIMENSIONS = ("input_tokens", "output_tokens", "cached_tokens")
STRIPE_MAX_PAST_AGE = timedelta(days=35)
STRIPE_MAX_FUTURE_SKEW = timedelta(minutes=5)
STRIPE_IDEMPOTENCY_WINDOW = timedelta(hours=24)


class ExportPreconditionError(Exception):
    """Raised when a reconciliation or mapping is not eligible for Stripe export."""


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def compute_billable_quantities(
    db: AsyncSession, rec: MarginReconciliation
) -> dict[str, int]:
    """Read frozen quantities; never reconstruct them from mutable usage rows."""
    snapshot = rec.snapshot_json
    error = "Reconciliation snapshot lacks valid immutable billing quantities"
    if not isinstance(snapshot, dict) or type(snapshot.get("cached_telemetry_complete")) is not bool:
        raise ExportPreconditionError(error)
    cached_telemetry_complete = snapshot["cached_telemetry_complete"]
    version = snapshot.get("billing_quantities_version")
    if "billing_quantities_version" in snapshot or "billing_quantities" in snapshot:
        if type(version) is not int or version != 1:
            raise ExportPreconditionError(error)
        values = snapshot.get("billing_quantities")
        if not isinstance(values, dict) or set(values) != set(BILLABLE_DIMENSIONS):
            raise ExportPreconditionError(error)
        if any(type(values[dim]) is not int or values[dim] < 0 for dim in BILLABLE_DIMENSIONS):
            raise ExportPreconditionError(error)
        quantities = {dim: values[dim] for dim in BILLABLE_DIMENSIONS}
    else:
        # RC1 snapshots contain enough immutable aggregates only when all cache is known.
        prompt = snapshot.get("total_prompt_tokens")
        output = snapshot.get("total_output_tokens")
        cached = snapshot.get("known_cached_tokens")
        if (not cached_telemetry_complete or any(type(v) is not int or v < 0
                for v in (prompt, output, cached)) or cached > prompt):
            raise ExportPreconditionError(error)
        quantities = {"input_tokens": prompt - cached, "output_tokens": output,
                      "cached_tokens": cached}

    if not cached_telemetry_complete:
        input_map = await db.scalar(
            select(StripeMeterMapping).where(
                StripeMeterMapping.dimension == "input_tokens",
                StripeMeterMapping.currency == rec.currency,
                StripeMeterMapping.pricing_policy_version == rec.pricing_policy_version,
                StripeMeterMapping.active.is_(True),
            )
        )
        cached_map = await db.scalar(
            select(StripeMeterMapping).where(
                StripeMeterMapping.dimension == "cached_tokens",
                StripeMeterMapping.currency == rec.currency,
                StripeMeterMapping.pricing_policy_version == rec.pricing_policy_version,
                StripeMeterMapping.active.is_(True),
            )
        )
        if (
            input_map is None
            or cached_map is None
            or input_map.stripe_price_id != cached_map.stripe_price_id
            or input_map.stripe_meter_id != cached_map.stripe_meter_id
            or input_map.stripe_meter_event_name != cached_map.stripe_meter_event_name
        ):
            raise ExportPreconditionError(
                "Cannot export usage with unknown cached tokens unless input and cached Stripe prices are equivalent"
            )

    return quantities


async def preview_reconciliation_exports(
    db: AsyncSession, reconciliation_id: uuid.UUID
) -> list[dict[str, object]]:
    """Preview eligible Stripe meter exports without contacting Stripe."""
    rec = await db.scalar(
        select(MarginReconciliation).where(MarginReconciliation.id == reconciliation_id)
    )
    if rec is None:
        raise ExportPreconditionError("MarginReconciliation not found")
    if rec.status != "complete":
        raise ExportPreconditionError(
            f"Cannot export incomplete reconciliation (status={rec.status})"
        )
    _validate_stripe_timestamp(rec.period_end)

    cust_map = await db.scalar(
        select(StripeCustomerMapping).where(
            StripeCustomerMapping.customer_id == rec.customer_id,
            StripeCustomerMapping.active.is_(True),
        )
    )
    if cust_map is None:
        raise ExportPreconditionError("Missing active StripeCustomerMapping for customer")

    quantities = await compute_billable_quantities(db, rec)
    existing = (await db.execute(select(StripeUsageExport).where(
        StripeUsageExport.reconciliation_id == reconciliation_id
    ))).scalars().all()
    if existing and (len(existing) != len(BILLABLE_DIMENSIONS) or any(
        item.dimension not in quantities or item.quantity != quantities[item.dimension]
        for item in existing
    )):
        raise ExportPreconditionError("Existing exports conflict with reconciliation snapshot")
    preview: list[dict[str, object]] = []
    for dim in BILLABLE_DIMENSIONS:
        meter_map = await db.scalar(
            select(StripeMeterMapping).where(
                StripeMeterMapping.dimension == dim,
                StripeMeterMapping.currency == rec.currency,
                StripeMeterMapping.pricing_policy_version == rec.pricing_policy_version,
                StripeMeterMapping.active.is_(True),
            )
        )
        if meter_map is None:
            raise ExportPreconditionError(
                f"Missing active StripeMeterMapping for dimension={dim}, "
                f"currency={rec.currency}, version={rec.pricing_policy_version}"
            )
        preview.append(
            {
                "dimension": dim,
                "identifier": f"nvt_{rec.id}_{dim}",
                "stripe_customer_id": cust_map.stripe_customer_id,
                "meter_event_name": meter_map.stripe_meter_event_name,
                "quantity": quantities[dim],
            }
        )
    return preview


async def execute_reconciliation_export(
    db: AsyncSession,
    *,
    reconciliation_id: uuid.UUID,
    stripe_client: StripeBillingClient,
) -> list[StripeUsageExport]:
    """Create ledger records and export validated usage dimensions to Stripe (test-mode)."""
    assert_test_mode()
    await acquire_financial_lock(db)
    rec = await db.scalar(
        select(MarginReconciliation).where(
            MarginReconciliation.id == reconciliation_id
        ).with_for_update()
    )
    if rec is None:
        raise ExportPreconditionError("MarginReconciliation not found")
    if rec.status != "complete":
        raise ExportPreconditionError(
            f"Cannot export incomplete reconciliation (status={rec.status})"
        )
    _validate_stripe_timestamp(rec.period_end)

    cust_map = await db.scalar(
        select(StripeCustomerMapping).where(
            StripeCustomerMapping.customer_id == rec.customer_id,
            StripeCustomerMapping.active.is_(True),
        )
    )
    if cust_map is None:
        raise ExportPreconditionError("Missing active StripeCustomerMapping for customer")

    existing = (
        await db.execute(
            select(StripeUsageExport).where(
                StripeUsageExport.reconciliation_id == reconciliation_id
            )
        )
    ).scalars().all()
    if existing:
        # Release the reservation lock before returning to the caller.
        await db.commit()
        return list(existing)

    quantities = await compute_billable_quantities(db, rec)
    exports: list[StripeUsageExport] = []
    for dim in BILLABLE_DIMENSIONS:
        meter_map = await db.scalar(
            select(StripeMeterMapping).where(
                StripeMeterMapping.dimension == dim,
                StripeMeterMapping.currency == rec.currency,
                StripeMeterMapping.pricing_policy_version == rec.pricing_policy_version,
                StripeMeterMapping.active.is_(True),
            )
        )
        if meter_map is None:
            raise ExportPreconditionError(
                f"Missing active StripeMeterMapping for dimension={dim}"
            )
        exports.append(
            StripeUsageExport(
                reconciliation_id=rec.id,
                customer_id=rec.customer_id,
                stripe_customer_id=cust_map.stripe_customer_id,
                dimension=dim,
                meter_event_name=meter_map.stripe_meter_event_name,
                identifier=f"nvt_{rec.id}_{dim}",
                quantity=quantities[dim],
                usage_timestamp=_ensure_utc(rec.period_end),
                status="pending",
                attempt_count=0,
            )
        )

    db.add_all(exports)
    await db.commit()
    for exp in exports:
        await _send_export_record(db, exp, stripe_client)
    return exports


def _validate_stripe_timestamp(ts: datetime) -> None:
    now = datetime.now(UTC)
    ts_utc = _ensure_utc(ts)
    if ts_utc < now - STRIPE_MAX_PAST_AGE:
        raise ExportPreconditionError(
            "Usage timestamp is older than Stripe's 35-day meter-event window"
        )
    if ts_utc > now + STRIPE_MAX_FUTURE_SKEW:
        raise ExportPreconditionError(
            "Usage timestamp is more than 5 minutes in the future"
        )


async def _send_export_record(
    db: AsyncSession, exp: StripeUsageExport, stripe_client: StripeBillingClient
) -> None:
    _validate_stripe_timestamp(exp.usage_timestamp)
    exp.attempt_count += 1
    try:
        res = stripe_client.create_meter_event(
            event_name=exp.meter_event_name,
            stripe_customer_id=exp.stripe_customer_id,
            value=exp.quantity,
            identifier=exp.identifier,
            timestamp=exp.usage_timestamp,
        )
        exp.status = "accepted"
        exp.stripe_response_ref = res.response_ref
        exp.last_error = None
    except StripeClientError as exc:
        exp.status = "uncertain" if exc.transient else "failed"
        exp.last_error = str(exc)[:500]
    await acquire_financial_lock(db)
    await db.commit()
    await db.refresh(exp)


async def retry_failed_export(
    db: AsyncSession, *, export_id: uuid.UUID, stripe_client: StripeBillingClient
) -> StripeUsageExport:
    assert_test_mode()
    await acquire_financial_lock(db)
    exp = await db.scalar(
        select(StripeUsageExport).where(StripeUsageExport.id == export_id).with_for_update()
    )
    if exp is None:
        raise ExportPreconditionError("StripeUsageExport not found")
    if exp.status == "uncertain":
        raise ExportPreconditionError(
            "Cannot blindly retry uncertain export; verify meter summaries first"
        )
    if exp.status != "failed":
        return exp
    if datetime.now(UTC) - _ensure_utc(exp.updated_at) > STRIPE_IDEMPOTENCY_WINDOW:
        raise ExportPreconditionError(
            "Cannot retry export after Stripe's 24-hour idempotency window"
        )
    await _send_export_record(db, exp, stripe_client)
    return exp


async def verify_export_in_stripe(
    db: AsyncSession, *, export_id: uuid.UUID, stripe_client: StripeBillingClient
) -> dict[str, object]:
    assert_test_mode()
    exp = await db.scalar(select(StripeUsageExport).where(StripeUsageExport.id == export_id))
    if exp is None:
        raise ExportPreconditionError("StripeUsageExport not found")
    if exp.status not in ("accepted", "verified", "uncertain"):
        return {"export_id": str(exp.id), "verification_status": exp.status}

    rec = await db.scalar(
        select(MarginReconciliation).where(MarginReconciliation.id == exp.reconciliation_id)
    )
    meter_map = await db.scalar(
        select(StripeMeterMapping).where(
            StripeMeterMapping.dimension == exp.dimension,
            StripeMeterMapping.currency == rec.currency,
            StripeMeterMapping.pricing_policy_version == rec.pricing_policy_version,
        )
    )
    try:
        summary = stripe_client.get_meter_event_summaries(
            meter_id=meter_map.stripe_meter_id,
            stripe_customer_id=exp.stripe_customer_id,
            start_time=_ensure_utc(rec.period_start),
            end_time=_ensure_utc(rec.period_end),
        )
    except StripeClientError as exc:
        return {
            "export_id": str(exp.id),
            "verification_status": "inconclusive",
            "error": str(exc),
        }
    if summary.aggregated_value >= exp.quantity and exp.quantity > 0:
        await acquire_financial_lock(db)
        exp.status = "verified"
        await db.commit()
        await db.refresh(exp)
        return {
            "export_id": str(exp.id),
            "verification_status": "verified",
            "aggregated_value": summary.aggregated_value,
        }
    return {
        "export_id": str(exp.id),
        "verification_status": "awaiting_aggregation",
        "aggregated_value": summary.aggregated_value,
    }
