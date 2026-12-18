"""Plots of real inference captures with simulated record removal."""
import json
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path('benchmarks/nvbench/experiment03')
runs = json.loads((ROOT / 'results/evaluation.json').read_text())['runs']


def save(fig, name):
    fig.tight_layout()
    for ext in ('svg', 'pdf'):
        fig.savefig(ROOT / 'figures' / f'{name}.{ext}')
    plt.close(fig)


def main():
    fig, ax = plt.subplots(); x = list(range(len(runs)))
    ax.bar([i-.2 for i in x], [r['successful_requests'] for r in runs], .4, label='Client response ledger')
    ax.bar([i+.2 for i in x], [int(r['counter_delta']['nvbench_completed_total']) for r in runs], .4, label='Serving wrapper counter')
    ax.set_xticks(x, [r['seed'] for r in runs]); ax.set(xlabel='Held-out run seed', ylabel='Requests', title='Real inference: completed requests'); ax.legend(); save(fig, 'requests')
    fig, ax = plt.subplots()
    ax.plot(x, [r['request_ledger_totals']['prompt_tokens'] for r in runs], 'o-', label='Response prompt')
    ax.plot(x, [int(r['counter_delta']['nvbench_prompt_tokens_total']) for r in runs], 'x--', label='Counter prompt')
    ax.plot(x, [r['request_ledger_totals']['completion_tokens'] for r in runs], 'o-', label='Response output')
    ax.plot(x, [int(r['counter_delta']['nvbench_output_tokens_total']) for r in runs], 'x--', label='Counter output')
    ax.set_xticks(x, [r['seed'] for r in runs]); ax.set(xlabel='Held-out run seed', ylabel='Tokens', title='Real inference: recorded token totals'); ax.legend(); save(fig, 'tokens')
    fig, ax = plt.subplots()
    for pattern in ('random', 'customer', 'long'):
        points = [c for r in runs for c in r['cases'] if c['pattern'] == pattern and c['requested_loss'] > 0]
        ax.scatter([c['request_coverage'] for c in points], [c['token_coverage'] for c in points], label=pattern, alpha=.6)
    ax.plot([0,1],[0,1],color='gray',linestyle='--'); ax.set(xlabel='Request coverage', ylabel='Prompt + output token coverage', title='Real inference; simulated log loss'); ax.legend(); save(fig, 'coverage')
    fig, ax = plt.subplots(); rates=(.05,.1,.2,.3,.5)
    for pattern in ('random','customer','long'):
        values=[]
        for rate in rates:
            cases=[c for r in runs for c in r['cases'] if c['pattern']==pattern and c['requested_loss']==rate]
            values.append(sum(c['assessment']=='missing' for c in cases)/len(cases))
        ax.plot([x*100 for x in rates], values, marker='o', label=pattern)
    ax.set(xlabel='Requested record removal (%)', ylabel='Detection fraction', ylim=(0,1.1), title='Real inference; simulated log loss (5 runs)'); ax.legend(); save(fig,'detection')


if __name__ == '__main__':
    main()
