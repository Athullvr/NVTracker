"""Paired held-out synthetic profitability experiment."""
import json
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.experiment01.core import aggregate
from benchmarks.nvbench.experiment02.config import RATES
from benchmarks.nvbench.experiment02.dataset import CUSTOMERS, fingerprint, generate
from benchmarks.nvbench.experiment02.methods import METHODS, classify, evaluate
from benchmarks.nvbench.oracle.reference import allocate, revenue

D = Decimal
ROOT = Path('benchmarks/nvbench/experiment02/results')
SEEDS = tuple(range(3101, 3131))
RATES_LOSS = (0, .05, .1, .2, .3, .5)
PATTERNS = ('random', 'customer', 'long', 'output', 'cache')


def make_reference(data):
    costs = {c: D(0) for c in CUSTOMERS}
    for w in range(3):
        shares, _, _ = allocate(data['costs'][w], [e for e in data['events'] if e['window'] == w], 'weighted')
        for c, value in shares.items():
            costs[c] += value
    ref = {}
    for c in CUSTOMERS:
        rev = sum((revenue(e, RATES[c]) for e in data['events'] if e['customer'] == c), D(0))
        p = rev - costs[c]
        ref[c] = {'revenue': rev, 'cost': costs[c], 'profit': p,
                  'margin': p / rev * 100 if rev else None, 'decision': classify(p)}
    return ref


def scenario(data, pattern, rate, degradation, recovered=False):
    # The targeted customer differs from Experiment 01; rank locally, never passed to methods.
    import random

    shuffled = list(data['events'])
    random.Random(data['seed'] * 1013 + 31).shuffle(shuffled)
    if pattern == 'customer':
        shuffled.sort(key=lambda e: e['customer'] != 'marginal_profit')
    elif pattern in ('long', 'output', 'cache'):
        shuffled.sort(key=lambda e: e['workload'] != pattern)
    remove = {e['id'] for e in shuffled[:round(len(shuffled) * rate)]}
    observed = [dict(e) for e in data['events'] if e['id'] not in remove or recovered]
    totals = [aggregate(data['events'], i) for i in range(4)]
    costs = list(data['costs'])
    if degradation == 'missing_cost':
        costs[1] = None
    elif degradation == 'gap':
        totals[1]['gap'] = True
    elif degradation == 'reset':
        totals[1]['reset'] = True
    elif degradation == 'mismatch':
        totals[1]['aligned'] = False
    elif degradation in ('overcount', 'undercount'):
        factor = D('1.2') if degradation == 'overcount' else D('.8')
        for k in ('request', 'input', 'output', 'cached'):
            totals[1][k] = int(D(totals[1][k]) * factor)
    elif degradation == 'unknown_cache':
        next(e for e in observed if e['window'] == 1)['cached'] = None
    return observed, totals, costs


