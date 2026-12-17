from decimal import Decimal as D

from benchmarks.nvbench.datasets.generate import fingerprint, generate
from benchmarks.nvbench.faults.inject import inject
from benchmarks.nvbench.oracle.reference import allocate, profit, revenue, weight
from benchmarks.nvbench.runners.run import evaluate


def event(customer, inp, out, cached):
    return {'customer': customer, 'input': inp, 'output': out, 'cached': cached}


def test_golden_financial_values():
    a, b = event('a', 1000000, 500000, 250000), event('b', 500000, 0, 0)
    assert revenue(a, ('2', '4', '1')) == D('3.750000')
    assert allocate('12', [a, b], 'equal')[0] == {'a': D('6.000000'), 'b': D('6.000000')}
    assert allocate('12', [a, b], 'token')[0] == {'a': D('9.000000'), 'b': D('3.000000')}
    assert allocate('37', [a, b], 'weighted')[0] == {'a': D('29.000000'), 'b': D('8.000000')}
    assert profit(D(10), D(4)) == (D('6.000000'), D('60.0000'))
    assert weight(event('a', 20000000, 4000000, 0), 'vantage') == D(9001)


def test_residual_and_unresolved():
    events = [event(c, 1, 0, 0) for c in 'abc']
    assert allocate('1', events, 'equal')[0] == {'a': D('.333333'), 'b': D('.333333'), 'c': D('.333334')}
    assert allocate('1', [], 'equal')[1] == 1
    assert allocate('1', [event('a', 1, 0, None)], 'weighted')[2] == 1
    assert revenue(event('a', 1, 0, None), ('1', '1', '1')) is None


def test_determinism_and_conservation():
    data = generate()
    assert fingerprint(data) == fingerprint(generate())
    assert inject(data, 'random', .2) == inject(data, 'random', .2)
    for method in ('equal', 'token', 'weighted', 'vantage'):
        result = evaluate(data, inject(data, 'random', .2), method)
        assert D(result['conservation_error']) == 0
        assert D(result['normalized_l1']) >= 0
