"""Pure adjustment planning primitives; not an export or reconciliation lifecycle."""
from dataclasses import dataclass
from decimal import Decimal


class AdjustmentUnavailable(ValueError):
    """The evidence does not establish a safe proposed adjustment."""


@dataclass(frozen=True, order=True)
class BillingKey:
    """A stable billing dimension and its full pricing and meter identity."""

    dimension: str
    currency: str
    customer_ref: str
    meter_id: str
    event_name: str
    price_id: str
    unit_price: Decimal

    def __post_init__(self) -> None:
        if (not all((self.dimension, self.currency, self.customer_ref, self.meter_id,
                     self.event_name, self.price_id)) or not self.unit_price.is_finite()
                or self.unit_price < 0):
            raise ValueError("billing key must contain a complete non-negative price and mapping")


@dataclass(frozen=True)
class BilledQuantity:
    key: BillingKey
    quantity: int
    status: str

    def __post_init__(self) -> None:
        if type(self.quantity) is not int or self.quantity < 0:
            raise ValueError("quantity must be a non-negative integer")


@dataclass(frozen=True)
class ProposedAdjustment:
    key: BillingKey
    quantity_delta: int


def plan_adjustments(
    previous: list[BilledQuantity], desired: dict[BillingKey, int]
) -> tuple[ProposedAdjustment, ...]:
    """Compare confirmed exports with desired quantities; no financial side effects.

    Price or meter changes are separate keys and consequently separate reversal and
    charge proposals. A missing previous list means no previous export only when the
    caller has independently established that the ledger is complete. The function
    cannot establish source completeness or determine the status of external events.
    """
    totals: dict[BillingKey, int] = {}
    for item in previous:
        if item.status not in ("accepted", "verified"):
            raise AdjustmentUnavailable("Prior export outcome is not confirmed")
        totals[item.key] = totals.get(item.key, 0) + item.quantity
    for quantity in desired.values():
        if type(quantity) is not int or quantity < 0:
            raise ValueError("quantity must be a non-negative integer")
    return tuple(
        ProposedAdjustment(key, desired.get(key, 0) - totals.get(key, 0))
        for key in sorted(totals.keys() | desired.keys())
    )
