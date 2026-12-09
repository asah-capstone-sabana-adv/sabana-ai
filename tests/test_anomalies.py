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
    ItemStock,
    OrderResult,
    OrderStatus,
)
from app.services.anomalies import (
    RULES,
    find_anomalies,
    inconsistent_stock,
    late_returns,
    not_picked_up,
    severity_by_days,
    unprepared_pickup_today,
)

TODAY = date(2026, 12, 9)


def order(order_id="ORD-001", status=OrderStatus.DIAMBIL, pickup=date(2026, 12, 1), ret=date(2026, 12, 5)) -> OrderResult:
    return OrderResult(order_id=order_id, status=status, customer_short="Rani S.", pickup_date=pickup, return_date=ret)


def pending(order_id="ORD-001", pickup=TODAY, status=OrderStatus.DIAJUKAN) -> OrderResult:
    return order(order_id, status, pickup=pickup, ret=date(2026, 12, 20))


def item(name="Tenda 4P", total=4, kotor=0, dicuci=0, rusak=0, diperbaiki=0) -> ItemStock:
    return ItemStock(item_id=name, name=name, total=total, kotor=kotor, dicuci=dicuci,
                     rusak=rusak, diperbaiki=diperbaiki)


class TestKeparahanMenurutHari:
    @pytest.mark.parametrize(("days", "severity"), [(1, 2), (2, 2), (3, 3), (4, 3), (10, 3)])
    def test_satu_dua_hari_sedang_tiga_ke_atas_tinggi(self, days, severity):
        assert severity_by_days(days) == severity


class TestTerlambatKembali:
    def test_terlambat_dua_hari_sedang(self):
        data = AnomalyData(late_orders=[order("ORD-A", ret=date(2026, 12, 7))])

        assert late_returns(data, TODAY) == [
            Anomaly(kind=AnomalyKind.LATE_RETURN, label="ORD-A", detail="terlambat 2 hari", severity=2)
        ]

    def test_terlambat_satu_hari_sedang(self):
        found = late_returns(AnomalyData(late_orders=[order(ret=date(2026, 12, 8))]), TODAY)

        assert [(a.detail, a.severity) for a in found] == [("terlambat 1 hari", 2)]

    def test_terlambat_tiga_hari_tinggi(self):
        found = late_returns(AnomalyData(late_orders=[order(ret=date(2026, 12, 6))]), TODAY)

        assert [(a.detail, a.severity) for a in found] == [("terlambat 3 hari", 3)]

    @pytest.mark.parametrize("ret", [date(2026, 12, 9), date(2026, 12, 10)])
    def test_kembali_hari_ini_atau_nanti_bukan_anomali(self, ret):
        assert late_returns(AnomalyData(late_orders=[order(ret=ret)]), TODAY) == []

    def test_bukan_diambil_tidak_dihitung(self):
        data = AnomalyData(late_orders=[order(status=OrderStatus.DIKEMBALIKAN, ret=date(2026, 12, 1))])

        assert late_returns(data, TODAY) == []

    def test_lintas_bulan(self):
        found = late_returns(AnomalyData(late_orders=[order(ret=date(2026, 11, 30))]), date(2026, 12, 2))

        assert [(a.detail, a.severity) for a in found] == [("terlambat 2 hari", 2)]

    def test_tanpa_data_kosong(self):
        assert late_returns(AnomalyData(), TODAY) == []


class TestBelumDiambil:
    def test_disiapkan_lewat_dua_hari_sedang(self):
        data = AnomalyData(pending_orders=[pending("ORD-D", pickup=date(2026, 12, 7), status=OrderStatus.DISIAPKAN)])

        assert not_picked_up(data, TODAY) == [
            Anomaly(kind=AnomalyKind.NOT_PICKED_UP, label="ORD-D",
                    detail="sudah disiapkan, belum diambil 2 hari", severity=2)
        ]

    def test_disiapkan_lewat_tiga_hari_tinggi(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 6), status=OrderStatus.DISIAPKAN)])

        assert [a.severity for a in not_picked_up(data, TODAY)] == [3]

    def test_diajukan_lewat_dua_hari_rendah(self):
        data = AnomalyData(pending_orders=[pending("ORD-E", pickup=date(2026, 12, 7))])

        assert not_picked_up(data, TODAY) == [
            Anomaly(kind=AnomalyKind.NOT_PICKED_UP, label="ORD-E", detail="belum disiapkan, lewat 2 hari", severity=1)
        ]

    def test_diajukan_lewat_tiga_hari_sedang(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 6))])

        assert [a.severity for a in not_picked_up(data, TODAY)] == [2]

    def test_lewat_satu_hari(self):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 8), status=OrderStatus.DISIAPKAN)])

        assert [(a.detail, a.severity) for a in not_picked_up(data, TODAY)] == [("sudah disiapkan, belum diambil 1 hari", 2)]

    @pytest.mark.parametrize("pickup", [TODAY, date(2026, 12, 10)])
    @pytest.mark.parametrize("status", [OrderStatus.DIAJUKAN, OrderStatus.DISIAPKAN])
    def test_ambil_hari_ini_atau_nanti_bukan_anomali(self, pickup, status):
        assert not_picked_up(AnomalyData(pending_orders=[pending(pickup=pickup, status=status)]), TODAY) == []

    @pytest.mark.parametrize("status", [OrderStatus.DIAMBIL, OrderStatus.DIKEMBALIKAN, OrderStatus.BATAL])
    def test_status_lain_tidak_dihitung(self, status):
        data = AnomalyData(pending_orders=[pending(pickup=date(2026, 12, 1), status=status)])

        assert not_picked_up(data, TODAY) == []

    def test_tanpa_data_kosong(self):
        assert not_picked_up(AnomalyData(), TODAY) == []


