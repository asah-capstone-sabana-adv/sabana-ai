"""Tests for the argument policy (`app/services/policy.py`, ASST-07)."""

from datetime import date, timedelta

import pytest

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    AssistantArgs,
    ItemKind,
    ItemMatch,
    OrderStatus,
    StockCondition,
    StockFilter,
    StockScope,
)
from app.services.policy import (
    PolicyOutcome,
    PolicyReason,
    PolicyResult,
    check_arguments,
    normalize_order_code,
)

TODAY = date(2026, 12, 5)
STOK = AssistantFunction.CARI_STOK
INFO = AssistantFunction.INFO_ALAT
REKAP = AssistantFunction.REKAP_HARIAN
PESANAN = AssistantFunction.CARI_PESANAN
NAMES = {
    "MSK-01": "Kompor Portable",
    "MSK-02": "Kompor Windproof",
    "MSK-03": "Kompor Gas Mini",
}


def mention(raw_name: str, *item_ids: str, weak: tuple[str, ...] = (), jenis: ItemKind | None = None) -> ItemMatch:
    """A catalog mention when ids are given, otherwise an unknown one, unless `jenis` says otherwise."""
    kind = jenis or (ItemKind.KATALOG if item_ids else ItemKind.TIDAK_DIKENAL)
    return ItemMatch(raw_name=raw_name, jenis=kind, item_ids=list(item_ids), weak_candidates=list(weak))


def check(function: AssistantFunction, **fields) -> PolicyResult:
    return check_arguments(function, AssistantArgs(**fields), TODAY, NAMES)


def buttons(result: PolicyResult) -> list[tuple[str, str]]:
    return [(option.label, option.query) for option in result.options]


def days(offset: int) -> date:
    return TODAY + timedelta(days=offset)


class TestNormalizeOrderCode:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("ord 202612 7", "ORD-202612-7"),
            (" ORD-202612-0007 ", "ORD-202612-0007"),
            ("ord-202612-7", "ORD-202612-7"),
            ("ORD - 202612 - 7", "ORD-202612-7"),
            ("ord  202612  0007", "ORD-202612-0007"),
            ("ord-12", "ORD-12"),
        ],
    )
    def test_dirapikan(self, raw, expected):
        assert normalize_order_code(raw) == expected


class TestKunciPesanan:
    def test_tanpa_kunci_clarify(self):
        result = check(PESANAN)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.NO_ORDER_KEY)
        assert result.options == []


class TestKodePesanan:
    def test_kode_dirapikan(self):
        result = check(PESANAN, order_code="ord 202612 7")
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert result.args.order_code == "ORD-202612-7"

    @pytest.mark.parametrize("code", ["ORD-12", "ORD-202612-00007", "ORD-2026-7", "202612-0007"])
    def test_kode_salah_clarify(self, code):
        result = check(PESANAN, order_code=code)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.BAD_ORDER_CODE)

    @pytest.mark.parametrize("fields", [{"order_status": OrderStatus.DIAMBIL}, {"customer_name": "Rani"}])
    def test_tanpa_kode_lanjut(self, fields):
        result = check(PESANAN, **fields)
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert result.args.order_code is None


