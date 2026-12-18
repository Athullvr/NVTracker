"""Synthetic coverage experiment: no imports of NVTracker financial functions."""
import hashlib
import json
import random
from decimal import ROUND_DOWN, Decimal

from benchmarks.nvbench.oracle.reference import allocate, weight

D = Decimal
Q = D('0.000001')
CUSTOMERS = ('alpha', 'beta', 'gamma', 'delta')
METHODS = ('request', 'token', 'weighted', 'vantage', 'request_coverage', 'workload_coverage', 'bounds')


def dataset(seed):
    rng = random.Random(seed)
    data = []
    kinds = ('short', 'long', 'output', 'cache')
    profiles = ((60, 20, 15, 5), (5, 65, 20, 10), (10, 10, 65, 15), (10, 15, 15, 60))
    for window in range(3):
        for customer, profile, count in zip(CUSTOMERS, profiles, (35, 20, 10, 5), strict=True):
            for i in range(count):
                kind = rng.choices(kinds, weights=profile)[0]
                base = {'short': (400, 150, 0), 'long': (12000, 400, 0),
                        'output': (600, 6000, 0), 'cache': (9000, 400, 7500)}[kind]
                data.append({'id': f'{window}-{customer}-{i}', 'customer': customer,
                    'window': window, 'workload': kind, 'input': base[0] + rng.randrange(100),
                    'output': base[1] + rng.randrange(50), 'cached': base[2]})
    return {'seed': seed, 'events': data, 'costs': ['5.000000', '7.000000', '8.000000', '2.000000']}


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def aggregate(events, window):
    items = [e for e in events if e['window'] == window]
    return {'request': len(items), 'input': sum(e['input'] for e in items),
            'output': sum(e['output'] for e in items), 'cached': sum(e['cached'] for e in items),
            'window': window, 'deployment': 'synthetic', 'model': 'synthetic',
            'aligned': True, 'reset': False, 'gap': False, 'semantics': 'completed'}


def fault(data, kind, rate, seed):
    rng = random.Random(seed)
    events = list(data['events'])
    rng.shuffle(events)
    if kind == 'customer':
        events.sort(key=lambda e: e['customer'] != 'beta')
    elif kind in ('long', 'output', 'cache'):
        events.sort(key=lambda e: e['workload'] != kind)
    selected = {e['id'] for e in events[:round(len(events) * rate)]}
    return [e for e in data['events'] if e['id'] not in selected]


def assessment(observed, totals, window):
    """Observed and aggregate are independently supplied; equality is not proof of completeness."""
    if totals is None or totals.get('gap'):
        return 'unavailable', None
    if totals.get('reset') or not totals.get('aligned') or totals.get('window') != window:
        return 'unsupported', None
    if totals.get('semantics') != 'completed' or totals.get('deployment') != 'synthetic' or totals.get('model') != 'synthetic':
        return 'unsupported', None
    if any(e.get('cached') is None for e in observed):
        return 'unsupported', None
    keys = ('request', 'input', 'output', 'cached')
    if any(type(totals.get(k)) is not int or totals[k] < 0 for k in keys):
        return 'unavailable', None
    if totals['cached'] > totals['input']:
        return 'conflicting', None
    seen = aggregate(observed, window)
    if any(seen[k] > totals[k] for k in keys):
        return 'conflicting', None
    if all(seen[k] == totals[k] for k in keys):
        return 'consistent_unverified', totals
    return 'missing_observed', totals


def weighted_total(t):
    return D(t['input'] - t['cached']) + D(2) * t['output'] + D('.25') * t['cached']


def _floor(x):
    return x.quantize(Q, rounding=ROUND_DOWN)


def run_method(method, observed, aggregates, costs):
    """Returns accounting categories and P2 bounds; input excludes hidden reference events."""
    amounts = {c: D(0) for c in CUSTOMERS}
    unresolved = idle = D(0)
    states = []
    bounds = {c: [D(0), D(0)] for c in CUSTOMERS}
    if method == 'vantage':
        # One provider/model/day including idle, cache writes zero.
        alloc, i, u = allocate(sum(map(D, costs)), observed, 'vantage')
        amounts.update(alloc)
        return {'costs': amounts, 'unresolved': u + i, 'idle': D(0), 'states': ['policy_daily'], 'bounds': None}
    for win, cost_string in enumerate(costs):
        cost = D(cost_string)
        events = [e for e in observed if e['window'] == win]
        state, independent = assessment(events, aggregates[win], win)
        states.append(state)
        if win == 3:
            # This experimental setting declares idle separately; it is not inferred from hidden events.
            idle += cost
            continue
        if method in ('request', 'token', 'weighted'):
            alloc, i, u = allocate(cost, events, {'request': 'equal', 'token': 'token', 'weighted': 'weighted'}[method])
            for customer, value in alloc.items():
                amounts[customer] += value
            unresolved += i + u
            continue
        if independent is None:
            unresolved += cost
            if method == 'bounds':
                for c in CUSTOMERS:
                    bounds[c][1] += cost
            continue
        total = weighted_total(independent)
        seen = sum((weight(e, 'weighted') for e in events), D(0))
        if total == 0:
            if independent['request'] == 0:
                idle += cost
            else:
                unresolved += cost
            continue
        if method == 'request_coverage':
            if independent['request'] == 0:
                unresolved += cost
                continue
            multiplier = D(len(events)) / independent['request']
            denominator = seen
        else:
            multiplier = D(1)
            denominator = total
        window_amounts = {c: D(0) for c in CUSTOMERS}
        if denominator:
            for c in CUSTOMERS:
                own = sum((weight(e, 'weighted') for e in events if e['customer'] == c), D(0))
                window_amounts[c] = _floor(cost * own / denominator * multiplier)
        remaining = cost - sum(window_amounts.values())
        for c in CUSTOMERS:
            amounts[c] += window_amounts[c]
            if method == 'bounds':
                bounds[c][0] += window_amounts[c]
                bounds[c][1] += window_amounts[c] + remaining
        unresolved += remaining
    return {'costs': amounts, 'unresolved': unresolved, 'idle': idle, 'states': states,
            'bounds': bounds if method == 'bounds' else None}


def reference(data, method='weighted'):
    totals = [aggregate(data['events'], i) for i in range(4)]
    return run_method(method, data['events'], totals, data['costs'])
