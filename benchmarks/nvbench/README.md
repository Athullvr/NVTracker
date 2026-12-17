# NVBench: synthetic financial reliability foundation

Run from the repository root with the existing development environment:

```sh
.venv/bin/python -m benchmarks.nvbench.runners.run
.venv/bin/python -m pytest -q tests/test_nvbench.py
.venv/bin/ruff check benchmarks tests/test_nvbench.py
```

The runner overwrites only the two generated files in `results/`; it does not connect to a database or any service. `complete_dataset.json` is the intact synthetic reference and `baseline.json` contains the fault results. Dollar amounts are invented scenario inputs, **not measured GPU expenditure**. See [methodology](../../research/NVBENCH_METHODOLOGY.md), [baseline report](../../research/PHASE5A_BASELINE_REPORT.md), and [competitive positioning](../../research/COMPETITIVE_POSITIONING.md).
