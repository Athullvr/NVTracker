"""Replay synthetic faults through authenticated APIs and isolated in-memory SQLite."""
import asyncio
import json
import logging
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from benchmarks.nvbench.datasets.generate import fingerprint, generate
from benchmarks.nvbench.faults.inject import inject
from benchmarks.nvbench.oracle.reference import allocate, revenue
from nvtracker.config import settings
from nvtracker.db.models import Base
from nvtracker.db.session import get_db
from nvtracker.main import create_app

D = Decimal
START = '2026-12-03T00:00:00Z'
END = '2026-12-03T04:00:00Z'


def stamp(hour):
    return f'2026-12-03T{hour:02}:00:00Z'


async def scenario(kind):
    complete = generate()
    data = complete if kind in ('complete', 'zero', 'price_change', 'out_of_order') else inject(
        complete, kind, .2 if kind in ('random', 'customer', 'workload', 'delayed') else 0)
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        app = create_app()

        async def override():
            yield session

        app.dependency_overrides[get_db] = override
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test',
                               headers={'X-Admin-Secret': settings.admin_secret}) as client:
            async def post(path, payload, expected=200):
                response = await client.post(path, json=payload)
                assert response.status_code == expected, (path, response.status_code, response.text)
                return response.json()

            ids = {}
            for name, rates in complete['rates'].items():
                ids[name] = (await post('/v1/admin/customers', {'name': name}, 201))['id']
                await post('/v1/integrations/identity-mappings', {
                    'customer_id': ids[name], 'source': 'litellm',
                    'external_identity_type': 'team_id', 'external_identity_value': name}, 201)
                for start, end, mult in ([(START, stamp(2), 1), (stamp(2), None, 2)]
                                         if kind == 'price_change' else [(START, None, 1)]):
                    await post('/v1/admin/pricing-policies', {
                        'customer_id': ids[name], 'input_price_per_1m': str(D(rates[0]) * mult),
                        'output_price_per_1m': str(D(rates[1]) * mult),
                        'cached_price_per_1m': str(D(rates[2]) * mult),
                        'effective_start': start, 'effective_end': end, 'version': 'v1'}, 201)
            events = list(reversed(data['events'])) if kind == 'out_of_order' else data['events']
            actions = []
            for e in events:
                payload = {'request_id': e['id'], 'source': 'litellm',
                           'external_customer_id': e['customer'], 'model': 'synthetic',
                           'deployment_id': 'bench', 'prompt_tokens': e['input'],
                           'completion_tokens': e['output'], 'latency_ms': 1,
                           'request_completed_at': stamp(e['window'])}
                if e['cached'] is not None:
                    payload['cached_tokens'] = e['cached']
                response = await client.post('/v1/integrations/usage', json=payload)
                if response.status_code == 200:
                    actions.append({'status': 200, 'created': response.json()['created']})
                else:
                    actions.append({'status': response.status_code, 'detail': response.json()['detail']})
            if kind == 'duplicate':
                assert actions[-1] == {'status': 200, 'created': False}
            if kind == 'conflict':
                assert actions[-1]['status'] == 409
            by_customer = {v: k for k, v in ids.items()}
            costs = {k: D(0) for k in ids}
            allocation_status = []
            unresolved = D(0)
            for w in data['windows']:
                if w['id'] == 4:
                    continue
                amount = '0' if kind == 'zero' and w['id'] == 0 else w['cost']
                win = await post('/v1/integrations/infrastructure-costs', {
                    'source': 'opencost', 'deployment_id': 'bench', 'model': 'synthetic',
                    'window_start': stamp(w['id']), 'window_end': stamp(w['id'] + 1),
                    'total_gpu_cost': amount, 'currency': 'USD'})
                alloc = await post(f"/v1/admin/cost-windows/{win['id']}/allocate", {
                    'method': 'WORKLOAD_WEIGHTED', 'calculation_version': 'v1'})
                allocation_status.append(alloc['status'])
                unresolved += D(alloc['unallocated_cost'])
                # Duplicate request IDs are rejected or deduplicated by the API, so use first copy.
                relevant = {e['id']: e for e in reversed(events) if e['window'] == w['id']}
                oracle_events = [{**e, 'customer': ids[e['customer']]} for e in relevant.values()]
                expected, _, _ = allocate(amount, oracle_events, 'weighted')
                actual = {a['customer_id']: D(a['allocated_cost']) for a in alloc['allocations']}
                assert actual == expected, (kind, w['id'], actual, expected)
                for customer, value in actual.items():
                    costs[by_customer[customer]] += value
            reconciliations = {}
            for name, cid in ids.items():
                rec = await post('/v1/admin/reconciliations', {'customer_id': cid,
                    'period_start': START, 'period_end': END})
                preview = await client.get(f"/v1/admin/stripe/reconciliations/{rec['id']}/preview")
                unique = {e['id']: e for e in reversed(events) if e['customer'] == name}
                known = all(e['cached'] is not None for e in unique.values())
                if known:
                    ref_revenue = sum((revenue(e, tuple(str(D(x) * (2 if kind == 'price_change'
                        and e['window'] >= 2 else 1)) for x in complete['rates'][name]))
                        for e in unique.values()), D(0))
                    assert D(rec['revenue']) == ref_revenue, (name, rec['revenue'], ref_revenue)
                assert D(rec['allocated_infra_cost']) == costs[name]
                assert D(rec['gross_profit']) == D(rec['revenue']) - costs[name]
                assert rec['snapshot']['usage_event_count'] == len(unique)
                if rec['status'] == 'complete' and D(rec['revenue']) > 0:
                    margin = (D(rec['gross_profit']) / D(rec['revenue']) * 100).quantize(
                        D('0.0001'), rounding=ROUND_HALF_UP)
                    assert D(rec['gross_margin_pct']) == margin
                reconciliations[name] = {'status': rec['status'], 'revenue': rec['revenue'],
                    'cost': rec['allocated_infra_cost'], 'profit': rec['gross_profit'],
                    'margin': rec['gross_margin_pct'], 'snapshot_usage_count': rec['snapshot']['usage_event_count'],
                    'snapshot_cached_telemetry_complete': rec['snapshot']['cached_telemetry_complete'],
                    'preview_http': preview.status_code,
                    'preview_detail': preview.json().get('detail') if preview.status_code != 200 else None}
            result = {'fault': kind, 'ingest_count': len(actions),
                      'duplicates': [a for a in actions if a['status'] != 200 or not a.get('created', True)],
                      'allocation_status': allocation_status, 'unresolved_observed': str(unresolved),
                      'reconciliations': reconciliations}
    await engine.dispose()
    return result


async def main():
    logging.getLogger('httpx').setLevel(logging.WARNING)
    kinds = ('complete', 'duplicate', 'conflict', 'random', 'customer', 'workload', 'delayed',
             'out_of_order', 'missing_window', 'unknown_cache', 'zero', 'price_change')
    results = [await scenario(kind) for kind in kinds]
    out = {'synthetic_only': True, 'dataset_sha256': fingerprint(generate()),
           'database': 'isolated in-memory SQLite', 'results': results}
    Path('benchmarks/nvbench/results/integration.json').write_text(
        json.dumps(out, indent=2, sort_keys=True) + '\n')
    print('replayed', len(results), 'scenarios')


if __name__ == '__main__':
    asyncio.run(main())
