from benchmarks.nvbench.experiment03b.adapter import assess, delta


def sample(n):
    labels = '{engine_type="unified",is_streaming="false",model_name="local-qwen"}'
    return ''.join(f'sglang:{key}_total{labels} {n}\n' for key in ('num_requests', 'prompt_tokens', 'generation_tokens'))


def test_delta_and_loss():
    result = delta(sample(1), sample(5), aligned=True, same_process=True, gap_ok=True)
    assert result['state'] == 'consistent'
    assert assess(result, 3) == 'missing'
    assert assess(result, 4) == 'consistent'
    assert assess(result, 5) == 'conflicting'


def test_reset_missing_and_incompatible():
    assert delta(sample(5), sample(1), aligned=True, same_process=True, gap_ok=True)['state'] == 'unsupported'
    assert delta(sample(1), '', aligned=True, same_process=True, gap_ok=True)['state'] == 'unavailable'
    assert delta(sample(1), sample(2), aligned=False, same_process=True, gap_ok=True)['state'] == 'unsupported'
