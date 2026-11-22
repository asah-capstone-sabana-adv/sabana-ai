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


def normalize(text: str) -> str:
    """Rapikan nama sebelum dibandingkan (huruf kecil, spasi, tanda baca, ...)."""
    # TODO
    raise NotImplementedError


def build_aliases(catalog: list[dict]) -> dict[str, list[str]]:
    """item_id -> daftar nama yang dibandingkan (nama resmi dan aliasnya)."""
    # TODO: pisah di "/", ambil merek dari kurung, buang "(Exclude Baterai)", dst
    raise NotImplementedError


def match(raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
    """Kandidat teratas dengan skor 0..1, urut menurun."""
    # TODO
    raise NotImplementedError
