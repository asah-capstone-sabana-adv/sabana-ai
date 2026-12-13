"""
Uji ujung ke ujung jalur 2b (POST-20): `answer_question` dengan `split_enabled=True` dan
`llm_enabled=False`.

Yang sungguhan: router, ranker/matcher, dan gerbang LLM (`build_gate`, model bertanda `tools` di
`app/llm/models.json`, mis. Gemma, dengan kunci dari .env). Yang palsu: backend FS, dilayani
`httpx.MockTransport` dari fixture `tests/fixtures/fs/` (tanpa jaringan FS) dengan katalog kecil
di bawah ini.

Setiap pesan dijawab sekali, lalu dicetak: status, teks jawaban, fungsi dan jumlah baris kartu,
label tombol, `meta.function`, `meta.router_confidence`, dan total detik. Gerbang dibungkus
`SpyGate` untuk mencatat apakah ia dipanggil, tool apa yang ditawarkan, dan tool call yang
dikembalikan (Langfuse tidak bisa dibaca dari luar). Pesan 6 (satu permintaan yakin) dan pesan 7
(perintah tulis) harus tidak memanggil gerbang.

Memanggil LLM sungguhan dengan kunci dari .env: sekitar 6 panggilan. Kunci tidak dicetak.

Pakai (dari akar repo):
    uv run python -m research.llm.check_split_e2e
"""

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.config import get_settings
from app.intent.router import get_router
from app.llm.config import load_models
from app.llm.gate import build_gate
from app.matching.ranker import get_ranker
from app.schemas.assistant import AskRequest
from app.services.assistant import AssistantDeps, answer_question
from app.services.fs_client import FsClient

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "fs"
TOKEN = "token-uji-e2e"
ORDER_CODE = "ORD-202612-0007"  # kode pesanan di fixture order_detail.json

# Katalog uji: satu alat per kebutuhan pesan; TND-03 sama dengan katalog tes API.
CATALOG = [
    {"item_id": "TND-03", "name": "Tenda Kapasitas 4", "category": "Tenda", "capacity": "4 Orang",
     "price_per_day": 50000, "price_3day": 135000},
    {"item_id": "TND-04", "name": "Tenda Kapasitas 6", "category": "Tenda", "capacity": "6 Orang",
     "price_per_day": 70000, "price_3day": 190000},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur",
     "price_per_day": 15000, "price_3day": 40000},
    {"item_id": "CRR-01", "name": "Carrier 60L", "category": "Tas",
     "price_per_day": 25000, "price_3day": 65000},
]
# Hanya untuk pesan 8: dengan alat ini di katalog, ranker tidak lagi mencocokkan "tenda 4 orang"
# (kecocokan jadi ragu), jadi katalog ini dipakai khusus untuk pesan tentang tenda prisma.
PRISMA = {"item_id": "TND-05", "name": "Tenda Prisma", "category": "Tenda", "capacity": "3 Orang",
          "price_per_day": 40000, "price_3day": 110000}
# Stok palsu per alat: (total, tersedia, kotor, dicuci, rusak, diperbaiki).
STOCKS = {
    "TND-03": (12, 8, 1, 1, 1, 1),
    "TND-04": (6, 4, 0, 0, 2, 0),
    "TDR-01": (20, 14, 3, 2, 1, 0),
    "CRR-01": (8, 6, 0, 0, 2, 0),
    "TND-05": (5, 5, 0, 0, 0, 0),
}

