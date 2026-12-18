"""Tests for argument extraction (`app/services/arguments.py`, ASST-06).

Item tests use a fake matcher with fixed scores, so they do not load the Model B artifact.
today is Wednesday 2026-12-02, as in the labeled data.
"""

import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.matching.ranker import get_ranker
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    ItemKind,
    ItemMatch,
    OrderStatus,
    RecapFocus,
    StockCondition,
    StockFilter,
    StockScope,
)
from app.schemas.extract import CatalogItem
from app.services.arguments import (
    WEAK_MIN,
    DateSlot,
    _condition_item_text,
    _correct_spelling,
    _greedy_split,
    _match_segment,
    _numbers_to_digits,
    _split_segments,
    extract_args,
    extract_condition_scope,
    extract_customer_name,
    extract_dates,
    extract_items,
    extract_order_code,
    extract_order_status,
    extract_recap_focuses,
    extract_stock_scope,
    item_group,
    name_family,
    stock_filter,
)

TODAY = date(2026, 12, 2)
CATALOG = [
    {"item_id": "TND-01", "name": "Tenda Dome 4P", "category": "Tenda"},
    {"item_id": "TND-02", "name": "Tenda Dome 2P", "category": "Tenda"},
    {"item_id": "FLY-01", "name": "Flysheet 3x3", "category": "Tenda"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar", "category": "Perlengkapan Tidur"},
    {"item_id": "HMK-01", "name": "Hammock", "category": "Perlengkapan Tidur"},
    {"item_id": "MSK-01", "name": "Kompor Portable", "category": "Masak"},
    {"item_id": "MSK-02", "name": "Kompor Windproof", "category": "Masak"},
    {"item_id": "MSK-03", "name": "Nesting Masak", "category": "Masak"},
]


class FakeMatcher:
    def __init__(self, table: dict[str, list[tuple[str, float]]] | None = None):
        self.table = table or {}

    def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
        return self.table.get(raw_name, [])

    def decide(self, top_score: float) -> str:
        return "auto" if top_score >= 0.9 else "review" if top_score >= 0.3 else "not_found"


def december(day: int) -> date:
    return date(2026, 12, day)


class TestKode:
    @pytest.mark.parametrize(
        ("question", "code"),
        [
            ("cek ORD-202612-007", "ORD-202612-007"),
            ("ord 202612 7 udah balik?", "ORD-202612-7"),
            ("ORD202612007", "ORD-202612-007"),
            ("tolong liatin Ord-202611-48 dong", "ORD-202611-48"),
            ("ORD - 202612 - 0007", "ORD-202612-0007"),
            ("stok tenda 4 orang", None),
            ("ORD-12", None),
            ("ORD-202612-00007", None),
            ("record 202612 7", None),
        ],
    )
    def test_kode(self, question, code):
        assert extract_order_code(question) == code


class TestStatus:
    @pytest.mark.parametrize(
        ("question", "status"),
        [
            ("daftar pesanan baru masuk", OrderStatus.DIAJUKAN),
            ("pesanan yg belum diproses", OrderStatus.DIAJUKAN),
            ("orderan masuk yg belum dicek", OrderStatus.DIAJUKAN),
            ("yg masih diajukan ada brp", OrderStatus.DIAJUKAN),
            ("pesanan Bayu yg masih disiapin", OrderStatus.DISIAPKAN),
            ("orderan yg statusnya disiapkan", OrderStatus.DISIAPKAN),
            ("pesanan Rani udah disiapkan?", OrderStatus.DISIAPKAN),  # "udah siap?" is a readiness question (R1), not a status filter
            ("Cari pesanan status diambil & jaminannya", OrderStatus.DIAMBIL),
            ("ORD-202612-007 udah diambil belum", OrderStatus.DIAMBIL),
            ("Citra sudah ambil alatnya belum", OrderStatus.DIAMBIL),
            ("Wulandari udah ngambil alat blm", OrderStatus.DIAMBIL),
            ("pesanan Dika yg lagi di luar", OrderStatus.DIAMBIL),
            ("siapa aja yg masih bawa alat", OrderStatus.DIAMBIL),
            ("barang Wulandari udah dibawa?", OrderStatus.DIAMBIL),
            ("pesanan yg belum balik apa aja", OrderStatus.DIAMBIL),
            ("Taufik udah balikin belum", OrderStatus.DIKEMBALIKAN),
            ("alat Taufik udah kembali?", OrderStatus.DIKEMBALIKAN),
            ("pesanan Taufik udah dikembaliin blm", OrderStatus.DIKEMBALIKAN),
            ("daftar pesanan yang sudah balik", OrderStatus.DIKEMBALIKAN),
            ("pesanan yg udah dikembalikan", OrderStatus.DIKEMBALIKAN),
            ("yg batal sewa siapa aja", OrderStatus.BATAL),
            ("pesanan yg dibatalin apa aja", OrderStatus.BATAL),
            ("daftar order yg dicancel", OrderStatus.BATAL),
            ("pesanan yg gak jadi apa aja", OrderStatus.BATAL),
        ],
    )
    def test_kata_status(self, question, status):
        assert extract_order_status(question) == status


    @pytest.mark.parametrize(
        "question",
        [
            "pesanan Rani gimana",
            "pesanan Rani udah siap?",  # readiness question (R1): no status filter
            "barang yg dibawa Rendra apa",
            "kapan Yoga balikin",
            "Yoga ngambilnya tgl brp",
            "ktp Siti udah dibalikin belum",
            "jaminan ORD-202611-37 udah dikembaliin?",
            "ktp di ORD-202611-37 udah balik ke orangnya?",
            "jaminan Intan udah diambil balik blm",
        ],
    )
    def test_tanpa_status(self, question):
        assert extract_order_status(question) is None

    @pytest.mark.parametrize(
        ("question", "status"),
        [
            ("pesanan yg udah diambil atau yg batal", OrderStatus.DIAMBIL),
            ("yg batal atau udah diambil", OrderStatus.BATAL),
        ],
    )
    def test_kata_paling_awal_menang(self, question, status):
        assert extract_order_status(question) == status


class TestFokusRekap:
    @pytest.mark.parametrize(
        ("question", "focus"),
        [
            ("siapa aja yg telat", RecapFocus.TERLAMBAT),
            ("ada yg terlambat kembali?", RecapFocus.TERLAMBAT),
            ("yg telat balikin ada brp orang", RecapFocus.TERLAMBAT),
            ("yg molor balikin siapa aja", RecapFocus.TERLAMBAT),
            ("siapa yg lewat jadwal kembali", RecapFocus.TERLAMBAT),
            ("ada yg belum balikin padahal udah lewat", RecapFocus.TERLAMBAT),
            ("yg belum balik siapa aja", RecapFocus.TERLAMBAT),
            ("yg ambil kemarin tapi telat balikin", RecapFocus.TERLAMBAT),
            ("Yg TELAT hari ini", RecapFocus.TERLAMBAT),
            ("yg ambil besok siapa aja", RecapFocus.AMBIL),
            ("siapa aja yg ambil hari ini", RecapFocus.AMBIL),
            ("daftar pengambilan hari ini", RecapFocus.AMBIL),
            ("kemarin yg ngambil siapa", RecapFocus.AMBIL),
            ("yg udah diambil hari ini", RecapFocus.AMBIL),
            ("jadwal kembali besok", RecapFocus.KEMBALI),
            ("besok yg balikin alat siapa aja", RecapFocus.KEMBALI),
            ("besok yg balik siapa", RecapFocus.KEMBALI),
            ("pengembalian hari ini", RecapFocus.KEMBALI),
            ("yg ngembaliin besok siapa", RecapFocus.KEMBALI),
            ("yg perlu disiapin hari ini apa aja", RecapFocus.DISIAPKAN),
            ("persiapan buat besok", RecapFocus.DISIAPKAN),
            ("besok harus siapin apa aja", RecapFocus.DISIAPKAN),
            ("pesanan yg perlu disiapkan besok", RecapFocus.DISIAPKAN),
            # formal verb forms seen in the 15 Des peer test (U07, U15)
            ("siapa yang akan mengambil sewaan hari ini", RecapFocus.AMBIL),
            ("jadwal pengambilannya kapan", RecapFocus.AMBIL),
            ("yang mengembalikan alat hari ini siapa", RecapFocus.KEMBALI),
            ("kapan dia kembaliin", RecapFocus.KEMBALI),
            ("siapa yang belum balikin", RecapFocus.TERLAMBAT),
        ],
    )
    def test_fokus(self, question, focus):
        assert extract_recap_focuses(question) == [focus]

    @pytest.mark.parametrize(
        "question",
        [
            "rekap besok",
            "rekap hari ini",
            "rekapan kemarin",
            "jadwal lusa",
            "rekap tgl 5 des",
            "siapa aja hari ini",
        ],
    )
    def test_tanpa_fokus(self, question):
        assert extract_recap_focuses(question) == []

    @pytest.mark.parametrize(
        ("question", "focuses"),
        [
            # several focuses, always in the order of the working day: AMBIL, DISIAPKAN, KEMBALI (A2)
            ("jadwal ambil dan kembali besok", [RecapFocus.AMBIL, RecapFocus.KEMBALI]),
            ("yg ambil sama yg balikin hari ini", [RecapFocus.AMBIL, RecapFocus.KEMBALI]),
            ("yang balikin dan yang ambil hari ini", [RecapFocus.AMBIL, RecapFocus.KEMBALI]),
            ("Siapa saja pelanggan yang jadwal ambil dan mengembalikan alat hari ini?",
             [RecapFocus.AMBIL, RecapFocus.KEMBALI]),
            ("yg perlu disiapin sama yg balikin besok", [RecapFocus.DISIAPKAN, RecapFocus.KEMBALI]),
            # the pickup groups already hold the orders to prepare, so DISIAPKAN is dropped next to AMBIL
            ("yang ambil dan perlu disiapkan hari ini", [RecapFocus.AMBIL]),
            # an agenda is what to prepare and what comes back (K3)
            ("berikan saya agenda untuk hari ini", [RecapFocus.DISIAPKAN, RecapFocus.KEMBALI]),
            # a late word wins alone, also next to pickup and return words
            ("yg ambil kemarin tapi telat balikin", [RecapFocus.TERLAMBAT]),
        ],
    )
    def test_beberapa_fokus(self, question, focuses):
        assert extract_recap_focuses(question) == focuses


class TestPesananMasuk:
    """K5: "masuk" asks for the orders created on the date, checked first and alone."""

    @pytest.mark.parametrize(
        "question",
        [
            "ada berapa pesanan yang masuk hari ini?",
            "pesanan masuk kemarin siapa aja",
            "pesanan yang masuk dan yang ambil hari ini",
            "yang masuk tapi telat",
        ],
    )
    def test_masuk(self, question):
        assert extract_recap_focuses(question) == [RecapFocus.MASUK]


class TestTanggalTidakDisebut:
    """K4: a pickup question without any day word asks for the day; other recap questions keep today."""

    def run(self, question: str):
        return extract_args(question, AssistantFunction.REKAP_HARIAN, ITEMS, TODAY, FakeMatcher())

    @pytest.mark.parametrize(
        "question",
        ["siapa yang akan mengambil sewaan?", "yg ambil siapa aja", "daftar pengambilan"],
    )
    def test_ambil_tanpa_hari(self, question):
        args = self.run(question)
        assert args.date_missing is True
        assert args.recap_focuses == [RecapFocus.AMBIL]

    @pytest.mark.parametrize(
        "question",
        [
            "siapa yang akan mengambil sewaan hari ini",
            "yang ambil sekarang siapa",
            "yg ambil skrg",
            "yang ambil tadi siapa",
            "yang ambil nanti siapa",
            "siapa yang ambil besok",
            "siapa yang ambil lusa",
            "yang ambil tgl 5 siapa",
            "yg ngambil kemarin siapa",
            # other recap questions without a day keep today
            "rekap",
            "yg balikin siapa",
            "yang perlu disiapin apa aja",
            "jadwal ambil dan kembali",
            "ada berapa pesanan yang masuk?",
        ],
    )
    def test_hari_disebut_atau_bukan_ambil(self, question):
        assert self.run(question).date_missing is False


class TestRentangTidakJelas:
    @pytest.mark.parametrize(
        "question",
        [
            "rekap dari oktober sampai sekarang",
            "rekap sejak oktober",
            "rekap 2 bulan terakhir",
            "jadwal dari awal tahun sampai skrg",
            "rekap dari kemarin-kemarin",
            "rekap dari awal bulan lalu sampai sekarang",
        ],
    )
    def test_tidak_jelas(self, question):
        assert extract_dates(question, TODAY) == DateSlot(unclear=True)


class TestRentangAngka:
    @pytest.mark.parametrize(
        ("question", "first", "last"),
        [
            ("rekap tgl 7 sampai 9", 7, 9),
            ("jadwal 7-9 des", 7, 9),
            ("yg ambil tanggal 7 sampe 9 desember", 7, 9),
            ("rekap 1-15 Des", 1, 15),
            ("rekap tgl 3 sampai 5", 3, 5),
        ],
    )
    def test_rentang_angka(self, question, first, last):
        assert extract_dates(question, TODAY) == DateSlot(december(first), december(last))

    def test_lintas_bulan(self):
        assert extract_dates("rekap 28 nov sampai 2 des", TODAY) == DateSlot(date(2026, 11, 28), december(2))


class TestFrasaTanggal:
    @pytest.mark.parametrize(
        ("question", "date_from", "date_to"),
        [
            ("rekap minggu ini", date(2026, 11, 30), december(6)),
            ("jadwal minggu depan gimana", december(7), december(13)),
            ("senin minggu depan ada jadwal apa", december(7), december(7)),
            ("jumat minggu depan yg ambil siapa", december(11), december(11)),
            ("rekap bulan ini", december(1), december(31)),
            ("rekapan bulan desember", december(1), december(31)),
            ("rekap akhir pekan ini", december(5), december(6)),
            ("weekend ini jadwalnya gimana", december(5), december(6)),
            ("sabtu-minggu ini siapa aja yg ambil", december(5), december(6)),
        ],
    )
    def test_frasa(self, question, date_from, date_to):
        assert extract_dates(question, TODAY) == DateSlot(date_from, date_to)


class TestSatuHari:
    @pytest.mark.parametrize(
        ("question", "day"),
        [
            ("rekap besok", 3),
            ("rekap lusa", 4),
            ("rekap kemarin", 1),
            ("rekap kemaren", 1),
            ("jadwal kmrn", 1),
            ("rekap hari jumat", 4),
            ("kamis besok yg ambil siapa", 3),
            ("selasa depan ada yg ngembaliin?", 8),
            ("jadwal senin depan", 7),
            ("rekapan sabtu", 5),
            ("rekap tgl 5 des", 5),
            ("tanggal 10 des jadwalnya apa", 10),
            ("jadwal ambil tgl 5", 5),
            ("tgl 10 ada jadwal apa", 10),
        ],
    )
    def test_satu_hari(self, question, day):
        assert extract_dates(question, TODAY) == DateSlot(december(day), december(day))

    @pytest.mark.parametrize(
        ("question", "day"),
        [
            ("rekap 1 des", date(2026, 12, 1)),
            ("rekap tgl 28 nov", date(2026, 11, 28)),
            ("jadwal 5 jan", date(2027, 1, 5)),
            ("rekap 5/12", date(2026, 12, 5)),
            ("rekap 5 des 2027", date(2027, 12, 5)),
        ],
    )
    def test_tanpa_tahun_pakai_tahun_terdekat(self, question, day):
        assert extract_dates(question, TODAY) == DateSlot(day, day)

    @pytest.mark.parametrize("question", ["rekap hari ini", "yg telat balik ada ga"])
    def test_tanpa_tanggal(self, question):
        assert extract_dates(question, TODAY) == DateSlot()


class TestNama:
    @pytest.mark.parametrize(
        ("question", "name"),
        [
            ("pesanan atas nama Rani", "Rani"),
            ("pesanan rani gimana", "rani"),
            ("cari pesanan Hendra Wijaya", "Hendra Wijaya"),
            ("pesanan Dika yg lagi di luar", "Dika"),
            ("ada orderan dari Salsabila ga", "Salsabila"),
            ("barang yg dibawa Rendra apa", "Rendra"),
            ("jaminan Ardi masih ditahan?", "Ardi"),
            ("Rendra nyewa apa aja", "Rendra"),
            ("Budi Santoso pesan apa aja", "Budi Santoso"),
            ("Intan jaminannya masih ditahan ga", "Intan"),
            ("Citra sudah ambil alatnya belum", "Citra"),
            ("Wulandari pesanannya udah diambil?", "Wulandari"),
            ("Gilang yg udah balik apa aja", "Gilang"),
            ("Ayu ngambil alat tgl brp", "Ayu"),
            ("Salsabila pernah pesen?", "Salsabila"),
            # self-reference before the name is skipped; the next lead phrase gives the name
            ("pesanan saya atas nama pria solo apakah sudah siap?", "pria solo"),
            ("aku mau cek pesanan atas nama Dimas", "Dimas"),
            ("pesanan gue atas nama Rani Saputri", "Rani Saputri"),
            # generic item and filler words end the name (option 2 and the vocabulary gap)
            ("pesanan atas nama Pria Soloo alatnya ready semua?", "Pria Soloo"),
            ("pesanan atas nama pria alatnya ready semua?", "pria"),
            ("pesanan atas nama Rafi Ahmad barangnya apa saja", "Rafi Ahmad"),
            ("pesanan atas nama Rudi semua ready ga", "Rudi"),
            ("pesanan atas nama Rudi saja", "Rudi"),
            ("pesanan atas nama Rudi habis belum", "Rudi"),
        ],
    )
    def test_nama(self, question, name):
        assert extract_customer_name(question, CATALOG) == name

    @pytest.mark.parametrize(
        "question",
        [
            "pesanan yg masih diajukan apa aja",
            "daftar pesanan batal",
            "ORD-202612-0007 udah diambil",
            "detail pesanan ORD-202612-012",
            "stok tenda 4 orang",
        ],
    )
    def test_bukan_nama(self, question):
        assert extract_customer_name(question, CATALOG) is None


class TestSegmen:
    @pytest.mark.parametrize(
        ("question", "segments"),
        [
            ("stok tenda 4 orang ready brp", ["tenda 4 orang"]),
            ("stok tenda 4 orang sama sb", ["tenda 4 orang", "sb"]),
            ("cek carrier 60L, matras dan kompor", ["carrier 60l", "matras", "kompor"]),
            ("stok sb+matras & kompor", ["sb", "matras", "kompor"]),
            ("stok sandal gunung", ["sandal gunung"]),
            ("harga tenda kap 6 sama sisa stoknya", ["tenda kap 6"]),
            ("tenda dome kapasitas brp?", ["tenda dome"]),
            ("stoknya berapa ya", []),
            ("brp powerbank yg diperbaiki", ["powerbank"]),
            ("tenda prisma lagi dibenerin brp", ["tenda prisma"]),
            ("power bank yg diservis ada berapa", ["power bank"]),
            ("matras yg maintenance brp", ["matras"]),
            ("stok kompor mini sama rekap hari ini", ["kompor mini"]),
            ("kategorinya hammock apa", ["hammock"]),
            ("stok carrier 60 liter ada berapa", ["carrier 60l"]),
            ("sewa 3 hari berapa ya", []),
            ("paket 3 hari kompor kotak berapa", ["kompor kotak"]),
            ("harga 3 harinya brp", []),
            ("carrier 60L masih ada nggak", ["carrier 60l"]),
            ("tenda dome ada ngga", ["tenda dome"]),
            ("matras ada enggak", ["matras"]),
            ("kompor portable ada engga", ["kompor portable"]),
            ("hammock ready gk", ["hammock"]),
            ("lusa carrier 60L masih ada ga", ["carrier 60l"]),
            ("stok tenda 4 orang tgl 12 ada berapa", ["tenda 4 orang"]),
            ("tenda dome tanggal 12 sampai 14 ready ga", ["tenda dome"]),
            ("tenda dome tanggal 12 des 2026 ada berapa", ["tenda dome"]),
            ("stok kompor 12 des", ["kompor"]),
            ("stok kompor 12-14 des berapa", ["kompor"]),
            ("stok kompor 5/12", ["kompor"]),
            ("stok tenda 2-4 orang", ["tenda 2-4 orang"]),
            ("stok kompor kotak 25x25cm", ["kompor kotak 25x25cm"]),
            ("mau hammock di tanggal 18, ada ga?", ["hammock"]),
            ("matras dari tgl 12 sampai 14 ada berapa?", ["matras"]),
            ("ada yg mau sewa tenda prisma tgl 10, masih bisa?", ["tenda prisma"]),
            ("stok tenda empat orang ada berapa", ["tenda 4 orang"]),
            ("harga sewa carrier enam puluh liter berapa", ["carrier 60l"]),
            ("stok carrier enam puluh lima liter", ["carrier 65l"]),
            ("stok tenda dua belas orang", ["tenda 12 orang"]),
            ("stok tenda dome", ["tenda dome"]),
        ],
    )
    def test_segmen(self, question, segments):
        assert _split_segments(question) == segments

    @pytest.mark.parametrize("filler", ["mau", "di", "dari", "bisa"])
    def test_kata_pengisi_bukan_nama_alat(self, filler):
        assert _split_segments(f"{filler} hammock {filler}") == ["hammock"]


class TestElipsis:
    """K7: a segment that is only a size after a segment with a size repeats that item (E1-E3);
    a bare day number next to a date phrase is not an item (S40c)."""

    @pytest.mark.parametrize(
        ("question", "segments"),
        [
            # E1, E2, E3
            ("stok tenda 4 orang ada ga, kalau yang 6 orang?", ["tenda 4 orang", "tenda 6 orang"]),
            ("tenda 4 orang sama yang 6 orang", ["tenda 4 orang", "tenda 6 orang"]),
            ("tenda 4 orang sama 6 orang", ["tenda 4 orang", "tenda 6 orang"]),
            ("tenda 4 org sama 6 org", ["tenda 4 org", "tenda 6 org"]),
            ("tenda 4p sama 6p", ["tenda 4p", "tenda 6p"]),
            ("tenda kap 4 orang sama kap 6 orang", ["tenda kap 4 orang", "tenda kap 6 orang"]),
            # the unit stays glued as typed (S40a)
            ("carrier 60L sama 45L", ["carrier 60l", "carrier 45l"]),
            ("carrier 60L ada ga, kalau yang 45L?", ["carrier 60l", "carrier 45l"]),
            ("carrier enam puluh liter sama empat puluh lima liter", ["carrier 60l", "carrier 45l"]),
            # guards (S40b, S40d and the two plain questions)
            ("tenda 4 orang sama 2 matras", ["tenda 4 orang", "2 matras"]),
            ("tenda sama flysheet ada ga", ["tenda", "flysheet"]),
            ("tenda 4 orang ada ga", ["tenda 4 orang"]),
            ("tenda sama yang 6 orang", ["tenda", "6 orang"]),
            # date residue (S40c)
            ("stok tenda 4 orang tgl 20 sama 21", ["tenda 4 orang"]),
            ("stok tenda 4 orang tanggal 20 dan 21", ["tenda 4 orang"]),
        ],
    )
    def test_segmen_elipsis(self, question, segments):
        assert _split_segments(question) == segments

    def test_angka_saja_tanpa_tanggal_tetap_segmen(self):
        assert _split_segments("tenda dome sama 2") == ["tenda dome", "2"]


class TestAngkaKata:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("satu", "1"),
            ("empat orang", "4 orang"),
            ("sembilan", "9"),
            ("sepuluh", "10"),
            ("sebelas", "11"),
            ("dua belas", "12"),
            ("sembilan belas", "19"),
            ("dua puluh", "20"),
            ("enam puluh liter", "60 liter"),
            ("enam puluh lima liter", "65 liter"),
            ("sembilan puluh sembilan", "99"),
            ("seratus", "100"),
            ("tiga puluh dan lima", "30 dan 5"),
            ("tenda dome", "tenda dome"),
            ("carrier 60l", "carrier 60l"),
            ("sandal gunung", "sandal gunung"),
        ],
    )
    def test_angka_kata_jadi_angka(self, text, expected):
        assert _numbers_to_digits(text) == expected

    @pytest.mark.parametrize("negation", ["nggak", "ngga", "enggak", "engga", "gk"])
    def test_kata_tanya_santai_bukan_nama_alat(self, negation):
        assert _split_segments(f"hammock ada {negation}") == ["hammock"]


