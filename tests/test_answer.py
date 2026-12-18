"""Tests for template answers (`app/services/answer.py`, ASST-09).

Inputs are built by hand from the shapes in `app/schemas/assistant_internal.py`, so no backend
is needed.
"""

import re
from datetime import UTC, date, datetime

import pytest

from app.schemas.assistant import AssistantFunction, Option
from app.schemas.assistant_internal import (
    Anomaly,
    AnomalyKind,
    CollateralStatus,
    CollateralType,
    ItemKind,
    ItemMatch,
    ItemStock,
    OrderLine,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapFocus,
    RecapResult,
    StockCondition,
    StockFilter,
    StockOnDate,
    StockResult,
    StockScope,
)
from app.schemas.extract import CatalogItem
from app.services.alternatives import Alternative, recommend_alternatives
from app.services.answer import (
    STOCK_MENU_HINT,
    ClarifyReason,
    alternative_rows,
    answer_alternatives,
    answer_anomalies,
    answer_briefing,
    answer_clarify,
    answer_error,
    answer_item_info,
    answer_orders,
    answer_orders_created,
    answer_recap,
    answer_rejected,
    answer_stock,
    answer_stock_all,
    answer_stock_condition,
    answer_stock_on_date,
    format_date,
    format_rupiah,
    is_running_low,
)

AS_OF = datetime(2026, 12, 5, 9, 15, tzinfo=UTC)
TODAY = date(2026, 12, 5)


def sentence_count(text: str) -> int:
    return len(re.findall(r"[.?!](?:\s|$)", text))


def stock(item_id="TND-03", name="Tenda 4 orang", ready=5, **kw) -> StockResult:
    base = {
        "disiapkan": 0, "disewa": 0, "kotor": 0, "dicuci": 0,
        "rusak": 0, "diperbaiki": 0, "total": ready,
    }
    base.update(kw)
    return StockResult(item_id=item_id, name=name, ready=ready, **base)


def mention(raw, *ids) -> ItemMatch:
    return ItemMatch(raw_name=raw, jenis=ItemKind.KATALOG if ids else ItemKind.TIDAK_DIKENAL, item_ids=list(ids))


def order(order_id="ORD-001", status=OrderStatus.DIAMBIL, name="Rani S.",
          pickup=date(2026, 12, 1), ret=date(2026, 12, 3), days_late=None, lines=None,
          ctype=None, cstatus=None) -> OrderResult:
    return OrderResult(
        order_id=order_id, status=status, customer_short=name, pickup_date=pickup,
        return_date=ret, days_late=days_late, lines=lines or [],
        collateral_type=ctype, collateral_status=cstatus,
    )



def on_date(item_id="TND-03", name="Tenda 4 orang", available=2, booked=3, first=date(2026, 12, 12), last=None):
    return StockOnDate(
        item_id=item_id, name=name, date_from=first, date_to=last or first,
        available=available, booked=booked, stock_now=available + booked,
    )


class TestStokTanggal:
    def test_satu_hari(self):
        s = {"TND-03": on_date()}
        text, card = answer_stock_on_date([mention("tenda 4", "TND-03")], s, AS_OF)
        assert text == "Tenda 4 orang: 2 unit tersedia 12 Des. Belum termasuk pesanan yang belum dikonfirmasi."
        assert card.function == AssistantFunction.CARI_STOK
        assert [(r.label, r.value) for r in card.rows] == [("Tenda 4 orang", "tersedia 2 · terpesan 3")]

    @pytest.mark.parametrize(
        ("first", "last", "label"),
        [
            (date(2026, 12, 12), date(2026, 12, 14), "sepanjang 12-14 Des"),
            (date(2026, 12, 30), date(2027, 1, 2), "sepanjang 30 Des - 2 Jan"),
        ],
    )
    def test_rentang_menyebut_sepanjang(self, first, last, label):
        s = {"TND-03": on_date(first=first, last=last)}
        text, _ = answer_stock_on_date([mention("tenda 4", "TND-03")], s, AS_OF)
        assert f"2 unit tersedia {label}." in text

    def test_catatan_hanya_sekali(self):
        s = {"A": on_date("A", "Alat A"), "B": on_date("B", "Alat B", available=0, booked=4)}
        text, card = answer_stock_on_date([mention("a", "A"), mention("b", "B")], s, AS_OF)
        assert text.count("Belum termasuk") == 1
        assert "Alat B: 0 unit tersedia 12 Des." in text
        assert len(card.rows) == 2

    def test_alat_tidak_ditemukan_tanpa_catatan(self):
        text, card = answer_stock_on_date([ItemMatch(raw_name="golok", jenis=ItemKind.TIDAK_DIKENAL)], {}, AS_OF)
        assert text == "Tidak ditemukan: golok."
        assert card.rows == []

    def test_lebih_dari_lima_alat_sebut_yang_belum_dicek(self):
        ids = [f"AKS-0{i}" for i in range(1, 8)]
        s = {i: on_date(i, f"Alat {i}") for i in ids}
        text, card = answer_stock_on_date([mention(f"alat{n}", i) for n, i in enumerate(ids, 1)], s, AS_OF)
        assert len(card.rows) == 5
        assert "Belum dicek: alat6 dan alat7." in text


class TestStok:
    def test_satu_alat_satu_kalimat(self):
        s = {"TND-03": stock(ready=5, kotor=2, dicuci=1, total=8)}
        answer, card = answer_stock([mention("tenda 4", "TND-03")], s, AS_OF)
        assert answer == "Tenda 4 orang: 5 unit ready."
        assert sentence_count(answer) == 1
        assert card.function == AssistantFunction.CARI_STOK
        assert card.as_of == AS_OF
        assert [(r.label, r.value) for r in card.rows] == [
            ("Tenda 4 orang", "ready 5 · kotor 2 · dicuci 1 · total 8")
        ]
        assert card.total_rows == 1 and card.truncated is False

    def test_lima_alat_lima_kalimat(self):
        ids = [f"AKS-0{i}" for i in range(1, 6)]
        s = {i: stock(i, f"Alat {i}", ready=n) for n, i in enumerate(ids)}
        answer, card = answer_stock([mention(i, i) for i in ids], s, AS_OF)
        assert sentence_count(answer) == 5
        assert len(card.rows) == 5
        assert card.total_rows == 5 and card.truncated is False
        assert "Belum dicek" not in answer

    def test_lebih_dari_lima_alat_sebut_yang_belum_dicek(self):
        ids = [f"AKS-0{i}" for i in range(1, 8)]
        s = {i: stock(i, f"Alat {i}") for i in ids}
        mentions = [mention(f"alat{n}", i) for n, i in enumerate(ids, start=1)]
        answer, card = answer_stock(mentions, s, AS_OF)
        assert len(card.rows) == 5
        assert answer.count("unit ready") == 5
        assert "Belum dicek: alat6 dan alat7." in answer
        assert "Alat AKS-06" not in answer and "Alat AKS-07" not in answer

    def test_alat_ambigu_tampilkan_semua_kandidat(self):
        s = {
            "TDR-01": stock("TDR-01", "Sleeping Bag Polar", ready=3),
            "TDR-02": stock("TDR-02", "Sleeping Bag Dacron", ready=8),
        }
        answer, card = answer_stock([mention("sb", "TDR-01", "TDR-02")], s, AS_OF)
        assert [r.label for r in card.rows] == ["Sleeping Bag Polar", "Sleeping Bag Dacron"]
        assert "Sleeping Bag Polar: 3 unit ready." in answer
        assert "Sleeping Bag Dacron: 8 unit ready." in answer

    def test_kandidat_dihitung_dalam_batas_lima(self):
        ids = ["A-1", "A-2", "A-3", "B-1", "B-2", "C-1"]
        s = {i: stock(i, f"Alat {i}") for i in ids}
        mentions = [mention("a", *ids[:3]), mention("b", *ids[3:5]), mention("c", ids[5])]
        answer, card = answer_stock(mentions, s, AS_OF)
        assert len(card.rows) == 5
        assert "Belum dicek: c." in answer

    def test_kondisi_nol_tidak_ditampilkan(self):
        s = {"TND-03": stock(ready=0, kotor=0, dicuci=0, rusak=0, diperbaiki=2, total=2)}
        _, card = answer_stock([mention("tenda", "TND-03")], s, AS_OF)
        value = card.rows[0].value
        assert value == "ready 0 · diperbaiki 2 · total 2"
        assert "kotor" not in value and "dicuci" not in value and "rusak" not in value

    def test_alat_tidak_ditemukan_disebut(self):
        s = {"TND-03": stock()}
        answer, card = answer_stock(
            [mention("tenda 4", "TND-03"), mention("hammock")], s, AS_OF
        )
        assert "Tidak ditemukan: hammock." in answer
        assert len(card.rows) == 1

    def test_alat_dobel_tidak_dihitung_dua_kali(self):
        s = {"TND-03": stock()}
        _, card = answer_stock([mention("tenda", "TND-03"), mention("tnd", "TND-03")], s, AS_OF)
        assert len(card.rows) == 1

    def test_data_stok_hilang_dianggap_belum_dicek(self):
        answer, card = answer_stock([mention("tenda", "TND-03")], {}, AS_OF)
        assert card.rows == []
        assert "Belum dicek: tenda." in answer


