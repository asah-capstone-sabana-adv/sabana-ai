"""Kembaran dan petunjuk kapasitas untuk pemeringkat nama alat.

Classifier menilai tiap pasangan (nama mentah, kandidat) sendiri-sendiri, jadi dua alat kembar
(mis. "Tenda 4-5 Orang" dan "Tenda 4-5 Orang" lain) bisa mendapat skor 0,98 dan 0,02 padahal nama
mentahnya cocok dengan keduanya. Dua pemeriksaan di sini membaca nama dan kapasitas, bukan skor:

- `find_twins`: kembaran kapasitas, yaitu alat lain sekategori yang cocok dengan nama mentah sama
  baiknya dengan top-1 dan sama-sama menjelaskan angka di nama mentah ("tenda kapasitas 2" ->
  dua tenda 2 orang). Bila ada, top-1 tidak boleh auto: skornya dibatasi di bawah ambang auto dan
  kembarannya dinaikkan ke posisi berikutnya supaya pegawai melihat dan memilih. Nama tanpa angka
  yang menjelaskan top-1 ("meja lipat", "flysheet") tidak punya kembaran; keputusannya diserahkan ke
  classifier dan kamus alias (termasuk default toko di `aliases.py`).
- `capacity_hint`: top-1 tidak cocok dengan angka di nama mentah, tetapi tepat satu alat
  sekategori cocok ("carrier 60 liter" -> Carrier 60L). Alat itu menjadi top-1, tetap review.

Keduanya hanya menurunkan atau menata ulang, tidak pernah menaikkan pilihan menjadi auto.
"""

import itertools
import re

from rapidfuzz import fuzz

from app.matching.features import fits, numbers_in
from app.matching.fuzzy import normalize

