"""Tests for the alternative-item picker (`app/services/alternatives.py`).

Pure functions, so no backend and no LLM. The catalog is read from the snapshot in
`data/catalog/` (48 items); expectations name concrete items, so a changed catalog is the first
thing to check when one of these fails. Tests that go through FsClient are in
`tests/test_alternatives_fs.py`.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.schemas.extract import CatalogItem
from app.services.alternatives import (
    MAX_ALTERNATIVES,
    SHORTLIST_SIZE,
    Alternative,
    alternative_candidates,
    availability_from_stock,
    availability_on_date,
    parse_capacity,
    parse_measure,
    pick_alternatives,
    recommend_alternatives,
    score_alternative,
    shortlist_candidates,
)

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "catalog" / "catalog_snapshot.json"


@pytest.fixture(scope="module")
def catalog() -> dict[str, CatalogItem]:
    raw = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["items"]
    fields = ("item_id", "name", "category", "capacity", "price_per_day", "price_3day")
    return {r["item_id"]: CatalogItem(**{k: r.get(k) for k in fields}) for r in raw}


def everything_ready(catalog, units=5):
    return dict.fromkeys(catalog, units)


def ids(alternatives: list[Alternative]) -> list[str]:
    return [a.item_id for a in alternatives]


class TestParseCapacity:
    """The ticket rule: the largest number in the text, or None."""

    @pytest.mark.parametrize(("text", "want"), [
        ("4-5 Orang", 5),
        ("6-7 Orang", 7),
        ("60L", 60),
        ("60 Liter", 60),
        ("70-85 Liter", 85),
        ("2 Orang", 2),
        ("3x4 m", 4),
        ("10.000 mAh", 10000),
    ])
    def test_angka_terbesar(self, text, want):
        assert parse_capacity(text) == want

    @pytest.mark.parametrize("text", [None, "", "tanpa angka", "Besar"])
    def test_tanpa_angka(self, text):
        assert parse_capacity(text) is None


class TestParseMeasure:
    @pytest.mark.parametrize(("text", "value", "unit"), [
        ("4-5 Orang", 4.5, "orang"),
        ("2 Orang", 2.0, "orang"),
        ("70-85 Liter", 77.5, "liter"),
        ("60 Liter", 60.0, "liter"),
        ("3x4 m", 12.0, "dimensi"),
        ("4x6 m", 24.0, "dimensi"),
        ("10.000 mAh", 10000.0, "mah"),
        ("2 Meter", 2.0, "meter"),
        ("60L", 60.0, "liter"),
    ])
    def test_nilai_dan_satuan(self, text, value, unit):
        cap = parse_measure(text)
        assert cap is not None
        assert (cap.value, cap.unit) == (value, unit)

    @pytest.mark.parametrize("text", [None, "", "tanpa angka"])
    def test_tanpa_kapasitas(self, text):
        assert parse_measure(text) is None


class TestScore:
    def test_sama_besar_lebih_kecil(self):
        assert score_alternative(5, 5, 3) == (0, 0, -3)
        assert score_alternative(5, 7, 3) == (0, 2, -3)
        assert score_alternative(5, 2, 3) == (1, 3, -3)

    def test_kapasitas_tidak_diketahui(self):
        assert score_alternative(None, 5, 3) == (0, 0, -3)
        assert score_alternative(5, None, 3) == (0, 0, -3)

    def test_urutan_skor(self):
        scores = [score_alternative(5, c, 1) for c in (2, 10, 5, 7)]
        assert sorted(scores) == [
            score_alternative(5, 5, 1),
            score_alternative(5, 7, 1),
            score_alternative(5, 10, 1),
            score_alternative(5, 2, 1),
        ]


class TestPickAlternatives:
    def test_urutan_sesuai_skor_dan_maksimal_2(self, catalog):
        out = pick_alternatives(catalog["TND-03"], catalog.values(), everything_ready(catalog))
        # TND-04 has the same capacity; TND-01 and TND-02 tie, so the lower item_id wins
        assert out == ["TND-04", "TND-01"]
        assert len(out) == MAX_ALTERNATIVES == 2

    def test_stok_lebih_banyak_menang_saat_seri(self, catalog):
        out = pick_alternatives(catalog["TND-03"], catalog.values(), {"TND-01": 1, "TND-02": 3})
        assert out == ["TND-02", "TND-01"]

    def test_kapasitas_lebih_kecil_paling_akhir(self, catalog):
        out = pick_alternatives(
            catalog["TND-03"], catalog.values(), everything_ready(catalog), limit=10
        )
        assert set(out) == {"TND-01", "TND-02", "TND-04", "TND-05", "TND-06", "TND-07"}
        assert out[-2:] == ["TND-05", "TND-06"]  # the 2-person tents are smaller than 5

    def test_yang_tidak_boleh_dipilih(self, catalog):
        ready = {"TND-03": 5, "CAR-02": 9, "TND-04": 0, "TND-05": 1}
        # not itself, not another category, not stock 0
        assert pick_alternatives(catalog["TND-03"], catalog.values(), ready) == ["TND-05"]

    def test_hanya_kelebihan_kecil_bila_tidak_ada_lain(self, catalog):
        out = pick_alternatives(catalog["TND-03"], catalog.values(), {"TND-05": 9, "TND-07": 1})
        assert out == ["TND-07", "TND-05"]

    def test_tanpa_stok_kosong(self, catalog):
        assert pick_alternatives(catalog["TND-03"], catalog.values(), {}) == []

    def test_limit(self, catalog):
        ready = everything_ready(catalog)
        assert len(pick_alternatives(catalog["TND-03"], catalog.values(), ready, limit=1)) == 1
        assert pick_alternatives(catalog["TND-03"], catalog.values(), ready, limit=0) == []

    def test_katalog_boleh_berupa_iterator(self, catalog):
        out = pick_alternatives(catalog["TND-03"], iter(catalog.values()), {"TND-04": 1})
        assert out == ["TND-04"]

    def test_seri_dipecah_stok_terbanyak(self, catalog):
        mirror = CatalogItem(item_id="TND-99", name="Tenda Keluarga Malano 4.1 Biru",
                             category="Tenda", capacity="4-5 Orang", price_per_day=40000)
        items = [*catalog.values(), mirror]
        out = pick_alternatives(catalog["TND-03"], items, {"TND-04": 1, "TND-99": 9})
        assert out == ["TND-99", "TND-04"]


class TestShortlist:
    def test_maksimal_4_tanpa_melihat_stok(self, catalog):
        out = shortlist_candidates(catalog["TND-03"], catalog.values())
        assert len(out) == 4 == SHORTLIST_SIZE
        assert out == ["TND-04", "TND-01", "TND-02", "TND-07"]

    def test_tidak_memuat_dirinya_atau_kategori_lain(self, catalog):
        out = shortlist_candidates(catalog["TND-03"], catalog.values(), limit=10)
        assert "TND-03" not in out
        assert all(catalog[i].category == "Tenda" for i in out)

    def test_pilihan_akhir_selalu_ada_di_shortlist(self, catalog):
        ready = everything_ready(catalog)
        for item in catalog.values():
            short = shortlist_candidates(item, catalog.values())
            assert set(pick_alternatives(item, catalog.values(), ready)) <= set(short)

    def test_sedikit_calon(self, catalog):
        assert shortlist_candidates(catalog["CAR-02"], catalog.values()) == ["CAR-01"]


class TestTenda:
    def test_alasan(self, catalog):
        out = recommend_alternatives(catalog["TND-03"], catalog.values(), everything_ready(catalog))
        same, bigger = out
        assert same.reasons == ("jenis sama", "kapasitas sama", "lebih murah")
        assert bigger.reasons == ("jenis sama", "kapasitas lebih besar", "lebih murah")

    def test_kapasitas_lebih_kecil_punya_alasan(self, catalog):
        out = recommend_alternatives(
            catalog["TND-03"], catalog.values(), everything_ready(catalog), limit=10
        )
        smaller = next(a for a in out if a.item_id == "TND-05")
        assert "kapasitas lebih kecil" in smaller.reasons

    def test_stok_nol_dilewati(self, catalog):
        ready = everything_ready(catalog)
        ready["TND-04"] = 0
        out = recommend_alternatives(catalog["TND-03"], catalog.values(), ready)
        assert "TND-04" not in ids(out)
        assert ids(out)[0] == "TND-01"

    def test_stok_tidak_ada_dianggap_nol(self, catalog):
        out = recommend_alternatives(catalog["TND-03"], catalog.values(), {"TND-01": 2})
        assert ids(out) == ["TND-01"]
        assert out[0].ready == 2

    def test_sama_dengan_pick_alternatives(self, catalog):
        ready = {"TND-01": 1, "TND-02": 3, "TND-05": 4, "TND-07": 2}
        rec = recommend_alternatives(catalog["TND-03"], catalog.values(), ready)
        assert ids(rec) == pick_alternatives(catalog["TND-03"], catalog.values(), ready)


class TestJenisSama:
    def test_carrier_tidak_menyarankan_raincover_atau_daypack(self, catalog):
        out = pick_alternatives(catalog["CAR-02"], catalog.values(), everything_ready(catalog))
        assert out == ["CAR-01"]

    def test_aksesori_tidak_menyarankan_barang_induknya(self, catalog):
        assert pick_alternatives(catalog["CAR-04"], catalog.values(), everything_ready(catalog)) == []

    def test_powerbank_tanpa_pengganti(self, catalog):
        assert pick_alternatives(catalog["AKS-05"], catalog.values(), everything_ready(catalog)) == []

    def test_sleeping_bag_hanya_sleeping_bag(self, catalog):
        assert pick_alternatives(catalog["TDR-01"], catalog.values(), everything_ready(catalog)) == ["TDR-02"]

    def test_meja_bukan_kursi(self, catalog):
        assert pick_alternatives(catalog["FNT-03"], catalog.values(), everything_ready(catalog)) == ["FNT-04"]

    def test_gas_refill_dan_baru_saling_menggantikan(self, catalog):
        ready = everything_ready(catalog)
        assert pick_alternatives(catalog["MSK-10"], catalog.values(), ready) == ["MSK-11"]
        assert pick_alternatives(catalog["MSK-11"], catalog.values(), ready) == ["MSK-10"]

    def test_alat_makan_bukan_alat_kukus(self, catalog):
        assert pick_alternatives(catalog["MSK-09"], catalog.values(), everything_ready(catalog)) == []

    def test_flysheet_tanpa_tiang_dan_hammock(self, catalog):
        out = pick_alternatives(catalog["SLT-01"], catalog.values(), everything_ready(catalog))
        assert out == ["SLT-02", "SLT-03"]

    def test_tiang_flysheet_bukan_flysheet(self, catalog):
        assert pick_alternatives(catalog["SLT-04"], catalog.values(), everything_ready(catalog)) == []

    def test_cooking_set_dan_kompor(self, catalog):
        ready = everything_ready(catalog)
        assert set(pick_alternatives(catalog["MSK-02"], catalog.values(), ready)) == {"MSK-01", "MSK-03"}
        assert pick_alternatives(catalog["MSK-04"], catalog.values(), ready) == ["MSK-05"]


class TestComplementWords:
    """An accessory is not an alternative to the item it protects or holds."""

    def test_gaiter_dan_sepatu_bukan_alternatif(self, catalog):
        items = list(catalog.values())
        assert "SPT-01" not in shortlist_candidates(catalog["PKN-04"], items)
        assert "PKN-04" not in shortlist_candidates(catalog["SPT-01"], items)

    def test_jenis_dari_kata_di_nama_lain_tetap_cocok(self, catalog):
        items = list(catalog.values())
        assert "MSK-11" in shortlist_candidates(catalog["MSK-10"], items)  # refill gas -> gas baru
        assert "MSK-07" in shortlist_candidates(catalog["MSK-06"], items)  # grill pan -> paket grill


class TestAntarmuka:
    def test_batas_rekomendasi(self, catalog):
        ready = everything_ready(catalog)
        assert len(recommend_alternatives(catalog["TND-03"], catalog.values(), ready)) == 2
        assert len(recommend_alternatives(catalog["TND-03"], catalog.values(), ready, limit=1)) == 1
        assert recommend_alternatives(catalog["TND-03"], catalog.values(), ready, limit=0) == []

    def test_kandidat_tanpa_stok(self, catalog):
        pool = alternative_candidates(catalog["TND-03"], catalog.values())
        assert [i.item_id for i in pool][:3] == ["TND-04", "TND-01", "TND-02"]
        assert len(pool) == 6

    def test_harga_kosong_tidak_error(self, catalog):
        free = CatalogItem(item_id="TND-98", name="Tenda Tanpa Harga", category="Tenda",
                           capacity="4-5 Orang")
        out = recommend_alternatives(free, catalog.values(), everything_ready(catalog))
        assert out
        assert all("harga mirip" not in a.reasons for a in out)

    def test_hasil_beku(self, catalog):
        out = recommend_alternatives(catalog["TND-03"], catalog.values(), everything_ready(catalog))
        with pytest.raises(AttributeError):
            out[0].ready = 0  # type: ignore[misc]


class TestAvailability:
    def test_dari_stok_sekarang(self):
        stocks = {"A-1": SimpleNamespace(ready=3), "A-2": SimpleNamespace(ready=0)}
        assert availability_from_stock(stocks) == {"A-1": 3, "A-2": 0}

    def test_dari_stok_tanggal(self):
        stocks = {"A-1": SimpleNamespace(available=4)}
        assert availability_on_date(stocks) == {"A-1": 4}

    def test_kosong(self):
        assert availability_from_stock({}) == {}
        assert availability_on_date({}) == {}


class TestInvarian:
    """Holds for every item of the real catalog."""

    def test_semua_item(self, catalog):
        ready = everything_ready(catalog)
        for item in catalog.values():
            out = recommend_alternatives(item, catalog.values(), ready, limit=10)
            assert item.item_id not in ids(out)
            assert len(set(ids(out))) == len(out)
            for alt in out:
                assert catalog[alt.item_id].category == item.category
                assert alt.ready > 0
                assert alt.reasons[0] == "jenis sama"
            assert len(pick_alternatives(item, catalog.values(), ready)) <= MAX_ALTERNATIVES
            assert len(shortlist_candidates(item, catalog.values())) <= SHORTLIST_SIZE

    def test_tanpa_stok_tidak_ada_saran(self, catalog):
        for item in catalog.values():
            assert pick_alternatives(item, catalog.values(), {}) == []
            assert recommend_alternatives(item, catalog.values(), {}) == []