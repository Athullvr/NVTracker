"""Deterministic synthetic workload generation; no production data."""
import hashlib
import json
import random

CUSTOMERS = ('high_profit', 'marginal_profit', 'break_even', 'marginal_loss', 'high_loss')
VOLUMES = (35, 24, 16, 9, 5)
PROFILES = ((55, 20, 15, 10), (10, 55, 20, 15), (15, 20, 50, 15),
            (15, 20, 15, 50), (35, 25, 25, 15))


def generate(seed):
    rng = random.Random(seed)
    events = []
    for window in range(3):
        for customer, count, profile in zip(CUSTOMERS, VOLUMES, PROFILES, strict=True):
            for index in range(count):
                kind = rng.choices(('short', 'long', 'output', 'cache'), weights=profile)[0]
                inp, out, cached = {'short': (400, 150, 0), 'long': (12000, 400, 0),
                    'output': (600, 6000, 0), 'cache': (9000, 400, 7500)}[kind]
                events.append({'id': f'{window}-{customer}-{index}', 'customer': customer,
                    'window': window, 'workload': kind, 'input': inp + rng.randrange(100),
                    'output': out + rng.randrange(50), 'cached': cached})
    return {'seed': seed, 'events': events, 'costs': ['5.000000', '7.000000', '8.000000', '2.000000']}


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
