"""Tests for the FS client (`app/services/fs_client.py`, ASST-08).

FS is replaced by `httpx.MockTransport` serving JSON fixtures from `tests/fixtures/fs/`, which
copy the FS response shapes including sensitive fields, so the whitelist can be checked.
Remove the module-level skip when ASST-08 starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-08: FS client not implemented yet")


class TestStok:
    def test_ready_dikurangi_disewa_dan_disiapkan(self):
        """ready = stok_tersedia - DIAMBIL quantity - DISIAPKAN quantity."""

    def test_ready_tidak_negatif(self):
        """More units in orders than in stock: ready is 0."""

    def test_alat_404_tidak_masuk_hasil(self):
        """An unknown item is left out; the other items are still returned."""

    def test_semua_halaman_pesanan_dibaca(self):
        """DIAMBIL orders spread over two pages are all counted."""

    def test_halaman_gagal_jadi_galat(self):
        """A failing second page raises FsError instead of returning a too-high ready."""

    def test_lebih_dari_lima_halaman_incomplete(self):
        """More than MAX_PAGES pages raises FsError(INCOMPLETE)."""


class TestPesananPerKode:
    def test_kode_lengkap_ditemukan(self):
        """ORD-202612-0007 found on the first call."""

    def test_kode_pendek_diisi_nol(self):
        """ORD-202612-007 returns 404, then ORD-202612-0007 is found."""

    def test_kode_tidak_ada_hasil_kosong(self):
        """Both calls 404: orders [] and total 0, no error."""

    def test_tanpa_jaminan(self):
        """An order JSON without the collateral key gives collateral_type None."""


class TestPesananPerNama:
    def test_cocok_nomor_hp_saja_dibuang(self):
        """q matches the phone number but not the name: the order is dropped."""

    def test_cocok_awal_kata(self):
        """"Rani" matches "Rani Saputri" but not "Maharani"."""

    def test_lebih_dari_lima_dipotong_terlambat_dulu(self):
        """Seven matches: five shown, total 7, late orders first."""


class TestPesananPerStatus:
    def test_total_dari_pagination(self):
        """total comes from pagination.total_items; one page of five is read."""


class TestRekap:
    def test_ringkasan_dan_grup(self):
        """Summary totals and the four groups are read; late orders sorted first."""


class TestSaringan:
    def test_tanpa_data_pribadi(self):
        """Results never contain phone numbers, notes, costs, or full customer names."""

    def test_nama_dipendekkan(self):
        """shorten_name cases from the spec table."""

    def test_days_late(self):
        """DIAMBIL two days past return: 2; DIKEMBALIKAN or not yet due: None."""


class TestGalat:
    def test_401_auth(self):
        """401 or 403 raises FsError(AUTH)."""

    def test_422_invalid(self):
        """422 raises FsError(INVALID)."""

    def test_timeout_unavailable(self):
        """Timeout, 5xx, or broken JSON raises FsError(UNAVAILABLE)."""

    def test_header_token_terkirim(self):
        """Every request carries Authorization: Bearer <token>."""

    def test_token_dan_nama_tidak_masuk_log(self):
        """Neither the token nor the customer name appears in log output."""
