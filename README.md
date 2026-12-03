# NVTracker

**Inference monetisation, shared-GPU cost allocation, and margin reconciliation for AI inference providers.**

NVTracker connects existing inference and cloud-cost tooling—**LiteLLM**, **vLLM**, **OpenCost**, and **Stripe Billing Meters**—into an auditable financial ledger. Instead of replacing your inference gateway or GPU orchestrator, NVTracker ingests usage and infrastructure cost windows, attributes shared GPU costs to downstream customers, reconciles customer revenue against infrastructure cost, and exports validated billable usage to Stripe.

---

## Architecture Overview

```text
  LiteLLM / Direct API ──▶ POST /v1/integrations/usage ──┐
  OpenCost / Infra     ──▶ POST /v1/integrations/infrastructure-costs
                                                         │
                                                         ▼
  ┌──────────────────────────────────────────────────────────────┐
  │                    NVTracker (FastAPI + PostgreSQL)          │
  │                                                              │
  │  1. Identity Mapping     (external team/user/key → customer) │
  │  2. Cost Allocation      (TOKEN_PROPORTIONAL / WORKLOAD_WT)  │
  │  3. Pricing & Margin     (versioned policies, Decimal math)  │
  │  4. Stripe Export Ledger (idempotent Billing Meters, test)   │
  └──────────────────────────────────────────────────────────────┘
```

### Core Modules (`src/nvtracker/`)
- `api/v1/`:
  - `chat.py`, `models.py`: OpenAI-compatible `/v1/models` and `/v1/chat/completions` (mock provider for local dev).
  - `integrations.py`: Authenticated ingestion endpoints (`/v1/integrations/identity-mappings`, `/v1/integrations/usage`, `/v1/integrations/infrastructure-costs`).
  - `admin.py`: Customer, API key, cost-window allocation, pricing policy, margin reconciliation, and unallocated cost endpoints.
  - `billing.py`: Stripe Billing Meters mapping, preview, test-mode export, retry, and summary verification endpoints.
- `allocation/`: Deterministic time-window GPU cost allocation (`TOKEN_PROPORTIONAL`, `WORKLOAD_WEIGHTED`) with exact `Decimal` residual reconciliation.
- `reconciliation/`: Versioned `PricingPolicy` resolution (non-overlapping, customer/model overrides), non-double-counted cached token revenue, and `MarginReconciliation` with `snapshot_json` and partial-status tracking.
- `billing/`: `StripeBillingClient` abstraction (`RealStripeBillingClient` + `MockStripeBillingClient`), permanent `StripeUsageExport` ledger, 35-day timestamp validation, 24-hour retry window, and `uncertain` outcome handling.

---

## Local Setup

### 1. Environment
```bash
cp .env.example .env
```
Default PostgreSQL port is **`5433`** (`127.0.0.1:5433:5432`) to avoid conflicting with any existing PostgreSQL instance on `5432`.

### 2. Start PostgreSQL & Run Migrations
```bash
docker compose up -d postgres
pg_isready -h localhost -p 5433 -U nvtracker

python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/alembic upgrade head
```

### 3. Run the API Server
```bash
.venv/bin/uvicorn nvtracker.main:app --reload
```

---

## Testing & Verification

```bash
# Linter
.venv/bin/ruff check src tests

# Full suite (SQLite unit/API tests + PostgreSQL integration/E2E tests)
.venv/bin/pytest -v
```

### Current Verification Status
- **Verified**:
  - PostgreSQL 16 migrations `0001_initial` through `0007_phase3b1_widen_gross_margin_pct` on `nvtracker`, `nvtracker_test`, and fresh `nvtracker_audit_test`.
  - 22 SQLite unit/API tests + 4 PostgreSQL `asyncpg` integration/E2E tests (including `.with_for_update()` concurrent retry serialization and `NUMERIC(18, 4)` negative-margin precision).
- **Fixture / Mock Verified Only**:
  - `LiteLLMUsageAdapter`, `OpenCostAdapter`, `VLLMMetricsAdapter` (fixture payloads).
  - `StripeBillingClient` (`MockStripeBillingClient`; live `stripe_live` test is skipped unless `NVTRACKER_RUN_STRIPE_LIVE=1` and `sk_test_*` credentials are provided).