GREEDY_MATCHER = FakeMatcher(
    {
        "flysheet 3x3": [("FLY-01", 0.96)],
        "flysheet": [("FLY-01", 0.93)],
        "hammock": [("HMK-01", 0.98)],
        "tenda": [("TND-01", 0.95)],
    }
)
ITEMS = [CatalogItem(item_id=c["item_id"], name=c["name"], category=c["category"]) for c in CATALOG]


class TestPotongRakus:
    @pytest.mark.parametrize(
        ("text", "parts"),
        [
            ("flysheet 3x3 hammock", ["flysheet 3x3", "hammock"]),
            ("hammock warna flysheet", ["hammock", "flysheet"]),
            ("tenda anti badai", ["tenda"]),
            ("golok besar tajam", []),
        ],
    )
    def test_rentang_terpanjang_dulu(self, text, parts):
        assert _greedy_split(text.split(), CATALOG, GREEDY_MATCHER) == parts

    def test_lewati_frasa_utuh(self):
        matcher = FakeMatcher({
            "tenda dome flysheet": [("TND-01", 0.99)],
            "tenda dome": [("TND-01", 0.96)],
            "flysheet": [("FLY-01", 0.98)],
        })
        words = ["tenda", "dome", "flysheet"]

        assert _greedy_split(words, CATALOG, matcher) == ["tenda dome flysheet"]
        assert _greedy_split(words, CATALOG, matcher, skip_whole=True) == ["tenda dome", "flysheet"]

    def test_angka_saja_bukan_alat(self):
        matcher = FakeMatcher({"tenda kap": [("TND-01", 0.95)], "4": [("TND-02", 0.95)]})
        assert _greedy_split(["tenda", "kap", "4"], CATALOG, matcher) == ["tenda kap"]


