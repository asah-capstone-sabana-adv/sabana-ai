"""The alternatives node (`_alternatives_for`, POST-06) and its two entry points: a stock question
whose item has 0 units, and an order readiness check with short items.

The node itself is tested with a stub FS (only `get_all_stock`); the entry points go through the
whole assistant with an in-memory FS, as in `test_order_chain_flow`. Today is 2 Des 2026.
"""

import asyncio
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.intent.router import RouteResult, get_router
from app.main import app
from app.matching.ranker import get_ranker
from app.routers.assistant import get_assistant_deps
from app.schemas.assistant_internal import StockResult
from app.schemas.extract import CatalogItem
from app.services import assistant
from app.services.assistant import AssistantDeps, _alternatives_for
from app.services.fs_client import FsClient, FsError, FsErrorKind
from tests.test_assistant_api import HEADERS, NOW, URL, FixedRouter, body
from tests.test_order_chain_flow import (
    BAG,
    ORDERS_ROUTER,
    READY_Q,
    TENT,
    ChainFs,
    fs_order,
)

TODAY = date(2026, 12, 2)
client = TestClient(app)


def item(item_id, name, category, capacity=None):
    return CatalogItem(item_id=item_id, name=name, category=category, capacity=capacity)


TENTS = [item(f"TND-0{n}", f"Tenda Dome {n}", "Tenda", "4 Orang") for n in range(1, 6)]
BAGS = [item("TDR-01", "Sleeping Bag Polar", "Tidur"), item("TDR-02", "Sleeping Bag Dacron", "Tidur")]
CARRIERS = [item("CRR-01", "Carrier 60L", "Tas", "60L"), item("CRR-02", "Carrier 50L", "Tas", "50L")]
CATALOG = TENTS + BAGS + CARRIERS


def stock(item_id, ready):
    return StockResult(item_id=item_id, name=item_id, ready=ready, disiapkan=0, disewa=0,
                       kotor=0, dicuci=0, rusak=0, diperbaiki=0, total=ready)


class StubFs:
    """`get_all_stock` only: returns the given units, raises, or waits; every call is kept."""

    def __init__(self, ready=None, error=None, delay_s=0.0):
        self.ready = ready or {}
        self.error = error
        self.delay_s = delay_s
        self.calls = []

    async def get_all_stock(self, token, today, date_from=None, date_to=None):
        self.calls.append((today, date_from, date_to))
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.error:
            raise self.error
        return [stock(item_id, units) for item_id, units in self.ready.items()]


def run(short, fs, **dates):
    return asyncio.run(_alternatives_for(short, CATALOG, "t", SimpleNamespace(fs=fs), TODAY, **dates))


ALL_READY = {i.item_id: 2 for i in CATALOG}


# ---------- the node ----------
class TestNode:
    def test_tanpa_alat_kurang_tidak_memanggil_fs(self):
        fs = StubFs(ALL_READY)
        assert run([], fs) == ""
        assert fs.calls == []

    def test_alat_di_luar_katalog_tidak_memanggil_fs(self):
        fs = StubFs(ALL_READY)
        assert run([("XXX-99", 1)], fs) == ""
        assert fs.calls == []

    def test_kandidat_dibatasi_tiga_per_alat(self):
        text = run([("TND-01", 1)], StubFs(ALL_READY))
        assert text == ("Alternatif untuk Tenda Dome 1: Tenda Dome 2 tersedia 2 unit, "
                        "Tenda Dome 3 tersedia 2 unit, Tenda Dome 4 tersedia 2 unit.")

    def test_dua_alat_dengan_kekurangan_terbesar(self):
        text = run([("CRR-01", 1), ("TND-01", 3), ("TDR-01", 2)], StubFs(ALL_READY))
        assert text.startswith("Alternatif untuk Tenda Dome 1:")
        assert " Alternatif untuk Sleeping Bag Polar: Sleeping Bag Dacron tersedia 2 unit." in text
        assert "Carrier" not in text  # the smallest shortage is the third item, left out

    def test_satu_kali_baca_stok_untuk_semua_alat(self):
        fs = StubFs(ALL_READY)
        run([("TND-01", 3), ("TDR-01", 2)], fs)
        assert len(fs.calls) == 1

    def test_tanggal_diteruskan(self):
        fs = StubFs(ALL_READY)
        run([("TND-01", 1)], fs, date_from=date(2026, 12, 5), date_to=date(2026, 12, 7))
        assert fs.calls == [(TODAY, date(2026, 12, 5), date(2026, 12, 7))]

    def test_kandidat_tanpa_stok_tidak_ditawarkan(self):
        ready = {i.item_id: 0 for i in CATALOG}
        assert run([("TDR-01", 1)], StubFs(ready)) == ""

    def test_alat_tanpa_kandidat_dilewati_alat_lain_tetap(self):
        ready = {**ALL_READY, "TDR-02": 0}
        text = run([("TDR-01", 5), ("CRR-01", 1)], StubFs(ready))
        assert text == "Alternatif untuk Carrier 60L: Carrier 50L tersedia 2 unit (kapasitas lebih kecil)."

    def test_fs_galat_tanpa_alternatif(self):
        assert run([("TND-01", 1)], StubFs(error=FsError(FsErrorKind.UNAVAILABLE, 503))) == ""

    def test_tenggat_terlewati_tanpa_alternatif(self, monkeypatch):
        monkeypatch.setattr(assistant, "ALTERNATIVES_TIMEOUT_S", 0.01)
        assert run([("TND-01", 1)], StubFs(ALL_READY, delay_s=0.5)) == ""


