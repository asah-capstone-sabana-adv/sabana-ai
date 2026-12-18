"""End-to-end tests of `POST /v1/assistant/ask` (ASST-12).

The router, ranker, and answer templates are the real ones. FS is replaced by
`httpx.MockTransport` serving the fixtures in `tests/fixtures/fs/`, and the LLM gate and the LLM
answer (ASST-11) by small stand-ins.
"""

import asyncio
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.intent.router import RouteResult, get_router
from app.logger import logger
from app.main import app
from app.matching.ranker import get_ranker
from app.routers.assistant import get_assistant_deps
from app.schemas.assistant import AskResponse, AssistantFunction
from app.schemas.assistant_internal import LlmReply, RecapFocus, StockFilter, StockScope
from app.services import answer
from app.services.assistant import (
    GREETING_OPTIONS,
    GREETING_TEXT,
    THANKS_TEXT,
    AssistantDeps,
)
from app.services.fs_client import FsClient

client = TestClient(app)
KEY = os.environ["AI_API_KEY"]  # sudah di-set di conftest.py
URL = "/v1/assistant/ask"
TOKEN = "token-asisten-RAHASIA"
HEADERS = {"X-API-Key": KEY, "Authorization": f"Bearer {TOKEN}"}
FIXTURES = Path(__file__).parent / "fixtures" / "fs"
NOW = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)  # 08:00 WIB
PHONE = "081234567890"

CATALOG = [
    {"item_id": "TND-03", "name": "Tenda Kapasitas 4", "category": "Tenda", "capacity": "4 Orang",
     "price_per_day": 50000, "price_3day": 135000},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur"},
]


def body(question: str, **extra) -> dict:
    return {"question": question, "catalog_version": "2026-12-02T00:00:00Z", "catalog": CATALOG, **extra}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


EMPTY_PAGE = {"data": [], "pagination": {"page": 1, "limit": 100, "total_items": 0, "total_pages": 0}}


class FakeFs:
    """FS read routes from the fixtures; every request is kept for inspection."""

    def __init__(self, status: int = 200, delay_s: float = 0.0):
        self.requests: list[httpx.Request] = []
        self.status = status
        self.delay_s = delay_s

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        path = request.url.path.removeprefix("/api/v1")
        if path == "/items/TND-03":
            return httpx.Response(200, json=load("item_tnd03.json"))
        if path == "/orders":
            return httpx.Response(200, json=EMPTY_PAGE)
        if path.startswith("/orders/"):
            return httpx.Response(200, json=load("order_detail.json"))
        if path == "/recaps/daily":
            return httpx.Response(200, json=load("recap_daily.json"))
        return httpx.Response(404, json={"code": "NOT_FOUND"})


class FakeGate:
    async def generate(self, feature, system, user, max_tokens, timeout_s):
        return LlmReply(text="x", model="m", tokens_in=1, tokens_out=1)


@pytest.fixture
def serve():
    """Installs assistant objects for one test; returns (FakeFs, a function to change the deps)."""
    fs = FakeFs()

    def install(fake_fs: FakeFs | None = None, **changes) -> FakeFs:
        used = fake_fs or fs
        deps = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(used)), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: AssistantDeps(**{**deps.__dict__, **changes})
        return used

    install()
    yield install
    app.dependency_overrides.pop(get_assistant_deps, None)


def ask(question: str, **extra):
    return client.post(URL, json=body(question, **extra), headers=HEADERS)


class FixedRouter:
    def __init__(self, result: RouteResult):
        self.result = result

    def route(self, question: str) -> RouteResult:
        return self.result


class TestJalurJawaban:
    def test_stok_satu_alat(self, serve):
        data = ask("stok tenda 4 orang").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "cari_stok")
        assert len(data["data"]["rows"]) == 1
        assert "unit ready" in data["answer"]
        assert data["meta"]["args"]["item_ids"] == ["TND-03"]

    def test_harga_alat_tanpa_fs(self, serve):
        fs = serve()
        data = ask("harga sewa tenda 4 orang berapa").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "info_alat")
        assert "Rp50.000 per hari" in data["answer"]
        assert fs.requests == []

    def test_rekap_hari_ini(self, serve):
        fs = serve()
        data = ask("rekap hari ini").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["answer"].startswith("Rekap hari ini:")
        assert data["meta"]["args"]["date_from"] == "2026-12-02"
        assert [r.url.params.get("date") for r in fs.requests] == ["2026-12-02"]

    def test_pesanan_per_kode(self, serve):
        data = ask("cek ORD-202612-0007").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "cari_pesanan")
        assert data["meta"]["args"]["order_code"] == "ORD-202612-0007"
        assert data["meta"]["router_confidence"] is None
        assert "ORD-202612-0007 atas nama Zulaikha P." in data["answer"]
        for secret in (PHONE, "Pratiwi"):
            assert secret not in json.dumps(data)

    def test_tanggal_kosong_memakai_tanggal_wib_server(self, serve):
        fs = serve()
        ask("rekap hari ini")

        assert fs.requests[0].url.params["date"] == "2026-12-02"

    def test_tanggal_dari_permintaan_dipakai(self, serve):
        fs = serve()
        ask("rekap hari ini", today="2026-12-10")

        assert fs.requests[0].url.params["date"] == "2026-12-10"

    def test_respons_memenuhi_skema(self, serve):
        assert AskResponse.model_validate(ask("rekap hari ini").json())


