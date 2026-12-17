# Phase 5B.1 snapshot-bound billing integrity

Baseline release `v0.1.0-rc1` commit `c77dd5f108f7ce0ee14a5274a9d1ce4bc9fe5443`; starting checkout `7d4f278f8894309c6997cf79c90e6a36ec9b04b7`. No live Stripe, paid services or historical financial record changes were used.

## Root cause and correction

Reconciliation selected completed usage and wrote IDs, prompt/output totals, known cached total and rates into its JSON snapshot, then reused the existing reconciliation on later calls. `compute_billable_quantities` instead selected current period usage each time a preview or first export ran. A delayed event therefore changed preview or a first export without changing reconciliation revenue or snapshot. Repeated exports returned the existing ledger and retries used stored records.

New reconciliations freeze all three billable quantities and cache completeness alongside the existing evidence; preview and first export use only that snapshot. Valid known-cache RC1 aggregates can be reconstructed, subject to the per-event validity assumption described in [snapshot contract](SNAPSHOT_BILLING_CONTRACT.md); insufficient or malformed snapshots fail with an explicit precondition error. An existing incompatible ledger is not rewritten; preview reports the conflict, while repeat export returns its existing records. No database migration or historical backfill was performed. A reconciliation row lock serializes concurrent first exports on PostgreSQL; existing export identifiers and retry semantics are preserved.

## Synthetic comparative replay

`benchmarks/nvbench/results/billing_comparison_5b1.json` contains the deterministic comparison. The baseline values come from the Phase 5A.2 report; corrected values are asserted by the same API replay and a separate first-export-after-delay test. For original input/output/cache 1000/500/200, the independent oracle gives billable noncached input/output/cache **800/500/200** and revenue **0.018400** USD. After a second delayed event, baseline preview changed to **2600/1000/400**, while its existing export remained **800/500/200**. Corrected preview remains **800/500/200**; both the first export after late arrival and a repeated export use those same quantities. The original reconciliation snapshot and revenue remain unchanged; the existing-export case and the first-after-delay case each make three mock calls total, with no calls on repeat. Identifiers remain `nvt_{reconciliation_id}_{dimension}` within the same reconciliation. Synthetic token data and costs are not GPU measurements.

A pre-existing ledger deliberately made inconsistent with its snapshot caused preview to return 422 and repeat export to return that ledger unchanged; no additional mock calls occurred. Pricing-policy deactivation after reconciliation did not alter the preview. Unknown cache and incompatible meter mappings remain blocked by existing safeguards. Historical missing/unknown-cache evidence and malformed snapshot fields return 422 instead of reading current events. Late cost still does not revise an existing reconciliation; coverage of missing data remains outside scope.

## Reproduction and validation

```sh
.venv/bin/ruff check .
timeout 120s .venv/bin/python -m benchmarks.nvbench.runners.billing_comparison
timeout 120s .venv/bin/python -m pytest -q tests/test_postgres_billing_integration.py tests/test_postgres_e2e.py tests/test_phase5a2_replay.py
timeout 120s .venv/bin/python -m pytest -q
```

The database tests use the existing isolated `nvtracker_test` PostgreSQL database. Commands requiring SQLite asynchronous wakeups or PostgreSQL access ran outside the execution sandbox, as diagnosed in the Phase 5A.2 report. Environment: Linux x86_64 7.2.15-4-omarchy, Python 3.15.2, PostgreSQL 16.16, pytest 9.2.0, SQLAlchemy 2.1.9, Ruff 0.17.6. Final full suite: **44 passed, 1 skipped**, one Starlette deprecation warning; skipped test is opt-in live Stripe. The PostgreSQL subset includes concurrent first-export and retry checks. Ruff passed. Earlier Phase 5A artifacts are preserved.

Files changed: `src/nvtracker/reconciliation/service.py`, `src/nvtracker/billing/service.py`, `tests/test_phase5a2_replay.py`, `tests/test_postgres_billing_integration.py`, `benchmarks/nvbench/runners/billing_comparison.py`, its new JSON output, and this report plus the snapshot contract. The PostgreSQL seed now includes legacy snapshot totals because a handcrafted reconciliation without any snapshot correctly cannot be billed. The old late-arrival assertion was updated to assert the corrected behavior; other baseline assertions remain.

## Remaining work

No coverage assurance is implied by snapshot consistency. Existing snapshots may be incomplete, legacy exports may disagree, and database-level mutation of JSON is not prevented. Mapping edits and SQLite concurrent creation are not frozen/serialized by the PostgreSQL row lock. For Phase 5B.2, design explicit immutable reconciliation revisions, late-event/cost eligibility and lineage, snapshot-bound mapping/version semantics, operator review of legacy mismatches, and safe export adjustment/idempotency handling before implementing revisions. Do not silently alter historical charges.