def score(out, reference):
    metrics = {'correct': 0, 'incorrect': 0, 'false_profitable': 0, 'false_unprofitable': 0,
               'definitive': 0, 'indeterminate': 0, 'unsupported': 0, 'per_customer': {},
               'revenue_absolute_error': {}, 'gross_profit_absolute_error': {}, 'gross_margin_discrepancy_pp': {},
               'bounds_containment': {}, 'profit_interval_width': {}, 'unsupported_certainty': 0}
    for c in CUSTOMERS:
        prediction = out['decision'][c]
        truth = reference[c]['decision']
        definitive = prediction in ('profitable', 'unprofitable', 'break_even')
        correct = definitive and prediction == truth
        fp = prediction == 'profitable' and truth != 'profitable'
        fu = prediction == 'unprofitable' and truth != 'unprofitable'
        metrics['definitive'] += definitive
        metrics['correct'] += correct
        metrics['incorrect'] += definitive and not correct
        metrics['false_profitable'] += fp
        metrics['false_unprofitable'] += fu
        metrics['indeterminate'] += prediction == 'indeterminate'
        metrics['unsupported'] += prediction == 'unsupported'
        metrics['per_customer'][c] = {'predicted': prediction, 'reference': truth,
            'false_profitable': fp, 'false_unprofitable': fu}
        rev = out['revenue'].get(c)
        prof = out['profit'].get(c)
        margin = out['margin'].get(c)
        metrics['revenue_absolute_error'][c] = str(abs(rev - reference[c]['revenue'])) if rev is not None else None
        metrics['gross_profit_absolute_error'][c] = str(abs(prof - reference[c]['profit'])) if prof is not None else None
        metrics['gross_margin_discrepancy_pp'][c] = str(margin - reference[c]['margin']) if margin is not None and reference[c]['margin'] is not None else None
        if c in out['bounds']:
            b = out['bounds'][c]
            contains = {name: b[name][0] <= reference[c][name] <= b[name][1]
                        for name in ('revenue', 'cost', 'profit')}
            if b['margin'][0] is not None and reference[c]['margin'] is not None:
                contains['margin'] = b['margin'][0] <= reference[c]['margin'] <= b['margin'][1]
            metrics['bounds_containment'][c] = contains
            metrics['profit_interval_width'][c] = str(b['profit'][1] - b['profit'][0])
            if definitive and not all(contains.values()):
                metrics['unsupported_certainty'] += 1
    metrics['classification_coverage'] = metrics['definitive'] / len(CUSTOMERS)
    metrics['accuracy_all_customers'] = metrics['correct'] / len(CUSTOMERS)
    metrics['accuracy_among_definitive'] = metrics['correct'] / metrics['definitive'] if metrics['definitive'] else None
    metrics['false_profitable_rate'] = metrics['false_profitable'] / len(CUSTOMERS)
    metrics['false_unprofitable_rate'] = metrics['false_unprofitable'] / len(CUSTOMERS)
    metrics['abstention_rate'] = (metrics['unsupported'] + metrics['indeterminate']) / len(CUSTOMERS)
    for penalty in ('.10', '.25', '.50'):
        other_wrong = metrics['incorrect'] - metrics['false_profitable'] - metrics['false_unprofitable']
        loss = (D(5) * metrics['false_profitable'] + metrics['false_unprofitable'] + other_wrong
                + D(penalty) * (metrics['unsupported'] + metrics['indeterminate'])) / len(CUSTOMERS)
        metrics['loss_' + penalty] = str(loss)
    metrics['unresolved'] = str(out['unresolved'])
    metrics['idle'] = str(out['idle'])
    metrics['estimates'] = {name: {c: str(value) if value is not None else None
                                  for c, value in out[name].items()}
                            for name in ('revenue', 'cost', 'profit', 'margin')}
    metrics['reported_bounds'] = {c: {name: [str(v) if v is not None else None for v in values]
                                      for name, values in bounds.items()}
                                  for c, bounds in out['bounds'].items()}
    metrics['known_cost'] = str(out['known_cost'])
    metrics['missing_cost'] = out['missing_cost']
    allocated = out.get('allocated_for_conservation', {})
    metrics['conservation_error_known'] = str(out['known_cost'] - sum(allocated.values(), D(0))
                                               - out['unresolved'] - out['idle'])
    return metrics


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    rows, traces, fingerprints, references = [], {}, {}, {}
    for seed in SEEDS:
        data = generate(seed)
        traces[str(seed)] = data
        fingerprints[str(seed)] = fingerprint(data)
        ref = make_reference(data)
        references[str(seed)] = {c: {k: str(v) if isinstance(v, D) else v
                                     for k, v in values.items()}
                                 for c, values in ref.items()}
        cases = [(p, r, 'none', False) for p in PATTERNS for r in RATES_LOSS]
        cases += [('random', .2, d, False) for d in ('missing_cost', 'unknown_cache', 'gap',
                    'reset', 'mismatch', 'overcount', 'undercount')]
        cases += [('delayed', .2, 'none', False), ('delayed', .2, 'none', True)]
        for pattern, rate, degradation, recovered in cases:
            observed, counters, costs = scenario(data, pattern, rate, degradation, recovered)
            row = {'seed': seed, 'pattern': pattern, 'requested_loss': rate, 'degradation': degradation,
                   'recovered': recovered, 'observed_count': len(observed),
                   'reference_count_for_evaluation_only': len(data['events']), 'methods': {}}
            for method in METHODS:
                row['methods'][method] = score(evaluate(method, observed, counters, costs), ref)
            rows.append(row)
    payload = {'synthetic_only': True, 'seed_units': SEEDS, 'fingerprints': fingerprints,
        'fixed_rates': RATES, 'results': rows}
    (ROOT / 'complete_reference_traces.json').write_text(json.dumps(
        {'synthetic_only': True, 'traces': traces}, sort_keys=True, indent=2) + '\n')
    (ROOT / 'reference_financials.json').write_text(json.dumps(
        {'synthetic_only': True, 'references': references}, sort_keys=True, indent=2) + '\n')
    (ROOT / 'heldout.json').write_text(json.dumps(payload, sort_keys=True, indent=2) + '\n')
    print('seeds:', len(SEEDS), 'paired scenarios:', len(rows))


if __name__ == '__main__':
    main()