class TestStokBertanggal:
    """The router is fixed to `cari_stok`, so these tests cover the date path, not the routing."""

    @pytest.fixture(autouse=True)
    def stock_router(self, serve):
        serve(router=FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)])))

    def test_tanggal_depan_dijawab_dari_pesanan(self, serve):
        fs = serve(router=FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)])))
        data = ask("stok tenda 4 orang tgl 12 ada berapa").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "cari_stok")
        assert "unit tersedia 12 Des" in data["answer"]
        assert "Belum termasuk pesanan yang belum dikonfirmasi" in data["answer"]
        assert data["data"]["rows"][0]["value"] == "tersedia 8 · terpesan 0"
        assert data["meta"]["args"]["date_from"] == "2026-12-12"
        assert sorted(request.url.path.removeprefix("/api/v1") for request in fs.requests) == [
            "/items/TND-03", "/orders", "/orders",
        ]

    def test_besok_memakai_tanggal(self, serve):
        data = ask("stok tenda 4 orang besok ada berapa").json()

        assert "unit tersedia 3 Des" in data["answer"]

    def test_hari_ini_tetap_jalur_lama(self, serve):
        data = ask("stok tenda 4 orang hari ini").json()

        assert "unit ready" in data["answer"]
        assert "Belum termasuk" not in data["answer"]

    def test_tanpa_tanggal_tetap_jalur_lama(self, serve):
        data = ask("stok tenda 4 orang ada berapa").json()

        assert "unit ready" in data["answer"]

    def test_tanggal_lampau_ditanya_balik(self, serve):
        data = ask("stok tenda 4 orang tgl 1 ada berapa").json()

        assert data["status"] == "clarify"
        assert "hari ini sampai 60 hari ke depan" in data["answer"]
        assert data["options"] == []


class TestRekapFokus:
    def test_fokus_terlambat_hanya_kelompok_terlambat(self, serve, monkeypatch):
        from app.schemas.assistant_internal import RecapFocus
        from app.services import arguments

        monkeypatch.setattr(arguments, "extract_recap_focuses", lambda question: [RecapFocus.TERLAMBAT])
        serve(router=FixedRouter(RouteResult("dijawab", "rekap_harian", 0.9, [("rekap_harian", 0.9)])))
        data = ask("yg telat siapa aja").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["answer"].startswith("Terlambat dikembalikan per hari ini:")
        assert data["meta"]["args"]["recap_focuses"] == ["terlambat"]
        late_ids = [order["id"] for order in load("recap_daily.json")["data"]["groups"]["terlambat"]]
        assert sorted(row["label"].split(" · ")[1] for row in data["data"]["rows"]) == sorted(late_ids)


RECAP_ROUTER = RouteResult("dijawab", "rekap_harian", 0.9, [("rekap_harian", 0.9)])


class CreatedOrdersFs(FakeFs):
    """FakeFs whose order list holds two orders created on 2 Dec (WIB) and one created on 1 Dec."""

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.removeprefix("/api/v1") != "/orders":
            return await super().__call__(request)
        self.requests.append(request)
        base = load("order_detail.json")["data"]
        orders = [
            {**base, "id": "ORD-202612-0001", "status": "DISIAPKAN", "customer_name": "Rudi Hartono",
             "created_at": "2026-12-01T18:00:00Z"},
            {**base, "id": "ORD-202612-0002", "status": "DIAJUKAN", "customer_name": "Rafi Ahmad",
             "created_at": "2026-12-02T00:30:00Z"},
            {**base, "id": "ORD-202611-0009", "customer_name": "Nanda Putri", "created_at": "2026-12-01T10:00:00Z"},
        ]
        page = {"data": orders, "pagination": {"page": 1, "limit": 100, "total_items": 3, "total_pages": 1}}
        return httpx.Response(200, json=page)


class TestRekapTanggalDanPesananMasuk:
    def test_ambil_tanpa_hari_ditanya_dengan_tombol(self, serve):
        """K4 (S33): no day named, so the day is asked with buttons, before any FS call."""
        fs = serve(router=FixedRouter(RECAP_ROUTER))
        data = ask("siapa yang akan mengambil sewaan?").json()

        assert data["status"] == "clarify"
        assert data["answer"] == "Untuk kapan? Pilih tanggalnya."
        assert [option["label"] for option in data["options"]] == ["Hari ini", "Besok", "Lusa"]
        assert data["options"][1]["query"] == "siapa yang ambil besok"
        assert fs.requests == []

    def test_rekap_hari_ini_tetap_dijawab(self, serve):
        serve(router=FixedRouter(RECAP_ROUTER))
        data = ask("rekap hari ini").json()

        assert data["status"] == "answered"
        assert data["answer"].startswith("Rekap hari ini:")

    def test_pesanan_masuk_hari_ini(self, serve):
        """K5 (S35): orders created today in WIB, read from the order list, template only."""
        fs = serve(CreatedOrdersFs(), router=FixedRouter(RECAP_ROUTER))
        data = ask("ada berapa pesanan yang masuk hari ini?").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["answer"] == "2 pesanan masuk hari ini: Rudi H. (disiapkan), Rafi A. (diajukan)."
        assert data["meta"]["answered_by"] == "template"
        assert data["meta"]["args"]["recap_focuses"] == ["masuk"]
        assert [row["label"].split(" · ")[1] for row in data["data"]["rows"]] == ["ORD-202612-0001", "ORD-202612-0002"]
        assert all(not request.url.path.endswith("/recaps/daily") for request in fs.requests)


    # The narrow recap phrases are routed by rule, so the real router sends them to rekap_harian.
    def test_pesanan_masuk_lewat_router_asli(self, serve):
        serve(CreatedOrdersFs())
        data = ask("ada berapa pesanan yang masuk hari ini?").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["answer"].startswith("2 pesanan masuk hari ini:")

    def test_siapa_yang_mengambil_lewat_router_asli(self, serve):
        data = ask("siapa yang akan mengambil sewaan?").json()

        assert (data["status"], data["meta"]["function"]) == ("clarify", "rekap_harian")
        assert [option["label"] for option in data["options"]] == ["Hari ini", "Besok", "Lusa"]

    def test_siapa_yang_ambil_bertanggal_lewat_router_asli(self, serve):
        fs = serve()
        data = ask("siapa aja yg ambil tanggal 15?").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["meta"]["args"]["date_from"] == "2026-12-15"
        assert next(r for r in fs.requests if r.url.path.endswith("/recaps/daily")).url.params["date"] == "2026-12-15"

    @pytest.mark.asyncio
    async def test_nama_pesanan_masuk_disamarkan_di_jejak(self):
        """The answer names customers without `Reply.facts`, so the reply remembers them for masking."""
        from types import SimpleNamespace

        from app import observability
        from app.schemas.assistant_internal import AssistantArgs
        from app.services.assistant import reply_orders_created
        from app.services.policy import PolicyOutcome, PolicyReason, PolicyResult

        fs = FsClient(httpx.AsyncClient(transport=httpx.MockTransport(CreatedOrdersFs())), "http://fs.test/api/v1")
        today = date(2026, 12, 2)
        args = AssistantArgs(date_from=today, date_to=today, recap_focuses=[RecapFocus.MASUK])
        checked = PolicyResult(PolicyOutcome.PROCEED, PolicyReason.OK, args)
        observability._known_names.set(())

        reply = await reply_orders_created(checked, None, TOKEN, SimpleNamespace(fs=fs), today, NOW)

        assert reply.facts is None
        assert "Rudi" not in observability.mask_text(reply.text)
        assert "Rafi" not in observability.mask_text(reply.text)


