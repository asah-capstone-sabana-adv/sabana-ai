# tests/test_rule_parser.py
from datetime import date

import pytest

from app.services.rule_parser import (
    ParsedItem,
    parse_date,
    parse_item_line,
    parse_order,
)

# 2026-11-05 adalah hari Kamis
TODAY = date(2026, 11, 5)


# ---------- satu baris barang ----------
@pytest.mark.parametrize(
    ("line", "raw_name", "quantity", "attribute"),
    [
        # jumlah di akhir
        ("1. kompas orienteering (3)", "kompas orienteering", 3, None),
        ("1. flysheet hexagonal x4", "flysheet hexagonal", 4, None),
        ("4. matras foil x 1", "matras foil", 1, None),
        ("3. kaleng gas baru 3x", "kaleng gas baru", 3, None),
        ("1 sleeeping bag 1x", "sleeeping bag", 1, None),
        ("2. flyseet 3x4 1 buah", "flyseet 3x4", 1, None),
        ("2 tenda molucas 6 pro - 4", "tenda molucas 6 pro", 4, None),
        ("• tenda wild shell 2x", "tenda wild shell", 2, None),
        # jumlah di awal
        ("2. 1x topi trail", "topi trail", 1, None),
        ("5. 1 buah Refill gas", "Refill gas", 1, None),
        ("3. 3 Carrier Consina warna orange", "Carrier Consina warna orange", 3, None),
        # kata bilangan, hanya di awal atau akhir
        ("1. kursi lipat sandaran dua", "kursi lipat sandaran", 2, None),
        ("3. satu sleeping bag polar bulu tebal", "sleeping bag polar bulu tebal", 1, None),
        # ukuran dalam kurung bukan jumlah
        ("2. Flyseet (3x3) (2)", "Flyseet", 2, "3x3"),
        ("7. Flyseet (3x3)", "Flyseet", None, "3x3"),
        # tanpa jumlah
        ("2. sepatu", "sepatu", None, None),
        ("4 kaleng gaz baru warna hijau", "kaleng gaz baru warna hijau", None, None),
        # kapasitas atau ukuran yang menyatu dengan nama tetap di raw_name
        ("1. tenda kap 6 (1)", "tenda kap 6", 1, None),
        ("8. tenda 4p", "tenda 4p", None, None),
        ("1. carrier 60L", "carrier 60L", None, None),
    ],
)
def test_parse_item_line(line, raw_name, quantity, attribute):
    assert parse_item_line(line) == ParsedItem(raw_name, quantity, attribute)


def test_angka_telanjang_di_ujung_tidak_ditebak_sebagai_jumlah():
    # 'tenda kap 4' dan 'tenda dome 4' adalah kapasitas, bukan jumlah.
    # Parser tidak menebak: angka tetap di raw_name dan jumlah None.
    item = parse_item_line("1. tenda kap 4")

    assert item == ParsedItem("tenda kap 4", None, None)


@pytest.mark.parametrize(
    "line",
    [
        "Nama (nama sesuai nomor yg wa): Rani",
        "kirim list barang yang mau disewa:",
        "tanggal ambil dan kisaran jam ambil barang: Rabu",
        "thanks min",
        "",
    ],
)
def test_baris_bukan_barang_ditolak(line):
    assert parse_item_line(line) is None


# ---------- tanggal ----------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tanggal ambil: 03-11-2026", date(2026, 11, 3)),
        ("tanggal ambil: 20/09/2026 jam 7 pagi", date(2026, 9, 20)),
        ("tanggal ambil: 24-10-2026 jam 13.00", date(2026, 10, 24)),
        ("tanggal ambil: 21-10-26", date(2026, 10, 21)),  # tahun dua digit
        ("TANGGAL AMBIL07-11-2026", date(2026, 11, 7)),  # tanpa spasi
        ("tanggal ambil: 21 Desember", date(2026, 12, 21)),  # tanpa tahun: tahun dari today
        ("tanggal ambil: 21 Oktober", date(2027, 10, 21)),  # sudah lewat, tahun berikutnya
        ("tanggal ambil: 5 november 2026", date(2026, 11, 5)),
        ("tanggal ambil: besok", date(2026, 11, 6)),
        ("tanggal ambil: bsk", date(2026, 11, 6)),
        ("tanggal ambil: lusa", date(2026, 11, 7)),
        ("tanggal ambil: Rabu", date(2026, 11, 11)),  # terdekat mulai today (Kamis)
        ("tanggal ambil: Kamis", date(2026, 11, 5)),  # hari yang sama = today sendiri
        ("tanggal ambil:", None),  # kosong
        ("tanggal ambil: 31-02-2026", None),  # tidak valid
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text, TODAY) == expected


# ---------- seluruh chat (tujuh contoh dari data DS) ----------
def test_chat_477_typo():
    text = (
        "CONTOH format boking lewat whatsapp\n"
        "Nama (nama sesuai nomor yg wa): Rani\n"
        "tanggal ambil dan kisaran jam ambil barang: 03-11-2026\n"
        "kirim list barang yang mau disewa:\n\n"
        "1 sleeeping bag 1x\n"
        "2 tenda molucas 6 pro - 4\n"
        "3 senter kepala 1x\n"
        "4 kaleng gaz baru warna hijau"
    )

    order = parse_order(text, date(2026, 10, 13))

    assert order.customer_name == "Rani"
    assert order.pickup_date == date(2026, 11, 3)
    assert [(i.raw_name, i.quantity) for i in order.items] == [
        ("sleeeping bag", 1),
        ("tenda molucas 6 pro", 4),
        ("senter kepala", 1),
        ("kaleng gaz baru warna hijau", None),
    ]


