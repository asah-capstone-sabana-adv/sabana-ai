"""
Aturan perakit draf (app/services/extractor.py) tanpa model sungguhan.

Ranker diganti `FixedRanker` yang mengembalikan skor tetap per nama barang, jadi yang diuji
hanya pemetaan skor ke item draf: auto, review, not_found, jumlah kosong, dan warning draf.
Ambang 0,90 dan 0,30 ditulis langsung di sini supaya tes tidak bergantung pada config model.
"""

import asyncio
from datetime import date

import pytest

from app.matching.ranker import Ranker
from app.schemas.extract import DraftWarning, ExtractOrderRequest, ItemFlag
from app.services.extractor import build_item, extract_draft
from app.services.rule_parser import ParsedItem

CATALOG = [
    {"item_id": "LMP-02", "name": "Senter Kepala Headlamp (Exclude Baterai)", "category": "Penerangan"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Alat Tidur"},
    {"item_id": "TDR-02", "name": "Sleeping Bag Polar Bulu Tebal", "category": "Alat Tidur"},
    {"item_id": "MSK-11", "name": "Gas Kaleng Baru (Isi Penuh)", "category": "Masak & Makan"},
]
NAME_OF = {item["item_id"]: item["name"] for item in CATALOG}


def fixed_ranker(scores: dict[str, list[tuple[str, float]]]) -> Ranker:
    """Ranker dengan ambang sungguhan tetapi skor kandidat ditentukan tes."""

    class FixedRanker(Ranker):
        def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
            return scores.get(raw_name, [])

    return FixedRanker(model=None, t_auto=0.90, t_review=0.30, top_k=10, version="test")


def item(raw_name: str, quantity: int | None = 1, attribute: str | None = None) -> ParsedItem:
    return ParsedItem(raw_name=raw_name, quantity=quantity, attribute=attribute)


# ---------- keputusan per barang ----------
def test_skor_tinggi_dicocokkan_otomatis():
    ranker = fixed_ranker({"senter kepala": [("LMP-02", 0.98), ("TDR-01", 0.01)]})

    result = build_item(item("senter kepala"), ranker, CATALOG, NAME_OF)

    assert result.item_id == "LMP-02"
    assert result.matched_name == "Senter Kepala Headlamp (Exclude Baterai)"
    assert result.confidence == 0.98
    assert result.needs_review is False
    assert result.flags == []
    assert result.candidates == []


@pytest.mark.parametrize(
    ("score", "decision"),
    [(0.90, "auto"), (0.8999, "review"), (0.30, "review"), (0.2999, "not_found")],
)
def test_batas_ambang_inklusif(score, decision):
    ranker = fixed_ranker({"x": [("TDR-01", score)]})

    result = build_item(item("x"), ranker, CATALOG, NAME_OF)

    if decision == "auto":
        assert result.item_id == "TDR-01" and result.flags == []
    elif decision == "review":
        assert result.item_id is None and result.flags == [ItemFlag.LOW_CONFIDENCE]
    else:
        assert result.item_id is None and result.flags == [ItemFlag.ITEM_NOT_FOUND]


def test_review_memberi_maksimal_tiga_kandidat_urut_skor():
    ranked = [("TDR-02", 0.65), ("TDR-01", 0.53), ("MSK-11", 0.02), ("LMP-02", 0.01)]
    ranker = fixed_ranker({"sleeping bag": ranked})

    result = build_item(item("sleeping bag"), ranker, CATALOG, NAME_OF)

    assert result.item_id is None
    assert result.matched_name is None
    assert result.needs_review is True
    assert result.confidence == 0.65
    assert [c.item_id for c in result.candidates] == ["TDR-02", "TDR-01", "MSK-11"]
    assert result.candidates[0].name == "Sleeping Bag Polar Bulu Tebal"
    assert [c.confidence for c in result.candidates] == [0.65, 0.53, 0.02]


def test_skor_rendah_ditandai_tidak_ditemukan_tanpa_kandidat():
    ranker = fixed_ranker({"drone": [("MSK-11", 0.05)]})

    result = build_item(item("drone"), ranker, CATALOG, NAME_OF)

    assert result.item_id is None
    assert result.flags == [ItemFlag.ITEM_NOT_FOUND]
    assert result.candidates == []
    assert result.needs_review is True


def test_tanpa_kandidat_sama_sekali_dianggap_tidak_ditemukan():
    result = build_item(item("apa saja"), fixed_ranker({}), CATALOG, NAME_OF)

    assert result.item_id is None
    assert result.confidence == 0.0
    assert result.flags == [ItemFlag.ITEM_NOT_FOUND]


def test_jumlah_kosong_tetap_perlu_dicek_walau_cocok_otomatis():
    ranker = fixed_ranker({"kaleng gas baru": [("MSK-11", 0.99)]})

    result = build_item(item("kaleng gas baru", quantity=None), ranker, CATALOG, NAME_OF)

    assert result.item_id == "MSK-11"
    assert result.quantity is None
    assert result.flags == [ItemFlag.QUANTITY_MISSING]
    assert result.needs_review is True


def test_atribut_dari_parser_diteruskan():
    ranker = fixed_ranker({"flysheet": [("TDR-01", 0.95)]})

    result = build_item(item("flysheet", attribute="3x3"), ranker, CATALOG, NAME_OF)

    assert result.attribute == "3x3"


# ---------- draf utuh ----------
STORE_CHAT = (
    "CONTOH format boking lewat whatsapp\n"
    "Nama (nama sesuai nomor yg wa): Rani\n"
    "tanggal ambil dan kisaran jam ambil barang: {tanggal}\n"
    "kirim list barang yang mau disewa:\n\n"
    "1 senter kepala 1x\n"
    "2 kaleng gas baru"
)
SCORES = {"senter kepala": [("LMP-02", 0.98)], "kaleng gas baru": [("MSK-11", 0.99)]}


def request(chat_text: str, today: str | None = "2026-11-27") -> ExtractOrderRequest:
    return ExtractOrderRequest.model_validate(
        {
            "chat_text": chat_text,
            "today": today,
            "catalog_version": "2026-11-27T00:00:00Z",
            "catalog": CATALOG,
        }
    )


def rule_draft(body: ExtractOrderRequest, ranker: Ranker):
    """Draf dari jalur parser (tanpa gerbang LLM)."""
    return asyncio.run(extract_draft(body, ranker)).draft


def test_draf_mengambil_nama_tanggal_dan_barang_dari_parser():
    draft = rule_draft(request(STORE_CHAT.format(tanggal="03-12-2026")), fixed_ranker(SCORES))

    assert draft.customer_name == "Rani"
    assert draft.pickup_date == date(2026, 12, 3)
    assert draft.warnings == []
    assert [i.raw_name for i in draft.items] == ["senter kepala", "kaleng gas baru"]
    assert [i.item_id for i in draft.items] == ["LMP-02", "MSK-11"]
    assert draft.customer_phone is None  # parser belum membaca nomor telepon
    assert draft.return_date is None


def test_tanggal_ambil_lampau_diberi_warning():
    draft = rule_draft(request(STORE_CHAT.format(tanggal="03-11-2026")), fixed_ranker(SCORES))

    assert draft.pickup_date == date(2026, 11, 3)
    assert DraftWarning.PICKUP_DATE_PAST in draft.warnings


def test_tanggal_ambil_hari_ini_bukan_lampau():
    draft = rule_draft(request(STORE_CHAT.format(tanggal="27-11-2026")), fixed_ranker(SCORES))

    assert DraftWarning.PICKUP_DATE_PAST not in draft.warnings


def test_tanpa_today_memakai_tanggal_wib():
    # tanpa `today` di request, pembanding memakai tanggal WIB saat ini; 2020 pasti lampau
    draft = rule_draft(request(STORE_CHAT.format(tanggal="03-11-2020"), today=None), fixed_ranker(SCORES))

    assert DraftWarning.PICKUP_DATE_PAST in draft.warnings


def test_nama_kosong_diberi_warning():
    chat = "kirim list barang yang mau disewa:\n\n1 senter kepala 1x"

    draft = rule_draft(request(chat), fixed_ranker(SCORES))

    assert draft.customer_name is None
    assert DraftWarning.NAME_MISSING in draft.warnings
    assert [i.item_id for i in draft.items] == ["LMP-02"]
