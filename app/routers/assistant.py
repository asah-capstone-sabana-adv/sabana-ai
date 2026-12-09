# app/routers/assistant.py
import time
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.errors import AppError
from app.logger import logger
from app.observability import get_tracer
from app.request_context import request_id_var
from app.schemas.assistant import AskRequest, AskResponse, AssistantStatus
from app.schemas.errors import ErrorCode, ErrorResponse
from app.security import require_api_key
from app.services.assistant import AssistantDeps, answer_question

router = APIRouter(
    prefix="/v1",
    tags=["Assistant"],
    dependencies=[Depends(require_api_key)],  # every route here needs X-API-Key
)


def get_assistant_deps(request: Request) -> AssistantDeps | None:
    """The objects built in the application lifespan; None when they could not be built."""
    return getattr(request.app.state, "assistant", None)


def trace_output(response: AskResponse) -> dict[str, Any]:
    """The outcome of an answer as recorded on its trace; the answer text and card rows are left out."""
    return {
        "status": response.status,
        "function": response.meta.function,
        "answered_by": response.meta.answered_by,
        "router_confidence": response.meta.router_confidence,
        "options": len(response.options),
        "card_rows": response.data.total_rows if response.data else None,
    }


def bearer_token(authorization: str | None) -> str:
    """The token of `Authorization: Bearer <token>`; 401 when missing or malformed."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401)
    return token.strip()


@router.post(
    "/assistant/ask",
    response_model=AskResponse,
    summary="Jawab pertanyaan pegawai tentang data operasional toko",
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
async def ask(
    body: AskRequest,
    deps: Annotated[AssistantDeps | None, Depends(get_assistant_deps)],
    authorization: Annotated[str | None, Header()] = None,
    x_request_id: Annotated[str | None, Header()] = None,
) -> AskResponse:
    """Answers one staff question from live shop data, using the assistant token that FS forwards."""
    token = bearer_token(authorization)
    request_id = x_request_id or str(uuid.uuid4())
    request_id_var.set(request_id)
    if deps is None:
        raise AppError(503, ErrorCode.AI_UNAVAILABLE, "Asisten belum siap")
    started = time.perf_counter()
    tracer = get_tracer()
    with tracer.trace("assistant.ask", request_id=request_id, tags=("assistant",)) as root:
        response = await answer_question(body, token, request_id, deps)
        root.update(
            input=tracer.describe_text("question", body.question),
            output=trace_output(response),
            level="ERROR" if response.status == AssistantStatus.ERROR else None,
            status_message="answered with status error" if response.status == AssistantStatus.ERROR else None,
        )
    logger.info(
        f"assistant request_id={request_id} function={response.meta.function} status={response.status} "
        f"answered_by={response.meta.answered_by} ms={int((time.perf_counter() - started) * 1000)}"
    )
    return response
