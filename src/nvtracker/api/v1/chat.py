import time
import uuid

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.api.v1.models import get_inference_provider
from nvtracker.auth.dependencies import AuthContext, get_auth_context
from nvtracker.db.session import get_db
from nvtracker.inference.base import (
    ChatMessage,
    InferenceError,
    InferenceProvider,
    InferenceRequest,
)
from nvtracker.metering.service import record_usage_event

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["chat"])


class ChatMessageIn(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str
    messages: list[ChatMessageIn] = Field(min_length=1)
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


@router.post("/chat/completions")
async def create_chat_completion(
    payload: ChatCompletionRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
    provider: InferenceProvider = Depends(get_inference_provider),
    x_request_id: str | None = Header(default=None),
) -> dict[str, object]:
    request_id = x_request_id or f"req_{uuid.uuid4().hex}"
    inf_req = InferenceRequest(
        model=payload.model,
        messages=[ChatMessage(role=m.role, content=m.content) for m in payload.messages],
        max_tokens=payload.max_tokens,
        temperature=payload.temperature,
    )

    try:
        result = await provider.generate(inf_req)
    except InferenceError as exc:
        logger.warning(
            "inference_failed",
            request_id=request_id,
            customer_id=str(auth.customer.id),
            model=payload.model,
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    customer_id = auth.customer.id
    api_key_id = auth.api_key.id

    await record_usage_event(
        db,
        request_id=request_id,
        customer_id=customer_id,
        api_key_id=api_key_id,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cached_input_tokens=result.cached_input_tokens,
        cached_tokens_known=True,
        duration_ms=result.duration_ms,
        status="completed",
    )

    logger.info(
        "inference_completed",
        request_id=request_id,
        customer_id=str(customer_id),
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        duration_ms=result.duration_ms,
    )

    return {
        "id": request_id,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": result.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": result.content},
                "finish_reason": result.finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": result.input_tokens,
            "completion_tokens": result.output_tokens,
            "total_tokens": result.input_tokens + result.output_tokens,
            "prompt_tokens_details": {
                "cached_tokens": result.cached_input_tokens,
            },
        },
    }
