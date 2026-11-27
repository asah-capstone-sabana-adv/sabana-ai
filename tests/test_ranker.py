"""
Pemuat dan pemakai ranker (app/matching/ranker.py).

Memakai artefak sungguhan di app/model untuk jalur normal. Untuk jalur gagal, config disalin
ke folder sementara lalu diubah; `load_ranker` memeriksa config sebelum memuat artefak,
sehingga folder sementara itu tidak perlu berisi `ranker.joblib`.
"""

import json

import pytest

from app.config import APP_DIR
from app.matching.features import FEATURE_NAMES
from app.matching.ranker import Ranker, get_ranker, load_ranker, ranker_loaded

MODEL_DIR = APP_DIR / "model"

CATALOG = [
    {"item_id": "LMP-02", "name": "Senter Kepala Headlamp (Exclude Baterai)", "capacity": None},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "capacity": None},
    {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "capacity": "4-5 Orang"},
]


def write_config(tmp_path, **changes) -> None:
    """Salin config sungguhan ke tmp_path dengan sebagian nilai diganti."""
    cfg = json.loads((MODEL_DIR / "ranker_config.json").read_text(encoding="utf-8"))
    cfg.update(changes)
    (tmp_path / "ranker_config.json").write_text(json.dumps(cfg), encoding="utf-8")


# ---------- memuat ----------
def test_memuat_artefak_dan_ambang_terkunci():
    ranker = load_ranker(MODEL_DIR)

    assert ranker.version == "hgb-v2"
    assert (ranker.t_auto, ranker.t_review) == (0.90, 0.30)
    assert ranker.top_k == 10


def test_get_ranker_memakai_satu_instance_dan_tercatat_termuat():
    # conftest.py sudah memuat ranker sekali sebelum tes jalan
    assert get_ranker() is get_ranker()
    assert ranker_loaded() is True


def test_urutan_fitur_berbeda_ditolak(tmp_path):
    write_config(tmp_path, feature_names=list(reversed(FEATURE_NAMES)))

    with pytest.raises(ValueError, match="tidak cocok"):
        load_ranker(tmp_path)


@pytest.mark.parametrize(
    ("t_review", "t_auto"),
    [(0.90, 0.30), (0.50, 0.50), (0.0, 0.90), (0.30, 1.2)],
)
def test_ambang_tidak_valid_ditolak(tmp_path, t_review, t_auto):
    write_config(tmp_path, t_review=t_review, t_auto=t_auto)

    with pytest.raises(ValueError, match="Ambang tidak valid"):
        load_ranker(tmp_path)


def test_artefak_hilang_gagal_dimuat(tmp_path):
    write_config(tmp_path)  # config valid, tetapi ranker.joblib tidak ada

    with pytest.raises(FileNotFoundError):
        load_ranker(tmp_path)


# ---------- memakai ----------
def test_rank_mengembalikan_skor_0_sampai_1_urut_menurun():
    ranked = get_ranker().rank("senter kepala", CATALOG)

    scores = [score for _, score in ranked]
    assert ranked[0][0] == "LMP-02"
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= score <= 1.0 for score in scores)
    assert {item_id for item_id, _ in ranked} <= {item["item_id"] for item in CATALOG}


def test_rank_katalog_kosong_mengembalikan_daftar_kosong():
    assert get_ranker().rank("senter kepala", []) == []


@pytest.mark.parametrize(
    ("score", "decision"),
    [(1.0, "auto"), (0.90, "auto"), (0.8999, "review"), (0.30, "review"), (0.2999, "not_found"), (0.0, "not_found")],
)
def test_decide_memakai_ambang_inklusif(score, decision):
    ranker = Ranker(model=None, t_auto=0.90, t_review=0.30, top_k=10, version="test")

    assert ranker.decide(score) == decision
