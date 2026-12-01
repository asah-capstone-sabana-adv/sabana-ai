"""
Pemuat data untuk eksperimen pencocokan nama alat.

Berkas yang dibaca:
- data/catalog/catalog_snapshot.json   katalog hasil scripts/export_catalog.py
- data/pairs/pairs_v1.jsonl            pasangan raw_name -> item_id (scripts/make_pairs.py)
- data/splits/split_v1.json            pembagian latih/validasi/uji (scripts/make_split.py)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/catalog/catalog_snapshot.json"
PAIRS = ROOT / "data/pairs/pairs_v1.jsonl"
SPLIT = ROOT / "data/splits/split_v1.json"

PARTS = ("train", "val", "test")

# evaluasi memakai semua 48 alat,
# termasuk yang nonaktif. Dipakai bersama agar semua orang membandingkan angka yang sama.
EVAL_ACTIVE_ONLY = False


def load_catalog(*, active_only: bool, path: Path = CATALOG) -> list[dict]:
    """
    Katalog dalam bentuk yang sama dengan `catalog` di request (item_id, name,
    category, capacity, price_*), ditambah `is_active`.

    `active_only` sengaja tanpa nilai bawaan, karena menentukan hasil evaluasi:
    - True  : seperti produksi (FS hanya mengirim alat aktif). Baris yang jawabannya
              alat nonaktif (mis. TND-01) tidak mungkin ditemukan.
    - False : seluruh 48 alat, termasuk yang nonaktif.
    """
    items = json.loads(path.read_text(encoding="utf-8"))["items"]
    return [i for i in items if i["is_active"]] if active_only else items


def load_pairs(part: str | None = None, path: Path = PAIRS) -> list[dict]:
    """Pasangan per baris barang. `part` = train, val, test, atau None untuk semuanya."""
    if part is not None and part not in PARTS:
        raise ValueError(f"part harus salah satu dari {PARTS}, bukan {part!r}")
    with path.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return [r for r in rows if part is None or r["split"] == part]


def load_split(path: Path = SPLIT) -> dict:
    """Isi berkas split (id chat per bagian, seed, hash sumber)."""
    return json.loads(path.read_text(encoding="utf-8"))
