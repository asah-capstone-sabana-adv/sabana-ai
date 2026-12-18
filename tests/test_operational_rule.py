"""Tests for the operational keyword rule (`app/intent/policy.py`): "briefing pagi" and the
anomaly questions are answered by keyword before the router model is consulted.
"""

import numpy as np
import pytest

from app.intent.features import INTENTS, OFF_SCOPE
from app.intent.policy import (
    asks_stock_list,
    decide,
    decided_by_rule,
    match_operational_request,
    stock_conditions,
)
from app.intent.router import IntentRouter, get_router
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import StockCondition

BRIEFING = AssistantFunction.BRIEFING
ANOMALI = AssistantFunction.DAFTAR_ANOMALI
KONDISI = AssistantFunction.KONDISI_STOK
KOTOR, DICUCI, RUSAK, DIPERBAIKI = (
    StockCondition.KOTOR, StockCondition.DICUCI, StockCondition.RUSAK, StockCondition.DIPERBAIKI,
)
T_CLARIFY = 0.7


def proba(intent: str, value: float = 0.9) -> np.ndarray:
    rest = (1 - value) / (len(INTENTS) - 1)
    return np.array([value if name == intent else rest for name in INTENTS])


class TestMatchOperationalRequest:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("briefing pagi", BRIEFING),
            ("Briefing hari ini", BRIEFING),
            ("Briefing pagi", BRIEFING),  # the text of the app's quick button
            ("ada yang janggal hari ini?", ANOMALI),
            ("anomali", ANOMALI),
            ("ada masalah apa hari ini", ANOMALI),
            ("ada data yg aneh ga", ANOMALI),
            ("cek ada transaksi aneh minggu ini", ANOMALI),
            ("rekap hari ini", None),
            ("stok tenda 4 orang", None),
            ("harga sewa tenda 4 orang berapa", None),
            ("cek ORD-202612-0007", None),
            ("yang telat siapa aja", None),
        ],
    )
    def test_tabel_perilaku(self, text, expected):
        assert match_operational_request(text) == expected

    @pytest.mark.parametrize("text", ["BRIEFING PAGI", "bRiEfInG pAgI", "briefing HARI INI"])
    def test_huruf_besar_kecil_diabaikan_briefing(self, text):
        assert match_operational_request(text) == BRIEFING

    @pytest.mark.parametrize("text", ["ANOMALI", "Ada Yang JANGGAL hari ini?", "ADA MASALAH APA HARI INI"])
    def test_huruf_besar_kecil_diabaikan_anomali(self, text):
        assert match_operational_request(text) == ANOMALI

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("  briefing   pagi  ", BRIEFING),
            ("briefing pagi!!!", BRIEFING),
            ("Briefing pagi.", BRIEFING),
            ("briefing,  hari ini?", BRIEFING),
            ("  anomali  ", ANOMALI),
            ("anomali???", ANOMALI),
            ("ada   yang  janggal   hari  ini ?!", ANOMALI),
            ("ada masalah apa hari ini?", ANOMALI),
        ],
    )
    def test_spasi_dan_tanda_baca_ditoleransi(self, text, expected):
        assert match_operational_request(text) == expected

    def test_kosong_bukan_permintaan_operasional(self):
        assert match_operational_request("") is None
        assert match_operational_request("   ") is None

    def test_briefing_menang_atas_anomali(self):
        assert match_operational_request("briefing pagi, ada anomali?") == BRIEFING


class TestUrutanKeputusan:
    def test_perintah_tulis_tetap_ditolak(self):
        result = decide("ubah status ORD-202612-0001 jadi diambil", proba("cari_pesanan"), T_CLARIFY)

        assert result == ("ditolak", None)

    def test_perintah_tulis_dengan_frasa_briefing_ditolak(self):
        assert decide("hapus briefing pagi", proba("rekap_harian"), T_CLARIFY) == ("ditolak", None)

    def test_di_luar_cakupan_dengan_frasa_anomali_ditolak(self):
        assert decide("alamat pelanggan yang janggal", proba("rekap_harian"), T_CLARIFY) == ("ditolak", None)

    def test_kode_pesanan_lebih_spesifik(self):
        result = decide("ORD-202612-0001 janggal ga", proba("cari_pesanan"), T_CLARIFY)

        assert result == ("dijawab", "cari_pesanan")

    @pytest.mark.parametrize(
        ("question", "function"),
        [("briefing pagi", "briefing"), ("anomali", "daftar_anomali"), ("ada yang janggal hari ini?", "daftar_anomali")],
    )
    def test_aturan_mengalahkan_model_apa_pun_keyakinannya(self, question, function):
        for intent, value in [("rekap_harian", 0.95), ("tidak_dikenal", 0.99), ("cari_stok", 0.3)]:
            assert decide(question, proba(intent, value), T_CLARIFY) == ("dijawab", function)

    def test_pertanyaan_biasa_diputuskan_model(self):
        assert decide("stok tenda 4 orang", proba("cari_stok"), T_CLARIFY) == ("dijawab", "cari_stok")
        assert decide("rekap hari ini", proba("rekap_harian", 0.4), T_CLARIFY) == ("clarify", None)

    @pytest.mark.parametrize(
        ("question", "expected"),
        [
            ("briefing pagi", True),
            ("anomali", True),
            ("hapus pesanan ORD-202612-0007", True),
            ("alamat pelanggan Rani", True),
            ("cek ORD-202612-0007", True),
            ("stok tenda 4 orang", False),
            ("rekap hari ini", False),
        ],
    )
    def test_diputuskan_aturan(self, question, expected):
        assert decided_by_rule(question) is expected


