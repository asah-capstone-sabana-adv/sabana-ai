"""
Model B: pemeringkat berfitur (kandidat dari fuzzy, lalu classifier menilai tiap pasangan).

PEMILIK: Abyan. Kerangka dari Claude, isinya milik pemilik.

Kontrak:
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...]   urut menurun

Skor adalah probabilitas pasangan cocok dari classifier (predict_proba), jadi ambang dapat disetel di validasi.
Bahan: research/features.py. Classifier yang dibandingkan pada fitur yang sama:
LogisticRegression, RandomForestClassifier, HistGradientBoostingClassifier (semuanya dari scikit-learn).
Jangan menambah XGBoost atau LightGBM tanpa alasan: ukuran image Docker (docs/chat_extraction/experiment_sheet.md 4.3).
"""


def train(rows: list[dict], catalog: list[dict], classifier: str = "logreg"):
    """Latih classifier dari baris `train`. `classifier`: logreg, rf, hgb."""
    # TODO
    raise NotImplementedError


def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat dengan skor 0..1, urut menurun."""
    # TODO
    raise NotImplementedError
