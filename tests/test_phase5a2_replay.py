"""Isolated API replay; the only billing client is an in-memory stub."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from benchmarks.nvbench.oracle.reference import billable_quantities, revenue
from nvtracker.api.v1.billing import get_stripe_client
from nvtracker.billing.stripe_client import MeterEventResult
from nvtracker.config import settings

HEADERS = {'X-Admin-Secret': settings.admin_secret}


class FakeBilling:
    def __init__(self):
        self.events = []

    def create_meter_event(self, *, event_name, stripe_customer_id, value, identifier, timestamp):
        self.events.append((event_name, value, identifier))
        return MeterEventResult(identifier=identifier, response_ref='fake')


@pytest.fixture
async def replay(client: AsyncClient):
    fake = FakeBilling()
    client._transport.app.dependency_overrides[get_stripe_client] = lambda: fake
    end = datetime.now(UTC).replace(microsecond=0)
    start = end - timedelta(hours=1)
    async def post(path, body, expected=200):
        r = await client.post(path, json=body, headers=HEADERS)
        assert r.status_code == expected, (path, r.status_code, r.text)
        return r.json()

    cust = await post('/v1/admin/customers', {'name': 'synthetic'}, 201)
    cid = cust['id']
    await post('/v1/integrations/identity-mappings', {'customer_id': cid, 'source': 'litellm',
        'external_identity_type': 'team_id', 'external_identity_value': 'team'}, 201)
    await post('/v1/admin/pricing-policies', {'input_price_per_1m': '10',
        'output_price_per_1m': '20', 'cached_price_per_1m': '2',
        'effective_start': (start - timedelta(days=1)).isoformat(), 'version': 'v1'}, 201)
    await post('/v1/admin/stripe/customer-mappings', {'customer_id': cid,
        'stripe_customer_id': 'cus_synthetic'}, 201)
    for dim in ('input_tokens', 'output_tokens', 'cached_tokens'):
        await post('/v1/admin/stripe/meter-mappings', {'dimension': dim,
            'stripe_meter_id': f'meter_{dim}', 'stripe_meter_event_name': f'event_{dim}',
            'stripe_price_id': f'price_{dim}', 'currency': 'USD',
            'pricing_policy_version': 'v1'}, 201)
    event = {'request_id': 'event-1', 'source': 'litellm', 'external_customer_id': 'team',
        'model': 'synthetic', 'deployment_id': 'bench', 'prompt_tokens': 1000,
        'completion_tokens': 500, 'cached_tokens': 200,
        'request_completed_at': (start + timedelta(minutes=10)).isoformat(), 'latency_ms': 1}
    cost = {'source': 'opencost', 'deployment_id': 'bench', 'model': 'synthetic',
        'window_start': start.isoformat(), 'window_end': end.isoformat(),
        'total_gpu_cost': '1', 'currency': 'USD'}
    rec = {'customer_id': cid, 'period_start': start.isoformat(), 'period_end': end.isoformat()}
    return client, post, event, cost, rec, fake


async def alloc(post, win):
    return await post(f"/v1/admin/cost-windows/{win['id']}/allocate",
                      {'method': 'TOKEN_PROPORTIONAL', 'calculation_version': 'v1'})


async def preview(client, rec):
    return await client.get(f"/v1/admin/stripe/reconciliations/{rec['id']}/preview", headers=HEADERS)


@pytest.mark.asyncio
async def test_preview_duplicate_conflict_and_late_usage(replay):
    client, post, event, cost, rec_request, fake = replay
    assert (await post('/v1/integrations/usage', event))['created']
    assert not (await post('/v1/integrations/usage', event))['created']
    conflict = {**event, 'completion_tokens': 999}
    await post('/v1/integrations/usage', conflict, 409)
    win = await post('/v1/integrations/infrastructure-costs', cost)
    assert (await alloc(post, win))['created']
    first = await post('/v1/admin/reconciliations', rec_request)
    snapshot = deepcopy(first['snapshot'])
    assert first['status'] == 'complete'
    assert first['revenue'] == str(revenue({'input': 1000, 'output': 500, 'cached': 200},
                                           ('10', '20', '2')))
    before = await preview(client, first)
    assert before.status_code == 200
    quantities = {r['dimension']: r['quantity'] for r in before.json()}
    assert quantities == billable_quantities([{'input': 1000, 'output': 500, 'cached': 200}])
    exported = await post(f"/v1/admin/stripe/reconciliations/{first['id']}/export", {})
    assert len(fake.events) == 3
    await post('/v1/integrations/usage', {**event, 'request_id': 'late', 'prompt_tokens': 2000})
    assert not (await alloc(post, win))['created']
    again = await post('/v1/admin/reconciliations', rec_request)
    assert again['id'] == first['id'] and not again['created']
    assert again['snapshot'] == snapshot and again['revenue'] == first['revenue']
    after = await preview(client, again)
    assert after.status_code == 200
    assert {r['dimension']: r['quantity'] for r in after.json()} == {
        'input_tokens': 2600, 'output_tokens': 1000, 'cached_tokens': 400}
    second_export = await post(f"/v1/admin/stripe/reconciliations/{first['id']}/export", {})
    assert len(fake.events) == 3
    assert [(x['identifier'], x['quantity']) for x in exported] == [
        (x['identifier'], x['quantity']) for x in second_export]


@pytest.mark.asyncio
async def test_late_cost_remains_partial_and_snapshot_unchanged(replay):
    client, post, event, cost, rec_request, _ = replay
    await post('/v1/integrations/usage', event)
    first = await post('/v1/admin/reconciliations', rec_request)
    assert first['status'] == 'partial_missing_infra_cost'
    assert (await preview(client, first)).status_code == 422
    win = await post('/v1/integrations/infrastructure-costs', cost)
    await alloc(post, win)
    again = await post('/v1/admin/reconciliations', rec_request)
    assert again['id'] == first['id'] and not again['created']
    assert again['status'] == first['status'] and again['snapshot'] == first['snapshot']
    assert again['allocated_infra_cost'] == first['allocated_infra_cost']


@pytest.mark.asyncio
async def test_unknown_cache_and_no_usage(replay):
    client, post, event, cost, rec_request, _ = replay
    no_usage = await post('/v1/admin/reconciliations', rec_request)
    assert no_usage['status'] == 'no_activity'
    assert (await preview(client, no_usage)).status_code == 422
    # A distinct reconciliation period is needed because no_activity is persisted idempotently.
    unknown = {k: v for k, v in event.items() if k != 'cached_tokens'}
    await post('/v1/integrations/usage', unknown)
    win = await post('/v1/integrations/infrastructure-costs', cost)
    await alloc(post, win)
    request = {**rec_request, 'pricing_policy_version': 'v1', 'allocation_calculation_version': 'v2'}
    partial = await post('/v1/admin/reconciliations', request)
    assert partial['status'] == 'partial_missing_cached_telemetry'
    assert (await preview(client, partial)).status_code == 422
