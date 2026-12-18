"""Kamus alias: kata yang dipakai pelanggan -> alat di katalog (sinonim, singkatan, salah ketik).

Dipakai oleh `Ranker.rank` setelah classifier memberi skor. Satu item_id berarti pasti, dan alat itu
diberi skor di atas ambang auto. Lebih dari satu berarti ambigu, semuanya diberi skor review dengan
urutan sesuai daftar (yang pertama jadi top-1).

Alias ambigu yang nama mentahnya memuat angka disaring dulu: hanya alat yang nama atau kapasitasnya
menjelaskan angka itu yang dipertahankan ("tas gunung 70L" -> Carrier 70L-85L saja). Bila tinggal
satu, alias itu menjadi pasti; bila masih beberapa, tetap review.

Tiga jenis kunci, diperiksa berurutan:
- DEFAULTS: pilihan bawaan toko untuk nama umum tanpa ukuran ("carrier" -> Carrier 60L). Hanya
  berlaku bila seluruh kata nama mentah (tanpa jumlah dan kata pengisi) sama persis dengan kuncinya
  dan tidak ada ukuran atau kapasitas tertulis ("60l", "6 orang", "3x4"). Nama yang lebih khusus
  ("carrier besar", "grill pan komplit") tidak pernah sama persis, jadi alias khususnya tetap menang.
- EXACT: seluruh kata (tanpa angka) di nama mentah harus sama dengan kuncinya. Untuk singkatan
  pendek yang berbahaya bila dicocokkan sebagian.
- CONTAINS: kata kunci muncul berurutan di nama mentah, sisa kata diabaikan ("tongkat gunung warna
  hijau" cocok dengan "tongkat gunung"). Kata sepanjang 5 huruf ke atas boleh salah ketik ringan.

Sumber entri: data LATIH dan validasi (p09_trainval) serta daftar kasus di tiket 8. Jangan dari data
uji. Tanda: [pasti] terlihat berulang di data, [validasi-toko] perlu dikonfirmasi pemilik toko.
"""

import re

from rapidfuzz import fuzz

from app.matching.ambiguity import dimensions_and_numbers, explains
from app.matching.fuzzy import normalize

HIT_SCORE = 0.95  # satu alat: di atas t_auto
AMBIGUOUS_SCORE = 0.70  # beberapa alat: antara t_review dan t_auto
FUZZY_MIN_LEN = 5
FUZZY_RATIO = 85
_QUANTITY = re.compile(r"x?\d+x?|x")  # "2", "x3", "3x", "x"
_FILLER = frozenset({"sewa", "nya", "aja", "saja"})
# ukuran atau kapasitas tertulis: "60l", "6 orang", "2p", "3 m", "3x4"
_SIZE = re.compile(r"\d+\s*(?:l|liter|orang|org|p|m|meter)\b|\d+\s*x\s*\d+")

# Default bila ukuran tidak disebut: pilihan bisnis pihak toko untuk nama umum, bukan sinonim.
# Hanya untuk nama yang sama persis dengan kuncinya (lihat `_default_for`).
DEFAULTS: dict[str, str] = {
    "tas gunung": "CAR-02",  # Carrier 60L
    "carrier": "CAR-02",
    "carier": "CAR-02",
    "keril": "CAR-02",
    "tabung gas": "MSK-11",  # Gas Kaleng Baru
    "gas kaleng": "MSK-10",  # Refill Gas Kaleng Portabel
    "grill pan": "MSK-06",  # Grill Pan Panggangan BBQ, bukan paketnya
    "flysheet": "SLT-01",  # Flysheet 3x3
}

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


def _default_for(raw_name: str, words: list[str]) -> str | None:
    """Alat bawaan untuk nama umum tanpa ukuran; None bila ada ukuran atau nama tidak sama persis."""
    if _SIZE.search(raw_name.lower()):
        return None
    return DEFAULTS.get(" ".join(w for w in words if w not in _FILLER))


def lookup(raw_name: str) -> list[str]:
    """item_id yang terpetakan ke nama mentah ini (kosong bila tidak ada)."""
    tokens = normalize(raw_name).split()
    words = [t for t in tokens if not _QUANTITY.fullmatch(t)]
    default = _default_for(raw_name, words)
    if default is not None:
        return [default]
    for key, ids in EXACT.items():
        if words == key.split():
            return list(ids)
    for key, ids in CONTAINS.items():
        if _contains(tokens, key.split()):
            return list(ids)
    return []


def _fit_numbers(raw_name: str, ids: list[str], catalog: list[dict]) -> list[str]:
    """Alat alias yang menjelaskan semua angka lepas di nama mentah, urutan daftar dipertahankan.

    Tanpa angka, atau bila tidak ada atau semua alat cocok, daftar dikembalikan apa adanya.
    """
    _, numbers = dimensions_and_numbers(raw_name)
    if not numbers:
        return ids
    by_id = {item["item_id"]: item for item in catalog}
    keep = [i for i in ids if all(explains(by_id[i], n) for n in numbers)]
    return keep if keep else ids


def apply_aliases(
    raw_name: str, scored: list[tuple[str, float]], catalog: list[dict]
) -> list[tuple[str, float]]:
    """Daftar kandidat dengan alias di depan; tidak berubah bila tidak ada alias yang cocok."""
    known = {item["item_id"] for item in catalog}
    ids = [i for i in lookup(raw_name) if i in known]
    if not ids:
        return scored
    fitting = _fit_numbers(raw_name, ids, catalog)
    if len(fitting) == 1:
        # angka di nama mentah menyisakan satu alat: pasti; alat alias lain tetap tampil sebagai pilihan
        head = [(fitting[0], HIT_SCORE)] + [(i, AMBIGUOUS_SCORE) for i in ids if i != fitting[0]]
    else:
        ordered = fitting + [i for i in ids if i not in fitting]
        head = [(i, AMBIGUOUS_SCORE) for i in ordered]
    # sisa kandidat dibatasi di bawah skor alias terendah supaya urutan dan keputusan konsisten
    floor = head[-1][1]
    rest = [(i, min(s, floor - 1e-6)) for i, s in scored if i not in ids]
    return head + rest