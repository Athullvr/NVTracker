"""Research-only profitability assessment using observed inputs and simulated counters."""
from decimal import ROUND_DOWN, Decimal

from benchmarks.nvbench.experiment01.core import assessment, weighted_total
from benchmarks.nvbench.experiment02.config import RATES
from benchmarks.nvbench.experiment02.dataset import CUSTOMERS
from benchmarks.nvbench.oracle.reference import allocate, revenue, weight

D = Decimal
Q = D('.000001')
BAND = D('.10')
METHODS = ('request', 'token', 'weighted', 'vantage', 'request_coverage',
           'workload_coverage', 'bounds', 'abstain')


def classify(value):
    if value > BAND:
        return 'profitable'
    if value < -BAND:
        return 'unprofitable'
    return 'break_even'


def _observed_revenue(events, customer):
    amounts = [revenue(e, RATES[customer]) for e in events if e['customer'] == customer]
    return None if any(a is None for a in amounts) else sum(amounts, D(0))


def evaluate(method, observed, aggregates, costs):
    """Only observed records, published rate cards, reported costs and counters are inputs."""
    rev = {c: _observed_revenue(observed, c) for c in CUSTOMERS}
    allocated = {c: D(0) for c in CUSTOMERS}
    low = {c: D(0) for c in CUSTOMERS}
    high = {c: D(0) for c in CUSTOMERS}
    rev_extra = {c: D(0) for c in CUSTOMERS}
    unresolved = idle = D(0)
    missing_cost = any(c is None for c in costs)
    unknown_cache = any(e['cached'] is None for e in observed)
    unsupported = False
    total_known_cost = sum((D(c) for c in costs if c is not None), D(0))
    if method == 'abstain':
        return {'decision': {c: 'indeterminate' for c in CUSTOMERS}, 'revenue': rev,
                'cost': {c: None for c in CUSTOMERS}, 'profit': {}, 'margin': {},
                'bounds': {}, 'unresolved': total_known_cost, 'idle': D(0),
                'known_cost': total_known_cost, 'missing_cost': missing_cost}
    if method == 'vantage':
        if unknown_cache:
            unsupported = True
            unresolved = total_known_cost
        else:
            # Daily pooling includes the observed idle window, as in the public policy.
            alloc, i, u = allocate(total_known_cost, observed, 'vantage')
            allocated.update(alloc)
            unresolved = i + u
    else:
        for w, raw_cost in enumerate(costs):
            if raw_cost is None:
                continue
            cost = D(raw_cost)
            if w == 3:
                idle += cost
                continue
            items = [e for e in observed if e['window'] == w]
            _, total = assessment(items, aggregates[w], w)
            if method in ('request', 'token', 'weighted'):
                name = {'request': 'equal', 'token': 'token', 'weighted': 'weighted'}[method]
                alloc, i, u = allocate(cost, items, name)
                if method == 'weighted' and any(e['cached'] is None for e in items):
                    unsupported = True
                for c, amount in alloc.items():
                    allocated[c] += amount
                unresolved += i + u
                continue
            if total is None:
                unsupported = True
                unresolved += cost
                continue
            # Counters are aggregate across all customers, never hidden identities.
            observed_totals = {'request': len(items), 'input': sum(e['input'] for e in items),
                'output': sum(e['output'] for e in items), 'cached': sum(e['cached'] for e in items)}
            missing = {k: total[k] - observed_totals[k] for k in observed_totals}
            if missing['cached'] > missing['input']:
                unsupported = True
                unresolved += cost
                continue
            denominator = weighted_total(total)
            if denominator <= 0 or (method == 'request_coverage' and not total['request']):
                unresolved += cost
                unsupported = True
                continue
            portions = {}
            for c in CUSTOMERS:
                work = sum((weight(e, 'weighted') for e in items if e['customer'] == c), D(0))
                if method == 'request_coverage':
                    amount = cost * sum(e['customer'] == c for e in items) / total['request']
                else:
                    amount = cost * work / denominator
                portions[c] = amount.quantize(Q, rounding=ROUND_DOWN)
            remainder = cost - sum(portions.values())
            unresolved += remainder
            for c in CUSTOMERS:
                allocated[c] += portions[c]
                if method == 'bounds':
                    # RC1 distributes a rounding residual across at most five customers.
                    low[c] += max(D(0), portions[c] - 5 * Q)
                    high[c] += min(cost, portions[c] + remainder + 5 * Q)
                    rin, rout, rcache = map(D, RATES[c])
                    rev_extra[c] += ((D(missing['input'] - missing['cached']) * rin
                        + D(missing['output']) * rout + D(missing['cached']) * rcache) / D(1000000)
                        + D(missing['request']) * Q)
    decisions, profits, margins, bounds = {}, {}, {}, {}
    for c in CUSTOMERS:
        if missing_cost:
            decisions[c] = 'indeterminate'
            continue
        if rev[c] is None or unsupported:
            decisions[c] = 'unsupported'
            continue
        if method == 'bounds':
            rlo, rhi = rev[c], rev[c] + rev_extra[c]
            plo, phi = rlo - high[c], rhi - low[c]
            decision = ('profitable' if plo > BAND else 'unprofitable' if phi < -BAND else
                        'break_even' if plo >= -BAND and phi <= BAND else 'indeterminate')
            mlo = (plo / rlo * 100) if rlo > 0 else None
            mhi = ((rhi - low[c]) / rhi * 100) if rlo > 0 else None
            bounds[c] = {'revenue': [rlo, rhi], 'cost': [low[c], high[c]],
                         'profit': [plo, phi], 'margin': [mlo, mhi]}
        else:
            p = rev[c] - allocated[c]
            profits[c] = p
            margins[c] = p / rev[c] * 100 if rev[c] else None
            decision = classify(p)
        decisions[c] = decision
    return {'decision': decisions, 'revenue': rev,
            'cost': {c: None if missing_cost or unsupported else allocated[c] for c in CUSTOMERS},
            'profit': profits, 'margin': margins, 'bounds': bounds,
            'unresolved': unresolved, 'idle': idle, 'known_cost': total_known_cost,
            'missing_cost': missing_cost, 'allocated_for_conservation': allocated}