class TestStokMenipis:
    @pytest.mark.parametrize(
        ("ready", "total", "expected"),
        [
            (0, 10, False),  # habis is not menipis
            (1, 10, True),
            (2, 50, True),  # below three units
            (3, 30, True),  # exactly 10% of the total
            (3, 20, False),  # 15% and three units
            (4, 50, True),  # 8% of the total
            (5, 40, False),
            (2, 2, True),  # below three units even when every unit is ready
        ],
    )
    def test_batas_menipis(self, ready, total, expected):
        assert is_running_low(stock(ready=ready, total=total)) is expected


def scope(stock_filter=StockFilter.SEMUA, group=None, item_ids=None) -> StockScope:
    return StockScope(filter=stock_filter, group=group, item_ids=item_ids)


class TestStokSemua:
    """All-items stock answers (S01-S05): listed up to five items, counted above that."""

    def test_semua_alat_sampai_lima_disebut(self):
        stocks = [stock("A", "Tenda A", ready=4, total=10), stock("B", "Kompor B", ready=1, total=5)]
        text, card, hint = answer_stock_all(stocks, scope(), "hari ini", AS_OF)
        assert text == "Ada 2 jenis alat di toko, total 5 unit ready hari ini: Kompor B (1 unit), Tenda A (4 unit)."
        assert hint == ""
        assert [r.label for r in card.rows] == ["Kompor B", "Tenda A"]
        assert card.function == AssistantFunction.CARI_STOK

    def test_lebih_dari_lima_hanya_dihitung_dengan_petunjuk_menu(self):
        stocks = [stock(f"A-{i}", f"Alat {i}", ready=i + 1, total=20) for i in range(7)]
        text, card, hint = answer_stock_all(stocks, scope(StockFilter.TERSEDIA), "hari ini", AS_OF)
        assert text == "Ada 7 jenis alat yang tersedia hari ini, total 28 unit ready."
        assert hint == "Untuk melihat rincian lengkap, buka menu Stok Alat."
        assert len(card.rows) == 5 and card.total_rows == 7 and card.truncated is True

    def test_tepat_lima_masih_disebut(self):
        stocks = [stock(f"A-{i}", f"Alat {i}", ready=0, total=4) for i in range(5)]
        text, _, hint = answer_stock_all(stocks, scope(StockFilter.HABIS), "hari ini", AS_OF)
        assert text == "Ada 5 jenis alat yang habis hari ini: Alat 0, Alat 1, Alat 2, Alat 3, Alat 4."
        assert hint == ""

    def test_habis_tanpa_jumlah_unit(self):
        stocks = [stock("A", "Tenda A", ready=0, total=3), stock("B", "Kompor B", ready=2, total=5)]
        text, card, _ = answer_stock_all(stocks, scope(StockFilter.HABIS), "hari ini", AS_OF)
        assert text == "Ada 1 jenis alat yang habis hari ini: Tenda A."
        assert [r.label for r in card.rows] == ["Tenda A"]

    def test_tersedia_hanya_yang_ready(self):
        stocks = [stock("A", "Tenda A", ready=0, total=3), stock("B", "Kompor B", ready=2, total=5)]
        text, card, _ = answer_stock_all(stocks, scope(StockFilter.TERSEDIA), "hari ini", AS_OF)
        assert text == "Ada 1 jenis alat yang tersedia hari ini, total 2 unit ready: Kompor B (2 unit)."
        assert [r.label for r in card.rows] == ["Kompor B"]

    def test_menipis_menyebut_batasnya(self):
        stocks = [
            stock("A", "Tenda A", ready=0, total=3),
            stock("B", "Kompor B", ready=2, total=5),
            stock("C", "Matras C", ready=10, total=12),
        ]
        text, card, _ = answer_stock_all(stocks, scope(StockFilter.MENIPIS), "hari ini", AS_OF)
        assert text == (
            "Ada 1 jenis alat yang stoknya menipis hari ini "
            "(ready kurang dari 3 unit atau paling banyak 10% dari total): Kompor B (2 unit)."
        )
        assert [r.label for r in card.rows] == ["Kompor B"]

    @pytest.mark.parametrize(
        ("stock_filter", "expected"),
        [
            (StockFilter.HABIS, "Tidak ada alat yang habis hari ini."),
            (StockFilter.MENIPIS, "Tidak ada alat yang stoknya menipis hari ini."),
        ],
    )
    def test_tidak_ada_yang_cocok(self, stock_filter, expected):
        stocks = [stock("A", "Tenda A", ready=8, total=10)]
        text, card, hint = answer_stock_all(stocks, scope(stock_filter), "hari ini", AS_OF)
        assert text == expected
        assert card.rows == [] and hint == ""

    def test_kelompok_membatasi_alat_dan_menamai_subjek(self):
        stocks = [
            stock("TND-1", "Tenda A", ready=3, total=5),
            stock("TND-2", "Tenda B", ready=0, total=4),
            stock("KMP-1", "Kompor", ready=6, total=6),
        ]
        group = scope(StockFilter.TERSEDIA, group="kategori Tenda", item_ids=["TND-1", "TND-2"])
        text, card, _ = answer_stock_all(stocks, group, "12 Des", AS_OF)
        assert text == "Ada 1 jenis alat kategori Tenda yang tersedia 12 Des, total 3 unit ready: Tenda A (3 unit)."
        assert [r.label for r in card.rows] == ["Tenda A"]

    def test_kartu_urut_dari_yang_paling_sedikit(self):
        stocks = [stock("A", "A", ready=9, total=9), stock("B", "B", ready=0, total=2), stock("C", "C", ready=3, total=3)]
        _, card, _ = answer_stock_all(stocks, scope(), "hari ini", AS_OF)
        assert [r.label for r in card.rows] == ["B", "C", "A"]
        assert card.rows[0].value == "ready 0 · total 2"


class TestInfoAlat:
    def test_harga_dan_kapasitas(self):
        cat = {
            "TND-03": CatalogItem(
                item_id="TND-03", name="Tenda Borneo 4", category="Tenda",
                capacity="4-5 Orang", price_per_day=50000, price_3day=1250000 // 10,
            )
        }
        answer, card = answer_item_info([mention("tenda 4", "TND-03")], cat, AS_OF)
        assert answer == (
            "Tenda Borneo 4: Rp50.000 per hari, Rp125.000 untuk 3 hari, kapasitas 4-5 Orang."
        )
        assert card.function == AssistantFunction.INFO_ALAT
        assert card.rows[0].label == "Tenda Borneo 4"
        assert card.rows[0].value.endswith("Tenda")
        assert "Rp50.000 per hari" in card.rows[0].value

    def test_harga_kosong(self):
        cat = {"SPT-01": CatalogItem(item_id="SPT-01", name="Sepatu Hiking", category="Sepatu")}
        answer, card = answer_item_info([mention("sepatu", "SPT-01")], cat, AS_OF)
        assert answer == "Sepatu Hiking: harga belum tersedia."
        assert "Rp" not in answer and "Rp" not in card.rows[0].value

    def test_harga_sebagian_kosong(self):
        cat = {"AKS-05": CatalogItem(item_id="AKS-05", name="Powerbank", category="Aksesori",
                                     price_per_day=15000)}
        answer, _ = answer_item_info([mention("powerbank", "AKS-05")], cat, AS_OF)
        assert answer == "Powerbank: Rp15.000 per hari."

    def test_lebih_dari_lima_alat(self):
        cat = {f"X-{i}": CatalogItem(item_id=f"X-{i}", name=f"Alat {i}", category="K",
                                     price_per_day=1000) for i in range(1, 8)}
        mentions = [mention(f"x{i}", f"X-{i}") for i in range(1, 8)]
        answer, card = answer_item_info(mentions, cat, AS_OF)
        assert len(card.rows) == 5
        assert "Belum dicek: x6 dan x7." in answer


