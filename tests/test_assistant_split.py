"""Tests of the multi-request and unsure-router paths of the assistant (POST-20, approach 2b).

The router, ranker, and answer templates are the real ones, except where a test fixes the router
decision with `FixedRouter`. FS is the fixture-backed `FakeFs` of the API tests; the LLM gate is
`tests.fakes.FakeGate`, scripted with `tool_reply`. The split is switched on with `split_enabled`.
"""

import contextlib

import httpx
import pytest
from fastapi.testclient import TestClient

from app.intent.router import RouteResult, get_router
from app.main import app
from app.matching.ranker import get_ranker
from app.observability import NullTracer, get_tracer, set_tracer
from app.routers.assistant import get_assistant_deps
from app.schemas.assistant import AskResponse
from app.services import answer
from app.services.answer import ClarifyReason
from app.services.assistant import SPLIT_MAX_S, AssistantDeps, router_options
from app.services.fs_client import FsClient
from app.services.multi_request import MAX_PARTS, dropped_text, split_tools
from tests.fakes import FakeGate, tool_reply
from tests.test_assistant_api import HEADERS, NOW, URL, FakeFs, FixedRouter, body

client = TestClient(app)

MULTI = "stok tenda 4 orang berapa, terus yang telat siapa aja"
STOCK_PART = ("cari_stok", {"potongan": "stok tenda 4 orang berapa"})
RECAP_PART = ("rekap_harian", {"potongan": "yang telat siapa aja"})
# A router that is unsure between stock and orders, as for a question the model reads by its words.
UNSURE = RouteResult("clarify", None, 0.5, [("cari_stok", 0.5), ("cari_pesanan", 0.3)])


class RecapDownFs(FakeFs):
    """FakeFs whose recap route fails with 503; the other routes answer from the fixtures."""

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/recaps/daily"):
            self.requests.append(request)
            return httpx.Response(503, json={})
        return await super().__call__(request)


class RecordingTracer(NullTracer):
    """Keeps the input and every update of each span, by span name."""

    def __init__(self):
        self.spans: dict[str, dict] = {}

    def span(self, name: str, *, input=None):
        record = self.spans.setdefault(name, {"input": input, "updates": []})

        class Observation:
            def update(self, **fields):
                record["updates"].append(fields)

        return contextlib.nullcontext(Observation())


def expected_tools(question: str) -> list[dict]:
    """The tools the split offers for `question` with the real router."""
    return split_tools([name for name, _ in get_router().route(question).top_intents], question)


@pytest.fixture
def serve():
    """Installs assistant objects for one test, with the split on; returns the function to change them."""
    def install(fs: FakeFs | None = None, **changes) -> FakeFs:
        used = fs or FakeFs()
        deps = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(used)), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW, split_enabled=True,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: AssistantDeps(**{**deps.__dict__, **changes})
        return used

    install()
    yield install
    app.dependency_overrides.pop(get_assistant_deps, None)


def ask(question: str) -> dict:
    response = client.post(URL, json=body(question), headers=HEADERS)
    assert response.status_code == 200
    return response.json()


def tool_names(call: dict) -> list[str]:
    return [tool["function"]["name"] for tool in call["tools"]]


class TestFlagMati:
    def test_flag_mati_gerbang_tidak_dipanggil(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART, RECAP_PART))
        serve(gate=gate, split_enabled=False)
        data = ask(MULTI)

        assert gate.calls == []
        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert "\n\n" not in data["answer"]

    def test_flag_mati_ragu_tetap_clarify(self, serve):
        gate = FakeGate(tool_reply(("cari_stok", {"potongan": "tenda 4 orang"})))
        serve(gate=gate, split_enabled=False, router=FixedRouter(UNSURE))
        data = ask("tenda 4 orang")

        assert gate.calls == []
        assert data["status"] == "clarify"

    def test_flag_menyala_tanpa_gerbang_jalur_biasa(self, serve):
        serve(gate=None)
        data = ask(MULTI)

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert "\n\n" not in data["answer"]