class TestAlatBerantai:
    """A span that matches automatically but is really two items is not taken as one."""

    def split(self, text: str, table: dict[str, tuple[str, float]]) -> list[str]:
        matcher = FakeMatcher({span: [ranked] for span, ranked in table.items()})
        return _greedy_split(text.split(), CATALOG, matcher)

    def test_rentang_menyerupai_alat_depan(self):
        table = {
            "flysheet 3x3 hammock": ("FLY-01", 0.97),
            "flysheet 3x3": ("FLY-01", 0.96),
            "hammock": ("HMK-01", 0.98),
            "kompor": ("MSK-01", 0.95),
        }
        assert self.split("flysheet 3x3 hammock kompor", table) == ["flysheet 3x3", "hammock", "kompor"]

    def test_rentang_menyerupai_alat_belakang(self):
        table = {
            "flysheet 3x3 kompor portable": ("MSK-01", 0.97),
            "flysheet 3x3": ("FLY-01", 0.96),
            "kompor portable": ("MSK-01", 0.98),
            "hammock": ("HMK-01", 0.95),
        }
        assert self.split("flysheet 3x3 kompor portable hammock", table) == [
            "flysheet 3x3", "kompor portable", "hammock",
        ]

    def test_potongan_sekategori_tetap_satu_alat(self):
        table = {"tenda dome 4p": ("TND-01", 0.99), "tenda": ("TND-01", 0.95), "dome 4p": ("TND-02", 0.95)}
        assert self.split("tenda dome 4p", table) == ["tenda dome 4p"]

    def test_rentang_alat_lain_dari_potongannya_tetap_satu(self):
        table = {
            "nesting masak outdoor": ("MSK-03", 0.99),
            "nesting": ("HMK-01", 0.95),
            "masak outdoor": ("FLY-01", 0.95),
        }
        assert self.split("nesting masak outdoor", table) == ["nesting masak outdoor"]


