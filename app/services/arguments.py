"""Argument extraction for the assistant: reads the slots of the function chosen by the router.

One pure extractor per slot (items, dates, order code, order status, customer name);
`extract_args` calls only those relevant to the function. Extraction reports what it can read
and leaves the rest empty; whether the arguments are enough is decided by the argument policy
(`app/services/policy.py`). Item names are matched with any object that has `rank` and
`decide` (the Model B ranker in production, a fake in tests).

Status asked about, from the earliest status word. None when the question asks for a time
    ("kapan ..."), or is about collateral ("jaminan", "ktp", "sim") without naming a status
    after the word "status".
"""

import re
from calendar import monthrange
from datetime import date, timedelta
from typing import Literal, NamedTuple, Protocol

from rapidfuzz import fuzz, process

from app.intent.features import READINESS_CUE
from app.intent.policy import CONDITION_RE, stock_conditions
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    AssistantArgs,
    ItemKind,
    ItemMatch,
    OrderStatus,
    RecapFocus,
    StockCondition,
    StockFilter,
    StockScope,
)
from app.schemas.extract import CatalogItem
from app.services.rule_parser import _MONTHS as MONTHS
from app.services.rule_parser import parse_date

AMBIGUOUS_MIN = 0.10  # a review match lists the candidates scoring at least this
WEAK_MIN = 0.10  # below this a catalog item is not even suggested for an unknown mention
MAX_CANDIDATES = 3
MIN_GREEDY_WORDS = 3  # shorter segments are never split without a connector
SPELLING_CUTOFF = 80  # lowest similarity (0-100) at which a catalog word replaces a typed word
MIN_CORRECTABLE = 4  # shorter words ("sb") are never corrected
MIN_WORD_PART = 3  # each half of a glued word has at least this many letters
CATALOG_WORD = re.compile(r"[a-z]{3,}")
CONNECTORS = ("sama", "dan", "dengan", "serta", "plus", ",", "&", "+", "/")
# Words of a question that are never part of an item name. "kap" and "kapasitas" are not here:
# they belong to the name when a number follows them.
STOP_WORDS = frozenset(
    {
        "dicuci", "diperbaiki", "harganya", "jadi", "kalau", "kategori", "kategorinya", "kotor",
        "masuk", "msh", "nganggur", "rekap", "rusak", "sekalian", "servis", "tarifnya", "terus",
        "ada", "apa", "aja", "berapa", "brp", "besok", "cek", "cari", "dong", "ga", "gak", "harga",
        "hrg", "hari", "ini", "info", "juga", "kak", "lagi", "lihat", "liat", "masih", "min",
        "mohon", "pesan", "ready", "sehari", "sekarang", "sewa", "sewanya", "sih", "sisa", "skrg",
        "stock", "stok", "stoknya", "tarif", "tersedia", "tolong", "udah", "unit", "untuk", "buat",
        "ya", "yang", "yg", "nggak", "ngga", "enggak", "engga", "gk" ,"lusa",
        "mau", "di", "dari", "bisa",
        "diservis", "service", "perbaikan", "dibaikin", "dibenerin", "benerin", "dibetulin",
        "betulin", "reparasi", "direparasi", "maintenance", "saja",
    }
)
# Words that end a customer name or can never be one, besides catalog words and order codes.
NAME_STOP_WORDS = STOP_WORDS | frozenset(
    {
        "alat", "ambil", "ambilnya", "atas", "barang", "baru", "batal", "belum", "blm", "cancel",
        "daftar", "dari", "detail", "di", "diajukan", "diambil", "dibawa", "dikembalikan",
        "disiapkan", "disiapin", "gimana", "identitas", "isi", "jadwal", "jaminan", "jaminannya",
        "kapan", "kartu", "ktm", "ktp", "mana", "masuk", "nama", "ngambil", "nya", "nyewa", "order",
        "orderan", "pelajar", "pernah", "pesanan", "pesanannya", "pesen", "pesenan", "punya",
        "punyanya", "resi", "riwayat", "si", "siapa", "sim", "status", "statusnya", "sudah", "saya",
        "aku", "gue", "gw", "sy", "apakah",
        # generic item and filler words: "atas nama Rudi alatnya ready" names Rudi, not "Rudi alatnya"
        "alatnya", "barangnya", "semua", "semuanya", "seluruh", "saja", "jenis", "macam", "list",
        "toko", "habis", "hampir", "kosong", "menipis", "tipis",
    }
)