class TestPesananGandaKasusA:
    def test_dua_bagian_dijawab_satu_paragraf_masing_masing(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART, RECAP_PART))
        fs = serve(gate=gate)
        data = ask(MULTI)

        assert AskResponse.model_validate(data)
        assert data["status"] == "answered"
        paragraphs = data["answer"].split("\n\n")
        assert len(paragraphs) == 2
        assert "unit ready" in paragraphs[0]
        assert paragraphs[1].startswith("Terlambat dikembalikan per hari ini:")
        # the card and the meta come from the first part, the stock answer
        assert data["data"]["function"] == "cari_stok"
        assert (data["meta"]["function"], data["meta"]["args"]["item_ids"]) == ("cari_stok", ["TND-03"])
        assert data["meta"]["router_confidence"] is None
        assert {"/items/TND-03", "/recaps/daily"} <= {r.url.path.removeprefix("/api/v1") for r in fs.requests}

    def test_satu_panggilan_dengan_tool_kandidat(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART, RECAP_PART))
        serve(gate=gate)
        ask(MULTI)

        assert len(gate.calls) == 1
        call = gate.calls[0]
        assert (call["method"], call["feature"], call["user"]) == ("generate_with_tools", "assistant", MULTI)
        assert call["tools"] == expected_tools(MULTI)  # router top-3 plus the message's cue functions
        assert {"cari_stok", "rekap_harian"} <= set(tool_names(call))
        assert call["max_tokens"] == 300
        assert 0 < call["timeout_s"] <= SPLIT_MAX_S  # capped so the normal path keeps time

    def test_kode_pesanan_di_depan_tidak_menelan_seluruh_pesan(self, serve):
        question = "ORD-202612-0007 udah diambil belum? sekalian yang telat siapa aja"
        gate = FakeGate(tool_reply(
            ("cari_pesanan", {"potongan": "ORD-202612-0007 udah diambil belum"}), RECAP_PART,
        ))
        serve(gate=gate)
        data = ask(question)

        assert data["status"] == "answered"
        paragraphs = data["answer"].split("\n\n")
        assert len(paragraphs) == 2
        assert "ORD-202612-0007" in paragraphs[0]
        assert paragraphs[1].startswith("Terlambat dikembalikan per hari ini:")
        assert (data["meta"]["function"], data["meta"]["args"]["order_code"]) == ("cari_pesanan", "ORD-202612-0007")
        assert data["meta"]["router_confidence"] is None

    def test_split_tidak_valid_jalur_biasa(self, serve):
        gate = FakeGate(tool_reply(("cari_stok", {"potongan": "stok sleeping bag berapa"}), RECAP_PART))
        serve(gate=gate)
        data = ask(MULTI)

        assert len(gate.calls) == 1
        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")
        assert "\n\n" not in data["answer"]

    @pytest.mark.parametrize("reply", [None, RuntimeError("provider down")], ids=["gate_gagal", "gate_error"])
    def test_gerbang_gagal_jalur_biasa(self, serve, reply):
        serve(gate=FakeGate(reply))
        data = ask(MULTI)

        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")

    def test_tanpa_tool_penolakan_untuk_seluruh_pesan(self, serve):
        serve(gate=FakeGate(tool_reply()))
        data = ask(MULTI)

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected())
        assert (data["meta"]["function"], data["meta"]["router_confidence"], data["data"]) == (None, None, None)

    def test_lebih_dari_batas_disebut(self, serve):
        question = "stok tenda 4 orang berapa, terus yang telat siapa aja, terus pesanan atas nama Rani, terus harga tenda 4 orang berapa"
        gate = FakeGate(tool_reply(
            STOCK_PART,
            RECAP_PART,
            ("cari_pesanan", {"potongan": "pesanan atas nama Rani"}),
            ("info_alat", {"potongan": "harga tenda 4 orang berapa"}),
        ))
        serve(gate=gate)
        data = ask(question)

        assert MAX_PARTS == 3
        assert data["status"] == "answered"
        assert data["answer"].endswith(dropped_text(1))
        assert len(data["answer"].split("\n\n")) == MAX_PARTS + 1

    def test_galat_fs_satu_bagian_tidak_menggagalkan_yang_lain(self, serve):
        serve(RecapDownFs(), gate=FakeGate(tool_reply(STOCK_PART, RECAP_PART)))
        data = ask(MULTI)

        assert data["status"] == "answered"
        paragraphs = data["answer"].split("\n\n")
        assert "unit ready" in paragraphs[0]
        assert paragraphs[1] == answer.answer_error()
        assert data["data"]["function"] == "cari_stok"

    def test_semua_bagian_galat_fs_status_error(self, serve):
        serve(FakeFs(status=503), gate=FakeGate(tool_reply(STOCK_PART, RECAP_PART)))
        data = ask(MULTI)

        assert data["status"] == "error"

    @pytest.mark.parametrize(
        "question",
        [
            "hapus stok tenda 4 orang, terus rekap hari ini",
            "alamat pelanggan ORD-202612-0007, terus stok tenda berapa",
        ],
    )
    def test_penjaga_tulis_dan_luar_cakupan_tidak_memanggil_gerbang(self, serve, question):
        gate = FakeGate(tool_reply(STOCK_PART, RECAP_PART))
        serve(gate=gate)
        data = ask(question)

        assert gate.calls == []
        assert data["status"] == "rejected"
        assert data["answer"] == answer.answer_rejected(write_command=question.startswith("hapus"))

    def test_pesan_tunggal_tanpa_gerbang(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART))
        serve(gate=gate)
        data = ask("stok tenda 4 orang berapa")

        assert gate.calls == []
        assert data["meta"]["function"] == "cari_stok"

    def test_waktu_habis_gerbang_dilewati(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART, RECAP_PART))
        serve(gate=gate, deadline_s=1.2)
        data = ask(MULTI)

        assert gate.calls == []
        assert (data["status"], data["meta"]["function"]) == ("answered", "rekap_harian")