class TestAmbilHariIniBelumDisiapkan:
    def test_diajukan_ambil_hari_ini_sedang(self):
        data = AnomalyData(pending_orders=[pending("ORD-C", pickup=TODAY)])

        assert unprepared_pickup_today(data, TODAY) == [
            Anomaly(kind=AnomalyKind.NOT_PREPARED, label="ORD-C", detail="ambil hari ini, belum disiapkan", severity=2)
        ]

    def test_disiapkan_ambil_hari_ini_alur_normal(self):
        data = AnomalyData(pending_orders=[pending(pickup=TODAY, status=OrderStatus.DISIAPKAN)])

        assert unprepared_pickup_today(data, TODAY) == []

    @pytest.mark.parametrize("pickup", [date(2026, 12, 8), date(2026, 12, 10)])
    def test_ambil_kemarin_atau_besok_di_luar_aturan(self, pickup):
        assert unprepared_pickup_today(AnomalyData(pending_orders=[pending(pickup=pickup)]), TODAY) == []

    def test_tanpa_data_kosong(self):
        assert unprepared_pickup_today(AnomalyData(), TODAY) == []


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
        assert RULES == [late_returns, not_picked_up, unprepared_pickup_today, inconsistent_stock]

    def test_tanpa_anomali_hasil_kosong(self):
        data = AnomalyData(
            late_orders=[order(ret=TODAY)],
            pending_orders=[pending(pickup=date(2026, 12, 11)), pending(pickup=TODAY, status=OrderStatus.DISIAPKAN)],
            items=[item(total=4, kotor=1)],
        )

        assert find_anomalies(data, TODAY) == []

    def test_data_kosong_hasil_kosong(self):
        assert find_anomalies(AnomalyData(), TODAY) == []

    def test_urutan_keparahan_tinggi_di_atas_lalu_label(self):
        data = AnomalyData(
            late_orders=[order("ORD-9", ret=date(2026, 12, 7)), order("ORD-2", ret=date(2026, 12, 1))],
            pending_orders=[
                pending("ORD-1", pickup=date(2026, 12, 5), status=OrderStatus.DISIAPKAN),
                pending("ORD-3", pickup=date(2026, 12, 8)),
                pending("ORD-4", pickup=TODAY),
            ],
            items=[item("Carrier 60L", total=1, rusak=2)],
        )

        found = find_anomalies(data, TODAY)

        assert [(a.severity, a.label) for a in found] == [
            (3, "Carrier 60L"), (3, "ORD-1"), (3, "ORD-2"),
            (2, "ORD-4"), (2, "ORD-9"),
            (1, "ORD-3"),
        ]

    def test_keempat_jenis_muncul(self):
        data = AnomalyData(
            late_orders=[order()],
            pending_orders=[pending("ORD-5", pickup=date(2026, 12, 7), status=OrderStatus.DISIAPKAN), pending("ORD-6")],
            items=[item(total=1, kotor=2)],
        )

        assert {a.kind for a in find_anomalies(data, TODAY)} == set(AnomalyKind)

    def test_aturan_baru_cukup_ditambahkan_ke_daftar(self):
        def always(data, today):
            return [Anomaly(kind=AnomalyKind.LATE_RETURN, label="A", detail="x", severity=1)]

        assert [a.label for a in find_anomalies(AnomalyData(), TODAY, [always])] == ["A"]

    def test_data_tidak_diubah(self):
        data = AnomalyData(late_orders=[order()], pending_orders=[pending(pickup=date(2026, 12, 7))])
        before = data.model_copy(deep=True)

        find_anomalies(data, TODAY)

        assert data == before
