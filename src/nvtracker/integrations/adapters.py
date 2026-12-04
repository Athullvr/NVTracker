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
    """Fixture-based adapter for OpenCost allocation window payloads."""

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