# Dates (rekap_harian)
UNCLEAR_RANGE = re.compile(
    r"\bsejak\b|\bterakhir\b|\bkemarin[- ]kemarin\b"
    r"|\bdari\b.*\b(?:sampai|sampe|s/d)\b.*\b(?:sekarang|skrg|hari ini)\b"
)
MONTH_NAME = "(?:" + "|".join(MONTHS) + r")\b"
# "7-9 des", "tgl 3 sampai 5", "28 nov sampai 2 des". Digits that belong to a longer number,
# a numeric date, or an order code do not count.
DAY_RANGE = re.compile(
    rf"(?<![\d\-/])(\d{{1,2}})(?:\s+({MONTH_NAME}))?"
    r"\s*(?:-|sampai|sampe|s/d)\s*(?:(?:tgl|tanggal)\s*)?"
    rf"(\d{{1,2}})(?![\d\-/])(?:\s+({MONTH_NAME}))?"
)

# Connector words must stand alone ("sandal" holds "dan"); connector symbols split anywhere.
SEGMENT_BREAK = re.compile(
    r"\b(?:" + "|".join(c for c in CONNECTORS if c.isalpha()) + r")\b"
    + "|[" + re.escape("".join(c for c in CONNECTORS if not c.isalpha())) + "]"
)
# "hari ini", a rental duration ("3 harinya", "paket 3 hari"), question and exclamation marks, and periods that are
# not a decimal point.
# A date in the question is not part of an item name: "tgl 12", "tanggal 12 sampai 14 des", "12 des 2026",
# "12-14 des", "5/12".
DATE_PHRASE = (
    r"\b(?:tgl|tanggal)\s*\d{1,2}(?:\s*(?:-|sampai|sampe|s/d)\s*(?:(?:tgl|tanggal)\s*)?\d{1,2})?"
    rf"(?:\s+{MONTH_NAME}(?:\s+\d{{4}})?)?"
    rf"|\b\d{{1,2}}(?:\s*(?:-|sampai|sampe|s/d)\s*\d{{1,2}})?\s+{MONTH_NAME}(?:\s+\d{{4}})?"
    r"|(?<![\d/])\d{1,2}/\d{1,2}(?![\d/])"
)
DATE_RE = re.compile(DATE_PHRASE)
SEGMENT_NOISE = re.compile(
    rf"{DATE_PHRASE}|\bhari ini\b|(?:\bpaket\s+)?\b\d+\s*hari(?:nya)?\b|[?!]|(?<!\d)\.|\.(?!\d)"
)
LITER = re.compile(r"(\d)\s*liter\b")  # the catalog writes capacities as "60L"
CAPACITY_WORDS = frozenset({"kap", "kapasitas", "kapasitasnya"})
DIGIT_WORDS = {
    "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9,
}
_ANY_DIGIT = "|".join(DIGIT_WORDS)
_ABOVE_ONE = "|".join(word for word in DIGIT_WORDS if word != "satu")
# "enam puluh lima", "tiga puluh", "dua belas", "sepuluh", "sebelas", "seratus" or a single digit word.
NUMBER_WORDS = re.compile(
    rf"\b(?:(?P<tens>{_ABOVE_ONE})\s+puluh(?:\s+(?P<ones>{_ANY_DIGIT}))?"
    rf"|(?P<teen>{_ABOVE_ONE})\s+belas"
    rf"|(?P<fixed>sepuluh|sebelas|seratus)"
    rf"|(?P<digit>{_ANY_DIGIT}))\b"
)
FIXED_NUMBERS = {"sepuluh": 10, "sebelas": 11, "seratus": 100}

# Phrases that introduce a customer name, and words that follow a name opening the question.
NAME_LEAD = re.compile(
    r"\b(?:atas nama|orderan dari|pesanan|pesenan|psanan|punyanya|punya|dari|si)\b", re.IGNORECASE
)
NAME_FOLLOWERS = frozenset(
    {
        "ambilnya", "jaminannya", "ngambil", "ninggalin", "nyewa", "pernah", "pesan", "pesanannya",
        "pesen", "sudah", "udah", "yg",
    }
)
GENERIC_WORDS = frozenset(
    {
        "alat", "alatnya", "barang", "barangnya", "semua", "semuanya", "seluruh", "toko",
        "saya", "habis", "menipis", "tipis", "hampir", "kosong", "list", "daftar", "jenis", "macam"
    }
)

MAX_NAME_WORDS = 3
WORD = re.compile(r"[\w\-]+")

class ItemMatcher(Protocol):
    def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]: ...

    def decide(self, top_score: float) -> Literal["auto", "review", "not_found"]: ...


class DateSlot(NamedTuple):
    """Dates read from a question; `unclear` marks a range that was mentioned but not readable."""

    date_from: date | None = None
    date_to: date | None = None
    unclear: bool = False