class TestKataLuarCakupan:
    @pytest.mark.parametrize("word", ["anomali", "janggal"])
    def test_tidak_lagi_ditolak(self, word):
        assert OFF_SCOPE.search(f"ada {word} hari ini") is None

    @pytest.mark.parametrize(
        "word", ["alamat", "nomor hp", "denda", "pendapatan", "diskon", "simaksi", "cara", "tutorial", "syarat"]
    )
    def test_kata_lain_tetap_ditolak(self, word):
        assert OFF_SCOPE.search(f"{word} hari ini") is not None


class TestRouter:
    @pytest.fixture(scope="class")
    def router(self) -> IntentRouter:
        return get_router()

    @pytest.mark.parametrize(
        ("question", "function"),
        [("briefing pagi", BRIEFING), ("Briefing hari ini", BRIEFING), ("anomali", ANOMALI)],
    )
    def test_dijawab_tanpa_keyakinan_karena_aturan(self, router, question, function):
        result = router.route(question)

        assert (result.decision, result.intent, result.confidence) == ("dijawab", function, None)

    def test_pertanyaan_biasa_tetap_punya_keyakinan(self, router):
        result = router.route("stok carrier 60L berapa")

        assert (result.intent, result.confidence is not None) == (AssistantFunction.CARI_STOK, True)

    def test_perintah_tulis_ditolak_walau_ada_frasa_briefing(self, router):
        result = router.route("hapus briefing pagi")

        assert (result.decision, result.intent, result.confidence) == ("ditolak", None, None)


