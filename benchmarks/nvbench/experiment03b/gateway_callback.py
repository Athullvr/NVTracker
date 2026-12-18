"""Local-only LiteLLM success callback; no credential fields are persisted."""
import asyncio
import json
from pathlib import Path

from litellm.integrations.custom_logger import CustomLogger

PATH = Path('benchmarks/nvbench/experiment03b/results/gateway.jsonl')


def append_record(payload):
    with PATH.open('a') as stream:
        stream.write(json.dumps(payload, default=str) + '\n')


class Recorder(CustomLogger):
    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        response = response_obj.model_dump() if hasattr(response_obj, 'model_dump') else {}
        payload = {'response_id': response.get('id'), 'model': kwargs.get('model'),
                   'usage': response.get('usage'), 'start': str(start_time), 'end': str(end_time),
                   'user': kwargs.get('user'), 'status': 'success'}
        await asyncio.to_thread(append_record, payload)


recorder = Recorder()
