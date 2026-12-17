"""Tests for the pure helpers of the assistant orchestrator (`app/services/assistant.py`, ASST-12)."""

from datetime import date

import pytest

from app.intent.router import RouteResult
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    AssistantArgs,
    ItemKind,
    ItemMatch,
    OrderStatus,
    RecapFocus,
    StockCondition,
)
from app.services.assistant import (
    MAX_QUERY_CHARS,
    clarify_text,
    router_options,
    summarize_args,
    with_not_found,
    with_unchecked,
)
from app.services.policy import PolicyOutcome, PolicyReason, PolicyResult


def route(*top: tuple[str, float]) -> RouteResult:
    return RouteResult(decision="clarify", intent=None, confidence=top[0][1], top_intents=list(top))


class TestSummarizeArgs:
    def test_alat_tidak_ditemukan_tanpa_kunci(self):
        assert summarize_args(AssistantArgs(items=[ItemMatch(raw_name="golok", jenis=ItemKind.TIDAK_DIKENAL)])) == {}
        
    def test_kosong_tanpa_kunci(self):
        assert summarize_args(AssistantArgs()) == {}

    def test_alat_diratakan(self):
        args = AssistantArgs(items=[
            ItemMatch(raw_name="tenda", jenis=ItemKind.KATALOG, item_ids=["TND-01", "TND-03"]),
            ItemMatch(raw_name="sb", jenis=ItemKind.KATALOG, item_ids=["TDR-01"]),
            ItemMatch(raw_name="golok", jenis=ItemKind.TIDAK_DIKENAL),
        ])

        assert summarize_args(args) == {"item_ids": ["TND-01", "TND-03", "TDR-01"]}

    def test_tanggal_status_kode_dan_nama(self):
        args = AssistantArgs(
            date_from=date(2026, 12, 2), date_to=date(2026, 12, 3), order_code="ORD-202612-0007",
            order_status=OrderStatus.DIAMBIL, customer_name="Rani",
        )

        assert summarize_args(args) == {
            "date_from": "2026-12-02", "date_to": "2026-12-03", "order_code": "ORD-202612-0007",
            "order_status": "DIAMBIL", "customer_name": "Rani",
        }

    def test_fokus_rekap(self):
        args = AssistantArgs(date_from=date(2026, 12, 3), date_to=date(2026, 12, 3), recap_focuses=[RecapFocus.TERLAMBAT])

        assert summarize_args(args) == {"date_from": "2026-12-03", "date_to": "2026-12-03", "recap_focuses": ["terlambat"]}

    def test_kondisi(self):
        args = AssistantArgs(conditions=[StockCondition.KOTOR, StockCondition.RUSAK])

        assert summarize_args(args) == {"conditions": ["kotor", "rusak"]}

    def test_hasil_aman_untuk_json(self):
        import json

        args = AssistantArgs(date_from=date(2026, 12, 2), order_status=OrderStatus.BATAL)

        assert json.loads(json.dumps(summarize_args(args)))["order_status"] == "BATAL"


class TestRouterOptions:
    def test_dua_tombol_dari_dua_kelas_teratas(self):
        options = router_options(route(("cari_stok", 0.5), ("info_alat", 0.4), ("rekap_harian", 0.1)), "tenda dome")

        assert [(o.label, o.query) for o in options] == [
            ("Stok alat", "stok tenda dome ada berapa"),
            ("Harga sewa", "harga sewa tenda dome berapa"),
        ]

    def test_rekap_tanpa_pertanyaan_asli(self):
        options = router_options(route(("rekap_harian", 0.5), ("cari_pesanan", 0.4)), "yg telat")

        assert [(o.label, o.query) for o in options] == [
            ("Rekap hari ini", "rekap hari ini"),
            ("Cari pesanan", "cek pesanan yg telat"),
        ]

    @pytest.mark.parametrize("question", ["stok golok", "Cek harga golok", "golok"])
    def test_kata_pembuka_tidak_dobel(self, question):
        options = router_options(route(("cari_stok", 0.5), ("info_alat", 0.4)), question)

        assert [o.query for o in options] == ["stok golok ada berapa", "harga sewa golok berapa"]

    def test_pesanan_tanpa_dobel(self):
        options = router_options(route(("cari_pesanan", 0.5)), "pesanan Budi")

        assert options[0].query == "cek pesanan Budi"

    def test_query_dipotong_sampai_batas(self):
        options = router_options(route(("cari_stok", 0.5), ("info_alat", 0.4)), "a" * 500)

        assert all(len(o.query) <= MAX_QUERY_CHARS for o in options)

    def test_satu_kelas_satu_tombol(self):
        assert len(router_options(route(("cari_stok", 0.5)), "tenda")) == 1


