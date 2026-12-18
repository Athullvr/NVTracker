from decimal import Decimal

from benchmarks.nvbench.experiment01.core import (
    aggregate,
    assessment,
    dataset,
    digest,
    fault,
    run_method,
)


def test_coverage_states_and_no_false_completeness():
    data = dataset(4)
    events = [e for e in data['events'] if e['window'] == 0]
    totals = aggregate(data['events'], 0)
    assert assessment(events, totals, 0)[0] == 'consistent_unverified'
    assert assessment(events[:-1], totals, 0)[0] == 'missing_observed'
    assert assessment(events, None, 0)[0] == 'unavailable'
    for key in ('reset', 'gap'):
        assert assessment(events, {**totals, key: True}, 0)[0] in ('unsupported', 'unavailable')
    assert assessment(events, {**totals, 'aligned': False}, 0)[0] == 'unsupported'
    assert assessment(events, {**totals, 'input': totals['input'] - 1}, 0)[0] == 'conflicting'
    assert assessment([{**events[0], 'cached': None}], totals, 0)[0] == 'unsupported'


def test_conservation_and_unresolved_from_known_gap():
    data = dataset(11)
    totals = [aggregate(data['events'], i) for i in range(4)]
    observed = fault(data, 'customer', .2, 19)
    p1 = run_method('workload_coverage', observed, totals, data['costs'])
    assert p1['unresolved'] > 0
    assert sum(p1['costs'].values()) + p1['unresolved'] + p1['idle'] == Decimal(22)
    totals[0]['gap'] = True
    unsupported = run_method('workload_coverage', observed, totals, data['costs'])
    assert unsupported['states'][0] == 'unavailable'
    assert unsupported['unresolved'] >= Decimal(5)
    assert sum(unsupported['costs'].values()) + unsupported['unresolved'] + unsupported['idle'] == Decimal(22)


def test_seeded_data_and_faults_are_reproducible():
    data = dataset(11)
    assert digest(data) == digest(dataset(11))
    assert fault(data, 'long', .2, 99) == fault(data, 'long', .2, 99)
    assert digest(data) != digest(dataset(12))


def test_zero_workload_and_zero_cost():
    totals = [{'request': 0, 'input': 0, 'output': 0, 'cached': 0, 'window': i,
               'deployment': 'synthetic', 'model': 'synthetic', 'aligned': True,
               'reset': False, 'gap': False, 'semantics': 'completed'} for i in range(4)]
    result = run_method('workload_coverage', [], totals, ['0', '2', '0', '0'])
    assert result['idle'] == 2 and result['unresolved'] == 0