# ---------- the entry points ----------
def fs_item(item_id, units):
    return {"item_id": item_id, "name": item_id, "total_stok": units, "stok_tersedia": units}


class LoopFs(ChainFs):
    """ChainFs that also serves the item list `GET /items`, read by `get_all_stock`."""

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.removeprefix("/api/v1") == "/items":
            self.requests.append(request)
            rows = [fs_item(item_id, units) for item_id, units in self.stock.items()]
            return httpx.Response(200, json={"data": rows, "pagination": {
                "page": 1, "limit": 100, "total_items": len(rows), "total_pages": 1}})
        return await super().__call__(request)

    def list_reads(self) -> int:
        return sum(r.url.path == "/api/v1/items" for r in self.requests)


STOCK_ROUTER = FixedRouter(RouteResult("dijawab", "cari_stok", 0.9, [("cari_stok", 0.9)]))
FLOW_CATALOG = [
    {"item_id": "TND-03", "name": "Tenda Kapasitas 4", "category": "Tenda", "capacity": "4 Orang"},
    {"item_id": "TND-05", "name": "Tenda Kapasitas 5", "category": "Tenda", "capacity": "5 Orang"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur"},
    {"item_id": "TDR-02", "name": "Sleeping Bag Dacron", "category": "Tidur"},
]


@pytest.fixture
def serve():
    def install(fs: LoopFs, router) -> LoopFs:
        deps = AssistantDeps(
            router=router or get_router(), matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(fs)), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: deps
        return fs

    yield install
    app.dependency_overrides.pop(get_assistant_deps, None)


def ask(question: str) -> dict:
    response = client.post(URL, json=body(question, catalog=FLOW_CATALOG), headers=HEADERS)
    assert response.status_code == 200
    return response.json()


class TestPintuStok:
    def test_stok_nol_menawarkan_alternatif(self, serve):
        serve(LoopFs([], {"TND-03": 0, "TND-05": 3}), STOCK_ROUTER)
        data = ask("stok tenda kapasitas 4 ada berapa")
        assert data["status"] == "answered"
        assert data["answer"].endswith("Alternatif untuk Tenda Kapasitas 4: Tenda Kapasitas 5 tersedia 3 unit.")

    def test_stok_ada_tanpa_alternatif(self, serve):
        fs = serve(LoopFs([], {"TND-03": 2, "TND-05": 3}), STOCK_ROUTER)
        assert "Alternatif" not in ask("stok tenda kapasitas 4 ada berapa")["answer"]
        assert fs.list_reads() == 0

    def test_pertanyaan_semua_alat_tidak_ikut(self, serve):
        serve(LoopFs([], {"TND-03": 0, "TND-05": 3}), STOCK_ROUTER)
        data = ask("alat apa aja yang habis?")
        assert data["status"] == "answered"
        assert "Alternatif" not in data["answer"]


class TestPintuKesiapanPesanan:
    def test_alat_kurang_menawarkan_alternatif(self, serve):
        serve(LoopFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT, BAG])],
                     {"TND-03": 5, "TDR-01": 1, "TDR-02": 4}), ORDERS_ROUTER)
        answer = ask(READY_Q)["answer"]
        readiness = answer.split("\n\n")[-1]
        assert "Sleeping Bag Polar Standar kurang 2 (butuh 3, tersedia 1)" in readiness
        assert readiness.endswith("Alternatif untuk Sleeping Bag Polar Standar: Sleeping Bag Dacron tersedia 4 unit.")

    def test_alat_cukup_tanpa_alternatif(self, serve):
        fs = serve(LoopFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT, BAG])],
                          {"TND-03": 5, "TDR-01": 4, "TDR-02": 4}), ORDERS_ROUTER)
        assert "Alternatif" not in ask(READY_Q)["answer"]
        assert fs.list_reads() == 0

    def test_pesanan_disiapkan_tidak_mencari_alternatif(self, serve):
        fs = serve(LoopFs([fs_order("ORD-202612-0007", "DISIAPKAN", items=[BAG])],
                          {"TDR-01": 0, "TDR-02": 4}), ORDERS_ROUTER)
        assert "Alternatif" not in ask(READY_Q)["answer"]
        assert fs.list_reads() == 0