def extract_args(
    question: str,
    function: AssistantFunction,
    catalog: list[CatalogItem],
    today: date,
    matcher: ItemMatcher,
) -> AssistantArgs:
    """Arguments for `function` read from `question`; slots that cannot be read stay empty."""
    entries = [item.model_dump() for item in catalog]
    if function == AssistantFunction.INFO_ALAT:
        return AssistantArgs(items=extract_items(question, entries, matcher))
    if function == AssistantFunction.CARI_STOK:
        dates = extract_dates(question, today)
        items = extract_items(question, entries, matcher)
        scope = extract_stock_scope(question, items, entries)
        return AssistantArgs(
            items= [] if scope else items,
            stock_scope = scope,
            date_from=dates.date_from,
            date_to=dates.date_to,
            date_unclear=dates.unclear,
        )
    if function == AssistantFunction.KONDISI_STOK:
        items = extract_items(_condition_item_text(question), entries, matcher)
        scope = extract_condition_scope(question, items, entries)
        return AssistantArgs(
            items=[] if scope else items,
            stock_scope=scope,
            conditions=stock_conditions(question) or list(StockCondition),
        )
    if function == AssistantFunction.REKAP_HARIAN:
        dates = extract_dates(question, today)
        focuses = extract_recap_focuses(question)
        return AssistantArgs(
            date_from=dates.date_from,
            date_to=dates.date_to,
            date_unclear=dates.unclear,
            date_missing=recap_date_missing(question, focuses, dates),
            recap_focuses=focuses,
        )
    if function == AssistantFunction.CARI_PESANAN:
        return AssistantArgs(
            order_code=extract_order_code(question),
            order_status=extract_order_status(question),
            customer_name=extract_customer_name(question, entries),
        )
    return AssistantArgs()


# Item of a stock condition question (kondisi_stok)
# Words that only phrase the question about conditions; "alat" and "barang" are generic words only
# when no item word follows them ("alat makan" stays).
CONDITION_FILLER = frozenset({"kondisi", "gimana", "bagaimana", "gmn", "sedang", "semua", "lg", "atau"})
CONDITION_GENERIC = frozenset({"alat", "barang"})


def _condition_item_text(question: str) -> str:
    """`question` without the condition words and phrases, the filler words, and the generic words
    "alat" and "barang", so that only an item name is left: "tenda 4 orang ada yang diservis?" gives
    "tenda 4 orang ada yang ?" and "kondisi alat gimana" gives "". Words in `STOP_WORDS` are left for
    the item extraction to drop.
    """
    words = CONDITION_RE.sub(" ", question.lower()).split()
    kept = []
    for index, word in enumerate(words):
        bare = word.strip("?!.,")
        following = words[index + 1].strip("?!.,") if index + 1 < len(words) else None
        if bare in CONDITION_FILLER:
            continue
        if bare in CONDITION_GENERIC and (
            following is None or following in STOP_WORDS or following in CONDITION_FILLER
        ):
            continue
        kept.append(word)
    return " ".join(kept)


_LOW_WORDS = re.compile(r"\b(?:menipis|tipis|hampir habis|mau habis)\b")
_OUT_WORDS = re.compile(r"\b(?:habis|kosong)\b")
_AVAILABLE_WORDS = re.compile(r"\b(?:tersedia|ready|bisa disewa)\b")

def stock_filter(question: str) -> StockFilter:
    """Stock filter read from the question: HABIS when it asks for items that are out of stock,
    TERSEDIA when it asks for items that are available, MENIPIS when it asks for items that are low in stock, or SEMUA when it asks for all items.
    """
    low = question.lower()
    if _LOW_WORDS.search(low):
        return StockFilter.MENIPIS
    if _OUT_WORDS.search(low):
        return StockFilter.HABIS
    if _AVAILABLE_WORDS.search(low):
        return StockFilter.TERSEDIA
    return StockFilter.SEMUA


def name_family(phrase: str, catalog: list[dict]) -> list[str]:
    """Words of `phrase` that are not catalog words or stop words, in the order they appear."""
    words = re.findall(r"[a-z0-9]+", phrase.lower())
    if not words:
        return []
    return [
        item["item_id"] for item in catalog
        if re.findall(r"[a-z0-9]+", item["name"].lower())[: len(words)] == words
    ]

