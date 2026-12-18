"""Capture LiteLLM request ledger and independent SGLang scrape windows."""
import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path('benchmarks/nvbench/experiment03b/results')


def get(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=45) as response:
        return response.read().decode()


def main():
    for _ in range(75):
        try:
            get('http://127.0.0.1:19081/health')
            get('http://127.0.0.1:19082/health/liveliness')
            break
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    else:
        raise RuntimeError('Gateway or independent serving backend unavailable')
    for seed in (3400, 3401, 3402, 3403, 3404, 3405):
        rng = random.Random(seed)
        start = time.time()
        before = get('http://127.0.0.1:19081/metrics')
        events = []
        for i in range(10):
            kind = ('short', 'long', 'repeat', 'output')[i % 4]
            prompts = {'short': f'Say hello to number {rng.randrange(1,1000)}.',
                       'long': 'Shared inference accounting. ' * 35 + f' Answer {i}.',
                       'repeat': 'Identical prefix for a repeated request. ' * 35,
                       'output': f'List five facts about {rng.randrange(1,1000)}.'}
            payload = {'model': 'nvbench-local', 'messages': [{'role': 'user', 'content': prompts[kind]}],
                       'max_tokens': 12, 'temperature': 0, 'user': f'customer-{i % 3}'}
            t0 = time.time()
            try:
                raw = get('http://127.0.0.1:19082/v1/chat/completions', payload)
                events.append({'id': f'{seed}-{i}', 'customer': payload['user'], 'kind': kind,
                               'started': t0, 'finished': time.time(), 'response': json.loads(raw), 'status': 'success'})
            except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
                events.append({'id': f'{seed}-{i}', 'customer': payload['user'], 'kind': kind,
                               'started': t0, 'finished': time.time(), 'status': 'error', 'error': str(exc)})
                break
        after = get('http://127.0.0.1:19081/metrics')
        (ROOT / f'run_{seed}_before.prom').write_text(before)
        (ROOT / f'run_{seed}_after.prom').write_text(after)
        (ROOT / f'run_{seed}.json').write_text(json.dumps({'seed': seed, 'start': start,
            'end': time.time(), 'events': events}, indent=2) + '\n')
        print(seed, len(events), events[-1]['status'], flush=True)
        if events[-1]['status'] != 'success':
            break
        time.sleep(1)


if __name__ == '__main__':
    main()
