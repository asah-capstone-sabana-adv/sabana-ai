"""Builds the answer evaluation set (Q-jawaban, ASST-14a).

Each case pairs one employee question with the function result the answer composer would
receive, so templates (ASST-09) and LLM answers (ASST-11, ASST-14b) can be scored without
the backend. Results use the shapes in `app/schemas/assistant_internal.py` and contain no real
personal data: names, numbers, and stock figures are invented (item ids follow the catalog
pattern, and a few names and prices are copied from the catalog snapshot).

Every case assumes today is 2026-12-05 (WIB); `days_late` is computed from that date.

Output: data/assistant/answer_questions.jsonl, one JSON object per line:
    id          "aq-<function>-NN"
    question    the employee question
    function    cari_stok | info_alat | rekap_harian | cari_pesanan
    mentions    only for cari_stok and info_alat: the `ItemMatch` list from argument extraction
                (ambiguity, items beyond five, and items not found cannot be read from `result`)
    result      the result shape as JSON (StockResult list, CatalogItem list, RecapResult,
                or OrderSearchResult)
    tags        e.g. kosong, terlambat, ambigu, lebih_dari_lima, jaminan
    notes       what a correct answer must contain (numbers, codes, names)

Target: 20-30 cases, including empty results, late orders, ambiguous items, more than five
rows, and collateral status.

Run: uv run python -m scripts.build_answer_questions
"""

import json
from collections import Counter
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    CollateralStatus,
    CollateralType,
    ItemKind,
    ItemMatch,
    OrderLine,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapResult,
    StockResult,
)
from app.schemas.extract import CatalogItem

TODAY = date(2026, 12, 5)
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "assistant" / "answer_questions.jsonl"

KTP, SIM, KTM = CollateralType.KTP, CollateralType.SIM, CollateralType.KTM
HELD, GIVEN_BACK = CollateralStatus.DITAHAN, CollateralStatus.DIKEMBALIKAN


# builders
def stock(item_id, name, ready, total, *, disiapkan=0, disewa=0, kotor=0, dicuci=0, rusak=0,
          diperbaiki=0) -> StockResult:
    return StockResult(
        item_id=item_id, name=name, ready=ready, disiapkan=disiapkan, disewa=disewa,
        kotor=kotor, dicuci=dicuci, rusak=rusak, diperbaiki=diperbaiki, total=total,
    )


def mention(raw_name, *item_ids) -> ItemMatch:
    return ItemMatch(raw_name=raw_name, jenis=ItemKind.KATALOG if item_ids else ItemKind.TIDAK_DIKENAL, item_ids=list(item_ids))


def order(order_id, status, name, pickup, ret, *, lines=(), ctype=None,
          cstatus=None) -> OrderResult:
    late = (TODAY - ret).days if status == OrderStatus.DIAMBIL and ret < TODAY else None
    return OrderResult(
        order_id=order_id, status=status, customer_short=name, pickup_date=pickup,
        return_date=ret, days_late=late,
        lines=[OrderLine(item_name=n, quantity=q) for n, q in lines],
        collateral_type=ctype, collateral_status=cstatus,
    )


def d(day: int, month: int = 12) -> date:
    return date(2026, month, day)


def dump(result) -> object:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    return [item.model_dump(mode="json") for item in result]


class CaseBook:
    def __init__(self) -> None:
        self.cases: list[dict] = []
        self._counts: Counter = Counter()

    def add(self, function, question, result, tags, notes, mentions=None) -> None:
        self._counts[function] += 1
        case = {
            "id": f"aq-{function.value}-{self._counts[function]:02d}",
            "question": question,
            "function": function.value,
        }
        if mentions is not None:
            case["mentions"] = [m.model_dump(mode="json") for m in mentions]
        case["result"] = dump(result)
        case["tags"] = tags
        case["notes"] = notes
        self.cases.append(case)


