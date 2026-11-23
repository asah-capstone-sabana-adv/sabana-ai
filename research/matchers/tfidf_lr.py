"""
Model A: TF-IDF karakter + regresi logistik (lihat docs/draft_doc_for_ai.md dan docs/chat_extraction/experiment_sheet.md).

PEMILIK: Andri. Kerangka dari Claude, isinya milik pemilik.

Kontrak (sama untuk semua matcher, lihat research/predict.py):
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...]   urut menurun, hanya item_id dari `catalog`

Bahan:
- data latih  : research.data.load_pairs("train")   (baris `gold_item_id` null = barang tidak ada)
- validasi    : research.data.load_pairs("val")
- katalog     : research.data.load_catalog(active_only=EVAL_ACTIVE_ONLY)
- uji (test)  : JANGAN disentuh sebelum ambang disetel di validasi dan dikunci

Hal yang perlu diputuskan pemilik (belum diputuskan):
- baris `tidak_ada` (gold_item_id null): dijadikan kelas "tidak ada", atau dipisah lewat ambang skor?
- fitur: n-gram karakter (analyzer="char_wb", rentang n-gram), huruf kecil lewat `normalize`
- model A himpunan tertutup: kelasnya item_id saat dilatih. Simpan hash katalog saat latih
  (item_id, name, category, capacity diurutkan). Jika hash `catalog` pada request berbeda,
  jangan dipakai (jatuh ke fuzzy atau Model B). Lihat docs/chat_extraction/experiment_sheet.md 3.4 poin 1 dan 3.
- skor harus 0..1 dan bermakna sebagai probabilitas (pertimbangkan kalibrasi)
"""

from research.matchers.fuzzy import normalize  # noqa: F401  (pakai agar normalisasi sama dengan baseline)


def train(rows: list[dict], catalog: list[dict]):
    """Latih model dari baris pasangan `train`. Kembalikan objek model."""
    # TODO
    raise NotImplementedError


def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat dengan skor 0..1, urut menurun."""
    # TODO
    raise NotImplementedError