# (pesan, catatan harapan, katalog)
MESSAGES = [
    ("stok tenda 4 orang berapa, terus yang telat siapa aja", "split: cari_stok + rekap_harian", CATALOG),
    (f"{ORDER_CODE} udah diambil belum? sekalian yang telat siapa aja", "split: cari_pesanan + rekap_harian", CATALOG),
    ("Sleeping bag untuk diambil lusa masih bisa disewa gak?", "router ragu (D7): split cari_stok", CATALOG),
    ("stok tenda 4 orang besok ada ga, kalau yang 6 orang?", "dua alat satu fungsi: looks_multi salah dan router yakin, gerbang tidak dipanggil", CATALOG),
    ("ada alat yang rusak ga, terus harga carrier berapa", "split: kondisi_stok + info_alat", CATALOG),
    ("stok tenda 4 orang berapa", "gerbang TIDAK dipanggil", CATALOG),
    (f"hapus pesanan {ORDER_CODE} terus stok tenda berapa", "ditolak, gerbang TIDAK dipanggil", CATALOG),
    ("harga tenda prisma berapa, terus besok hujan ga?", "split: info_alat, bagian cuaca dibuang", [*CATALOG, PRISMA]),
]


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fake_fs(request: httpx.Request) -> httpx.Response:
    """Rute baca FS dari fixture; alat dibuat dari `CATALOG` dan `STOCKS`."""
    path = request.url.path.removeprefix("/api/v1")
    items = {}
    for entry in CATALOG:
        total, ready, dirty, washing, broken, repairing = STOCKS[entry["item_id"]]
        items[entry["item_id"]] = {
            "item_id": entry["item_id"], "name": entry["name"], "category": entry["category"],
            "total_stok": total, "stok_tersedia": ready, "stok_kotor": dirty, "stok_dicuci": washing,
            "stok_rusak": broken, "stok_diperbaiki": repairing,
        }
    if path == "/items":
        page = {"data": list(items.values()), "pagination": {"page": 1, "limit": 100, "total_items": len(items), "total_pages": 1}}
        return httpx.Response(200, json=page)
    if path.startswith("/items/"):
        item = items.get(path.removeprefix("/items/"))
        return httpx.Response(200, json={"data": item}) if item else httpx.Response(404, json={"code": "NOT_FOUND"})
    if path == "/orders":
        return httpx.Response(200, json={"data": [], "pagination": {"page": 1, "limit": 100, "total_items": 0, "total_pages": 0}})
    if path.startswith("/orders/"):
        return httpx.Response(200, json=fixture("order_detail.json"))
    if path == "/recaps/daily":
        return httpx.Response(200, json=fixture("recap_daily.json"))
    return httpx.Response(404, json={"code": "NOT_FOUND"})


class SpyGate:
    """Membungkus gerbang: mencatat panggilan `generate_with_tools` tanpa mengubah jawabannya."""

    def __init__(self, inner):
        self.inner = inner
        self.calls: list[dict] = []

    def reset(self) -> None:
        self.calls = []

    async def generate(self, feature, system, user, max_tokens, timeout_s):
        self.calls.append({"method": "generate", "tools": [], "returned": None})
        return await self.inner.generate(feature, system, user, max_tokens, timeout_s)

    async def generate_with_tools(self, feature, system, user, tools, max_tokens, timeout_s):
        record = {
            "method": "generate_with_tools",
            "tools": [tool["function"]["name"] for tool in tools],
            "returned": "gagal (None)",
        }
        self.calls.append(record)
        reply = await self.inner.generate_with_tools(feature, system, user, tools, max_tokens, timeout_s)
        if reply is not None:
            record["returned"] = [(call.name, call.arguments) for call in reply.tool_calls]
            record["model"] = reply.model
        return reply