def item_group(phrase: str, catalog: list[dict]) -> tuple[str, list[str]] | None:
    """The items `phrase` names as a group, as (label, ids): a category when the phrase is a
    category name or one of its parts around "&" ("tenda", "masak" of "Masak & Makan"), otherwise
    the name family ("sleeping bag"). None when nothing matches."""
    for category in dict.fromkeys(item["category"] for item in catalog):
        names = {part.strip().lower() for part in category.split("&")} | {category.lower()}
        if phrase in names:
            return f"kategori {category}", [item["item_id"] for item in catalog if item["category"] == category]
    family = name_family(phrase, catalog)
    return (f'"{phrase}"', family) if family else None

LIST_CUE = re.compile(r"\b(?:apa (?:saja|aja)|list|daftar|(?:yang|yg) tersedia)\b")

def extract_stock_scope(question: str, mentions: list[ItemMatch], catalog: list[dict]) -> StockScope | None:
    """The stock scope the question asks about: a filter (HABIS, TERSEDIA, MENIPIS, SEMUA) 
    and optionally a group of items (label and item ids). None when the question does not ask about stock."""
    if not mentions:
        return None
    if all(mention.jenis == ItemKind.UMUM for mention in mentions):
        return StockScope(filter=stock_filter(question))
    if not LIST_CUE.search(question.lower()):
        return None
    words = [word for segment in _split_segments(question) for word in segment.split()]
    rest = [word for word in words if word not in GENERIC_WORDS]
    group = item_group(" ".join(rest), catalog)
    if group is None:
        return None
    label, item_ids = group
    return StockScope(filter=stock_filter(question), group=label, item_ids=item_ids)

def extract_condition_scope(question: str, mentions: list[ItemMatch], catalog: list[dict]) -> StockScope | None:
    """The condition scope when the question asks about the condition of items in a whole
    e.g: "tenda apa aja yang rusak?" or "alat apa aja yang sedang disiapkan?" returns a StockScope with the group of items and filter SEMUA."""
    if any(mention.jenis == ItemKind.KATALOG for mention in mentions):
        if not LIST_CUE.search(question.lower()):
            return None
        words = [word for segment in _split_segments(_condition_item_text(question)) for word in segment.split()]
        rest = [word for word in words if word not in GENERIC_WORDS]
        group = item_group(" ".join(rest), catalog)
        if group is None:
            return None
        label, item_ids = group
        return StockScope(filter=StockFilter.SEMUA, group=label, item_ids=item_ids)
    if any(mention.weak_candidates for mention in mentions):
        return None
    return StockScope(filter=StockFilter.SEMUA)
        
# Order code, status, and customer name (cari_pesanan)
def extract_order_code(question: str) -> str | None:
    """The first order code in the question as "ORD-YYYYMM-N" with N as typed, or None."""
    extracted = re.search(r"\bORD[\s\-]*(\d{6})[\s\-]*(\d{1,4})\b", question, flags=re.IGNORECASE)
    return f"ORD-{extracted.group(1)}-{extracted.group(2)}" if extracted else None

def extract_order_status(question: str) -> OrderStatus | None:
    """Status asked about, from the earliest status word. None when the question asks for a time
    ("kapan ...") or is about collateral ("jaminan", "ktp", "sim").
    """
    STATUS_WORDS = [
    (OrderStatus.DIAJUKAN, r"baru masuk|diajukan|belum diproses|belum dicek"),
    (OrderStatus.DISIAPKAN, r"disiapkan|disiapin|(?:udah|sudah) siap"),
    (OrderStatus.DIAMBIL, r"diambil|(?:udah|sudah) ambil|ngambil|(?:udah|sudah|masih|lagi) dibawa|lagi di luar|belum balik(?:in)?|masih bawa"),
    (OrderStatus.DIKEMBALIKAN, r"(?:udah|sudah) balik(?:in)?|dikembalikan|dikembaliin|balikin|(?:udah|sudah) kembali"),
    (OrderStatus.BATAL, r"batal|dibatalin|cancel|dicancel|gak jadi|dibatalkan"),
]   
    if re.search(r"\b(?:kapan|(?:tgl|tanggal|jam) (?:brp|berapa))\b", question, flags=re.IGNORECASE):
        return None
    if READINESS_CUE.search(question) and not re.search(r"\bdisiapkan\b", question, flags=re.IGNORECASE):
        return None
    about_collateral = re.search(r"\b(?:jaminan\w*|ktp|ktm|sim|kartu pelajar)\b", question, flags=re.IGNORECASE)
    any_status = "|".join(words for _, words in STATUS_WORDS)
    asks_status = re.search(rf"\bstatus(?:nya)? (?:{any_status})\b", question, flags=re.IGNORECASE)
    if about_collateral and not asks_status:
        return None
    hits = []
    for status, words in STATUS_WORDS:
        found = re.search(rf"\b(?:{words})\b", question, flags=re.IGNORECASE)
        if found:
            hits.append((status, found.start()))
    return min(hits, key=lambda x: x[1])[0] if hits else None


