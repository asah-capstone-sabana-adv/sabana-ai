"""Tests for the anomaly rules (`app/services/anomalies.py`, POST-04).

`today` is fixed and the FS data is built by hand from the shapes in
`app/schemas/assistant_internal.py`, so no backend is needed.
"""

from datetime import date

import pytest

from app.schemas.assistant_internal import (
    Anomaly,
    AnomalyData,
    AnomalyKind,
    CollateralStatus,
    CollateralType,
    ItemStock,
    OrderResult,
    OrderStatus,
)
from app.services.anomalies import (
    RULES,
    collateral_not_returned,
    find_anomalies,
    inconsistent_stock,
    late_returns,
    not_prepared_before_pickup,
)

TODAY = date(2026, 12, 9)


def order(order_id="ORD-001", status=OrderStatus.DIAMBIL, pickup=date(2026, 12, 1), ret=date(2026, 12, 5),
          ctype=None, cstatus=None) -> OrderResult:
    return OrderResult(
        order_id=order_id, status=status, customer_short="Rani S.", pickup_date=pickup,
        return_date=ret, collateral_type=ctype, collateral_status=cstatus,
    )


def held(order_id="ORD-001", status=OrderStatus.DIKEMBALIKAN, ctype=CollateralType.KTP,
         cstatus=CollateralStatus.DITAHAN) -> OrderResult:
    return order(order_id, status, ret=date(2026, 12, 3), ctype=ctype, cstatus=cstatus)


def pending(order_id="ORD-001", pickup=TODAY, status=OrderStatus.DIAJUKAN) -> OrderResult:
    return order(order_id, status, pickup=pickup, ret=date(2026, 12, 20))


def item(name="Tenda 4P", total=4, kotor=0, dicuci=0, rusak=0, diperbaiki=0) -> ItemStock:
    return ItemStock(item_id=name, name=name, total=total, kotor=kotor, dicuci=dicuci,
                     rusak=rusak, diperbaiki=diperbaiki)


class TestTerlambatKembali:
    def test_terlambat_dua_hari_terdeteksi(self):
        data = AnomalyData(late_orders=[order("ORD-A", ret=date(2026, 12, 7))])

        assert late_returns(data, TODAY) == [
            Anomaly(kind=AnomalyKind.LATE_RETURN, label="ORD-A", detail="terlambat 2 hari", severity=3)
        ]

    def test_batas_kembali_kemarin_terlambat_satu_hari(self):
        data = AnomalyData(late_orders=[order(ret=date(2026, 12, 8))])

        assert late_returns(data, TODAY)[0].detail == "terlambat 1 hari"

    @pytest.mark.parametrize("ret", [date(2026, 12, 9), date(2026, 12, 10)])
    def test_kembali_hari_ini_atau_nanti_bukan_anomali(self, ret):
        assert late_returns(AnomalyData(late_orders=[order(ret=ret)]), TODAY) == []

    def test_bukan_diambil_tidak_dihitung(self):
        data = AnomalyData(late_orders=[order(status=OrderStatus.DIKEMBALIKAN, ret=date(2026, 12, 1))])

        assert late_returns(data, TODAY) == []

    def test_tanpa_data_kosong(self):
        assert late_returns(AnomalyData(), TODAY) == []


class TestJaminanBelumDikembalikan:
    def test_dikembalikan_jaminan_ditahan_terdeteksi(self):
        data = AnomalyData(returned_orders=[held("ORD-B")])

        assert collateral_not_returned(data, TODAY) == [
            Anomaly(kind=AnomalyKind.COLLATERAL_HELD, label="ORD-B", detail="KTP masih ditahan", severity=2)
        ]

    def test_jaminan_sudah_dikembalikan_bukan_anomali(self):
        data = AnomalyData(returned_orders=[held(cstatus=CollateralStatus.DIKEMBALIKAN)])

        assert collateral_not_returned(data, TODAY) == []

    def test_tanpa_jaminan_bukan_anomali(self):
        data = AnomalyData(returned_orders=[held(ctype=None, cstatus=None)])

        assert collateral_not_returned(data, TODAY) == []

    @pytest.mark.parametrize("status", [OrderStatus.DIAMBIL, OrderStatus.DISIAPKAN, OrderStatus.BATAL])
    def test_pesanan_belum_dikembalikan_tidak_dihitung(self, status):
        """A held collateral on an order still out is normal."""
        assert collateral_not_returned(AnomalyData(returned_orders=[held(status=status)]), TODAY) == []

    @pytest.mark.parametrize(
        ("ctype", "words"),
        [(CollateralType.KTP, "KTP"), (CollateralType.SIM, "SIM"), (CollateralType.KTM, "KTM"),
         (CollateralType.KARTU_PELAJAR, "kartu pelajar")],
    )
    def test_nama_jenis_jaminan_di_detail(self, ctype, words):
        found = collateral_not_returned(AnomalyData(returned_orders=[held(ctype=ctype)]), TODAY)

        assert found[0].detail == f"{words} masih ditahan"


