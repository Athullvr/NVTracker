"""Figures from actual captures and simulated record removal."""
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path('benchmarks/nvbench/experiment03b')
RUNS = json.loads((ROOT / 'results/evaluation.json').read_text())['runs']


def save(fig, name):
    fig.tight_layout()
    for ext in ('svg', 'pdf'):
        fig.savefig(ROOT / 'figures' / f'{name}.{ext}')
    plt.close(fig)


def main():
    fig, ax = plt.subplots(); x = list(range(len(RUNS)))
    ax.bar([i-.2 for i in x], [r['gateway_usage']['prompt_tokens'] for r in RUNS], .4, label='LiteLLM prompt')
    ax.bar([i+.2 for i in x], [float(r['counter_delta']['sglang:prompt_tokens_total']) for r in RUNS], .4, label='SGLang prompt')
    ax.set_xticks(x, [r['seed'] for r in RUNS]); ax.set(xlabel='Run seed', ylabel='Prompt tokens', title='Real inference: gateway vs serving'); ax.legend(); save(fig, 'agreement')
    fig, ax = plt.subplots()
    for pattern in ('random', 'customer', 'long', 'output', 'repeat'):
        cases = [c for r in RUNS for c in r['cases'] if c['pattern'] == pattern and c['requested_loss'] > 0]
        ax.scatter([c['request_coverage'] for c in cases], [c['prompt_coverage'] for c in cases], label=pattern, alpha=.6)
    ax.plot([0,1],[0,1], '--', color='gray'); ax.set(xlabel='Request coverage', ylabel='Prompt-token coverage', title='Real inference; simulated log loss'); ax.legend(); save(fig,'coverage')
    fig, ax = plt.subplots(); rates = (.05,.1,.2,.3,.5)
    for pattern in ('random','customer','long','output','repeat'):
        values = []
        for rate in rates:
            cases = [c for r in RUNS for c in r['cases'] if c['pattern']==pattern and c['requested_loss']==rate]
            values.append(statistics.mean(c['assessment']=='missing' for c in cases))
        ax.plot([r*100 for r in rates],values, marker='o',label=pattern)
    ax.set(xlabel='Requested removal (%)', ylabel='Detection fraction', ylim=(0,1.1), title='Real inference; simulated log loss'); ax.legend(); save(fig,'detection')
    fig, ax=plt.subplots(); ax.bar(x, [float(r['serving_cached_tokens_delta']) for r in RUNS])
    ax.set_xticks(x,[r['seed'] for r in RUNS]); ax.set(xlabel='Run seed',ylabel='SGLang cached tokens',title='Real inference: cached token counter; gateway cache unknown'); save(fig,'cache')


if __name__ == '__main__':
    main()