def extract_customer_name(question: str, catalog: list[dict]) -> str | None:
    """Customer name as written, without leading words such as "atas nama" or "pesanan".

    Tried in order: the words after a lead phrase (any case); a run of capitalised words that
    does not start the question or is at least two words long; a capitalised first word followed
    by one of NAME_FOLLOWERS. A lower-case name without a lead phrase is not read.
    """
    
    item_words = {word for item in catalog for word in item["name"].lower().split()}

    def can_be_name(word: str) -> bool:
        low = word.lower()
        return low.isalpha() and low != "ord" and low not in NAME_STOP_WORDS and low not in item_words

    for lead in NAME_LEAD.finditer(question):
        name: list[str] = []
        for word in WORD.findall(question[lead.end() :]):
            if not can_be_name(word) or len(name) == MAX_NAME_WORDS:
                break
            name.append(word)
        if name:
            return " ".join(name)

    words = WORD.findall(question)
    runs: list[tuple[int, list[str]]] = []
    previous = -2
    for index, word in enumerate(words):
        if word[0].isupper() and can_be_name(word):
            if index == previous + 1:
                runs[-1][1].append(word)
            else:
                runs.append((index, [word]))
            previous = index
    for start, run in runs:
        if start > 0 or len(run) > 1:
            return " ".join(run[:MAX_NAME_WORDS])
    if runs and len(words) > 1 and words[1].lower() in NAME_FOLLOWERS:
        return runs[0][1][0]
    return None


# Recap focus (rekap_harian)
def extract_recap_focuses(question: str) -> list[RecapFocus]:
    """Part of the recap the question asks about, read from whole words (any case) refurbished with new rule:

    - MASUK: "masuk" ("pesanan yang masuk hari ini"): orders created on the date (K5). Checked
      first and alone, because it is not a group of the FS recap.
    - TERLAMBAT: "telat", "terlambat", "molor", "lewat" (jadwal), "belum balik" / "belum balikin" /
      "belum kembali". Checked next and alone, so "yg telat balikin" is TERLAMBAT, not KEMBALI.
    - KEMBALI: "kembali", "balik", "balikin", "ngembaliin", "pengembalian", "dikembalikan, mengembalikan, kembaliin".
    - AMBIL: "ambil", "ngambil", "diambil", "pengambilan, mengambil, pengambilannya".
    - DISIAPKAN: "disiapkan", "disiapin", "siapin", "persiapan", "perlu disiapkan".

    FOR MULTI INTENT FOCUS:
    - DISIAPKAN is discarded if AMBIL is already found. So "siapa ambil dan disiapkan" is AMBIL only.
    - TERLAMBAT stands by itself, so "yang telat balikin siapa" indicates late on returning, not returning. "yang telat ambil siapa" is TERLAMBAT only.
    - if query contains word agenda, DISIAPKAN and KEMBALI are returned. Agenda of a day means what is needed to be prepared for that day,
        and who returns the items on that day, while overdue only mention the amount of orders that are overdue

    List would be empty when no focus words are found, the whole recap is shown
    appear ("jadwal ambil dan kembali besok"): the whole recap is shown. "siapa" is not a
    DISIAPKAN word.
    """
    # lower the question then re.search
    query = question.lower()
    found = []
    _TERLAMBAT = re.compile(r"\b(telat|terlambat|molor|lewat|belum balik(?:in)?|belum kembali)\b")
    _AMBIL = re.compile(r"\b(ambil|ngambil|diambil|pengambilan|mengambil|pengambilannya)\b")
    _DISIAPKAN = re.compile(r"\b(disiapkan|disiapin|siapin|persiapan|perlu disiapkan)\b")
    _KEMBALI = re.compile(r"\b(kembali|balik(?:in)?|ngembaliin|pengembalian|dikembalikan|mengembalikan|kembaliin)\b")

    if re.search(r"\bmasuk\b", query):
        return [RecapFocus.MASUK]
    # check for TERLAMBAT next
    if _TERLAMBAT.search(query):
        return [RecapFocus.TERLAMBAT]
    if re.search(r"\bagenda\b", query):
        return [RecapFocus.DISIAPKAN, RecapFocus.KEMBALI]
    
    # check for AMBIL
    if _AMBIL.search(query):
        found.append(RecapFocus.AMBIL)
    # check for DISIAPKAN
    if _DISIAPKAN.search(query) and RecapFocus.AMBIL not in found:
        found.append(RecapFocus.DISIAPKAN)
    # check for KEMBALI
    if _KEMBALI.search(query):
        found.append(RecapFocus.KEMBALI)
    return found


