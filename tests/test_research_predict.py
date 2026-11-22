# tests/test_research_predict.py
import json

import pytest

from research.data import load_pairs
from research.eval import evaluate, load_predictions
from research.predict import run

CATALOG = [
    {"item_id": "A", "name": "Alpha", "is_active": True},
    {"item_id": "B", "name": "Beta", "is_active": True},
]
ROWS = [
    {"chat_id": "c1", "line_idx": 0, "split": "val", "kind": "format_toko", "tags": [],
     "raw_name": "alpha", "gold_item_id": "A", "ambiguous": False, "note": None},
    {"chat_id": "c1", "line_idx": 1, "split": "val", "kind": "format_toko", "tags": [],
     "raw_name": "gamma", "gold_item_id": None, "ambiguous": False, "note": "tidak_ada"},
]  # fmt: skip


def fake_match(raw_name, catalog):
    # sengaja tidak urut, supaya pengurutan di run() ikut teruji
    return [("B", 0.2), ("A", 0.9)] if raw_name == "alpha" else [("B", 0.1)]


def test_run_mengurutkan_dan_membawa_metadata():
    preds = run(fake_match, CATALOG, ROWS)

    assert [c["item_id"] for c in preds[0]["candidates"]] == ["A", "B"]
    assert preds[0]["gold_item_id"] == "A"
    assert preds[1]["note"] == "tidak_ada"
    assert preds[0]["kind"] == "format_toko"
    assert preds[0]["latency_ms"] >= 0


def test_run_menulis_berkas_yang_terbaca_eval(tmp_path):
    out = tmp_path / "pred.jsonl"

    run(fake_match, CATALOG, ROWS, out=out)
    rows = load_predictions(out)
    result = evaluate(rows, t_auto=0.8, t_review=0.4)

    assert len(rows) == 2
    assert result["top1"] == {"value": 1.0, "n": 1}
    assert result["not_found_recall"] == {"value": 1.0, "n": 1}  # 0.1 < t_review


def test_run_membatasi_top_k():
    preds = run(lambda r, c: [("A", 0.9), ("B", 0.8)], CATALOG, ROWS[:1], top_k=1)

    assert len(preds[0]["candidates"]) == 1


def test_run_menolak_item_di_luar_katalog():
    with pytest.raises(ValueError, match="di luar katalog"):
        run(lambda r, c: [("ZZZ", 0.5)], CATALOG, ROWS[:1])


@pytest.mark.parametrize("score", [-0.1, 1.5])
def test_run_menolak_skor_di_luar_0_sampai_1(score):
    with pytest.raises(ValueError, match="skor"):
        run(lambda r, c: [("A", score)], CATALOG, ROWS[:1])


def test_load_pairs_part_tidak_valid():
    with pytest.raises(ValueError):
        load_pairs("dev")


def test_load_pairs_per_bagian_menjumlah_ke_total():
    total = len(load_pairs())

    assert sum(len(load_pairs(p)) for p in ("train", "val", "test")) == total
    assert json.dumps(load_pairs("val")[0])  # baris bisa diserialisasi
