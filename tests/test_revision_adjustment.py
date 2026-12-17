from decimal import Decimal

import pytest

from nvtracker.reconciliation.adjustment import (
    AdjustmentUnavailable,
    BilledQuantity,
    BillingKey,
    plan_adjustments,
)


def key(dimension, price='1', meter=None):
    return BillingKey(dimension, 'USD', 'customer', meter or dimension,
                      f'event-{dimension}', f'price-{dimension}', Decimal(price))


def test_signed_adjustments_and_zero():
    i, o, c = (key(x) for x in ('input', 'output', 'cached'))
    old = [BilledQuantity(i, 800, 'accepted'), BilledQuantity(o, 500, 'verified'),
           BilledQuantity(c, 200, 'accepted')]
    result = {x.key.dimension: x.quantity_delta for x in plan_adjustments(
        old, {i: 2600, o: 500, c: 0})}
    assert result == {'input': 1800, 'output': 0, 'cached': -200}


def test_mapping_and_rate_changes_do_not_net_different_prices():
    old, new = key('input', '1'), key('input', '2')
    result = {x.key.unit_price: x.quantity_delta for x in plan_adjustments(
        [BilledQuantity(old, 100, 'accepted')], {new: 100})}
    assert result == {Decimal(1): -100, Decimal(2): 100}


@pytest.mark.parametrize('status', ['pending', 'uncertain', 'failed', 'unknown'])
def test_unconfirmed_outcomes_block_planning(status):
    with pytest.raises(AdjustmentUnavailable):
        plan_adjustments([BilledQuantity(key('input'), 1, status)], {key('input'): 2})


def test_invalid_quantities_and_mapping_are_rejected():
    with pytest.raises(ValueError):
        BilledQuantity(key('input'), -1, 'accepted')
    with pytest.raises(ValueError):
        plan_adjustments([], {key('input'): True})
    with pytest.raises(ValueError):
        key('input', 'NaN')


def test_benchmark_positive_adjustment():
    keys = [key(x) for x in ('input', 'output', 'cached')]
    prior = [BilledQuantity(k, q, 'accepted') for k, q in zip(keys, (800, 500, 200), strict=True)]
    desired = dict(zip(keys, (2600, 1000, 400), strict=True))
    assert {x.key.dimension: x.quantity_delta for x in plan_adjustments(prior, desired)} == {
        'input': 1800, 'output': 500, 'cached': 200}