class TestRouterRaguKasusB:
    QUESTION = "tenda 4 orang"

    def test_satu_bagian_dijawab_dengan_tool_dari_intent_teratas(self, serve):
        gate = FakeGate(tool_reply(("cari_stok", {"potongan": "tenda 4 orang"})))
        serve(gate=gate, router=FixedRouter(UNSURE))
        data = ask(self.QUESTION)

        assert tool_names(gate.calls[0]) == ["cari_stok", "cari_pesanan"]
        assert (data["status"], data["meta"]["function"]) == ("answered", "cari_stok")
        assert data["meta"]["router_confidence"] == 0.5
        assert data["data"]["function"] == "cari_stok"
        assert "\n\n" not in data["answer"]

    def test_intent_tanpa_tool_dilewati(self, serve):
        gate = FakeGate(tool_reply())
        route = RouteResult("clarify", None, 0.5, [("tidak_dikenal", 0.5), ("rekap_harian", 0.3), ("info_alat", 0.2)])
        serve(gate=gate, router=FixedRouter(route))
        ask(self.QUESTION)

        assert tool_names(gate.calls[0]) == ["info_alat", "rekap_harian"]

    def test_tiga_intent_teratas(self, serve):
        gate = FakeGate(tool_reply())
        route = RouteResult("clarify", None, 0.5, [("cari_stok", 0.5), ("info_alat", 0.3), ("rekap_harian", 0.2)])
        serve(gate=gate, router=FixedRouter(route))
        ask(self.QUESTION)

        assert tool_names(gate.calls[0]) == ["cari_stok", "info_alat", "rekap_harian"]

    def test_tool_di_luar_intent_teratas_ditolak_validator(self, serve):
        """The LLM picks `rekap_harian`, which was not offered: the whole question is clarified as today."""
        serve(gate=FakeGate(tool_reply(("rekap_harian", {"potongan": "tenda 4 orang"}))), router=FixedRouter(UNSURE))
        data = ask(self.QUESTION)

        assert data["status"] == "clarify"

    def test_tanpa_tool_penolakan_dengan_keyakinan_router(self, serve):
        serve(gate=FakeGate(tool_reply()), router=FixedRouter(UNSURE))
        data = ask(self.QUESTION)

        assert (data["status"], data["answer"]) == ("rejected", answer.answer_rejected())
        assert data["meta"]["router_confidence"] == 0.5

    @pytest.mark.parametrize("reply", [None, tool_reply(("cari_stok", {"potongan": "stok sleeping bag"}))])
    def test_split_gagal_clarify_seperti_biasa(self, serve, reply):
        serve(gate=FakeGate(reply), router=FixedRouter(UNSURE))
        data = ask(self.QUESTION)

        options = router_options(UNSURE, self.QUESTION)
        assert data["status"] == "clarify"
        assert data["answer"] == answer.answer_clarify(ClarifyReason.FUNGSI_RAGU, options)
        assert [(o["label"], o["query"]) for o in data["options"]] == [(o.label, o.query) for o in options]
        assert data["meta"]["router_confidence"] == 0.5

    def test_tanpa_tool_yang_cocok_gerbang_tidak_dipanggil(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART))
        serve(gate=gate, router=FixedRouter(RouteResult("clarify", None, 0.5, [("tidak_dikenal", 0.5)])))
        data = ask(self.QUESTION)

        assert gate.calls == []
        assert data["status"] == "clarify"

    def test_router_yakin_tanpa_gerbang(self, serve):
        gate = FakeGate(tool_reply(STOCK_PART))
        serve(gate=gate)
        ask("rekap hari ini")

        assert gate.calls == []

    def test_router_asli_pesan_ragu(self, serve):
        """The real router is unsure about this question (stock 0.56, orders 0.36). Its stock cue ("bisa
        disewa") and order cue ("diambil") also make it look multi-request, so it reaches the LLM by
        trigger A; the tools offered are the router's top three plus the cue functions."""
        question = "Sleeping bag untuk diambil lusa masih bisa disewa gak?"
        gate = FakeGate(tool_reply(("cari_stok", {"potongan": "Sleeping bag untuk diambil lusa masih bisa disewa gak"})))
        serve(gate=gate)
        data = ask(question)

        assert gate.calls[0]["tools"] == expected_tools(question)
        assert data["meta"]["function"] == "cari_stok"