# Day words that name today without a date ("yang ambil sekarang siapa"), for `recap_date_missing`.
TODAY_WORDS = re.compile(r"\b(?:hari ini|sekarang|skrg|tadi|nanti)\b")


def recap_date_missing(question: str, focuses: list[RecapFocus], dates: DateSlot) -> bool:
    """True for a pickup question that names no day at all ("siapa yang akan mengambil sewaan?"):
    the policy then asks for the day (K4) instead of assuming today. A day word ("besok", "tgl 5",
    "hari ini", `TODAY_WORDS`) or any other focus keeps the usual default of today.
    """
    if focuses != [RecapFocus.AMBIL] or dates.date_from or dates.date_to or dates.unclear:
        return False
    return not TODAY_WORDS.search(question.lower())


def extract_dates(question: str, today: date) -> DateSlot:
    """Date or date range of the question; empty when none is mentioned (the policy uses today)."""
    low = question.lower()
    if _is_unclear_range(low):
        return DateSlot(unclear=True)
    for read in (_explicit_range, _phrase_range, _single_day):
        found = read(low, today)
        if found:
            return DateSlot(*found)
    return DateSlot()


def _is_unclear_range(low: str) -> bool:
    """True for an open-ended range: "sejak ...", "... terakhir", "kemarin-kemarin", or
    "dari ... sampai sekarang".
    """
    return bool(UNCLEAR_RANGE.search(low))


def _explicit_range(low: str, today: date) -> tuple[date, date] | None:
    """Two day numbers joined by "-", "sampai", or "sampe", in the named month or the current one.
    A first day without a month takes the month of the second; the year is that of `today`.
    """
    found = DAY_RANGE.search(low)
    if not found:
        return None
    first, first_month, last, last_month = found.groups()
    end_month = MONTHS.get(last_month, today.month)
    start_month = MONTHS.get(first_month, end_month)
    try:
        return date(today.year, start_month, int(first)), date(today.year, end_month, int(last))
    except ValueError:
        return None


def _phrase_range(low: str, today: date) -> tuple[date, date] | None:
    """Weekend, this or next week (or a named day of next week), this month, or a named month."""
    monday = today - timedelta(days=today.weekday())
    weekend = re.search(r"weekend|akhir pekan|sabtu[- ]minggu", low)
    next_week = re.search(r"\b(senin|selasa|rabu|kamis|jumat|sabtu) minggu depan", low)
    month = re.search(r"\bbulan ([a-z]+)", low)
    month_num = None
    if weekend:
        return monday + timedelta(days=5), monday + timedelta(days=6)
    if next_week:
        names = ["senin", "selasa", "rabu", "kamis", "jumat", "sabtu", "minggu"]
        day = monday + timedelta(days=7 + names.index(next_week.group(1)))
        return day, day
    if "minggu depan" in low:
        return monday + timedelta(days=7), monday + timedelta(days=13)
    if "minggu ini" in low:
        return monday, monday + timedelta(days=6)
    if "bulan ini" in low:
        month_num = today.month
    elif month:
        month_num = MONTHS.get(month.group(1))
    if month_num:
        last_day = monthrange(today.year, month_num)[1]
        return date(today.year, month_num, 1), date(today.year, month_num, last_day)
    return None


def _single_day(low: str, today: date) -> tuple[date, date] | None:
    """One day: yesterday, "tgl N", or what `rule_parser.parse_date` reads. "hari ini" gives None."""
    if "hari ini" in low:
        return None
    kemarin = re.search(r"\b(kemarin|kemaren|kmrn)\b", low)
    if kemarin:
        return today - timedelta(days=1), today - timedelta(days=1)
    day = parse_date(low, today=today)
    if day and day.year > today.year and not re.search(r"\b\d{4}\b", low):
        try:
            earlier = day.replace(year=today.year)
        except ValueError:
            earlier = None
        if (today - earlier).days < (day - today).days:
            day = earlier
    if day is None:
        slash_parse = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", low) # d/m
        if slash_parse:
            try:
                day = date(today.year, int(slash_parse.group(2)), int(slash_parse.group(1)))
            except ValueError:
                return None
        day_parse = re.search(r"\b(?:tgl|tanggal)\s*(\d{1,2})\b", low)
        if day_parse:
            try:
                day = date(today.year, today.month, int(day_parse.group(1)))
            except ValueError:
                return None
    return (day, day) if day else None

