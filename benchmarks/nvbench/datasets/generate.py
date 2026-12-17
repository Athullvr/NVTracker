"""Small synthetic dataset, independent of any production data."""
import hashlib
import json
import random

SEED = 502026
RATES = {'alpha': ('40', '80', '10'), 'beta': ('25', '90', '5'),
         'gamma': ('60', '100', '60')}


def generate():
    rng = random.Random(SEED)
    events = []
    for i in range(100):
        customer = 'alpha' if i < 60 else 'beta' if i < 85 else 'gamma'
        kind = ('rag', 'decode', 'cache', 'mixed')[i % 4]
        inp, out, cache = {'rag': (8000, 300, 200), 'decode': (300, 4000, 0),
                           'cache': (6000, 500, 5000), 'mixed': (2000, 1500, 500)}[kind]
        events.append({'id': f'e{i:03}', 'customer': customer, 'workload': kind,
                       'window': i % 4, 'input': inp + rng.randrange(101),
                       'output': out + rng.randrange(51), 'cached': cache})
    return {'seed': SEED, 'events': events,
            'windows': [{'id': i, 'cost': cost} for i, cost in enumerate(
                ('4.000000', '5.000000', '6.000000', '7.000000', '2.000000'))],
            'rates': RATES}


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
