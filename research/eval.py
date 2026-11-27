"""
Metrik evaluasi pencocokan nama alat dari berkas prediksi (`research/predict.py`).

Keputusan per baris memakai skor kandidat teratas (`decide`): skor >= `t_auto` dicocokkan
otomatis, skor >= `t_review` perlu dicek pegawai, selain itu tidak ditemukan. `evaluate`
menghitung top-1, top-3, presisi dan wrong-auto, porsi perlu dicek, `review_hit3`, recall
barang di luar daftar, penolakan keliru, dan latensi; setiap nilai disertai penyebutnya (`n`).
"""

import json
import statistics
from collections import defaultdict
from pathlib import Path


def load_predictions(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    for r in rows:
        r["candidates"] = sorted(r["candidates"], key=lambda c: c["score"], reverse=True)
    return rows


def decide(row: dict, t_auto: float, t_review: float) -> tuple[str, str | None]:
    cands = row["candidates"]
    score = cands[0]["score"] if cands else 0.0
    if score >= t_auto:
        return "auto", cands[0]["item_id"]
    if score >= t_review:
        return "review", None
    return "not_found", None

def rate(num: int, den: int) -> dict:
    value = num / den if den > 0 else None
    return {"value": value, "n": den}


def percentile(values: list[float], q: float) -> float | None:
    # persentil ke-q (0..1) lewat statistics.quantiles; None bila kosong, nilai itu sendiri bila hanya satu
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    quantiles = statistics.quantiles(values, n=100)
    index = int(q * 100) - 1
    return quantiles[index]


def evaluate(rows: list[dict], t_auto: float, t_review: float) -> dict[str, dict]:
    # 1. satu catatan per baris
    scored = []
    for row in rows:
        ids = [c["item_id"] for c in row["candidates"]]
        gold = row["gold_item_id"]
        decision, predicted = decide(row, t_auto, t_review)
        scored.append({
            "gold": gold,
            "in_catalog": gold is not None,
            "decision": decision,
            "predicted": predicted,
            "top1": bool(ids) and ids[0] == gold,
            "top3": gold in ids[:3],
        })

    # 2. kelompok penyebut
    in_cat = [s for s in scored if s["in_catalog"]]
    gold_null = [s for s in scored if not s["in_catalog"]]
    auto = [s for s in scored if s["decision"] == "auto"]
    review = [s for s in scored if s["decision"] == "review"]
    review_gold = [s for s in review if s["in_catalog"]]
    wrong_auto = [s for s in auto if s["predicted"] != s["gold"]]
    latencies = [r["latency_ms"] for r in rows if "latency_ms" in r]

    # 3. tiap metrik = rate(yang memenuhi syarat, ukuran kelompok)
    return {
        "top1": rate(sum(s["top1"] for s in in_cat), len(in_cat)),
        "top3": rate(sum(s["top3"] for s in in_cat), len(in_cat)),
        "auto_precision": rate(len(auto) - len(wrong_auto), len(auto)),
        "wrong_auto_rate": rate(len(wrong_auto), len(scored)),
        "review_rate": rate(len(review), len(scored)),
        "review_hit3": rate(sum(s["top3"] for s in review_gold), len(review_gold)),
        "not_found_recall": rate(sum(s["decision"] == "not_found" for s in gold_null), len(gold_null)),
        "false_rejection_rate": rate(sum(s["decision"] == "not_found" for s in in_cat), len(in_cat)),
        "latency_p50": {"value": percentile(latencies, 0.50), "n": len(latencies)},
        "latency_p95": {"value": percentile(latencies, 0.95), "n": len(latencies)},
    }
    

def evaluate_slices(rows, key_fn, t_auto, t_review) -> dict[str, dict]:
    groups = defaultdict(list)
    for row in rows:
        groups[key_fn(row)].append(row)
    return {k: evaluate(g, t_auto, t_review) for k, g in sorted(groups.items())}


def format_report(result: dict[str, dict]) -> str:
    lines = [f"{'metrik':24} {'nilai':>8} {'n':>6}"]
    for name, m in result.items():
        value = "-" if m["value"] is None else f"{m['value']:.3f}"
        lines.append(f"{name:24} {value:>8} {m['n']:>6}")
    return "\n".join(lines)
    