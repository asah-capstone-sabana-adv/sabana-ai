# tests/test_eval.py
import pytest

from research.eval import (
    decide,
    evaluate,
    evaluate_slices,
    load_predictions,
    percentile,
)


def C(*pairs):
    """Bantu menulis kandidat: C(("A", 0.9), ("B", 0.3))"""
    return [{"item_id": i, "score": s} for i, s in pairs]


# Ambang yang dipakai semua tes di bawah
T_AUTO, T_REVIEW = 0.8, 0.4

ROWS = [
    {"chat_id": "c1", "gold_item_id": "A", "candidates": C(("A", 0.95), ("B", 0.30)), "latency_ms": 1.0},
    {"chat_id": "c1", "gold_item_id": "B", "candidates": C(("A", 0.90), ("B", 0.85)), "latency_ms": 2.0},
    {"chat_id": "c2", "gold_item_id": "C", "candidates": C(("D", 0.60), ("C", 0.55), ("E", 0.10)), "latency_ms": 3.0},
    {"chat_id": "c2", "gold_item_id": None, "candidates": C(("A", 0.30)), "latency_ms": 4.0},
    {"chat_id": "c3", "gold_item_id": None, "candidates": C(("B", 0.85)), "latency_ms": 5.0},
    {"chat_id": "c3", "gold_item_id": "D", "candidates": C(("D", 0.20)), "latency_ms": 6.0},
]


# ---------- decide ----------
@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0.80, "auto"),        # tepat di ambang atas masuk auto
        (0.79, "review"),
        (0.40, "review"),      # tepat di ambang bawah masuk review
        (0.39, "not_found"),
    ],
)
def test_decide_batas_ambang(score, expected):
    row = {"candidates": C(("X", score))}

    assert decide(row, T_AUTO, T_REVIEW)[0] == expected


def test_decide_auto_membawa_item_id_teratas():
    row = {"candidates": C(("X", 0.9), ("Y", 0.5))}

    assert decide(row, T_AUTO, T_REVIEW) == ("auto", "X")


def test_decide_tanpa_kandidat_not_found():
    assert decide({"candidates": []}, T_AUTO, T_REVIEW) == ("not_found", None)


# ---------- evaluate (enam baris) ----------
def test_top1_dan_top3():
    r = evaluate(ROWS, T_AUTO, T_REVIEW)

    assert r["top1"] == {"value": 0.5, "n": 4}
    assert r["top3"] == {"value": 1.0, "n": 4}


def test_auto_dan_wrong_auto():
    r = evaluate(ROWS, T_AUTO, T_REVIEW)

    assert r["auto_precision"]["value"] == pytest.approx(1 / 3)
    assert r["auto_precision"]["n"] == 3
    assert r["wrong_auto_rate"]["value"] == pytest.approx(2 / 6)
    assert r["wrong_auto_rate"]["n"] == 6


def test_auto_pada_barang_tidak_ada_dihitung_salah():
    # baris 5: gold None tetapi diputuskan auto, harus dihitung salah
    rows = [ROWS[4]]

    r = evaluate(rows, T_AUTO, T_REVIEW)

    assert r["auto_precision"] == {"value": 0.0, "n": 1}
    assert r["wrong_auto_rate"] == {"value": 1.0, "n": 1}


def test_review():
    r = evaluate(ROWS, T_AUTO, T_REVIEW)

    assert r["review_rate"]["value"] == pytest.approx(1 / 6)
    assert r["review_rate"]["n"] == 6
    assert r["review_hit3"] == {"value": 1.0, "n": 1}


def test_barang_tidak_ada():
    r = evaluate(ROWS, T_AUTO, T_REVIEW)

    assert r["not_found_recall"] == {"value": 0.5, "n": 2}
    assert r["false_rejection_rate"] == {"value": 0.25, "n": 4}


def test_latensi():
    r = evaluate(ROWS, T_AUTO, T_REVIEW)

    assert r["latency_p50"]["value"] == pytest.approx(3.5)
    assert r["latency_p50"]["n"] == 6


# ---------- kasus tepi ----------
def test_daftar_kosong_tidak_error():
    r = evaluate([], T_AUTO, T_REVIEW)

    assert r  # ada metrik yang dikembalikan
    for name, metric in r.items():
        assert metric == {"value": None, "n": 0}, name


def test_percentile_satu_nilai():
    assert percentile([3.0], 0.5) == 3.0


def test_percentile_kosong_none():
    assert percentile([], 0.5) is None


def test_slices_memisahkan_kelompok():
    result = evaluate_slices(ROWS, lambda r: r["chat_id"], T_AUTO, T_REVIEW)

    assert list(result) == ["c1", "c2", "c3"]
    assert result["c1"]["wrong_auto_rate"] == {"value": 0.5, "n": 2}
    assert result["c3"]["not_found_recall"] == {"value": 0.0, "n": 1}


# ---------- load_predictions (bug yang tadi lolos) ----------
def test_load_predictions_mengurutkan_kandidat(tmp_path):
    path = tmp_path / "pred.jsonl"
    # sengaja ditulis tidak urut: B (0.2) lebih dulu dari A (0.9)
    path.write_text(
        '{"chat_id": "c", "gold_item_id": "A", '
        '"candidates": [{"item_id": "B", "score": 0.2}, {"item_id": "A", "score": 0.9}]}\n',
        encoding="utf-8",
    )

    rows = load_predictions(path)

    assert rows[0]["candidates"][0]["item_id"] == "A"
    assert [c["item_id"] for c in rows[0]["candidates"]] == ["A", "B"]


def test_load_predictions_melewati_baris_kosong(tmp_path):
    path = tmp_path / "pred.jsonl"
    path.write_text(
        '{"chat_id": "c1", "gold_item_id": null, "candidates": []}\n\n'
        '{"chat_id": "c2", "gold_item_id": null, "candidates": []}\n',
        encoding="utf-8",
    )

    assert len(load_predictions(path)) == 2
