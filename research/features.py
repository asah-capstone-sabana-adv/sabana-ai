"""
Pembuat pasangan dan fitur untuk Model B (pemeringkat berfitur).

PEMILIK: Abyan. Kerangka dari Claude, isinya milik pemilik.

Satu rantai pekerjaan yang saling bergantung, sehingga tidak dipecah ke orang lain:
    nama mentah -> kandidat -> pasangan (nama mentah, kandidat) berlabel -> fitur -> classifier

1. Kandidat: ambil top-k dari baseline fuzzy (research.matchers.fuzzy.match). Contoh negatif ikut
   dipakai: kandidat salah dari top-k tetap menjadi contoh latih (draft_doc_for_ai.md).
2. Label pasangan: 1 bila kandidat == gold_item_id, 0 bila bukan. Baris `tidak_ada` (gold null)
   hanya punya contoh negatif.
3. Fitur (usulan dari dokumen, belum final):
   skor fuzzy (ratio, token_set_ratio, partial_ratio, token_sort_ratio), kecocokan angka kapasitas
   (mis. "60l" cocok dengan capacity "60 Liter"), tumpang tindih kata, rasio panjang,
   dan satu kolom opsional dari research/matchers/embedding.embed_scores (ablasi B vs B+E).
4. Data latih HANYA baris `train`. Ambang disetel di `val`, lalu dikunci. `test` disentuh sekali di akhir.

Fitur dan pasangan dibuat SEKALI dan dipakai semua classifier (regresi logistik, random forest,
HistGradientBoostingClassifier dari scikit-learn), jadi mengganti classifier tidak mengulang pekerjaan.
"""


def build_pairs(rows: list[dict], catalog: list[dict], top_k: int = 5) -> list[dict]:
    """Pasangan (nama mentah, kandidat) berlabel 0 atau 1 dari baris pasangan."""
    # TODO
    raise NotImplementedError


def featurize(pairs: list[dict], catalog: list[dict]):
    """Matriks fitur untuk pasangan (kolom bisa ditambah, mis. embedding)."""
    # TODO
    raise NotImplementedError
