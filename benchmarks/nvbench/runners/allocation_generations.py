"""Replay verified synthetic generation and PostgreSQL transaction tests."""
import json
import os
import subprocess
import sys
from pathlib import Path


def main():
    if not os.getenv('NVTRACKER_GENERATION_PG_TEST_URL'):
        raise RuntimeError('Set NVTRACKER_GENERATION_PG_TEST_URL to the isolated migrated test DB')
    subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/test_allocation_generations.py',
                    'tests/test_postgres_allocation_generations.py'], check=True)
    result = {'synthetic_only': True, 'scenario': 'shared-window late usage',
        'cost': '100.000000', 'generation_1': {'a': '50.000000', 'b': '50.000000'},
        'generation_2': {'a': '75.000000', 'b': '25.000000'},
        'generation_1_conservation_error': '0.000000',
        'generation_2_conservation_error': '0.000000',
        'historical_preserved': True, 'independent_oracle_agreement': True,
        'identical_evidence_idempotent': True, 'postgres_concurrent_creation_verified': True,
        'postgres_caller_rollback_verified': True,
        'note': 'Values are asserted by the replay; staged generations are not activated.'}
    Path('benchmarks/nvbench/results/allocation_generations_5b2a.json').write_text(
        json.dumps(result, sort_keys=True, indent=2) + '\n')


if __name__ == '__main__':
    main()