NOW_DES_10 = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)  # 08:00 WIB; the recap fixture has two late orders by then
ANOMALY_ROUTER = RouteResult("dijawab", AssistantFunction.DAFTAR_ANOMALI, None, [])
BRIEFING_ROUTER = RouteResult("dijawab", AssistantFunction.BRIEFING, None, [])


class AnomalyFs(FakeFs):
    """FakeFs that also serves the anomaly sources: orders by status, the item list and the recap."""

    def __init__(self, submitted=(), prepared=(), items=(), recap=None, **kwargs):
        super().__init__(**kwargs)
        self.orders_by_status = {"DIAJUKAN": list(submitted), "DISIAPKAN": list(prepared)}
        self.items = list(items)
        self.recap = recap or load("recap_daily.json")

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        status = request.url.params.get("status")
        if self.status == 200 and (path in ("/items", "/recaps/daily") or (path == "/orders" and status in self.orders_by_status)):
            self.requests.append(request)
            if path == "/recaps/daily":
                return httpx.Response(200, json=self.recap)
            rows = self.items if path == "/items" else self.orders_by_status[status]
            page = {"data": rows, "pagination": {"page": 1, "limit": 100, "total_items": len(rows), "total_pages": 1}}
            return httpx.Response(200, json=page)
        return await super().__call__(request)

    def paths(self) -> list[str]:
        return [request.url.path.removeprefix("/api/v1") for request in self.requests]


def pending_order(order_id: str, status: str, pickup: str) -> dict:
    return {**load("order_detail.json")["data"], "id": order_id, "status": status, "pickup_date": pickup}


def broken_item() -> dict:
    return {**load("item_tnd03.json")["data"], "total_stok": 4, "stok_kotor": 3, "stok_rusak": 2}


def quiet_recap() -> dict:
    recap = load("recap_daily.json")
    recap["data"]["groups"]["terlambat"] = []
    recap["data"]["summary"]["total_terlambat"] = 0
    return recap


def anomaly_fs(**kwargs) -> AnomalyFs:
    """Four anomalies on 10 Dec: two late returns from the recap, one prepared order not picked up, one broken stock."""
    return AnomalyFs(
        submitted=[], prepared=[pending_order("ORD-SIAP", "DISIAPKAN", "2026-12-08")], items=[broken_item()], **kwargs
    )


