"""Tests for the operational keyword rule (`app/intent/policy.py`): "briefing pagi" and the
anomaly questions are answered by keyword before the router model is consulted.
"""

import numpy as np
import pytest

from app.intent.features import INTENTS, OFF_SCOPE
from app.intent.policy import decide, decided_by_rule, match_operational_request
from app.intent.router import IntentRouter, get_router
from app.schemas.assistant import AssistantFunction

BRIEFING = AssistantFunction.BRIEFING
ANOMALI = AssistantFunction.DAFTAR_ANOMALI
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
