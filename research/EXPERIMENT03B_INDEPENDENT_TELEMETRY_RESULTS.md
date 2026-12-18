# Experiment 03B independent telemetry results

## Captured inference

A real local LiteLLM 1.81.10 gateway forwarded Qwen2.5-0.5B requests to SGLang 1.0.0 on the RTX 4050. One development window and five held-out windows each completed ten requests. LiteLLM's actual asynchronous success callback wrote request-level records; SGLang's separate `/metrics` endpoint was scraped before and after each window. Client response IDs match 60 callback records. All captures are synthetic prompts, and no paid service was used.

| Held-out seed | Gateway records | SGLang completed delta | Gateway / SGLang prompt tokens | Gateway / SGLang output tokens | SGLang cached-token delta |
|---|---:|---:|---:|---:|---:|
| 3401 | 10 | 10 | 1332 / 1332 | 114 / 114 | 1284 |
| 3402 | 10 | 10 | 1331 / 1331 | 116 / 116 | 1285 |
| 3403 | 10 | 10 | 1331 / 1331 | 118 / 118 | 1284 |
| 3404 | 10 | 10 | 1332 / 1332 | 116 / 116 | 1288 |
| 3405 | 10 | 10 | 1332 / 1332 | 114 / 114 | 1286 |

The sources are separately captured and use different processes, but they are not fully independent: LiteLLM's usage originates in the serving response, and SGLang metrics and response usage may share the same underlying tokenizer/finish accounting. The measurements do not test common-mode corruption, bypasses or source loss. The serving metrics' source labels indicate `engine_type=unified`, `model_name=local-qwen`, non-streaming request counters, and `cache_source=device` for cached tokens.

LiteLLM callback usage's `prompt_tokens_details` was null in these requests. The serving metric explicitly reports cached *prompt tokens*, not request counts or blocks; its high totals are plausible given repeated prompts and warmed cache but are not validated against per-request gateway cached-token values. The run-level capture cannot separately establish cold versus warm per-request accounting. Do not fill null values with zero.

## Simulated missing gateway records

Losses were applied only to stored LiteLLM callback views while retaining actual SGLang counter deltas. Among five held-out windows, five targeting patterns and five positive requested loss rates, **125/125 views** were marked missing; no alarms occurred in **25/25 repeated zero-loss views** (only five unique healthy windows). At the predeclared 20% rate, **25/25** views were detected. Precision and recall are 100% in these deliberately one-sided synthetic faults, not estimates of production accuracy. Requested 5% removal is one of ten records, so actual loss is 10%; actual counts are retained. Windows share one server process and workload structure; report descriptively, without inferential claims.

At 20% loss, request coverage is 80% by construction. Mean prompt-token coverage is **73.9% random, 71.8% customer-targeted, 73.9% long-targeted, 94.3% output-targeted and 53.4% repeated-prompt-targeted**. These are prompt-token shares, not physical GPU workload. Output-token coverage in these cases is approximately 79.2–79.6%. Repeat prompts serve as the cache-heavy-targeted proxy but per-request cache status is unavailable, so this is not a verified cache-hit-targeted experiment.

## Compatibility and remaining validation

The research adapter explicitly rejects changed or missing series, decreasing counters, incompatible declared scope, process and window or a declared scrape gap. Tests use constructed counter samples; no live restart, gap, misaligned window, in-flight concurrent scrape, retry, cancellation, streaming disconnect or backend-failure test was completed. Only before/after scrapes exist: a reset followed by enough work to exceed the old counter can evade a simple decrease check. The evaluator supplies process/window compatibility from this controlled sequential run; it cannot prove it automatically. Adapter tests do not establish actual reset-detection accuracy. Equal aggregate values do not prove source completeness.

The experiment supports the narrow H1 one-sided log-removal mechanism and illustrates H2's request/token difference. H3 and H4 remain unverified for actual failures and counter timing. A synthetic $100 request-coverage policy replay is saved per view; at 20% removal it attributes $80 to observed customers and retains $20 unresolved. No profitability or weighted-workload result is reported: required per-request cache quantities are unknown. This is a policy demonstration, not measured GPU expenditure or a real bill.

The five-run experiment is too small and correlated for meaningful population inference. See `EXPERIMENT03B_FINANCIAL_IMPLICATIONS.md` for consequences and `EXPERIMENT03B_ENVIRONMENT_REPORT.md` for setup and failed attempts. Tests: 72 existing passed, one live Stripe skipped; two adapter tests passed; repository-wide Ruff passed. Earlier artifacts were preserved.
