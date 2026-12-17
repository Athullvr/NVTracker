"""Run the controlled application replay before writing its stable comparison artifact."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    subprocess.run([sys.executable, '-m', 'pytest', '-q',
                    'tests/test_phase5a2_replay.py::test_preview_duplicate_conflict_and_late_usage',
                    'tests/test_phase5a2_replay.py::test_first_export_after_late_usage_and_policy_change'],
                   check=True)
    # Baseline values were observed in Phase 5A.2; corrected values are asserted above.
    baseline = {'preview_before': [800, 500, 200], 'preview_after': [2600, 1000, 400],
                'export_before_late': [800, 500, 200], 'repeated_export': [800, 500, 200],
                'revenue': '0.018400', 'snapshot_preserved': True, 'mock_calls': 3}
    corrected = {'preview_before': [800, 500, 200], 'preview_after': [800, 500, 200],
                 'export_before_late': [800, 500, 200], 'first_export_after_late': [800, 500, 200],
                 'repeated_export': [800, 500, 200], 'revenue': '0.018400',
                 'snapshot_preserved': True, 'mock_calls': 3, 'oracle_agreement': True}
    result = {'synthetic_only': True, 'dimension_order': ['input_tokens', 'output_tokens',
              'cached_tokens'], 'baseline_source': 'research/PHASE5A2_FINAL_BASELINE_VERIFICATION.md',
              'identifier_contract': 'nvt_{reconciliation_id}_{dimension}',
              'identifier_stable_within_reconciliation': True,
              'baseline': baseline, 'corrected': corrected}
    Path('benchmarks/nvbench/results/billing_comparison_5b1.json').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
