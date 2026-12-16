"""Kamus alias: kata yang dipakai pelanggan -> alat di katalog (sinonim, singkatan, salah ketik).

Dipakai oleh `Ranker.rank` setelah classifier memberi skor. Satu item_id berarti pasti, dan alat itu
diberi skor di atas ambang auto. Lebih dari satu berarti ambigu, semuanya diberi skor review dengan
urutan sesuai daftar (yang pertama jadi top-1).

Dua jenis kunci:
- CONTAINS: kata kunci muncul berurutan di nama mentah, sisa kata diabaikan ("tongkat gunung warna
  hijau" cocok dengan "tongkat gunung"). Kata sepanjang 5 huruf ke atas boleh salah ketik ringan.
- EXACT: seluruh kata (tanpa angka) di nama mentah harus sama dengan kuncinya. Untuk singkatan
  pendek yang berbahaya bila dicocokkan sebagian.

Sumber entri: data LATIH dan validasi (p09_trainval) serta daftar kasus di tiket 8. Jangan dari data
uji. Tanda: [pasti] terlihat berulang di data, [validasi-toko] perlu dikonfirmasi pemilik toko.
"""

import re

from rapidfuzz import fuzz

from app.matching.fuzzy import normalize

HIT_SCORE = 0.95  # satu alat: di atas t_auto
AMBIGUOUS_SCORE = 0.70  # beberapa alat: antara t_review dan t_auto
FUZZY_MIN_LEN = 5
FUZZY_RATIO = 85
_QUANTITY = re.compile(r"x?\d+x?|x")  # "2", "x3", "3x", "x"

# Yang lebih khusus ditaruh lebih dulu: kunci pertama yang cocok dipakai.
CONTAINS: dict[str, list[str]] = {
    "tongkat gunung": ["AKS-01"],  # [pasti] 4 kali di data
    "tongkat hiking": ["AKS-01"],  # [pasti] termasuk salah ketik "tongkt hiking"
    "tongkat trekking": ["AKS-01"],  # [validasi-toko] contoh dari tiket 8
    "cover sepatu": ["PKN-04"],  # [pasti]
    "pelindung sepatu": ["PKN-04"],  # [pasti]
    "gaiter": ["PKN-04"],  # [pasti]
    "lampu kepala": ["LMP-02"],  # [validasi-toko]
    "lmp kepala": ["LMP-02"],  # [validasi-toko]
    "ayunan hammock": ["SLT-05"],  # [validasi-toko]
    "ayunan": ["SLT-05"],  # [validasi-toko]
    "grill pan komplit": ["MSK-07"],  # [pasti] 3 kali di data
    "paket bbq": ["MSK-07"],  # [pasti]
    "pket bbq": ["MSK-07"],  # [pasti]
    "carrier sedang": ["CAR-02"],  # [pasti] 60L
    "carrier besar": ["CAR-01"],  # [validasi-toko] 70-85L
    "sb polar": ["TDR-01"],  # [validasi-toko] 4 kali berlabel Polar Standar di data
    "tas gunung": ["CAR-02", "CAR-01"],  # [pasti] ambigu; 60L lebih sering
}
EXACT: dict[str, list[str]] = {
    "sb": ["TDR-01", "TDR-02"],  # [pasti] data berlabel Polar Standar; ambigu, jadi review
}


def _same_word(a: str, b: str) -> bool:
    if a == b:
        return True
    return min(len(a), len(b)) >= FUZZY_MIN_LEN and fuzz.ratio(a, b) >= FUZZY_RATIO


def _contains(tokens: list[str], key: list[str]) -> bool:
    size = len(key)
    return any(
        all(_same_word(t, k) for t, k in zip(tokens[i : i + size], key, strict=True))
        for i in range(len(tokens) - size + 1)
    )


def lookup(raw_name: str) -> list[str]:
    """item_id yang terpetakan ke nama mentah ini (kosong bila tidak ada)."""
    tokens = normalize(raw_name).split()
    words = [t for t in tokens if not _QUANTITY.fullmatch(t)]
    for key, ids in EXACT.items():
        if words == key.split():
            return list(ids)
    for key, ids in CONTAINS.items():
        if _contains(tokens, key.split()):
            return list(ids)
    return []


def apply_aliases(
    raw_name: str, scored: list[tuple[str, float]], catalog: list[dict]
) -> list[tuple[str, float]]:
    """Daftar kandidat dengan alias di depan; tidak berubah bila tidak ada alias yang cocok."""
    known = {item["item_id"] for item in catalog}
    ids = [i for i in lookup(raw_name) if i in known]
    if not ids:
        return scored
    score = HIT_SCORE if len(ids) == 1 else AMBIGUOUS_SCORE
    head = [(i, score) for i in ids]
    # sisa kandidat dibatasi di bawah skor alias supaya urutan dan keputusan konsisten
    rest = [(i, min(s, score - 1e-6)) for i, s in scored if i not in ids]
    return head + rest