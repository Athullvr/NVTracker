"""Independent synthetic financial policy calculator; no production imports."""
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
Q = D('0.000001')


def money(value):
    return value.quantize(Q, rounding=ROUND_HALF_UP)


def revenue(event, rates):
    if event['cached'] is None:
        return None
    raw = (D(event['input'] - event['cached']) * D(rates[0])
           + D(event['output']) * D(rates[1]) + D(event['cached']) * D(rates[2]))
    return money(raw / D(1000000))


def weight(event, method):
    if method == 'equal':
        return D(1)
    if method == 'token':
        return D(event['input'] + event['output'])
    if event['cached'] is None:
        return None
    new = D(event['input'] - event['cached'])
    cached = D(event['cached'])
    output = D(event['output'])
    if method == 'weighted':
        return new + 2 * output + D('0.25') * cached
    if method == 'vantage':
        # Cache writes are zero in this dataset; input excludes cache reads.
        return D(1) + (D('0.25') * new + output + D('0.25') * cached) / 1000
    raise ValueError(method)


def allocate(cost, events, method):
    """Return customer allocation, idle and unresolved. Residual: largest weight, max ID."""
    cost = D(cost)
    if not events:
        return {}, cost, D(0)
    weights = {}
    for event in events:
        w = weight(event, method)
        if w is None:
            return {}, D(0), cost
        weights[event['customer']] = weights.get(event['customer'], D(0)) + w
    total = sum(weights.values(), D(0))
    if not total:
        return {}, D(0), cost
    allocations = {k: money(cost * v / total) for k, v in sorted(weights.items())}
    allocations[max(weights, key=lambda k: (weights[k], k))] += cost - sum(allocations.values())
    return allocations, D(0), D(0)


def profit(revenue_value, cost):
    p = money(revenue_value - cost)
    return p, (p / revenue_value * 100 if revenue_value else None)


def billable_quantities(events):
    """Independent known-cache token quantities; reject unknown cache."""
    if any(event['cached'] is None for event in events):
        return None
    return {'input_tokens': sum(e['input'] - e['cached'] for e in events),
            'output_tokens': sum(e['output'] for e in events),
            'cached_tokens': sum(e['cached'] for e in events)}