class TestCocokkan:
    def match(self, ranked: list[tuple[str, float]]) -> ItemMatch:
        return _match_segment("x", CATALOG, FakeMatcher({"x": ranked}))

    def test_yakin_satu_id(self):
        result = self.match([("TND-01", 0.97), ("TND-02", 0.5)])
        assert result == ItemMatch(raw_name="x", jenis=ItemKind.KATALOG, item_ids=["TND-01"])

    def test_ragu_maksimal_tiga_kandidat(self):
        result = self.match([("TND-01", 0.6), ("TND-02", 0.4), ("FLY-01", 0.15), ("MSK-01", 0.12)])
        assert result == ItemMatch(raw_name="x", jenis=ItemKind.KATALOG, item_ids=["TND-01", "TND-02", "FLY-01"])

    def test_ragu_buang_kandidat_kecil(self):
        result = self.match([("TND-01", 0.5), ("TND-02", 0.05)])
        assert result == ItemMatch(raw_name="x", jenis=ItemKind.KATALOG, item_ids=["TND-01"])

    def test_tidak_ketemu_kandidat_lemah_sekategori(self):
        ranked = [("MSK-01", 0.25), ("TDR-01", 0.2), ("MSK-02", 0.15), ("MSK-03", WEAK_MIN / 2)]
        assert self.match(ranked) == ItemMatch(raw_name="x", jenis=ItemKind.TIDAK_DIKENAL, weak_candidates=["MSK-01", "MSK-02"])

    @pytest.mark.parametrize("ranked", [[], [("MSK-01", WEAK_MIN / 2)]])
    def test_tidak_ketemu_tanpa_kandidat(self, ranked):
        assert self.match(ranked) == ItemMatch(raw_name="x", jenis=ItemKind.TIDAK_DIKENAL)


