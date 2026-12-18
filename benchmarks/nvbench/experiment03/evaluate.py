"""Evaluate simulated missing-log views of real captured inference requests."""
import json
import random
from pathlib import Path

from benchmarks.nvbench.experiment03.adapter import assess, delta

ROOT = Path('benchmarks/nvbench/experiment03/results')


def main():
    runs = []
    for seed in range(3301, 3306):
        record = json.loads((ROOT / f'run_{seed}.json').read_text())
        events = [e for e in record['events'] if e['status'] == 'success']
        before = (ROOT / f'run_{seed}_before.prom').read_text()
        after = (ROOT / f'run_{seed}_after.prom').read_text()
        counters = delta(before, after, start=record['before_time'], end=record['after_time'],
                         deployment='local', model='qwen2.5-0.5b', max_gap=120)
        token_totals = {k: sum(e['response']['meta_info'][k] for e in events)
                        for k in ('prompt_tokens', 'completion_tokens')}
        cases = []
        for pattern in ('random', 'customer', 'long'):
            for rate in (0, .05, .1, .2, .3, .5):
                candidates = list(events)
                random.Random(seed * 1000 + 5).shuffle(candidates)
                if pattern == 'customer':
                    candidates.sort(key=lambda e: e['customer'] != 'customer-0')
                elif pattern == 'long':
                    candidates.sort(key=lambda e: e['kind'] != 'long')
                removed = min(len(events), max(1, round(len(events) * rate))) if rate else 0
                observed = candidates[removed:]
                total = counters.values.get('nvbench_completed_total')
                prompt = counters.values.get('nvbench_prompt_tokens_total')
                output = counters.values.get('nvbench_output_tokens_total')
                seen_prompt = sum(e['response']['meta_info']['prompt_tokens'] for e in observed)
                seen_output = sum(e['response']['meta_info']['completion_tokens'] for e in observed)
                cases.append({'pattern': pattern, 'requested_loss': rate, 'removed_for_evaluation_only': removed,
                              'observed_records': len(observed), 'assessment': assess(counters, len(observed)),
                              'request_coverage': float(len(observed) / total) if total else None,
                              'token_coverage': float((seen_prompt + seen_output) / (prompt + output)) if prompt and output else None,
                              'weighted_coverage': None, 'weighted_status': 'unsupported: cached tokens unavailable'})
        runs.append({'seed': seed, 'successful_requests': len(events), 'counter_state': counters.state,
                     'counter_delta': {k: str(v) for k, v in counters.values.items()},
                     'request_ledger_totals': token_totals, 'healthy_assessment': assess(counters, len(events)),
                     'cases': cases})
    (ROOT / 'evaluation.json').write_text(json.dumps({'live_inference': True,
        'gateway': 'none: serving wrapper response ledger', 'log_loss': 'simulated',
        'counter_independence': 'separate capture, shared implementation and failure domain',
        'financial_replay': 'unsupported: no compatible cached-token counter', 'runs': runs}, indent=2) + '\n')
    print('runs', len(runs), 'healthy', [r['healthy_assessment'] for r in runs])
    print('counter deltas', [r['counter_delta'] for r in runs])


if __name__ == '__main__':
    main()
