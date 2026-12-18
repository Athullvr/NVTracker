# NVBench 03B: LiteLLM and SGLang

The protocol and results are in `research/EXPERIMENT03B_*`. Captures are local real inference; missing-log faults and $100 infrastructure cost are synthetic. `results/gateway.jsonl` is LiteLLM's actual callback, `run_*` contains client ledger and raw independently scraped SGLang metrics, and `evaluation.json` contains comparisons. Do not rerun capture without first saving these files: output filenames are reused and callback JSONL appends. The callback and response usage may share underlying serving accounting.

Evaluate preserved captures and verify:

```bash
.venv/bin/python -m benchmarks.nvbench.experiment03b.evaluate
.venv/bin/python -m pytest -q benchmarks/nvbench/experiment03b/test_adapter.py
.venv/bin/ruff check .
MPLBACKEND=Agg MPLCONFIGDIR=/tmp/nvbench_mpl PYTHONPATH=/tmp/nvbench_plotting:. .venv/bin/python -m benchmarks.nvbench.experiment03b.figures
```

Live reproduction requires the machine-specific isolated LiteLLM `/tmp/nvbench03b-gateway`, cached Qwen snapshot and temporary CUDA symlink layout described in the environment report. The successful SGLang command was:

```bash
env PATH=/home/athulvr/Projects/EVALBenchmark/.venv_sglang/bin:/tmp/nvbench03b-cuda/bin:/usr/bin:/bin CUDA_HOME=/tmp/nvbench03b-cuda LD_LIBRARY_PATH=/tmp/nvbench03b-cuda/lib64 CPATH=/home/athulvr/.cache/uv/archive-v0/_lFToq9mbqcjYePj/nvidia/cu13/include:/home/athulvr/.cache/uv/archive-v0/rJ8DBOO0trlCk19p/nvidia/cu13/include:/home/athulvr/.cache/uv/archive-v0/SHQOwPfTXNhwNwpN/nvidia/cu13/include:/home/athulvr/.cache/uv/archive-v0/ISY8Wl8p11UtBN6F/nvidia/cu13/include HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 XDG_CACHE_HOME=/tmp/nvbench03b-cache /home/athulvr/Projects/EVALBenchmark/.venv_sglang/bin/python -m sglang.launch_server --model-path /home/athulvr/.cache/huggingface/hub/models--Qwen--Qwen2.5-0.5B-Instruct/snapshots/7ae557604adf67be50417f59c2c2f167def9a775 --served-model-name local-qwen --host 127.0.0.1 --port 19081 --enable-metrics --mem-fraction-static 0.45 --context-length 1024 --disable-decode-cuda-graph --disable-prefill-cuda-graph --attention-backend triton --sampling-backend pytorch
```

Start the isolated gateway separately using `env LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_TELEMETRY=False PYTHONPATH=. /tmp/nvbench03b-gateway/bin/litellm --config benchmarks/nvbench/experiment03b/gateway.yaml --host 127.0.0.1 --port 19082`. After both are healthy run `.venv/bin/python -m benchmarks.nvbench.experiment03b.capture`. The local callback configuration has no authentication and is research-only. Stop both servers after collection. Existing tests were run with `NVTRACKER_GENERATION_PG_TEST_URL=postgresql+asyncpg://nvtracker:nvtracker@localhost:5433/nvtracker_5b2a_test timeout 120s .venv/bin/python -m pytest -q`; another existing test database uses its default isolated `nvtracker_test`.