SPELLING_CATALOG = [
    {"item_id": "MSK-09", "name": "Gas Kaleng Baru", "category": "Masak"},
    {"item_id": "LMP-01", "name": "Senter Kepala", "category": "Penerangan"},
    {"item_id": "TND-01", "name": "Tenda Dome", "category": "Tenda"},
]


class TestEjaan:
    @pytest.mark.parametrize(
        ("text", "corrected"),
        [
            ("gaskaleng baru", "gas kaleng baru"),
            ("sentr", "senter"),
            ("tnda dome", "tenda dome"),
            ("genset", "genset"),
            ("sb 60l", "sb 60l"),
        ],
    )
    def test_koreksi(self, text, corrected):
        assert _correct_spelling(text, SPELLING_CATALOG) == corrected

    @pytest.mark.parametrize(
        ("typed_score", "corrected_score", "expected"),
        [(0.07, 0.97, "TND-02"), (0.97, 0.5, "TND-01"), (0.95, 0.95, "TND-02")],
    )
    def test_koreksi_dipakai_bila_skor_tidak_turun(self, typed_score, corrected_score, expected):
        matcher = FakeMatcher({"tnda": [("TND-01", typed_score)], "tenda": [("TND-02", corrected_score)]})
        result = _match_segment("tnda", SPELLING_CATALOG, matcher)
        assert result.raw_name == "tnda"
        assert result.item_ids[0] == expected


