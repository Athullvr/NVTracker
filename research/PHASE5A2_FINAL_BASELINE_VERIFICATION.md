# Phase 5A.2 final baseline verification

Reference release `v0.1.0-rc1`: `c77dd5f108f7ce0ee14a5274a9d1ce4bc9fe5443`. Starting checkout: `3e5d432a5d3b34f50e10a08947123f5d8e22f928`, clean. All replay data are synthetic. No production financial data, Stripe credentials or live Stripe calls were used.

## PostgreSQL and regression

`psql` and Docker clients are installed; no `postgres` server binary was found on PATH. Docker inspection found the existing `nvtracker-postgres-1` container stopped, and a separate `postgres18` container on port 5432. The repository compose file binds its PostgreSQL service to `127.0.0.1:5433`. The stopped existing NVTracker container was started; its test database `nvtracker_test` already existed and its `alembic_version` was `0008_phase3c1h_cached_tokens_known`, the repository head migration. Server: PostgreSQL 16.16, x86_64 Alpine. No database was created, deleted or migrated. Tests used the configured `nvtracker_test` database, not `nvtracker`. The container was left running.

Commands (Docker socket, local database network access and SQLite asynchronous wakeups require execution outside this session's sandbox):

```sh
docker ps -a --format '{{.Names}} {{.Status}} {{.Ports}}'
docker start nvtracker-postgres-1
docker exec nvtracker-postgres-1 psql -U nvtracker -d postgres -Atc "SELECT datname FROM pg_database WHERE datname IN ('nvtracker','nvtracker_test') ORDER BY datname"
docker exec nvtracker-postgres-1 psql -U nvtracker -d nvtracker_test -Atc 'SELECT version_num FROM alembic_version'
timeout 120s .venv/bin/python -m pytest -q tests/test_postgres_billing_integration.py tests/test_postgres_e2e.py
timeout 120s .venv/bin/python -m pytest -q
.venv/bin/ruff check .
```

Results: PostgreSQL tests **4 passed**. Full suite **40 passed, 1 skipped**, one Starlette deprecation warning; the opt-in live Stripe test was skipped. Ruff passed. Python 3.15.2, pytest 9.2.0, pytest-asyncio 1.5.0, SQLAlchemy 2.1.9, aiosqlite 0.22.1, Ruff 0.17.6; Linux x86_64 7.2.15-4-omarchy, Intel i5-13450HX. See the 5A.1 report for bounded evidence of the sandbox's cross-thread event-loop wakeup failure. The full suite runs outside the sandbox without altering tests to mask it.

## Billing preview and delayed records

Reproduce with `timeout 60s .venv/bin/python -m pytest -q tests/test_phase5a2_replay.py` outside the affected sandbox. The tests use a fresh in-memory SQLite database per test, authenticated APIs, local customer/meter mappings and an in-memory mock billing client. They never contact Stripe. Their current relative timestamps satisfy the preview's 35-day/future-skew validation. For input 1000, output 500 and cached 200, the independent oracle predicts billable noncached input 800, output 500 and cached 200; preview returned HTTP 200 and these quantities. Duplicate ingestion returned `created=false` and conflicting output returned HTTP 409; neither changed preview quantities or revenue. Unknown cache with unequal rates produced `partial_missing_cached_telemetry` and preview HTTP 422. Missing infrastructure produced `partial_missing_infra_cost` and HTTP 422; no usage and no allocation produced `no_activity` and HTTP 422. This test does not separately construct the `partial_missing_usage` state.

With a complete reconciliation created before a delayed event, re-running the same allocation returns the existing allocation (`created=false`) and re-running reconciliation returns the same ID (`created=false`), revenue and snapshot. No new reconciliation is created and the original financial snapshot is unchanged. **Preview is not snapshot-bound**: after adding the second event, preview quantities changed from 800/500/200 to 2600/1000/400 while reconciliation revenue and snapshot remained the earlier values. An initial mock export made before late arrival created three records; a repeated mock export returned the same identifiers and quantities and made no additional mock calls. This verifies the tested existing-export path, not every retry or concurrent export condition. The test does not assert that different calculation versions reject changes; existing versioning is a separate behavior.

With an initial usage event but no cost, reconciliation stored `partial_missing_infra_cost`. A cost window was then ingested and allocated; repeating the same reconciliation returned the original partial row and unchanged snapshot/cost. Thus neither late usage nor late cost automatically refreshes the same reconciliation. No production semantics were modified.

The reconciliation status alone is not an assurance of full source coverage: earlier 5A.1 replay observed complete statuses with synthetic missing usage or cost windows. A successful preview confirms only the current implementation's gates and mappings, not completeness of source data or agreement between a frozen financial snapshot and live quantities.

Files changed in this phase: `benchmarks/nvbench/oracle/reference.py` (independent known-cache quantity calculator), `tests/test_phase5a2_replay.py`, this report, and `research/FINANCIAL_COVERAGE_ASSURANCE_SPEC.md`. Existing benchmark result files remain unchanged.
