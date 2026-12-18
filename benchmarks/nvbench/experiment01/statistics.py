"""Predeclared seed-cluster bootstrap and paired sign-flip test."""
import json
import random
import statistics
from pathlib import Path

ROOT = Path('benchmarks/nvbench/experiment01/results')


def main():
    data = json.loads((ROOT / 'heldout.json').read_text())
    rows = [r for r in data['results'] if r['loss_rate'] == .2 and r['telemetry'] == 'none'
            and not r['delayed_recovered'] and r['pattern'] in ('random', 'customer', 'long', 'output', 'cache')]
    differences = [statistics.mean(float(r['methods']['workload_coverage']['overall_l1'])
                   - float(r['methods']['weighted']['overall_l1']) for r in rows if r['seed'] == seed)
                   for seed in data['seeds']]
    observed = statistics.mean(differences)
    rng = random.Random(20261219)
    permutation = [statistics.mean(x * rng.choice((-1, 1)) for x in differences) for _ in range(20000)]
    p = (sum(abs(x) >= abs(observed) for x in permutation) + 1) / (len(permutation) + 1)
    bootstrap = sorted(statistics.mean(rng.choices(differences, k=len(differences))) for _ in range(10000))
    result = {'comparison': 'P1 minus B3, overall normalized L1', 'scenario_clusters': len(differences),
              'seed_level_differences': differences, 'mean_difference': observed,
              'bootstrap_ci_95_percentile': [bootstrap[249], bootstrap[9749]],
              'permutation_p_two_sided': p, 'permutation_draws': 20000,
              'bootstrap_draws': 10000, 'random_seed': 20261219,
              'practical_improvement_threshold': -0.05}
    (ROOT / 'statistics.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