class TestDaftarAnomali:
    def test_dijawab_dengan_kartu_anomali(self, serve):
        serve(anomaly_fs(), router=FixedRouter(ANOMALY_ROUTER), now=lambda: NOW_DES_10)
        data = ask("ada yang janggal hari ini?").json()

        assert (data["status"], data["meta"]["function"], data["meta"]["answered_by"]) == (
            "answered", "daftar_anomali", "template",
        )
        assert data["answer"] == (
            "Ada 4 hal yang perlu dicek: 2 terlambat kembali, 1 belum diambil, 1 stok tidak konsisten."
        )
        assert data["data"]["function"] == "daftar_anomali"
        assert [row["label"] for row in data["data"]["rows"]] == [
            "ORD-202612-0001", "ORD-202612-0003", "Tenda Contoh 4P", "ORD-SIAP",
        ]
        assert (data["data"]["total_rows"], data["data"]["truncated"]) == (4, False)
        assert data["meta"]["args"] == {}
        assert data["meta"]["router_confidence"] is None
        assert AskResponse.model_validate(data)

    def test_daftar_kosong_jawaban_sah(self, serve):
        serve(AnomalyFs(recap=quiet_recap()), router=FixedRouter(ANOMALY_ROUTER), now=lambda: NOW_DES_10)
        data = ask("anomali").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "daftar_anomali")
        assert data["answer"] == "Tidak ada yang perlu dicek hari ini."
        assert (data["data"]["rows"], data["data"]["total_rows"]) == ([], 0)

    def test_tanggal_dari_permintaan_dipakai(self, serve):
        fs = serve(anomaly_fs(), router=FixedRouter(ANOMALY_ROUTER))
        ask("anomali", today="2026-12-10")

        assert next(r for r in fs.requests if r.url.path.endswith("/recaps/daily")).url.params["date"] == "2026-12-10"

    def test_tanpa_llm_walau_menyala(self, serve, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(anomaly_fs(), router=FixedRouter(ANOMALY_ROUTER), now=lambda: NOW_DES_10, gate=FakeGate(), llm_enabled=True)
        data = ask("anomali").json()

        assert called == []
        assert data["meta"]["answered_by"] == "template"

    def test_fs_gagal_jadi_error_dengan_fungsi(self, serve):
        serve(AnomalyFs(status=503), router=FixedRouter(ANOMALY_ROUTER))
        data = ask("anomali").json()

        assert (data["status"], data["meta"]["function"], data["answer"]) == (
            "error", "daftar_anomali", answer.answer_error(),
        )
        assert data["data"] is None


class TestBriefing:
    def test_rekap_dan_anomali_dalam_satu_jawaban(self, serve):
        serve(anomaly_fs(), router=FixedRouter(BRIEFING_ROUTER), now=lambda: NOW_DES_10)
        data = ask("Briefing pagi").json()

        assert (data["status"], data["meta"]["function"], data["meta"]["answered_by"]) == (
            "answered", "briefing", "template",
        )
        assert data["answer"].startswith("Rekap hari ini: 1 pesanan perlu disiapkan, 1 sudah diambil, 0 dijadwalkan kembali. ")
        assert (
            "Ada 4 hal yang perlu dicek: 2 terlambat kembali, 1 belum diambil, 1 stok tidak konsisten."
            in data["answer"]
        )
        assert data["answer"].endswith("Menampilkan 5 dari 6 baris.")
        assert data["data"]["function"] == "briefing"
        assert [row["label"] for row in data["data"]["rows"]][:4] == [
            "ORD-202612-0001", "ORD-202612-0003", "Tenda Contoh 4P", "ORD-SIAP",
        ]
        assert (data["data"]["total_rows"], data["data"]["truncated"]) == (6, True)
        assert data["meta"]["args"] == {}
        assert AskResponse.model_validate(data)

    def test_rekap_dibaca_sekali(self, serve):
        fs = serve(anomaly_fs(), router=FixedRouter(BRIEFING_ROUTER), now=lambda: NOW_DES_10)
        ask("briefing pagi")

        assert sorted(fs.paths()) == ["/items", "/orders", "/orders", "/recaps/daily"]

    def test_tanpa_anomali_hanya_rekap(self, serve):
        serve(AnomalyFs(recap=quiet_recap()), router=FixedRouter(BRIEFING_ROUTER), now=lambda: NOW_DES_10)
        data = ask("briefing pagi").json()

        assert data["answer"].endswith("Tidak ada yang perlu dicek hari ini.")
        assert data["answer"].startswith("Rekap hari ini:")
        assert len(data["data"]["rows"]) == 2  # the prepared and the picked-up order of the recap

    def test_tanpa_llm_walau_menyala(self, serve, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(anomaly_fs(), router=FixedRouter(BRIEFING_ROUTER), now=lambda: NOW_DES_10, gate=FakeGate(), llm_enabled=True)
        data = ask("briefing pagi").json()

        assert called == []
        assert data["meta"]["answered_by"] == "template"

    def test_fs_gagal_jadi_error_dengan_fungsi(self, serve):
        serve(AnomalyFs(status=503), router=FixedRouter(BRIEFING_ROUTER))
        data = ask("briefing pagi").json()

        assert (data["status"], data["meta"]["function"], data["answer"]) == (
            "error", "briefing", answer.answer_error(),
        )


class TestAturanKataKunci:
    """Through the real router, so these depend on `match_operational_request`."""

    @pytest.mark.parametrize(
        ("question", "function"),
        [
            ("briefing pagi", "briefing"),
            ("Briefing hari ini", "briefing"),
            ("ada yang janggal hari ini?", "daftar_anomali"),
            ("anomali", "daftar_anomali"),
            ("ada masalah apa hari ini", "daftar_anomali"),
        ],
    )
    def test_pertanyaan_sampai_ke_fungsinya(self, serve, question, function):
        serve(anomaly_fs(), now=lambda: NOW_DES_10)
        data = ask(question).json()

        assert (data["status"], data["meta"]["function"], data["meta"]["router_confidence"]) == (
            "answered", function, None,
        )

    def test_rekap_biasa_tetap_rekap(self, serve):
        data = ask("rekap hari ini").json()

        assert data["meta"]["function"] == "rekap_harian"

    def test_perintah_tulis_dengan_kata_briefing_tetap_ditolak(self, serve):
        data = ask("hapus briefing pagi").json()

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected(write_command=True))

    def test_kata_di_luar_cakupan_lain_tetap_ditolak(self, serve):
        data = ask("alamat pelanggan yang janggal").json()

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected())


def condition_item(item_id: str, name: str, **units: int) -> dict:
    """An FS item with the given unit counts per condition (stok_kotor, stok_dicuci, ...)."""
    counts = {"stok_kotor": 0, "stok_dicuci": 0, "stok_rusak": 0, "stok_diperbaiki": 0}
    counts.update({f"stok_{condition}": units_ for condition, units_ in units.items()})
    return {**load("item_tnd03.json")["data"], "item_id": item_id, "name": name, "total_stok": 20, **counts}


def condition_fs(**kwargs) -> AnomalyFs:
    """Three items: a tent with units washed and in repair, a sleeping bag with dirty and broken units, a clean stove."""
    items = [
        condition_item("TND-03", "Tenda Borneo 4", dicuci=2, diperbaiki=3),
        condition_item("TDR-01", "SB Polar", kotor=4, dicuci=1, rusak=2),
        condition_item("MSK-01", "Kompor Portable"),
    ]
    return AnomalyFs(items=items, **kwargs)


