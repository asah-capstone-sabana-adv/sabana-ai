"""
Kamus alias: kata yang dipakai pelanggan -> alat di katalog (sinonim dan singkatan).

PEMILIK: Andri. Spesifikasi lengkap: docs/chat_extraction/experiment_sheet.md bagian 2.1a.

Tujuan: menutup kasus yang tidak bisa diselesaikan kemiripan huruf, karena nama mentah dan nama
katalog tidak berbagi kata sama sekali. Banyak kata pelanggan menuju satu alat. Ini BUKAN alias hasil
pecahan nama katalog (pecah `/` dan isi kurung): itu sudah diuji dan tidak membantu (notebooks/01).

Contoh kesalahan nyata (nama mentah -> alat yang benar):
    "tongkat hiking" -> AKS-01 (Trekking Pole Forclaz / Naturehike)
    "steamer"        -> alat kukus
    "gaiter"         -> PKN-04
    "SB"             -> sleeping bag (ambigu: TDR-01 atau TDR-02, jadi hasilnya perlu dicek)

Aturan:
- Kunci = nama mentah yang sudah `normalize` (research.matchers.fuzzy.normalize). Nilai = daftar item_id
  (satu bila pasti, lebih dari satu bila ambigu).
- Susun dari kesalahan di data LATIH (dan validasi), jangan dari data uji, supaya angka tidak terlalu bagus.
- Alias yang belum pasti divalidasi dengan pemilik toko (docs/chat_extraction/labeling_guide.md 4.5).
- Ukur tiap kelompok entri dengan research/eval.py: berapa baris membaik, berapa memburuk. Entri yang
  memburuk dibuang.
- Disimpan di sisi AI (repo ini), karena katalog FS tidak memuat alias.
"""

ALIASES: dict[str, list[str]] = {
    # "tongkat hiking": ["AKS-01"],
}


def lookup(normalized_name: str) -> list[str]:
    """item_id yang terpetakan ke nama ini (kosong bila tidak ada)."""
    # TODO
    raise NotImplementedError
