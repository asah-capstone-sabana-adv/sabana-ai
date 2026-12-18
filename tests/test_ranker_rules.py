"""The rule layers of `Ranker.rank` end to end: real model, real catalog snapshot, real thresholds.

Covers the alias capacity filter, the shop defaults for generic names without a size, and the twin
rule limited to capacity twins (`aliases.py`, `ambiguity.py`).
"""

import json
from pathlib import Path

import pytest

from app.config import APP_DIR
from app.matching.ranker import Ranker, load_ranker

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "catalog" / "catalog_snapshot.json"


@pytest.fixture(scope="module")
def catalog() -> list[dict]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["items"]


@pytest.fixture(scope="module")
def ranker() -> Ranker:
    return load_ranker(APP_DIR / "model")


def top(ranker: Ranker, raw: str, catalog: list[dict]) -> tuple[str, str]:
    """(top-1 item_id, decision) for one raw name."""
    out = ranker.rank(raw, catalog)
    return out[0][0], ranker.decide(out[0][1])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("tas gunung", "CAR-02"),
        ("carrier", "CAR-02"),
        ("gas kaleng", "MSK-10"),
    ],
)
def test_default_toko_auto(ranker, catalog, raw, expected):
    assert top(ranker, raw, catalog) == (expected, "auto")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("tas gunung 70L", "CAR-01"),  # the number keeps only the 70-85 L carrier of the alias
        ("carrier besar", "CAR-01"),  # a specific alias wins over the default
        ("refil gas kaleng", "MSK-10"),
        ("tabung gas", "MSK-11"),
        ("grill pan", "MSK-06"),
        ("paket grill pan", "MSK-07"),
        ("flysheet", "SLT-01"),
        ("flysheet 3x4", "SLT-02"),  # a size is written: no default
        ("tiang flysheet", "SLT-04"),
    ],
)
def test_top1(ranker, catalog, raw, expected):
    assert top(ranker, raw, catalog)[0] == expected


def test_kembaran_kapasitas_review_dengan_keduanya(ranker, catalog):
    out = ranker.rank("tenda kapasitas 2", catalog)

    assert {i for i, _ in out[:2]} == {"TND-05", "TND-06"}
    assert ranker.decide(out[0][1]) == "review"


def test_singkatan_ambigu_review(ranker, catalog):
    out = ranker.rank("sb", catalog)

    assert [i for i, _ in out[:2]] == ["TDR-01", "TDR-02"]
    assert ranker.decide(out[0][1]) == "review"


def test_nama_umum_tanpa_angka_tidak_dibatasi_kembaran(ranker, catalog):
    out = ranker.rank("meja lipat", catalog)

    assert out[0] == ranker._model_scores("meja lipat", catalog)[0]  # the model's own choice and score


def test_alias_pasti_kandidat_lain_di_bawahnya(ranker, catalog):
    out = ranker.rank("carrier", catalog)

    assert out[0] == ("CAR-02", 0.95)
    assert out[1][1] < out[0][1] and out[1][1] < ranker.t_auto
    assert [s for _, s in out] == sorted((s for _, s in out), reverse=True)
