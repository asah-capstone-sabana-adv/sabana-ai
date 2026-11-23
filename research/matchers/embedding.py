"""
Embedding (side quest): kemiripan arti antara nama mentah dan nama katalog.

PEMILIK: Andri. Kerangka dari Claude, isinya milik pemilik. Dikerjakan bila ada waktu.

Kontrak:
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...]       (matcher berdiri sendiri)
    embed_scores(raw_name, catalog) -> dict[item_id, float]       (dipakai Model B sebagai satu kolom fitur)

`embed_scores` adalah antarmuka yang disepakati agar ablasi B vs B+E tidak membuat Abyan menunggu:
Abyan menyiapkan kolom fitur tambahan di research/features.py, dan kolom itu terisi dari fungsi ini.

Kandidat pertama: fastText (saran Abyan). BELUM DIVERIFIKASI, cek dulu:
- ukuran vektor pra-latih bahasa Indonesia (bisa besar), atau latih sendiri dari teks kecil
- apakah paketnya terpasang untuk Python 3.12 (uv add --group research ...)
- lisensi vektor dan paket
- ukuran image Docker: embedding tidak boleh masuk ke layanan sebelum keputusan (docs/chat_extraction/experiment_sheet.md 4.3)
Catatan dari draft: fastText jauh lebih ringan dan tanpa PyTorch, tetapi tidak memahami konteks kalimat
dan butuh vektor yang cocok untuk bahasa Indonesia santai. Alternatif (transformer) ada di draft_doc_for_ai.md.

Katalog diencode sekali per hash isi katalog dan disimpan di memori (cache hanya untuk jalur ini).
"""


def embed_scores(raw_name: str, catalog: list[dict]) -> dict[str, float]:
    """Kemiripan 0..1 antara nama mentah dan tiap item katalog."""
    # TODO
    raise NotImplementedError


def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat dengan skor 0..1, urut menurun (memakai embed_scores)."""
    # TODO
    raise NotImplementedError
