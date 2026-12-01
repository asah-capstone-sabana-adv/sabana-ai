"""
Normalisasi teks dan pencocokan fuzzy nama alat.

`match(raw_name, catalog) -> [(item_id, skor 0..1), ...]` mengembalikan seluruh katalog, urut
menurun menurut `rapidfuzz.fuzz.ratio` (skala 0..100 dibagi 100) antara nama mentah dan nama
katalog yang sudah dinormalisasi. Dipakai sebagai baseline mandiri dan sebagai sumber kandidat,
`fuzzy_score`, dan `rank` untuk pemeringkat (`app/matching/features.py`).

Keterbatasan: nama katalog beralias ("Tenda Molucas 6 Pro / Wild Shell Mandala 6", "Sepatu Hiking
Gunung (Karrimor, Rei, Cotrek)") dibandingkan utuh sebagai satu string, belum dipecah menjadi
alias terpisah.
"""

import re

from rapidfuzz import fuzz


def normalize(text: str) -> str:
    """
    Normalisasi teks (nama mentah maupun nama katalog) sebelum dibandingkan:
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
    item_id -> daftar nama ternormalisasi yang dibandingkan. Saat ini hanya satu nama per item,
    yaitu nama katalog utuh; alias belum dipecah.
    """
    aliases = {}
    for item in catalog:
        aliases[item["item_id"]] = [normalize(item["name"])]
    return aliases

def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Seluruh katalog dengan skor kemiripan 0..1 terhadap nama mentah, urut menurun."""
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
    