from decimal import Decimal

import pytest

from nvtracker.integrations.adapters import OpenCostAdapter


def test_opencost_allocation_response_parser_fixture() -> None:
    """Fixture-based test for documented OpenCost /model/allocation response."""
    adapter = OpenCostAdapter()
    response = {
        "code": 200,
        "data": [
            {
                "vllm-prod-1": {
                    "start": "2026-12-04T00:00:00Z",
                    "end": "2026-12-04T01:00:00Z",
                    "gpuCost": 3.25,
                    "cpuCost": 0.40,
                    "ramCost": 0.25,
                    "totalCost": 3.90,
                    "gpuHours": 1.0,
                },
                "__idle__": {
                    "start": "2026-12-04T00:00:00Z",
                    "end": "2026-12-04T01:00:00Z",
                    "gpuCost": 0.75,
                    "totalCost": 0.75,
                },
            }
        ],
    }

    windows = adapter.parse_allocation_response(response)
    assert len(windows) == 2

    prod = next(w for w in windows if w.deployment_id == "vllm-prod-1")
    assert prod.total_gpu_cost == Decimal("3.25")
    assert prod.metadata["cost_basis"] == "gpu_only"
    assert prod.metadata["component_costs"]["totalCost"] == "3.9"
    assert prod.metadata["is_shared_or_idle"] is False

    idle = next(w for w in windows if w.deployment_id == "__idle__")
    assert idle.total_gpu_cost == Decimal("0.75")
    assert idle.metadata["is_shared_or_idle"] is True


def test_opencost_parser_rejects_missing_gpu_cost_and_bad_timestamps() -> None:
    adapter = OpenCostAdapter()

    with pytest.raises(ValueError, match="missing 'gpuCost'"):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [
                    {
                        "vllm-prod-1": {
                            "start": "2026-12-04T00:00:00Z",
                            "end": "2026-12-04T01:00:00Z",
                            "totalCost": 1.0,
                        }
                    }
                ],
            }
        )

    with pytest.raises(ValueError, match="missing start/end"):
        adapter.parse_allocation_response(
            {
                "code": 200,
                "data": [{"vllm-prod-1": {"gpuCost": 1.0}}],
            }
        )