class TestRentang:
    @pytest.mark.parametrize(
        ("date_from", "date_to", "expected"),
        [
            (None, None, TODAY),
            (days(1), None, days(1)),
            (None, days(-1), days(-1)),
            (days(2), days(2), days(2)),
            (days(365), None, days(365)),
        ],
    )
    def test_satu_hari_lanjut(self, date_from, date_to, expected):
        result = check(REKAP, date_from=date_from, date_to=date_to)
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert (result.args.date_from, result.args.date_to) == (expected, expected)

    @pytest.mark.parametrize(
        ("date_from", "date_to"),
        [(TODAY, days(1)), (days(-6), TODAY), (TODAY, days(30)), (days(3), TODAY)],
    )
    def test_beberapa_hari_clarify(self, date_from, date_to):
        result = check(REKAP, date_from=date_from, date_to=date_to)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.DATE_RANGE_MULTI_DAY)
        assert buttons(result) == [("Hari ini", "rekap hari ini"), ("Besok", "rekap besok")]

    def test_tanpa_hari_ditanya_dengan_tombol_tanggal(self):
        """K4: a pickup question that named no day asks for it, with day buttons."""
        result = check(REKAP, date_missing=True)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.DATE_MISSING)
        assert buttons(result) == [
            ("Hari ini", "siapa yang ambil hari ini"),
            ("Besok", "siapa yang ambil besok"),
            ("Lusa", "siapa yang ambil lusa"),
        ]

    @pytest.mark.parametrize(
        "fields",
        [
            {"date_from": TODAY, "date_to": days(31)},
            {"date_from": TODAY, "date_to": days(-39)},
            {"date_from": days(366)},
            {"date_from": days(-366)},
            {"date_unclear": True},
        ],
    )
    def test_terlalu_lebar_atau_jauh(self, fields):
        result = check(REKAP, **fields)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.DATE_RANGE_TOO_WIDE)
        assert buttons(result) == [("Hari ini", "rekap hari ini"), ("Besok", "rekap besok")]


class TestTanpaAlat:
    @pytest.mark.parametrize("function", [STOK, INFO])
    def test_tanpa_alat_clarify(self, function):
        result = check(function)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.NO_ITEMS)
        assert result.options == []


class TestStokSemuaAlat:
    """An all-items stock question (`stock_scope`) names no item and is not asked back for one."""

    SCOPE = StockScope(filter=StockFilter.HABIS)

    def test_tanpa_alat_lanjut(self):
        result = check(STOK, stock_scope=self.SCOPE)
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert result.args.stock_scope == self.SCOPE

    def test_kata_umum_saja_lanjut(self):
        result = check(STOK, stock_scope=self.SCOPE, items=[mention("barang", jenis=ItemKind.UMUM)])
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)

    def test_kelompok_lanjut(self):
        group = StockScope(filter=StockFilter.TERSEDIA, group="kategori Kompor", item_ids=["MSK-01", "MSK-02"])
        result = check(STOK, stock_scope=group)
        assert result.outcome == PolicyOutcome.PROCEED
        assert result.args.stock_scope == group

    def test_tanggal_tetap_diperiksa(self):
        result = check(STOK, stock_scope=self.SCOPE, date_from=days(-1), date_to=days(-1))
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.STOCK_DATE_UNAVAILABLE)

    def test_rentang_tanggal_dirapikan(self):
        result = check(STOK, stock_scope=self.SCOPE, date_from=days(9), date_to=days(7))
        assert result.outcome == PolicyOutcome.PROCEED
        assert (result.args.date_from, result.args.date_to) == (days(7), days(9))

    def test_tanpa_cakupan_tetap_ditanya_alatnya(self):
        result = check(STOK, items=[mention("barang", jenis=ItemKind.UMUM)])
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.NO_ITEMS)


