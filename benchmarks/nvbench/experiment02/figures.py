"""Render figures from saved synthetic results; no model inputs are changed."""
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path('benchmarks/nvbench/experiment02')
ROWS = json.loads((ROOT / 'results/heldout.json').read_text())['results']
METHODS = ('request', 'token', 'weighted', 'vantage', 'request_coverage', 'workload_coverage', 'bounds', 'abstain')
LABEL = dict(zip(METHODS, ('Request', 'Token', 'Weighted', 'Vantage-style', 'Request coverage', 'Workload coverage', 'Bounds', 'Always abstain')))
plt.rcParams.update({'font.size': 9, 'axes.spines.top': False, 'axes.spines.right': False, 'svg.fonttype': 'none'})


def mean(rows, method, key):
    values = [float(r['methods'][method][key]) for r in rows if r['methods'][method][key] is not None]
    return statistics.mean(values) if values else float('nan')


def select(**kwargs):
    return [r for r in ROWS if all(r[k] == v for k, v in kwargs.items())]


def save(fig, name):
    fig.suptitle('Synthetic policy-reference experiment', fontsize=10)
    fig.tight_layout()
    for ext in ('svg', 'pdf'):
        fig.savefig(ROOT / 'figures' / f'{name}.{ext}', bbox_inches='tight')
    plt.close(fig)


def main():
    fig, ax = plt.subplots(figsize=(7, 4))
    for m in ('weighted', 'request_coverage', 'workload_coverage', 'bounds'):
        xs = (0, .05, .1, .2, .3, .5)
        ys = [mean(select(pattern='random', requested_loss=x, degradation='none'), m, 'incorrect') / 5 for x in xs]
        ax.plot([x*100 for x in xs], ys, marker='o', label=LABEL[m])
    ax.set(xlabel='Missing request records (%)', ylabel='Incorrect decisions / all customers'); ax.legend(); save(fig, '01_error_vs_loss')
    primary = [r for r in ROWS if r['pattern'] in ('random', 'customer', 'long', 'output', 'cache') and r['requested_loss'] == .2 and r['degradation'] == 'none']
    fig, ax = plt.subplots(figsize=(7, 4))
    for m in METHODS:
        if m == 'abstain':
            continue
        ax.scatter(mean(primary,m,'classification_coverage'), mean(primary,m,'accuracy_among_definitive'), label=LABEL[m], s=35)
    ax.set(xlabel='Fraction with a definitive decision', ylabel='Accuracy among definitive decisions', xlim=(0,1.05), ylim=(0,1.05)); ax.legend(fontsize=7, loc='lower left'); save(fig,'02_accuracy_vs_coverage')
    fig, ax = plt.subplots(figsize=(8,4)); xs = list(range(len(METHODS)))
    ax.bar([x-.2 for x in xs], [mean(primary,m,'false_profitable_rate') for m in METHODS], width=.4, label='False profitable')
    ax.bar([x+.2 for x in xs], [mean(primary,m,'false_unprofitable_rate') for m in METHODS], width=.4, label='False unprofitable')
    ax.set_xticks(xs, [LABEL[m] for m in METHODS], rotation=35, ha='right'); ax.set_ylabel('Fraction of all customers'); ax.legend(); save(fig,'03_false_decisions')
    fig, ax = plt.subplots(figsize=(7,4)); patterns=('random','customer','long','output','cache'); xs=list(range(len(patterns)))
    for i,m in enumerate(('weighted','workload_coverage','bounds')):
        vals=[mean([r for r in primary if r['pattern']==p],m,'accuracy_all_customers') for p in patterns]
        ax.bar([x+(i-1)*.25 for x in xs], [1-v for v in vals],width=.25,label=LABEL[m])
    ax.set_xticks(xs,patterns); ax.set(xlabel='Loss pattern',ylabel='Not correctly classified / all customers'); ax.legend(); save(fig,'04_loss_patterns')
    fig, ax = plt.subplots(figsize=(8,4)); plotted=('request','token','weighted','vantage','request_coverage','workload_coverage'); xs=list(range(len(plotted)))
    for j,key in enumerate(('revenue_absolute_error','gross_profit_absolute_error')):
        vals=[]
        for m in plotted:
            v=[float(z) for r in primary for z in r['methods'][m][key].values() if z is not None]
            vals.append(statistics.mean(v))
        ax.bar([x+(j-.5)*.4 for x in xs],vals,width=.4,label=key.replace('_',' '))
    ax.set_xticks(xs,[LABEL[m] for m in plotted],rotation=30,ha='right'); ax.set_ylabel('Mean absolute error per customer ($)'); ax.legend(); save(fig,'05_financial_errors')
    fig, ax=plt.subplots(figsize=(8,4)); faults=('none','overcount','undercount','gap','reset','mismatch'); xs=list(range(len(faults)))
    for i,m in enumerate(('weighted','workload_coverage','bounds')):
        vals=[mean(select(pattern='random',requested_loss=.2,degradation=f),m,'classification_coverage') for f in faults]
        ax.bar([x+(i-1)*.25 for x in xs],vals,width=.25,label=LABEL[m])
    ax.set_xticks(xs,faults,rotation=20); ax.set_ylabel('Classification coverage'); ax.legend(); save(fig,'06_counter_degradation')
    fig, ax=plt.subplots(figsize=(7,4)); penalties=(.1,.25,.5)
    for m in ('weighted','workload_coverage','bounds','abstain'):
        ax.plot(penalties,[mean(primary,m,'loss_'+f'{v:.2f}'.lstrip('0')) for v in penalties],marker='o',label=LABEL[m])
    ax.set(xlabel='Penalty per abstention',ylabel='Mean decision loss'); ax.legend(); save(fig,'07_abstention_penalty')
    fig, ax=plt.subplots(figsize=(7,4)); xs=(0,.05,.1,.2,.3,.5); widths=[]; containment=[]
    for x in xs:
        rows=select(pattern='random',requested_loss=x,degradation='none')
        w=[float(v) for r in rows for v in r['methods']['bounds']['profit_interval_width'].values()]
        b=[all(v.values()) for r in rows for v in r['methods']['bounds']['bounds_containment'].values()]
        widths.append(statistics.mean(w)); containment.append(statistics.mean(b))
    ax.plot([x*100 for x in xs],widths,marker='o',color='C0'); ax.set(xlabel='Missing request records (%)',ylabel='Mean profit interval width ($)')
    ax2=ax.twinx(); ax2.plot([x*100 for x in xs],containment,marker='s',color='C1'); ax2.set(ylabel='All reported intervals contain reference',ylim=(0,1.05)); save(fig,'08_bounds_containment')


if __name__ == '__main__':
    main()
