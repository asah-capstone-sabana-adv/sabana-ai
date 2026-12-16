"""The steps around the classifier in `Ranker.rank`, with the classifier scores patched in."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.matching.ranker import Ranker

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "catalog" / "catalog_snapshot.json"


@pytest.fixture(scope="module")
def catalog() -> list[dict]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["items"]


def ranker() -> Ranker:
    return Ranker(model=None, t_auto=0.90, t_review=0.30, top_k=10, version="test")


def rank(raw_name: str, scored: list[tuple[str, float]], catalog: list[dict]):
    with patch.object(Ranker, "_model_scores", return_value=scored) as model:
        return ranker().rank(raw_name, catalog), model


def test_angka_dieja_diubah_sebelum_classifier(catalog):
    _, model = rank("tenda empat orang", [("TND-04", 0.5)], catalog)

    assert model.call_args.args[0] == "tenda 4 orang"


def test_satu_alias_dipakai_apa_adanya(catalog):
    out, _ = rank("carrier sedang", [("CAR-01", 0.99), ("CAR-02", 0.20)], catalog)

    assert out[0][0] == "CAR-02"
    assert ranker().decide(out[0][1]) == "auto"  # "carrier" alone would have a twin, "sedang" decides


def test_alias_ambigu_review_dengan_urutan_daftar(catalog):
    out, _ = rank("sb", [("TDR-02", 0.40), ("TDR-01", 0.32)], catalog)

    assert [i for i, _ in out[:2]] == ["TDR-01", "TDR-02"]
    assert ranker().decide(out[0][1]) == "review"


def test_kembaran_membuat_auto_menjadi_review(catalog):
    out, _ = rank("tenda kapasitas 6", [("TND-01", 0.91), ("TND-04", 0.05), ("TND-02", 0.02)], catalog)

    assert [i for i, _ in out[:2]] == ["TND-01", "TND-02"]
    assert ranker().decide(out[0][1]) == "review"


def test_nama_spesifik_tetap_auto(catalog):
    out, _ = rank("tenda prisma", [("TND-07", 0.99), ("TND-03", 0.20)], catalog)

    assert out[0] == ("TND-07", 0.99)
    assert ranker().decide(out[0][1]) == "auto"