class TestAlat:
    def test_urutan_sesuai_kalimat(self):
        matcher = FakeMatcher({"tenda 4 orang": [("TND-01", 0.97)], "sb": [("TDR-01", 0.95)]})
        result = extract_items("stok tenda 4 orang sama sb", CATALOG, matcher)
        assert [(m.raw_name, m.item_ids) for m in result] == [("tenda 4 orang", ["TND-01"]), ("sb", ["TDR-01"])]

    def test_kata_santai_di_ujung_tidak_merusak_pencocokan(self):
        matcher = FakeMatcher({"hammock": [("HMK-01", 0.98)]})
        result = extract_items("lusa hammock masih ada nggak", CATALOG, matcher)
        assert [(m.raw_name, m.item_ids) for m in result] == [("hammock", ["HMK-01"])]

    def test_angka_kata_dibaca_sebagai_kapasitas(self):
        matcher = FakeMatcher({"tenda 4 orang": [("TND-01", 0.97)], "tenda empat orang": [("TND-02", 0.97)]})
        result = extract_items("stok tenda empat orang ada berapa", CATALOG, matcher)
        assert [(m.raw_name, m.item_ids) for m in result] == [("tenda 4 orang", ["TND-01"])]

    def test_kata_pengisi_tidak_jadi_alat(self):
        matcher = FakeMatcher({"hammock": [("HMK-01", 0.98)]})
        result = extract_items("mau hammock di tanggal 18, ada ga?", CATALOG, matcher)
        assert [(m.raw_name, m.item_ids) for m in result] == [("hammock", ["HMK-01"])]

    def test_tanpa_penghubung_dipotong(self):
        matcher = FakeMatcher(
            {
                "flysheet 3x3 hammock": [("FLY-01", 0.5)],
                "flysheet 3x3": [("FLY-01", 0.96)],
                "hammock": [("HMK-01", 0.98)],
            }
        )
        result = extract_items("stok flysheet 3x3 hammock", CATALOG, matcher)
        assert [m.raw_name for m in result] == ["flysheet 3x3", "hammock"]

    def test_satu_potongan_saja_tetap_utuh(self):
        matcher = FakeMatcher({"tenda anti badai": [("TND-01", 0.5), ("TND-02", 0.4)], "tenda": [("TND-01", 0.95)]})
        result = extract_items("stok tenda anti badai", CATALOG, matcher)
        assert [(m.raw_name, m.item_ids) for m in result] == [("tenda anti badai", ["TND-01", "TND-02"])]

    def test_frasa_yakin_berisi_dua_alat_berbeda_dipecah(self):
        matcher = FakeMatcher({
            "flysheet 3x3 hammock": [("FLY-01", 0.99)],
            "flysheet 3x3": [("FLY-01", 0.96)],
            "hammock": [("HMK-01", 0.98)],
        })
        result = extract_items("stok flysheet 3x3 hammock", CATALOG, matcher)

        assert [(m.raw_name, m.item_ids) for m in result] == [("flysheet 3x3", ["FLY-01"]), ("hammock", ["HMK-01"])]

    def test_potongan_alat_sama_tidak_dipecah(self):
        matcher = FakeMatcher({
            "sleeping bag polar": [("TDR-01", 0.99)],
            "sleeping bag": [("TDR-01", 0.95)],
            "polar": [("TDR-01", 0.93)],
        })
        result = extract_items("stok sleeping bag polar", CATALOG, matcher)

        assert [m.raw_name for m in result] == ["sleeping bag polar"]

    def test_yang_sudah_yakin_tidak_dipotong(self):
        matcher = FakeMatcher(
            {"tenda dome 4p": [("TND-01", 0.99)], "tenda": [("TND-02", 0.5)], "dome 4p": [("TND-01", 0.95)]}
        )
        result = extract_items("harga tenda dome 4p", CATALOG, matcher)
        assert [m.raw_name for m in result] == ["tenda dome 4p"]


class TestRangkaian:
    def run(self, question: str, function: AssistantFunction):
        matcher = FakeMatcher({"kompor": [("MSK-01", 0.95)]})
        return extract_args(question, function, ITEMS, TODAY, matcher)

    def test_cari_stok_alat_dan_tanggal(self):
        args = self.run("stok kompor besok", AssistantFunction.CARI_STOK)
        assert [m.item_ids for m in args.items] == [["MSK-01"]]
        assert (args.date_from, args.date_to) == (december(3), december(3))
        assert (args.order_code, args.customer_name) == (None, None)

    @pytest.mark.parametrize(
        ("question", "date_from", "date_to"),
        [
            ("kompor tgl 12 ready ga", december(12), december(12)),
            ("stok kompor tanggal 12 sampai 14", december(12), december(14)),
            ("stok kompor hari ini", None, None),
            ("stok kompor", None, None),
            ("stok kompor 25x25cm berapa", None, None),
            ("stok kompor 4 orang berapa", None, None),
        ],
    )
    def test_cari_stok_tanggal_hanya_bila_disebut(self, question, date_from, date_to):
        args = self.run(question, AssistantFunction.CARI_STOK)
        assert (args.date_from, args.date_to, args.date_unclear) == (date_from, date_to, False)

    def test_cari_stok_rentang_tak_jelas_ditandai(self):
        args = self.run("stok kompor sejak oktober", AssistantFunction.CARI_STOK)
        assert args.date_unclear is True

    def test_info_alat_tidak_membaca_tanggal(self):
        args = self.run("harga kompor besok", AssistantFunction.INFO_ALAT)
        assert (args.date_from, args.date_to, args.date_unclear) == (None, None, False)

    def test_rekap_tanpa_fokus(self):
        args = self.run("rekap besok", AssistantFunction.REKAP_HARIAN)
        assert (args.date_from, args.recap_focuses) == (december(3), [])

    def test_rekap_hanya_tanggal(self):
        args = self.run("rekap sejak oktober", AssistantFunction.REKAP_HARIAN)
        assert (args.date_unclear, args.items, args.order_code) == (True, [], None)

    def test_cari_pesanan_tiga_slot(self):
        args = self.run("pesanan Dika yg lagi di luar", AssistantFunction.CARI_PESANAN)
        assert (args.order_status, args.customer_name, args.order_code) == (OrderStatus.DIAMBIL, "Dika", None)
        assert args.items == []