MARGIN = 0.01  # jarak di bawah t_auto
STEP = 0.001  # jarak antar kandidat yang dinaikkan
MAX_LIFTED = 2
FUZZY_MIN_LEN = 5
FUZZY_RATIO = 85
# Words of an accessory that protects or holds another item; the words after them name the other
# item ("Gaiter Cover Pelindung Sepatu" is not a kind of "Sepatu"), as in `alternatives.py`.
_COMPLEMENT = frozenset({"cover", "pelindung", "raincover", "tiang"})
_PARENS = re.compile(r"\([^)]*\)")
_DIMENSION = re.compile(r"(\d+(?:[.,]\d+)?)\s*[x\u00d7]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)


def _words(text: str) -> set[str]:
    return {w for w in normalize(text).split() if not w.isdigit()}


def _kind_words(name: str) -> set[str]:
    """Words saying what the item is: no parentheses, reading stops after a complement word."""
    kept: set[str] = set()
    for word in normalize(_PARENS.sub(" ", name)).split():
        if word.isdigit():
            continue
        kept.add(word)
        if word in _COMPLEMENT:
            break
    return kept


def _anchors(query_words: set[str], name_words: set[str]) -> set[str]:
    """Words of the name that the query says, allowing a small typo in longer words."""
    def same(q: str, w: str) -> bool:
        return q == w or (min(len(q), len(w)) >= FUZZY_MIN_LEN and fuzz.ratio(q, w) >= FUZZY_RATIO)

    return {w for w in name_words if any(same(q, w) for q in query_words)}


def _has_pair(numbers: list[float], a: float, b: float) -> bool:
    return any(x == a and y == b for x, y in itertools.pairwise(numbers))


def _explains_pair(item: dict, pair: tuple[float, float]) -> bool:
    """True bila ukuran "a x b" ada di nama alat atau kapasitasnya (3x3 bukan 3x4)."""
    return _has_pair(numbers_in(item["name"]), *pair) or _has_pair(
        numbers_in(item.get("capacity") or ""), *pair
    )


def dimensions_and_numbers(raw_name: str) -> tuple[list[tuple[float, float]], list[float]]:
    """Pairs written "a x b" and the other numbers of the name."""
    dims = [
        (float(a.replace(",", ".")), float(b.replace(",", ".")))
        for a, b in _DIMENSION.findall(raw_name)
    ]
    return dims, numbers_in(_DIMENSION.sub(" ", raw_name))


def _same_group(a: dict, b: dict) -> bool:
    """Sekategori; bila katalog tidak membawa kategori, kata pertama nama yang sama."""
    if a.get("category") and b.get("category"):
        return a["category"] == b["category"]
    return normalize(a["name"]).split()[:1] == normalize(b["name"]).split()[:1]


def explains(item: dict, n: float) -> bool:
    """True bila angka n ada di nama alat atau cocok dengan kapasitasnya."""
    return n in numbers_in(item["name"]) or fits(n, item.get("capacity"))


def find_twins(raw_name: str, top_id: str, catalog: list[dict]) -> list[str]:
    """item_id sekategori yang cocok dengan nama mentah sama baiknya dengan `top_id`.

    Kata nama mentah yang ada di nama top-1 (kata jangkar) harus ada juga di nama kembaran, dan
    angka yang dijelaskan top-1 harus dijelaskan juga oleh kembaran. Tanpa kata jangkar, atau tanpa
    angka di nama mentah yang dijelaskan top-1, tidak ada kembaran.
    """
    top = next((i for i in catalog if i["item_id"] == top_id), None)
    if top is None:
        return []
    anchors = _anchors(_words(raw_name), _words(top["name"]))
    if not anchors:
        return []
    dims, singles = dimensions_and_numbers(raw_name)
    pairs = [d for d in dims if _explains_pair(top, d)]
    # a pair the top does not explain ("x4" meaning four pieces) counts as plain numbers
    singles += [n for d in dims if d not in pairs for n in d]
    numbers = [n for n in singles if explains(top, n)]
    if not numbers:
        return []  # hanya kembaran kapasitas: tanpa angka yang sama, nama umum tidak dipaksa review
    return [
        item["item_id"]
        for item in catalog
        if item["item_id"] != top_id
        and _same_group(item, top)
        and anchors <= _kind_words(item["name"])
        and all(explains(item, n) for n in numbers)
        and all(_explains_pair(item, d) for d in pairs)
    ]


def capacity_hint(raw_name: str, top_id: str, catalog: list[dict]) -> str | None:
    """Satu-satunya alat sekategori yang kapasitasnya cocok dengan angka di nama mentah.

    Hanya bila top-1 tidak menjelaskan satu pun angka itu, dan alat tersebut berbagi kata dengan nama
    mentah (supaya jumlah barang seperti "matras 2" tidak dibaca sebagai kapasitas).
    """
    top = next((i for i in catalog if i["item_id"] == top_id), None)
    numbers = numbers_in(raw_name)
    if top is None or not numbers or any(explains(top, n) for n in numbers):
        return None
    words = _words(raw_name)
    fitting = [
        item["item_id"]
        for item in catalog
        if item["item_id"] != top_id
        and _same_group(item, top)
        and any(fits(n, item.get("capacity")) for n in numbers)
        and words & _words(item["name"])
    ]
    return fitting[0] if len(fitting) == 1 else None


def settle(
    raw_name: str,
    scored: list[tuple[str, float]],
    catalog: list[dict],
    t_auto: float,
    t_review: float,
) -> list[tuple[str, float]]:
    """Terapkan petunjuk kapasitas dan batas kembaran pada daftar kandidat (urut menurun)."""
    if not scored or scored[0][1] < t_review:
        return scored
    cap = t_auto - MARGIN
    scores = dict(scored)
    top_id, top = scored[0]

    hint = capacity_hint(raw_name, top_id, catalog)
    if hint is not None:
        if top >= cap:
            scores[top_id] = cap - STEP
            scores[hint] = cap
        else:
            scores[hint] = max(scores.get(hint, 0.0), top + STEP)
        top_id, top = hint, scores[hint]

    twins = find_twins(raw_name, top_id, catalog)
    if twins:
        top = min(top, cap)
        scores = {i: (top if i == top_id else min(s, top - STEP)) for i, s in scores.items()}
        lifted = sorted(twins, key=lambda i: scores.get(i, 0.0), reverse=True)[:MAX_LIFTED]
        for rank, item_id in enumerate(lifted, start=1):
            scores[item_id] = max(scores.get(item_id, 0.0), top - STEP * rank)

    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)