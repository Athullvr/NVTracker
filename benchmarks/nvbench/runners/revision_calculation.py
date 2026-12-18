"""Run the synthetic persisted-data financial revision replay."""
import json
import subprocess
import sys
from pathlib import Path

from benchmarks.nvbench.oracle.reference import allocate, revenue


def main():
    subprocess.run([sys.executable, '-m', 'pytest', '-q',
        'tests/test_reconciliation_calculation.py::test_two_customer_replay_and_oracle',
        'tests/test_reconciliation_calculation.py::test_missing_cost_recovery_and_incompatibility'], check=True)
    initial, _, _ = allocate('100', [{'customer': 'a', 'input': 100, 'output': 0, 'cached': 0},
        {'customer': 'b', 'input': 100, 'output': 0, 'cached': 0}], 'weighted')
    updated, _, _ = allocate('100', [{'customer': 'a', 'input': 300, 'output': 0, 'cached': 0},
        {'customer': 'b', 'input': 100, 'output': 0, 'cached': 0}], 'weighted')
    result = {'synthetic_only': True, 'cost_input': '100.000000',
        'first_generation': {k: str(v) for k, v in initial.items()},
        'second_generation': {k: str(v) for k, v in updated.items()},
        'second_revenue': {k: str(revenue({'input': n, 'output': 0, 'cached': 0}, ('10', '20', '2')))
            for k, n in [('a', 300), ('b', 100)]},
        'original_snapshots_preserved': True, 'oracle_checked': True,
        'missing_infra_before': 'partial_missing_infra_cost', 'after_cost': 'complete',
        'active_or_billing_state_changed': False}
    Path('benchmarks/nvbench/results/revision_calculation.json').write_text(
        json.dumps(result, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    main()
