"""Tests for Langfuse tracing (`app/observability.py`, POST-11).

Without keys the tracer is a no-op. With a real Langfuse client whose exporter is replaced by an
in-memory one, the tests read back the spans the endpoints produce, so no network is used and no
key is needed. Pipeline tests reuse the FS fixtures of `tests/fixtures/fs/`.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

from app import observability
from app.config import Settings
from app.intent.router import get_router
from app.llm.client import ChatClient
from app.llm.config import ModelConfig
from app.llm.gate import Gate
from app.llm.metering import MeteringLog
from app.main import app
from app.matching.ranker import get_ranker
from app.observability import (
    LangfuseTracer,
    NullTracer,
    build_tracer,
    mask_data,
    mask_text,
    remember_names,
    set_tracer,
)
from app.routers.assistant import get_assistant_deps
from app.schemas.assistant_internal import LlmReply
from app.services.assistant import AssistantDeps
from app.services.fs_client import FsClient

KEY = os.environ["AI_API_KEY"]  # set in conftest.py
FIXTURES = Path(__file__).parent / "fixtures" / "fs"
NOW = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)
TOKEN = "token-asisten-RAHASIA"
HEADERS = {"X-API-Key": KEY, "Authorization": f"Bearer {TOKEN}"}
CATALOG = [
    {"item_id": "TND-03", "name": "Tenda Kapasitas 4", "category": "Tenda", "capacity": "4 Orang"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur"},
]
LANGFUSE_VARS = (
    "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST",
    "LANGFUSE_TRACING_ENABLED", "LANGFUSE_SAMPLE_RATE", "LANGFUSE_TRACING_ENVIRONMENT", "LANGFUSE_CAPTURE_TEXT",
)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """No Langfuse variable from the shell, no names or tracer left over from another test."""
    for name in LANGFUSE_VARS:
        monkeypatch.delenv(name, raising=False)
    observability._known_names.set(())
    yield
    set_tracer(NullTracer())
    observability._known_names.set(())


def make_settings(**values) -> Settings:
    return Settings(_env_file=None, AI_API_KEY=KEY, **values)


# ---------- configuration ----------
class TestBuildTracer:
    @pytest.fixture
    def no_sdk(self, monkeypatch):
        """Fails the test when the Langfuse client is built."""
        def refuse(**kwargs):
            raise AssertionError("the Langfuse client must not be built")

        monkeypatch.setattr("langfuse.Langfuse", refuse)

    @pytest.mark.parametrize("values", [
        {},
        {"LANGFUSE_PUBLIC_KEY": "pk-lf-1"},
        {"LANGFUSE_SECRET_KEY": "sk-lf-1"},
        {"LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": ""},
        {"LANGFUSE_PUBLIC_KEY": "pk-lf-1", "LANGFUSE_SECRET_KEY": "sk-lf-1", "LANGFUSE_TRACING_ENABLED": False},
    ])
    def test_tanpa_kunci_atau_dimatikan_null(self, no_sdk, values):
        assert isinstance(build_tracer(make_settings(**values)), NullTracer)

    def test_tanpa_kunci_sdk_tidak_dimuat(self):
        """A fresh interpreter that configures tracing without keys must not import langfuse."""
        code = (
            "import sys\n"
            "from app.config import Settings\n"
            "from app.main import app\n"
            "from app.observability import NullTracer, configure_tracing\n"
            f"tracer = configure_tracing(Settings(_env_file=None, AI_API_KEY={KEY!r}))\n"
            "assert isinstance(tracer, NullTracer)\n"
            "assert 'langfuse' not in sys.modules\n"
        )
        env = {key: value for key, value in os.environ.items() if not key.startswith("LANGFUSE_")}
        env.update(AI_API_KEY=KEY, PYTHONPATH=str(Path(__file__).parents[1]))
        done = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False,
            cwd=Path(__file__).parents[1],
        )

        assert done.returncode == 0, done.stderr

    def test_null_tracer_tidak_melakukan_apa_apa(self):
        tracer = NullTracer()
        with tracer.trace("t", request_id="r", input={"a": 1}) as root:
            with tracer.span("s") as span:
                span.update(output={"x": 1})
            with tracer.generation("g", model="m") as generation:
                generation.update(output="x", usage_details={"input": 1})
            root.update(output={"ok": True})
        tracer.score("r", "n", 1.0)
        tracer.shutdown()
        assert tracer.describe_text("question", "halo") == {}

    def test_kunci_lengkap_membangun_langfuse(self, monkeypatch):
        built = {}

        class FakeLangfuse:
            def __init__(self, **kwargs):
                built.update(kwargs)

        monkeypatch.setattr("langfuse.Langfuse", FakeLangfuse)
        tracer = build_tracer(make_settings(
            LANGFUSE_PUBLIC_KEY="pk-lf-1", LANGFUSE_SECRET_KEY="sk-lf-1", LANGFUSE_BASE_URL="https://us.cloud.langfuse.com",
            LANGFUSE_SAMPLE_RATE=0.25, LANGFUSE_TRACING_ENVIRONMENT="production",
        ))

        assert isinstance(tracer, LangfuseTracer)
        assert built == {
            "public_key": "pk-lf-1", "secret_key": "sk-lf-1", "base_url": "https://us.cloud.langfuse.com",
            "environment": "production", "sample_rate": 0.25, "mask_otel_spans": observability.mask_otel_spans,
        }

    def test_klien_gagal_dibangun_jadi_null(self, monkeypatch):
        def broken(**kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr("langfuse.Langfuse", broken)
        tracer = build_tracer(make_settings(LANGFUSE_PUBLIC_KEY="pk-lf-1", LANGFUSE_SECRET_KEY="sk-lf-1"))

        assert isinstance(tracer, NullTracer)

    def test_sample_rate_di_luar_rentang_ditolak(self):
        with pytest.raises(ValidationError):
            make_settings(LANGFUSE_SAMPLE_RATE=1.5)

    def test_kunci_rahasia_tidak_tampil_di_repr_settings(self):
        text = repr(make_settings(LANGFUSE_PUBLIC_KEY="pk-lf-1", LANGFUSE_SECRET_KEY="sk-lf-RAHASIA"))

        assert "sk-lf-RAHASIA" not in text


# ---------- masking ----------
class TestMaskText:
    def test_kode_pesanan(self):
        assert mask_text("cek ORD-202612-0007") == "cek ORD-XXXXXX-N"
        assert mask_text("cek ord 202612 7 dan ord-202611-12") == "cek ORD-XXXXXX-N dan ORD-XXXXXX-N"

    @pytest.mark.parametrize("number", [
        "08123456789", "+6281234567890", "6281234567890", "0812-3456-7890", "0812 3456 7890", "081234567890",
    ])
    def test_telepon(self, number):
        assert mask_text(f"hubungi {number} ya") == "hubungi [telepon] ya"

    def test_angka_biasa_tidak_diubah(self):
        text = "harga 135000 untuk 3 hari, tanggal 2026-12-08, stok 12"

        assert mask_text(text) == text

    def test_email(self):
        assert mask_text("kirim ke rani.s@contoh.id") == "kirim ke [email]"

    def test_nama_dari_json_fakta(self):
        text = '{"customer_short": "Rani S.", "status": "DIAMBIL"}'

        assert mask_text(text) == '{"customer_short": "[pelanggan]", "status": "DIAMBIL"}'

    def test_nama_yang_diingat_dihapus_dari_teks(self):
        remember_names("Rani S.", None, "")

        assert mask_text("Pesanan Rani S. sudah diambil, kata rani.") == "Pesanan [pelanggan] sudah diambil, kata [pelanggan]."

    def test_nama_yang_diingat_hanya_utuh(self):
        remember_names("Rani S.")

        assert mask_text("Ranita datang") == "Ranita datang"


class TestMaskData:
    def test_field_nama_diganti_di_sumbernya(self):
        data = {"customer_name": "Rani Sari", "customer_short": "Rani S.", "item": "tenda", "nested": [{"customer": "Budi"}]}

        assert mask_data(data) == {
            "customer_name": "[pelanggan]", "customer_short": "[pelanggan]", "item": "tenda",
            "nested": [{"customer": "[pelanggan]"}],
        }

    def test_teks_di_dalam_struktur_disamarkan(self):
        assert mask_data({"a": ["telp 08123456789", 3]}) == {"a": ["telp [telepon]", 3]}

    def test_rahasia_disembunyikan_tapi_hitungan_token_tidak(self):
        data = {"Authorization": "Bearer abc", "api_key": "k", "bearer_token": "t", "tokens_in": 10, "max_tokens": 120}

        masked = mask_data(data)

        assert masked["Authorization"] == masked["api_key"] == masked["bearer_token"] == "[disembunyikan]"
        assert (masked["tokens_in"], masked["max_tokens"]) == (10, 120)


# ---------- real client, in-memory exporter ----------
@pytest.fixture(scope="module")
def exporter():
    """One Langfuse client for the module; its spans are collected in memory instead of being sent."""
    from langfuse import Langfuse

    memory = InMemorySpanExporter()
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)  # conftest.py switches tracing off for the app
        client = Langfuse(
            public_key="pk-lf-test-observability", secret_key="sk-lf-test-observability",
            base_url="http://127.0.0.1:9", span_exporter=memory, mask_otel_spans=observability.mask_otel_spans,
        )
    memory.client = client
    yield memory
    client.shutdown()


@pytest.fixture
def traced(exporter):
    """Installs a tracer on the in-memory client; returns a function that reads the spans back."""
    exporter.clear()

    def install(capture_text: bool = False) -> LangfuseTracer:
        tracer = LangfuseTracer(exporter.client, capture_text=capture_text)
        set_tracer(tracer)
        return tracer

    install.spans = lambda: (exporter.client.flush(), exporter.get_finished_spans())[1]
    install.client = exporter.client
    return install


def by_name(spans) -> dict:
    return {span.name: span for span in spans}


def field(span, name: str):
    return json.loads(span.attributes[f"langfuse.observation.{name}"])


def everything(spans) -> str:
    return json.dumps([dict(span.attributes) for span in spans], default=str)


class TestTracerWithClient:
    def test_span_bersarang_dengan_atribut(self, traced):
        tracer = traced()
        with tracer.trace("demo", request_id="req-1", tags=("a",)) as root:
            with tracer.span("child", input={"n": 1}) as span:
                span.update(output={"ok": True})
            root.update(output={"done": True})
        spans = by_name(traced.spans())

        assert spans["child"].parent.span_id == spans["demo"].context.span_id
        assert spans["demo"].context.trace_id == int(traced.client.create_trace_id(seed="req-1"), 16)
        assert field(spans["child"], "output") == {"ok": True}
        assert spans["demo"].attributes["langfuse.trace.name"] == "demo"
        assert spans["demo"].attributes["langfuse.trace.tags"] == ("a",)

    def test_generation_membawa_model_dan_pemakaian(self, traced):
        tracer = traced()
        with tracer.generation("g", model="@cf/uji/model-1", model_parameters={"max_tokens": 10}) as generation:
            generation.update(output="ok", usage_details={"input": 4, "output": 2})
        span = by_name(traced.spans())["g"]

        assert span.attributes["langfuse.observation.type"] == "generation"
        assert span.attributes["langfuse.observation.model.name"] == "@cf/uji/model-1"
        assert field(span, "usage_details") == {"input": 4, "output": 2}

    def test_exception_dari_kode_lolos_dan_tercatat(self, traced):
        tracer = traced()
        with pytest.raises(ValueError, match="rusak"), tracer.trace("demo", request_id="req-2"), tracer.span("child"):
            raise ValueError("rusak")
        spans = by_name(traced.spans())

        assert set(spans) == {"demo", "child"}
        assert spans["child"].status.status_code.name == "ERROR"
        assert [event.name for event in spans["child"].events] == ["exception"]

    def test_lapis_kedua_menyamarkan_atribut_yang_lolos(self, traced):
        """Data sent through the SDK directly skips `mask_data`; the export hook still masks it."""
        with traced.client.start_as_current_observation(as_type="span", name="mentah", input="telp 081234567890"):
            pass
        span = by_name(traced.spans())["mentah"]

        assert span.attributes["langfuse.observation.input"] == "telp [telepon]"

    def test_teks_hanya_dikirim_bila_diizinkan(self, traced):
        remember_names("Rani")

        assert traced(capture_text=False).describe_text("question", "cek Rani") == {"question_chars": 8}
        assert traced(capture_text=True).describe_text("question", "cek Rani") == {
            "question_chars": 8, "question": "cek [pelanggan]",
        }

    def test_skor_memakai_trace_id_dari_request_id(self):
        calls = []

        class Client:
            def create_trace_id(self, seed):
                return f"trace-of-{seed}"

            def create_score(self, **kwargs):
                calls.append(kwargs)

        LangfuseTracer(Client()).score("req-9", "user_feedback", 1.0, comment="benar")

        assert calls == [{"trace_id": "trace-of-req-9", "name": "user_feedback", "value": 1.0,
                          "comment": "benar", "score_id": "req-9-user_feedback"}]


# ---------- the assistant endpoint ----------
def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


EMPTY_PAGE = {"data": [], "pagination": {"page": 1, "limit": 100, "total_items": 0, "total_pages": 0}}


def fake_fs(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/api/v1")
    if path == "/items/TND-03":
        return httpx.Response(200, json=load("item_tnd03.json"))
    if path == "/orders":
        return httpx.Response(200, json=EMPTY_PAGE)
    if path.startswith("/orders/"):
        return httpx.Response(200, json=load("order_detail.json"))
    if path == "/recaps/daily":
        return httpx.Response(200, json=load("recap_daily.json"))
    return httpx.Response(404, json={})


class FakeGate:
    async def generate(self, feature, system, user, max_tokens, timeout_s):
        return LlmReply(text="x", model="m", tokens_in=1, tokens_out=1)


@pytest.fixture
def serve():
    """Assistant objects for one test, FS answering from the fixtures."""
    def install(**changes):
        deps = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(fake_fs)), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: AssistantDeps(**{**deps.__dict__, **changes})

    install()
    yield install
    app.dependency_overrides.pop(get_assistant_deps, None)


client = TestClient(app)


def ask(question: str, request_id: str = "req-ask-1"):
    body = {"question": question, "catalog_version": "2026-12-02T00:00:00Z", "catalog": CATALOG}
    return client.post("/v1/assistant/ask", json=body, headers={**HEADERS, "X-Request-ID": request_id})


class TestAssistantTrace:
    def test_satu_trace_per_pertanyaan_dengan_request_id(self, traced, serve):
        traced()
        response = ask("rekap hari ini", request_id="req-rekap-1")
        spans = by_name(traced.spans())

        assert response.status_code == 200
        assert {"assistant.ask", "router"} <= set(spans)  # more stage spans may be added later
        trace_ids = {span.context.trace_id for span in spans.values()}
        assert trace_ids == {int(traced.client.create_trace_id(seed="req-rekap-1"), 16)}
        root_id = spans["assistant.ask"].context.span_id
        assert spans["assistant.ask"].attributes["langfuse.internal.as_root"] is True
        assert all(span.parent.span_id == root_id for name, span in spans.items() if name != "assistant.ask")
        assert field(spans["router"], "output")["intent"] == "rekap_harian"
        root = field(spans["assistant.ask"], "output")
        assert (root["status"], root["function"], root["answered_by"]) == ("answered", "rekap_harian", "template")
        assert json.loads(spans["assistant.ask"].attributes["langfuse.trace.metadata.request_id"]) == "req-rekap-1"
        assert spans["assistant.ask"].attributes["langfuse.trace.tags"] == ("assistant",)

    def test_span_router_mencatat_keputusan_tanpa_teks(self, traced, serve):
        traced()
        ask("hapus pesanan ORD-202612-0007")
        spans = by_name(traced.spans())

        assert field(spans["router"], "input") == {"question_chars": len("hapus pesanan ORD-202612-0007")}
        output = field(spans["router"], "output")
        assert output["decision"] == "ditolak"
        assert output["decided_by_rule"] is True
        assert output["confidence"] is None
        assert field(spans["assistant.ask"], "output")["status"] == "rejected"

    def test_data_pribadi_tidak_keluar_walau_teks_diizinkan(self, traced, serve):
        traced(capture_text=True)
        ask("cek pesanan ORD-202612-0007, telp 081234567890")
        spans = traced.spans()
        sent = everything(spans)

        for secret in ("081234567890", "ORD-202612-0007", TOKEN, KEY):
            assert secret not in sent
        root = field(by_name(spans)["assistant.ask"], "input")
        assert "ORD-XXXXXX-N" in root["question"] and "[telepon]" in root["question"]

    def test_teks_pertanyaan_tidak_dikirim_secara_bawaan(self, traced, serve):
        traced()
        ask("stok tenda 4 orang")
        spans = by_name(traced.spans())

        assert field(spans["assistant.ask"], "input") == {"question_chars": len("stok tenda 4 orang")}
        assert "tenda 4 orang" not in everything([spans["assistant.ask"], spans["router"]])

    def test_jawaban_error_menandai_trace(self, traced, serve):
        failing = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: failing
        traced()
        ask("rekap hari ini")
        root = by_name(traced.spans())["assistant.ask"]

        assert root.attributes["langfuse.observation.level"] == "ERROR"
        assert field(root, "output")["status"] == "error"

    def test_tanpa_tracer_respons_sama(self, traced, serve):
        plain = ask("rekap hari ini", request_id="req-same-1").json()
        traced(capture_text=True)
        with_tracer = ask("rekap hari ini", request_id="req-same-1").json()

        assert plain == with_tracer


# ---------- LLM generations ----------
def fake_model() -> ModelConfig:
    return ModelConfig(provider="cloudflare", model="@cf/uji/model-1", base_url="http://llm.test/v1",
                       api_key="kunci-rahasia-uji-123", extra_body={}, limits={})


class TestGenerations:
    def test_satu_generation_per_panggilan_termasuk_yang_gagal(self, traced):
        replies = iter([httpx.Response(429, json={}), httpx.Response(
            200, json={"choices": [{"message": {"content": "Halo."}}], "usage": {"prompt_tokens": 10, "completion_tokens": 3}})])
        chat = ChatClient(httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies))))
        traced()

        import asyncio
        first = asyncio.run(chat.complete(fake_model(), "sistem", "pengguna 081234567890", 50, 5))
        second = asyncio.run(chat.complete(fake_model(), "sistem", "pengguna", 50, 5))
        generations = [s for s in traced.spans() if s.attributes["langfuse.observation.type"] == "generation"]
        failed, ok = sorted(generations, key=lambda span: span.start_time)

        assert (first.outcome, second.outcome) == ("rate_limited", "ok")
        assert failed.attributes["langfuse.observation.level"] == "WARNING"
        assert failed.attributes["langfuse.observation.status_message"] == "rate_limited"
        assert ok.attributes["langfuse.observation.model.name"] == "@cf/uji/model-1"
        assert field(ok, "usage_details") == {"input": 10, "output": 3}
        assert field(ok, "model.parameters") == {"max_tokens": 50, "temperature": 0}
        assert "kunci-rahasia-uji-123" not in everything(generations)
        assert field(ok, "input") == {"system_chars": 6, "user_chars": 8}

    def test_gerbang_mencatat_generation_di_dalam_span_pemanggil(self, traced, tmp_path):
        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "Halo."}}],
                                             "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

        gate = Gate([fake_model()], ChatClient(httpx.AsyncClient(transport=httpx.MockTransport(handler))),
                    MeteringLog(tmp_path / "metering.jsonl"))
        tracer = traced()

        import asyncio

        async def run():
            with tracer.trace("demo", request_id="req-gate-1"):
                return await gate.generate("assistant", "sistem", "pengguna", 50, 5)

        reply = asyncio.run(run())
        spans = by_name(traced.spans())

        assert reply.text == "Halo."
        assert spans["llm.call"].parent.span_id == spans["demo"].context.span_id


# ---------- extract-order ----------
class TestExtractTrace:
    BODY: ClassVar[dict] = {
        "chat_text": "Nama: Rani\ntelp 081234567890\ntanggal ambil: 03-12-2026\n1 sleeping bag 2x",
        "catalog_version": "2026-12-02T00:00:00Z",
        "catalog": CATALOG,
        "today": "2026-12-02",
    }

    def test_satu_trace_dengan_ringkasan_draf(self, traced):
        traced(capture_text=True)
        response = client.post("/v1/extract-order", json=self.BODY, headers={**HEADERS, "X-Request-ID": "req-ext-1"})
        spans = by_name(traced.spans())

        assert response.status_code == 200
        assert "extract.order" in spans
        assert {s.context.trace_id for s in spans.values()} == {int(traced.client.create_trace_id(seed="req-ext-1"), 16)}
        assert spans["extract.order"].attributes["langfuse.trace.tags"] == ("extract",)
        output = field(spans["extract.order"], "output")
        assert (output["items"], output["llm_model"]) == (1, None)
        sent = everything(spans.values())
        assert "081234567890" not in sent and "Rani" not in sent
        assert "[pelanggan]" in field(spans["extract.order"], "input")["chat_text"]

    def test_tanpa_tracer_respons_sama(self, traced):
        headers = {**HEADERS, "X-Request-ID": "req-ext-2"}
        plain = client.post("/v1/extract-order", json=self.BODY, headers=headers).json()
        traced()
        with_tracer = client.post("/v1/extract-order", json=self.BODY, headers=headers).json()
        plain["data"]["meta"].pop("processing_time_ms")
        with_tracer["data"]["meta"].pop("processing_time_ms")

        assert plain == with_tracer


# ---------- tracing must never break a request ----------
class BrokenObservation:
    def __init__(self, fail_update: bool):
        self.fail_update = fail_update

    def update(self, **fields):
        if self.fail_update:
            raise RuntimeError("update gagal")


class BrokenManager:
    def __init__(self, mode: str):
        self.mode = mode

    def __enter__(self):
        if self.mode == "enter":
            raise RuntimeError("buka gagal")
        return BrokenObservation(self.mode == "update")

    def __exit__(self, *exc_info):
        if self.mode == "exit":
            raise RuntimeError("tutup gagal")


class BrokenClient:
    def __init__(self, mode: str):
        self.mode = mode

    def start_as_current_observation(self, **kwargs):
        if self.mode == "start":
            raise RuntimeError("mulai gagal")
        return BrokenManager(self.mode)

    def create_trace_id(self, seed):
        if self.mode == "trace_id":
            raise RuntimeError("id gagal")
        return "0" * 32

    def create_score(self, **kwargs):
        raise RuntimeError("skor gagal")

    def shutdown(self):
        raise RuntimeError("shutdown gagal")


class TestFailureIsolation:
    @pytest.mark.parametrize("mode", ["start", "enter", "update", "exit", "trace_id"])
    def test_endpoint_tetap_menjawab(self, serve, mode):
        expected = ask("rekap hari ini", request_id="req-same").json()
        set_tracer(LangfuseTracer(BrokenClient(mode), capture_text=True))
        response = ask("rekap hari ini", request_id="req-same")

        assert response.status_code == 200
        assert response.json() == expected

    @pytest.mark.parametrize("mode", ["start", "enter", "update", "exit", "trace_id"])
    def test_extract_order_tetap_menjawab(self, mode):
        headers = {**HEADERS, "X-Request-ID": "req-same"}
        expected = client.post("/v1/extract-order", json=TestExtractTrace.BODY, headers=headers).json()
        set_tracer(LangfuseTracer(BrokenClient(mode), capture_text=True))
        response = client.post("/v1/extract-order", json=TestExtractTrace.BODY, headers=headers)
        body = response.json()
        expected["data"]["meta"].pop("processing_time_ms")
        body["data"]["meta"].pop("processing_time_ms")

        assert response.status_code == 200
        assert body == expected

    def test_exception_dari_kode_tetap_lolos_walau_sdk_rusak(self):
        tracer = LangfuseTracer(BrokenClient("exit"))

        with pytest.raises(ValueError, match="rusak"), tracer.span("x"):
            raise ValueError("rusak")

    def test_skor_dan_shutdown_tidak_melempar(self):
        tracer = LangfuseTracer(BrokenClient("start"))
        tracer.score("r", "n", 1.0)
        tracer.shutdown()


class TestLifespan:
    def test_shutdown_dipanggil_saat_aplikasi_berhenti(self, monkeypatch):
        events = []

        class Recording(NullTracer):
            def shutdown(self):
                events.append("shutdown")

        monkeypatch.setattr("app.main.configure_tracing", lambda settings: Recording())
        with TestClient(app):
            assert events == []

        assert events == ["shutdown"]
