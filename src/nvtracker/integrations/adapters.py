from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from nvtracker.integrations.schemas import (
    CanonicalInfrastructureCostWindow,
    CanonicalUsageEvent,
)


class UsageSourceAdapter(Protocol):
    source_name: str

    def parse_event(self, raw_payload: dict[str, object]) -> CanonicalUsageEvent:
        ...


class InfrastructureCostSourceAdapter(Protocol):
    source_name: str

    def parse_cost_window(
        self, raw_payload: dict[str, object]
    ) -> CanonicalInfrastructureCostWindow:
        ...


@dataclass(frozen=True)
class VLLMMetricSnapshot:
    deployment_id: str
    model: str
    timestamp: datetime
    requests_running: int
    requests_waiting: int
    gpu_cache_usage_perc: float


class MetricsSourceAdapter(Protocol):
    source_name: str

    def parse_metrics(self, raw_payload: dict[str, object]) -> VLLMMetricSnapshot:
        ...


class LiteLLMUsageAdapter:
    """Fixture-based adapter for LiteLLM spend/usage log payloads.

    Directly available in standard LiteLLM logs: request_id/call_id, model,
    prompt_tokens, completion_tokens, startTime/endTime.
    Requires deployment configuration: external_identity_type (team_id, user_id,
    or api_key) and optional deployment_id tag.
    """

    source_name = "litellm"

    def parse_event(self, raw_payload: dict[str, object]) -> CanonicalUsageEvent:
        request_id = str(raw_payload.get("request_id") or raw_payload.get("call_id") or "")
        if not request_id:
            raise ValueError("LiteLLM payload missing request_id or call_id")

        identity_type = str(raw_payload.get("identity_type") or "team_id")
        if identity_type == "end_user":
            raise ValueError("Untrusted 'end_user' field cannot be used as customer identity")
        ext_customer = raw_payload.get(identity_type) or raw_payload.get("external_customer_id")
        if not ext_customer:
            raise ValueError(f"LiteLLM payload missing external identity '{identity_type}'")

        started = raw_payload.get("startTime")
        completed = raw_payload.get("endTime")
        started_dt = datetime.fromisoformat(str(started)) if started else None
        completed_dt = datetime.fromisoformat(str(completed)) if completed else None

        latency_ms = raw_payload.get("latency_ms")
        if latency_ms is None and started_dt and completed_dt:
            latency_ms = max(0, int((completed_dt - started_dt).total_seconds() * 1000))

        raw_cached = raw_payload.get("cached_tokens")
        if raw_cached is None and isinstance(raw_payload.get("metadata"), dict):
            details = raw_payload["metadata"].get("prompt_tokens_details")
            if isinstance(details, dict):
                raw_cached = details.get("cached_tokens")

        if raw_cached is not None:
            if isinstance(raw_cached, bool) or not isinstance(raw_cached, int):
                raise ValueError("Malformed cached_tokens value; expected non-negative integer")
            if raw_cached < 0:
                raise ValueError("cached_tokens cannot be negative")
            cached_tokens = raw_cached
            cached_tokens_known = True
        else:
            cached_tokens = 0
            cached_tokens_known = False

        return CanonicalUsageEvent(
            request_id=request_id,
            source=self.source_name,
            external_customer_id=str(ext_customer),
            external_identity_type=identity_type,
            external_api_key_id=(
                str(raw_payload["api_key"]) if raw_payload.get("api_key") else None
            ),
            model=str(raw_payload["model"]),
            deployment_id=(
                str(raw_payload["deployment_id"]) if raw_payload.get("deployment_id") else None
            ),
            prompt_tokens=int(raw_payload.get("prompt_tokens", 0)),
            completion_tokens=int(raw_payload.get("completion_tokens", 0)),
            cached_tokens=cached_tokens,
            cached_tokens_known=cached_tokens_known,
            request_started_at=started_dt,
            request_completed_at=completed_dt,
            latency_ms=int(latency_ms or 0),
            metadata={"raw_source": self.source_name},
        )


