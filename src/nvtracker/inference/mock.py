import time

from nvtracker.inference.base import InferenceError, InferenceRequest, InferenceResult

MOCK_MODELS = [
    "mock-llm-7b",
    "mock-llm-70b",
]


class MockInferenceProvider:
    """Deterministic mock inference provider for local development without a GPU."""

    async def list_models(self) -> list[str]:
        return list(MOCK_MODELS)

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        start = time.perf_counter()
        if request.model not in MOCK_MODELS:
            raise InferenceError(f"Model '{request.model}' is not available on mock provider")

        prompt_text = " ".join(m.content for m in request.messages)
        if "__fail__" in prompt_text:
            raise InferenceError("Simulated inference provider failure")

        input_tokens = max(1, len(prompt_text.split()) * 2)
        reply = f"[mock:{request.model}] Echo: {request.messages[-1].content[:120]}"
        output_tokens = max(1, len(reply.split()) * 2)
        if request.max_tokens is not None:
            output_tokens = min(output_tokens, request.max_tokens)

        duration_ms = max(1, int((time.perf_counter() - start) * 1000))
        return InferenceResult(
            model=request.model,
            content=reply,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_input_tokens=0,
            duration_ms=duration_ms,
        )
