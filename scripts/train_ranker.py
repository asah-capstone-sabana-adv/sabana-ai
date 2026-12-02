"""Latih model akhir di train saja, simpan artefak. Jalankan dari akar repo."""
import json
from pathlib import Path

import joblib
import numpy as np

from research.data import EVAL_ACTIVE_ONLY, load_catalog, load_pairs
from research.features import FEATURE_NAMES, build_pairs, featurize
from research.matchers.ranker import train

OUT = Path("app/model")


def main() -> None:
    cfg = json.loads((OUT / "ranker_config.json").read_text())
    # urutan fitur di config harus sama dengan kode; bila beda, model membaca kolom yang salah
    assert cfg["feature_names"] == FEATURE_NAMES     
    catalog = load_catalog(active_only=EVAL_ACTIVE_ONLY)
    # model akhir dilatih hanya di train; val dan test tidak ikut
    rows = load_pairs("train")                  
    model = train(rows, catalog, cfg["classifier"])  
    print("model trained on", len(rows), "rows")
    joblib.dump(model, OUT / "ranker.joblib", compress=3)

    # cek muat ulang: probabilitas harus identik dengan model di memori
    reloaded = joblib.load(OUT / "ranker.joblib")
    # 50 baris val hanya untuk membandingkan keluaran, bukan untuk evaluasi
    probe = load_pairs("val")[:50]          
    X = featurize(build_pairs(probe, catalog, top_k=cfg["candidate_top_k"]), catalog)
    assert np.array_equal(model.predict_proba(X), reloaded.predict_proba(X))
    print("tersimpan:", (OUT / "ranker.joblib").stat().st_size, "byte")


if __name__ == "__main__":
    main()