class TestKondisiStok:
    @pytest.mark.parametrize(
        "text",
        [
            "ada alat yang rusak ga?",
            "ada alat yang dicuci ga?",
            "tenda 4 orang ada yang diservis?",
            "kondisi alat gimana",
            "Kondisi barang hari ini",
            "kondisi stok",
            "ada yang kotor",
            "dicuciin berapa",
            "alat lagi di laundry",
            "ada cucian",
            "yang lagi cuci apa aja",
            "servis apa aja",
            "tenda yang diperbaiki",
            "ada perbaikan",
            "kompor udah dibenerin?",
            "  ADA ALAT YANG RUSAK???  ",
            "yg kotor apa aja",
            "tenda malano ada yg rusak ga",
            "sb tebal rusak brp",
            "powerbank yg lagi diperbaiki brp",
        ],
    )
    def test_kata_kondisi_menuju_kondisi_stok(self, text):
        assert match_operational_request(text) == KONDISI

    @pytest.mark.parametrize(
        "text",
        [
            "ada kotoran di tenda",
            "dirusak",
            "rusaknya",
            "kondisi tenda",
            "kondisi",
            "cucianya",
            "servisan",
            "stok tenda 4 orang",
            "rekap hari ini",
            "kondisi cuaca",
        ],
    )
    def test_kata_mirip_atau_tanpa_kata_kondisi_tidak_memicu(self, text):
        assert match_operational_request(text) is None

    @pytest.mark.parametrize(
        "text",
        [
            "alat yg sering rusak apa aja",
            "barang paling sering rusak bulan ini",
            "sop cuci sleeping bag gimana",
            "sb harus dicuci pake apa",
            "cara nyuci tenda yang kotor gimana",
            "barang yang paling sering dicuci apa",
            "tenda yang rusak dicuci pakai apa",
            "caranya servis kompor",
            "bagaimana cara cuci tenda",
        ],
    )
    def test_pertanyaan_statistik_atau_cara_tidak_memicu_kondisi_stok(self, text):
        assert match_operational_request(text) is None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("ada alat yang rusak ga?", [RUSAK]),
            ("yang kotor apa aja", [KOTOR]),
            ("ada alat yang dicuci ga?", [DICUCI]),
            ("dicuciin", [DICUCI]),
            ("cucian", [DICUCI]),
            ("laundry", [DICUCI]),
            ("cuci", [DICUCI]),
            ("diservis", [DIPERBAIKI]),
            ("servis", [DIPERBAIKI]),
            ("diperbaiki", [DIPERBAIKI]),
            ("perbaikan", [DIPERBAIKI]),
            ("dibenerin", [DIPERBAIKI]),
            ("diservis atau diperbaiki", [DIPERBAIKI]),
            ("yang rusak atau kotor", [KOTOR, RUSAK]),
            ("rusak, dicuci, dan diservis", [DICUCI, RUSAK, DIPERBAIKI]),
            ("kotor dicuci rusak diperbaiki", [KOTOR, DICUCI, RUSAK, DIPERBAIKI]),
            ("kondisi alat gimana", []),
            ("kondisi stok tenda", []),
            ("ada kotoran", []),
        ],
    )
    def test_pemetaan_kondisi(self, text, expected):
        assert stock_conditions(text) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("ada yang janggal, rusak ga", ANOMALI),
            ("ada alat rusak yang aneh", ANOMALI),
            ("anomali alat kotor", ANOMALI),
            ("ada masalah apa sama alat yang dicuci", ANOMALI),
            ("briefing pagi, ada alat rusak?", BRIEFING),
            ("briefing hari ini dan kondisi alat", BRIEFING),
        ],
    )
    def test_frasa_anomali_dan_briefing_menang_atas_kata_kondisi(self, text, expected):
        assert match_operational_request(text) == expected

    def test_perintah_tulis_tetap_ditolak(self):
        for question in ["hapus alat yang rusak", "tandai tenda kotor jadi dicuci", "ganti status alat rusak"]:
            assert decide(question, proba("cari_stok"), T_CLARIFY) == ("ditolak", None)

    def test_di_luar_cakupan_tetap_ditolak(self):
        assert decide("denda alat yang rusak berapa", proba("cari_stok"), T_CLARIFY) == ("ditolak", None)

    def test_kode_pesanan_lebih_spesifik(self):
        result = decide("ORD-202612-0001 ada alat yang rusak?", proba("cari_pesanan"), T_CLARIFY)

        assert result == ("dijawab", "cari_pesanan")

    @pytest.mark.parametrize("question", ["ada alat yang rusak ga?", "kondisi alat gimana", "tenda 4 orang diservis?"])
    def test_aturan_mengalahkan_model_apa_pun_keyakinannya(self, question):
        for intent, value in [("cari_stok", 0.95), ("tidak_dikenal", 0.99), ("rekap_harian", 0.3)]:
            assert decide(question, proba(intent, value), T_CLARIFY) == ("dijawab", "kondisi_stok")

    def test_anomali_tetap_ke_daftar_anomali(self):
        assert decide("ada yang janggal hari ini?", proba("cari_stok"), T_CLARIFY) == ("dijawab", "daftar_anomali")

    @pytest.mark.parametrize("question", ["ada alat yang rusak ga?", "kondisi stok"])
    def test_diputuskan_aturan(self, question):
        assert decided_by_rule(question) is True

    def test_router_tanpa_keyakinan_karena_aturan(self):
        result = get_router().route("tenda 4 orang ada yang diservis?")

        assert (result.decision, result.intent, result.confidence) == ("dijawab", KONDISI, None)

    def test_router_perintah_tulis_ditolak(self):
        result = get_router().route("hapus alat yang rusak")

        assert (result.decision, result.intent, result.confidence) == ("ditolak", None, None)


REKAP = AssistantFunction.REKAP_HARIAN


class TestFrasaRekap:
    """Narrow recap phrases routed by rule: orders created today (S35) and who picks up (S33)."""

    @pytest.mark.parametrize(
        "text",
        [
            "ada berapa pesanan yang masuk hari ini?",
            "Pesanan masuk hari ini",
            "pesanan yg masuk hari ini siapa aja",
            "siapa yang akan mengambil sewaan?",
            "siapa aja yg ambil tanggal 15?",
            "siapa saja yang mau ngambil besok",
            "Siapa yg ambil hari ini",
        ],
    )
    def test_frasa_rekap(self, text):
        assert match_operational_request(text) == REKAP

    @pytest.mark.parametrize(
        "text",
        [
            "hammock masuk kategori apa",
            "tiket masuk pendakian merbabu brp",
            "daftar pesanan baru masuk",
            "orderan masuk yg belum dicek",
            "pesanan masuk kemarin",
            "siapa ambil",
            "yang ambil siapa",
        ],
    )
    def test_bukan_frasa_rekap(self, text):
        assert match_operational_request(text) is None

    def test_kode_pesanan_menang(self):
        assert decide("siapa yang ambil ORD-202612-0007", proba("rekap_harian"), T_CLARIFY) == ("dijawab", "cari_pesanan")

    def test_perintah_tulis_ditolak(self):
        assert decide("hapus pesanan yang masuk hari ini", proba("rekap_harian"), T_CLARIFY) == ("ditolak", None)

    @pytest.mark.parametrize(
        ("question", "decision", "intent"),
        [
            ("hammock masuk kategori apa", "dijawab", AssistantFunction.INFO_ALAT),
            ("tiket masuk pendakian merbabu brp", "ditolak", None),
            ("daftar pesanan baru masuk", "dijawab", AssistantFunction.CARI_PESANAN),
            ("orderan masuk yg belum dicek", "dijawab", AssistantFunction.CARI_PESANAN),
            ("siapa aja yg ambil tanggal 15?", "dijawab", REKAP),
            ("ada berapa pesanan yang masuk hari ini?", "dijawab", REKAP),
            ("siapa yang akan mengambil sewaan?", "dijawab", REKAP),
        ],
    )
    def test_penjaga_router_asli(self, question, decision, intent):
        result = get_router().route(question)

        assert (result.decision, result.intent) == (decision, intent)