class TestKondisiStok:
    def run(self, question: str):
        matcher = FakeMatcher({
            "tenda dome 4p": [("TND-01", 0.99)],
            "sleeping bag polar": [("TDR-01", 0.95)],
            "alat makan": [("MSK-03", 0.95)],
            "tenda": [("TND-01", 0.5), ("TND-02", 0.4)],
        })
        return extract_args(question, AssistantFunction.KONDISI_STOK, ITEMS, TODAY, matcher)

    @pytest.mark.parametrize(
        "question",
        ["ada alat yang rusak ga?", "ada barang yang kotor apa aja", "kondisi alat gimana", "kondisi stok", "yang dicuci"],
    )
    def test_tanpa_alat_disebut(self, question):
        assert self.run(question).items == []

    @pytest.mark.parametrize(
        ("question", "raw_name", "item_ids"),
        [
            ("tenda dome 4p ada yang diservis?", "tenda dome 4p", ["TND-01"]),
            ("kondisi alat tenda dome 4p", "tenda dome 4p", ["TND-01"]),
            ("sleeping bag polar yang kotor ada ga", "sleeping bag polar", ["TDR-01"]),
            ("alat makan ada yang rusak", "alat makan", ["MSK-03"]),
            ("tenda yang rusak", "tenda", ["TND-01", "TND-02"]),
        ],
    )
    def test_alat_disebut(self, question, raw_name, item_ids):
        args = self.run(question)

        assert [(m.raw_name, m.item_ids) for m in args.items] == [(raw_name, item_ids)]

    def test_alat_tak_dikenal_tanpa_kandidat_jadi_semua_alat(self):
        args = self.run("golok ada yang rusak")

        assert args.items == []
        assert args.stock_scope is not None and args.stock_scope.item_ids is None

    @pytest.mark.parametrize(
        ("question", "conditions"),
        [
            ("ada alat yang rusak ga?", [StockCondition.RUSAK]),
            ("tenda dome 4p ada yang diservis?", [StockCondition.DIPERBAIKI]),
            ("yang kotor atau dicuci", [StockCondition.KOTOR, StockCondition.DICUCI]),
            ("kondisi alat gimana", list(StockCondition)),
        ],
    )
    def test_kondisi(self, question, conditions):
        assert self.run(question).conditions == conditions

    def test_fungsi_lain_tidak_membaca_kondisi(self):
        args = extract_args("stok kompor rusak", AssistantFunction.CARI_STOK, ITEMS, TODAY, FakeMatcher())

        assert args.conditions == []

    @pytest.mark.parametrize(
        ("question", "text"),
        [
            ("kondisi alat gimana", ""),
            ("tenda dome 4p ada yang diservis?", "tenda dome 4p ada yang ?"),
            ("alat makan rusak", "alat makan"),
            ("Kondisi stok tenda dome 4p", "tenda dome 4p"),
        ],
    )
    def test_teks_alat(self, question, text):
        assert _condition_item_text(question) == text


class TestJenisSebutan:
    """H1: every item mention gets one kind, decided where mentions are made (`_match_segment`)."""

    SNAPSHOT = json.loads(Path("data/catalog/catalog_snapshot.json").read_text())["items"]

    @pytest.mark.parametrize(
        ("question", "raw_name", "jenis"),
        [
            ("alat ready ga", "alat", ItemKind.UMUM),
            ("ada berapa alat di toko ini", "alat toko", ItemKind.UMUM),  # S01, no false match to Alat Kukus
            ("barangnya apa saja", "barangnya", ItemKind.UMUM),
            ("semua alat ready?", "semua alat", ItemKind.UMUM),
            ("drone ada ga", "drone", ItemKind.TIDAK_DIKENAL),  # S11, S23
            ("stok sb ada?", "sb", ItemKind.KATALOG),
            ("kompor portable ada ga", "kompor portable", ItemKind.KATALOG),
        ],
    )
    def test_jenis(self, question, raw_name, jenis):
        (mention,) = extract_items(question, self.SNAPSHOT, get_ranker())
        assert (mention.raw_name, mention.jenis) == (raw_name, jenis)

    def test_kata_umum_tidak_membawa_id_cocok_palsu(self):
        (mention,) = extract_items("alat ready ga", self.SNAPSHOT, get_ranker())
        assert mention.item_ids == [] and mention.weak_candidates == []


class TestInvarianJenis:
    """`ItemMatch` keeps item ids if and only if the mention names catalog items."""

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"jenis": ItemKind.KATALOG, "item_ids": ["TND-01"]},
            {"jenis": ItemKind.UMUM},
            {"jenis": ItemKind.TIDAK_DIKENAL},
            {"jenis": ItemKind.TIDAK_DIKENAL, "weak_candidates": ["CAR-01"]},
        ],
    )
    def test_sah(self, kwargs):
        ItemMatch(raw_name="x", **kwargs)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"jenis": ItemKind.UMUM, "item_ids": ["MSK-08"]},  # a generic word carrying a false match
            {"jenis": ItemKind.TIDAK_DIKENAL, "item_ids": ["TND-01"]},
            {"jenis": ItemKind.KATALOG},  # a catalog mention without ids
            {},  # the kind is required
        ],
    )
    def test_ditolak(self, kwargs):
        with pytest.raises(ValidationError):
            ItemMatch(raw_name="x", **kwargs)


