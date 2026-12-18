"""Evaluate separate LiteLLM callback records and SGLang metrics."""
import json
import random
from decimal import Decimal
from pathlib import Path

from benchmarks.nvbench.experiment03b.adapter import assess, delta, parse

ROOT = Path('benchmarks/nvbench/experiment03b/results')


def cache_delta(before, after):
    old, new = parse(before), parse(after)
    metric = 'sglang:cached_tokens_total'
    current = {k: v for k, v in new.items() if k[0] == metric}
    prior = {k: v for k, v in old.items() if k[0] == metric}
    if not current or set(prior) != set(current) or any(current[k] < prior[k] for k in prior):
        return None
    return str(sum(current[k] - prior[k] for k in current))


def main():
    gateway = [json.loads(line) for line in (ROOT / 'gateway.jsonl').read_text().splitlines()]
    lookup = {event['response_id']: event for event in gateway}
    runs = []
    for seed in range(3401, 3406):
        record = json.loads((ROOT / f'run_{seed}.json').read_text())
        before = (ROOT / f'run_{seed}_before.prom').read_text()
        after = (ROOT / f'run_{seed}_after.prom').read_text()
        events = record['events']
        rows = [lookup.get(e['response']['id']) for e in events if e['status'] == 'success']
        if any(row is None for row in rows) or len(rows) != len(events):
            raise ValueError('Missing gateway callback evidence')
        evidence = delta(before, after, aligned=True, same_process=True, gap_ok=record['end'] - record['start'] < 120)
        totals = {k: sum(row['usage'][k] for row in rows) for k in ('prompt_tokens', 'completion_tokens')}
        cases = []
        for pattern in ('random', 'customer', 'long', 'output', 'repeat'):
            for rate in (0, .05, .1, .2, .3, .5):
                candidates = list(zip(events, rows))
                random.Random(seed * 1000 + 5).shuffle(candidates)
                if pattern == 'customer':
                    candidates.sort(key=lambda item: item[0]['customer'] != 'customer-0')
                elif pattern != 'random':
                    candidates.sort(key=lambda item: item[0]['kind'] != pattern)
                removed = min(len(candidates), max(1, round(len(candidates)*rate))) if rate else 0
                observed = candidates[removed:]
                values = evidence.get('values', {})
                req = values.get('sglang:num_requests_total')
                prompt = values.get('sglang:prompt_tokens_total')
                generated = values.get('sglang:generation_tokens_total')
                seen_prompt = sum(r['usage']['prompt_tokens'] for _, r in observed)
                seen_output = sum(r['usage']['completion_tokens'] for _, r in observed)
                allocation = {customer: str(Decimal(sum(e['customer'] == customer for e, _ in observed) * 100) / req)
                              for customer in ('customer-0', 'customer-1', 'customer-2')} if req else None
                cases.append({'pattern': pattern, 'requested_loss': rate, 'removed_reference_only': removed,
                    'assessment': assess(evidence, len(observed)), 'request_coverage': float(len(observed)/req) if req else None,
                    'prompt_coverage': float(seen_prompt/prompt) if prompt else None,
                    'output_coverage': float(seen_output/generated) if generated else None,
                    'synthetic_cost_usd': '100', 'request_cost_allocation_usd': allocation,
                    'synthetic_unresolved_usd': str((req - len(observed)) * 100 / req) if req else None,
                    'weighted_coverage': None, 'weighted_status': 'unsupported: gateway cache telemetry unavailable'})
        runs.append({'seed': seed, 'gateway_records': len(rows), 'gateway_usage': totals,
            'counter_state': evidence['state'], 'counter_delta': {k: str(v) for k,v in evidence.get('values', {}).items()},
            'serving_cached_tokens_delta': cache_delta(before, after), 'gateway_cached_tokens': None,
            'gateway_cache_status': 'unknown: prompt_tokens_details is null', 'cases': cases})
    (ROOT / 'evaluation.json').write_text(json.dumps({'synthetic_missing_log_faults': True,
         'real_independent_serving_metrics': True, 'financial_assessment': 'unsupported', 'runs': runs}, indent=2) + '\n')
    print([(r['seed'], r['gateway_usage'], r['counter_delta'], r['serving_cached_tokens_delta']) for r in runs])


if __name__ == '__main__':
    main()