class TestAlatTidakKetemu:
    def test_tidak_ada_tanpa_tombol(self):
        result = check(STOK, items=[mention("golok")])
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.ITEM_NOT_FOUND)
        assert result.options == []

    # S40a: found items are answered, the missing ones are named instead of asked back
    def test_alat_yang_ketemu_dijawab_yang_lain_disebut(self):
        result = check(STOK, items=[mention("tenda", "TND-01", "TND-03"), mention("golok")])
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert [m.raw_name for m in result.args.items] == ["tenda"]
        assert [m.raw_name for m in result.not_found] == ["golok"]
        assert result.options == []

    def test_dua_alat_ketemu_satu_tidak(self):
        items = [mention("tenda", "TND-01"), mention("golok"), mention("sb", "TDR-01")]
        result = check(STOK, items=items)
        assert result.outcome == PolicyOutcome.PROCEED
        assert [m.raw_name for m in result.args.items] == ["tenda", "sb"]
        assert [m.raw_name for m in result.not_found] == ["golok"]

    def test_kandidat_lemah_yang_tidak_ketemu_jadi_tombol(self):
        items = [mention("tenda", "TND-01"), mention("kompor gas", weak=("MSK-01", "MSK-02", "MSK-03"))]
        result = check(STOK, items=items)
        assert result.outcome == PolicyOutcome.PROCEED
        assert buttons(result) == [
            ("Kompor Portable", "stok Kompor Portable"),
            ("Kompor Windproof", "stok Kompor Windproof"),
        ]

    def test_tidak_ada_yang_ketemu_tetap_ditanya_balik(self):
        result = check(STOK, items=[mention("drone")])
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.ITEM_NOT_FOUND)
        assert result.not_found == []

    def test_ragu_beri_dua_alat_serupa(self):
        result = check(STOK, items=[mention("kompor gas", weak=("MSK-01", "MSK-02", "MSK-03"))])
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.ITEM_UNCLEAR)
        assert buttons(result) == [
            ("Kompor Portable", "stok Kompor Portable"),
            ("Kompor Windproof", "stok Kompor Windproof"),
        ]

    def test_tombol_info_alat_menanyakan_harga(self):
        result = check(INFO, items=[mention("kompor gas", weak=("MSK-01",))])
        assert buttons(result) == [("Kompor Portable", "harga sewa Kompor Portable")]

    @pytest.mark.parametrize(
        ("items", "reason"),
        [
            ([mention("golok"), mention("kompor gas", weak=("MSK-01",))], PolicyReason.ITEM_NOT_FOUND),
            ([mention("kompor gas", weak=("MSK-01",)), mention("golok")], PolicyReason.ITEM_UNCLEAR),
        ],
    )
    def test_sebutan_pertama_yang_gagal_menentukan(self, items, reason):
        assert check(STOK, items=items).reason == reason


class TestBatasAlat:
    @pytest.mark.parametrize(
        ("items", "kept", "unchecked"),
        [
            ([mention("tenda", "TND-01", "TND-03")], ["tenda"], []),
            ([mention("tenda", "A", "B", "C"), mention("sb", "D", "E")], ["tenda", "sb"], []),
            (
                [mention("tenda", "A", "B"), mention("sb", "C", "D"), mention("matras", "E"), mention("kompor", "F")],
                ["tenda", "sb", "matras"],
                ["kompor"],
            ),
            ([mention("tenda", "A", "B", "C"), mention("sb", "D", "E", "F")], ["tenda"], ["sb"]),
            (
                [mention("tenda", "A", "B", "C"), mention("sb", "D", "E", "F"), mention("matras", "G")],
                ["tenda"],
                ["sb", "matras"],
            ),
        ],
    )
    def test_maksimal_lima_id(self, items, kept, unchecked):
        result = check(STOK, items=items)
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert [item.raw_name for item in result.args.items] == kept
        assert result.unchecked_items == unchecked


class TestUmum:
    def test_fungsi_di_luar_daftar_ditolak(self):
        result = check_arguments("hapus_pesanan", AssistantArgs(), TODAY, NAMES)
        assert (result.outcome, result.reason) == (PolicyOutcome.REJECT, PolicyReason.UNKNOWN_FUNCTION)

    @pytest.mark.parametrize("function", [AssistantFunction.DAFTAR_ANOMALI, AssistantFunction.BRIEFING])
    def test_anomali_dan_briefing_tanpa_argumen_lolos(self, function):
        result = check(function)

        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert result.args == AssistantArgs()

    def test_args_pemanggil_tidak_berubah(self):
        recap = AssistantArgs()
        stock = AssistantArgs(items=[mention("tenda", "A", "B", "C"), mention("sb", "D", "E", "F")])
        check_arguments(REKAP, recap, TODAY, NAMES)
        check_arguments(STOK, stock, TODAY, NAMES)
        assert recap.date_from is None
        assert [item.raw_name for item in stock.items] == ["tenda", "sb"]


