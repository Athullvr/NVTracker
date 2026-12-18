"""Generate research figures from held-out results (requires matplotlib)."""
import json
import statistics
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path('benchmarks/nvbench/experiment01')
DATA = json.loads((ROOT / 'results/heldout.json').read_text())['results']
LABELS = {'weighted': 'Workload-weighted', 'request': 'Request', 'token': 'Token',
          'vantage': 'Vantage-style daily', 'request_coverage': 'Request coverage',
          'workload_coverage': 'Workload coverage (P1)'}
COLORS = {'weighted': '#204a87', 'request': '#777777', 'token': '#9b59b6',
          'vantage': '#b45f06', 'request_coverage': '#15928a', 'workload_coverage': '#c33149'}
plt.rcParams.update({'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False,
                     'figure.dpi': 140, 'svg.fonttype': 'none'})


def select(**kw):
    return [r for r in DATA if all(r[k] == v for k, v in kw.items())]


def mean(rows, method, metric):
    return statistics.mean(float(r['methods'][method][metric]) for r in rows)


def save(name):
    plt.tight_layout()
    plt.savefig(ROOT / f'figures/{name}.svg', bbox_inches='tight')
    plt.savefig(ROOT / f'figures/{name}.pdf', bbox_inches='tight')
    plt.close()


def main():
    rates = (0, .05, .1, .2, .3, .5)
    common = {'telemetry': 'none', 'delayed_recovered': False}
    _, ax = plt.subplots(figsize=(7, 4.2))
    for m, label in LABELS.items():
        vals = [mean(select(pattern='random', loss_rate=r, **common), m, 'overall_l1') for r in rates]
        ax.plot([r * 100 for r in rates], vals, marker='o', label=label, color=COLORS[m], lw=1.8)
    ax.set(xlabel='Random request-event loss (%)', ylabel='Overall normalized L1 error',
           title='Synthetic policy reference: error and unresolved cost')
    ax.legend(frameon=False, ncol=2, fontsize=8)
    save('error_vs_loss')

    _, ax = plt.subplots(figsize=(7, 4.2))
    for m, label in LABELS.items():
        rows = [select(pattern='random', loss_rate=r, **common) for r in rates]
        ax.plot([mean(v, m, 'attributed_coverage') for v in rows],
                [mean(v, m, 'customer_l1') for v in rows], marker='o', label=label, color=COLORS[m])
    ax.set(xlabel='Attributed expenditure / total expenditure', ylabel='Customer normalized L1 error',
           title='Accuracy versus attribution coverage (random loss)')
    ax.legend(frameon=False, fontsize=8, ncol=2)
    save('accuracy_vs_coverage')

    patterns = ('random', 'customer', 'long', 'output', 'cache')
    _, ax = plt.subplots(figsize=(7, 4.2))
    for j, m in enumerate(('weighted', 'request_coverage', 'workload_coverage')):
        vals = [mean(select(pattern=p, loss_rate=.2, **common), m, 'overall_l1') for p in patterns]
        ax.bar([i + (j - 1) * .25 for i in range(len(patterns))], vals, .25,
               label=LABELS[m], color=COLORS[m])
    ax.set_xticks(range(len(patterns)), ['Random', 'Customer', 'Long', 'Output', 'Cache'])
    ax.set(ylabel='Overall normalized L1 error', title='Random and targeted loss at 20%')
    ax.legend(frameon=False, fontsize=8)
    save('random_vs_targeted')

    _, ax = plt.subplots(figsize=(7, 4.2))
    rows = select(pattern='customer', loss_rate=.2, **common)
    for j, m in enumerate(('weighted', 'request_coverage', 'workload_coverage')):
        for i, customer in enumerate(('alpha', 'beta', 'gamma', 'delta')):
            value = statistics.mean(float(r['methods'][m]['customer_errors'][customer]) for r in rows)
            ax.bar(i + (j - 1) * .25, value, .25, color=COLORS[m], label=LABELS[m] if i == 0 else None)
    ax.axhline(0, color='black', lw=.7)
    ax.set_xticks(range(4), ['alpha', 'beta', 'gamma', 'delta'])
    ax.set(ylabel='Allocated cost minus reference (synthetic USD)', title='Customer-targeted loss at 20%')
    ax.legend(frameon=False, fontsize=8)
    save('customer_over_under')

    _, ax = plt.subplots(figsize=(7, 4.2))
    conditions = ('none', 'gap', 'reset', 'mismatch', 'overcount', 'undercount')
    for j, m in enumerate(('weighted', 'request_coverage', 'workload_coverage')):
        vals = [mean(select(pattern='random', loss_rate=.2, telemetry=c, delayed_recovered=False), m,
                     'overall_l1') for c in conditions]
        ax.bar([i + (j - 1) * .25 for i in range(len(conditions))], vals, .25, label=LABELS[m], color=COLORS[m])
    ax.set_xticks(range(len(conditions)), ['Exact', 'Gap', 'Reset', 'Window', '+20%', '−20%'])
    ax.set(ylabel='Overall normalized L1 error', title='Sensitivity to simulated aggregate telemetry')
    ax.legend(frameon=False, fontsize=8)
    save('telemetry_degradation')


if __name__ == '__main__':
    main()
