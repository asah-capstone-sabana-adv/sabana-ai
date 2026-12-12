# tests/test_rule_parser_contact.py
"""Nomor telepon dan asal pelanggan dari chat berformat toko."""

from datetime import date

import pytest

from app.services.rule_parser import find_phone, parse_city, parse_order

TODAY = date(2026, 11, 5)

STORE_CHAT = """Nama: Rudi Hartono
No hp : 08784156268
Asal : Solo
Pembayaran : Qris
Tanggal ambil: besok
1. Carrier 60L 2 buah
2. Hammock x1
3. 3x Matras"""


# ---------- nomor telepon ----------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("No hp : 08784156268", "08784156268"),
        ("WA 0812-3456-7890", "081234567890"),
        ("hp: 0812 3456 7890", "081234567890"),
        ("WA +62 812-3456-7890", "081234567890"),
        ("6281234567890", "081234567890"),
        ("Nama: Sari (0857.1234.5678)", "085712345678"),
    ],
)
def test_find_phone_normalizes_to_08(text: str, expected: str) -> None:
    assert find_phone(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "0812",  # terlalu pendek
        "ORD-2026-1234",
        "tanggal 12-12-2026",
        "1. Carrier 60L 2 buah",
        "",
    ],
)
def test_find_phone_none_without_a_phone(text: str) -> None:
    assert find_phone(text) is None


def test_find_phone_takes_the_first_number() -> None:
    assert find_phone("WA 081111111111\nhp cadangan 082222222222") == "081111111111"


# ---------- asal ----------
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Asal : Solo", "Solo"),
        ("Asal: Solo", "Solo"),
        ("asal kota: Sleman", "Sleman"),
        ("Asal Kota : Kab. Bantul", "Kab. Bantul"),
        ("Domisili - Bantul", "Bantul"),
        ("ASAL : jakarta selatan", "jakarta selatan"),
        ("  Asal :  Solo  ", "Solo"),
    ],
)
def test_parse_city_keeps_the_text_as_written(line: str, expected: str) -> None:
    assert parse_city(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "Asal:",  # label tanpa isi
        "Asal :   ",
        "1. Carrier 60L 2 buah",
        "Nama: Rudi Hartono",
        "Tanggal ambil: besok",
        "barangnya asalkan bersih ya kak",  # kata "asal" di tengah kalimat
    ],
)
def test_parse_city_none_for_other_lines(line: str) -> None:
    assert parse_city(line) is None


# ---------- parse_order ----------
def test_parse_order_reads_phone_and_city() -> None:
    order = parse_order(STORE_CHAT, TODAY)
    assert order.customer_name == "Rudi Hartono"
    assert order.customer_phone == "08784156268"
    assert order.customer_city == "Solo"
    assert order.pickup_date == date(2026, 11, 6)


def test_parse_order_city_and_phone_lines_are_not_items() -> None:
    order = parse_order(STORE_CHAT, TODAY)
    assert [(i.raw_name, i.quantity) for i in order.items] == [
        ("Carrier 60L", 2),
        ("Hammock", 1),
        ("Matras", 3),
    ]


def test_parse_order_phone_on_the_name_line() -> None:
    order = parse_order("Nama: Sari WA 0857-1234-5678\nTanggal ambil: besok\n1. tenda x1", TODAY)
    assert order.customer_name == "Sari"
    assert order.customer_phone == "085712345678"


def test_parse_order_without_phone_or_city() -> None:
    order = parse_order("Nama: Sari\nTanggal ambil: besok\n1. tenda x1", TODAY)
    assert order.customer_phone is None
    assert order.customer_city is None


def test_parse_order_first_city_wins() -> None:
    chat = "Nama: Sari\nAsal: Solo\nDomisili: Klaten\nTanggal ambil: besok\n1. tenda x1"
    assert parse_order(chat, TODAY).customer_city == "Solo"
