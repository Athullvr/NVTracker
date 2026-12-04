import uuid
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class CanonicalUsageEvent(BaseModel):
    event_id: uuid.UUID | None = None
    request_id: str = Field(min_length=1, max_length=128)
    customer_id: uuid.UUID | None = None
    source: str = Field(min_length=1, max_length=64)
    external_customer_id: str = Field(min_length=1, max_length=255)
    external_identity_type: str = Field(default="team_id", min_length=1, max_length=64)
    external_api_key_id: str | None = Field(default=None, max_length=255)
    model: str = Field(min_length=1, max_length=128)
    deployment_id: str | None = Field(default=None, max_length=255)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cached_tokens_known: bool = False
    request_started_at: datetime | None = None
    request_completed_at: datetime | None = None
    latency_ms: int = Field(ge=0)
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("request_started_at", "request_completed_at")
    @classmethod
    def normalize_utc(cls, v: datetime | None) -> datetime | None:
        return _ensure_utc(v) if v is not None else None

    @model_validator(mode="before")
    @classmethod
    def infer_cached_tokens_known(cls, data: object) -> object:
        if isinstance(data, dict) and "cached_tokens_known" not in data:
            data = dict(data)
            data["cached_tokens_known"] = "cached_tokens" in data and data["cached_tokens"] is not None
        return data

    @model_validator(mode="after")
    def check_cached_tokens_bounds(self) -> "CanonicalUsageEvent":
        if self.cached_tokens > self.prompt_tokens:
            raise ValueError("cached_tokens cannot exceed prompt_tokens")
        return self


class CanonicalInfrastructureCostWindow(BaseModel):
    id: uuid.UUID | None = None
    source: str = Field(min_length=1, max_length=64)
    deployment_id: str = Field(min_length=1, max_length=255)
    model: str | None = Field(default=None, max_length=128)
    window_start: datetime
    window_end: datetime
    total_gpu_cost: Decimal = Field(ge=Decimal(0))
    currency: str = Field(default="USD", min_length=3, max_length=8)
    gpu_hours: Decimal | None = Field(default=None, ge=Decimal(0))
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("window_start", "window_end")
    @classmethod
    def normalize_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)

    @model_validator(mode="after")
    def check_window_order(self) -> "CanonicalInfrastructureCostWindow":
        if self.window_end <= self.window_start:
            raise ValueError("window_end must be strictly after window_start")
        return self


class CanonicalIdentityMapping(BaseModel):
    id: uuid.UUID | None = None
    customer_id: uuid.UUID
    source: str = Field(min_length=1, max_length=64)
    external_identity_type: str = Field(min_length=1, max_length=64)
    external_identity_value: str = Field(min_length=1, max_length=255)
    active: bool = True
    metadata: dict[str, object] = Field(default_factory=dict)


class CanonicalCostAllocation(BaseModel):
    id: uuid.UUID | None = None
    customer_id: uuid.UUID
    infrastructure_cost_window_id: uuid.UUID
    allocation_method: str = Field(min_length=1, max_length=64)
    workload_weight: Decimal = Field(ge=Decimal(0))
    allocated_cost: Decimal = Field(ge=Decimal(0))
    currency: str = Field(default="USD", min_length=3, max_length=8)
    calculation_version: str = Field(min_length=1, max_length=32)
    created_at: datetime | None = None