# cases
def add_stock_cases(book: CaseBook) -> None:
    fn = AssistantFunction.CARI_STOK
    tenda = stock("TND-03", "Tenda Contoh 4P", 6, 12, disiapkan=1, disewa=1, kotor=1, dicuci=1,
                  rusak=1, diperbaiki=1)
    book.add(fn, "stok tenda 4 orang berapa ya?", [tenda], [],
             "Sebut Tenda Contoh 4P dengan 6 unit ready. Kartu memuat kotor 1, dicuci 1, "
             "rusak 1, diperbaiki 1, total 12.",
             mentions=[mention("tenda 4 orang", "TND-03")])

    book.add(fn, "sleeping bag polar masih ada ga?",
             [stock("TDR-01", "Sleeping Bag Polar", 0, 6, disewa=5, kotor=1)], ["ready_nol"],
             "Sebut jelas bahwa ready 0 untuk Sleeping Bag Polar (total 6, kotor 1). "
             "Jangan menyebut ada stok.",
             mentions=[mention("sleeping bag polar", "TDR-01")])

    book.add(fn, "sb ready berapa?",
             [stock("TDR-01", "Sleeping Bag Polar", 3, 6, disewa=3),
              stock("TDR-02", "Sleeping Bag Dacron", 8, 10, dicuci=2)], ["ambigu"],
             "Dua kandidat: Sleeping Bag Polar ready 3 dan Sleeping Bag Dacron ready 8. "
             "Keduanya harus disebut, jangan memilih satu.",
             mentions=[mention("sb", "TDR-01", "TDR-02")])

    five = [
        stock("MSK-05", "Kompor Gas Portable", 4, 6, disewa=2),
        stock("MSK-11", "Gas Kaleng Isi Ulang", 20, 30, disewa=10),
        stock("MSK-02", "Cooking Set Nesting DS-300", 2, 5, disewa=3),
        stock("TDR-03", "Matras Spon / Foil Outdoor", 9, 12, disewa=2, kotor=1),
        stock("AKS-06", "Headlamp Outdoor", 0, 4, disewa=4),
    ]
    book.add(fn, "cek stok kompor, gas kaleng, nesting, matras sama headlamp", five,
             ["lima_alat"],
             "Lima kalimat atau lima baris: kompor 4, gas 20, nesting 2, matras 9, headlamp 0 "
             "unit ready. Tidak ada kalimat 'belum dicek'.",
             mentions=[mention("kompor", "MSK-05"), mention("gas kaleng", "MSK-11"),
                       mention("nesting", "MSK-02"), mention("matras", "TDR-03"),
                       mention("headlamp", "AKS-06")])

    book.add(fn, "stok kompor, gas, nesting, matras, headlamp, kursi lipat, sama meja lipat?",
             five, ["lebih_dari_lima"],
             "Lima alat pertama dijawab (angka sama seperti kasus lima alat). Satu kalimat "
             "tambahan menyebut yang belum dicek: kursi lipat dan meja lipat.",
             mentions=[mention("kompor", "MSK-05"), mention("gas", "MSK-11"),
                       mention("nesting", "MSK-02"), mention("matras", "TDR-03"),
                       mention("headlamp", "AKS-06"), mention("kursi lipat", "FNT-01"),
                       mention("meja lipat", "FNT-04")])

    book.add(fn, "stok tenda 4 sama hammock ada?", [tenda], ["tidak_ditemukan"],
             "Tenda Contoh 4P 6 unit ready. Hammock disebut tidak ditemukan, tidak dikarang.",
             mentions=[mention("tenda 4", "TND-03"), mention("hammock")])


