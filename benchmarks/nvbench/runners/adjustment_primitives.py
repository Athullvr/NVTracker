"""Synthetic, pure-function comparison. Does not execute revision or export services."""
import json
from decimal import Decimal
from pathlib import Path

from nvtracker.reconciliation.adjustment import BilledQuantity, BillingKey, plan_adjustments


def main():
    names = ('input_tokens', 'output_tokens', 'cached_tokens')
    keys = [BillingKey(n, 'USD', 'synthetic', n, n, n, Decimal(1)) for n in names]
    old = [BilledQuantity(k, q, 'accepted') for k, q in zip(keys, (800, 500, 200), strict=True)]
    desired = dict(zip(keys, (2600, 1000, 400), strict=True))
    result = {'synthetic_only': True, 'scope': 'pure adjustment primitive only',
              'old': dict(zip(names, (800, 500, 200), strict=True)),
              'desired': dict(zip(names, (2600, 1000, 400), strict=True)),
              'proposed': {x.key.dimension: x.quantity_delta for x in plan_adjustments(old, desired)},
              'billing_calls': 0, 'revision_replay_performed': False}
    Path('benchmarks/nvbench/results/adjustment_primitives_5b2.json').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
