"""
Model A: TF-IDF karakter + regresi logistik (lihat docs/chat_extraction/experiment_sheet.md).

PEMILIK: Andri.

Kontrak (sama untuk semua matcher, lihat research/predict.py):
    match(raw_name, catalog) -> [(item_id, skor 0..1), ...]   urut menurun, hanya item_id dari `catalog`

Keputusan desain (ubah bila hasil eksperimen berkata lain):
- Baris `gold_item_id` null (barang tidak ada) TIDAK dijadikan kelas. Penolakan dilakukan lewat
  ambang skor di research/eval.py (t_review, t_auto), sama seperti baseline fuzzy.
- Fitur: n-gram karakter (char_wb) pada teks yang sudah `normalize`.
- Nama katalog ikut jadi data latih (satu contoh per alat) supaya tiap kelas punya minimal satu contoh.
- `extra_pairs` dipakai untuk memasukkan kamus alias sebagai data latih (hanya yang disusun dari data latih).
- Himpunan tertutup: hash katalog disimpan saat latih. Jika hash katalog request berbeda,
  match() melempar CatalogMismatchError (jalur lain, mis. fuzzy, yang harus menjawab).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from research.matchers.fuzzy import normalize


class CatalogMismatchError(RuntimeError):
    """Katalog pada request berbeda dari katalog saat model dilatih."""


@dataclass
class ModelA:
    pipeline: Pipeline
    catalog_hash: str


_MODEL: ModelA | None = None


def catalog_hash(catalog: list[dict]) -> str:
    """Hash isi katalog (item_id, name, category, capacity), diurutkan menurut item_id."""
    items = sorted(
        (
            {
                "item_id": c["item_id"],
                "name": c["name"],
                "category": c.get("category"),
                "capacity": c.get("capacity"),
            }
            for c in catalog
        ),
        key=lambda c: c["item_id"],
    )
    blob = json.dumps(items, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:12]


def train(
    rows: list[dict],
    catalog: list[dict],
    *,
    use_catalog_names: bool = True,
    extra_pairs: Iterable[tuple[str, str]] = (),
    ngram_range: tuple[int, int] = (2, 4),
    C: float = 10.0,
) -> ModelA:
    """Latih dari baris pasangan `train`. Mengembalikan model dan menyimpannya untuk match()."""
    global _MODEL
    valid_ids = {c["item_id"] for c in catalog}

    texts: list[str] = []
    labels: list[str] = []

    for r in rows:
        gold = r.get("gold_item_id")
        if gold in valid_ids:  # None (tidak ada) dan id di luar katalog dilewati
            texts.append(normalize(r["raw_name"]))
            labels.append(gold)

    if use_catalog_names:
        for c in catalog:
            texts.append(normalize(c["name"]))
            labels.append(c["item_id"])

    for text, item_id in extra_pairs:
        if item_id in valid_ids:
            texts.append(normalize(text))
            labels.append(item_id)

    pipe = Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(analyzer="char_wb", ngram_range=ngram_range, sublinear_tf=True),
            ),
            ("lr", LogisticRegression(C=C, max_iter=2000)),
        ]
    )
    pipe.fit(texts, labels)

    _MODEL = ModelA(pipeline=pipe, catalog_hash=catalog_hash(catalog))
    return _MODEL


def match(raw_name: str, catalog: list[dict], top_k: int = 10) -> list[tuple[str, float]]:
    """Kandidat dengan skor 0..1 (probabilitas), urut menurun."""
    if _MODEL is None:
        raise RuntimeError("Model A belum dilatih. Panggil train() dulu.")
    if catalog_hash(catalog) != _MODEL.catalog_hash:
        raise CatalogMismatchError("Katalog berbeda dari saat latih; gunakan jalur cadangan.")

    proba = _MODEL.pipeline.predict_proba([normalize(raw_name)])[0]
    classes = _MODEL.pipeline.classes_
    ranked = sorted(zip(classes, proba), key=lambda x: x[1], reverse=True)
    return [(str(i), float(p)) for i, p in ranked[:top_k]]