def test_chat_081_judul_diubah_dan_ukuran():
    text = (
        "CONTOH format boking lewat whatsapp\n"
        "Nama (nama sesuai nomor yg wa) Taufik\n"  # titik dua hilang
        "tanggal ambil dan kisaran jam ambil barang 24-10-2026 jam 13.00\n"
        "kirim list barang yang mau disewa:\n\n"
        "1. jas hujan\n"
        "2. Flyseet (3x3) (2)\n"
        "3. kaleng gas baru 3x\n"
        "4. TIANG FLYSEET (4)"
    )

    order = parse_order(text, date(2026, 10, 5))

    assert order.customer_name == "Taufik"
    assert order.pickup_date == date(2026, 10, 24)
    assert [(i.raw_name, i.quantity, i.attribute) for i in order.items] == [
        ("jas hujan", None, None),
        ("Flyseet", 2, "3x3"),
        ("kaleng gas baru", 3, None),
        ("TIANG FLYSEET", 4, None),
    ]


def test_chat_628_barang_sebelum_nama_dan_tanggal():
    text = (
        "CONTOH format boking lewat whatsapp\n"
        "kirim list barang yang mau disewa:\n"
        "1 tenda prisma pramuka (2)\n"
        "2 cooking set\n"
        "Nama (nama sesuai nomor yg wa): MARIO WIJAYA\n"
        "tanggal ambil dan kisaran jam ambil barang: besok"
    )

    order = parse_order(text, date(2026, 10, 15))

    assert order.customer_name == "MARIO WIJAYA"
    assert order.pickup_date == date(2026, 10, 16)
    assert [(i.raw_name, i.quantity) for i in order.items] == [
        ("tenda prisma pramuka", 2),
        ("cooking set", None),
    ]


def test_chat_096_tanggal_kosong():
    text = (
        "CONTOH format boking lewat whatsapp\n"
        "Nama (nama sesuai nomor yg wa): Arya\n"
        "tanggal ambil dan kisaran jam ambil barang:\n"
        "kirim list barang yang mau disewa:\n\n"
        "1. tenda kap 6 (1)\n"
        "2. panggangan\n"
        "3. sarung tangan gunung 2 buah"
    )

    order = parse_order(text, date(2026, 10, 25))

    assert order.pickup_date is None
    assert [(i.raw_name, i.quantity) for i in order.items] == [
        ("tenda kap 6", 1),
        ("panggangan", None),
        ("sarung tangan gunung", 2),
    ]


def test_label_nama_pemesan_dan_tanpa_spasi():
    assert parse_order("Nama pemesan: fikri\n1. tenda", TODAY).customer_name == "fikri"
    assert parse_order("Namahanif\n1. tenda", TODAY).customer_name == "hanif"


def test_baris_penutup_diabaikan():
    text = "Nama: Dita\n1. matras\nterima kasih\nthanks min"

    order = parse_order(text, TODAY)

    assert [i.raw_name for i in order.items] == ["matras"]


def test_teks_tanpa_format_tidak_error():
    order = parse_order("halo kak mau sewa tenda", TODAY)

    assert order.customer_name is None
    assert order.pickup_date is None
    assert order.items == []


# ---------- nomor telepon di baris nama ----------
@pytest.mark.parametrize(
    ("name_line", "expected"),
    [
        ("Nama: Dimas Setiawan (085712345678).", "Dimas Setiawan"),
        ("Nama: Rani 0812-3456-7890", "Rani"),
        ("Nama: Budi / +62 812 3456 7890", "Budi"),
        ("Nama: Sari, WA 081234567890", "Sari"),
        ("Nama: Tono (HP: 0812.3456.7890)", "Tono"),
        ("Nama: Wati 6281234567890", "Wati"),
        ("Nama: 081234567890", None),
        ("Nama: Fikri", "Fikri"),
        ("Nama: Dita Ayu (Bandung)", "Dita Ayu (Bandung)"),
        ("Nama: Nova 2026", "Nova 2026"),
    ],
)
def test_nomor_telepon_dibuang_dari_nama(name_line, expected):
    order = parse_order(f"{name_line}\n1. tenda", TODAY)

    assert order.customer_name == expected


# ---------- nama di chat santai ----------
@pytest.mark.parametrize(
    ("name_line", "expected"),
    [
        ("nama saya dika terima kasih, ambilnya senin abis dzuhur", "dika"),
        ("nama saya Indah Ramadhan", "Indah Ramadhan"),
        ("nama saya Larasii ambilnya 21-09-2026 makasih kak 😁", "Larasii"),
        ("nama saya wulan firmansyah", "wulan firmansyah"),
        ("atas nama aku Siti Rahma ya kak", "Siti Rahma"),
        ("nama gue Bagas mau ambil besok", "Bagas"),
        ("Nama: gw Rio, 24 oktober", "Rio"),
        ("nama sy Dewi 24 oktober", "Dewi"),
        ("nama aq Tari!", "Tari"),
        ("Nama: Rani Saputri", "Rani Saputri"),
        ("Nama: Sari WA 0857-1234-5678", "Sari"),
        ("atas nama Siti Rahma", "Siti Rahma"),
        ("Nama: Kak Rani", "Kak Rani"),
        ("nama saya", None),
        ("nama saya 😁", None),
        ("nama saya, ambil senin", None),
    ],
)
def test_nama_chat_santai_berhenti_di_akhir_nama(name_line, expected):
    order = parse_order(f"1. tenda\n{name_line}", TODAY)

    assert order.customer_name == expected