class TestTanggalStok:
    def stock(self, **fields):
        return check(STOK, items=[mention("kompor", "MSK-01")], **fields)

    def test_tanpa_tanggal_lanjut_tanpa_diubah(self):
        result = self.stock()
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert (result.args.date_from, result.args.date_to) == (None, None)

    @pytest.mark.parametrize(
        ("date_from", "date_to", "expected"),
        [
            (TODAY, TODAY, (TODAY, TODAY)),
            (days(7), None, (days(7), days(7))),
            (None, days(7), (days(7), days(7))),
            (days(60), days(60), (days(60), days(60))),
            (days(7), days(9), (days(7), days(9))),
            (days(9), days(7), (days(7), days(9))),
            (days(1), days(31), (days(1), days(31))),
        ],
    )
    def test_tanggal_wajar_lanjut(self, date_from, date_to, expected):
        result = self.stock(date_from=date_from, date_to=date_to)
        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert (result.args.date_from, result.args.date_to) == expected

    @pytest.mark.parametrize(
        "fields",
        [
            {"date_from": days(-1), "date_to": days(-1)},
            {"date_from": days(-1), "date_to": days(2)},
            {"date_from": days(61), "date_to": days(61)},
            {"date_from": days(1), "date_to": days(32)},
            {"date_from": TODAY, "date_to": days(61)},
            {"date_unclear": True},
        ],
    )
    def test_tanggal_tidak_bisa_dijawab_clarify(self, fields):
        result = self.stock(**fields)
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.STOCK_DATE_UNAVAILABLE)
        assert result.options == []

    def test_alat_dicek_lebih_dulu(self):
        result = check(STOK, date_from=days(7), date_to=days(7))
        assert (result.outcome, result.reason) == (PolicyOutcome.CLARIFY, PolicyReason.NO_ITEMS)

    def test_info_alat_tidak_memeriksa_tanggal(self):
        result = check(INFO, items=[mention("kompor", "MSK-01")], date_from=days(-30), date_to=days(-30))
        assert result.outcome == PolicyOutcome.PROCEED


class TestKondisiStok:
    FUNCTION = AssistantFunction.KONDISI_STOK

    def test_tanpa_alat_lolos(self):
        result = check(self.FUNCTION, conditions=[StockCondition.RUSAK])

        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert result.args.items == []

    def test_alat_disebut_lolos(self):
        result = check(self.FUNCTION, items=[mention("kompor", "MSK-01")])

        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)

    def test_alat_tak_dikenal_di_samping_alat_dikenal_disebut(self):
        """S40a: the known item is answered, the unknown one is named."""
        result = check(self.FUNCTION, items=[mention("kompor", "MSK-01"), mention("golok")])

        assert (result.outcome, result.reason) == (PolicyOutcome.PROCEED, PolicyReason.OK)
        assert [m.raw_name for m in result.args.items] == ["kompor"]
        assert [m.raw_name for m in result.not_found] == ["golok"]

    def test_alat_ragu_diberi_tombol_kandidat(self):
        result = check(self.FUNCTION, items=[mention("kompor", weak=("MSK-01", "MSK-02"))])

        assert result.reason == PolicyReason.ITEM_UNCLEAR
        assert buttons(result) == [
            ("Kompor Portable", "kondisi alat Kompor Portable"),
            ("Kompor Windproof", "kondisi alat Kompor Windproof"),
        ]

    def test_lebih_dari_lima_alat_dipotong(self):
        result = check(self.FUNCTION, items=[mention("a", "1", "2", "3"), mention("b", "4", "5", "6")])

        assert (result.outcome, result.unchecked_items) == (PolicyOutcome.PROCEED, ["b"])
        assert [m.raw_name for m in result.args.items] == ["a"]
