# app/routers/extract.py
import time
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.errors import AppError
from app.matching.ranker import get_ranker, ranker_loaded
from app.observability import get_tracer, remember_names
from app.request_context import request_id_var
from app.schemas.assistant_internal import LlmGate
from app.schemas.errors import ErrorCode, ErrorResponse
from app.schemas.extract import (
    CandidateItem,
    DraftOrderItem,
    ExtractData,
    ExtractionMeta,
    ExtractOrderRequest,
    ExtractOrderResponse,
    ItemFlag,
    OrderDraft,
)
from app.security import require_api_key
from app.services.extractor import extract_draft

MODEL_VERSION = "extract-0.1"

router = APIRouter(
    prefix="/v1",
    tags=["Extraction"],
    dependencies=[Depends(require_api_key)],  # every route here needs X-API-Key
)


def get_extraction_gate(request: Request) -> LlmGate | None:
    """The LLM gate built in the application lifespan; None when EXTRACTION_LLM_ENABLED is off."""
    return getattr(request.app.state, "extraction_gate", None)


"""UNUSED: mock draft for testing, not used in production"""
def build_mock_draft(body: ExtractOrderRequest) -> OrderDraft:
    """
    Fixed draft that shows every item state to the backend team:
    matched (tenda), low confidence with a candidate (SB), and matched but
    quantity and attribute missing (sepatu).

    Replace this function with the real extraction pipeline later. The
    endpoint below does not need to change.
    """
    return OrderDraft(
        customer_name="Siti Rahma",
        customer_phone="089876543210",
        pickup_date=date(2026, 11, 29),
        mentioned_duration_days=3,
        notes="Pelanggan menyebutkan sewa sampai 1 Desember",
        items=[
            # matched, no review needed
            DraftOrderItem(
                raw_name="tenda kap 4",
                item_id="TND-04",
                matched_name="Tenda Tendaki Borneo / Java 4",
                attribute=None,
                quantity=1,
                confidence=0.95,
                needs_review=False,
            ),
            # not sure which item: item_id is null, one candidate offered
            DraftOrderItem(
                raw_name="SB",
                item_id=None,
                matched_name=None,
                attribute=None,
                quantity=2,
                confidence=0.62,
                needs_review=True,
                flags=[ItemFlag.LOW_CONFIDENCE],
                candidates=[
                    CandidateItem(
                        item_id="TDR-01",
                        name="Sleeping Bag Polar Standar",
                        confidence=0.62,
                    ),
                    CandidateItem(
                        item_id="TDR-02",
                        name="Sleeping Bag Polar Bulu Tebal",
                        confidence=0.58,
                    ),
                ],
            ),
            # matched, but the customer wrote no quantity or size
            DraftOrderItem(
                raw_name="sepatu",
                item_id="SPT-01",
                matched_name="Sepatu Hiking Gunung (Karrimor, Rei, Cotrek)",
                attribute=None,
                quantity=None,
                confidence=0.9,
                needs_review=True,
                flags=[ItemFlag.QUANTITY_MISSING, ItemFlag.ATTRIBUTE_MISSING],
            ),
        ],
    )


@router.post(
    "/extract-order",
    response_model=ExtractOrderResponse,
    summary="Ekstrak draf pesanan dari teks chat pelanggan",
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
async def extract_order(
    body: ExtractOrderRequest,
    gate: Annotated[LlmGate | None, Depends(get_extraction_gate)],
    x_request_id: Annotated[str | None, Header()] = None,
) -> ExtractOrderResponse:
    if not ranker_loaded():
        raise AppError(
            503,
            ErrorCode.AI_UNAVAILABLE,
            "Model pencocokan alat belum siap"
        )
    ranker = get_ranker()
    started = time.perf_counter()
    request_id = x_request_id or str(uuid.uuid4())

    request_id_var.set(request_id)

    tracer = get_tracer()
    with tracer.trace("extract.order", request_id=request_id, tags=("extract",)) as root:
        result = await extract_draft(body, ranker, gate)
        draft = result.draft
        remember_names(draft.customer_name)  # before any text reaches the tracer
        root.update(
            input=tracer.describe_text("chat_text", body.chat_text),
            output={
                "items": len(draft.items),
                "needs_review": sum(item.needs_review for item in draft.items),
                "warnings": draft.warnings,
                "llm_model": result.llm_model,
            },
        )
    model = f"llm-{result.llm_model}" if result.llm_model else "rule-parser"

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return ExtractOrderResponse(
        data=ExtractData(
            draft=result.draft,
            meta=ExtractionMeta(
                request_id=request_id,
                model=f"{model}+{ranker.version}",
                catalog_version=body.catalog_version,
                processing_time_ms=elapsed_ms,
            ),
        )
    )
