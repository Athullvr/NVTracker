# NVTracker

Inference monetisation and cost-reconciliation platform for AI inference providers.

## Product Direction

NVTracker connects existing inference and infrastructure tools rather than replacing them:

- **LiteLLM**: Inference gateway, API keys, customer identities, and request usage.
- **vLLM**: Model inference and workload metrics.
- **OpenCost**: Infrastructure cost allocation.
- **Stripe Billing**: Usage-based billing and payment collection (planned).

NVTracker ingests customer-level usage and GPU infrastructure cost windows, maps external identities to NVTracker customers, estimates each customer's share of shared GPU costs, and reconciles infrastructure costs against customer-facing charges.

## Architecture Overview

- `src/nvtracker/db/`: SQLAlchemy ORM models (`Customer`, `APIKey`, `UsageEvent`, `IdentityMapping`, `InfrastructureCostWindow`, `CostAllocation`) and async session management.
- `src/nvtracker/integrations/`: Canonical Pydantic contracts (`CanonicalUsageEvent`, `CanonicalInfrastructureCostWindow`, `CanonicalIdentityMapping`, `CanonicalCostAllocation`), source adapter protocols (`UsageSourceAdapter`, `InfrastructureCostSourceAdapter`, `MetricsSourceAdapter`), fixture-based adapters (`LiteLLMUsageAdapter`, `OpenCostAdapter`, `VLLMMetricsAdapter`), and idempotent ingestion services.
- `src/nvtracker/api/v1/`:
  - `POST /v1/integrations/identity-mappings`
  - `POST /v1/integrations/usage`
  - `POST /v1/integrations/infrastructure-costs`
  - Existing `/v1/models`, `/v1/chat/completions`, `/v1/admin/*`, and `/health`.

## Current Implementation Status

- **Phase 1**: FastAPI foundation, customer/API-key auth, mock inference provider, `/v1/chat/completions`, and idempotent `UsageEvent` persistence.
- **Phase 2A (Current)**: Canonical data contracts, `IdentityMapping`, `InfrastructureCostWindow`, `CostAllocation` schema, fixture-based adapters, and authenticated `/v1/integrations/*` ingestion endpoints.
- **Not yet implemented**: Live LiteLLM/OpenCost/vLLM network connectors, time-window cost-allocation algorithm, Stripe Billing integration, and frontend.

## Testing

```bash
.venv/bin/ruff check src tests
.venv/bin/pytest -v
```

> **Note**: Automated tests currently run against in-memory `sqlite+aiosqlite`. Live PostgreSQL, LiteLLM, OpenCost, and vLLM deployments are required to verify production integration end-to-end.
