from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class InferenceRequest:
    model: str
    messages: list[ChatMessage]
    max_tokens: int | None = None
    temperature: float = 0.7


@dataclass(frozen=True)
class InferenceResult:
    model: str
    content: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    duration_ms: int
    finish_reason: str = "stop"


class InferenceError(Exception):
    """Raised when an inference provider fails to complete a request."""


class InferenceProvider(Protocol):
    async def list_models(self) -> list[str]:
        ...

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        ...