# Items (cari_stok and info_alat)
def extract_items(question: str, catalog: list[dict], matcher: ItemMatcher) -> list[ItemMatch]:
    """Item mentions in order of appearance, split on connectors and, when needed, by greedy longest match.

    A segment of three words or more is also cut into items without a connector ("flysheet 3x3
    hammock"), even when the whole phrase already matches one item, as long as the pieces are
    different items.
    """
    mentions: list[ItemMatch] = []
    for segment in _split_segments(question):
        words = segment.split()
        if len(words) >= MIN_GREEDY_WORDS:
            sure = _is_auto(segment, catalog, matcher)
            parts = _greedy_split(words, catalog, matcher, skip_whole=sure)
            if _are_different_items(parts, catalog, matcher):
                mentions.extend(_match_segment(part, catalog, matcher) for part in parts)
                continue
        mentions.append(_match_segment(segment, catalog, matcher))
    return mentions


def _are_different_items(parts: list[str], catalog: list[dict], matcher: ItemMatcher) -> bool:
    """True for two or more parts whose best matches are all different items."""
    top = [_rank(part, catalog, matcher)[0][0] for part in parts]
    return len(parts) >= 2 and len(set(top)) == len(top)


def _is_auto(text: str, catalog: list[dict], matcher: ItemMatcher) -> bool:
    if not any(char.isalpha() for char in text):  # a bare number is a size, not an item
        return False
    ranked = _rank(text, catalog, matcher)
    return bool(ranked) and matcher.decide(ranked[0][1]) == "auto"


def _rank(text: str, catalog: list[dict], matcher: ItemMatcher) -> list[tuple[str, float]]:
    """Ranking of `text`, or of its spelling-corrected form when that one scores at least as high."""
    ranked = matcher.rank(text, catalog)
    corrected = _correct_spelling(text, catalog)
    if corrected == text:
        return ranked
    retried = matcher.rank(corrected, catalog)
    if retried and (not ranked or retried[0][1] >= ranked[0][1]):
        return retried
    return ranked


def _correct_spelling(text: str, catalog: list[dict]) -> str:
    """Replaces words unknown to the catalog: first by two catalog words they are glued from
    ("gaskaleng"), otherwise by a very similar catalog word ("sentr"). Other words stay.
    """
    vocabulary = {word for item in catalog for word in CATALOG_WORD.findall(item["name"].lower())}
    return " ".join(_correct_word(word, vocabulary) for word in text.split())


def _correct_word(word: str, vocabulary: set[str]) -> str:
    if len(word) < MIN_CORRECTABLE or not word.isalpha() or word in vocabulary:
        return word
    for cut in range(MIN_WORD_PART, len(word) - MIN_WORD_PART + 1):
        if word[:cut] in vocabulary and word[cut:] in vocabulary:
            return f"{word[:cut]} {word[cut:]}"
    candidates = sorted(entry for entry in vocabulary if len(entry) >= MIN_CORRECTABLE)
    closest = process.extractOne(word, candidates, scorer=fuzz.ratio, score_cutoff=SPELLING_CUTOFF)
    return closest[0] if closest else word


def _numbers_to_digits(text: str) -> str:
    """Replaces Indonesian number words in lower-cased `text` by digits ("enam puluh lima" -> "65")."""

    def value(match: re.Match[str]) -> str:
        if match["tens"]:
            return str(DIGIT_WORDS[match["tens"]] * 10 + DIGIT_WORDS.get(match["ones"], 0))
        if match["teen"]:
            return str(10 + DIGIT_WORDS[match["teen"]])
        if match["fixed"]:
            return str(FIXED_NUMBERS[match["fixed"]])
        return str(DIGIT_WORDS[match["digit"]])

    return NUMBER_WORDS.sub(value, text)


def _split_segments(question: str) -> list[str]:
    """Lower-cased segments between connectors with question words removed; empty segments dropped.

    Number words become digits first, so "carrier enam puluh liter" reads as "carrier 60l".
    """
    digits = _numbers_to_digits(question.lower())
    has_date = bool(DATE_RE.search(digits))
    low = LITER.sub(r"\1l", SEGMENT_NOISE.sub(" ", digits))
    segments: list[str] = []
    for part in SEGMENT_BREAK.split(low):
        words = part.split()
        kept = [word for index, word in enumerate(words) if _belongs_to_item(word, words[index + 1 : index + 2])]
        if not kept:
            continue
        segment = " ".join(kept)
        if _is_date_residue(segment, has_date):
            continue
        segments.append(_fill_ellipsis(segment, segments))
    return segments


def _is_date_residue(segment: str, has_date: bool) -> bool:
    """True for a segment of digits only in a question that has a date phrase: the second day of
    "tgl 20 sama 21" is a date, not an item (S40c)."""
    return has_date and segment.isdigit()


