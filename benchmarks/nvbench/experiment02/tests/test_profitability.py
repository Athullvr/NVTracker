from decimal import Decimal

import pytest

from benchmarks.nvbench.experiment02.dataset import CUSTOMERS, generate
from benchmarks.nvbench.experiment02.methods import METHODS, evaluate
from benchmarks.nvbench.experiment02.runner import make_reference, scenario, score


@pytest.mark.parametrize('pattern', ['random', 'customer', 'long', 'output', 'cache'])
def test_exact_counter_bounds_contain_independent_reference(pattern):
    data = generate(3101)
    observed, counters, costs = scenario(data, pattern, .2, 'none')
    ref = make_reference(data)
    result = score(evaluate('bounds', observed, counters, costs), ref)
    assert len(result['bounds_containment']) == len(CUSTOMERS)
    assert all(all(v.values()) for v in result['bounds_containment'].values())
    assert Decimal(result['conservation_error_known']) == 0


@pytest.mark.parametrize('method', METHODS)
def test_cost_conservation_and_missing_cost_abstention(method):
    data = generate(3102)
    observed, counters, costs = scenario(data, 'random', .2, 'missing_cost')
    result = score(evaluate(method, observed, counters, costs), make_reference(data))
    assert Decimal(result['conservation_error_known']) == 0
    assert result['missing_cost']
    assert result['definitive'] == 0


def test_bad_counters_and_unknown_cache_do_not_assert_bounds():
    data = generate(3103)
    for fault in ('gap', 'reset', 'mismatch', 'unknown_cache'):
        observed, counters, costs = scenario(data, 'random', .2, fault)
        result = evaluate('bounds', observed, counters, costs)
        assert set(result['decision'].values()) == {'unsupported'}
        assert not result['bounds']


def test_always_abstain_is_penalized():
    data = generate(3104)
    observed, counters, costs = scenario(data, 'random', 0, 'none')
    result = score(evaluate('abstain', observed, counters, costs), make_reference(data))
    assert result['classification_coverage'] == 0
    assert result['accuracy_among_definitive'] is None
    assert Decimal(result['loss_.25']) == Decimal('.25')


def test_request_coverage_allocates_each_observed_request_equally():
    data = generate(3105)
    observed, counters, costs = scenario(data, 'customer', .2, 'none')
    result = evaluate('request_coverage', observed, counters, costs)
    expected = sum((Decimal(costs[w]) * sum(e['customer'] == 'high_profit' and e['window'] == w for e in observed)
                    / counters[w]['request'] for w in range(3)), Decimal(0))
    assert abs(result['cost']['high_profit'] - expected) < Decimal('.000003')
