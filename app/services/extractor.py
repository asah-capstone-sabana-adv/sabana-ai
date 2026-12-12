"""
Perakit draf pesanan dari chat.

Parser aturan membaca nama pelanggan, tanggal ambil, dan baris barang; ranker mencocokkan tiap
nama barang ke katalog yang dikirim backend. Keputusan per barang memakai skor kandidat teratas:
- auto: item_id terisi, tidak perlu dicek kecuali jumlahnya kosong
- review: item_id null, flag LOW_CONFIDENCE, maksimal 3 kandidat untuk dipilih pegawai
- not_found: item_id null, flag ITEM_NOT_FOUND

Chat yang tidak berformat toko (tanpa baris Nama dan Tanggal) atau yang daftar barangnya kosong
dibaca LLM lewat gerbang bila gerbang diberikan (POST-09, `app/services/extract_llm.py`). Barang
dari LLM hanya berupa nama mentah dan jumlah, lalu dicocokkan ranker seperti barang dari parser.
Bila LLM dilewati atau keluarannya ditolak, draf memakai hasil parser apa adanya dengan warning
LLM_SKIPPED. Tanpa gerbang, hasilnya sama persis dengan sebelum POST-09.
"""

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from app.matching.ranker import Ranker
from app.schemas.assistant_internal import LlmGate
from app.schemas.extract import (
    CandidateItem,
    DraftOrderItem,
    DraftWarning,
    ExtractOrderRequest,
    ItemFlag,
    OrderDraft,
)
from app.services.extract_llm import (
    DEADLINE_S,
    extract_with_llm,
    sane_pickup,
    sane_return,
)
from app.services.rule_parser import ParsedItem, is_store_format, parse_order

WIB = timezone(timedelta(hours=7))  # Asia/Jakarta tidak memakai daylight saving
MAX_CANDIDATES = 3


def build_item(parsed: ParsedItem, ranker: Ranker, catalog: list[dict], name_of: dict[str, str]) -> DraftOrderItem:
    """Satu baris barang dari chat menjadi item draf."""
    ranked = ranker.rank(parsed.raw_name, catalog)
    top_id, top_score = ranked[0] if ranked else (None, 0.0)
    decision = ranker.decide(top_score)

    flags: list[ItemFlag] = []
    candidates: list[CandidateItem] = []
    item_id = None
    if decision == "auto":
        item_id = top_id
    elif decision == "review":
        flags.append(ItemFlag.LOW_CONFIDENCE)
        candidates = [
            CandidateItem(item_id=i, name=name_of[i], confidence=s) for i, s in ranked[:MAX_CANDIDATES]
        ]
    else:
        flags.append(ItemFlag.ITEM_NOT_FOUND)
    if parsed.quantity is None:
        flags.append(ItemFlag.QUANTITY_MISSING)

    return DraftOrderItem(
        raw_name=parsed.raw_name,
        item_id=item_id,
        matched_name=name_of[item_id] if item_id else None,
        attribute=parsed.attribute,
        quantity=parsed.quantity,
        confidence=top_score,
        needs_review=bool(flags),
        flags=flags,
        candidates=candidates,
    )


class Extraction(NamedTuple):
    draft: OrderDraft
    llm_model: str | None  # model yang membaca chat; None bila draf berasal dari parser


def _build_items(parsed: list[ParsedItem], ranker: Ranker, catalog: list[dict], name_of: dict[str, str]) -> list[DraftOrderItem]:
    return [build_item(p, ranker, catalog, name_of) for p in parsed]


def needs_llm(chat_text: str, parsed_items: list[ParsedItem]) -> bool:
    """Chat tidak berformat toko, atau parser tidak menemukan barang."""
    return not parsed_items or not is_store_format(chat_text)


async def extract_draft(body: ExtractOrderRequest, ranker: Ranker, gate: LlmGate | None = None) -> Extraction:
    """Draf pesanan lengkap dari satu request; `gate` None berarti LLM tidak dipakai."""
    started = time.monotonic()
    today = body.today or datetime.now(WIB).date()
    parsed = parse_order(body.chat_text, today=today)
    catalog = [item.model_dump() for item in body.catalog]
    name_of = {item["item_id"]: item["name"] for item in catalog}

    customer_name = parsed.customer_name
    customer_city = parsed.customer_city
    pickup_date = parsed.pickup_date
    pickup_past = pickup_date is not None and pickup_date < today
    return_date = None
    duration_days = None
    duration_unclear = False
    parsed_items = parsed.items
    llm_model = None
    llm_skipped = False

    if gate is not None and needs_llm(body.chat_text, parsed.items):
        result = await extract_with_llm(gate, body.chat_text, today, DEADLINE_S - (time.monotonic() - started))
        if result is None:
            llm_skipped = True
        else:
            llm = result.draft
            llm_model = result.model
            parsed_items = [ParsedItem(raw_name=i.raw_name, quantity=i.quantity, attribute=None) for i in llm.items]
            customer_name = customer_name or llm.customer_name
            customer_city = customer_city or llm.customer_city
            duration_days = llm.duration_days
            if pickup_date is None:
                pickup_date, pickup_past = sane_pickup(llm.pickup_date, today)
            return_date = sane_return(llm.return_date, pickup_date or llm.pickup_date, today)
            duration_unclear = llm.return_date is not None and return_date is None

    warnings: list[DraftWarning] = []
    if customer_name is None:
        warnings.append(DraftWarning.NAME_MISSING)
    if pickup_past:
        warnings.append(DraftWarning.PICKUP_DATE_PAST)
    if duration_unclear:
        warnings.append(DraftWarning.DURATION_UNCLEAR)
    if llm_skipped:
        warnings.append(DraftWarning.LLM_SKIPPED)
    if gate is not None and not parsed_items:
        warnings.append(DraftWarning.ITEMS_NOT_EXTRACTED)

    items = await asyncio.to_thread(_build_items, parsed_items, ranker, catalog, name_of)
    draft = OrderDraft(
        customer_name=customer_name,
        customer_phone=parsed.customer_phone,
        customer_city=customer_city,
        pickup_date=pickup_date,
        return_date=return_date,
        mentioned_duration_days=duration_days,
        warnings=warnings,
        items=items,
    )
    return Extraction(draft, llm_model)
