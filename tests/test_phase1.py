import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import settings
from nvtracker.db.models import APIKey, UsageEvent


async def _create_customer_and_key(client: AsyncClient, name: str) -> tuple[str, str]:
    headers = {"X-Admin-Secret": settings.admin_secret}
    cust_resp = await client.post("/v1/admin/customers", json={"name": name}, headers=headers)
    assert cust_resp.status_code == 201
    customer_id = cust_resp.json()["id"]

    key_resp = await client.post(
        f"/v1/admin/customers/{customer_id}/keys",
        json={"name": "test-key"},
        headers=headers,
    )
    assert key_resp.status_code == 201
    return customer_id, key_resp.json()["api_key"]


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_invalid_and_missing_api_keys(client: AsyncClient) -> None:
    resp_missing = await client.get("/v1/models")
    assert resp_missing.status_code == 401

    resp_invalid = await client.get(
        "/v1/models", headers={"Authorization": "Bearer nvt_live_invalid"}
    )
    assert resp_invalid.status_code == 401


@pytest.mark.asyncio
async def test_api_key_is_not_stored_in_plaintext(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, raw_key = await _create_customer_and_key(client, "secure-corp")
    keys = (await db_session.execute(select(APIKey))).scalars().all()
    assert len(keys) == 1
    assert keys[0].key_hash != raw_key
    assert raw_key not in keys[0].key_prefix


@pytest.mark.asyncio
async def test_successful_inference_and_usage_record(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    customer_id, raw_key = await _create_customer_and_key(client, "acme")
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={
            "model": "mock-llm-7b",
            "messages": [{"role": "user", "content": "Hello world"}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "mock-llm-7b"
    assert body["usage"]["prompt_tokens"] > 0
    assert body["usage"]["completion_tokens"] > 0

    events = (await db_session.execute(select(UsageEvent))).scalars().all()
    assert len(events) == 1
    assert str(events[0].customer_id) == customer_id
    assert events[0].status == "completed"


@pytest.mark.asyncio
async def test_failed_inference_does_not_create_usage_record(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, raw_key = await _create_customer_and_key(client, "fail-corp")
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={
            "model": "mock-llm-7b",
            "messages": [{"role": "user", "content": "please __fail__ now"}],
        },
    )
    assert resp.status_code == 502
    events = (await db_session.execute(select(UsageEvent))).scalars().all()
    assert len(events) == 0


@pytest.mark.asyncio
async def test_duplicate_request_id_is_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, raw_key = await _create_customer_and_key(client, "idem-corp")
    headers = {"Authorization": f"Bearer {raw_key}", "X-Request-Id": "req-fixed-123"}
    payload = {
        "model": "mock-llm-7b",
        "messages": [{"role": "user", "content": "Hello"}],
    }
    r1 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    r2 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200

    events = (await db_session.execute(select(UsageEvent))).scalars().all()
    assert len(events) == 1


@pytest.mark.asyncio
async def test_customer_isolation(client: AsyncClient) -> None:
    cust_a, key_a = await _create_customer_and_key(client, "cust-a")
    cust_b, key_b = await _create_customer_and_key(client, "cust-b")

    await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={"model": "mock-llm-7b", "messages": [{"role": "user", "content": "From A"}]},
    )
    await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_b}"},
        json={"model": "mock-llm-7b", "messages": [{"role": "user", "content": "From B"}]},
    )

    admin_headers = {"X-Admin-Secret": settings.admin_secret}
    usage_a = (await client.get(f"/v1/admin/customers/{cust_a}/usage", headers=admin_headers)).json()
    usage_b = (await client.get(f"/v1/admin/customers/{cust_b}/usage", headers=admin_headers)).json()
    assert len(usage_a) == 1
    assert len(usage_b) == 1
    assert usage_a[0]["id"] != usage_b[0]["id"]
