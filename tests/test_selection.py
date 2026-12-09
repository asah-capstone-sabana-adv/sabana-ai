"""Tests for the recap selection stage (`app/services/selection.py`).

`select_recap` is pure, so the inputs are built by hand and no phrasing is checked here.
"""

from datetime import date

import pytest

from app.schemas.assistant_internal import (
    OrderResult,
    OrderStatus,
    RecapFocus,
    RecapResult,
)
from app.services.selection import RecapSelection, select_recap

TODAY = date(2026, 12, 5)
OTHER_DAY = date(2026, 12, 6)


def order(order_id: str, status: OrderStatus = OrderStatus.DIAMBIL, days_late: int | None = None) -> OrderResult:
    return OrderResult(
        order_id=order_id, status=status, customer_short="Rani S.",
        pickup_date=date(2026, 12, 1), return_date=date(2026, 12, 3), days_late=days_late,
    )


LATE = order("ORD-L", days_late=2)
PREP = order("ORD-P", OrderStatus.DISIAPKAN)
PICKED = order("ORD-D")
BACK = order("ORD-B", OrderStatus.DIKEMBALIKAN)


def recap(day: date = TODAY, **kw) -> RecapResult:
    base = {
        "recap_date": day, "total_disiapkan": 0, "total_diambil": 0,
        "total_dikembalikan": 0, "total_terlambat": 0,
    }
    base.update(kw)
    return RecapResult(**base)


def full(day: date = TODAY) -> RecapResult:
    """One order in every group; the late order is also listed under `diambil`."""
    return recap(
        day, total_disiapkan=1, total_diambil=2, total_dikembalikan=1, total_terlambat=1,
        terlambat=[LATE], disiapkan=[PREP], diambil=[PICKED, LATE], dikembalikan=[BACK],
    )


def ids(selection: RecapSelection) -> list[str]:
    return [o.order_id for o in selection.orders]


class TestTanpaFokus:
    def test_hari_ini_terlambat_dulu_tanpa_duplikat(self):
        selection = select_recap(full(), None, TODAY)
        assert ids(selection) == ["ORD-L", "ORD-P", "ORD-D", "ORD-B"]
        assert (selection.disiapkan, selection.diambil, selection.dikembalikan) == (1, 2, 1)
        assert (selection.late_count, selection.late_warning, selection.is_today) == (1, True, True)
        assert not selection.is_empty

    def test_tanggal_lain_tanpa_pesanan_terlambat(self):
        selection = select_recap(full(OTHER_DAY), None, TODAY)
        # the late order is still in `diambil`, so it stays; only the late group is left out
        assert ids(selection) == ["ORD-P", "ORD-D", "ORD-L", "ORD-B"]
        assert not selection.late_warning and not selection.is_today

    def test_tanggal_lain_kelompok_terlambat_dilewati(self):
        only_late = recap(OTHER_DAY, total_terlambat=3, terlambat=[LATE])
        selection = select_recap(only_late, None, TODAY)
        assert selection.orders == ()
        assert selection.is_empty  # the late total does not count for another date
        assert selection.late_count == 3 and not selection.late_warning

    def test_hari_ini_hanya_terlambat_tidak_kosong(self):
        selection = select_recap(recap(total_terlambat=1, terlambat=[LATE]), None, TODAY)
        assert ids(selection) == ["ORD-L"]
        assert not selection.is_empty

    def test_kosong(self):
        selection = select_recap(recap(), None, TODAY)
        assert selection.orders == () and selection.is_empty and not selection.late_warning

    def test_total_tanpa_daftar_tidak_kosong(self):
        selection = select_recap(recap(total_disiapkan=2), None, TODAY)
        assert selection.orders == () and not selection.is_empty


class TestFokus:
    def test_terlambat(self):
        selection = select_recap(full(), RecapFocus.TERLAMBAT, TODAY)
        assert ids(selection) == ["ORD-L"]
        assert selection.focus == RecapFocus.TERLAMBAT

    def test_terlambat_tanggal_lain_tetap_dipilih(self):
        selection = select_recap(full(OTHER_DAY), RecapFocus.TERLAMBAT, TODAY)
        assert ids(selection) == ["ORD-L"]
        assert not selection.late_warning

    def test_ambil_disiapkan_lalu_diambil(self):
        selection = select_recap(full(), RecapFocus.AMBIL, TODAY)
        assert ids(selection) == ["ORD-P", "ORD-D", "ORD-L"]

    def test_disiapkan(self):
        selection = select_recap(full(), RecapFocus.DISIAPKAN, TODAY)
        assert ids(selection) == ["ORD-P"]

    def test_kembali_hari_ini_disusul_terlambat(self):
        selection = select_recap(full(), RecapFocus.KEMBALI, TODAY)
        assert ids(selection) == ["ORD-B", "ORD-L"]
        assert selection.late_warning

    def test_kembali_tanpa_terlambat(self):
        selection = select_recap(full().model_copy(update={"total_terlambat": 0, "terlambat": []}), RecapFocus.KEMBALI, TODAY)
        assert ids(selection) == ["ORD-B"]
        assert not selection.late_warning

    def test_kembali_tanggal_lain_tanpa_terlambat(self):
        selection = select_recap(full(OTHER_DAY), RecapFocus.KEMBALI, TODAY)
        assert ids(selection) == ["ORD-B"]
        assert not selection.late_warning

    def test_kembali_kosong_tapi_ada_terlambat(self):
        selection = select_recap(recap(total_terlambat=1, terlambat=[LATE]), RecapFocus.KEMBALI, TODAY)
        assert selection.is_empty  # nothing is due back, the late order only follows as a warning
        assert ids(selection) == ["ORD-L"] and selection.late_warning

    @pytest.mark.parametrize("focus", [RecapFocus.TERLAMBAT, RecapFocus.AMBIL, RecapFocus.KEMBALI, RecapFocus.DISIAPKAN])
    def test_fokus_tanpa_data_kosong(self, focus):
        selection = select_recap(recap(), focus, TODAY)
        assert selection.orders == () and selection.is_empty

    def test_fokus_hanya_kelompok_sendiri_kosong(self):
        only_prep = recap(total_disiapkan=1, disiapkan=[PREP])
        assert select_recap(only_prep, RecapFocus.TERLAMBAT, TODAY).is_empty
        assert select_recap(only_prep, RecapFocus.KEMBALI, TODAY).is_empty
        assert not select_recap(only_prep, RecapFocus.DISIAPKAN, TODAY).is_empty


class TestPeringatanTerlambat:
    def test_hanya_hari_ini_dan_total_positif(self):
        assert select_recap(full(), None, TODAY).late_warning
        assert not select_recap(full(OTHER_DAY), None, TODAY).late_warning
        assert not select_recap(recap(), None, TODAY).late_warning

    def test_total_dari_fs_bukan_panjang_daftar(self):
        selection = select_recap(recap(total_terlambat=4, terlambat=[LATE]), None, TODAY)
        assert selection.late_count == 4 and selection.late_warning
        assert len(selection.orders) == 1

    def test_hasil_tidak_bisa_diubah(self):
        selection = select_recap(full(), None, TODAY)
        with pytest.raises(AttributeError):
            selection.is_empty = True  # type: ignore[misc]
