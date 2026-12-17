"""Generate machine-readable synthetic results: python -m benchmarks.nvbench.runners.run."""
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.baselines.production import production_weight
from benchmarks.nvbench.datasets.generate import fingerprint, generate
from benchmarks.nvbench.faults.inject import inject
from benchmarks.nvbench.oracle.reference import allocate, profit, revenue, weight

D = Decimal
METHODS = ('equal', 'token', 'weighted', 'vantage')


def run_policy(data, method):
    costs = {c: D(0) for c in data['rates']}
    revs = {c: D(0) for c in data['rates']}
    unknown = set()
    idle = unresolved = D(0)
    for e in data['events']:
        r = revenue(e, data['rates'][e['customer']])
        if r is None:
            unknown.add(e['customer'])
        else:
            revs[e['customer']] += r
        if method in ('weighted', 'token'):
            assert production_weight(e, method) == weight(e, method)
    for window in data['windows']:
        events = [e for e in data['events'] if e['window'] == window['id']]
        alloc, i, u = allocate(window['cost'], events, method)
        idle += i
        unresolved += u
        for customer, amount in alloc.items():
            costs[customer] += amount
    return costs, revs, idle, unresolved, unknown


def evaluate(complete, observed, method):
    ref_cost, ref_rev, _, _, _ = run_policy(complete, method)
    costs, revs, idle, unresolved, unknown = run_policy(observed, method)
    total = sum(ref_cost.values())
    deltas = {c: costs[c] - ref_cost[c] for c in costs}
    margins, flips = {}, []
    for c in costs:
        _, a = profit(revs[c], costs[c])
        _, b = profit(ref_rev[c], ref_cost[c])
        margins[c] = None if a is None or b is None or c in unknown else str(a - b)
        if c not in unknown and (revs[c] - costs[c] >= 0) != (ref_rev[c] - ref_cost[c] >= 0):
            flips.append(c)
    known_cost = sum(D(w['cost']) for w in observed['windows'])
    return {'customer_cost_delta': {c: str(v) for c, v in deltas.items()},
            'normalized_l1': str(sum(abs(v) for v in deltas.values()) / total) if total else None,
            'revenue_error': {c: None if c in unknown else str(revs[c] - ref_rev[c]) for c in revs},
            'margin_delta_percentage_points': margins, 'classification_flips': flips,
            'idle_cost': str(idle), 'unresolved_cost': str(unresolved),
            'conservation_error': str(known_cost - sum(costs.values()) - idle - unresolved),
            'unknown_revenue_customers': sorted(unknown)}


def main():
    data = generate()
    scenarios = [('random', r) for r in (0, .05, .1, .2, .3, .5)]
    scenarios += [(k, .2) for k in ('customer', 'workload', 'delayed')]
    scenarios += [(k, 0) for k in ('duplicate', 'conflict', 'missing_window', 'unknown_cache')]
    rows = []
    for kind, rate in scenarios:
        observed = inject(data, kind, rate)
        ids = Counter(e['id'] for e in observed['events'])
        rows.append({'fault': kind, 'rate': rate,
                     'synthetic_event_coverage': len(ids) / len(data['events']),
                     'duplicate_ids': sum(n - 1 for n in ids.values()),
                     'missing_cost_windows': len(data['windows']) - len(observed['windows']),
                     'missing_cost_amount_known_only_to_simulator': str(sum(
                         D(w['cost']) for w in data['windows']
                         if w['id'] not in {v['id'] for v in observed['windows']})),
                     'finalization_coverage': None,
                     'methods': {m: evaluate(data, observed, m) for m in METHODS}})
    out = {'synthetic_only': True, 'dataset_sha256': fingerprint(data), 'seed': data['seed'],
           'fault_seed': 502027, 'results': rows}
    directory = Path('benchmarks/nvbench/results')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'baseline.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n')
    (directory / 'complete_dataset.json').write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
    print('dataset sha256:', out['dataset_sha256'])


if __name__ == '__main__':
    main()
