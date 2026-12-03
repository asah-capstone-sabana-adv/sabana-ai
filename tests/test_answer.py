"""Tests for template answers (`app/services/answer.py`, ASST-09).

Inputs are built by hand from the shapes in `app/schemas/assistant_internal.py`, so no backend
is needed. Remove the module-level skip when ASST-09 starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-09: template answers not implemented yet")


class TestStok:
    def test_satu_alat_satu_kalimat(self):
        """One item: one sentence with the ready count, one card row 'ready N · kotor N ...'."""

    def test_lima_alat_lima_kalimat(self):
        """Five items: five sentences, five rows, not truncated."""

    def test_lebih_dari_lima_alat_sebut_yang_belum_dicek(self):
        """Seven items: five answered, one extra sentence names the two unchecked ones."""

    def test_alat_ambigu_tampilkan_semua_kandidat(self):
        """Ambiguous mention ("sb"): every candidate (at most 3) gets a row."""

    def test_kondisi_nol_tidak_ditampilkan(self):
        """Conditions with zero units are left out of the row text."""


class TestInfoAlat:
    def test_harga_dan_kapasitas(self):
        """Price per day and 3-day price in rupiah format, plus capacity when present."""

    def test_harga_kosong(self):
        """A catalog item without price fields is answered without inventing a price."""


class TestRekap:
    def test_total_dan_urutan_terlambat_dulu(self):
        """Sentence carries the totals; rows put late orders first, then nearest pickup."""

    def test_lebih_dari_lima_baris_dipotong(self):
        """Twelve orders: five rows, total_rows 12, truncated true."""

    def test_rekap_kosong(self):
        """No orders on that day: a valid answer, not an error."""


class TestPesanan:
    def test_kode_pesanan_dengan_jaminan(self):
        """One order: status, dates, short customer name, items, collateral type and status."""

    def test_hasil_kosong(self):
        """No matching order: "tidak ditemukan" answer with status answered."""


class TestStatusLain:
    def test_clarify_rejected_error_satu_kalimat(self):
        """clarify, rejected, and error answers are one sentence each."""


class TestFormat:
    def test_format_rupiah(self):
        """50000 -> "Rp50.000"; 1250000 -> "Rp1.250.000"."""

    def test_format_tanggal(self):
        """2026-12-05 -> "5 Des"."""
