"""Evaluasi test SEKALI dengan model dan ambang terkunci. Jangan dijalankan ulang untuk menyetel apa pun."""
import json
from pathlib import Path

import joblib

from research.data import EVAL_ACTIVE_ONLY, load_catalog, load_pairs
from research.eval import evaluate, format_report
from research.matchers.ranker import make_match
from research.predict import run

OUT = Path("app/model")
PRED = Path("research/predictions/model_b_hgb_test.jsonl")


def main() -> None:
    assert not PRED.exists(), "test sudah pernah dievaluasi"
    cfg = json.loads((OUT / "ranker_config.json").read_text())

    catalog = load_catalog(active_only=EVAL_ACTIVE_ONLY)
    # model akhir dari scripts/train_ranker.py (dilatih di train saja)
    model = joblib.load(OUT / "ranker.joblib")                    
    # satu-satunya pemakaian data test; hasilnya tidak dipakai untuk menyetel apa pun
    rows = load_pairs("test")                            
    preds = run(make_match(model, top_k=cfg["candidate_top_k"]), catalog, rows, out=PRED)  

    # 0,30 adalah nilai terkunci; 0,35 hanya sensitivitas dari prediksi yang sama, bukan pilihan ambang
    for t_review in (cfg["t_review"], 0.35):           
        print(f"\n=== t_auto={cfg['t_auto']} t_review={t_review} ===")
        print(format_report(evaluate(preds, cfg["t_auto"], t_review)))


if __name__ == "__main__":
    main()