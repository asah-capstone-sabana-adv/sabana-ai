# app/routers/assistant.py
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.schemas.assistant import (
    AnsweredBy,
    AskMeta,
    AskRequest,
    AskResponse,
    AssistantStatus,
)
from app.schemas.errors import ErrorResponse
from app.security import require_api_key

router = APIRouter(
    prefix="/v1",
    tags=["Assistant"],
    dependencies=[Depends(require_api_key)],  # every route here needs X-API-Key
)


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
def ask(
    body: AskRequest,
    x_request_id: Annotated[str | None, Header()] = None,
) -> AskResponse:
    """Fixed template answer until the router, arguments, and FS client are wired in."""
    request_id = x_request_id or str(uuid.uuid4())
    return AskResponse(
        status=AssistantStatus.ANSWERED,
        answer="Asisten belum aktif.",
        data=None,
        options=[],
        meta=AskMeta(
            request_id=request_id,
            function=None,
            args={},
            answered_by=AnsweredBy.TEMPLATE,
            router_confidence=None,
        ),
    )