class TestKondisiStok:
    def test_satu_kondisi_semua_alat(self, serve):
        fs = serve(condition_fs())
        data = ask("ada alat yang dicuci ga?").json()

        assert (data["status"], data["meta"]["function"], data["meta"]["answered_by"]) == (
            "answered", "kondisi_stok", "template",
        )
        assert data["answer"] == "Ada 2 alat sedang dicuci: Tenda Borneo 4 (2 unit), SB Polar (1 unit)."
        assert data["data"]["function"] == "kondisi_stok"
        assert [(r["label"], r["value"]) for r in data["data"]["rows"]] == [
            ("Tenda Borneo 4", "dicuci 2 unit"), ("SB Polar", "dicuci 1 unit"),
        ]
        assert (data["data"]["total_rows"], data["data"]["truncated"]) == (2, False)
        assert data["meta"]["args"] == {"conditions": ["dicuci"], "stock_scope": "semua"}
        assert data["meta"]["router_confidence"] is None
        assert AskResponse.model_validate(data)
        assert fs.paths() == ["/items"]

    def test_alat_disebut_menyaring(self, serve):
        serve(condition_fs())
        data = ask("tenda 4 orang ada yang diservis?").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "kondisi_stok")
        assert data["answer"] == "Ada 1 alat sedang diperbaiki: Tenda Borneo 4 (3 unit)."
        assert [r["label"] for r in data["data"]["rows"]] == ["Tenda Borneo 4"]
        assert data["meta"]["args"] == {"item_ids": ["TND-03"], "conditions": ["diperbaiki"]}

    def test_alat_disebut_tanpa_unit_di_kondisi_itu(self, serve):
        serve(condition_fs())
        data = ask("tenda 4 orang ada yang rusak?").json()

        assert data["answer"] == "Tidak ada unit Tenda Borneo 4 yang rusak."
        assert (data["data"]["rows"], data["data"]["total_rows"]) == ([], 0)

    def test_tanpa_kondisi_tertentu_semua_kondisi(self, serve):
        serve(condition_fs())
        data = ask("kondisi alat gimana").json()

        assert data["meta"]["args"] == {"conditions": ["kotor", "dicuci", "rusak", "diperbaiki"], "stock_scope": "semua"}
        assert data["answer"] == (
            "Ada 1 alat kotor: SB Polar (4 unit). "
            "Ada 2 alat sedang dicuci: Tenda Borneo 4 (2 unit), SB Polar (1 unit). "
            "Ada 1 alat rusak: SB Polar (2 unit). "
            "Ada 1 alat sedang diperbaiki: Tenda Borneo 4 (3 unit)."
        )
        assert [(r["label"], r["value"]) for r in data["data"]["rows"]] == [
            ("SB Polar", "kotor 4 unit · dicuci 1 unit · rusak 2 unit"),
            ("Tenda Borneo 4", "dicuci 2 unit · diperbaiki 3 unit"),
        ]
        assert data["data"]["total_rows"] == 2

    def test_beberapa_kondisi_disebut(self, serve):
        serve(condition_fs())
        data = ask("ada yang kotor atau rusak?").json()

        assert data["meta"]["args"] == {"conditions": ["kotor", "rusak"], "stock_scope": "semua"}
        assert data["answer"] == "Ada 1 alat kotor: SB Polar (4 unit). Ada 1 alat rusak: SB Polar (2 unit)."

    def test_kosong_jawaban_sah(self, serve):
        serve(AnomalyFs(items=[condition_item("MSK-01", "Kompor Portable")]))
        data = ask("ada alat yang rusak ga?").json()

        assert (data["status"], data["answer"]) == ("answered", "Tidak ada alat yang rusak.")
        assert (data["data"]["rows"], data["data"]["total_rows"], data["data"]["truncated"]) == ([], 0, False)

    def test_kartu_lima_baris_total_semua(self, serve):
        items = [condition_item(f"KMP-{n:02d}", f"Kompor {n}", rusak=n) for n in range(1, 8)]
        serve(AnomalyFs(items=items))
        data = ask("ada alat yang rusak ga?").json()

        assert [r["label"] for r in data["data"]["rows"]] == [f"Kompor {n}" for n in (7, 6, 5, 4, 3)]
        assert (data["data"]["total_rows"], data["data"]["truncated"]) == (7, True)
        assert data["answer"] == "Ada 7 alat rusak, total 28 unit. Untuk melihat rincian lengkap, buka menu Stok Alat."

    def test_alat_tak_dikenal_tanpa_kandidat_dijawab_semua_alat(self, serve):
        # A word with no catalog match and no weak candidate reads like a filler word ("berstatus"),
        # so the question is answered over every item (S06); an item outside the catalog is
        # answered the same way, without a notice (accepted limit).
        serve(condition_fs())
        data = ask("golok ada yang rusak ga?").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "kondisi_stok")

    def test_tanpa_llm_walau_menyala(self, serve, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(condition_fs(), gate=FakeGate(), llm_enabled=True)
        data = ask("ada alat yang rusak ga?").json()

        assert called == []
        assert data["meta"]["answered_by"] == "template"

    def test_fs_gagal_jadi_error_dengan_fungsi(self, serve):
        serve(AnomalyFs(status=503))
        data = ask("ada alat yang rusak ga?").json()

        assert (data["status"], data["meta"]["function"], data["answer"]) == (
            "error", "kondisi_stok", answer.answer_error(),
        )
        assert data["data"] is None

    def test_perintah_tulis_tetap_ditolak(self, serve):
        data = ask("hapus alat yang rusak").json()

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected(write_command=True))

    def test_kode_pesanan_tetap_cari_pesanan(self, serve):
        data = ask("ORD-202612-0001 ada alat yang rusak?").json()

        assert data["meta"]["function"] == "cari_pesanan"

    def test_frasa_anomali_tetap_daftar_anomali(self, serve):
        serve(anomaly_fs(), now=lambda: NOW_DES_10)
        data = ask("ada yang janggal, ada alat rusak ga").json()

        assert data["meta"]["function"] == "daftar_anomali"


