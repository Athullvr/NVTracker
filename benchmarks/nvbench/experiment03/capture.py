"""Capture local SGLang request records and independent Prometheus scrapes."""
import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path('benchmarks/nvbench/experiment03/results')
BASE = 'http://127.0.0.1:19080'


def request(path, body=None):
    payload = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=payload, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read().decode()


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    for _ in range(60):
        try:
            request('/health')
            break
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    else:
        raise RuntimeError('Local serving process never became healthy')
    for seed in (3300, 3301, 3302, 3303, 3304, 3305):
        rng = random.Random(seed)
        before_time = time.time()
        before = request('/metrics')
        events = []
        for i in range(10):
            kind = ('short', 'long', 'repeat', 'output')[i % 4]
            prompts = {'short': f'Explain {rng.randrange(1, 1000)} in one short phrase.',
                       'long': ('Inference telemetry records requests and tokens. ' * 30) + f' Answer {i}.',
                       'repeat': 'A repeated shared context: ' + 'shared inference. ' * 40,
                       'output': f'List ten facts about number {rng.randrange(1, 1000)}.'}
            payload = {'text': prompts[kind], 'sampling_params': {'temperature': 0, 'max_new_tokens': 12}}
            start = time.time()
            try:
                raw = request('/generate', payload)
                result = json.loads(raw)
                events.append({'id': f'{seed}-{i}', 'customer': f'customer-{i % 3}', 'kind': kind,
                               'started': start, 'finished': time.time(), 'status': 'success',
                               'request': payload, 'response': result})
            except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
                events.append({'id': f'{seed}-{i}', 'customer': f'customer-{i % 3}', 'kind': kind,
                               'started': start, 'finished': time.time(), 'status': 'error', 'error': str(exc)})
                break
        after = request('/metrics')
        data = {'seed': seed, 'development': seed == 3300, 'before_time': before_time,
                'after_time': time.time(), 'events': events}
        (ROOT / f'run_{seed}.json').write_text(json.dumps(data, indent=2) + '\n')
        (ROOT / f'run_{seed}_before.prom').write_text(before)
        (ROOT / f'run_{seed}_after.prom').write_text(after)
        print('captured', seed, len(events), flush=True)


if __name__ == '__main__':
    main()
