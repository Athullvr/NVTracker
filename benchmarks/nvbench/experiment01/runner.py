"""Execute preregistered held-out experiments and save raw synthetic results."""
import json
import time
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.experiment01.core import (
    CUSTOMERS,
    METHODS,
    aggregate,
    dataset,
    digest,
    fault,
    reference,
    run_method,
)

D = Decimal
RATES = (0, .05, .1, .2, .3, .5)
PATTERNS = ('random', 'customer', 'long', 'output', 'cache')
SEEDS = tuple(range(101, 121))
ROOT = Path('benchmarks/nvbench/experiment01/results')


def metrics(actual, ref, own, total, method, observed):
    delta = {c: actual['costs'][c] - ref['costs'][c] for c in CUSTOMERS}
    customer_l1 = sum(map(abs, delta.values()), D(0)) / total
    overall = (sum(map(abs, delta.values()), D(0)) + abs(actual['unresolved'] - ref['unresolved'])
               + abs(actual['idle'] - ref['idle'])) / total
    own_l1 = (sum((abs(actual['costs'][c] - own['costs'][c]) for c in CUSTOMERS), D(0))
              + abs(actual['unresolved'] - own['unresolved']) + abs(actual['idle'] - own['idle'])) / total
    cost_sum = sum(actual['costs'].values(), D(0))
    out = {'customer_l1': str(customer_l1), 'overall_l1': str(overall), 'own_policy_l1': str(own_l1),
           'customer_errors': {c: str(delta[c]) for c in CUSTOMERS},
           'mean_absolute_customer_error': str(sum(map(abs, delta.values()), D(0)) / len(CUSTOMERS)),
           'max_absolute_customer_error': str(max(map(abs, delta.values()))),
           'over_attributed': str(sum((x for x in delta.values() if x > 0), D(0))),
           'under_attributed': str(-sum((x for x in delta.values() if x < 0), D(0))),
           'unresolved': str(actual['unresolved']), 'idle': str(actual['idle']),
           'attributed_coverage': str(cost_sum / total),
           'conservation_error': str(total - cost_sum - actual['unresolved'] - actual['idle']),
           'states': actual['states'],
           'unsupported': ((method in ('request_coverage', 'workload_coverage', 'bounds')
               and any(x in ('unavailable', 'conflicting', 'unsupported') for x in actual['states'][:3]))
               or (method in ('weighted', 'vantage') and any(e['cached'] is None for e in observed)))}
    if actual['bounds'] is not None:
        out['bounds'] = {c: [str(x) for x in actual['bounds'][c]] for c in CUSTOMERS}
        out['reference_contained'] = {c: actual['bounds'][c][0] <= ref['costs'][c]
                                     <= actual['bounds'][c][1] for c in CUSTOMERS}
        out['average_interval_width'] = str(sum((v[1] - v[0] for v in actual['bounds'].values()), D(0)) / len(CUSTOMERS))
        out['reference_outside_interval'] = any(not x for x in out['reference_contained'].values())
        out['unsupported_certainty'] = (not out['unsupported'] and out['reference_outside_interval'])
    return out


def telemetry(data, degradation):
    counts = [aggregate(data['events'], i) for i in range(4)]
    if degradation == 'gap':
        counts[1]['gap'] = True
    if degradation == 'reset':
        counts[1]['reset'] = True
    if degradation == 'mismatch':
        counts[1]['aligned'] = False
    if degradation in ('overcount', 'undercount'):
        factor = D('1.2') if degradation == 'overcount' else D('.8')
        for k in ('request', 'input', 'output', 'cached'):
            counts[1][k] = int(D(counts[1][k]) * factor)
    return counts


def scenario(data, kind, rate, degradation='none', recovered=False):
    observed = fault(data, 'random' if kind == 'delayed' else kind, rate, data['seed'] * 1009 + 17)
    if recovered:
        observed = list(data['events'])
    if degradation == 'unknown_cache':
        observed = [dict(e) for e in observed]
        target = next(e for e in observed if e['window'] == 1)
        target['cached'] = None
    totals = telemetry(data, degradation)
    return observed, totals


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    rows, runtimes, fingerprints, complete_traces = [], {}, {}, {}
    for seed in SEEDS:
        data = dataset(seed)
        fingerprints[str(seed)] = digest(data)
        complete_traces[str(seed)] = data
        common = reference(data)
        own_refs = {m: reference(data, m) for m in METHODS}
        scenarios = [(k, r, 'none', False) for k in PATTERNS for r in RATES]
        scenarios += [('random', .2, x, False) for x in ('gap', 'reset', 'mismatch', 'overcount', 'undercount', 'unknown_cache')]
        scenarios += [('delayed', .2, 'none', False), ('delayed', .2, 'none', True)]
        for kind, rate, degradation, recovered in scenarios:
            observed, totals = scenario(data, kind, rate, degradation, recovered)
            row = {'seed': seed, 'pattern': kind, 'loss_rate': rate, 'telemetry': degradation,
                   'delayed_recovered': recovered, 'observed_events': len(observed),
                   'reference_events_for_evaluation_only': len(data['events']),
                   'realized_event_loss_fraction': str(D(len(data['events']) - len(observed)) / len(data['events'])),
                   'methods': {}}
            for method in METHODS:
                before = time.perf_counter_ns()
                result = run_method(method, observed, totals, data['costs'])
                runtimes.setdefault(method, []).append(time.perf_counter_ns() - before)
                row['methods'][method] = metrics(result, common, own_refs[method], sum(map(D, data['costs'])), method, observed)
            rows.append(row)
    payload = {'synthetic_only': True, 'reference': 'complete weighted policy, not physical GPU cost',
               'seeds': SEEDS, 'fingerprints': fingerprints, 'results': rows}
    (ROOT / 'complete_reference_traces.json').write_text(
        json.dumps({'synthetic_only': True, 'traces': complete_traces}, sort_keys=True, indent=2) + '\n')
    (ROOT / 'heldout.json').write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n')
    (ROOT / 'runtime.json').write_text(json.dumps({'units': 'nanoseconds per call',
        'nondeterministic_wall_clock': True, 'samples': runtimes}, sort_keys=True) + '\n')
    print('scenarios:', len(rows), 'seeds:', len(SEEDS))


if __name__ == '__main__':
    main()