def shelf_item(item_id: str, name: str, on_shelf: int, total: int = 10) -> dict:
    """An FS item with `on_shelf` units ready to rent (before orders) out of `total`."""
    return {**load("item_tnd03.json")["data"], "item_id": item_id, "name": name,
            "total_stok": total, "stok_tersedia": on_shelf}


def booked_order(item_id: str, quantity: int, pickup: str, back: str) -> dict:
    return {**load("order_detail.json")["data"], "status": "DISIAPKAN", "pickup_date": pickup,
            "return_date": back, "items": [{"item_id": item_id, "item_name": "alat", "quantity": quantity}]}


def shelf_fs(**kwargs) -> AnomalyFs:
    """Three items: a tent with nothing on the shelf, a sleeping bag with 2 of 30 units, a stove with 6."""
    items = [
        shelf_item("TND-03", "Tenda Kapasitas 4", on_shelf=0),
        shelf_item("TDR-01", "Sleeping Bag Polar Standar", on_shelf=2, total=30),
        shelf_item("MSK-01", "Kompor Portable", on_shelf=6),
    ]
    return AnomalyFs(items=items, **kwargs)


class TestStokSemuaAlat:
    """All-items stock questions (S01-S05). The keyword rule routes them; the scope is set on the
    extracted arguments here, so these tests do not depend on how `arguments.py` reads it."""

    @pytest.fixture
    def scope(self, monkeypatch):
        """Sets `stock_scope` on every extraction; returns a function that picks the scope."""
        from app.services import assistant

        real = assistant.extract_args
        chosen: list[StockScope] = [StockScope(filter=StockFilter.SEMUA)]

        def extract(*args, **kwargs):
            return real(*args, **kwargs).model_copy(update={"stock_scope": chosen[0]})

        monkeypatch.setattr(assistant, "extract_args", extract)

        def pick(stock_filter: StockFilter, **fields) -> None:
            chosen[0] = StockScope(filter=stock_filter, **fields)

        return pick

    def test_habis(self, serve, scope):
        scope(StockFilter.HABIS)
        fs = serve(shelf_fs())
        data = ask("barang habis stok?").json()

        assert (data["status"], data["meta"]["function"], data["meta"]["answered_by"]) == (
            "answered", "cari_stok", "template",
        )
        assert data["answer"] == "Ada 1 jenis alat yang habis hari ini: Tenda Kapasitas 4."
        assert [(r["label"], r["value"]) for r in data["data"]["rows"]] == [
            ("Tenda Kapasitas 4", "ready 0 · kotor 1 · dicuci 1 · rusak 1 · diperbaiki 1 · total 10"),
        ]
        assert data["meta"]["args"] == {"stock_scope": "habis"}
        assert data["meta"]["router_confidence"] is None
        assert sorted(fs.paths()) == ["/items", "/orders", "/orders"]
        assert AskResponse.model_validate(data)

    def test_menipis(self, serve, scope):
        scope(StockFilter.MENIPIS)
        serve(shelf_fs())
        data = ask("list barang dengan stok menipis").json()

        assert data["status"] == "answered"
        assert data["answer"].startswith("Ada 1 jenis alat yang stoknya menipis hari ini")
        assert data["answer"].endswith(": Sleeping Bag Polar Standar (2 unit).")

    def test_kelompok(self, serve, scope):
        scope(StockFilter.TERSEDIA, group="kategori Tenda", item_ids=["TND-03"])
        serve(shelf_fs())
        data = ask("tenda yang tersedia hari ini apa saja").json()

        assert (data["status"], data["answer"]) == ("answered", "Tidak ada alat kategori Tenda yang tersedia hari ini.")
        assert data["data"]["rows"] == []

    def test_lebih_dari_lima_dihitung_dengan_petunjuk_menu(self, serve, scope):
        scope(StockFilter.TERSEDIA)
        serve(AnomalyFs(items=[shelf_item(f"KMP-{n:02d}", f"Kompor {n}", on_shelf=n) for n in range(1, 8)]))
        data = ask("alat apa saja yang ready").json()

        assert data["answer"] == (
            "Ada 7 jenis alat yang tersedia hari ini, total 28 unit ready.\n\n"
            "Untuk melihat rincian lengkap, buka menu Stok Alat."
        )
        assert (len(data["data"]["rows"]), data["data"]["total_rows"], data["data"]["truncated"]) == (5, 7, True)

    def test_tanggal_depan_memakai_pesanan(self, serve, scope):
        scope(StockFilter.HABIS)
        serve(shelf_fs(prepared=[booked_order("MSK-01", 6, "2026-12-03", "2026-12-04")]))
        data = ask("barang apa yang kosong besok?").json()

        assert data["answer"] == "Ada 2 jenis alat yang habis 3 Des: Tenda Kapasitas 4, Kompor Portable."
        assert data["meta"]["args"] == {"date_from": "2026-12-03", "date_to": "2026-12-03", "stock_scope": "habis"}

    def test_tanggal_lampau_ditanya_balik(self, serve, scope):
        scope(StockFilter.HABIS)
        fs = serve(shelf_fs())
        data = ask("barang apa yang habis tgl 1?").json()

        assert data["status"] == "clarify"
        assert "hari ini sampai 60 hari ke depan" in data["answer"]
        assert fs.paths() == []

    def test_tanpa_llm_walau_menyala(self, serve, scope, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        scope(StockFilter.HABIS)
        serve(shelf_fs(), gate=FakeGate(), llm_enabled=True)
        data = ask("barang habis stok?").json()

        assert called == []
        assert data["meta"]["answered_by"] == "template"

    def test_fs_gagal_jadi_error(self, serve, scope):
        scope(StockFilter.HABIS)
        serve(AnomalyFs(status=503))
        data = ask("barang habis stok?").json()

        assert (data["status"], data["meta"]["function"], data["answer"]) == (
            "error", "cari_stok", answer.answer_error(),
        )

    def test_pertanyaan_pesanan_tidak_ke_stok(self, serve):
        data = ask("Pesanan atas nama Rafi Ahmad yang diambil besok, barangnya apa saja?").json()

        assert data["meta"].get("function") != "cari_stok"


@pytest.mark.parametrize(
    ("question", "expected"),
    [("barang habis stok?", "habis"), ("list barang dengan stok menipis", "menipis")],
)
def test_ekstraksi_cakupan_stok(serve, question, expected):
    serve(shelf_fs())
    data = ask(question).json()

    assert (data["status"], data["meta"]["args"].get("stock_scope")) == ("answered", expected)


class RouterMustNotRun:
    def route(self, question: str) -> RouteResult:
        raise AssertionError(f"router called for {question!r}")


class TestSapaan:
    @pytest.mark.parametrize("question", ["halo", "selamat malam", "pagi kak", "permisi"])
    def test_sapaan_dijawab_pilihan_tanpa_router(self, serve, question):
        serve(router=RouterMustNotRun())
        data = ask(question).json()

        assert (data["status"], data["answer"], data["data"]) == ("clarify", GREETING_TEXT, None)
        assert [(o["label"], o["query"]) for o in data["options"]] == list(GREETING_OPTIONS)
        assert (data["meta"]["function"], data["meta"]["router_confidence"]) == (None, None)

    @pytest.mark.parametrize("question", ["makasih ya", "terima kasih", "oke sip", "selamat malam, makasih kak"])
    def test_terima_kasih_dijawab_tanpa_tombol_dan_tanpa_router(self, serve, question):
        serve(router=RouterMustNotRun())
        data = ask(question).json()

        assert (data["status"], data["answer"], data["data"]) == ("clarify", THANKS_TEXT, None)
        assert data["options"] == []
        assert (data["meta"]["function"], data["meta"]["router_confidence"]) == (None, None)

    def test_terima_kasih_dengan_pertanyaan_tetap_ke_router(self, serve):
        data = ask("makasih, rekap hari ini").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")

    def test_sapaan_dengan_pertanyaan_tetap_ke_router(self, serve):
        data = ask("halo, rekap hari ini").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")

    def test_tombol_sapaan_sampai_ke_fungsinya(self, serve):
        serve(anomaly_fs(), now=lambda: NOW_DES_10)
        functions = [ask(query).json()["meta"]["function"] for _, query in GREETING_OPTIONS]

        assert functions == ["rekap_harian", "briefing", "daftar_anomali"]


class TestDitolakDanClarify:
    def test_perintah_tulis_ditolak(self, serve):
        data = ask("hapus pesanan ORD-202612-0007").json()

        assert (data["status"], data["meta"]["function"], data["meta"]["router_confidence"]) == ("rejected", None, None)
        assert data["answer"] == answer.answer_rejected(write_command=True)

    def test_di_luar_fungsi_ditolak(self, serve):
        data = ask("alamat pelanggan Rani dimana").json()

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected())

    def test_router_ragu_beri_dua_tombol(self, serve):
        result = RouteResult("clarify", None, 0.55, [("cari_stok", 0.55), ("info_alat", 0.35)])
        serve(router=FixedRouter(result))
        data = ask("tenda dome").json()

        assert data["status"] == "clarify"
        assert "pilih salah satu" in data["answer"]
        assert [(o["label"], o["query"]) for o in data["options"]] == [
            ("Stok alat", "stok tenda dome ada berapa"), ("Harga sewa", "harga sewa tenda dome berapa"),
        ]
        assert data["meta"]["function"] is None

    def test_stok_tanpa_nama_alat_clarify_dari_policy(self, serve):
        data = ask("sisa stok ada berapa").json()

        assert (data["status"], data["meta"]["function"]) == ("clarify", "cari_stok")
        assert data["answer"] == "Alat apa yang ingin dicek?"

    def test_alat_tidak_ada_clarify(self, serve):
        serve(router=FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)])))
        data = ask("stok golok berapa").json()

        assert data["status"] == "clarify"
        assert "tidak ada di katalog" in data["answer"]

    def test_alat_tidak_ada_satu_satunya_tetap_clarify(self, serve):
        """S11: nothing found, so the clarify stays."""
        serve(router=FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)])))
        data = ask("stok drone ada?").json()

        assert (data["status"], data["answer"]) == ("clarify", "Drone tidak ada di katalog.")

    def test_sebagian_alat_ketemu_dijawab_sisanya_disebut(self, serve):
        """S40a: the found item is answered and the missing one is named, without asking back."""
        serve(router=FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)])))
        data = ask("stok tenda 4 orang sama golok").json()

        assert data["status"] == "answered"
        assert data["meta"]["args"]["item_ids"] == ["TND-03"]
        assert "unit ready" in data["answer"]
        assert "Golok tidak ada di katalog." in data["answer"]


