"""Multiple fixed-seed policy sensitivities; no production pipeline replay."""
import json
import random
import statistics
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.datasets.generate import fingerprint, generate
from benchmarks.nvbench.runners.run import METHODS, evaluate

D = Decimal
SEEDS = (101, 202, 303, 404, 505)


def main():
    rows = []
    for traffic in ('60-25-15', '90-9-1'):
        data = generate()
        if traffic == '90-9-1':
            for i, event in enumerate(data['events']):
                event['customer'] = 'alpha' if i < 90 else 'beta' if i < 99 else 'gamma'
        for fault in ('random', 'customer', 'rag', 'decode', 'cache'):
            for rate in ((0, .05, .1, .2, .3, .5) if fault == 'random' else (.2,)):
                per_method = {m: [] for m in METHODS}
                for seed in SEEDS:
                    observed = deepcopy(data)
                    eligible = [e for e in data['events'] if fault == 'random'
                                or (e['customer'] == 'alpha' if fault == 'customer'
                                    else e['workload'] == fault)]
                    removed = {e['id'] for e in random.Random(seed).sample(
                        eligible, round(len(eligible) * rate))}
                    observed['events'] = [e for e in observed['events'] if e['id'] not in removed]
                    for method in METHODS:
                        result = evaluate(data, observed, method)
                        deltas = [D(x) for x in result['customer_cost_delta'].values()]
                        result['maximum_absolute_customer_error'] = str(max(map(abs, deltas)))
                        result['over_attributed'] = str(sum((x for x in deltas if x > 0), D(0)))
                        result['under_attributed'] = str(-sum((x for x in deltas if x < 0), D(0)))
                        per_method[method].append({'seed': seed, **result})
                summary = {}
                for method, samples in per_method.items():
                    values = [float(x['normalized_l1']) for x in samples]
                    summary[method] = {'mean_normalized_l1': statistics.mean(values),
                        'median_normalized_l1': statistics.median(values),
                        'population_stddev_normalized_l1': statistics.pstdev(values),
                        'worst_normalized_l1': max(values), 'samples': samples}
                rows.append({'traffic': traffic, 'fingerprint': fingerprint(data), 'fault': fault,
                             'rate_within_group': rate, 'methods': summary})
    result = {'synthetic_only': True, 'seeds': SEEDS, 'results': rows,
              'finalization_coverage': None}
    Path('benchmarks/nvbench/results/expanded.json').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n')
    print('wrote', len(rows), 'experiment groups')


if __name__ == '__main__':
    main()
