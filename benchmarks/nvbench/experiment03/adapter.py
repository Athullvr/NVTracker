"""Conservative adapter for captures from the research-only local server."""
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

LINE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)\{([^}]*)\}\s+([^\s]+)$')
LABEL = re.compile(r'(\w+)="([^"\\]*)"')
NAMES = ('nvbench_completed_total', 'nvbench_prompt_tokens_total', 'nvbench_output_tokens_total')


@dataclass(frozen=True)
class Delta:
    state: str
    values: dict
    reason: str


def parse(text, deployment, model):
    values = {}
    for line in text.splitlines():
        match = LINE.match(line)
        if not match or match.group(1) not in NAMES:
            continue
        labels = dict(LABEL.findall(match.group(2)))
        if labels != {'model': model, 'deployment': deployment}:
            continue
        name = match.group(1)
        if name in values:
            raise ValueError('duplicate series')
        try:
            value = Decimal(match.group(3))
        except InvalidOperation as exc:
            raise ValueError('invalid counter') from exc
        if not value.is_finite() or value < 0:
            raise ValueError('invalid counter')
        values[name] = value
    return values


def delta(before, after, *, start, end, deployment, model, max_gap):
    if end <= start or end - start > max_gap:
        return Delta('unsupported', {}, 'invalid window or scrape gap')
    try:
        old, new = parse(before, deployment, model), parse(after, deployment, model)
    except ValueError as exc:
        return Delta('conflicting', {}, str(exc))
    if any(k not in old or k not in new for k in NAMES):
        return Delta('unavailable', {}, 'required series missing or labels unmatched')
    if any(new[k] < old[k] for k in NAMES):
        return Delta('unsupported', {}, 'counter reset detected')
    return Delta('consistent', {k: new[k] - old[k] for k in NAMES}, 'cache telemetry unavailable')


def assess(counter_delta, observed_count):
    if counter_delta.state != 'consistent':
        return counter_delta.state
    total = counter_delta.values['nvbench_completed_total']
    if observed_count > total:
        return 'conflicting'
    return 'missing' if observed_count < total else 'consistent'