class TestGalat:
    def test_fs_503_jadi_error_dengan_fungsi(self, serve):
        serve(FakeFs(status=503))
        response = ask("rekap hari ini")
        data = response.json()

        assert response.status_code == 200
        assert (data["status"], data["meta"]["function"]) == ("error", "rekap_harian")
        assert data["answer"] == answer.answer_error()

    def test_tenggat_habis_jadi_error(self, serve):
        serve(FakeFs(delay_s=1.0), deadline_s=0.2)
        response = ask("rekap hari ini")

        assert response.status_code == 200
        assert response.json()["status"] == "error"

    def test_tanpa_token_401(self, serve):
        assert client.post(URL, json=body("rekap hari ini"), headers={"X-API-Key": KEY}).status_code == 401

    @pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer   ", "abc"])
    def test_token_salah_bentuk_401(self, serve, header):
        headers = {"X-API-Key": KEY, "Authorization": header}

        assert client.post(URL, json=body("rekap hari ini"), headers=headers).status_code == 401

    def test_tanpa_kunci_api_401(self, serve):
        assert client.post(URL, json=body("rekap hari ini"), headers={"Authorization": "Bearer t"}).status_code == 401

    def test_asisten_tidak_dibangun_503(self):
        app.dependency_overrides[get_assistant_deps] = lambda: None
        try:
            response = ask("rekap hari ini")
        finally:
            app.dependency_overrides.pop(get_assistant_deps, None)

        assert (response.status_code, response.json()["code"]) == (503, "AI_UNAVAILABLE")

    def test_pertanyaan_501_karakter_422(self, serve):
        assert ask("a" * 501).status_code == 422

    def test_katalog_kosong_422(self, serve):
        assert client.post(URL, json={**body("stok tenda"), "catalog": []}, headers=HEADERS).status_code == 422


