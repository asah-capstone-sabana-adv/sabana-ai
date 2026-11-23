"""
Baseline fuzzy untuk pencocokan nama alat (lapis 1 di docs/draft_doc_for_ai.md).

Kerangka dari Claude, isinya milik Abyan. Ikuti kontrak `match()` di research/predict.py:
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...] urut menurun

Petunjuk (dari dokumen, bukan keharusan):
- rapidfuzz: fuzz.token_set_ratio memberi 100 ke banyak item bila nama mentah pendek
  ("tenda" ke semua tenda), jadi pertimbangkan juga fuzz.WRatio atau partial_ratio
- skor rapidfuzz 0..100, kontrak minta 0..1
- nama katalog beralias: "Tenda Molucas 6 Pro / Wild Shell Mandala 6",
  "Sepatu Hiking Gunung (Karrimor, Rei, Cotrek)", "(Exclude Baterai)"
"""

import re

from rapidfuzz import fuzz


# normalizing data
def normalize(text: str) -> str:
    """
    Normalisasi nama mentah
    - ubah "×" ke "x"
    - ubah ke huruf kecil
    - buang karakter non-alphanumerik, ganti dengan spasi
    - buang spasi berlebih
    """
    text = text.replace("×", "x") 
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = " ".join(text.split())
    return text


def build_aliases(catalog: list[dict]) -> dict[str, list[str]]:
    """
    item_id -> daftar nama yang dibandingkan (nama resmi dan aliasnya).
    """
    aliases = {}
    for item in catalog:
        aliases[item["item_id"]] = [normalize(item["name"])]
    return aliases

def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat teratas dengan skor 0..1, urut menurun."""
    query = normalize(raw_name)
    aliases = build_aliases(catalog)
    scored = []
    for item_id, names in aliases.items():
        best_score = 0
        for name in names:
            score = fuzz.ratio(query, name)
            best_score = max(best_score, score)
        scored.append((item_id, best_score / 100))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored
    