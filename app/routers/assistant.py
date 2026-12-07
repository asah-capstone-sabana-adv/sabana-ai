# app/routers/assistant.py
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.errors import AppError
from app.logger import logger
from app.request_context import request_id_var
from app.schemas.assistant import AskRequest, AskResponse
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
    response = await answer_question(body, token, request_id, deps)
    logger.info(
        f"assistant request_id={request_id} function={response.meta.function} status={response.status} "
        f"answered_by={response.meta.answered_by} ms={int((time.perf_counter() - started) * 1000)}"
    )
    return response
