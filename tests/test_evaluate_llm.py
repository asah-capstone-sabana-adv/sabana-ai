"""
Skrip evaluasi P lawan P+L (research/extraction/evaluate_llm.py), tanpa LLM sungguhan.

Gerbang diganti tiruan dan ranker diganti skor tetap; yang diuji hanya penghitungan metrik,
pemilihan bagian data, dan penjaga bagian test.
"""

import argparse
import asyncio
import json

import pytest

from app.matching.ranker import Ranker
from app.schemas.assistant_internal import LlmReply
from research.extraction.evaluate_llm import evaluate, load_chats, main_async

CATALOG = [
    {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Alat Tidur"},
]
CHATS = [
    {
        "id": "c1", "today": "2026-12-09", "kind": "casual",
        "text": "mas sewa tenda dome 2 sama SB, besok ya atas nama Siti",
        "order": {
            "customer_name": "Siti", "pickup_date": "2026-12-10",
            "items": [{"nama": "Tenda Tendaki Borneo / Java 4", "jumlah": 2}, {"nama": "Sleeping Bag Polar Standar", "jumlah": None}],
        },
    },
    {
        "id": "c2", "today": "2026-12-09", "kind": "casual",
        "text": "min ada kompor lipat ga buat minggu depan",
        "order": {"items": [{"nama": "kompor lipat", "jumlah": None}]},
    },
]
SCORES = {"tenda dome": [("TND-04", 0.95)], "SB": [("TDR-01", 0.5), ("TND-04", 0.1)]}
ANSWERS = {
    "c1": {"customer_name": "Siti", "pickup_date": "2026-12-10", "return_date": None, "duration_days": None,
           "items": [{"raw_name": "tenda dome", "quantity": 2}, {"raw_name": "SB", "quantity": None}]},
    "c2": {"customer_name": None, "pickup_date": None, "return_date": None, "duration_days": None, "items": []},
}


class ScriptedGate:
    """Membalas per chat sesuai urutan panggilan."""

    def __init__(self):
        self.calls = 0

    async def generate(self, feature, system, user, max_tokens, timeout_s):
        answer = ANSWERS[CHATS[self.calls]["id"]]
        self.calls += 1
        return LlmReply(text=json.dumps(answer), model="m", tokens_in=1, tokens_out=1)


def ranker() -> Ranker:
    class FixedRanker(Ranker):
        def rank(self, raw_name, catalog):
            return SCORES.get(raw_name, [])

    return FixedRanker(model=None, t_auto=0.90, t_review=0.30, top_k=10, version="test")


def test_konfigurasi_p_tidak_membaca_chat_bebas():
    tally, rows = asyncio.run(evaluate(CHATS, ranker(), CATALOG, None))

    assert tally.chats == 2
    assert tally.items_hit == 0 and tally.gold_items == 2
    assert tally.llm_calls == 0
    assert tally.empty_drafts == 2
    assert tally.date_hit == 1 and tally.name_hit == 1  # c2 memang tanpa tanggal dan nama
    assert [r["llm_model"] for r in rows] == [None, None]


def test_konfigurasi_p_plus_l_menghitung_barang_jumlah_tanggal_dan_nama():
    gate = ScriptedGate()

    tally, rows = asyncio.run(evaluate(CHATS, ranker(), CATALOG, gate))

    assert gate.calls == 2
    assert tally.gold_items == 2
    assert tally.items_hit == 2  # tenda auto, SB lewat kandidat teratas
    assert tally.qty_hit == 2 and tally.qty_total == 2
    assert tally.date_hit == 2 and tally.name_hit == 2
    assert tally.llm_calls == 2 and tally.fallbacks == 0
    assert tally.empty_drafts == 1  # c2: LLM tidak menemukan barang
    assert rows[0]["llm_model"] == "m"


def test_chat_casual_latih_dan_val_berjumlah_212_tanpa_chat_uji():
    dev = load_chats(("train", "val"), None)
    test = load_chats(("test",), None)

    assert len(dev) == 212 and len(test) == 38
    assert {c["id"] for c in dev}.isdisjoint(c["id"] for c in test)
    assert all(c["kind"] == "casual" for c in dev + test)


def test_bagian_test_ditolak_tanpa_final_test():
    args = argparse.Namespace(parts=["test"], final_test=False, limit=None, llm=False, pause_s=0.0, out=None)

    with pytest.raises(SystemExit, match="final-test"):
        asyncio.run(main_async(args))
