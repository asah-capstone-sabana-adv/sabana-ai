"""Alternative items to suggest when a requested item is not available (POST-06, pure part).

Pure calculation: no LLM, no backend call, no I/O. The caller decides which stock numbers to pass
(`ready` now, or the units available on a date), so this module does not care where they come from.

An item is a candidate alternative of the requested item when ALL of these hold:
1. it is a different item in the same category;
2. it is the same kind of thing: the first significant word of one name appears in the other
   name (parentheses, digits, and generic words are ignored), so "Tenda Keluarga Malano" and
   "Tenda Tendaki Borneo" match, while "Raincover Tas Carrier" does not match "Carrier 60L".
   Reading a name stops after a complement word ("cover", "pelindung", "raincover", "tiang"):
   the words after it name the protected or held item, so "Gaiter Cover Pelindung Sepatu" is
   not an alternative to "Sepatu Hiking";
3. capacity agrees: both have a comparable capacity (same unit, for example orang or liter) or
   neither has one. A tent never stands in for a lantern, and a carrier never for its raincover.
   (Rules 2 and 3 are an addition to the ticket; without them an item with no capacity would
   win over every real alternative.)

Ranking follows the ticket. `score_alternative` gives (smaller_capacity, capacity_gap, -available),
lower is better: capacity at least as large as requested first, then the closest capacity, then
the most units available. Price is deliberately not used. Ties are broken by item_id so the result
is deterministic.

Typical use in the pipeline:
    shortlist = shortlist_candidates(requested, catalog)         # whose stock to fetch (max 4)
    availability = availability_from_stock(stocks)               # {item_id: units} from FsClient
    picks = pick_alternatives(requested, catalog, availability)  # max 2 item_ids
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.schemas.assistant_internal import StockOnDate, StockResult
from app.schemas.extract import CatalogItem

MAX_ALTERNATIVES = 2
SHORTLIST_SIZE = 4
PRICE_NEAR = 0.20  # relative price difference still called "harga mirip" (explanation only)

_GENERIC = frozenset({"dan", "dengan", "set", "outdoor", "portabel", "portable", "pro", "alat"})
# Words of an accessory that protects or holds another item ("Gaiter Cover Pelindung Sepatu",
# "Raincover Tas Carrier", "Tiang Flysheet"); the words after them name the other item, not the
# accessory's own kind, so they are not used to match kinds.
_COMPLEMENT = frozenset({"cover", "pelindung", "raincover", "tiang"})
_PARENS = re.compile(r"\([^)]*\)")
_TOKEN = re.compile(r"[a-z0-9]+")
_DIMENSION = re.compile(r"(\d+(?:[.,]\d+)?)\s*[x\u00d7]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_UNIT = re.compile(r"[a-zA-Z]+")
_UNIT_ALIASES = {"l": "liter", "org": "orang", "p": "orang", "pax": "orang"}
_THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+")


@dataclass(frozen=True)
class Capacity:
    value: float
    unit: str


@dataclass(frozen=True)
class Alternative:
    item_id: str
    name: str
    ready: int
    reasons: tuple[str, ...]


# parsing
def _to_float(text: str) -> float:
    if _THOUSANDS.fullmatch(text):  # "10.000" is ten thousand
        return float(text.replace(".", ""))
    return float(text.replace(",", "."))


def parse_capacity(text: str | None) -> int | None:
    """Largest number in a capacity string, or None without a number (ticket rule).

    "4-5 Orang" -> 5; "60L" -> 60; "70-85 Liter" -> 85; "10.000 mAh" -> 10000; "3x4 m" -> 4.
    Used only to rank candidates. Whether two capacities are comparable is `parse_measure`.
    """
    if not text:
        return None
    numbers = [_to_float(n) for n in _NUMBER.findall(text)]
    return int(max(numbers)) if numbers else None


def parse_measure(text: str | None) -> Capacity | None:
    """Capacity with a unit, used to decide whether two items are comparable.

    "4-5 Orang" -> 4.5 orang; "70-85 Liter" -> 77.5 liter; "3x4 m" -> 12 dimensi (area);
    "10.000 mAh" -> 10000 mah; "2 Meter" -> 2 meter. None when there is no readable number.
    """
    if not text:
        return None
    dimension = _DIMENSION.search(text)
    if dimension:
        return Capacity(_to_float(dimension[1]) * _to_float(dimension[2]), "dimensi")
    numbers = [_to_float(n) for n in _NUMBER.findall(text)]
    if not numbers:
        return None
    word = next((w.lower() for w in _UNIT.findall(text)), "")
    unit = _UNIT_ALIASES.get(word, word)
    value = (numbers[0] + numbers[1]) / 2 if len(numbers) >= 2 and "-" in text else numbers[0]
    return Capacity(value, unit)


def _tokens(name: str) -> list[str]:
    """Words that say what kind of item `name` is; reading stops after a complement word."""
    words = _TOKEN.findall(_PARENS.sub(" ", name.lower()))
    kept: list[str] = []
    for word in words:
        if word in _GENERIC or any(ch.isdigit() for ch in word):
            continue
        kept.append(word)
        if word in _COMPLEMENT:
            break
    return kept


def _same_kind(a: list[str], b: list[str]) -> bool:
    return bool(a and b) and (a[0] in b or b[0] in a)


# eligibility and scoring
def _eligible(requested: CatalogItem, req_cap: Capacity | None, other: CatalogItem) -> bool:
    if other.item_id == requested.item_id or other.category.lower() != requested.category.lower():
        return False
    if not _same_kind(_tokens(requested.name), _tokens(other.name)):
        return False
    other_cap = parse_measure(other.capacity)
    if (req_cap is None) != (other_cap is None):
        return False
    return req_cap is None or other_cap is None or req_cap.unit == other_cap.unit


def score_alternative(
    requested_capacity: int | None, candidate_capacity: int | None, available: int
) -> tuple[int, int, int]:
    """Sort key, lower is better: (smaller_capacity, capacity_gap, -available).

    Kept separate so the store can swap it later (for example to prefer price).
    """
    if requested_capacity is None or candidate_capacity is None:
        return (0, 0, -available)
    smaller = int(candidate_capacity < requested_capacity)
    return (smaller, abs(candidate_capacity - requested_capacity), -available)


def alternative_candidates(
    requested: CatalogItem, catalog: Iterable[CatalogItem]
) -> list[CatalogItem]:
    """Eligible items in preference order, before looking at stock."""
    req_cap = parse_measure(requested.capacity)
    want = parse_capacity(requested.capacity)
    pool = [item for item in catalog if _eligible(requested, req_cap, item)]
    return sorted(
        pool,
        key=lambda i: (score_alternative(want, parse_capacity(i.capacity), 0), i.item_id),
    )


def shortlist_candidates(
    requested: CatalogItem, catalog: Iterable[CatalogItem], limit: int = SHORTLIST_SIZE
) -> list[str]:
    """At most `limit` item_ids whose stock is worth fetching, without looking at stock.

    Same order as the final ranking, so the best alternatives are always inside the shortlist.
    """
    return [item.item_id for item in alternative_candidates(requested, catalog)[:limit]]


def _ranked_with_stock(
    requested: CatalogItem, catalog: Iterable[CatalogItem], availability: Mapping[str, int]
) -> list[CatalogItem]:
    want = parse_capacity(requested.capacity)
    pool = [
        item for item in alternative_candidates(requested, catalog)
        if availability.get(item.item_id, 0) > 0
    ]
    pool.sort(
        key=lambda i: (
            score_alternative(want, parse_capacity(i.capacity), availability[i.item_id]),
            i.item_id,
        )
    )
    return pool


def pick_alternatives(
    requested: CatalogItem,
    catalog: Iterable[CatalogItem],
    availability: Mapping[str, int],
    limit: int = MAX_ALTERNATIVES,
) -> list[str]:
    """At most `limit` item_ids to suggest, best first; empty when none fit.

    `availability` maps item_id to units available; an item missing from it counts as zero.
    """
    if limit <= 0:
        return []
    return [item.item_id for item in _ranked_with_stock(requested, catalog, availability)[:limit]]


# explanation for the answer
def _reasons(requested: CatalogItem, other: CatalogItem) -> tuple[str, ...]:
    reasons = ["jenis sama"]
    req_cap, cand_cap = parse_measure(requested.capacity), parse_measure(other.capacity)
    if req_cap and cand_cap:
        if cand_cap.value == req_cap.value:
            reasons.append("kapasitas sama")
        elif cand_cap.value > req_cap.value:
            reasons.append("kapasitas lebih besar")
        else:
            reasons.append("kapasitas lebih kecil")
    a, b = requested.price_per_day, other.price_per_day
    if a and b is not None:
        change = (b - a) / a
        if abs(change) <= PRICE_NEAR:
            reasons.append("harga mirip")
        else:
            reasons.append("lebih mahal" if change > 0 else "lebih murah")
    return tuple(reasons)


def recommend_alternatives(
    requested: CatalogItem,
    catalog: Iterable[CatalogItem],
    ready: Mapping[str, int],
    *,
    limit: int = MAX_ALTERNATIVES,
) -> list[Alternative]:
    """Same picks as `pick_alternatives`, with name, units, and reasons for the answer template."""
    if limit <= 0:
        return []
    ranked = _ranked_with_stock(requested, catalog, ready)[:limit]
    return [
        Alternative(item.item_id, item.name, ready[item.item_id], _reasons(requested, item))
        for item in ranked
    ]


# FsClient results -> availability
def availability_from_stock(stocks: Mapping[str, StockResult]) -> dict[str, int]:
    """Result of `FsClient.get_stock` -> {item_id: ready}."""
    return {item_id: stock.ready for item_id, stock in stocks.items()}


def availability_on_date(stocks: Mapping[str, StockOnDate]) -> dict[str, int]:
    """Result of `FsClient.get_stock_on` -> {item_id: units available on that date}."""
    return {item_id: stock.available for item_id, stock in stocks.items()}