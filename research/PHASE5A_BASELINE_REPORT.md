# Phase 5A baseline report

## Repository and environment

Inspected branch `master`, clean at start, HEAD `c77dd5f108f7ce0ee14a5274a9d1ce4bc9fe5443`; annotated tag `v0.1.0-rc1` resolves to that commit (tag object `59f4197ef8178e1caebe323a72044eef2ffeb2bd`). Linux x86_64 kernel 7.2.15-4-omarchy, Intel Core i5-13450HX (16 logical CPUs), Python 3.15.2, pytest 9.2.0, pytest-asyncio 1.5.0, Ruff 0.17.6, SQLAlchemy 2.1.9, aiosqlite 0.22.1. No external services or paid calls were used.

RC1 allocation supports token-proportional and static weighted (1 new input, 2 output, 0.25 cache), per deployment/completion-time window. Empty, zero-workload and unknown-cache weighted windows remain unallocated. Pricing resolves active, versioned customer/model policies by specificity and effective time; per-event revenue is rounded to six decimals. Usage canonical ingestion resolves identity and deduplicates request IDs, rejecting conflicts in customer, model and token counts. Infrastructure windows have source/deployment/time uniqueness and conflict checks; adapters include LiteLLM and OpenCost. Unknown cache is tracked separately from zero. Reconciliation states include complete, partial missing cache, infrastructure or usage, and no activity. Its snapshot preserves pricing policy IDs and rates, allocation IDs/methods, usage IDs/count and token/cache summaries. Status `complete` checks presence of usage and allocations, not end-to-end coverage. Reconciliations are idempotent by period/version and persisted snapshots; no historical records were modified. Billing exports have additional gates.

The pre-change suite collected 35 tests across phase 1, integration, allocation, reconciliation, audit, Stripe mock, cache telemetry, OpenCost, RC1, PostgreSQL and opt-in live Stripe. PostgreSQL tests require an external database; live Stripe was not enabled. Baseline `ruff check .` failed with eight existing import-order errors in Alembic files. New benchmark files pass Ruff. Full pytest was attempted but stalls at the first SQLite-backed `test_health_check` in this environment; it cannot be reported as passing. Independent oracle tests: 3 passed. See limitations below.

## Synthetic results

Raw per-customer results, exact decimal errors, scenarios and fingerprint are in `benchmarks/nvbench/results/baseline.json`. All cost inputs are invented. The following normalized L1 values compare each policy with its own complete-data allocation, not physical ground truth:

| Random missing events | Equal | Token | RC1 weighted formula | Vantage formula reproduction |
|---:|---:|---:|---:|---:|
| 0% | 0 | 0 | 0 | 0 |
| 5% | 0.0354 | 0.0358 | 0.0358 | 0.0355 |
| 10% | 0.0184 | 0.0189 | 0.0188 | 0.0185 |
| 20% | 0.0532 | 0.0528 | 0.0527 | 0.0529 |
| 30% | 0.0480 | 0.0471 | 0.0471 | 0.0475 |
| 50% | 0.1045 | 0.1042 | 0.1040 | 0.1043 |

Nonmonotonic results reflect one deterministic sample and changing sample composition; these numbers do not rank policies. Conservation error is zero for every observed-cost scenario, including incomplete usage: conservation alone does not establish correctness. At 20% targeted removal from alpha, normalized L1 is about 0.112. For a missing $5 window, L1 is 0.2273 and the missing $5 is known only to the simulator. One unknown cache event leaves $4 unresolved under the weighted and reproduced Vantage policies, while token/equal policies allocate it; revenue for the affected customer is unknown. The idle window contributes $2 separately. Profitability flips and revenue/margin differences are recorded in the raw results, but are policy and price dependent.

The duplicate and conflict rows measure naive raw-record sensitivity, not production handling. Existing code indicates exact repeats are idempotent and selected changed fields rejected, but that was not measured in this runner. The suite does not yet measure database-backed partial reconciliation, late-event replay or finalization coverage; the JSON records the latter as null. Nor does it compare full production allocation outputs to the oracle. Thus Phase 5A's requested end-to-end measurement and full-suite acceptance criteria remain **unverified**, and these results are a foundation rather than a completed reliability benchmark.

Recommended next phase: first add isolated database-backed replay of each fault, compare actual persisted allocations/revenues/snapshots and export eligibility with the oracle, test late replay and partial windows, and define a verifiable coverage denominator. Run it with supported Python and available PostgreSQL. Expand independent workload/window combinations and multiple seeds before considering a coverage-aware allocation design.
