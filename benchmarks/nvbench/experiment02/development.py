"""Development-only workload measurements used to set constant rate cards."""
import json
import statistics
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.experiment02.dataset import CUSTOMERS, generate
from benchmarks.nvbench.oracle.reference import allocate, revenue


def main():
    samples = {c: [] for c in CUSTOMERS}
    for seed in range(2001, 2009):
        data = generate(seed)
        costs = {c: Decimal(0) for c in CUSTOMERS}
        for w in range(3):
            allocated, _, _ = allocate(data['costs'][w], [e for e in data['events'] if e['window'] == w], 'weighted')
            for c, amount in allocated.items():
                costs[c] += amount
        for c in CUSTOMERS:
            raw_rev = sum((revenue(e, ('10', '20', '2')) for e in data['events'] if e['customer'] == c), Decimal(0))
            samples[c].append({'cost': float(costs[c]), 'revenue_at_base_rates': float(raw_rev)})
    summary = {c: {'mean_cost': statistics.mean(x['cost'] for x in samples[c]),
                   'mean_base_revenue': statistics.mean(x['revenue_at_base_rates'] for x in samples[c])}
               for c in CUSTOMERS}
    Path('benchmarks/nvbench/experiment02/results/development.json').write_text(
        json.dumps({'seeds': list(range(2001, 2009)), 'samples': samples, 'summary': summary}, indent=2, sort_keys=True) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
