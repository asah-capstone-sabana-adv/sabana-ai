"""
Parser aturan untuk chat berformat toko (formulir booking WhatsApp).

Membaca bagian yang formatnya pasti: nama, tanggal ambil, dan baris barang
bernomor (nama, jumlah, ukuran). Fungsi di sini murni (tanpa I/O) dan tidak
menebak: bagian yang tidak terbaca dikembalikan sebagai None, bukan diisi nilai
bawaan. Nama alat belum dicocokkan ke katalog di tahap ini (itu tugas matcher).

Aturan mengikuti docs/chat_extraction/labeling_guide.md (4.1 sampai 4.4).
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

_WORD_NUMBERS = {
    "satu": 1,
    "dua": 2,
    "tiga": 3,
    "empat": 4,
    "lima": 5,
    "enam": 6,
    "tujuh": 7,
    "delapan": 8,
    "sembilan": 9,
    "sepuluh": 10,
}
_WORDS = "|".join(_WORD_NUMBERS)

_MONTHS = {
    "januari": 1, "jan": 1,
    "februari": 2, "feb": 2,
    "maret": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "agustus": 8, "agu": 8, "agt": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "desember": 12, "des": 12,
}  # fmt: skip

# Senin = 0 ... Minggu = 6 (sama dengan date.weekday())
_WEEKDAYS = {
    "senin": 0, "selasa": 1, "rabu": 2, "kamis": 3,
    "jumat": 4, "jum'at": 4, "sabtu": 5, "minggu": 6, "ahad": 6,
}  # fmt: skip

# ---------- pola baris ----------
# baris barang: diawali nomor ("1.", "1)", "1-", "1 ") atau bullet ("•", "*", "-")
_ITEM_PREFIX = re.compile(r"^\s*(?:\d+\s*[.)\-]\s*|\d+\s+|[•*–\-]\s*)(?=\S)")
_NAME_LINE = re.compile(
    r"^\s*(?:nama(?:\s+pemesan)?|pemesan|atas\s+nama)\s*(?:\([^)]*\))?\s*[:\-]?\s*(.*)$",
    re.IGNORECASE,
)
_DATE_LINE = re.compile(r"^\s*(?:tanggal|tgl)\b", re.IGNORECASE)

# ---------- pola nomor telepon di baris nama ----------
# nomor Indonesia: awalan 08, 628, atau +62 8, boleh disisipi spasi, "-", atau "."
# (jumlah digit dicek di _strip_phone). Kata penanda sebelum nomor ikut dibuang.
_PHONE = re.compile(
    r"(?:\b(?:wa|whatsapp|hp|no|nomor|telp|tlp|telepon|phone)\b[.:\s]*)*"
    r"(?<!\d)(?:\+?62|0)[\s.\-]?8(?:[\s.\-]?\d)*(?!\d)",
    re.IGNORECASE,
)
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")

# ---------- pola nama di baris nama ----------
# kata ganti diri di depan nama ("nama saya dika", "atas nama aku Sari")
_SELF_REFERENCE = re.compile(r"^(?:saya|aku|gue|gw|sy|aq)\b\s*", re.IGNORECASE)
# kata pembuka klausa berikutnya; nama berhenti sebelum kata ini (mulai dari kata kedua)
_CLAUSE_WORD = re.compile(
    r"\b(?:ambil\w*|diambil|mau|pengen|terima\s*kasih?|makasih|mksh|thanks?|thx|tks"
    r"|untuk|buat|kak|kakak|ya|yaa|yah|dong|tgl|tanggal)\b",
    re.IGNORECASE,
)
# tanda di dalam nama yang menandai akhir nama: koma, titik koma, tanda seru/tanya
_NAME_BREAK = re.compile(r"[,;!?]")
# tanggal numerik (21-09-2026) atau tanggal dengan nama bulan (24 oktober)
_NAME_DATE = re.compile(
    rf"(?<!\d)\d{{1,2}}\s*[-/.]\s*\d{{1,2}}\s*[-/.]\s*\d{{2,4}}(?!\d)"
    rf"|\b\d{{1,2}}\s+(?:{'|'.join(sorted(_MONTHS, key=len, reverse=True))})\b",
    re.IGNORECASE,
)

# ---------- pola jumlah dan ukuran ----------
# ukuran dalam tanda kurung, mis. (3x3). Ukuran tanpa kurung (flyseet 3x4) dianggap
# bagian nama dan tetap di raw_name (labeling_guide 4.4).
_SIZE_PAREN = re.compile(r"\(\s*(\d+\s*[x×]\s*\d+)\s*\)", re.IGNORECASE)

_QTY_PATTERNS = [
    re.compile(r"\(\s*[x×]?\s*(\d+)\s*[x×]?\s*\)\s*$", re.IGNORECASE),  # (2) (x2) (2x)
    re.compile(r"(?:^|\s)[x×]\s*(\d+)\s*$", re.IGNORECASE),  # x4, x 1
    re.compile(r"(?:^|\s)(\d+)\s*[x×]\s*$", re.IGNORECASE),  # 2x, 1 x
    re.compile(
        r"(?:^|\s)(\d+)\s*(?:buah|bh|pcs|pc|unit|set|pasang|biji|pak|lembar)\s*$",
        re.IGNORECASE,
    ),  # 2 buah
    re.compile(r"\s[-–]\s*(\d+)\s*$"),  # ... - 4
]
_QTY_DIGIT_START = [
    re.compile(r"^(\d+)\s*[x×]\s+(?=\S)", re.IGNORECASE),  # 1x gas baru
    re.compile(
        r"^(\d+)\s*(?:buah|bh|pcs|pc|unit|set|pasang|biji|pak|lembar)\s+(?=\S)",
        re.IGNORECASE,
    ),  # 1 buah tenda
    re.compile(r"^(\d+)\s+(?=[^\W\d_])"),  # 3 carrier (angka lalu huruf)
]
_QTY_WORD_END = re.compile(rf"(?:^|\s)({_WORDS})\s*$", re.IGNORECASE)
_QTY_WORD_START = re.compile(rf"^({_WORDS})\s+(?=\S)", re.IGNORECASE)

# ---------- pola tanggal ----------
_DATE_NUMERIC = re.compile(r"(?<!\d)(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{2,4})(?!\d)")
_DATE_MONTH_NAME = re.compile(
    rf"\b(\d{{1,2}})\s+({'|'.join(sorted(_MONTHS, key=len, reverse=True))})\b\.?(?:\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_DATE_RELATIVE = re.compile(r"\b(besok|besuk|bsok|bsk|esok|lusa|hari ini)\b", re.IGNORECASE)
_DATE_WEEKDAY = re.compile(
    rf"\b({'|'.join(re.escape(k) for k in _WEEKDAYS)})\b", re.IGNORECASE
)


@dataclass(frozen=True)
class ParsedItem:
    raw_name: str
    quantity: int | None
    attribute: str | None


@dataclass(frozen=True)
class ParsedOrder:
    customer_name: str | None
    customer_phone: str | None
    customer_city: str | None
    pickup_date: date | None
    items: list[ParsedItem]


def _clean(text: str) -> str:
    """Rapikan spasi, buang tanda pemisah di ujung."""
    return re.sub(r"\s+", " ", text).strip(" \t-–,;:.")


def _clean_name(text: str) -> str:
    """Ambil nama pelanggan dari sisa baris nama.

    Membuang kata ganti diri di depan ("saya", "aku", "gue") lalu memotong teks di
    penanda akhir nama: koma, emoji atau simbol lain, tanggal, atau kata pembuka
    klausa berikutnya ("ambilnya", "terima kasih", "kak"). Kata pembuka klausa
    hanya dipotong mulai kata kedua agar nama yang kebetulan sama tidak hilang.
    Mengembalikan string kosong bila tidak ada nama tersisa.
    """
    text = _SELF_REFERENCE.sub("", text.strip())
    end = len(text)
    for pattern in (_NAME_BREAK, _NAME_DATE):
        match = pattern.search(text)
        if match:
            end = min(end, match.start())
    symbol = next((i for i, c in enumerate(text) if unicodedata.category(c).startswith("S")), None)
    if symbol is not None:
        end = min(end, symbol)
    for match in _CLAUSE_WORD.finditer(text):
        if text[: match.start()].strip():
            end = min(end, match.start())
            break
    return _clean(text[:end])


def _strip_phone(text: str) -> str:
    """Buang nomor telepon Indonesia (08.., 628.., +62 8..) dari teks nama.

    Nomor dengan total 9-14 digit dibuang bersama kata penanda di depannya
    (WA, HP, No, telp) dan kurung atau pemisah di sekitarnya. Teks tanpa nomor
    dikembalikan apa adanya. Nomornya sendiri dibaca terpisah oleh `find_phone`.
    """

    def _drop(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        # kata penanda ("No", "HP") tidak punya digit, jadi aman dihitung di sini
        return "" if 9 <= len(digits) <= 14 else match.group(0)

    stripped = _PHONE.sub(_drop, text)
    if stripped == text:
        return text
    stripped = _EMPTY_BRACKETS.sub("", stripped)
    return re.sub(r"\s+", " ", stripped).strip(" \t-–,;:./|")


def find_phone(text: str) -> str | None:
    """Nomor telepon Indonesia pertama di chat, dinormalkan ke awalan 08.

    Memakai pola `_PHONE` yang sama dengan `_strip_phone`; hanya nomor dengan 9-14 digit
    yang diterima. "+62 812-3456-7890" dan "6281234567890" menjadi "081234567890".
    """
    for match in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if not (9 <= len(digits) <= 14):
            continue
        if digits.startswith("62"):
            digits = "0" + digits[2:]
        return digits
    return None

_CITY_LINE = re.compile(r"^\s*(?:asal(?:\s+kota)?|domisili|kota)\s*[:\-]\s*(.*)$", re.IGNORECASE)   # label: asal, asal kota, domisili

def parse_city(line: str) -> str | None:
    match = _CITY_LINE.search(line)
    return (_clean(match.group(1)) or None) if match else None

def parse_item_line(line: str) -> ParsedItem | None:
    """Urai satu baris barang bernomor. None jika baris bukan baris barang."""
    match = _ITEM_PREFIX.match(line)
    if not match:
        return None
    rest = line[match.end() :].strip()

    # 1. ukuran dalam kurung dipisah dulu, supaya (3x3) tidak terbaca sebagai jumlah
    attribute = None
    size = _SIZE_PAREN.search(rest)
    if size:
        attribute = re.sub(r"\s+", "", size.group(1)).lower().replace("×", "x")
        rest = (rest[: size.start()] + " " + rest[size.end() :]).strip()

    # 2. jumlah: pola paling spesifik dulu
    quantity = None
    for pattern in _QTY_PATTERNS:
        found = pattern.search(rest)
        if found:
            quantity = int(found.group(1))
            rest = rest[: found.start()].rstrip()
            break
    if quantity is None:
        for pattern in _QTY_DIGIT_START:
            found = pattern.match(rest)
            if found:
                quantity = int(found.group(1))
                rest = rest[found.end() :]
                break
    if quantity is None:
        found = _QTY_WORD_END.search(rest)
        if found:
            quantity = _WORD_NUMBERS[found.group(1).lower()]
            rest = rest[: found.start()].rstrip()
    if quantity is None:
        found = _QTY_WORD_START.match(rest)
        if found:
            quantity = _WORD_NUMBERS[found.group(1).lower()]
            rest = rest[found.end() :]

    raw_name = _clean(rest)
    if not raw_name:
        return None
    return ParsedItem(raw_name=raw_name, quantity=quantity, attribute=attribute)


def _next_weekday(today: date, weekday: int) -> date:
    """Hari tersebut yang terdekat mulai dari today (today sendiri jika cocok)."""
    return today + timedelta(days=(weekday - today.weekday()) % 7)


def parse_date(text: str, today: date) -> date | None:
    """Cari satu tanggal di teks. None jika tidak ada atau tidak valid."""
    low = text.lower()

    found = _DATE_NUMERIC.search(low)
    if found:
        day, month, year = (int(g) for g in found.groups())
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            return None

    found = _DATE_MONTH_NAME.search(low)
    if found:
        day = int(found.group(1))
        month = _MONTHS[found.group(2).lower()]
        try:
            if found.group(3):
                return date(int(found.group(3)), month, day)
            candidate = date(today.year, month, day)
            # tanpa tahun: jika sudah lewat dari today, pakai tahun berikutnya
            return candidate if candidate >= today else date(today.year + 1, month, day)
        except ValueError:
            return None

    found = _DATE_RELATIVE.search(low)
    if found:
        word = found.group(1).lower()
        offset = 0 if word == "hari ini" else 2 if word == "lusa" else 1
        return today + timedelta(days=offset)

    found = _DATE_WEEKDAY.search(low)
    if found:
        return _next_weekday(today, _WEEKDAYS[found.group(1).lower()])

    return None


def parse_order(text: str, today: date) -> ParsedOrder:
    """Urai chat berformat toko menjadi nama, tanggal ambil, dan daftar barang."""
    customer_name: str | None = None
    pickup_date: date | None = None
    customer_city: str | None = None
    items: list[ParsedItem] = []

    for line in text.splitlines():
        if not line.strip():
            continue

        city_match = parse_city(line)
        if city_match and customer_city is None:
            customer_city = city_match
            continue

        item = parse_item_line(line)
        if item:
            items.append(item)
            continue

        name_match = _NAME_LINE.match(line)
        if name_match and customer_name is None:
            customer_name = _clean_name(_strip_phone(name_match.group(1))) or None
            continue

        if _DATE_LINE.match(line) and pickup_date is None:
            pickup_date = parse_date(line, today)

    return ParsedOrder(customer_name=customer_name, customer_phone=find_phone(text), customer_city=customer_city, pickup_date=pickup_date, items=items)


def is_store_format(text: str) -> bool:
    """True bila chat punya baris nama dan baris tanggal, ciri formulir booking toko."""
    lines = text.splitlines()
    return any(_NAME_LINE.match(line) for line in lines) and any(_DATE_LINE.match(line) for line in lines)
