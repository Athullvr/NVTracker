from benchmarks.nvbench.experiment03.adapter import assess, delta


def metrics(n):
    labels = '{model="qwen2.5-0.5b",deployment="local"}'
    return ''.join(f'nvbench_{key}_total{labels} {n}\n' for key in ('completed', 'prompt_tokens', 'output_tokens'))


def test_delta_and_detection():
    result = delta(metrics(1), metrics(4), start=0, end=1, deployment='local', model='qwen2.5-0.5b', max_gap=10)
    assert result.state == 'consistent'
    assert assess(result, 2) == 'missing'
    assert assess(result, 3) == 'consistent'
    assert assess(result, 4) == 'conflicting'


def test_unsupported_boundaries_and_missing_data():
    args = {'start': 0, 'end': 1, 'deployment': 'local', 'model': 'qwen2.5-0.5b', 'max_gap': 10}
    assert delta(metrics(4), metrics(1), **args).state == 'unsupported'
    assert delta(metrics(1), '', **args).state == 'unavailable'
    assert delta(metrics(1), metrics(2), **{**args, 'end': 11}).state == 'unsupported'
    assert delta(metrics(1), metrics(2), **{**args, 'model': 'other'}).state == 'unavailable'