class TestRequestId:
    def test_dari_header_diteruskan(self, serve):
        response = client.post(URL, json=body("rekap hari ini"), headers={**HEADERS, "X-Request-ID": "abc-1"})

        assert response.json()["meta"]["request_id"] == "abc-1"

    def test_dibuat_bila_tidak_ada(self, serve):
        assert len(ask("rekap hari ini").json()["meta"]["request_id"]) > 0


class TestLlm:
    @staticmethod
    def phrasing(monkeypatch, result):
        async def compose(question, function, facts, gate, remaining_s, *, today=None, focuses=None):
            return result

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)

    def test_llm_menyala_dan_lolos(self, serve, monkeypatch):
        reply = LlmReply(text="Kalimat dari LLM.", model="m", tokens_in=1, tokens_out=1)
        self.phrasing(monkeypatch, ("Kalimat dari LLM.", reply))
        serve(gate=FakeGate(), llm_enabled=True)
        data = ask("rekap hari ini").json()

        assert (data["answer"], data["meta"]["answered_by"]) == ("Kalimat dari LLM.", "llm")
        assert data["data"]["function"] == "rekap_harian"

    def test_hari_ini_sampai_ke_llm(self, serve, monkeypatch):
        seen = {}

        async def compose(question, function, facts, gate, remaining_s, *, today=None, focuses=None):
            seen["today"] = today

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask("rekap hari ini")

        assert seen["today"] == date(2026, 12, 2)  # NOW is 08:00 WIB on 2 Dec

    def test_hari_ini_dari_klien_dipakai(self, serve, monkeypatch):
        seen = {}

        async def compose(question, function, facts, gate, remaining_s, *, today=None, focuses=None):
            seen["today"] = today

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask("rekap hari ini", today="2026-12-05")

        assert seen["today"] == date(2026, 12, 5)

    @pytest.mark.parametrize(("question", "expected"), [
        ("yang kembali hari ini siapa", [RecapFocus.KEMBALI]),
        ("rekap hari ini", []),
    ])
    def test_fokus_dari_argumen_sampai_ke_llm(self, serve, monkeypatch, question, expected):
        # A1 = Y: the focus read by the argument extractor is passed down as a list, not read again
        seen = {}

        async def compose(question, function, facts, gate, remaining_s, *, today=None, focuses=None):
            seen["focuses"] = focuses

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask(question)

        assert seen["focuses"] == expected

    def test_llm_gagal_tetap_templat(self, serve, monkeypatch):
        self.phrasing(monkeypatch, None)
        serve(gate=FakeGate(), llm_enabled=True)
        data = ask("rekap hari ini").json()

        assert data["answer"].startswith("Rekap hari ini:")
        assert data["meta"]["answered_by"] == "template"

    @pytest.mark.parametrize("fault", [NotImplementedError, RuntimeError, ValueError])
    def test_llm_melempar_tetap_templat(self, serve, monkeypatch, fault):
        async def compose(*args, **kwargs):
            raise fault("rusak")

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        response = ask("rekap hari ini")

        assert response.status_code == 200
        data = response.json()
        assert (data["status"], data["meta"]["answered_by"]) == ("answered", "template")
        assert data["answer"].startswith("Rekap hari ini:")

    def test_llm_terlalu_lama_tetap_templat(self, serve, monkeypatch):
        async def compose(*args, **kwargs):
            await asyncio.sleep(5)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True, deadline_s=1.0)
        data = ask("rekap hari ini").json()

        assert (data["status"], data["meta"]["answered_by"]) == ("answered", "template")

    def test_llm_mati_tidak_dipanggil(self, serve, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=False)
        ask("rekap hari ini")

        assert called == []

    def test_stok_tidak_memakai_llm(self, serve, monkeypatch):
        called = []

        async def compose(*args, **kwargs):
            called.append(args)

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask("stok tenda 4 orang")

        assert called == []


class TestLog:
    def test_pertanyaan_dan_token_tidak_masuk_log(self, serve):
        printed = []
        sink = logger.add(printed.append, level="DEBUG")
        try:
            ask("cek pesanan Rani Susilowati")
            serve(FakeFs(status=503))
            ask("rekap hari ini")
        finally:
            logger.remove(sink)
        logs = "".join(printed)

        assert "request_id=" in logs
        for secret in ("Susilowati", TOKEN, PHONE):
            assert secret not in logs