STOK = AssistantFunction.CARI_STOK


class TestStokSemuaAlat:
    """All-items stock questions routed by rule (S02-S05): a stock state with a stock noun, or a
    list cue with a stock word; never with an order cue."""

    @pytest.mark.parametrize(
        "text",
        [
            "barang habis stok?",
            "list barang dengan stok menipis",
            "tenda yang tersedia hari ini apa saja",
            "stok yang kosong apa aja",
            "alat apa saja yang ready besok",
            "barang yang habis apa aja",
            "ada stok tipis ga",
            "barang apa yang kosong besok?",
            "daftar stok tenda",
            "  BARANG   HABIS STOK???  ",
        ],
    )
    def test_pertanyaan_semua_alat(self, text):
        assert match_operational_request(text) == STOK

    @pytest.mark.parametrize(
        "text",
        [
            "Pesanan atas nama Rafi Ahmad yang diambil besok, barangnya apa saja?",
            "pesanan Rafi barangnya apa saja",
            "order yang barangnya habis",
            "ORD-202612-0007 barangnya apa aja",
            "stok yang disiapkan buat pesanan apa saja",
        ],
    )
    def test_isyarat_pesanan_tidak_memicu(self, text):
        assert match_operational_request(text) is None

    @pytest.mark.parametrize(
        "text",
        [
            "stok tenda 4 orang",
            "tenda apa saja",
            "list alat",
            "stok alat gimana",
            "kompor masih ada stok?",
            "habis",
            "habisnya kapan",
            "barang yang ketinggalan",
        ],
    )
    def test_tanpa_pasangan_kata_tidak_memicu(self, text):
        assert match_operational_request(text) is None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("barang habis stok", True),
            ("tenda yang tersedia apa saja", True),
            ("pesanan barang habis", False),
            ("atas nama rafi stok apa saja", False),
            ("ord-202612-0007 stok apa saja", False),
        ],
    )
    def test_asks_stock_list_pada_teks_rapi(self, text, expected):
        assert asks_stock_list(text) is expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("ada alat rusak yang habis?", KONDISI),
            ("briefing pagi, barang apa yang habis?", BRIEFING),
            ("ada yang janggal, stok apa saja yang kosong", ANOMALI),
        ],
    )
    def test_aturan_lain_lebih_dulu(self, text, expected):
        assert match_operational_request(text) == expected

    def test_perintah_tulis_tetap_ditolak(self):
        for question in ["kosongkan stok tenda", "tandai barang habis stok", "hapus daftar stok yang habis"]:
            assert decide(question, proba("cari_stok"), T_CLARIFY) == ("ditolak", None)

    @pytest.mark.parametrize("question", ["barang habis stok?", "tenda yang tersedia hari ini apa saja"])
    def test_aturan_mengalahkan_model_apa_pun_keyakinannya(self, question):
        for intent, value in [("cari_pesanan", 0.95), ("tidak_dikenal", 0.99), ("cari_stok", 0.3)]:
            assert decide(question, proba(intent, value), T_CLARIFY) == ("dijawab", "cari_stok")
        assert decided_by_rule(question) is True

    @pytest.mark.parametrize(
        "question", ["barang habis stok?", "list barang dengan stok menipis", "stok yang kosong apa aja"]
    )
    def test_router_tanpa_keyakinan_karena_aturan(self, question):
        result = get_router().route(question)

        assert (result.decision, result.intent, result.confidence) == ("dijawab", STOK, None)

    def test_router_pertanyaan_pesanan_tetap_ke_model(self):
        result = get_router().route("pesanan Rafi barangnya apa saja")

        assert (result.decision, result.intent) == ("dijawab", AssistantFunction.CARI_PESANAN)
        assert result.confidence is not None
