"""Deterministic copy-on-write fault scenarios."""
import random
from copy import deepcopy


def inject(data, kind, rate=0, seed=502027):
    result = deepcopy(data)
    events = result['events']
    rng = random.Random(seed)
    if kind in ('random', 'customer', 'workload', 'delayed'):
        eligible = [e for e in events if kind not in ('customer', 'workload')
                    or (e['customer'] == 'alpha' if kind == 'customer'
                        else e['workload'] == 'cache')]
        selected = {e['id'] for e in rng.sample(eligible, round(len(eligible) * rate))}
        result['events'] = [e for e in events if e['id'] not in selected]
    elif kind in ('duplicate', 'conflict'):
        e = deepcopy(events[0])
        if kind == 'conflict':
            e['output'] += 1
        events.append(e)
    elif kind == 'missing_window':
        result['windows'] = [w for w in result['windows'] if w['id'] != 1]
    elif kind == 'unknown_cache':
        events[0]['cached'] = None
    else:
        raise ValueError(kind)
    return result
