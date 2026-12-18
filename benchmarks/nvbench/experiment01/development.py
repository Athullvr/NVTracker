"""Separate development fixtures; not included in held-out hypothesis test."""
import json
from pathlib import Path

from benchmarks.nvbench.experiment01.core import (
    METHODS,
    aggregate,
    dataset,
    digest,
    fault,
    run_method,
)


def main():
    rows = []
    for seed in (1, 2, 3, 4):
        data = dataset(seed)
        observed = fault(data, 'random', .2, seed * 1009 + 17)
        totals = [aggregate(data['events'], i) for i in range(4)]
        results = {}
        for method in METHODS:
            r = run_method(method, observed, totals, data['costs'])
            results[method] = {'costs': {k: str(v) for k, v in r['costs'].items()},
                               'unresolved': str(r['unresolved']), 'idle': str(r['idle'])}
        rows.append({'seed': seed, 'dataset_sha256': digest(data), 'methods': results})
    Path('benchmarks/nvbench/experiment01/results/development.json').write_text(
        json.dumps({'synthetic_only': True, 'results': rows}, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    main()
