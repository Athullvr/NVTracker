# NVBench experiment 01

Research-only, synthetic workload and synthetic dollar costs. Nothing here changes production allocation or billing. The preregistered protocol is `research/EXPERIMENT01_PROTOCOL.md`; reports and limitations are in `research/EXPERIMENT01_*`.

```sh
.venv/bin/python -m benchmarks.nvbench.experiment01.development
.venv/bin/python -m benchmarks.nvbench.experiment01.runner
.venv/bin/python -m benchmarks.nvbench.experiment01.statistics
.venv/bin/python -m pytest -q tests/test_experiment01_coverage.py
```

`complete_reference_traces.json` retains the complete synthetic traces separately; only the evaluator generates simulated aggregates from them. `heldout.json` is deterministic; `runtime.json` is deliberately nondeterministic. Dataset fingerprints are hashes of canonical complete synthetic traces; development seeds are 1–4, held-out 101–120, fault seed is `seed * 1009 + 17`. The runtime file is separate from the statistical results. `statistics.json` uses seed 20261219. Existing NVBench outputs are untouched.

To regenerate the vector figures, make Matplotlib available separately and run `MPLBACKEND=Agg python -m benchmarks.nvbench.experiment01.figures`; this experiment used Matplotlib 3.11.2 installed under `/tmp/nvbench_plotting`, without adding a project dependency. The SVG and PDF figures are in `figures/`.
