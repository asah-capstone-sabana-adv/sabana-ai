"""Kembaran dan petunjuk kapasitas untuk pemeringkat nama alat.

Classifier menilai tiap pasangan (nama mentah, kandidat) sendiri-sendiri, jadi dua alat kembar
(mis. "Tenda 4-5 Orang" dan "Tenda 4-5 Orang" lain) bisa mendapat skor 0,98 dan 0,02 padahal nama
mentahnya cocok dengan keduanya. Dua pemeriksaan di sini membaca nama dan kapasitas, bukan skor:

- `find_twins`: alat lain sekategori yang cocok dengan nama mentah sama baiknya dengan top-1.
  Bila ada, top-1 tidak boleh auto: skornya dibatasi di bawah ambang auto dan kembarannya
  dinaikkan ke posisi berikutnya supaya pegawai melihat dan memilih.
- `capacity_hint`: top-1 tidak cocok dengan angka di nama mentah, tetapi tepat satu alat
  sekategori cocok ("carrier 60 liter" -> Carrier 60L). Alat itu menjadi top-1, tetap review.

Keduanya hanya menurunkan atau menata ulang, tidak pernah menaikkan pilihan menjadi auto.
"""

from app.matching.features import fits, numbers_in
from app.matching.fuzzy import normalize

MARGIN = 0.01  # jarak di bawah t_auto
STEP = 0.001  # jarak antar kandidat yang dinaikkan
MAX_LIFTED = 2


def _words(text: str) -> set[str]:
    return {w for w in normalize(text).split() if not w.isdigit()}


def _same_group(a: dict, b: dict) -> bool:
    """Sekategori; bila katalog tidak membawa kategori, kata pertama nama yang sama."""
    if a.get("category") and b.get("category"):
        return a["category"] == b["category"]
    return normalize(a["name"]).split()[:1] == normalize(b["name"]).split()[:1]


def _explains(item: dict, n: float) -> bool:
    """True bila angka n ada di nama alat atau cocok dengan kapasitasnya."""
    return n in numbers_in(item["name"]) or fits(n, item.get("capacity"))


def find_twins(raw_name: str, top_id: str, catalog: list[dict]) -> list[str]:
    """item_id sekategori yang cocok dengan nama mentah sama baiknya dengan `top_id`.

    Kata nama mentah yang ada di nama top-1 (kata jangkar) harus ada juga di nama kembaran, dan
    angka yang dijelaskan top-1 harus dijelaskan juga oleh kembaran. Tanpa kata jangkar tidak ada
    kembaran.
    """
    top = next((i for i in catalog if i["item_id"] == top_id), None)
    if top is None:
        return []
    anchors = _words(raw_name) & _words(top["name"])
    if not anchors:
        return []
    numbers = [n for n in numbers_in(raw_name) if _explains(top, n)]
    return [
        item["item_id"]
        for item in catalog
        if item["item_id"] != top_id
        and _same_group(item, top)
        and anchors <= _words(item["name"])
        and all(_explains(item, n) for n in numbers)
    ]


def capacity_hint(raw_name: str, top_id: str, catalog: list[dict]) -> str | None:
    """Satu-satunya alat sekategori yang kapasitasnya cocok dengan angka di nama mentah.

    Hanya bila top-1 tidak menjelaskan satu pun angka itu, dan alat tersebut berbagi kata dengan nama
    mentah (supaya jumlah barang seperti "matras 2" tidak dibaca sebagai kapasitas).
    """
    top = next((i for i in catalog if i["item_id"] == top_id), None)
    numbers = numbers_in(raw_name)
    if top is None or not numbers or any(_explains(top, n) for n in numbers):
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