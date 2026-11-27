"""
Jalankan sebuah `match()` pada pasangan data dan tulis file prediksi untuk research/eval.py.

Kontrak `match()`:
    match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]
    - mengembalikan [(item_id, skor), ...] urut menurun menurut skor, minimal 3 bila ada
    - skor 0 sampai 1, dan semua item_id berasal dari `catalog`
    - tidak ada kandidat yang masuk akal: boleh daftar kosong

Pakai (di notebook):
    from research.data import EVAL_ACTIVE_ONLY, load_catalog, load_pairs
    from research.predict import run
    from research.eval import evaluate, format_report

    catalog = load_catalog(active_only=EVAL_ACTIVE_ONLY)
    preds = run(match, catalog, load_pairs("val"), out="research/predictions/fuzzy_val.jsonl")
    print(format_report(evaluate(preds, t_auto=0.90, t_review=0.30)))
"""

import json
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

MatchFn = Callable[[str, list[dict]], list[tuple[str, float]]]

# metadata yang dibawa ke file prediksi agar irisan (kind, ambigu, tag) bisa dihitung
_CARRY = ("chat_id", "line_idx", "split", "kind", "tags", "ambiguous", "note")


def _validate(candidates: list[tuple[str, float]], valid_ids: set[str], raw_name: str) -> None:
    for item_id, score in candidates:
        if item_id not in valid_ids:
            raise ValueError(f"match({raw_name!r}) mengembalikan item_id di luar katalog: {item_id!r}")
        if not 0.0 <= score <= 1.0:
            raise ValueError(f"match({raw_name!r}) skor di luar 0..1: {score!r} untuk {item_id}")


def run(
    match_fn: MatchFn,
    catalog: list[dict],
    rows: list[dict],
    *,
    out: str | Path | None = None,
    top_k: int = 5,
) -> list[dict]:
    """
    Kembalikan baris prediksi (format yang dibaca research/eval.py). Jika `out`
    diisi, ditulis juga sebagai JSONL.
    """
    valid_ids = {item["item_id"] for item in catalog}
    predictions: list[dict] = []
    for row in rows:
        started = perf_counter()
        candidates = match_fn(row["raw_name"], catalog)
        latency_ms = (perf_counter() - started) * 1000
        _validate(candidates, valid_ids, row["raw_name"])
        ordered = sorted(candidates, key=lambda c: c[1], reverse=True)[:top_k]
        predictions.append(
            {
                **{k: row[k] for k in _CARRY if k in row},
                "raw_name": row["raw_name"],
                "gold_item_id": row["gold_item_id"],
                "candidates": [{"item_id": i, "score": s} for i, s in ordered],
                "latency_ms": latency_ms,
            }
        )

    if out is not None:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for pred in predictions:
                f.write(json.dumps(pred, ensure_ascii=False) + "\n")
    return predictions
