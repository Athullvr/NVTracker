import os
import uuid
from datetime import UTC, datetime

import pytest

from nvtracker.billing.stripe_client import RealStripeBillingClient, StripeClientError

RUN_STRIPE_LIVE = os.getenv("NVTRACKER_RUN_STRIPE_LIVE") == "1"


@pytest.mark.stripe_live
@pytest.mark.skipif(
    not RUN_STRIPE_LIVE,
    reason="Set NVTRACKER_RUN_STRIPE_LIVE=1 with STRIPE_SECRET_KEY=sk_test_... to run",
)
def test_stripe_live_meter_event_and_idempotency() -> None:
    key = os.getenv("STRIPE_SECRET_KEY", "")
    if not key.startswith("sk_test_"):
        pytest.fail("STRIPE_SECRET_KEY must be a valid sk_test_* key")

    customer_id = os.getenv("NVTRACKER_STRIPE_TEST_CUSTOMER_ID", "")
    event_name = os.getenv("NVTRACKER_STRIPE_TEST_METER_EVENT", "nvtracker_input_tokens")
    if not customer_id:
        pytest.fail("NVTRACKER_STRIPE_TEST_CUSTOMER_ID is required for live Stripe test")

    client = RealStripeBillingClient(api_key=key)
    identifier = f"nvt_live_test_{uuid.uuid4().hex[:12]}"
    ts = datetime.now(UTC)

    res1 = client.create_meter_event(
        event_name=event_name,
        stripe_customer_id=customer_id,
        value=100,
        identifier=identifier,
        timestamp=ts,
    )
    assert res1.identifier == identifier

    # Duplicate submission with identical identifier
    res2 = client.create_meter_event(
        event_name=event_name,
        stripe_customer_id=customer_id,
        value=100,
        identifier=identifier,
        timestamp=ts,
    )
    assert res2.identifier == identifier

    # Invalid event name should raise StripeClientError
    with pytest.raises(StripeClientError):
        client.create_meter_event(
            event_name="nonexistent_meter_event_xyz",
            stripe_customer_id=customer_id,
            value=10,
            identifier=f"nvt_invalid_{uuid.uuid4().hex[:8]}",
            timestamp=ts,
        )
