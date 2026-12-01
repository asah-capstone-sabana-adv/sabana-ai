"""
Kamus alias: kata yang dipakai pelanggan -> alat di katalog (sinonim dan singkatan).

PEMILIK: Andri. Spesifikasi: docs/chat_extraction/experiment_sheet.md bagian 2.1a.

Kunci = nama mentah (boleh ditulis apa adanya; dinormalisasi otomatis saat dimuat).
Nilai = daftar item_id: satu bila pasti, lebih dari satu bila ambigu (hasilnya "perlu dicek").
Sumber entri: data LATIH (dan validasi). Jangan dari data uji.
"""

from __future__ import annotations

from collections.abc import Callable

from research.matchers.fuzzy import normalize

# Tandai tiap entri: [pasti] terlihat di data, [validasi-toko] perlu dikonfirmasi pemilik toko.
ALIASES: dict[str, list[str]] = {
    # --- sinonim (kata tidak mirip nama katalog) ---
    "tongkat hiking": ["AKS-01"],      # [validasi-toko] contoh dari experiment_sheet
    "gaiter": ["PKN-04"],              # [pasti]
    "cover sepatu": ["PKN-04"],        # [pasti] muncul di kesalahan out-of-fold
    "pelindung sepatu": ["PKN-04"],    # [pasti]
    # "steamer": ["MSK-08"],           # [cek id di catalog_snapshot.json dulu]
    # --- singkatan ambigu (lebih dari satu alat) ---
    "sb": ["TDR-01", "TDR-02"],        # [pasti] muncul di data, label bentrok
}

_NORM: dict[str, list[str]] = {normalize(k): list(v) for k, v in ALIASES.items()}


def lookup(normalized_name: str) -> list[str]:
    """item_id yang terpetakan ke nama ini (kosong bila tidak ada)."""
    return list(_NORM.get(normalized_name, []))


def with_aliases(
    base_match: Callable[[str, list[dict]], list[tuple[str, float]]],
    table: dict[str, list[str]] | None = None,
    hit_score: float = 0.95,
    ambig_score: float = 0.70,
):
    """Bungkus sebuah matcher dengan kamus alias.

    - satu item_id  -> skor hit_score (di atas t_auto: cocok otomatis)
    - banyak item_id -> skor ambig_score untuk semuanya (antara t_review dan t_auto: perlu dicek)
    Sisa kandidat diambil dari matcher dasar. Hanya item_id yang ada di katalog.
    """
    tbl = _NORM if table is None else {normalize(k): list(v) for k, v in table.items()}

    def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
        base = base_match(raw_name, catalog)
        ids = [i for i in tbl.get(normalize(raw_name), []) if i in {c["item_id"] for c in catalog}]
        if not ids:
            return base
        score = hit_score if len(ids) == 1 else ambig_score
        head = [(i, score) for i in ids]
        # sisa kandidat dibatasi di bawah skor alias, supaya urutan dan keputusan tetap konsisten
        rest = [(i, min(s, score - 1e-6)) for i, s in base if i not in ids]
        return head + rest

    return match