class TestKalimat:
    def test_tanpa_alat_yang_dilewati_teks_tetap(self):
        assert with_unchecked("Stok ada.", []) == "Stok ada."

    def test_menyebut_alat_yang_belum_dicek(self):
        assert with_unchecked("Stok ada.", ["kompor", "matras"]) == (
            "Stok ada. Kompor, matras belum dicek, tanyakan terpisah."
        )

    @pytest.mark.parametrize(("reason", "expected"), [
        (PolicyReason.NO_ITEMS, "Alat apa yang ingin dicek?"),
        (PolicyReason.NO_ORDER_KEY, "Sebutkan kode pesanan"),
        (PolicyReason.BAD_ORDER_CODE, "Format kode pesanan belum sesuai"),
        (PolicyReason.ITEM_UNCLEAR, "Nama alatnya belum jelas"),
        (PolicyReason.DATE_RANGE_TOO_WIDE, "Periodenya belum jelas"),
        (PolicyReason.DATE_RANGE_MULTI_DAY, "hari ini atau besok"),
        (PolicyReason.STOCK_DATE_UNAVAILABLE, "hari ini sampai 60 hari ke depan"),
    ])
    def test_clarify_menurut_alasan(self, reason, expected):
        checked = PolicyResult(PolicyOutcome.CLARIFY, reason, AssistantArgs())

        assert expected in clarify_text(checked)

    def test_alat_tidak_ada_disebut_apa_adanya(self):
        args = AssistantArgs(items=[ItemMatch(raw_name="golok", jenis=ItemKind.TIDAK_DIKENAL)])
        checked = PolicyResult(PolicyOutcome.CLARIFY, PolicyReason.ITEM_NOT_FOUND, args)

        assert clarify_text(checked) == "Golok tidak ada di katalog."
        assert AssistantFunction.CARI_STOK


class TestTidakKetemu:
    """S40a: missing mentions next to found ones are named after the answer."""

    CATALOG = (
        {"item_id": "CR-1", "name": "Carrier 60L", "category": "Carrier"},
        {"item_id": "CR-2", "name": "Carrier Rei 70L - 85L", "category": "Carrier"},
    )

    def body(self):
        from app.schemas.assistant import AskRequest

        return AskRequest(question="x", catalog_version="2026-12-02T00:00:00Z", catalog=list(self.CATALOG))

    def checked(self, *missing: ItemMatch) -> PolicyResult:
        return PolicyResult(PolicyOutcome.PROCEED, PolicyReason.OK, AssistantArgs(), not_found=list(missing))

    def test_tanpa_yang_hilang_teks_tetap(self):
        assert with_not_found("Stok ada.", self.checked(), self.body()) == "Stok ada."

    def test_tanpa_kandidat(self):
        text = with_not_found("Stok ada.", self.checked(ItemMatch(raw_name="golok", jenis=ItemKind.TIDAK_DIKENAL)), self.body())
        assert text == "Stok ada. Golok tidak ada di katalog."

    def test_dengan_kandidat_lemah(self):
        missing = ItemMatch(raw_name="carrier 45l", jenis=ItemKind.TIDAK_DIKENAL, weak_candidates=["CR-2"])
        text = with_not_found("Carrier 60L: 3 unit ready.", self.checked(missing), self.body())
        assert text == "Carrier 60L: 3 unit ready. Carrier 45l tidak ada di katalog. Yang mirip: Carrier Rei 70L - 85L."
