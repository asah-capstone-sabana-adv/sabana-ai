"""Tests for look-alike candidates and capacity hints (`app/matching/ambiguity.py`)."""

import json
from pathlib import Path

import pytest

from app.matching.ambiguity import _kind_words, capacity_hint, find_twins, settle

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "catalog" / "catalog_snapshot.json"
T_AUTO, T_REVIEW = 0.90, 0.30


@pytest.fixture(scope="module")
def catalog() -> list[dict]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["items"]


@pytest.fixture(scope="module")
def bare(catalog) -> list[dict]:
    """The catalog without `category`, as some callers pass it."""
    return [{k: v for k, v in item.items() if k != "category"} for item in catalog]


class TestFindTwins:
    @pytest.mark.parametrize(
        ("raw", "top", "twin"),
        [
            ("tenda 4 orang warna krem", "TND-04", "TND-03"),
            ("tenda kapasitas 2", "TND-06", "TND-05"),
            ("tenda kapasitas 6", "TND-01", "TND-02"),
            ("tnd 6 org tenda", "TND-02", "TND-01"),
        ],
    )
    def test_kembaran_ditemukan(self, catalog, raw, top, twin):
        assert twin in find_twins(raw, top, catalog)

    @pytest.mark.parametrize(
        ("raw", "top"),
        [
            ("tabung gas", "MSK-10"),
            ("carrier", "CAR-01"),
            ("sleeping bag polar", "TDR-01"),
            ("sleepingbag polar 3", "TDR-01"),  # 3 is a quantity: the top does not explain it
            ("kompor", "MSK-04"),
            ("meja lipat", "FNT-03"),
        ],
    )
    def test_tanpa_angka_kapasitas_tidak_ada_kembaran(self, catalog, raw, top):
        assert find_twins(raw, top, catalog) == []

    @pytest.mark.parametrize(
        ("raw", "top"),
        [
            ("tenda prisma", "TND-07"),
            ("tenda molucas 6", "TND-01"),
            ("cooking set ds-300", "MSK-02"),
            ("kursi lipat mini", "FNT-01"),
            ("sleeping bag polar standar", "TDR-01"),
            ("lampu lentera", "LMP-01"),
            ("matras", "TDR-03"),
            ("gaiter", "PKN-04"),
            ("tongkat gunung", "AKS-01"),
            ("sb", "TDR-01"),
        ],
    )
    def test_nama_spesifik_tanpa_kembaran(self, catalog, raw, top):
        assert find_twins(raw, top, catalog) == []

    def test_kembaran_selalu_sekategori_dan_bukan_top(self, catalog):
        twins = find_twins("tenda 4 orang", "TND-04", catalog)

        assert "TND-04" not in twins
        assert all(item["category"] == "Tenda" for item in catalog if item["item_id"] in twins)
        assert "SLT-02" not in twins  # flysheet "Tenda" is another category

    def test_id_tidak_dikenal(self, catalog):
        assert find_twins("tenda", "XXX-99", catalog) == []


class TestKembaranTidakBocor:
    """Words that do not say what the item is must not make two items look alike."""

    def test_kata_setelah_pelengkap_bukan_jenis(self, catalog):
        assert find_twins("sepatu", "SPT-01", catalog) == []  # not "Gaiter Cover Pelindung Sepatu"
        assert find_twins("sepatu uk 43", "SPT-01", catalog) == []

    def test_isi_kurung_bukan_jenis(self, catalog):
        name = next(item["name"] for item in catalog if item["item_id"] == "MSK-07")

        assert "gas" not in _kind_words(name)  # "Gas" inside "Paket Grill Pan (Kompor + Pan + Gas)"
        assert "kompor" not in _kind_words(name)

    def test_pelengkap_bukan_kembaran_barang_induknya(self, catalog):
        assert "CAR-04" not in find_twins("carrier", "CAR-01", catalog)  # raincover
        assert "SLT-04" not in find_twins("flysheet", "SLT-01", catalog)  # tiang

    def test_flysheet_tanpa_ukuran_tanpa_kembaran(self, catalog):
        assert find_twins("flysheet", "SLT-01", catalog) == []  # the shop default decides, see aliases

    @pytest.mark.parametrize("raw", ["flysheet 3 x 3", "flysheet 3x3", "Flysheet 3 X 3 meter"])
    def test_ukuran_lengkap_membedakan(self, catalog, raw):
        assert find_twins(raw, "SLT-01", catalog) == []

    @pytest.mark.parametrize(
        ("raw", "top"),
        [("kursii lipat mini", "FNT-01"), ("refil gas kaleng", "MSK-10")],
    )
    def test_salah_ketik_kata_pembeda_tetap_membedakan(self, catalog, raw, top):
        assert find_twins(raw, top, catalog) == []

    def test_x4_jumlah_barang_bukan_ukuran(self, catalog):
        assert "TND-03" in find_twins("tenda kap 4 x4", "TND-04", catalog)


