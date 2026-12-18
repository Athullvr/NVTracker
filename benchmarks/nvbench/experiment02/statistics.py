"""Predeclared paired seed-cluster analysis."""
import json
import random
import statistics
from pathlib import Path

ROOT = Path('benchmarks/nvbench/experiment02/results')


def main():
    data = json.loads((ROOT / 'heldout.json').read_text())
    patterns = ('random', 'customer', 'long', 'output', 'cache')
    rows = [r for r in data['results'] if r['requested_loss'] == .2 and r['degradation'] == 'none'
            and r['pattern'] in patterns and not r['recovered']]
    diffs = [statistics.mean(float(r['methods']['bounds']['loss_.25'])
        - float(r['methods']['weighted']['loss_.25']) for r in rows if r['seed'] == seed)
        for seed in data['seed_units']]
    obs = statistics.mean(diffs)
    rng = random.Random(20261220)
    perm = [statistics.mean(x * rng.choice((-1, 1)) for x in diffs) for _ in range(20000)]
    boot = sorted(statistics.mean(rng.choices(diffs, k=len(diffs))) for _ in range(10000))
    result = {'primary_comparison': 'P2 minus B3, mean decision loss with 0.25 abstention penalty',
        'seed_clusters': len(diffs), 'differences': diffs, 'mean_difference': obs,
        'bootstrap_ci_95_percentile': [boot[249], boot[9749]],
        'permutation_p_two_sided': (1 + sum(abs(x) >= abs(obs) for x in perm)) / 20001,
        'permutation_draws': 20000, 'bootstrap_draws': 10000, 'seed': 20261220,
        'practical_improvement_threshold': -0.10}
    (ROOT / 'statistics.json').write_text(json.dumps(result, sort_keys=True, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
