# NVBench Experiment 02

Synthetic-only, read-only research code. Execute from repository root. No production integration, network calls, or database changes are performed by these experiment commands.

```bash
.venv/bin/python -m benchmarks.nvbench.experiment02.development
.venv/bin/python -m benchmarks.nvbench.experiment02.runner
.venv/bin/python -m benchmarks.nvbench.experiment02.statistics
.venv/bin/python -m pytest -q benchmarks/nvbench/experiment02/tests
.venv/bin/ruff check .
```

`figures.py` requires a separately available matplotlib installation; no dependency is added to NVTracker. The figures were generated in the existing local environment with:

```bash
MPLBACKEND=Agg MPLCONFIGDIR=/tmp/nvbench_mpl PYTHONPATH=/tmp/nvbench_plotting:. .venv/bin/python -m benchmarks.nvbench.experiment02.figures
```

When matplotlib is installed in the project environment, use `MPLBACKEND=Agg .venv/bin/python -m benchmarks.nvbench.experiment02.figures`. Python 3.15.2 and Ruff 0.17.6 were used. Held-out seeds 3101–3130, development seeds 2001–2008 and the statistical random seed 20261220 are fixed. `heldout.json` records per-seed dataset SHA-256 fingerprints; rerunning generated the identical SHA-256 `10455f1c689d0bb1bd5ecd9a8f7b5facbb3b53102111d4c8078b5a247e371654`. Runtime-dependent plots are not included in this reproducibility claim.

`results/complete_reference_traces.json` and `reference_financials.json` contain complete evaluation-only reference information; they are never input to a method. `heldout.json` contains scenario-level and per-customer outcomes, bounds, cost conservation, counter-derived abstentions, and data fingerprints. `statistics.json` contains predeclared clustered inference. Method and scenario assumptions are in `research/EXPERIMENT02_METHODOLOGY.md` and the fixed protocol in `research/EXPERIMENT02_PROTOCOL.md`. `figures/` contains eight paired SVG/PDF plots. Figures are synthetic comparisons, not physical GPU-cost estimates.
