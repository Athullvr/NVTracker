# Context and positioning

Research reviewed 2026-12-18. These sources establish related work, not superiority or novelty.

- [Vantage inference allocation](https://www.vantage.sh/blog/inference-allocation): request plus weighted token-type units per 1,000 tokens, with provider/model/day matching and full daily cost including idle. The NVBench formula is independently reproduced with explicit assumptions and different window boundaries; no Vantage product was run.
- [unalloc](https://github.com/timurista/unalloc) and [Who Pays for the KV Cache?](https://arxiv.org/abs/2609.24991): cross-ledger attribution and unowned/double-counted spend; the paper cautions that alternative allocation meters are not ground truth. unalloc describes inference cost allocation as OpenCost's responsibility, and request-level splitting and idle assignment as roadmap items. It is not a directly comparable request allocator in this suite.
- [JouleShare paper](https://arxiv.org/abs/2608.00026) and [code](https://github.com/rocky-lq/LLM-Energy-Attribution): measured request-level energy and Shapley references are a distinct research setting. NVBench has no GPU power or Shapley measurements.
- [OpenCost inference cost tracking](https://github.com/opencost/opencost/blob/develop/docs/inference-cost-tracking.md): joins model and namespace with infrastructure and token metrics, splits input/output using measured prefill/decode time or a multiplier fallback, and reports cache savings. It has separate allocation and usage cost bases. This data is absent here; implementing an allegedly equivalent baseline would be misleading.
- [OpenMeter cost attribution](https://openmeter.io/blog/launchweek-1-day-3-cost-attribution/): associates resource costs with meters and rate cards.
- [LiteLLM provider cost reconciliation](https://docs.litellm.ai/docs/proxy/spend_capture_rate): compares captured provider spend with provider bills; the referenced documentation says this capability is upcoming rather than stable. This capture ratio is not the synthetic request coverage in NVBench.

The opportunity to investigate is reproducible financial assurance, replay and clearly qualified completeness; these references do not establish a unique or superior product. No source code from these projects was copied.