# Ellipsis (K7, E1-E3): "tenda 4 orang ada ga, kalau yang 6 orang?" asks for "tenda 6 orang". A size
# is a number with a capacity unit, kept glued as typed ("45l", never "45 l", which the ranker
# matches to another carrier).
_SIZE = r"(\d+)\s*(orang|org|p|l)\b"
_ONLY_SIZE = re.compile(rf"^(?:(?:kap|kapasitas|kapasitasnya)\s+)?{_SIZE}$")
_HAS_SIZE = re.compile(_SIZE)


def _fill_ellipsis(segment: str, previous: list[str]) -> str:
    """A segment that is only a size ("6 orang", "kap 6 orang", "45l"), right after a segment that
    has a size, becomes that segment with its size replaced: ("tenda 4 orang", "6 orang") gives
    "tenda 6 orang", ("carrier 60l", "45l") gives "carrier 45l". Any other segment is returned
    unchanged, so "2 matras" after "tenda 4 orang" stays a mattress.
    """
    if not _ONLY_SIZE.match(segment) or not previous or not _HAS_SIZE.search(previous[-1]):
        return segment
    size = _HAS_SIZE.search(segment).group(0)
    return _HAS_SIZE.sub(lambda _: size, previous[-1], count=1)


def _belongs_to_item(word: str, following: list[str]) -> bool:
    """A capacity word stays only before a number ("kap 6"); other words stay unless they are stop words."""
    if word in CAPACITY_WORDS:
        return bool(following) and following[0][0].isdigit()
    return word not in STOP_WORDS


def _greedy_split(
    words: list[str], catalog: list[dict], matcher: ItemMatcher, skip_whole: bool = False
) -> list[str]:
    """Spans of `words` that match automatically, longest span first from left to right.

    With `skip_whole`, the span that is the whole of `words` is not tried, so a phrase that
    already matches one item is still cut into smaller items.
    """
    found = []
    i = 0
    while i < len(words):
        
        for j in range(len(words) - (1 if skip_whole and i == 0 else 0), i, -1):
            segment = " ".join(words[i:j])
            if _is_auto(segment, catalog, matcher) and not _hides_second_item(words[i:j], catalog, matcher):
                found.append(segment)
                i = j
                break
        else:
            i += 1
    return found

def _hides_second_item(words: list[str], catalog: list[dict], matcher: ItemMatcher) -> bool:
    """True when the span can be cut into two sure items of different categories,
    one of which is what the whole span matched.
    """
    category_of = {item["item_id"]: item["category"] for item in catalog}
    whole_id = _rank(" ".join(words), catalog, matcher)[0][0]
    for i in range(1, len(words)):
        first = " ".join(words[:i])
        second = " ".join(words[i:])
        if _is_auto(first, catalog, matcher) and _is_auto(second, catalog, matcher):
            first_id = _rank(first, catalog, matcher)[0][0]
            second_id = _rank(second, catalog, matcher)[0][0]
            if category_of[first_id] != category_of[second_id] and whole_id in (first_id, second_id):
                return True
    return False

def _is_generic(segment: str) -> bool:
    """
    to filter/catch common or generic words, so that extractor argument does not mistake it for specific item
    """
    return all(word in GENERIC_WORDS for word in segment.split())

def _match_segment(segment: str, catalog: list[dict], matcher: ItemMatcher) -> ItemMatch:
    """
    Match a segment of text to items in catalog or label generic words as UMUM, and unrecognized words as TIDAK_DIKENAL
    Return ItemMatch with its label, the item ids of a catalog mentions or weak candidate of an unrecognized one
    """
    if _is_generic(segment):
        return ItemMatch(raw_name=segment, jenis=ItemKind.UMUM)
    ranked = _rank(segment, catalog, matcher)
    decision = matcher.decide(ranked[0][1]) if ranked else "not_found"
    if decision == "auto":
        return ItemMatch(raw_name=segment, jenis=ItemKind.KATALOG, item_ids=[ranked[0][0]])
    if decision == "review":
        ids = [item_id for item_id, score in ranked if score >= AMBIGUOUS_MIN]
        return ItemMatch(raw_name=segment, jenis=ItemKind.KATALOG, item_ids=ids[:MAX_CANDIDATES])
    weak = [item_id for item_id, score in ranked if score >= WEAK_MIN]
    category = {item["item_id"]: item["category"] for item in catalog}
    same = [item_id for item_id in weak if category[item_id] == category[weak[0]]]
    return ItemMatch(raw_name=segment, jenis=ItemKind.TIDAK_DIKENAL, weak_candidates=same[:MAX_CANDIDATES])
