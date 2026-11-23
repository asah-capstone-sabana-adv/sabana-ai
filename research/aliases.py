"""
Kamus alias untuk sinonim yang tidak bisa diselesaikan oleh kemiripan huruf.

PEMILIK: Andri. Bahan: analisis kesalahan baseline fuzzy (notebooks/01_fuzzy_baseline.ipynb).

Contoh kesalahan nyata (nama mentah -> alat yang benar), tidak ada kata yang sama sama sekali:
    "tongkat hiking" -> AKS-01 (Trekking Pole Forclaz / Naturehike)
    "steamer"        -> alat kukus
    "gaiter"         -> PKN-04
    "SB"             -> sleeping bag (ambigu: TDR-01 atau TDR-02)

Format (usulan, boleh diubah): kunci = nama mentah yang sudah `normalize`, nilai = daftar item_id
atau satu kata kunci kanonik. Alias hanya BERLAKU bila ditulis di sini dan sudah diverifikasi
dengan pemilik toko (labeling_guide.md 4.5). Alias katalog dari FS tidak ada, jadi kamus ini
disimpan di sisi AI (repo ini), dipetakan ke nama atau pola, bukan hanya item_id
(experiment_sheet.md 3.4 poin 8).

Ukur dampaknya dengan research/eval.py: berapa baris yang membaik, berapa yang memburuk.
"""

ALIASES: dict[str, list[str]] = {
    # "tongkat hiking": ["AKS-01"],
}


def lookup(normalized_name: str) -> list[str]:
    """item_id yang terpetakan ke nama ini (kosong bila tidak ada)."""
    # TODO
    raise NotImplementedError
