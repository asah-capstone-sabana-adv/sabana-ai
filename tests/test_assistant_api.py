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
from app.schemas.assistant import AskResponse
from app.schemas.assistant_internal import LlmReply
from app.services import answer
from app.services.assistant import AssistantDeps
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

        monkeypatch.setattr(arguments, "extract_recap_focus", lambda question: RecapFocus.TERLAMBAT)
        serve(router=FixedRouter(RouteResult("dijawab", "rekap_harian", 0.9, [("rekap_harian", 0.9)])))
        data = ask("yg telat siapa aja").json()

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert data["answer"].startswith("Terlambat dikembalikan per hari ini:")
        assert data["meta"]["args"]["recap_focus"] == "terlambat"
        late_ids = [order["id"] for order in load("recap_daily.json")["data"]["groups"]["terlambat"]]
        assert sorted(row["label"].split(" · ")[1] for row in data["data"]["rows"]) == sorted(late_ids)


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
        async def compose(question, function, facts, gate, remaining_s, *, today=None):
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

        async def compose(question, function, facts, gate, remaining_s, *, today=None):
            seen["today"] = today

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask("rekap hari ini")

        assert seen["today"] == date(2026, 12, 2)  # NOW is 08:00 WIB on 2 Dec

    def test_hari_ini_dari_klien_dipakai(self, serve, monkeypatch):
        seen = {}

        async def compose(question, function, facts, gate, remaining_s, *, today=None):
            seen["today"] = today

        monkeypatch.setattr("app.services.assistant.compose_llm_answer", compose)
        serve(gate=FakeGate(), llm_enabled=True)
        ask("rekap hari ini", today="2026-12-05")

        assert seen["today"] == date(2026, 12, 5)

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
