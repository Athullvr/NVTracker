"""Exercise RC1's actual event weight calculation, not an independent copy."""
from types import SimpleNamespace

from nvtracker.allocation.service import AllocationMethod, WorkloadWeights, _compute_event_weight


def production_weight(event, method):
    if method == 'weighted' and event['cached'] is None:
        return None
    e = SimpleNamespace(input_tokens=event['input'], output_tokens=event['output'],
                        cached_input_tokens=event['cached'] or 0)
    kind = (AllocationMethod.WORKLOAD_WEIGHTED if method == 'weighted'
            else AllocationMethod.TOKEN_PROPORTIONAL)
    return _compute_event_weight(e, kind, WorkloadWeights())