class TestRekap:
    def _recap(self, **kw) -> RecapResult:
        base = {
            "recap_date": TODAY, "total_disiapkan": 0, "total_diambil": 0,
            "total_dikembalikan": 0, "total_terlambat": 0,
        }
        base.update(kw)
        return RecapResult(**base)

    def test_total_dan_urutan_terlambat_dulu(self):
        late = order("ORD-L", days_late=2, name="Yoga P.")
        prep = order("ORD-P", OrderStatus.DISIAPKAN, name="Rani S.")
        picked = order("ORD-D", OrderStatus.DIAMBIL, name="Dewi A.")
        # the late order is also in `diambil`; it must appear once, first
        recap = self._recap(
            total_disiapkan=1, total_diambil=2, total_dikembalikan=0, total_terlambat=1,
            terlambat=[late], disiapkan=[prep], diambil=[picked, late],
        )
        answer, card = answer_recap(recap, AS_OF)
        assert answer.startswith(
            "Rekap hari ini: 1 pesanan perlu disiapkan, 2 sudah diambil, 0 dijadwalkan kembali."
        )
        assert answer.endswith(
            "PERINGATAN: 1 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert [r.label for r in card.rows] == [
            "Yoga P. · ORD-L", "Rani S. · ORD-P", "Dewi A. · ORD-D"
        ]
        assert "terlambat 2 hari" in card.rows[0].value
        assert card.function == AssistantFunction.REKAP_HARIAN

    def test_urutan_di_dalam_kelompok_dipertahankan(self):
        a, b = order("ORD-A", OrderStatus.DISIAPKAN), order("ORD-B", OrderStatus.DISIAPKAN)
        _, card = answer_recap(self._recap(total_disiapkan=2, disiapkan=[b, a]), AS_OF)
        assert [r.label.split(" · ")[1] for r in card.rows] == ["ORD-B", "ORD-A"]

    def test_lebih_dari_lima_baris_dipotong(self):
        orders = [order(f"ORD-{i:03d}", OrderStatus.DISIAPKAN) for i in range(12)]
        recap = self._recap(total_disiapkan=12, disiapkan=orders)
        answer, card = answer_recap(recap, AS_OF)
        assert len(card.rows) == 5
        assert card.total_rows == 12 and card.truncated is True
        assert "Menampilkan 5 dari 12 pesanan." in answer

    def test_rekap_kosong(self):
        answer, card = answer_recap(self._recap(), AS_OF)
        assert answer == "Tidak ada pesanan untuk hari ini."
        assert card.rows == [] and card.total_rows == 0 and card.truncated is False

    def test_tanggal_lain_memakai_tanggal_pendek(self):
        answer, _ = answer_recap(self._recap(recap_date=date(2026, 12, 3)), AS_OF)
        assert answer == "Tidak ada pesanan untuk 3 Des."

    def test_hari_ini_memakai_zona_wib(self):
        late_utc = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)  # 6 Dec 01:00 WIB
        answer, _ = answer_recap(self._recap(recap_date=date(2026, 12, 6)), late_utc)
        assert answer == "Tidak ada pesanan untuk hari ini."

    def test_tanpa_terlambat(self):
        recap = self._recap(total_diambil=1, diambil=[order()])
        answer, _ = answer_recap(recap, AS_OF)
        assert "Tidak ada pesanan yang terlambat." in answer
        assert "PERINGATAN" not in answer
        assert 2 <= sentence_count(answer) <= 3

    def test_peringatan_hanya_bila_ada_terlambat_hari_ini(self):
        late = order("ORD-L", days_late=3)
        answer, _ = answer_recap(self._recap(total_terlambat=2, terlambat=[late]), AS_OF)
        assert answer.endswith(
            "PERINGATAN: 2 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert "Tidak ada pesanan yang terlambat." not in answer

    def test_tanggal_lain_tanpa_kalimat_dan_baris_terlambat(self):
        late = order("ORD-L", days_late=1)
        prep = order("ORD-P", OrderStatus.DISIAPKAN)
        recap = self._recap(
            recap_date=date(2026, 12, 6), total_disiapkan=1, total_terlambat=1,
            terlambat=[late], disiapkan=[prep],
        )
        answer, card = answer_recap(recap, AS_OF)
        assert answer == (  # K1/K3: the group to prepare keeps its status
            "Rekap 6 Des: 1 pesanan perlu disiapkan, 0 sudah diambil, 0 dijadwalkan kembali. "
            "1 pesanan sudah disiapkan: Rani S."
        )
        assert [r.label for r in card.rows] == ["Rani S. · ORD-P"]

    def test_tanggal_lain_hanya_terlambat_dianggap_kosong(self):
        late = order("ORD-L", days_late=1)
        recap = self._recap(recap_date=date(2026, 12, 6), total_terlambat=1, terlambat=[late])
        answer, card = answer_recap(recap, AS_OF)
        assert answer == "Tidak ada pesanan untuk 6 Des."
        assert card.rows == []

    def test_pemotongan_menjaga_jumlah_penuh(self):
        late = [order(f"ORD-L{i}", days_late=1) for i in range(4)]
        prep = [order(f"ORD-P{i}", OrderStatus.DISIAPKAN) for i in range(4)]
        recap = self._recap(total_disiapkan=4, total_terlambat=4, terlambat=late, disiapkan=prep)
        answer, card = answer_recap(recap, AS_OF)
        assert "PERINGATAN: 4 pesanan terlambat dikembalikan" in answer
        assert "4 pesanan perlu disiapkan" in answer
        assert answer.endswith("Menampilkan 5 dari 8 pesanan.")
        assert card.total_rows == 8 and len(card.rows) == 5



class TestRekapFokus:
    LATE = order("ORD-L", days_late=2, name="Yoga P.")
    PREP = order("ORD-P", OrderStatus.DISIAPKAN, name="Rani S.")
    PICKED = order("ORD-D", OrderStatus.DIAMBIL, name="Dewi A.")
    BACK = order("ORD-K", OrderStatus.DIAMBIL, name="Ayu K.", ret=TODAY)

    def recap(self, **kw) -> RecapResult:
        base = {
            "recap_date": TODAY, "total_disiapkan": 1, "total_diambil": 1, "total_dikembalikan": 1,
            "total_terlambat": 1, "terlambat": [self.LATE], "disiapkan": [self.PREP],
            "diambil": [self.PICKED, self.LATE], "dikembalikan": [self.BACK],
        }
        base.update(kw)
        return RecapResult(**base)

    def ids(self, card) -> list[str]:
        return [row.label.split(" · ")[1] for row in card.rows]

    # several focuses (S31, agenda S32): one sentence per focus, late orders only counted once (A3)
    def test_ambil_dan_kembali(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.AMBIL, RecapFocus.KEMBALI])
        assert text == (
            "Pengambilan hari ini: 2 pesanan, 1 belum diambil dan 1 sudah diambil. "
            "1 pesanan sudah disiapkan: Rani S. "
            "Dijadwalkan kembali hari ini: 1 pesanan (Ayu K.). "
            "PERINGATAN: 1 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert self.ids(card) == ["ORD-P", "ORD-D", "ORD-K"]  # the late order is counted, not listed

    def test_agenda_disiapkan_dan_kembali(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.DISIAPKAN, RecapFocus.KEMBALI])
        assert text.startswith(
            "Perlu disiapkan hari ini: 1 pesanan. 1 pesanan sudah disiapkan: Rani S. "
            "Dijadwalkan kembali hari ini: 1 pesanan (Ayu K.)."
        )
        assert text.count("PERINGATAN") == 1
        assert self.ids(card) == ["ORD-P", "ORD-K"]

    def test_beberapa_fokus_tanpa_terlambat_tanpa_peringatan(self):
        text, _ = answer_recap(self.recap(total_terlambat=0, terlambat=[], diambil=[self.PICKED]), AS_OF,
                               [RecapFocus.AMBIL, RecapFocus.KEMBALI])
        assert "PERINGATAN" not in text

    def test_beberapa_fokus_bukan_hari_ini_tanpa_peringatan(self):
        text, _ = answer_recap(self.recap(recap_date=date(2026, 12, 6)), AS_OF, [RecapFocus.AMBIL, RecapFocus.KEMBALI])
        assert "PERINGATAN" not in text

    def test_satu_fokus_dalam_list_sama_dengan_sebelumnya(self):
        assert answer_recap(self.recap(), AS_OF, [RecapFocus.KEMBALI])[0].startswith("Dijadwalkan kembali hari ini")
        assert answer_recap(self.recap(), AS_OF, [])[0] == answer_recap(self.recap(), AS_OF)[0]

    def test_terlambat(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.TERLAMBAT])
        assert text == "Terlambat dikembalikan per hari ini: 1 pesanan."
        assert self.ids(card) == ["ORD-L"]

    def test_ambil_memakai_disiapkan_dan_diambil(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.AMBIL])
        assert text == (
            "Pengambilan hari ini: 2 pesanan, 1 belum diambil dan 1 sudah diambil. "
            "1 pesanan sudah disiapkan: Rani S."
        )
        assert self.ids(card) == ["ORD-P", "ORD-D", "ORD-L"]

    def test_kembali(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.KEMBALI])
        assert text == (
            "Dijadwalkan kembali hari ini: 1 pesanan. "
            "PERINGATAN: 1 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert self.ids(card) == ["ORD-K", "ORD-L"]

    def test_kembali_tanpa_terlambat_tanpa_peringatan(self):
        text, card = answer_recap(self.recap(total_terlambat=0, terlambat=[]), AS_OF, [RecapFocus.KEMBALI])
        assert text == "Dijadwalkan kembali hari ini: 1 pesanan."
        assert self.ids(card) == ["ORD-K"]

    def test_kembali_kosong_tetap_ada_peringatan(self):
        recap = self.recap(total_dikembalikan=0, dikembalikan=[])
        text, card = answer_recap(recap, AS_OF, [RecapFocus.KEMBALI])
        assert text == (
            "Tidak ada pesanan yang dijadwalkan kembali hari ini. "
            "PERINGATAN: 1 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert self.ids(card) == ["ORD-L"]

    def test_kembali_pesanan_jatuh_tempo_dulu_baru_terlambat(self):
        due = [order(f"ORD-D{i}", ret=TODAY) for i in range(2)]
        late = [order(f"ORD-L{i}", days_late=1) for i in range(2)]
        recap = self.recap(total_dikembalikan=2, dikembalikan=due, total_terlambat=2, terlambat=late)
        _, card = answer_recap(recap, AS_OF, [RecapFocus.KEMBALI])
        assert self.ids(card) == ["ORD-D0", "ORD-D1", "ORD-L0", "ORD-L1"]

    def test_kembali_dipotong_jumlah_kalimat_tetap_penuh(self):
        due = [order(f"ORD-D{i}", ret=TODAY) for i in range(4)]
        late = [order(f"ORD-L{i}", days_late=1) for i in range(3)]
        recap = self.recap(total_dikembalikan=4, dikembalikan=due, total_terlambat=3, terlambat=late)
        text, card = answer_recap(recap, AS_OF, [RecapFocus.KEMBALI])
        assert text.startswith("Dijadwalkan kembali hari ini: 4 pesanan. PERINGATAN: 3 pesanan terlambat")
        assert text.endswith("Menampilkan 5 dari 7 pesanan.")
        assert self.ids(card) == ["ORD-D0", "ORD-D1", "ORD-D2", "ORD-D3", "ORD-L0"]
        assert card.total_rows == 7 and card.truncated is True

    def test_disiapkan(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.DISIAPKAN])
        assert text == "Perlu disiapkan hari ini: 1 pesanan. 1 pesanan sudah disiapkan: Rani S."
        assert self.ids(card) == ["ORD-P"]

    @pytest.mark.parametrize(
        ("focus", "expected"),
        [
            (RecapFocus.TERLAMBAT, "Tidak ada pesanan terlambat per hari ini."),
            (RecapFocus.AMBIL, "Tidak ada pengambilan untuk hari ini."),
            (RecapFocus.KEMBALI, "Tidak ada pesanan yang dijadwalkan kembali hari ini."),
            (RecapFocus.DISIAPKAN, "Tidak ada pesanan yang perlu disiapkan hari ini."),
        ],
    )
    def test_kelompok_kosong(self, focus, expected):
        empty = RecapResult(recap_date=TODAY, total_disiapkan=0, total_diambil=0, total_dikembalikan=0, total_terlambat=0)
        text, card = answer_recap(empty, AS_OF, [focus])
        assert text == expected
        assert card.rows == []

    def test_kelompok_lain_kosong_tidak_masuk(self):
        text, card = answer_recap(self.recap(total_terlambat=0, terlambat=[]), AS_OF, [RecapFocus.TERLAMBAT])
        assert text == "Tidak ada pesanan terlambat per hari ini."
        assert card.rows == []

    def test_tanggal_lain(self):
        text, card = answer_recap(self.recap(recap_date=date(2026, 12, 6)), AS_OF, [RecapFocus.KEMBALI])
        assert text == "Dijadwalkan kembali 6 Des: 1 pesanan."
        assert "PERINGATAN" not in text
        assert self.ids(card) == ["ORD-K"]

    def test_terlambat_tanggal_lain_tidak_berubah(self):
        text, card = answer_recap(self.recap(recap_date=date(2026, 12, 6)), AS_OF, [RecapFocus.TERLAMBAT])
        assert text == "Terlambat dikembalikan per 6 Des: 1 pesanan."
        assert self.ids(card) == ["ORD-L"]

    def test_lebih_dari_lima_dipotong(self):
        many = [order(f"ORD-{i:03d}", days_late=1) for i in range(7)]
        text, card = answer_recap(self.recap(total_terlambat=7, terlambat=many), AS_OF, [RecapFocus.TERLAMBAT])
        assert len(card.rows) == 5 and card.truncated is True
        assert text.endswith("Menampilkan 5 dari 7 pesanan.")

    def test_tanpa_fokus_tetap_semua_kelompok(self):
        text, card = answer_recap(self.recap(), AS_OF)
        assert text == (  # K1/K3: the group to prepare keeps its status
            "Rekap hari ini: 1 pesanan perlu disiapkan, 1 sudah diambil, 1 dijadwalkan kembali. "
            "1 pesanan sudah disiapkan: Rani S. "
            "PERINGATAN: 1 pesanan terlambat dikembalikan, segera hubungi pelanggannya."
        )
        assert self.ids(card) == ["ORD-L", "ORD-P", "ORD-D", "ORD-K"]

    def test_tanpa_fokus_tanggal_lain_tanpa_baris_terlambat(self):
        # `diambil` without the late order, so only the `terlambat` group could add ORD-L
        recap = self.recap(recap_date=date(2026, 12, 6), diambil=[self.PICKED])
        text, card = answer_recap(recap, AS_OF)
        assert text == (  # K1/K3: the group to prepare keeps its status
            "Rekap 6 Des: 1 pesanan perlu disiapkan, 1 sudah diambil, 1 dijadwalkan kembali. "
            "1 pesanan sudah disiapkan: Rani S."
        )
        assert self.ids(card) == ["ORD-P", "ORD-D", "ORD-K"]

class TestRekapDiajukan:
    """K1/K3 revised: the group to prepare keeps the status; DIAJUKAN orders are "telah diajukan dan
    perlu disiapkan", DISIAPKAN ones "sudah disiapkan"."""

    SUBMITTED = order("ORD-A", OrderStatus.DIAJUKAN, name="Pria S.", pickup=TODAY)
    PREPARED = order("ORD-P", OrderStatus.DISIAPKAN, name="Rudi H.", pickup=TODAY)
    BACK = order("ORD-K", OrderStatus.DIAMBIL, name="Siti R.", ret=TODAY)

    def recap(self, **kw) -> RecapResult:
        base = {
            "recap_date": TODAY, "total_disiapkan": 2, "total_diambil": 0, "total_dikembalikan": 1,
            "total_terlambat": 0, "disiapkan": [self.SUBMITTED, self.PREPARED], "dikembalikan": [self.BACK],
        }
        base.update(kw)
        return RecapResult(**base)

    def test_ambil_dua_kelompok_berstatus(self):
        text, _ = answer_recap(self.recap(), AS_OF, [RecapFocus.AMBIL])
        assert text == (
            "Pengambilan hari ini: 2 pesanan, 2 belum diambil dan 0 sudah diambil. "
            "1 pesanan telah diajukan dan perlu disiapkan: Pria S. "
            "1 pesanan sudah disiapkan: Rudi H."
        )

    def test_disiapkan_dua_kelompok_berstatus(self):
        text, _ = answer_recap(self.recap(), AS_OF, [RecapFocus.DISIAPKAN])
        assert text == (
            "Perlu disiapkan hari ini: 2 pesanan. "
            "1 pesanan telah diajukan dan perlu disiapkan: Pria S. "
            "1 pesanan sudah disiapkan: Rudi H."
        )

    def test_hanya_diajukan(self):
        text, _ = answer_recap(self.recap(total_disiapkan=1, disiapkan=[self.SUBMITTED]), AS_OF, [RecapFocus.AMBIL])
        assert text.endswith("1 pesanan telah diajukan dan perlu disiapkan: Pria S.")
        assert "sudah disiapkan" not in text

    def test_ambil_dan_kembali_menyebut_nama(self):
        text, card = answer_recap(self.recap(), AS_OF, [RecapFocus.AMBIL, RecapFocus.KEMBALI])
        assert text == (
            "Pengambilan hari ini: 2 pesanan, 2 belum diambil dan 0 sudah diambil. "
            "1 pesanan telah diajukan dan perlu disiapkan: Pria S. "
            "1 pesanan sudah disiapkan: Rudi H. "
            "Dijadwalkan kembali hari ini: 1 pesanan (Siti R.)."
        )
        assert [row.label for row in card.rows] == ["Pria S. · ORD-A", "Rudi H. · ORD-P", "Siti R. · ORD-K"]

    def test_agenda(self):
        text, _ = answer_recap(self.recap(), AS_OF, [RecapFocus.DISIAPKAN, RecapFocus.KEMBALI])
        assert text == (
            "Perlu disiapkan hari ini: 2 pesanan. "
            "1 pesanan telah diajukan dan perlu disiapkan: Pria S. "
            "1 pesanan sudah disiapkan: Rudi H. "
            "Dijadwalkan kembali hari ini: 1 pesanan (Siti R.)."
        )

    def test_lebih_dari_lima_hanya_dihitung(self):
        many = [order(f"ORD-A{i}", OrderStatus.DIAJUKAN, name=f"Nama{i} X.", pickup=TODAY) for i in range(6)]
        text, _ = answer_recap(self.recap(total_disiapkan=6, disiapkan=many), AS_OF, [RecapFocus.DISIAPKAN])
        assert "6 pesanan telah diajukan dan perlu disiapkan." in text
        assert "Nama0" not in text

    def test_kembali_lebih_dari_lima_tanpa_nama(self):
        due = [order(f"ORD-K{i}", name=f"Nama{i} X.", ret=TODAY) for i in range(6)]
        recap = self.recap(total_dikembalikan=6, dikembalikan=due)
        text, _ = answer_recap(recap, AS_OF, [RecapFocus.AMBIL, RecapFocus.KEMBALI])
        assert "Dijadwalkan kembali hari ini: 6 pesanan." in text

    def test_kembali_satu_fokus_tidak_berubah(self):
        text, _ = answer_recap(self.recap(), AS_OF, [RecapFocus.KEMBALI])
        assert text == "Dijadwalkan kembali hari ini: 1 pesanan."

    def test_rekap_tanpa_fokus_juga_berstatus(self):
        text, _ = answer_recap(self.recap(), AS_OF)
        assert text == (
            "Rekap hari ini: 2 pesanan perlu disiapkan, 0 sudah diambil, 1 dijadwalkan kembali. "
            "1 pesanan telah diajukan dan perlu disiapkan: Pria S. "
            "1 pesanan sudah disiapkan: Rudi H. "
            "Tidak ada pesanan yang terlambat."
        )

    def test_rekap_tanpa_fokus_lebih_dari_lima_hanya_dihitung(self):
        many = [order(f"ORD-A{i}", OrderStatus.DIAJUKAN, name=f"Nama{i} X.", pickup=TODAY) for i in range(6)]
        text, _ = answer_recap(self.recap(total_disiapkan=6, disiapkan=many, total_terlambat=1,
                                          terlambat=[order("ORD-L", days_late=1)]), AS_OF)
        assert text.startswith(
            "Rekap hari ini: 6 pesanan perlu disiapkan, 0 sudah diambil, 1 dijadwalkan kembali. "
            "6 pesanan telah diajukan dan perlu disiapkan. PERINGATAN: 1 pesanan terlambat"
        )
        assert "Nama0" not in text


class TestPesananMasuk:
    """K5: orders created on the recap date."""

    def test_menyebut_nama(self):
        orders = [order("ORD-1", OrderStatus.DIAJUKAN, name="Rudi H."), order("ORD-2", OrderStatus.DISIAPKAN, name="Rafi A.")]
        text, card = answer_orders_created(orders, TODAY, AS_OF)
        assert text == "2 pesanan masuk hari ini: Rudi H. (diajukan), Rafi A. (disiapkan)."
        assert [row.label for row in card.rows] == ["Rudi H. · ORD-1", "Rafi A. · ORD-2"]
        assert card.function == AssistantFunction.REKAP_HARIAN

    def test_kosong(self):
        text, card = answer_orders_created([], TODAY, AS_OF)
        assert text == "Tidak ada pesanan yang masuk hari ini."
        assert card.rows == []

    def test_tanggal_lain(self):
        text, _ = answer_orders_created([order(name="Rani S.")], date(2026, 12, 4), AS_OF)
        assert text == "1 pesanan masuk 4 Des: Rani S. (sudah diambil)."

    def test_lebih_dari_lima_hanya_dihitung(self):
        many = [order(f"ORD-{i}", name=f"Nama{i} X.") for i in range(7)]
        text, card = answer_orders_created(many, TODAY, AS_OF)
        assert text == "7 pesanan masuk hari ini. Menampilkan 5 dari 7 pesanan."
        assert card.truncated is True and card.total_rows == 7


class TestPesanan:
    def test_kode_pesanan_dengan_jaminan(self):
        o = order(
            "ORD-123", OrderStatus.DIAMBIL, "Rani S.",
            lines=[OrderLine(item_name="Tenda 4 orang", quantity=2),
                   OrderLine(item_name="Sleeping Bag", quantity=1)],
            ctype=CollateralType.KTP, cstatus=CollateralStatus.DITAHAN,
        )
        answer, card = answer_orders(OrderSearchResult(orders=[o], total=1), AS_OF)
        assert "ORD-123" in answer and "Rani S." in answer
        assert "sudah diambil" in answer
        assert "ambil 1 Des" in answer and "kembali 3 Des" in answer
        assert "Jaminan KTP ditahan." in answer
        assert [(r.label, r.value) for r in card.rows] == [
            ("Jaminan", "KTP ditahan"),
            ("Tenda 4 orang", "2 unit"),
            ("Sleeping Bag", "1 unit"),
        ]
        assert card.function == AssistantFunction.CARI_PESANAN
        assert 2 <= sentence_count(answer) <= 3

    def test_jaminan_kartu_pelajar_dikembalikan(self):
        o = order(ctype=CollateralType.KARTU_PELAJAR, cstatus=CollateralStatus.DIKEMBALIKAN)
        answer, _ = answer_orders(OrderSearchResult(orders=[o], total=1), AS_OF)
        assert "Jaminan kartu pelajar sudah dikembalikan." in answer

    def test_tanpa_jaminan_tercatat(self):
        answer, card = answer_orders(OrderSearchResult(orders=[order()], total=1), AS_OF)
        assert "Jaminan belum tercatat." in answer
        assert card.rows[0].value == "belum tercatat"

    def test_pesanan_terlambat_disebut(self):
        o = order(days_late=3)
        answer, _ = answer_orders(OrderSearchResult(orders=[o], total=1), AS_OF)
        assert "terlambat 3 hari" in answer

    def test_jaminan_tidak_terpotong_saat_barang_banyak(self):
        lines = [OrderLine(item_name=f"Alat {i}", quantity=1) for i in range(7)]
        o = order(lines=lines, ctype=CollateralType.SIM, cstatus=CollateralStatus.DITAHAN)
        _, card = answer_orders(OrderSearchResult(orders=[o], total=1), AS_OF)
        assert card.rows[0].label == "Jaminan"
        assert len(card.rows) == 5
        assert card.total_rows == 8 and card.truncated is True

    def test_hasil_kosong(self):
        answer, card = answer_orders(OrderSearchResult(orders=[], total=0), AS_OF)
        assert answer == "Tidak ada pesanan yang cocok."
        assert card.rows == [] and card.truncated is False

    def test_banyak_pesanan_urutan_dipertahankan(self):
        orders = [
            order("ORD-B", days_late=1),
            order("ORD-A"),
            order("ORD-C", OrderStatus.DIKEMBALIKAN),
        ]
        answer, card = answer_orders(OrderSearchResult(orders=orders, total=3), AS_OF)
        assert answer.startswith("Ditemukan 3 pesanan.")
        assert [r.label.split(" · ")[1] for r in card.rows] == ["ORD-B", "ORD-A", "ORD-C"]
        assert card.truncated is False

    def test_banyak_pesanan_dipotong(self):
        orders = [order(f"ORD-{i}") for i in range(5)]
        answer, card = answer_orders(OrderSearchResult(orders=orders, total=9), AS_OF)
        assert "Menampilkan 5 dari 9 pesanan." in answer
        assert card.total_rows == 9 and card.truncated is True

    def test_active_only_menyebut_riwayat_tidak_ditampilkan(self):
        orders = [order(f"ORD-{i}") for i in range(5)]
        result = OrderSearchResult(orders=orders, total=8, active_only=True)
        answer, card = answer_orders(result, AS_OF)
        assert "8 pesanan aktif" in answer
        assert "Riwayat tidak ditampilkan; tulis nama yang lebih lengkap." in answer
        assert card.total_rows == 8 and card.truncated is True

    def test_active_only_satu_pesanan(self):
        result = OrderSearchResult(orders=[order()], total=1, active_only=True)
        answer, _ = answer_orders(result, AS_OF)
        assert "Riwayat tidak ditampilkan" in answer

    def test_active_only_hasil_kosong(self):
        answer, _ = answer_orders(OrderSearchResult(orders=[], total=0, active_only=True), AS_OF)
        assert "Tidak ada pesanan aktif yang cocok." in answer
        assert "tulis nama yang lebih lengkap" in answer

    def test_tanpa_active_only_tidak_ada_catatan_riwayat(self):
        result = OrderSearchResult(orders=[order(), order("ORD-2")], total=2)
        answer, _ = answer_orders(result, AS_OF)
        assert "Riwayat" not in answer and "aktif" not in answer

    def test_nama_pelanggan_hanya_bentuk_pendek(self):
        result = OrderSearchResult(orders=[order(name="Rani S.")], total=1)
        answer, card = answer_orders(result, AS_OF)
        assert "Rani S." in answer
        assert all(not r.label.startswith("Rani Sulistyo") for r in card.rows)


class TestStatusLain:
    def test_clarify_rejected_error_satu_kalimat(self):
        opts = [Option(label="Tenda", query="stok tenda")]
        texts = [answer_clarify(r, opts) for r in ClarifyReason]
        texts += [answer_clarify(r) for r in ClarifyReason]
        texts += [answer_rejected(), answer_rejected(write_command=True), answer_error()]
        for text in texts:
            assert sentence_count(text) == 1, text
            assert "\n" not in text

    def test_alasan_clarify_kalimat_berbeda(self):
        texts = {answer_clarify(r) for r in ClarifyReason}
        assert len(texts) == len(ClarifyReason)

    def test_clarify_dengan_dan_tanpa_tombol(self):
        opts = [Option(label="Tenda 4", query="stok tenda 4")]
        with_opts = answer_clarify(ClarifyReason.ALAT_TIDAK_DITEMUKAN, opts)
        without = answer_clarify(ClarifyReason.ALAT_TIDAK_DITEMUKAN)
        assert with_opts != without
        assert "salah satu" in with_opts
        assert "tulis" in without

    def test_clarify_alat_kosong_dan_bahasa(self):
        assert answer_clarify(ClarifyReason.ALAT_KOSONG) == "Alat apa yang ingin dicek?"
        assert "bahasa Indonesia" in answer_clarify(ClarifyReason.BUKAN_BAHASA_INDONESIA)

    def test_rejected_perintah_tulis(self):
        assert "hanya membaca" in answer_rejected(write_command=True)
        assert "di luar kemampuan" in answer_rejected()

    def test_error(self):
        assert answer_error() == "Data belum bisa diambil, coba lagi."


class TestFormat:
    def test_format_rupiah(self):
        assert format_rupiah(50000) == "Rp50.000"
        assert format_rupiah(1250000) == "Rp1.250.000"
        assert format_rupiah(0) == "Rp0"
        assert format_rupiah(500) == "Rp500"

    def test_format_tanggal(self):
        assert format_date(date(2026, 12, 5)) == "5 Des"

    @pytest.mark.parametrize(
        ("month", "label"),
        [(1, "Jan"), (2, "Feb"), (3, "Mar"), (4, "Apr"), (5, "Mei"), (6, "Jun"),
         (7, "Jul"), (8, "Agu"), (9, "Sep"), (10, "Okt"), (11, "Nov"), (12, "Des")],
    )
    def test_singkatan_bulan(self, month, label):
        assert format_date(date(2026, month, 15)) == f"15 {label}"


def anomaly(kind=AnomalyKind.LATE_RETURN, label="ORD-001", detail="terlambat 2 hari", severity=3) -> Anomaly:
    return Anomaly(kind=kind, label=label, detail=detail, severity=severity)


class TestAnomali:
    FUNCTION = AssistantFunction.DAFTAR_ANOMALI

    def test_kosong_jawaban_sah(self):
        answer, card = answer_anomalies([], AS_OF, self.FUNCTION)

        assert answer == "Tidak ada yang perlu dicek hari ini."
        assert (card.rows, card.total_rows, card.truncated) == ([], 0, False)
        assert card.function == self.FUNCTION and card.as_of == AS_OF

    def test_satu_anomali(self):
        answer, card = answer_anomalies([anomaly()], AS_OF, self.FUNCTION)

        assert answer == "Ada 1 hal yang perlu dicek: 1 terlambat kembali."
        assert [(r.label, r.value) for r in card.rows] == [("ORD-001", "terlambat 2 hari")]
        assert (card.total_rows, card.truncated) == (1, False)

    def test_hitungan_per_jenis_urutan_enum(self):
        found = [
            anomaly(AnomalyKind.NOT_PREPARED, "ORD-5", "ambil hari ini, belum disiapkan", 2),
            anomaly(AnomalyKind.INCONSISTENT_STOCK, "Tenda", "x", 3),
            anomaly(AnomalyKind.LATE_RETURN, "ORD-1"),
            anomaly(AnomalyKind.LATE_RETURN, "ORD-2"),
            anomaly(AnomalyKind.NOT_PICKED_UP, "ORD-3", "sudah disiapkan, belum diambil 2 hari", 2),
        ]

        answer, card = answer_anomalies(found, AS_OF, self.FUNCTION)

        assert answer == (
            "Ada 5 hal yang perlu dicek: 2 terlambat kembali, 1 belum diambil, "
            "1 belum disiapkan, 1 stok tidak konsisten."
        )
        assert [r.label for r in card.rows] == ["ORD-5", "Tenda", "ORD-1", "ORD-2", "ORD-3"]

    def test_jenis_tanpa_anomali_tidak_disebut(self):
        answer, _ = answer_anomalies(
            [anomaly(AnomalyKind.NOT_PICKED_UP, "ORD-3", "sudah disiapkan, belum diambil 2 hari", 2)], AS_OF, self.FUNCTION
        )

        assert "terlambat" not in answer and "stok" not in answer

    def test_lima_teratas_lalu_dipotong(self):
        found = [anomaly(label=f"ORD-{n}") for n in range(7)]

        answer, card = answer_anomalies(found, AS_OF, self.FUNCTION)

        assert answer == "Ada 7 hal yang perlu dicek: 7 terlambat kembali. Menampilkan 5 dari 7 hal."
        assert [r.label for r in card.rows] == [f"ORD-{n}" for n in range(5)]
        assert (card.total_rows, card.truncated) == (7, True)

    def test_tepat_lima_tidak_dipotong(self):
        answer, card = answer_anomalies([anomaly(label=f"ORD-{n}") for n in range(5)], AS_OF, self.FUNCTION)

        assert "Menampilkan" not in answer
        assert (card.total_rows, card.truncated) == (5, False)


class TestBriefing:
    LATE = order("ORD-L", days_late=2, name="Yoga P.")
    PREP = order("ORD-P", OrderStatus.DISIAPKAN, name="Rani S.")
    PICKED = order("ORD-D", OrderStatus.DIAMBIL, name="Dewi A.")

    def recap(self, **kw) -> RecapResult:
        base = {
            "recap_date": TODAY, "total_disiapkan": 1, "total_diambil": 2, "total_dikembalikan": 0,
            "total_terlambat": 1, "terlambat": [self.LATE], "disiapkan": [self.PREP],
            "diambil": [self.PICKED, self.LATE],
        }
        base.update(kw)
        return RecapResult(**base)

    def empty_recap(self) -> RecapResult:
        return RecapResult(
            recap_date=TODAY, total_disiapkan=0, total_diambil=0, total_dikembalikan=0, total_terlambat=0
        )

    def test_rekap_lalu_anomali_dalam_satu_jawaban(self):
        found = [anomaly(label="ORD-L", detail="terlambat 2 hari")]

        text, card = answer_briefing(self.recap(), found, AS_OF)

        assert text == (
            "Rekap hari ini: 1 pesanan perlu disiapkan, 2 sudah diambil, 0 dijadwalkan kembali. "
            "Ada 1 hal yang perlu dicek: 1 terlambat kembali."
        )
        assert card.function == AssistantFunction.BRIEFING and card.as_of == AS_OF

    def test_kartu_anomali_dulu_lalu_pesanan_rekap_tanpa_duplikat(self):
        found = [anomaly(label="ORD-L", detail="terlambat 2 hari")]

        _, card = answer_briefing(self.recap(), found, AS_OF)

        assert [(r.label, r.value) for r in card.rows] == [
            ("ORD-L", "terlambat 2 hari"),
            ("Rani S. · ORD-P", "disiapkan · ambil 1 Des"),
            ("Dewi A. · ORD-D", "sudah diambil · kembali 3 Des"),
        ]
        assert (card.total_rows, card.truncated) == (3, False)

    def test_pesanan_terlambat_di_luar_anomali_tetap_tampil(self):
        _, card = answer_briefing(self.recap(), [], AS_OF)

        assert card.rows[0].label == "Yoga P. · ORD-L"

    def test_tanpa_anomali_kalimat_kosong_dan_rekap_tetap(self):
        text, card = answer_briefing(self.recap(), [], AS_OF)

        assert text.endswith(" Tidak ada yang perlu dicek hari ini.")
        assert text.startswith("Rekap hari ini: 1 pesanan perlu disiapkan")
        assert len(card.rows) == 3

    def test_tanpa_pesanan_dan_tanpa_anomali(self):
        text, card = answer_briefing(self.empty_recap(), [], AS_OF)

        assert text == "Tidak ada pesanan untuk hari ini. Tidak ada yang perlu dicek hari ini."
        assert (card.rows, card.total_rows, card.truncated) == ([], 0, False)

    def test_tanpa_pesanan_dengan_anomali_stok(self):
        found = [anomaly(AnomalyKind.INCONSISTENT_STOCK, "Tenda", "unit dalam kondisi khusus 7, melebihi total 4")]

        text, card = answer_briefing(self.empty_recap(), found, AS_OF)

        assert text == (
            "Tidak ada pesanan untuk hari ini. Ada 1 hal yang perlu dicek: 1 stok tidak konsisten."
        )
        assert [r.label for r in card.rows] == ["Tenda"]

    def test_kalimat_terlambat_rekap_tidak_diulang(self):
        text, _ = answer_briefing(self.recap(), [anomaly(label="ORD-L")], AS_OF)

        assert "PERINGATAN" not in text and "Tidak ada pesanan yang terlambat" not in text

    def test_lima_baris_teratas_anomali_dulu_lalu_dipotong(self):
        found = [anomaly(label=f"ORD-{n}") for n in range(4)]

        text, card = answer_briefing(self.recap(), found, AS_OF)

        assert [r.label for r in card.rows] == ["ORD-0", "ORD-1", "ORD-2", "ORD-3", "Yoga P. · ORD-L"]
        assert (card.total_rows, card.truncated) == (7, True)
        assert text.endswith("Menampilkan 5 dari 7 baris.")

    def test_anomali_melebihi_lima_menyingkirkan_pesanan_rekap(self):
        found = [anomaly(label=f"ORD-{n}") for n in range(6)]

        text, card = answer_briefing(self.recap(), found, AS_OF)

        assert [r.label for r in card.rows] == [f"ORD-{n}" for n in range(5)]
        assert (card.total_rows, card.truncated) == (9, True)
        assert "Ada 6 hal yang perlu dicek" in text and text.endswith("Menampilkan 5 dari 9 baris.")

    def test_tepat_lima_tidak_dipotong(self):
        found = [anomaly(label=f"ORD-{n}") for n in range(5)]
        recap = self.empty_recap()

        text, card = answer_briefing(recap, found, AS_OF)

        assert "Menampilkan" not in text
        assert (card.total_rows, card.truncated) == (5, False)


KOTOR, DICUCI, RUSAK, DIPERBAIKI = (
    StockCondition.KOTOR, StockCondition.DICUCI, StockCondition.RUSAK, StockCondition.DIPERBAIKI,
)


def item_stock(name="Tenda Borneo 4", item_id=None, total=20, **units) -> ItemStock:
    base = {"kotor": 0, "dicuci": 0, "rusak": 0, "diperbaiki": 0, **units}
    return ItemStock(item_id=item_id or name, name=name, total=total, **base)


class TestKondisiStok:
    FUNCTION = AssistantFunction.KONDISI_STOK

    def test_satu_kondisi_urut_dari_unit_terbanyak(self):
        items = [
            item_stock("SB Polar", dicuci=1),
            item_stock("Tenda Borneo 4", dicuci=2),
            item_stock("Kompor", dicuci=0, kotor=5),
        ]
        answer, card = answer_stock_condition(items, [DICUCI], AS_OF)

        assert answer == "Ada 2 alat sedang dicuci: Tenda Borneo 4 (2 unit), SB Polar (1 unit)."
        assert [(r.label, r.value) for r in card.rows] == [("Tenda Borneo 4", "dicuci 2 unit"), ("SB Polar", "dicuci 1 unit")]
        assert (card.function, card.as_of, card.total_rows, card.truncated) == (self.FUNCTION, AS_OF, 2, False)

    def test_jumlah_sama_diurutkan_nama(self):
        items = [item_stock("Tenda B", rusak=1), item_stock("Tenda A", rusak=1)]
        answer, card = answer_stock_condition(items, [RUSAK], AS_OF)

        assert answer == "Ada 2 alat rusak: Tenda A (1 unit), Tenda B (1 unit)."
        assert [r.label for r in card.rows] == ["Tenda A", "Tenda B"]

    @pytest.mark.parametrize(
        ("condition", "word"),
        [(KOTOR, "kotor"), (DICUCI, "sedang dicuci"), (RUSAK, "rusak"), (DIPERBAIKI, "sedang diperbaiki")],
    )
    def test_kata_per_kondisi(self, condition, word):
        items = [item_stock(**{condition.value: 3})]
        answer, card = answer_stock_condition(items, [condition], AS_OF)

        assert answer == f"Ada 1 alat {word}: Tenda Borneo 4 (3 unit)."
        assert card.rows[0].value == f"{condition.value} 3 unit"

    @pytest.mark.parametrize(
        ("condition", "word"),
        [(KOTOR, "kotor"), (DICUCI, "sedang dicuci"), (RUSAK, "rusak"), (DIPERBAIKI, "sedang diperbaiki")],
    )
    def test_kosong_jawaban_sah(self, condition, word):
        answer, card = answer_stock_condition([item_stock()], [condition], AS_OF)

        assert answer == f"Tidak ada alat yang {word}."
        assert (card.rows, card.total_rows, card.truncated, card.function) == ([], 0, False, self.FUNCTION)

    def test_tanpa_alat_sama_sekali(self):
        answer, card = answer_stock_condition([], [RUSAK], AS_OF)

        assert (answer, card.rows) == ("Tidak ada alat yang rusak.", [])

    def test_beberapa_kondisi_satu_kalimat_per_kondisi(self):
        items = [
            item_stock("Tenda Borneo 4", kotor=3, dicuci=1),
            item_stock("SB Polar", kotor=1),
            item_stock("Kompor", dicuci=2),
        ]
        answer, card = answer_stock_condition(items, [KOTOR, DICUCI], AS_OF)

        assert answer == (
            "Ada 2 alat kotor: Tenda Borneo 4 (3 unit), SB Polar (1 unit). "
            "Ada 2 alat sedang dicuci: Kompor (2 unit), Tenda Borneo 4 (1 unit)."
        )
        assert [(r.label, r.value) for r in card.rows] == [
            ("Tenda Borneo 4", "kotor 3 unit · dicuci 1 unit"),
            ("Kompor", "dicuci 2 unit"),
            ("SB Polar", "kotor 1 unit"),
        ]
        assert card.total_rows == 3

    def test_semua_kondisi_kondisi_kosong_dirangkum_satu_kalimat(self):
        items = [item_stock("Tenda Borneo 4", rusak=2), item_stock("SB Polar")]
        answer, card = answer_stock_condition(items, list(StockCondition), AS_OF)

        assert answer == (
            "Ada 1 alat rusak: Tenda Borneo 4 (2 unit). "
            "Tidak ada alat yang kotor, sedang dicuci, atau sedang diperbaiki."
        )
        assert [r.label for r in card.rows] == ["Tenda Borneo 4"]

    def test_semua_kondisi_kosong(self):
        answer, card = answer_stock_condition([item_stock()], list(StockCondition), AS_OF)

        assert answer == "Tidak ada alat yang kotor, sedang dicuci, rusak, atau sedang diperbaiki."
        assert card.total_rows == 0

    def test_dua_kondisi_kosong_digabung_dengan_atau(self):
        answer, _ = answer_stock_condition([item_stock()], [KOTOR, RUSAK], AS_OF)

        assert answer == "Tidak ada alat yang kotor atau rusak."

    def test_alat_disebut_kosong_menyebut_nama(self):
        answer, card = answer_stock_condition([item_stock()], [DICUCI], AS_OF, asked=["Tenda Borneo 4"])

        assert answer == "Tidak ada unit Tenda Borneo 4 yang sedang dicuci."
        assert card.rows == []

    def test_alat_disebut_ada_isinya(self):
        answer, _ = answer_stock_condition([item_stock(rusak=1)], [RUSAK], AS_OF, asked=["Tenda Borneo 4"])

        assert answer == "Ada 1 alat rusak: Tenda Borneo 4 (1 unit)."

    def test_kartu_maksimal_lima_baris_total_semua(self):
        items = [item_stock(f"Alat {n}", rusak=n) for n in range(1, 9)]
        answer, card = answer_stock_condition(items, [RUSAK], AS_OF)

        assert [r.label for r in card.rows] == ["Alat 8", "Alat 7", "Alat 6", "Alat 5", "Alat 4"]
        assert card.rows[0].value == "rusak 8 unit"
        assert (card.total_rows, card.truncated) == (8, True)
        assert answer == "Ada 8 alat rusak, total 36 unit. " + STOCK_MENU_HINT

    def test_tepat_lima_alat_masih_disebut(self):
        items = [item_stock(f"Alat {n}", rusak=1) for n in range(1, 6)]
        answer, _ = answer_stock_condition(items, [RUSAK], AS_OF)

        assert answer == ("Ada 5 alat rusak: Alat 1 (1 unit), Alat 2 (1 unit), Alat 3 (1 unit), "
                          "Alat 4 (1 unit), Alat 5 (1 unit).")

    def test_ringkasan_per_kondisi_satu_petunjuk_menu(self):
        items = [item_stock(f"Alat {n}", kotor=1, dicuci=2 if n < 3 else 0) for n in range(1, 8)]
        answer, _ = answer_stock_condition(items, list(StockCondition), AS_OF)

        assert answer == (
            "Ada 7 alat kotor, total 7 unit. "
            "Ada 2 alat sedang dicuci: Alat 1 (2 unit), Alat 2 (2 unit). "
            "Tidak ada alat yang rusak atau sedang diperbaiki. " + STOCK_MENU_HINT
        )

    def test_kelompok_disebut_di_jawaban(self):
        answer, _ = answer_stock_condition([item_stock(rusak=1)], [RUSAK], AS_OF, group="kategori Tenda")

        assert answer == "Ada 1 alat kategori Tenda rusak: Tenda Borneo 4 (1 unit)."

    def test_kelompok_kosong(self):
        answer, _ = answer_stock_condition([item_stock()], [DICUCI], AS_OF, group="kategori Tenda")

        assert answer == "Tidak ada alat kategori Tenda yang sedang dicuci."

    def test_tepat_lima_tidak_dipotong(self):
        items = [item_stock(f"Alat {n}", kotor=n) for n in range(1, 6)]
        answer, card = answer_stock_condition(items, [KOTOR], AS_OF)

        assert (card.total_rows, card.truncated, len(card.rows)) == (5, False, 5)
        assert "lainnya" not in answer

    def test_alat_tanpa_unit_tidak_masuk_kartu(self):
        items = [item_stock("A", rusak=1), item_stock("B", kotor=4)]
        _, card = answer_stock_condition(items, [RUSAK], AS_OF)

        assert [r.label for r in card.rows] == ["A"]


def alternative(name, ready, *reasons) -> Alternative:
    return Alternative(item_id=name, name=name, ready=ready, reasons=("jenis sama", *reasons))


class TestAlternatif:
    def test_satu_kalimat_untuk_semua_alternatif(self):
        answer = answer_alternatives([
            alternative("Tenda Borneo 4", 3, "kapasitas sama"),
            alternative("Tenda Java 6", 2, "kapasitas lebih besar"),
        ])

        assert answer == "Alternatif: Tenda Borneo 4 tersedia 3 unit, Tenda Java 6 tersedia 2 unit."
        assert sentence_count(answer) == 1

    def test_satu_alternatif(self):
        answer = answer_alternatives([alternative("Tenda Borneo 4", 1, "kapasitas sama")])

        assert answer == "Alternatif: Tenda Borneo 4 tersedia 1 unit."

    def test_nama_alat_yang_digantikan(self):
        answer = answer_alternatives([alternative("Tenda Borneo 4", 1, "kapasitas sama")], for_name="Tenda Kapasitas 4")

        assert answer == "Alternatif untuk Tenda Kapasitas 4: Tenda Borneo 4 tersedia 1 unit."

    def test_kapasitas_lebih_kecil_disebut_jujur(self):
        answer = answer_alternatives([
            alternative("Tenda Borneo 4", 3, "kapasitas sama"),
            alternative("Tenda Monodome 2", 1, "kapasitas lebih kecil"),
        ])

        assert answer == (
            "Alternatif: Tenda Borneo 4 tersedia 3 unit, "
            "Tenda Monodome 2 tersedia 1 unit (kapasitas lebih kecil)."
        )

    def test_tanpa_alternatif_kosong(self):
        assert answer_alternatives([]) == ""
        assert alternative_rows([]) == []

    def test_baris_kartu(self):
        rows = alternative_rows([
            alternative("Tenda Borneo 4", 3, "kapasitas sama", "lebih murah"),
            alternative("Tenda Java 6", 2),
        ])

        assert [(r.label, r.value) for r in rows] == [
            (
                "Alternatif: Tenda Borneo 4",
                "tersedia 3 unit \u00b7 kapasitas sama \u00b7 lebih murah",
            ),
            ("Alternatif: Tenda Java 6", "tersedia 2 unit"),
        ]

    def test_dari_recommend_alternatives(self):
        requested = CatalogItem(item_id="TND-03", name="Tenda Malano 4.1", category="Tenda",
                                capacity="4-5 Orang", price_per_day=72000)
        small = CatalogItem(item_id="TND-05", name="Tenda Monodome 2", category="Tenda",
                            capacity="2 Orang", price_per_day=20000)
        same = CatalogItem(item_id="TND-04", name="Tenda Borneo 4", category="Tenda",
                           capacity="4-5 Orang", price_per_day=40000)

        catalog = [requested, small, same]
        found = recommend_alternatives(requested, catalog, {"TND-04": 3, "TND-05": 1})

        assert answer_alternatives(found) == (
            "Alternatif: Tenda Borneo 4 tersedia 3 unit, "
            "Tenda Monodome 2 tersedia 1 unit (kapasitas lebih kecil)."
        )
        assert [r.label for r in alternative_rows(found)] == [
            "Alternatif: Tenda Borneo 4", "Alternatif: Tenda Monodome 2",
        ]