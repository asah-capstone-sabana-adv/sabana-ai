"""
Model B: pemeringkat berfitur untuk pencocokan nama alat.

Kandidat dan fitur dibuat oleh `app/matching/features.py`. Classifier menilai tiap pasangan
(nama mentah, kandidat) dan mengeluarkan probabilitas cocok (`predict_proba`). Probabilitas itu
menjadi skor 0..1 yang dibandingkan dengan `t_auto` dan `t_review` (`app/model/ranker_config.json`).

Classifier yang dibandingkan pada fitur yang sama: LogisticRegression, RandomForestClassifier, dan
HistGradientBoostingClassifier (scikit-learn); yang dipakai adalah HGB. XGBoost dan LightGBM tidak
dipakai karena ukuran image Docker (docs/chat_extraction/experiment_sheet.md 4.3).

Kontrak fungsi pencocok:
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...]   urut menurun
"""

from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from research.features import build_pairs, featurize


def train(rows: list[dict], catalog: list[dict], classifier: str = "logreg"):
    """Latih classifier dari baris `train`. `classifier`: logreg, rf, hgb."""
    pairs = build_pairs(rows, catalog)
    x = featurize(pairs, catalog)
    y = [p["label"] for p in pairs]

    if classifier == "logreg":
        print("Training Logistic Regression...\n")
        from sklearn.linear_model import LogisticRegression
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    elif classifier == "rf":
        print("Training Random Forest...\n")
        from sklearn.ensemble import RandomForestClassifier
        model = RandomForestClassifier(n_estimators=300, random_state=42, n_jobs=-1)
    elif classifier == "hgb":
        print("Training HistGradientBoostingClassifier...\n")
        from sklearn.ensemble import HistGradientBoostingClassifier
        model = HistGradientBoostingClassifier(max_iter=100, random_state=42)
    else:
        raise ValueError(f"Classifier tidak dikenal: {classifier}")

    model.fit(x, y)
    return model


def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat dengan skor 0..1, urut menurun."""
    # TODO
    raise NotImplementedError

def make_match(model, top_k: int = 10):
    """Bungkus model terlatih jadi fungsi match(raw_name, catalog)."""

    def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
        row = {"chat_id": "", "line_idx": 0, "raw_name": raw_name, "gold_item_id": None}
        pairs = build_pairs([row], catalog, top_k=top_k)
        X = featurize(pairs, catalog)
        proba = model.predict_proba(X)[:, 1]            # kolom 1 = probabilitas kelas "cocok" (label 1)
        scored = [(p["item_id"], float(s)) for p, s in zip(pairs, proba, strict=True)]
        scored.sort(key=lambda x: x[1], reverse=True)                # urut menurun menurut probabilitas cocok
        return scored

    return match
