"""Research-only SGLang Prometheus counter and coverage assessment."""
import re
from decimal import Decimal, InvalidOperation

PATTERN = re.compile(r'^(sglang:[a-z_]+_total)\{([^}]*)\}\s+(\S+)$')
LABEL = re.compile(r'(\w+)="([^"\\]*)"')
METRICS = ('sglang:num_requests_total', 'sglang:prompt_tokens_total', 'sglang:generation_tokens_total')


def parse(sample, model='local-qwen'):
    values = {}
    for line in sample.splitlines():
        match = PATTERN.match(line)
        if not match:
            continue
        labels = dict(LABEL.findall(match.group(2)))
        if labels.get('model_name') != model or labels.get('engine_type') != 'unified':
            continue
        if match.group(1) in METRICS and labels.get('is_streaming') != 'false':
            continue
        if match.group(1) not in (*METRICS, 'sglang:cached_tokens_total'):
            continue
        key = (match.group(1), tuple(sorted(labels.items())))
        if key in values:
            raise ValueError('duplicate series')
        number = Decimal(match.group(3))
        if not number.is_finite() or number < 0:
            raise ValueError('invalid counter')
        values[key] = number
    return values


def delta(before, after, *, aligned, same_process, gap_ok, model='local-qwen'):
    if not aligned or not same_process or not gap_ok:
        return {'state': 'unsupported', 'reason': 'window, process, or scrape evidence incompatible'}
    try:
        old, new = parse(before, model), parse(after, model)
    except (ValueError, InvalidOperation):
        return {'state': 'conflicting', 'reason': 'invalid or duplicate series'}
    totals = {}
    for metric in METRICS:
        prior = [(k, v) for k, v in old.items() if k[0] == metric]
        current = [(k, v) for k, v in new.items() if k[0] == metric]
        if len(prior) != 1 or len(current) != 1 or prior[0][0] != current[0][0]:
            return {'state': 'unavailable', 'reason': f'missing or changed series: {metric}'}
        if current[0][1] < prior[0][1]:
            return {'state': 'unsupported', 'reason': 'counter decrease or reset'}
        totals[metric] = current[0][1] - prior[0][1]
    return {'state': 'consistent', 'values': totals, 'reason': 'consistency is not completeness'}


def assess(evidence, observed):
    if evidence['state'] != 'consistent':
        return evidence['state']
    total = evidence['values']['sglang:num_requests_total']
    return 'missing' if observed < total else 'consistent' if observed == total else 'conflicting'
