"""Tests for the argument policy (`app/services/policy.py`, ASST-07).

The policy is a pure function, so cases are written as tables with pytest.mark.parametrize.
Remove the module-level skip when ASST-07 starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-07: argument policy not implemented yet")


class TestAlat:
    def test_tanpa_alat_clarify(self):
        """No items: CLARIFY, NO_ITEMS."""

    def test_alat_tidak_ditemukan_clarify(self):
        """One item without ids: CLARIFY, ITEM_NOT_FOUND."""

    def test_sebagian_ditemukan_beri_tombol(self):
        """One found and one not found: CLARIFY with a button for the found item."""

    def test_ambigu_lanjut(self):
        """An ambiguous mention with two candidates proceeds."""

    def test_lebih_dari_lima_id_dipotong(self):
        """Six ids: three mentions kept, the fourth listed in unchecked_items."""

    def test_sebutan_tidak_dipotong_di_tengah(self):
        """A mention whose candidates exceed the remaining quota goes wholly to unchecked_items."""


class TestTanggal:
    def test_kosong_jadi_hari_ini(self):
        """No dates: both ends become today."""

    def test_satu_tanggal(self):
        """Only date_from: date_to equals date_from."""

    def test_terbalik_ditukar(self):
        """date_to before date_from: swapped."""

    def test_lebih_dari_31_hari(self):
        """A 40-day range: CLARIFY, DATE_RANGE_TOO_WIDE."""

    def test_beberapa_hari(self):
        """A 7-day range follows decision D1 of the spec."""

    def test_terlalu_jauh(self):
        """A date more than a year from today: CLARIFY, DATE_RANGE_TOO_WIDE."""


class TestPesanan:
    def test_tanpa_kunci_clarify(self):
        """No code, status, or name: CLARIFY, NO_ORDER_KEY."""

    def test_kode_dirapikan(self):
        """"ord 202612 7" proceeds as "ORD-202612-7"."""

    def test_kode_salah_clarify(self):
        """"ORD-12": CLARIFY, BAD_ORDER_CODE."""

    def test_status_saja_lanjut(self):
        """Status only proceeds."""


class TestUmum:
    def test_fungsi_di_luar_daftar_ditolak(self):
        """An unknown function: REJECT, UNKNOWN_FUNCTION."""

    def test_args_pemanggil_tidak_berubah(self):
        """check_arguments returns a copy and leaves the caller's AssistantArgs untouched."""