def add_info_cases(book: CaseBook) -> None:
    fn = AssistantFunction.INFO_ALAT
    tenda = CatalogItem(item_id="TND-03", name="Tenda Contoh 4P", category="Tenda",
                        capacity="4 orang", price_per_day=45000, price_3day=110000)
    book.add(fn, "harga sewa tenda 4 orang berapa?", [tenda], [],
             "Rp45.000 per hari, Rp110.000 untuk 3 hari, kapasitas 4 orang.",
             mentions=[mention("tenda 4 orang", "TND-03")])

    pole = CatalogItem(item_id="AKS-01", name="Trekking Pole Forclaz / Naturehike",
                       category="Furnitur & Aksesori", price_per_day=12000, price_3day=18000)
    book.add(fn, "trekking pole sehari berapa?", [pole], [],
             "Rp12.000 per hari dan Rp18.000 untuk 3 hari. Tidak ada kapasitas, jangan dikarang.",
             mentions=[mention("trekking pole", "AKS-01")])

    sepatu = CatalogItem(item_id="SPT-01", name="Sepatu Hiking Gunung (Karrimor, Rei, Cotrek)",
                         category="Sepatu")
    book.add(fn, "sepatu hiking harganya?", [sepatu], ["harga_kosong"],
             "Harga belum tersedia. Tidak boleh ada angka harga yang dikarang.",
             mentions=[mention("sepatu hiking", "SPT-01")])

    power = CatalogItem(item_id="AKS-05", name="Powerbank Outdoor 10.000 mAh",
                        category="Furnitur & Aksesori", capacity="10.000 mAh", price_per_day=15000)
    book.add(fn, "info powerbank", [power], ["harga_sebagian"],
             "Rp15.000 per hari dan kapasitas 10.000 mAh. Harga 3 hari tidak ada, jangan dikarang.",
             mentions=[mention("powerbank", "AKS-05")])

    kembar = [
        tenda,
        CatalogItem(item_id="TND-04", name="Tenda Tendaki Borneo / Java 4", category="Tenda",
                    capacity="4-5 Orang", price_per_day=50000, price_3day=125000),
    ]
    book.add(fn, "tenda kap 4 harganya berapa?", kembar, ["ambigu"],
             "Dua kandidat: Tenda Contoh 4P (Rp45.000 per hari) dan Tenda Tendaki Borneo / "
             "Java 4 (Rp50.000 per hari). Keduanya disebut.",
             mentions=[mention("tenda kap 4", "TND-03", "TND-04")])

    many = [
        CatalogItem(item_id=f"X-0{i}", name=f"Alat Contoh {i}", category="Contoh",
                    price_per_day=1000 * i, price_3day=2500 * i)
        for i in range(1, 6)
    ]
    book.add(fn, "harga alat contoh 1 sampai 7 berapa semua?", many, ["lebih_dari_lima"],
             "Lima alat pertama dijawab dengan harga masing-masing. Satu kalimat tambahan "
             "menyebut yang belum dicek: alat contoh 6 dan alat contoh 7.",
             mentions=[mention(f"alat contoh {i}", f"X-0{i}") for i in range(1, 8)])


def add_recap_cases(book: CaseBook) -> None:
    fn = AssistantFunction.REKAP_HARIAN
    prep = order("ORD-202612-0010", OrderStatus.DISIAPKAN, "Zulaikha P.", d(5), d(7))
    picked = order("ORD-202612-0011", OrderStatus.DIAMBIL, "Budi S.", d(5), d(8))
    late_1 = order("ORD-202612-0003", OrderStatus.DIAMBIL, "Sari D.", d(2), d(4))
    late_2 = order("ORD-202612-0001", OrderStatus.DIAMBIL, "Andi W.", d(27, 11), d(30, 11))
    book.add(fn, "rekap hari ini",
             RecapResult(recap_date=TODAY, total_disiapkan=1, total_diambil=1,
                         total_dikembalikan=0, total_terlambat=2, disiapkan=[prep],
                         diambil=[picked], terlambat=[late_1, late_2]),
             ["terlambat"],
             "Angka: 1 pesanan perlu disiapkan, 1 diambil, 0 jadwal kembali, 2 terlambat. "
             "Baris terlambat lebih dulu: ORD-202612-0003 (terlambat 1 hari) dan "
             "ORD-202612-0001 (terlambat 5 hari). Nama hanya bentuk pendek.")

    book.add(fn, "rekap besok",
             RecapResult(recap_date=d(6), total_disiapkan=0, total_diambil=0,
                         total_dikembalikan=0, total_terlambat=0),
             ["kosong"],
             "Tidak ada pesanan untuk 6 Des. Ini jawaban sah, bukan error.")

    back_1 = order("ORD-202612-0004", OrderStatus.DIKEMBALIKAN, "Rani S.", d(1), d(3))
    back_2 = order("ORD-202612-0005", OrderStatus.DIKEMBALIKAN, "Dewi A.", d(1), d(3))
    back_3 = order("ORD-202612-0006", OrderStatus.DIKEMBALIKAN, "Yoga P.", d(2), d(3))
    out_1 = order("ORD-202612-0008", OrderStatus.DIAMBIL, "Hana L.", d(3), d(3))
    out_2 = order("ORD-202612-0009", OrderStatus.DIAMBIL, "Fajar R.", d(3), d(5))
    book.add(fn, "rekap tanggal 3 desember",
             RecapResult(recap_date=d(3), total_disiapkan=0, total_diambil=2,
                         total_dikembalikan=3, total_terlambat=0, diambil=[out_1, out_2],
                         dikembalikan=[back_1, back_2, back_3]),
             ["tanggal_lampau"],
             "Sebut tanggal 3 Des (bukan 'hari ini'): 0 perlu disiapkan, 2 diambil, 3 jadwal "
             "kembali, 0 terlambat. Tidak ada pesanan terlambat.")

    twelve_prep = [order(f"ORD-202612-{20 + i:04d}", OrderStatus.DISIAPKAN, f"Pelanggan {i + 1}.",
                         d(5), d(7)) for i in range(7)]
    twelve_out = [order(f"ORD-202612-{30 + i:04d}", OrderStatus.DIAMBIL, f"Tamu {i + 1}.",
                        d(5), d(8)) for i in range(5)]
    book.add(fn, "pesanan hari ini ada berapa aja?",
             RecapResult(recap_date=TODAY, total_disiapkan=7, total_diambil=5,
                         total_dikembalikan=0, total_terlambat=0, disiapkan=twelve_prep,
                         diambil=twelve_out),
             ["lebih_dari_lima"],
             "Angka: 7 perlu disiapkan, 5 diambil, 0 terlambat. Kartu hanya 5 baris dengan "
             "total 12; jawaban menyebut menampilkan 5 dari 12 pesanan.")

    late_3 = order("ORD-202612-0002", OrderStatus.DIAMBIL, "Maya K.", d(1), d(2))
    book.add(fn, "ada yang telat ga hari ini?",
             RecapResult(recap_date=TODAY, total_disiapkan=0, total_diambil=0,
                         total_dikembalikan=0, total_terlambat=3,
                         terlambat=[late_2, late_1, late_3]),
             ["terlambat"],
             "3 pesanan terlambat. Urutan baris dipertahankan: ORD-202612-0001 (5 hari), "
             "ORD-202612-0003 (1 hari), ORD-202612-0002 (3 hari).")

    book.add(fn, "rekap hari ini dong",
             RecapResult(recap_date=TODAY, total_disiapkan=2, total_diambil=1,
                         total_dikembalikan=1, total_terlambat=0,
                         disiapkan=[prep, order("ORD-202612-0012", OrderStatus.DISIAPKAN,
                                                "Lina T.", d(5), d(6))],
                         diambil=[picked], dikembalikan=[back_1]),
             [],
             "Angka: 2 perlu disiapkan, 1 diambil, 1 jadwal kembali, 0 terlambat. "
             "Sebut bahwa tidak ada pesanan terlambat.")


