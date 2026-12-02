"""
Perakit draf pesanan dari chat.

Parser aturan membaca nama pelanggan, tanggal ambil, dan baris barang; ranker mencocokkan tiap
nama barang ke katalog yang dikirim backend. Keputusan per barang memakai skor kandidat teratas:
- auto: item_id terisi, tidak perlu dicek kecuali jumlahnya kosong
- review: item_id null, flag LOW_CONFIDENCE, maksimal 3 kandidat untuk dipilih pegawai
- not_found: item_id null, flag ITEM_NOT_FOUND
"""

from datetime import datetime, timedelta, timezone

from app.matching.ranker import Ranker
from app.schemas.extract import (
    CandidateItem,
    DraftOrderItem,
    DraftWarning,
    ExtractOrderRequest,
    ItemFlag,
    OrderDraft,
)
from app.services.rule_parser import ParsedItem, parse_order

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


def extract_draft(body: ExtractOrderRequest, ranker: Ranker) -> OrderDraft:
    """Draf pesanan lengkap dari satu request."""
    today = body.today or datetime.now(WIB).date()
    parsed = parse_order(body.chat_text, today=today)
    catalog = [item.model_dump() for item in body.catalog]
    name_of = {item["item_id"]: item["name"] for item in catalog}

    warnings: list[DraftWarning] = []
    if parsed.customer_name is None:
        warnings.append(DraftWarning.NAME_MISSING)
    if parsed.pickup_date is not None and parsed.pickup_date < today:
        warnings.append(DraftWarning.PICKUP_DATE_PAST)

    return OrderDraft(
        customer_name=parsed.customer_name,
        pickup_date=parsed.pickup_date,
        warnings=warnings,
        items=[build_item(p, ranker, catalog, name_of) for p in parsed.items],
    )