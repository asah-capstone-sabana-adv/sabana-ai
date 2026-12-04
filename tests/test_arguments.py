"""Tests for argument extraction (`app/services/arguments.py`, ASST-06).

Item tests use a fake matcher with fixed scores, so they do not load the Model B artifact.
today is Wednesday 2026-12-02, as in the labeled data. Remove the module-level skip when
ASST-06 starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-06: argument extraction not implemented yet")


class TestAlat:
    def test_satu_alat(self):
        """One auto match gives one mention with one id."""

    def test_dua_alat_dengan_penghubung(self):
        """"tenda 4 orang sama sb": two mentions in sentence order."""

    def test_koma_dan_dan(self):
        """Commas and "dan" split mentions too."""

    def test_tanpa_penghubung(self):
        """"flysheet 3x3 hammock": two mentions by greedy longest match."""

    def test_rentang_terpanjang_dulu(self):
        """"flysheet 3x3" is kept whole, not cut to "flysheet"."""

    def test_review_beri_kandidat(self):
        """A review score gives two or three candidates scoring at least AMBIGUOUS_MIN."""

    def test_tidak_ditemukan_tetap_disebut(self):
        """A not_found segment stays as a mention with empty item_ids."""

    def test_kata_tanya_dibuang(self):
        """"stok", "brp", "ready" are not part of raw_name."""


class TestTanggal:
    def test_tabel_tanggal(self):
        """Every row of the date table in the spec, with today 2026-12-02."""

    def test_minggu_ini_bukan_hari_minggu(self):
        """"minggu ini" reads as Monday-Sunday, not as Sunday."""


class TestKode:
    def test_variasi_kode(self):
        """"ORD-202612-0007", "ord 202612 7", "ORD202612007", and no code."""


class TestStatus:
    def test_tabel_status(self):
        """Every row of the status table in the spec."""

    def test_pertanyaan_tanggal_tanpa_status(self):
        """"kapan Yoga balikin": status None."""

    def test_status_paling_awal(self):
        """Two status words: the earliest one wins."""


class TestNama:
    def test_atas_nama(self):
        """"pesanan atas nama Rani" -> "Rani"."""

    def test_huruf_kapital_di_tengah(self):
        """"barang yg dibawa Rendra apa" -> "Rendra"."""

    def test_kata_pertama_dengan_kata_kerja(self):
        """"Rendra nyewa apa aja" -> "Rendra"."""

    def test_kata_alat_bukan_nama(self):
        """"stok tenda 4 orang" -> None."""

    def test_ord_bukan_nama(self):
        """"ORD-202612-0007 udah diambil" -> None."""


class TestRangkaian:
    def test_hanya_slot_fungsi(self):
        """extract_args for cari_stok fills items only."""