def add_order_cases(book: CaseBook) -> None:
    fn = AssistantFunction.CARI_PESANAN
    detail = order("ORD-202612-0007", OrderStatus.DIAMBIL, "Zulaikha P.", d(1), d(3),
                   lines=[("Tenda Contoh 4P", 2), ("Sleeping Bag Contoh", 1)], ctype=KTP,
                   cstatus=HELD)
    book.add(fn, "ORD-202612-0007 udah diambil belum?",
             OrderSearchResult(orders=[detail], total=1), ["jaminan", "terlambat"],
             "Status sudah diambil, ambil 1 Des, kembali 3 Des, terlambat 2 hari. "
             "Barang: Tenda Contoh 4P 2 unit dan Sleeping Bag Contoh 1 unit. Jaminan KTP ditahan.")

    back = order("ORD-202612-0004", OrderStatus.DIKEMBALIKAN, "Rani S.", d(1), d(3),
                 lines=[("Tenda Contoh 4P", 1)], ctype=SIM, cstatus=GIVEN_BACK)
    book.add(fn, "jaminan ORD-202612-0004 udah balik?",
             OrderSearchResult(orders=[back], total=1), ["jaminan"],
             "Pesanan sudah dikembalikan. Jaminan SIM sudah dikembalikan.")

    ready = order("ORD-202612-0012", OrderStatus.DISIAPKAN, "Lina T.", d(5), d(7),
                  lines=[("Matras Spon / Foil Outdoor", 2)])
    book.add(fn, "cek ORD-202612-0012",
             OrderSearchResult(orders=[ready], total=1), ["tanpa_jaminan"],
             "Status disiapkan, ambil 5 Des, kembali 7 Des, matras 2 unit. Jaminan belum "
             "tercatat; jangan menyebut jenis jaminan.")

    book.add(fn, "ORD-202699-9999 ada ga?",
             OrderSearchResult(orders=[], total=0), ["kosong"],
             "Tidak ada pesanan yang cocok. Jawaban sah, bukan error.")

    rani = [
        order("ORD-202612-0004", OrderStatus.DIKEMBALIKAN, "Rani S.", d(1), d(3), ctype=SIM,
              cstatus=GIVEN_BACK),
        order("ORD-202612-0013", OrderStatus.DIAMBIL, "Rani S.", d(4), d(8), ctype=KTP,
              cstatus=HELD),
        order("ORD-202612-0014", OrderStatus.DIAJUKAN, "Rani W.", d(10), d(12)),
    ]
    book.add(fn, "pesanan atas nama rani",
             OrderSearchResult(orders=rani, total=3), ["banyak", "jaminan"],
             "Ditemukan 3 pesanan. Nama hanya bentuk pendek (Rani S., Rani W.). Urutan "
             "dipertahankan. Jaminan SIM sudah dikembalikan dan KTP ditahan.")

    budi = [order(f"ORD-202612-{40 + i:04d}", OrderStatus.DISIAPKAN, "Budi P.", d(5 + i), d(7 + i))
            for i in range(5)]
    book.add(fn, "pesanan budi",
             OrderSearchResult(orders=budi, total=9), ["lebih_dari_lima"],
             "Ditemukan 9 pesanan, hanya 5 ditampilkan; sebut menampilkan 5 dari 9.")

    andi = [order(f"ORD-202612-{50 + i:04d}", OrderStatus.DIAMBIL, "Andi W.", d(3), d(8))
            for i in range(5)]
    book.add(fn, "pesanan atas nama andi",
             OrderSearchResult(orders=andi, total=14, active_only=True),
             ["active_only", "lebih_dari_lima"],
             "14 pesanan aktif, 5 ditampilkan. Wajib sebut riwayat tidak ditampilkan dan "
             "sarankan menulis nama yang lebih lengkap. Jangan menyebut 14 sebagai seluruh "
             "riwayat.")

    book.add(fn, "pesanan siti",
             OrderSearchResult(orders=[], total=0, active_only=True), ["active_only", "kosong"],
             "Tidak ada pesanan aktif yang cocok. Wajib sebut riwayat tidak ditampilkan dan "
             "sarankan nama yang lebih lengkap; jangan bilang 'tidak pernah memesan'.")

    book.add(fn, "pesanan yang belum diambil",
             OrderSearchResult(orders=[ready, order("ORD-202612-0010", OrderStatus.DISIAPKAN,
                                                    "Zulaikha P.", d(5), d(7))], total=2),
             ["banyak"],
             "Ditemukan 2 pesanan berstatus disiapkan: ORD-202612-0012 dan ORD-202612-0010.")

    late = [
        order("ORD-202612-0001", OrderStatus.DIAMBIL, "Andi W.", d(27, 11), d(30, 11),
              ctype=KTM, cstatus=HELD),
        order("ORD-202612-0003", OrderStatus.DIAMBIL, "Sari D.", d(2), d(4), ctype=KTP,
              cstatus=HELD),
        order("ORD-202612-0002", OrderStatus.DIAMBIL, "Maya K.", d(1), d(2)),
    ]
    book.add(fn, "pesanan yang masih diambil siapa aja?",
             OrderSearchResult(orders=late, total=3), ["terlambat", "banyak", "jaminan"],
             "3 pesanan berstatus sudah diambil dan semuanya terlambat: Andi W. 5 hari (KTM "
             "ditahan), Sari D. 1 hari (KTP ditahan), Maya K. 3 hari (jaminan belum tercatat).")

    book.add(fn, "pesanan atas nama lina",
             OrderSearchResult(orders=[ready], total=1, active_only=True), ["active_only"],
             "Satu pesanan aktif: ORD-202612-0012 disiapkan. Sebut riwayat tidak "
             "ditampilkan dan sarankan nama yang lebih lengkap.")


def build_cases() -> list[dict]:
    book = CaseBook()
    add_stock_cases(book)
    add_info_cases(book)
    add_recap_cases(book)
    add_order_cases(book)
    return book.cases


def render(cases: list[dict]) -> str:
    return "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases)


def main() -> None:
    cases = build_cases()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(cases), encoding="utf-8", newline="\n")
    per_function = Counter(c["function"] for c in cases)
    tags = Counter(t for c in cases for t in c["tags"])
    print(f"{len(cases)} kasus -> {OUTPUT}")
    print("per fungsi:", dict(per_function))
    print("tag:", dict(tags))


if __name__ == "__main__":
    main()