def fake_gate():
    """`tests.fakes.FakeGate` yang memilih jawaban skrip menurut teks pesan, jadi urutan panggilan
    gerbang tidak menggeser jawaban pesan lain."""
    from tests.fakes import FakeGate, tool_reply

    replies = {
        MESSAGES[0][0]: tool_reply(("cari_stok", {"potongan": "stok tenda 4 orang berapa"}),
                                   ("rekap_harian", {"potongan": "yang telat siapa aja"})),
        MESSAGES[1][0]: tool_reply(("cari_pesanan", {"potongan": f"{ORDER_CODE} udah diambil belum?"}),
                                   ("rekap_harian", {"potongan": "yang telat siapa aja"})),
        MESSAGES[2][0]: tool_reply(("cari_stok", {"potongan": MESSAGES[2][0]})),
        MESSAGES[3][0]: tool_reply(("cari_stok", {"potongan": "stok tenda 4 orang besok ada ga"}),
                                   ("cari_stok", {"potongan": "stok tenda 6 orang besok ada ga"})),
        MESSAGES[4][0]: tool_reply(("kondisi_stok", {"potongan": "ada alat yang rusak ga"}),
                                   ("info_alat", {"potongan": "harga carrier berapa"})),
        MESSAGES[7][0]: tool_reply(("info_alat", {"potongan": "harga tenda prisma berapa"})),
    }

    class KeyedFakeGate(FakeGate):
        async def generate_with_tools(self, feature, system, user, tools, max_tokens, timeout_s):
            self.script = [replies[user]] if user in replies else []
            return await super().generate_with_tools(feature, system, user, tools, max_tokens, timeout_s)

    return KeyedFakeGate()


async def run(args: argparse.Namespace) -> None:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        if args.fake_gate:
            inner = fake_gate()
        else:
            if not any(model.tools for model in load_models(settings)):
                raise SystemExit(
                    "Tidak ada model dengan tools yang terkonfigurasi (CLOUDFLARE_API_TOKEN dan "
                    "CLOUDFLARE_ACCOUNT_ID kosong?). Isi kunci di .env lalu jalankan lagi."
                )
            inner = build_gate(settings, http)
        gate = SpyGate(inner)
        fs_http = httpx.AsyncClient(transport=httpx.MockTransport(fake_fs))
        deps = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(fs_http, "http://fs.test/api/v1"),
            gate=gate, llm_enabled=False, deadline_s=settings.assistant_deadline_s,
            now=lambda: datetime.now(UTC), split_enabled=True,
        )

        summary = []
        for number, (message, expected, catalog) in enumerate(MESSAGES, start=1):
            gate.reset()
            body = AskRequest.model_validate({
                "question": message, "catalog_version": "2026-12-02T00:00:00Z", "catalog": catalog,
            })
            started = time.perf_counter()
            response = await answer_question(body, TOKEN, f"e2e-{number}", deps)
            seconds = time.perf_counter() - started

            card = response.data
            print(f"\n[{number}] {message}")
            print(f"  harapan   : {expected}")
            print(f"  status    : {response.status.value}")
            print(f"  jawaban   : {response.answer}")
            print(f"  kartu     : {card.function.value + ', ' + str(card.total_rows) + ' baris' if card else '-'}")
            print(f"  tombol    : {[option.label for option in response.options]}")
            print(f"  meta      : function={response.meta.function and response.meta.function.value}"
                  f", router_confidence={response.meta.router_confidence}, answered_by={response.meta.answered_by.value}")
            if gate.calls:
                for call in gate.calls:
                    print(f"  gerbang   : {call['method']} ditawari {call['tools']} -> {call['returned']}")
            else:
                print("  gerbang   : tidak dipanggil")
            print(f"  waktu     : {seconds:.2f} s")

            chosen = [name for call in gate.calls if isinstance(call["returned"], list) for name, _ in call["returned"]]
            functions = chosen or ([response.meta.function.value] if response.meta.function else [])
            summary.append((number, bool(gate.calls), functions, response.status.value))
            if number < len(MESSAGES):
                await asyncio.sleep(args.pause_s)
        await fs_http.aclose()

    print("\n=== ringkas ===")
    for number, called, functions, status in summary:
        print(f"  {number}. gerbang dipanggil: {'ya ' if called else 'tidak'}  status: {status:<9} fungsi: {functions}")
    print("  Fungsi = tool call gerbang bila ada, selain itu meta.function; kartu dan meta berasal dari bagian pertama.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Uji ujung ke ujung jalur 2b dengan gerbang sungguhan dan FS palsu.")
    parser.add_argument("--pause-s", type=float, default=2.5, help="jeda antar pesan (batas RPM)")
    parser.add_argument("--fake-gate", action="store_true", help=argparse.SUPPRESS)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