class TestCakupanStok:
    """All-items stock questions (S01-S05, S02a-S02c): the filter, the group, and the scope."""

    SNAPSHOT = json.loads(Path("data/catalog/catalog_snapshot.json").read_text())["items"]
    TODAY = date(2026, 12, 15)

    @pytest.mark.parametrize(
        ("question", "expected"),
        [
            ("barang yang hampir habis apa aja", StockFilter.MENIPIS),  # "hampir habis" is low, not out
            ("list barang dengan stok menipis", StockFilter.MENIPIS),
            ("barang habis stok?", StockFilter.HABIS),
            ("alat yang kosong apa saja", StockFilter.HABIS),
            ("stok alat yang tersedia hari ini apa saja?", StockFilter.TERSEDIA),
            ("ada berapa alat di toko ini?", StockFilter.SEMUA),
        ],
    )
    def test_saringan(self, question, expected):
        assert stock_filter(question) == expected

    def test_keluarga_nama_diawali_frasa(self):
        assert name_family("sleeping bag", self.SNAPSHOT) == ["TDR-01", "TDR-02"]
        assert name_family("", self.SNAPSHOT) == []
        assert name_family("drone", self.SNAPSHOT) == []

    def test_grup_kategori(self):
        label, ids = item_group("tenda", self.SNAPSHOT)
        assert label == "kategori Tenda"
        assert len(ids) == 7
        # "tenda" is in their names, but their category is another one
        names = {item["item_id"]: item["name"] for item in self.SNAPSHOT}
        assert not any("Lampu Lentera" in names[i] or "Flysheet" in names[i] for i in ids)

    def test_grup_bagian_kategori(self):
        label, ids = item_group("masak", self.SNAPSHOT)
        assert label == "kategori Masak & Makan"
        assert len(ids) == 11

    def test_grup_keluarga_nama_bukan_kategori(self):
        assert item_group("sleeping bag", self.SNAPSHOT) == ('"sleeping bag"', ["TDR-01", "TDR-02"])  # no mattress

    def test_bukan_grup(self):
        assert item_group("drone", self.SNAPSHOT) is None

    @pytest.mark.parametrize(
        ("question", "filter_", "group", "count"),
        [
            ("ada berapa alat di toko ini?", StockFilter.SEMUA, None, None),
            ("stok alat yang tersedia hari ini apa saja?", StockFilter.TERSEDIA, None, None),
            ("Barang apa saya yang habis stok", StockFilter.HABIS, None, None),
            ("barang habis stok?", StockFilter.HABIS, None, None),
            ("list barang dengan stok menipis", StockFilter.MENIPIS, None, None),
            ("tenda yang tersedia hari ini apa saja", StockFilter.TERSEDIA, "kategori Tenda", 7),
            ("stok alat masak yang tersedia hari ini apa saja", StockFilter.TERSEDIA, "kategori Masak & Makan", 11),
            ("sleeping bag yang tersedia hari ini apa saja", StockFilter.TERSEDIA, '"sleeping bag"', 2),
        ],
    )
    def test_cakupan(self, question, filter_, group, count):
        args = extract_args(question, AssistantFunction.CARI_STOK, [CatalogItem(**i) for i in self.SNAPSHOT],
                            self.TODAY, get_ranker())
        assert args.stock_scope is not None
        assert args.stock_scope.filter == filter_
        assert args.stock_scope.group == group
        assert (len(args.stock_scope.item_ids) if args.stock_scope.item_ids else None) == count
        assert args.items == []  # a false match ("alat masak" -> one item) is not answered

    @pytest.mark.parametrize("question", ["tenda ada?", "kompor portable ada ga", "drone ada ga", "stok sb ada?"])
    def test_pertanyaan_alat_biasa_tanpa_cakupan(self, question):
        args = extract_args(question, AssistantFunction.CARI_STOK, [CatalogItem(**i) for i in self.SNAPSHOT],
                            self.TODAY, get_ranker())
        assert args.stock_scope is None
        assert args.items

    def test_tanpa_sebutan_tanpa_cakupan(self):
        assert extract_stock_scope("ada?", [], self.SNAPSHOT) is None


class TestCakupanKondisi:
    """Condition questions over every item or one group (S06, S07): `extract_condition_scope`."""

    SNAPSHOT = json.loads(Path("data/catalog/catalog_snapshot.json").read_text())["items"]
    TODAY = date(2026, 12, 15)

    def args(self, question):
        return extract_args(question, AssistantFunction.KONDISI_STOK, [CatalogItem(**i) for i in self.SNAPSHOT],
                            self.TODAY, get_ranker())

    @pytest.mark.parametrize(
        "question",
        [
            "Barang apa saja yang sedang berstatus Cuci dan berapa jumlah unitnya?",  # S06
            "Alat apa saja yang sedang kotor, dicuci, rusak, atau diperbaiki sekarang?",  # S07
            "barang yang rusak apa aja dan jumlahnya berapa",
            "kondisi alat gimana",
        ],
    )
    def test_semua_alat(self, question):
        args = self.args(question)
        assert args.stock_scope == StockScope(filter=StockFilter.SEMUA)
        assert args.items == []

    def test_kondisi_tetap_terbaca(self):
        assert self.args("Barang apa saja yang sedang berstatus Cuci dan berapa jumlah unitnya?").conditions == [
            StockCondition.DICUCI
        ]

    @pytest.mark.parametrize(
        ("question", "group", "count"),
        [
            ("tenda apa aja yang rusak?", "kategori Tenda", 7),
            ("sleeping bag apa saja yang lagi dicuci", '"sleeping bag"', 2),
            ("alat masak apa aja yg kotor", "kategori Masak & Makan", 11),
        ],
    )
    def test_kelompok(self, question, group, count):
        args = self.args(question)
        assert args.stock_scope.group == group
        assert len(args.stock_scope.item_ids) == count
        assert args.stock_scope.filter == StockFilter.SEMUA
        assert args.items == []

    @pytest.mark.parametrize("question", ["kondisi carrier gimana", "tenda borneo ada yang rusak?"])
    def test_alat_disebut_tanpa_penanda_daftar_tetap_alat_itu(self, question):
        args = self.args(question)
        assert args.stock_scope is None
        assert args.items and all(m.item_ids for m in args.items)

    def test_sebutan_dengan_kandidat_lemah_tanpa_cakupan(self):
        weak = ItemMatch(raw_name="tendaa", jenis=ItemKind.TIDAK_DIKENAL, weak_candidates=["TND-01"])
        assert extract_condition_scope("tendaa yang rusak?", [weak], self.SNAPSHOT) is None

    def test_sebutan_tidak_dikenal_tanpa_kandidat_jadi_semua_alat(self):
        unknown = ItemMatch(raw_name="berstatus", jenis=ItemKind.TIDAK_DIKENAL)
        assert extract_condition_scope("apa saja yang berstatus cuci", [unknown], self.SNAPSHOT) == StockScope(
            filter=StockFilter.SEMUA
        )