class TestSpanSplit:
    @pytest.fixture
    def tracer(self):
        recorder = RecordingTracer()
        previous = get_tracer()
        set_tracer(recorder)
        yield recorder
        set_tracer(previous)

    @staticmethod
    def output(tracer: RecordingTracer) -> dict:
        return next(u for u in tracer.spans["split"]["updates"] if "output" in u)

    def test_dipakai(self, serve, tracer):
        serve(gate=FakeGate(tool_reply(STOCK_PART, RECAP_PART)))
        ask(MULTI)

        assert tracer.spans["split"]["input"] == {
            "reason": "multi", "tools": [tool["function"]["name"] for tool in expected_tools(MULTI)],
        }
        update = self.output(tracer)
        assert update["output"] == {"outcome": "used", "functions": ["cari_stok", "rekap_harian"], "dropped": 0}
        assert update["level"] is None

    def test_ragu(self, serve, tracer):
        serve(gate=FakeGate(tool_reply(("cari_stok", {"potongan": "tenda 4 orang"}))), router=FixedRouter(UNSURE))
        ask("tenda 4 orang")

        assert tracer.spans["split"]["input"] == {"reason": "unsure", "tools": ["cari_stok", "cari_pesanan"]}
        assert self.output(tracer)["output"]["outcome"] == "used"

    @pytest.mark.parametrize(
        ("gate", "outcome", "level"),
        [
            (FakeGate(tool_reply()), "no_tool", None),
            (FakeGate(None), "llm_failed", "WARNING"),
            (FakeGate(tool_reply(("cari_stok", {"potongan": "stok sleeping bag"}))), "invalid", "WARNING"),
        ],
        ids=["no_tool", "llm_failed", "invalid"],
    )
    def test_hasil_lain(self, serve, tracer, gate, outcome, level):
        serve(gate=gate)
        ask(MULTI)

        update = self.output(tracer)
        assert (update["output"]["outcome"], update["output"]["functions"], update["output"]["dropped"]) == (outcome, [], 0)
        assert update["level"] == level

    def test_waktu_habis(self, serve, tracer):
        serve(gate=FakeGate(tool_reply(STOCK_PART)), deadline_s=1.2)
        ask(MULTI)

        update = self.output(tracer)
        assert (update["output"]["outcome"], update["level"]) == ("skipped_time", "WARNING")

    def test_tanpa_teks_pesan(self, serve, tracer):
        serve(gate=FakeGate(tool_reply(STOCK_PART, RECAP_PART)))
        ask(MULTI)

        recorded = repr(tracer.spans)
        for text in ("tenda", "telat", "stok tenda 4 orang berapa"):
            assert text not in recorded

