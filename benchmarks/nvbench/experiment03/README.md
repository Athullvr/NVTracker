# Experiment 03: real inference, simulated log loss

The protocol is `research/EXPERIMENT03_PROTOCOL.md`; outcomes, metric limitations and environment are in the corresponding `research/EXPERIMENT03_*` reports. This is a small local research wrapper, **not vLLM, SGLang or LiteLLM**. Its response and scraped counters share instrumentation; it cannot validate independent failure domains. Raw request records and scrapes from the development and five held-out windows are under `results/`. `evaluation.json` records actual removals and unsupported cache/financial status. The server was stopped after capture.

Re-evaluate saved captures without GPU or network:

```bash
.venv/bin/python -m benchmarks.nvbench.experiment03.evaluate
.venv/bin/python -m pytest -q benchmarks/nvbench/experiment03/test_adapter.py
.venv/bin/ruff check .
```

Figures need an existing matplotlib installation; here:

```bash
MPLBACKEND=Agg MPLCONFIGDIR=/tmp/nvbench_mpl PYTHONPATH=/tmp/nvbench_plotting:. .venv/bin/python -m benchmarks.nvbench.experiment03.figures
```

To repeat live capture on this particular machine, set `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`, run `/home/athulvr/Projects/EVALBenchmark/.venv/bin/python -m benchmarks.nvbench.experiment03.transformers_server`, then in another shell run `.venv/bin/python -m benchmarks.nvbench.experiment03.capture`. This writes over this experiment's raw capture filenames: preserve them first when comparing runs. The cached model path and external environment are machine-specific. The server is bound to localhost only, has no authentication, and is for isolated short experiments, not deployment. Capture creates real GPU load; no payment or external inference service is used.

The full application regression command used an existing isolated database: `NVTRACKER_GENERATION_PG_TEST_URL=postgresql+asyncpg://nvtracker:nvtracker@localhost:5433/nvtracker_5b2a_test timeout 120s .venv/bin/python -m pytest -q`. The default isolated `nvtracker_test` PostgreSQL database was also used by existing tests.
