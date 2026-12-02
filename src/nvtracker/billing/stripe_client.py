from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import stripe

from nvtracker.config import settings


class LiveModeRejectedError(Exception):
    """Raised when live-mode Stripe credentials or mode are used in Phase 3A."""


class StripeClientError(Exception):
    """Raised when Stripe returns an API error."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True)
class MeterEventResult:
    identifier: str
    response_ref: str


@dataclass(frozen=True)
class MeterSummaryResult:
    meter_id: str
    aggregated_value: int


class StripeBillingClient(Protocol):
    def create_meter_event(
        self,
        *,
        event_name: str,
        stripe_customer_id: str,
        value: int,
        identifier: str,
        timestamp: datetime,
    ) -> MeterEventResult:
        ...

    def get_meter_event_summaries(
        self,
        *,
        meter_id: str,
        stripe_customer_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> MeterSummaryResult:
        ...


def assert_test_mode() -> None:
    if settings.stripe_mode.lower() != "test":
        raise LiveModeRejectedError("Only STRIPE_MODE=test is permitted in Phase 3A")
    if settings.stripe_secret_key.startswith("sk_live_"):
        raise LiveModeRejectedError("Live Stripe secret keys (sk_live_*) are rejected")


class RealStripeBillingClient:
    """Official Stripe Python SDK client for Billing Meters (test-mode only)."""

    def __init__(self, api_key: str | None = None) -> None:
        assert_test_mode()
        key = api_key or settings.stripe_secret_key
        if not key or not key.startswith("sk_test_"):
            raise LiveModeRejectedError("A valid test-mode STRIPE_SECRET_KEY (sk_test_*) is required")
        self._client = stripe.StripeClient(key)

    def create_meter_event(
        self,
        *,
        event_name: str,
        stripe_customer_id: str,
        value: int,
        identifier: str,
        timestamp: datetime,
    ) -> MeterEventResult:
        try:
            res = self._client.billing.meter_events.create(
                params={
                    "event_name": event_name,
                    "payload": {
                        "stripe_customer_id": stripe_customer_id,
                        "value": str(value),
                    },
                    "identifier": identifier,
                    "timestamp": int(timestamp.timestamp()),
                }
            )
            return MeterEventResult(identifier=identifier, response_ref=str(res.identifier))
        except stripe.RateLimitError as exc:
            raise StripeClientError(str(exc), transient=True) from exc
        except stripe.APIConnectionError as exc:
            raise StripeClientError(str(exc), transient=True) from exc
        except stripe.StripeError as exc:
            raise StripeClientError(str(exc), transient=False) from exc

    def get_meter_event_summaries(
        self,
        *,
        meter_id: str,
        stripe_customer_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> MeterSummaryResult:
        try:
            summaries = self._client.billing.meters.list_event_summaries(
                meter_id,
                params={
                    "customer": stripe_customer_id,
                    "start_time": int(start_time.timestamp()),
                    "end_time": int(end_time.timestamp()),
                },
            )
            total = sum(int(item.aggregated_value) for item in summaries.data)
            return MeterSummaryResult(meter_id=meter_id, aggregated_value=total)
        except stripe.StripeError as exc:
            raise StripeClientError(str(exc), transient=True) from exc