class TestTanpaKategori:
    """The ranker may get a catalog without `category` (see tests/test_ranker.py)."""

    def test_kembaran_memakai_kata_pertama_nama(self, bare):
        twins = find_twins("tenda 4 orang warna krem", "TND-04", bare)

        assert "TND-03" in twins
        assert "SLT-02" not in twins  # "Flysheet Tenda 3x4": other first word

    def test_petunjuk_kapasitas(self, bare):
        assert capacity_hint("carrier 60 liter", "CAR-01", bare) == "CAR-02"

    def test_settle_tidak_error(self, bare):
        out = settle("senter kepala", [("LMP-02", 0.99)], bare, T_AUTO, T_REVIEW)

        assert out == [("LMP-02", 0.99)]


class TestCapacityHint:
    def test_satu_satunya_kapasitas_yang_cocok(self, catalog):
        assert capacity_hint("carrier 60 liter", "CAR-01", catalog) == "CAR-02"

    def test_top1_sudah_cocok_tidak_ada_petunjuk(self, catalog):
        assert capacity_hint("carrier rei 70l", "CAR-01", catalog) is None

    def test_dua_alat_cocok_tidak_ada_petunjuk(self, catalog):
        assert capacity_hint("tenda prisma 2", "TND-07", catalog) is None

    def test_jumlah_barang_bukan_kapasitas(self, catalog):
        assert capacity_hint("matras 2", "TDR-03", catalog) is None

    def test_tanpa_angka(self, catalog):
        assert capacity_hint("carrier", "CAR-01", catalog) is None


class TestSettle:
    def run(self, catalog, raw, scored):
        return settle(raw, scored, catalog, T_AUTO, T_REVIEW)

    def test_auto_dengan_kembaran_turun_ke_review_dan_kembaran_tampil(self, catalog):
        scored = [("TND-04", 0.98), ("TND-03", 0.66), ("SLT-02", 0.10)]

        out = self.run(catalog, "tenda 4 orang warna krem", scored)

        assert out[0][0] == "TND-04" and T_REVIEW <= out[0][1] < T_AUTO
        assert out[1][0] == "TND-03"

    def test_kembaran_berskor_rendah_tetap_dinaikkan(self, catalog):
        scored = [("TND-01", 0.91), ("TND-04", 0.05), ("TND-02", 0.02)]

        out = self.run(catalog, "tenda kapasitas 6", scored)

        assert [i for i, _ in out[:2]] == ["TND-01", "TND-02"]
        assert out[0][1] < T_AUTO

    def test_skor_kedua_tinggi_tidak_menggeser_top1(self, catalog):
        scored = [("TND-04", 0.99), ("TND-03", 0.97)]

        out = self.run(catalog, "tenda 4 orang", scored)

        assert [i for i, _ in out] == ["TND-04", "TND-03"]
        assert out[0][1] < T_AUTO

    def test_nama_spesifik_tidak_berubah(self, catalog):
        scored = [("TND-07", 0.99), ("TND-03", 0.20)]

        assert self.run(catalog, "tenda prisma", scored) == scored

    def test_di_bawah_ambang_review_tidak_disentuh(self, catalog):
        scored = [("CAR-01", 0.15), ("CAR-02", 0.00)]

        assert self.run(catalog, "carier", scored) == scored

    def test_petunjuk_kapasitas_menjadikan_cocok_top1_dengan_review(self, catalog):
        out = self.run(catalog, "carrier 60 liter", [("CAR-01", 0.51), ("CAR-02", 0.06)])

        assert out[0][0] == "CAR-02" and T_REVIEW <= out[0][1] < T_AUTO

    def test_petunjuk_kapasitas_menahan_top1_salah_yang_yakin(self, catalog):
        out = self.run(catalog, "carrier 60 liter", [("CAR-01", 0.95), ("CAR-02", 0.06)])

        assert [i for i, _ in out[:2]] == ["CAR-02", "CAR-01"]
        assert out[0][1] < T_AUTO and out[1][1] >= T_REVIEW

    def test_urutan_menurun(self, catalog):
        out = self.run(catalog, "tenda kapasitas 2", [("TND-06", 0.93), ("TND-03", 0.03), ("TND-05", 0.01)])

        scores = [s for _, s in out]
        assert scores == sorted(scores, reverse=True)
        assert out[0][0] == "TND-06" and out[0][1] < T_AUTO
        assert "TND-05" in [i for i, _ in out[:3]]

    def test_nama_umum_tanpa_angka_tidak_dipaksa_review(self, catalog):
        scored = [("MSK-10", 0.93), ("MSK-07", 0.03), ("MSK-11", 0.01)]

        assert self.run(catalog, "tabung gas", scored) == scored

    def test_daftar_kosong(self, catalog):
        assert self.run(catalog, "tenda", []) == []