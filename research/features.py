"""
Pembuat pasangan dan fitur untuk Model B (pemeringkat berfitur).

Satu rantai pekerjaan yang saling bergantung, sehingga tidak dipecah ke orang lain:
    nama mentah -> kandidat -> pasangan (nama mentah, kandidat) berlabel -> fitur -> classifier

1. Kandidat: ambil top-k dari baseline fuzzy (research.matchers.fuzzy.match). Contoh negatif ikut
   dipakai: kandidat salah dari top-k tetap menjadi contoh latih (draft_doc_for_ai.md).
2. Label pasangan: 1 bila kandidat == gold_item_id, 0 bila bukan. Baris `tidak_ada` (gold null)
   hanya punya contoh negatif.
3. Fitur (usulan dari dokumen, belum final):
   skor fuzzy (ratio, token_set_ratio, partial_ratio, token_sort_ratio), kecocokan angka kapasitas
   (mis. "60l" cocok dengan capacity "60 Liter"), tumpang tindih kata, rasio panjang,
   dan satu kolom opsional dari research/matchers/embedding.embed_scores (ablasi B vs B+E).
4. Data latih HANYA baris `train`. Ambang disetel di `val`, lalu dikunci. `test` disentuh sekali di akhir.

Fitur dan pasangan dibuat SEKALI dan dipakai semua classifier (regresi logistik, random forest,
HistGradientBoostingClassifier dari scikit-learn), jadi mengganti classifier tidak mengulang pekerjaan.
"""

import re

import numpy as np
from rapidfuzz import fuzz

from research.matchers.fuzzy import match, normalize

FEATURE_NAMES = ["fuzzy_score", "rank", "gap_to_top", "token_set", "partial", "word_overlap", "len_ratio", "q_has_num", "c_has_cap", "num_match"]
SCORERS = (fuzz.ratio, fuzz.token_set_ratio, fuzz.partial_ratio)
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
   """Pasangan (nama mentah, kandidat) berlabel 0 atau 1 dari baris pasangan."""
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
                  "item_id": item_id, # candidate item_id
                  "fuzzy_score": score,
                  "rank": rank,
                  "label": int(item_id == row["gold_item_id"]),  # 1 bila kandidat == gold_item_id, 0 bila bukan
                  "gold_item_id": row["gold_item_id"],
              }
          )
   return pairs
   

def featurize(pairs: list[dict], catalog: list[dict]):
   """Matriks fitur untuk pasangan (kolom bisa ditambah, mis. embedding)."""
   name_of = {item["item_id"]: item["name"] for item in catalog}  
   cap_of  = {item["item_id"]: item.get("capacity") for item in catalog}

   top_score = {}                                              
   for p in pairs:
       key = (p["chat_id"], p["line_idx"])
       top_score[key] = max(top_score.get(key, 0), p["fuzzy_score"])

   rows = []
   for p in pairs:
       q = normalize(p["raw_name"])
       c = normalize(name_of[p["item_id"]])
       q_words, c_words = set(q.split()), set(c.split())

       q_nums = numbers_in(p["raw_name"])
       cap    = cap_of[p["item_id"]]
       num_match = sum(fits(n, cap) for n in q_nums) / len(q_nums) if q_nums else 0 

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
    """Gabungan top-k item_id dari tiga skor fuzzy."""
    q = normalize(raw_name)
    chosen = set()
    for scorer in SCORERS:
        ranked = sorted(catalog, key=lambda item: scorer(q, normalize(item["name"])), reverse=True)  
        chosen |= {item["item_id"] for item in ranked[:top_k]}                                         
    return chosen