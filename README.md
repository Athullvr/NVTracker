# NVTracker

Usage-based billing and cost attribution platform for AI inference APIs.

## Phase 1 Setup

1. Copy `.env.example` to `.env` and adjust secrets if needed.
2. Start PostgreSQL:
   ```bash
   docker compose up -d postgres
   ```
3. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```
4. Run database migrations:
   ```bash
   alembic upgrade head
   ```
5. Start the API server:
   ```bash
   uvicorn nvtracker.main:app --reload
   ```

## Quick Test Flow

1. Create a customer:
   ```bash
   curl -X POST http://localhost:8000/v1/admin/customers \
     -H "X-Admin-Secret: change-me-in-production" \
     -H "Content-Type: application/json" \
     -d '{"name": "acme-ai"}'
   ```
2. Create an API key for that customer:
   ```bash
   curl -X POST http://localhost:8000/v1/admin/customers/<CUSTOMER_ID>/keys \
     -H "X-Admin-Secret: change-me-in-production" \
     -H "Content-Type: application/json" \
     -d '{"name": "dev-key"}'
   ```
3. Send an OpenAI-compatible chat completion request:
   ```bash
   curl -X POST http://localhost:8000/v1/chat/completions \
     -H "Authorization: Bearer <API_KEY>" \
     -H "Content-Type: application/json" \
     -d '{"model": "mock-llm-7b", "messages": [{"role": "user", "content": "Hello"}]}'
   ```

## Running Tests

```bash
pytest
```