class OpenCostAdapter:
    """Adapter for OpenCost allocation payloads and /model/allocation API responses."""

    source_name = "opencost"

    def parse_cost_window(
        self, raw_payload: dict[str, object]
    ) -> CanonicalInfrastructureCostWindow:
        window = raw_payload.get("window")
        if not isinstance(window, dict):
            raise TypeError("OpenCost payload missing 'window' object")

        return CanonicalInfrastructureCostWindow(
            source=self.source_name,
            deployment_id=str(raw_payload["deployment_id"]),
            model=str(raw_payload["model"]) if raw_payload.get("model") else None,
            window_start=datetime.fromisoformat(str(window["start"])),
            window_end=datetime.fromisoformat(str(window["end"])),
            total_gpu_cost=Decimal(str(raw_payload["gpuCost"])),
            currency=str(raw_payload.get("currency", "USD")),
            gpu_hours=(
                Decimal(str(raw_payload["gpuHours"])) if raw_payload.get("gpuHours") else None
            ),
            metadata={"raw_source": self.source_name},
        )

    def parse_allocation_response(
        self, raw_response: dict[str, object], *, currency: str = "USD"
    ) -> list[CanonicalInfrastructureCostWindow]:
        """Parse a documented OpenCost /model/allocation response into canonical windows.

        Uses `gpuCost` as the GPU-only cost basis (`total_gpu_cost`) and preserves
        `totalCost`, `cpuCost`, `ramCost`, `pvCost`, `networkCost`, `loadBalancerCost`,
        and `sharedCost` in `metadata` without conflating them with `gpuCost`.
        """
        if raw_response.get("code") != 200 or not isinstance(raw_response.get("data"), list):
            raise ValueError("Invalid OpenCost /model/allocation response")

        windows: list[CanonicalInfrastructureCostWindow] = []
        for bucket in raw_response["data"]:
            if not isinstance(bucket, dict):
                raise TypeError("OpenCost allocation bucket must be a dict")
            for workload_name, entry in bucket.items():
                if not isinstance(entry, dict):
                    raise TypeError(f"OpenCost entry for '{workload_name}' must be a dict")
                if not workload_name:
                    raise ValueError("OpenCost entry missing workload identity")
                if "gpuCost" not in entry or entry["gpuCost"] is None:
                    raise ValueError(f"OpenCost entry '{workload_name}' missing 'gpuCost'")

                win_obj = entry.get("window") if isinstance(entry.get("window"), dict) else entry
                start_raw = win_obj.get("start")
                end_raw = win_obj.get("end")
                if not start_raw or not end_raw:
                    raise ValueError(f"OpenCost entry '{workload_name}' missing start/end")

                props = entry.get("properties") if isinstance(entry.get("properties"), dict) else {}
                optional_costs = {
                    k: str(entry[k])
                    for k in (
                        "totalCost",
                        "cpuCost",
                        "ramCost",
                        "pvCost",
                        "networkCost",
                        "loadBalancerCost",
                        "sharedCost",
                    )
                    if entry.get(k) is not None
                }
                windows.append(
                    CanonicalInfrastructureCostWindow(
                        source=self.source_name,
                        deployment_id=str(workload_name),
                        model=str(props["model"]) if props.get("model") else None,
                        window_start=datetime.fromisoformat(str(start_raw)),
                        window_end=datetime.fromisoformat(str(end_raw)),
                        total_gpu_cost=Decimal(str(entry["gpuCost"])),
                        currency=currency,
                        gpu_hours=(
                            Decimal(str(entry["gpuHours"]))
                            if entry.get("gpuHours") is not None
                            else None
                        ),
                        metadata={
                            "raw_source": self.source_name,
                            "cost_basis": "gpu_only",
                            "is_shared_or_idle": workload_name in ("__idle__", "__unallocated__"),
                            "component_costs": optional_costs,
                        },
                    )
                )
        return windows


class VLLMMetricsAdapter:
    """Fixture-based adapter for vLLM workload metrics snapshots."""

    source_name = "vllm"

    def parse_metrics(self, raw_payload: dict[str, object]) -> VLLMMetricSnapshot:
        return VLLMMetricSnapshot(
            deployment_id=str(raw_payload["deployment_id"]),
            model=str(raw_payload["model"]),
            timestamp=datetime.fromisoformat(str(raw_payload["timestamp"])),
            requests_running=int(raw_payload.get("num_requests_running", 0)),
            requests_waiting=int(raw_payload.get("num_requests_waiting", 0)),
            gpu_cache_usage_perc=float(raw_payload.get("gpu_cache_usage_perc", 0.0)),
        )
