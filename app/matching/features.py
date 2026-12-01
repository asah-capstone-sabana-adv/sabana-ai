"""
Kandidat, pasangan, dan fitur untuk pemeringkat nama alat (Model B).

Alur: nama mentah -> kandidat -> pasangan (nama mentah, kandidat) -> fitur -> classifier.

1. Kandidat: `app.matching.fuzzy.match` mengurutkan seluruh katalog menurut `fuzz.ratio`
   (menghasilkan `fuzzy_score` dan `rank`). Yang dipertahankan sebagai kandidat adalah gabungan
   top-k dari tiga skor (`ratio`, `token_set_ratio`, `partial_ratio`), lihat `candidate_ids`,
   supaya item yang unggul di salah satu skor tidak terlewat.
2. Pasangan: satu pasangan per kandidat. Label 1 bila kandidat sama dengan `gold_item_id`, selain
   itu 0. Baris `tidak_ada` (gold None) hanya menghasilkan label 0. Saat inferensi `gold_item_id`
   diisi None dan label tidak dipakai.
3. Fitur (versi v2, urutan kolom = `FEATURE_NAMES`): fuzzy_score, rank, gap_to_top (selisih ke
   skor tertinggi di baris barang yang sama), token_set, partial, word_overlap (porsi kata nama
   mentah yang ada di nama kandidat), len_ratio, q_has_num, c_has_cap, dan num_match (porsi angka
   di nama mentah yang cocok dengan kolom `capacity` kandidat, mis. "60l" cocok dengan "60 Liter").

Modul ini dipakai persis sama oleh pelatihan (`research/`, `scripts/train_ranker.py`) dan inferensi
(`app/`). Mengubah fitur atau urutannya berarti model harus dilatih ulang dan `feature_version`
di `app/model/ranker_config.json` dinaikkan.
"""

import re

import numpy as np
from rapidfuzz import fuzz

from app.matching.fuzzy import match, normalize

# Urutan kolom matriks fitur; harus sama dengan `feature_names` di app/model/ranker_config.json.
FEATURE_NAMES = ["fuzzy_score", "rank", "gap_to_top", "token_set", "partial", "word_overlap", "len_ratio", "q_has_num", "c_has_cap", "num_match"]
# Tiga skor yang dipakai `candidate_ids` untuk memilih kandidat.
SCORERS = (fuzz.ratio, fuzz.token_set_ratio, fuzz.partial_ratio)
# Angka bulat atau desimal (titik atau koma), mis. "85" dan "2,5".
NUM = re.compile(r"\d+(?:[.,]\d+)?")

def numbers_in(text: str) -> list[float]:
    """Semua angka dalam teks: '85L' -> [85.0], '3x4 m' -> [3.0, 4.0]."""
    return [float(m.replace(",", ".")) for m in NUM.findall(text)]

def fits(n: float, capacity: str | None) -> bool:
    """True bila n sama dengan angka kapasitas, atau berada dalam rentang 'a-b'."""
    if not capacity:
        return False
    nums = numbers_in(capacity)
    if "-" in capacity and len(nums) == 2:
        return nums[0] <= n <= nums[1]
    return n in nums

def build_pairs(rows: list[dict], catalog: list[dict], top_k: int = 10) -> list[dict]:
   """
   Pasangan (nama mentah, kandidat) untuk tiap baris barang; hanya kandidat gabungan top-k yang
   dipertahankan. `rank` adalah peringkat di seluruh katalog, bukan di antara kandidat terpilih.
   """
   pairs = []
   for row in rows:
      full = match(row["raw_name"], catalog)
      keep = candidate_ids(row["raw_name"], catalog, top_k)
      for rank, (item_id, score) in enumerate(full):
          if item_id not in keep:
              continue
          pairs.append(
              {
                  "chat_id": row["chat_id"],
                  "line_idx": row["line_idx"],
                  "raw_name": row["raw_name"],
                  "item_id": item_id,  # id kandidat
                  "fuzzy_score": score,
                  "rank": rank,
                  "label": int(item_id == row["gold_item_id"]),  # 1 bila kandidat adalah jawaban benar, selain itu 0
                  "gold_item_id": row["gold_item_id"],
              }
          )
   return pairs
   

def featurize(pairs: list[dict], catalog: list[dict]):
   """
   Matriks fitur: satu baris per pasangan, kolom urut `FEATURE_NAMES`. `pairs` harus memuat semua
   kandidat dari tiap baris barang, karena `gap_to_top` dihitung dari skor tertinggi di baris itu.
   """
   name_of = {item["item_id"]: item["name"] for item in catalog}  
   cap_of  = {item["item_id"]: item.get("capacity") for item in catalog}

   # skor fuzzy tertinggi per baris barang (kunci: chat_id dan line_idx), dasar `gap_to_top`
   top_score = {}                                              
   for p in pairs:
       key = (p["chat_id"], p["line_idx"])
       top_score[key] = max(top_score.get(key, 0), p["fuzzy_score"])

   rows = []
   for p in pairs:
       q = normalize(p["raw_name"])
       c = normalize(name_of[p["item_id"]])
       q_words, c_words = set(q.split()), set(c.split())

       # num_match: porsi angka di nama mentah yang cocok dengan kapasitas kandidat (0 bila tanpa angka)
       q_nums = numbers_in(p["raw_name"])
       cap    = cap_of[p["item_id"]]
       num_match = sum(fits(n, cap) for n in q_nums) / len(q_nums) if q_nums else 0 

       # kolom mengikuti urutan FEATURE_NAMES
       rows.append([
           p["fuzzy_score"],
           p["rank"],
           top_score[(p["chat_id"], p["line_idx"])] - p["fuzzy_score"],        
           fuzz.token_set_ratio(q, c) / 100,
           fuzz.partial_ratio(q, c) / 100,                                
           len(q_words & c_words) / len(q_words) if q_words else 0,                                     
           min(len(q), len(c)) / max(len(q), len(c)) if max(len(q), len(c)) else 0,               
           len(q_nums) > 0,                                               
           bool(cap),                                               
           num_match,                                                     
       ])
   return np.array(rows)


def candidate_ids(raw_name: str, catalog: list[dict], top_k: int) -> set[str]:
    """
    Gabungan top-k `item_id` dari tiga skor fuzzy (`SCORERS`), supaya kandidat yang unggul di
    salah satu skor tetap ikut dinilai classifier.
    """
    q = normalize(raw_name)
    chosen = set()
    for scorer in SCORERS:
        ranked = sorted(catalog, key=lambda item: scorer(q, normalize(item["name"])), reverse=True)  
        chosen |= {item["item_id"] for item in ranked[:top_k]}                                         
    return chosen