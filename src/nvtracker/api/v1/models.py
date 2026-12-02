from fastapi import APIRouter, Depends

from nvtracker.auth.dependencies import AuthContext, get_auth_context
from nvtracker.inference.base import InferenceProvider
from nvtracker.inference.mock import MockInferenceProvider

router = APIRouter(prefix="/v1", tags=["models"])


def get_inference_provider() -> InferenceProvider:
    return MockInferenceProvider()


@router.get("/models")
async def list_models(
    _auth: AuthContext = Depends(get_auth_context),
    provider: InferenceProvider = Depends(get_inference_provider),
) -> dict[str, object]:
    models = await provider.list_models()
    return {
        "object": "list",
        "data": [{"id": m, "object": "model", "owned_by": "nvtracker"} for m in models],
    }