class TestBelumDisiapkan:
    def test_ambil_hari_ini_keparahan_tinggi(self):
        data = AnomalyData(pending_orders=[pending("ORD-C", pickup=TODAY)])

        assert not_prepared_before_pickup(data, TODAY) == [
            Anomaly(kind=AnomalyKind.NOT_PREPARED, label="ORD-C", detail="ambil hari ini, belum disiapkan", severity=3)
        ]

    def test_ambil_besok_keparahan_sedang(self):
        data = AnomalyData(pending_orders=[pending("ORD-C", pickup=date(2026, 12, 10))])

        assert not_prepared_before_pickup(data, TODAY) == [
            Anomaly(kind=AnomalyKind.NOT_PREPARED, label="ORD-C", detail="ambil besok, belum disiapkan", severity=2)
        ]

    def test_ambil_lusa_bukan_anomali(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 11))])

        assert not_prepared_before_pickup(data, TODAY) == []

    def test_ambil_kemarin_di_luar_aturan(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 8))])

        assert not_prepared_before_pickup(data, TODAY) == []

    @pytest.mark.parametrize("status", [OrderStatus.DISIAPKAN, OrderStatus.DIAMBIL, OrderStatus.BATAL])
    def test_sudah_disiapkan_bukan_anomali(self, status):
        data = AnomalyData(pending_orders=[pending(status=status)])

        assert not_prepared_before_pickup(data, TODAY) == []

    def test_batas_akhir_bulan_besok_lintas_bulan(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2027, 1, 1))])

        assert [a.detail for a in not_prepared_before_pickup(data, date(2026, 12, 31))] == ["ambil besok, belum disiapkan"]


class TestStokTidakKonsisten:
    def test_kotor_tiga_rusak_dua_total_empat_terdeteksi(self):
        data = AnomalyData(items=[item("Tenda 4P", total=4, kotor=3, rusak=2)])

        assert inconsistent_stock(data, TODAY) == [
            Anomaly(kind=AnomalyKind.INCONSISTENT_STOCK, label="Tenda 4P",
                    detail="unit dalam kondisi khusus 5, melebihi total 4", severity=3)
        ]

    def test_jumlah_sama_dengan_total_bukan_anomali(self):
        data = AnomalyData(items=[item(total=4, kotor=1, dicuci=1, rusak=1, diperbaiki=1)])

        assert inconsistent_stock(data, TODAY) == []

    def test_lebih_satu_dari_total_terdeteksi(self):
        data = AnomalyData(items=[item(total=3, kotor=1, dicuci=1, rusak=1, diperbaiki=1)])

        assert len(inconsistent_stock(data, TODAY)) == 1

    @pytest.mark.parametrize("field", ["kotor", "dicuci", "rusak", "diperbaiki"])
    def test_setiap_kondisi_ikut_dijumlah(self, field):
        data = AnomalyData(items=[item(total=2, **{field: 3})])

        assert len(inconsistent_stock(data, TODAY)) == 1

    def test_stok_nol_semua_bukan_anomali(self):
        assert inconsistent_stock(AnomalyData(items=[item(total=0)]), TODAY) == []

    def test_hanya_alat_bermasalah_yang_ditandai(self):
        data = AnomalyData(items=[item("Normal", total=5, kotor=1), item("Janggal", total=1, rusak=2)])

        assert [a.label for a in inconsistent_stock(data, TODAY)] == ["Janggal"]


class TestFindAnomalies:
    def test_registry_memuat_empat_aturan(self):
        assert RULES == [late_returns, collateral_not_returned, not_prepared_before_pickup, inconsistent_stock]

    def test_tanpa_anomali_hasil_kosong(self):
        data = AnomalyData(
            late_orders=[order(ret=TODAY)],
            returned_orders=[held(cstatus=CollateralStatus.DIKEMBALIKAN)],
            pending_orders=[pending(pickup=date(2026, 12, 11))],
            items=[item(total=4, kotor=1)],
        )

        assert find_anomalies(data, TODAY) == []

    def test_data_kosong_hasil_kosong(self):
        assert find_anomalies(AnomalyData(), TODAY) == []

    def test_urutan_keparahan_tinggi_di_atas_lalu_label(self):
        data = AnomalyData(
            late_orders=[order("ORD-9", ret=date(2026, 12, 7)), order("ORD-2", ret=date(2026, 12, 1))],
            returned_orders=[held("ORD-1")],
            pending_orders=[pending("ORD-3", pickup=date(2026, 12, 10)), pending("ORD-4", pickup=TODAY)],
            items=[item("Carrier 60L", total=1, rusak=2)],
        )

        found = find_anomalies(data, TODAY)

        assert [(a.severity, a.label) for a in found] == [
            (3, "Carrier 60L"), (3, "ORD-2"), (3, "ORD-4"), (3, "ORD-9"),
            (2, "ORD-1"), (2, "ORD-3"),
        ]

    def test_keempat_jenis_muncul(self):
        data = AnomalyData(
            late_orders=[order()],
            returned_orders=[held("ORD-5")],
            pending_orders=[pending("ORD-6")],
            items=[item(total=1, kotor=2)],
        )

        assert {a.kind for a in find_anomalies(data, TODAY)} == set(AnomalyKind)

    def test_aturan_baru_cukup_ditambahkan_ke_daftar(self):
        def always(data, today):
            return [Anomaly(kind=AnomalyKind.LATE_RETURN, label="A", detail="x", severity=1)]

        assert [a.label for a in find_anomalies(AnomalyData(), TODAY, [always])] == ["A"]

    def test_data_tidak_diubah(self):
        data = AnomalyData(late_orders=[order()])
        before = data.model_copy(deep=True)

        find_anomalies(data, TODAY)

        assert data == before
