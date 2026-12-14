"""Tests for the shared LLM gate (`app/llm/`, ASST-10).

The gate implements `LlmGate` from `app/schemas/assistant_internal.py`: it returns an
`LlmReply` on success and None whenever the call is skipped or fails. Design: section 4.3
of `docs/assistant/agentic_ai_brainstorm.md`.

The provider is replaced with `httpx.MockTransport` and the clock with a fixed time, so the
tests need no network and no API key. ASST-10a covers response parsing, the basic call,
metering, and model loading; ASST-10b adds buckets, retry, fallback models, concurrency,
and the restart rules.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from loguru import logger

from app.config import Settings
from app.llm.buckets import DailyCounter, TokenBucket
from app.llm.client import ChatClient, ChatResult, Outcome, failure, parse_response
from app.llm.config import ModelConfig, load_models
from app.llm.gate import Gate
from app.llm.metering import MeteringLog
from app.llm.quota import estimate_tokens, settle_tpd, tokens_used, tpd_claim
from app.llm.retry import retry_wait
from app.request_context import request_id_var

NOW = datetime(2026, 12, 5, 3, 0, tzinfo=UTC)
API_KEY = "kunci-rahasia-uji-123"
LOG_KEYS = {"ts", "request_id", "feature", "provider", "model", "outcome", "status_code",
            "latency_ms", "tokens_in", "tokens_out", "neurons"}


def fake_model(**override) -> ModelConfig:
    values = {"provider": "cloudflare", "model": "@cf/uji/model-1", "base_url": "http://llm.test/v1",
              "api_key": API_KEY, "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
              "limits": {}}
    return ModelConfig(**{**values, **override})


def completion(content="Halo.", usage=True) -> dict:
    body = {"choices": [{"message": {"role": "assistant", "content": content}}]}
    if usage:
        body["usage"] = {"prompt_tokens": 10, "completion_tokens": 3}
    return body


def ok_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=completion("JAWABAN-MODEL"))


async def no_sleep(seconds: float) -> None:
    pass


def make_gate(handler, tmp_path, models=None, now=None, clock=None, sleep=no_sleep) -> Gate:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    metering = MeteringLog(tmp_path / "llm" / "metering.jsonl", now=lambda: NOW)
    options = {"now": now or (lambda: NOW), "sleep": sleep}
    if clock:
        options["clock"] = clock
    return Gate([fake_model()] if models is None else models, ChatClient(http), metering, **options)


def log_lines(tmp_path) -> list[dict]:
    path = tmp_path / "llm" / "metering.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def ask(gate: Gate, timeout_s: float = 4.0):
    return await gate.generate("assistant", "PESAN-SISTEM", "PESAN-PENGGUNA", 120, timeout_s)


# ASST-10a: response parsing
class TestParseResponse:
    def test_balasan_normal(self):
        result = parse_response(httpx.Response(200, json=completion("  Halo.  ")), 812)

        assert (result.outcome, result.text) == ("ok", "Halo.")
        assert (result.tokens_in, result.tokens_out) == (10, 3)
        assert (result.status_code, result.latency_ms, result.retry_after_s) == (200, 812, None)

    def test_tanpa_usage_token_nol(self):
        result = parse_response(httpx.Response(200, json=completion(usage=False)), 5)

        assert (result.outcome, result.tokens_in, result.tokens_out) == ("ok", 0, 0)

    def test_token_null_dianggap_nol(self):
        body = {**completion(), "usage": {"prompt_tokens": None, "completion_tokens": None}}
        result = parse_response(httpx.Response(200, json=body), 5)

        assert (result.outcome, result.tokens_in, result.tokens_out) == ("ok", 0, 0)

    @pytest.mark.parametrize("content", ["", "   ", None])
    def test_teks_kosong_invalid_tapi_token_dihitung(self, content):
        result = parse_response(httpx.Response(200, json=completion(content)), 5)

        assert (result.outcome, result.text) == ("invalid_response", None)
        assert (result.tokens_in, result.tokens_out) == (10, 3)

    @pytest.mark.parametrize("body", [{}, {"choices": []}, {"choices": [{}]}, {"choices": [{"message": {}}]}])
    def test_bentuk_tidak_lengkap_invalid(self, body):
        result = parse_response(httpx.Response(200, json=body), 5)

        assert result.outcome == "invalid_response"

    def test_json_rusak_invalid(self):
        result = parse_response(httpx.Response(200, content=b"<html>galat</html>"), 5)

        assert result.outcome == "invalid_response"

    def test_429_dengan_retry_after(self):
        result = parse_response(httpx.Response(429, headers={"retry-after": "7"}, json={}), 5)

        assert (result.outcome, result.status_code, result.retry_after_s) == ("rate_limited", 429, 7.0)

    @pytest.mark.parametrize("headers", [{}, {"retry-after": "nanti"}])
    def test_429_tanpa_angka_retry_after(self, headers):
        result = parse_response(httpx.Response(429, headers=headers, json={}), 5)

        assert (result.outcome, result.retry_after_s) == ("rate_limited", None)

    @pytest.mark.parametrize(("status", "outcome"), [
        (500, "provider_error"), (502, "provider_error"), (503, "provider_error"),
        (400, "bad_request"), (401, "bad_request"), (403, "bad_request"), (404, "bad_request"),
    ])
    def test_kode_galat(self, status, outcome):
        result = parse_response(httpx.Response(status, json={"error": {"message": "x"}}), 5)

        assert (result.outcome, result.status_code, result.text) == (outcome, status, None)


# ASST-10a: basic call
class TestPanggilanDasar:
    @pytest.mark.asyncio
    async def test_balasan_normal_mengembalikan_llm_reply(self, tmp_path):
        reply = await ask(make_gate(ok_handler, tmp_path))

        assert (reply.text, reply.model) == ("JAWABAN-MODEL", "@cf/uji/model-1")
        assert (reply.tokens_in, reply.tokens_out) == (10, 3)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
    async def test_timeout_dan_koneksi_putus_mengembalikan_none(self, tmp_path, error):
        def handler(request):
            raise error("gagal", request=request)

        assert await ask(make_gate(handler, tmp_path)) is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [500, 502, 503])
    async def test_galat_5xx_mengembalikan_none(self, tmp_path, status):
        assert await ask(make_gate(lambda r: httpx.Response(status, json={}), tmp_path)) is None

    @pytest.mark.asyncio
    async def test_respons_tanpa_teks_mengembalikan_none(self, tmp_path):
        gate = make_gate(lambda r: httpx.Response(200, json=completion("")), tmp_path)

        assert await ask(gate) is None

    @pytest.mark.asyncio
    async def test_isi_request_dari_konfigurasi(self, tmp_path):
        seen = []

        def handler(request):
            seen.append(request)
            return ok_handler(request)

        await ask(make_gate(handler, tmp_path))
        body = json.loads(seen[0].content)

        assert str(seen[0].url) == "http://llm.test/v1/chat/completions"
        assert seen[0].headers["authorization"] == f"Bearer {API_KEY}"
        assert body["model"] == "@cf/uji/model-1"
        assert (body["temperature"], body["max_tokens"]) == (0, 120)
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert [m["role"] for m in body["messages"]] == ["system", "user"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("models", "timeout_s"), [([], 4.0), (None, 0.0), (None, -1.0)])
    async def test_tanpa_model_atau_tanpa_waktu_tidak_memanggil(self, tmp_path, models, timeout_s):
        calls = []
        gate = make_gate(lambda r: calls.append(r) or ok_handler(r), tmp_path, models=models)

        assert await ask(gate, timeout_s) is None
        assert calls == []


# ASST-10a: the gate never raises
class TestGerbangTidakMelempar:
    @pytest.mark.asyncio
    async def test_gagal_menulis_metering_tetap_membalas(self, tmp_path):
        (tmp_path / "llm").write_text("berkas, bukan folder", encoding="utf-8")

        reply = await ask(make_gate(ok_handler, tmp_path))

        assert reply.text == "JAWABAN-MODEL"


# ASST-10a: one metering line
class TestRecord:
    def test_record_menulis_satu_baris_json(self, tmp_path):
        path = tmp_path / "baru" / "m.jsonl"
        result = ChatResult(Outcome.OK, "TEKS-JAWABAN", 10, 3, 200, None, 812)

        MeteringLog(path, now=lambda: NOW).record(
            request_id="req-1", feature="assistant", model=fake_model(), result=result)
        written = path.read_text(encoding="utf-8")
        line = json.loads(written)

        assert written.endswith("\n")
        assert set(line) == LOG_KEYS
        assert datetime.fromisoformat(line["ts"]) == NOW
        assert (line["request_id"], line["feature"]) == ("req-1", "assistant")
        assert (line["provider"], line["model"]) == ("cloudflare", "@cf/uji/model-1")
        assert (line["outcome"], line["status_code"], line["latency_ms"]) == ("ok", 200, 812)
        assert (line["tokens_in"], line["tokens_out"]) == (10, 3)
        assert "TEKS-JAWABAN" not in written and API_KEY not in written

    def test_record_menambah_bukan_menimpa(self, tmp_path):
        log = MeteringLog(tmp_path / "m.jsonl", now=lambda: NOW)
        for request_id in ("a", None):
            log.record(request_id=request_id, feature="assistant", model=fake_model(),
                       result=failure(Outcome.TIMEOUT, 5))
        lines = [json.loads(x) for x in (tmp_path / "m.jsonl").read_text(encoding="utf-8").splitlines()]

        assert [x["request_id"] for x in lines] == ["a", None]
        assert lines[1]["outcome"] == "timeout"


# ASST-10a: metering through the gate
class TestMetering:
    @pytest.mark.asyncio
    async def test_satu_baris_log_per_panggilan(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path)
        await ask(gate)
        await ask(gate)
        lines = log_lines(tmp_path)

        assert len(lines) == 2
        assert set(lines[0]) == LOG_KEYS
        assert datetime.fromisoformat(lines[0]["ts"]) == NOW
        assert (lines[0]["feature"], lines[0]["provider"], lines[0]["model"]) == (
            "assistant", "cloudflare", "@cf/uji/model-1")
        assert (lines[0]["outcome"], lines[0]["status_code"]) == ("ok", 200)
        assert (lines[0]["tokens_in"], lines[0]["tokens_out"]) == (10, 3)

    @pytest.mark.asyncio
    async def test_request_id_dari_konteks(self, tmp_path):
        token = request_id_var.set("req-123")
        try:
            await ask(make_gate(ok_handler, tmp_path))
        finally:
            request_id_var.reset(token)

        assert log_lines(tmp_path)[0]["request_id"] == "req-123"

    @pytest.mark.asyncio
    async def test_panggilan_gagal_tetap_dicatat(self, tmp_path):
        def handler(request):
            raise httpx.ReadTimeout("lambat", request=request)

        await ask(make_gate(handler, tmp_path))
        line = log_lines(tmp_path)[0]

        assert (line["outcome"], line["status_code"], line["tokens_in"]) == ("timeout", None, 0)

    @pytest.mark.asyncio
    async def test_log_tanpa_teks_prompt_jawaban_dan_kunci(self, tmp_path):
        printed = []
        sink = logger.add(printed.append, level="DEBUG")
        try:
            await ask(make_gate(ok_handler, tmp_path))
        finally:
            logger.remove(sink)
        written = (tmp_path / "llm" / "metering.jsonl").read_text(encoding="utf-8") + "".join(printed)

        for secret in ("PESAN-SISTEM", "PESAN-PENGGUNA", "JAWABAN-MODEL", API_KEY):
            assert secret not in written

    def test_read_since_memilih_baris_baru(self, tmp_path):
        path = tmp_path / "m.jsonl"
        old, new = (NOW - timedelta(days=1)).isoformat(), NOW.isoformat()
        path.write_text(f'{{"ts": "{old}"}}\nbukan json\n{{"ts": "{new}"}}\n', encoding="utf-8")

        assert MeteringLog(path).read_since(NOW - timedelta(hours=1)) == [{"ts": new}]
        assert MeteringLog(tmp_path / "tidak_ada.jsonl").read_since(NOW) == []


# ASST-10a: model configuration
class TestLoadModels:
    @staticmethod
    def settings(**keys) -> Settings:
        return Settings(_env_file=None, AI_API_KEY="k" * 40, **keys)

    @pytest.fixture(autouse=True)
    def tanpa_kunci_dari_shell(self, monkeypatch):
        for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "GROQ_API_KEY"):
            monkeypatch.delenv(name, raising=False)

    def test_urutan_dan_account_id(self):
        models = load_models(self.settings(
            CLOUDFLARE_ACCOUNT_ID="akun1", CLOUDFLARE_API_TOKEN="cf-rahasia", GROQ_API_KEY="groq-rahasia"))

        assert [m.model for m in models] == [
            "@cf/google/gemma-4-26b-a4b-it", "qwen/qwen3.8-27b", "@cf/zai-org/glm-4.7-flash"]
        assert "accounts/akun1/ai/v1" in models[0].base_url
        assert "rahasia" not in repr(models)

    def test_flag_tools_dibaca_dari_berkas(self):
        models = load_models(self.settings(
            CLOUDFLARE_ACCOUNT_ID="akun1", CLOUDFLARE_API_TOKEN="cf", GROQ_API_KEY="g"))

        assert {m.model: m.tools for m in models} == {
            "@cf/google/gemma-4-26b-a4b-it": True, "qwen/qwen3.8-27b": False, "@cf/zai-org/glm-4.7-flash": False}

    def test_tanpa_flag_tools_default_false(self, tmp_path):
        path = tmp_path / "models.json"
        path.write_text(json.dumps({"models": [
            {"provider": "groq", "model": "a", "base_url": "http://x/v1"},
            {"provider": "groq", "model": "b", "base_url": "http://x/v1", "tools": True},
        ]}), encoding="utf-8")

        models = load_models(self.settings(GROQ_API_KEY="g"), path)

        assert [(m.model, m.tools) for m in models] == [("a", False), ("b", True)]
        assert fake_model().tools is False

    def test_penyedia_tanpa_kunci_dilewati(self):
        models = load_models(self.settings(GROQ_API_KEY="g", CLOUDFLARE_API_TOKEN=""))

        assert [m.provider for m in models] == ["groq"]

    def test_tanpa_kunci_daftar_kosong(self):
        assert load_models(self.settings()) == []


# ASST-10b: buckets
class Clock:
    """A clock the test moves by hand."""

    def __init__(self, start):
        self.value = start

    def __call__(self):
        return self.value


class TestTokenBucket:
    def test_penuh_lalu_habis(self):
        bucket = TokenBucket(2, 60, Clock(0.0))

        assert [bucket.try_take(1), bucket.try_take(1), bucket.try_take(1)] == [True, True, False]

    def test_terisi_seiring_waktu(self):
        clock = Clock(100.0)
        bucket = TokenBucket(60, 60, clock)
        bucket.try_take(60)
        clock.value += 30

        assert (bucket.try_take(30), bucket.try_take(1)) == (True, False)

    def test_tidak_melebihi_kapasitas(self):
        clock = Clock(0.0)
        bucket = TokenBucket(10, 60, clock)
        clock.value += 600

        assert (bucket.try_take(10), bucket.try_take(1)) == (True, False)

    def test_gagal_tidak_mengurangi(self):
        bucket = TokenBucket(10, 60, Clock(0.0))

        assert (bucket.try_take(11), bucket.try_take(10)) == (False, True)

    def test_give_back(self):
        bucket = TokenBucket(10, 60, Clock(0.0))
        bucket.try_take(10)
        bucket.give_back(4)

        assert (bucket.try_take(4), bucket.try_take(1)) == (True, False)

    def test_give_back_dibatasi_kapasitas(self):
        bucket = TokenBucket(10, 60, Clock(0.0))
        bucket.give_back(100)

        assert (bucket.try_take(10), bucket.try_take(1)) == (True, False)

    def test_give_back_negatif_jadi_utang(self):
        clock = Clock(0.0)
        bucket = TokenBucket(10, 60, clock)
        bucket.give_back(-15)

        assert bucket.try_take(1) is False
        clock.value += 60
        assert (bucket.try_take(5), bucket.try_take(1)) == (True, False)


class TestDailyCounter:
    def test_batas(self):
        counter = DailyCounter(2, 0, Clock(NOW))

        assert [counter.try_take(), counter.try_take(), counter.try_take()] == [True, True, False]

    def test_hari_baru_mulai_lagi(self):
        clock = Clock(NOW)
        counter = DailyCounter(1, 0, clock)

        assert (counter.try_take(), counter.try_take()) == (True, False)
        clock.value = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
        assert counter.try_take() is True

    def test_hari_mengikuti_jam_reset(self):
        clock = Clock(datetime(2026, 12, 5, 8, 0, tzinfo=UTC))
        counter = DailyCounter(1, 7, clock)
        counter.try_take()
        clock.value = datetime(2026, 12, 6, 6, 59, tzinfo=UTC)

        assert counter.try_take() is False
        clock.value = datetime(2026, 12, 6, 7, 0, tzinfo=UTC)
        assert counter.try_take() is True

    def test_ditutup_sampai_hari_berikutnya(self):
        clock = Clock(NOW)
        counter = DailyCounter(5, 0, clock)
        counter.close_until_reset()

        assert counter.try_take() is False
        clock.value = NOW + timedelta(days=1)
        assert counter.try_take() is True

    def test_ditutup_pada_hari_yang_baru_mulai(self):
        clock = Clock(NOW)
        counter = DailyCounter(5, 0, clock)
        clock.value = NOW + timedelta(days=1)
        counter.close_until_reset()

        assert counter.try_take() is False

    def test_mengambil_jumlah_sekaligus(self):
        counter = DailyCounter(100, 0, Clock(NOW))

        assert [counter.try_take(60), counter.try_take(60), counter.try_take(40)] == [True, False, True]
        assert counter.try_take() is False

    def test_gagal_mengambil_tidak_memakai_apa_apa(self):
        counter = DailyCounter(100, 0, Clock(NOW))

        assert counter.try_take(101) is False
        assert counter.try_take(100) is True

    def test_give_back_jumlah_dan_tidak_di_bawah_nol(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        counter.try_take(70)
        counter.give_back(50)

        assert counter.try_take(80) is True
        counter.give_back(500)
        assert counter.try_take(100) is True

    def test_add_used_negatif_mengurangi_pemakaian(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        counter.add_used(90)
        counter.add_used(-30)

        assert (counter.try_take(40), counter.try_take(1)) == (True, False)

    def test_add_used_melebihi_batas_menutup_sisa(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        counter.add_used(130)

        assert counter.try_take() is False


class TestRetryWait:
    @pytest.mark.parametrize(("result", "remaining_s", "expected"), [
        (ChatResult(Outcome.OK, "x", 1, 1, 200, None, 5), 4.0, None),
        (failure(Outcome.BAD_REQUEST, 5, 401), 4.0, None),
        (failure(Outcome.INVALID_RESPONSE, 5, 200), 4.0, None),
        (failure(Outcome.RATE_LIMITED, 5, 429, retry_after_s=1.0), 4.0, 1.0),
        (failure(Outcome.RATE_LIMITED, 5, 429, retry_after_s=0.0), 4.0, 0.0),
        (failure(Outcome.RATE_LIMITED, 5, 429, retry_after_s=7.0), 4.0, None),
        (failure(Outcome.PROVIDER_ERROR, 5, 503), 4.0, 0.5),
        (failure(Outcome.TIMEOUT, 5), 2.0, 0.5),
        (failure(Outcome.TIMEOUT, 5), 1.9, None),
    ])
    def test_retry_wait(self, result, remaining_s, expected):
        assert retry_wait(result, remaining_s) == expected


# ASST-10b: gate behaviour
def empty_log(tmp_path) -> None:
    """An existing, empty metering log, so the gate does not assume spent quota."""
    path = tmp_path / "llm" / "metering.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def recording(response=None):
    """A handler that keeps the model name of every request and answers with `response`."""
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["model"])
        return response(request) if response else ok_handler(request)

    return handler, seen


async def replies(gate: Gate, count: int, feature: str = "lain", timeout_s: float = 4.0) -> list[bool]:
    return [
        await gate.generate(feature, "PESAN-SISTEM", "PESAN-PENGGUNA", 120, timeout_s) is not None
        for _ in range(count)
    ]


class TestEmber:
    @pytest.mark.asyncio
    async def test_ember_rpm_kosong_tanpa_memanggil_penyedia(self, tmp_path):
        handler, seen = recording()
        gate = make_gate(handler, tmp_path, models=[fake_model(limits={"rpm": 1})], clock=Clock(0.0))

        assert await replies(gate, 2) == [True, False]
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_ember_tpm_kosong_tanpa_memanggil_penyedia(self, tmp_path):
        handler, seen = recording()
        gate = make_gate(handler, tmp_path, models=[fake_model(limits={"tpm": 100})], clock=Clock(0.0))

        assert await replies(gate, 1) == [False]
        assert seen == []

    @pytest.mark.asyncio
    async def test_ember_dikoreksi_dengan_usage_asli(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path, models=[fake_model(limits={"tpm": 200})], clock=Clock(0.0))

        assert await replies(gate, 2) == [True, True]

    @pytest.mark.asyncio
    async def test_gagal_memesan_tidak_memakai_ember_lain(self, tmp_path):
        models = [fake_model(limits={"rpm": 1, "tpm": 150})]
        gate = make_gate(ok_handler, tmp_path, models=models, clock=Clock(0.0))

        assert await gate.generate("lain", "s", "u", 200, 4.0) is None
        assert await gate.generate("lain", "s", "u", 20, 4.0) is not None

    @pytest.mark.asyncio
    async def test_ember_rpd_kosong_tanpa_memanggil_penyedia(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording()
        gate = make_gate(handler, tmp_path, models=[fake_model(limits={"rpd": 2})])

        assert await replies(gate, 3) == [True, True, False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_jatah_per_fitur(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(ok_handler, tmp_path, models=[fake_model(limits={"rpd": 10})])

        assert await replies(gate, 5, feature="assistant") == [True] * 4 + [False]
        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_rpd_diisi_ulang_pada_pergantian_hari_penyedia(self, tmp_path):
        empty_log(tmp_path)
        day = Clock(NOW)
        gate = make_gate(ok_handler, tmp_path, models=[fake_model(limits={"rpd": 1})], now=day)

        assert await replies(gate, 2) == [True, False]
        day.value = datetime(2026, 12, 5, 17, 30, tzinfo=UTC)  # past midnight WIB, same provider day
        assert await replies(gate, 1) == [False]
        day.value = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
        assert await replies(gate, 1) == [True]


class TestRetry:
    @staticmethod
    def sequence(*responses):
        pending = list(responses)
        return recording(lambda request: pending.pop(0) if pending else ok_handler(request))

    @pytest.mark.asyncio
    async def test_429_dengan_retry_after_dan_tenggat_cukup(self, tmp_path):
        waits = []

        async def sleep(seconds):
            waits.append(seconds)

        handler, seen = self.sequence(httpx.Response(429, headers={"retry-after": "1"}, json={}))
        gate = make_gate(handler, tmp_path, clock=Clock(0.0), sleep=sleep)

        assert await replies(gate, 1) == [True]
        assert (len(seen), waits) == (2, [1.0])

    @pytest.mark.asyncio
    async def test_429_dengan_tenggat_tidak_cukup(self, tmp_path):
        handler, seen = self.sequence(httpx.Response(429, headers={"retry-after": "30"}, json={}))

        assert await replies(make_gate(handler, tmp_path), 1) == [False]
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_hanya_sekali_diulang(self, tmp_path):
        handler, seen = recording(lambda request: httpx.Response(500, json={}))

        assert await replies(make_gate(handler, tmp_path, clock=Clock(0.0)), 1) == [False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_tenggat_pendek_tidak_diulang(self, tmp_path):
        handler, seen = recording(lambda request: httpx.Response(500, json={}))
        gate = make_gate(handler, tmp_path, clock=Clock(0.0))

        assert await replies(gate, 1, timeout_s=1.0) == [False]
        assert len(seen) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [400, 401, 403])
    async def test_galat_4xx_lain_tidak_diulang(self, tmp_path, status):
        handler, seen = recording(lambda request: httpx.Response(status, json={}))

        assert await replies(make_gate(handler, tmp_path), 1) == [False]
        assert len(seen) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("response", [
        httpx.Response(429, json={"errors": [{"code": 3036, "message": "Account limited"}]}),
        httpx.Response(429, headers={"x-ratelimit-remaining-requests": "0", "retry-after": "1"}, json={}),
    ])
    async def test_429_kuota_harian_menutup_ember_rpd(self, tmp_path, response):
        empty_log(tmp_path)
        handler, seen = recording(lambda request: response)
        gate = make_gate(handler, tmp_path, models=[fake_model(limits={"rpd": 100})], clock=Clock(0.0))

        assert await replies(gate, 2) == [False, False]
        assert len(seen) == 1


TWO_MODELS = [fake_model(model="m1"), fake_model(model="m2")]


def only(failing: str, status: int = 400):
    """Fails requests for the model `failing` and answers every other model."""

    def respond(request):
        if json.loads(request.content)["model"] == failing:
            return httpx.Response(status, json={})
        return ok_handler(request)

    return recording(respond)


class TestModelCadangan:
    @pytest.mark.asyncio
    async def test_model_utama_gagal_pindah_ke_cadangan(self, tmp_path):
        handler, seen = only("m1")
        reply = await ask(make_gate(handler, tmp_path, models=TWO_MODELS))

        assert (reply.model, seen) == ("m2", ["m1", "m2"])

    @pytest.mark.asyncio
    async def test_urutan_tetap_bukan_round_robin(self, tmp_path):
        handler, seen = recording()
        await replies(make_gate(handler, tmp_path, models=TWO_MODELS), 3)

        assert seen == ["m1", "m1", "m1"]

    @pytest.mark.asyncio
    async def test_semua_model_gagal_mengembalikan_none(self, tmp_path):
        handler, seen = recording(lambda request: httpx.Response(400, json={}))

        assert await ask(make_gate(handler, tmp_path, models=TWO_MODELS)) is None
        assert seen == ["m1", "m2"]

    @pytest.mark.asyncio
    async def test_kuota_model_utama_habis_pindah_ke_cadangan(self, tmp_path):
        handler, seen = recording()
        models = [fake_model(model="m1", limits={"rpm": 1}), fake_model(model="m2")]
        await replies(make_gate(handler, tmp_path, models=models, clock=Clock(0.0)), 2)

        assert seen == ["m1", "m2"]


class TestSemaphore:
    @pytest.mark.asyncio
    async def test_maksimal_tiga_panggilan_bersamaan(self, tmp_path):
        running, peak = 0, 0

        async def handler(request):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.02)
            running -= 1
            return ok_handler(request)

        gate = make_gate(handler, tmp_path)
        results = await asyncio.gather(*(ask(gate) for _ in range(5)))

        assert peak == 3
        assert all(results)


LIMITED = [fake_model(limits={"rpd": 10})]  # the assistant share is 4


class TestRestart:
    @staticmethod
    def write_log(tmp_path, today: int, yesterday: int = 0) -> None:
        empty_log(tmp_path)
        line = {"provider": "cloudflare", "model": "@cf/uji/model-1", "feature": "assistant"}
        stamps = [NOW] * today + [NOW - timedelta(days=1)] * yesterday
        text = "".join(json.dumps({**line, "ts": stamp.isoformat()}) + "\n" for stamp in stamps)
        (tmp_path / "llm" / "metering.jsonl").write_text(text, encoding="utf-8")

    @pytest.mark.asyncio
    async def test_rpd_dibangun_ulang_dari_log_metering(self, tmp_path):
        self.write_log(tmp_path, today=3, yesterday=5)
        gate = make_gate(ok_handler, tmp_path, models=LIMITED)

        assert await replies(gate, 2, feature="assistant") == [True, False]

    @pytest.mark.asyncio
    async def test_restart_berulang_tidak_mengembalikan_kuota(self, tmp_path):
        self.write_log(tmp_path, today=3)
        make_gate(ok_handler, tmp_path, models=LIMITED)
        gate = make_gate(ok_handler, tmp_path, models=LIMITED)

        assert await replies(gate, 2, feature="assistant") == [True, False]

    @pytest.mark.asyncio
    async def test_tanpa_log_mulai_dari_empat_puluh_persen(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path, models=LIMITED)

        assert await replies(gate, 4, feature="assistant") == [True, True, True, False]


ESTIMATE = estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120)  # what `ask` and `replies` reserve


def with_usage(tokens_in: int, tokens_out: int):
    """A provider handler that reports this token usage."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = completion("JAWABAN-MODEL")
        body["usage"] = {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}
        return httpx.Response(200, json=body)

    return handler


def tpd_model(limit: int | None, **override) -> ModelConfig:
    return fake_model(limits={"tpd": limit}, **override)


class TestTpd:
    @pytest.mark.asyncio
    async def test_perkiraan_melebihi_sisa_tpd_tanpa_memanggil_penyedia(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording()
        gate = make_gate(handler, tmp_path, models=[tpd_model(ESTIMATE - 1)])

        assert await replies(gate, 1) == [False]
        assert seen == []

    @pytest.mark.asyncio
    async def test_tpd_habis_setelah_dipakai_tanpa_memanggil_penyedia(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(with_usage(60, 40))
        gate = make_gate(handler, tmp_path, models=[tpd_model(250)])

        assert await replies(gate, 3) == [True, True, False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_tpd_diisi_ulang_pada_pergantian_hari_penyedia(self, tmp_path):
        empty_log(tmp_path)
        day = Clock(NOW)
        gate = make_gate(with_usage(60, 40), tmp_path, models=[tpd_model(150)], now=day)

        assert await replies(gate, 2) == [True, False]
        day.value = datetime(2026, 12, 5, 17, 30, tzinfo=UTC)  # past midnight WIB, same provider day
        assert await replies(gate, 1) == [False]
        day.value = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_tpd_dibangun_ulang_dari_log_metering(self, tmp_path):
        empty_log(tmp_path)
        model = tpd_model(500)
        other = {"provider": model.provider, "model": "@cf/uji/model-lain"}
        today, yesterday = NOW.isoformat(), (NOW - timedelta(days=1)).isoformat()
        rows = [
            {"provider": model.provider, "model": model.model, "ts": today, "tokens_in": 100, "tokens_out": 50},
            {"provider": model.provider, "model": model.model, "ts": today, "tokens_in": 100, "tokens_out": 50},
            {"provider": model.provider, "model": model.model, "ts": today, "tokens_in": None, "tokens_out": None},
            {"provider": model.provider, "model": model.model, "ts": yesterday, "tokens_in": 500, "tokens_out": 500},
            {**other, "ts": today, "tokens_in": 1000, "tokens_out": 1000},
        ]
        text = "".join(json.dumps(row) + "\n" for row in rows)
        (tmp_path / "llm" / "metering.jsonl").write_text(text, encoding="utf-8")
        handler, seen = recording(with_usage(60, 40))
        gate = make_gate(handler, tmp_path, models=[model])

        assert await replies(gate, 2) == [True, False]  # 300 from the log, 400 after the first call
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_tanpa_tpd_tidak_dibatasi_walau_log_hilang(self, tmp_path):
        handler, seen = recording(with_usage(5000, 5000))
        gate = make_gate(handler, tmp_path, models=[tpd_model(None)])

        assert await replies(gate, 20) == [True] * 20
        assert len(seen) == 20

    @pytest.mark.asyncio
    async def test_tpd_dikoreksi_dengan_usage_asli(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(ok_handler, tmp_path, models=[tpd_model(300)])  # usage is 13 per call

        assert await replies(gate, 5) == [True] * 5

    @pytest.mark.asyncio
    async def test_usage_melebihi_perkiraan_menambah_pemakaian_tpd(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(with_usage(60, 40))
        gate = make_gate(handler, tmp_path, models=[tpd_model(150)])
        # a small reservation (11 tokens) for a call that really uses 100
        results = [await gate.generate("lain", "s", "u", 10, 4.0) is not None for _ in range(3)]

        assert results == [True, True, False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_usage_nol_mempertahankan_perkiraan_tpd(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(lambda request: httpx.Response(200, json=completion(usage=False)))
        gate = make_gate(handler, tmp_path, models=[tpd_model(300)])

        assert await replies(gate, 3) == [True, True, False]  # 128 reserved per call
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_tanpa_log_tpd_dianggap_terpakai_empat_puluh_persen(self, tmp_path):
        handler, seen = recording(lambda request: httpx.Response(200, json=completion(usage=False)))
        gate = make_gate(handler, tmp_path, models=[tpd_model(1000)])

        assert await replies(gate, 5) == [True, True, True, True, False]  # 400 assumed, 128 per call
        assert len(seen) == 4

    @pytest.mark.asyncio
    async def test_429_harian_menutup_tpd_sampai_hari_berikutnya(self, tmp_path):
        empty_log(tmp_path)
        day = Clock(NOW)
        pending = [httpx.Response(429, headers={"x-ratelimit-remaining-requests": "0"}, json={})]
        handler, seen = recording(lambda request: pending.pop(0) if pending else ok_handler(request))
        gate = make_gate(handler, tmp_path, models=[tpd_model(100_000)], now=day)

        assert await replies(gate, 3) == [False, False, False]
        assert len(seen) == 1
        day.value = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_tpd_menolak_mengembalikan_ember_lain(self, tmp_path):
        empty_log(tmp_path)
        models = [fake_model(limits={"rpm": 1, "tpd": 100})]
        gate = make_gate(ok_handler, tmp_path, models=models, clock=Clock(0.0))

        assert await gate.generate("lain", "s", "u", 200, 4.0) is None  # refused by the daily tokens
        assert await gate.generate("lain", "s", "u", 20, 4.0) is not None  # the one rpm call is still there


class TestTpdClaim:
    def test_mengambil_lalu_menolak_bila_sisa_kurang(self):
        take, _ = tpd_claim(DailyCounter(100, 0, Clock(NOW)), 60)

        assert (take(), take()) == (True, False)

    def test_undo_mengembalikan_pesanan(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        take, undo = tpd_claim(counter, 60)
        take()
        undo()

        assert counter.try_take(100) is True

    def test_gagal_mengambil_tidak_memakai_apa_apa(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        take, _ = tpd_claim(counter, 150)

        assert take() is False
        assert counter.try_take(100) is True

    def test_pas_sisa_diterima(self):
        take, _ = tpd_claim(DailyCounter(100, 0, Clock(NOW)), 100)

        assert take() is True

    def test_counter_tertutup_menolak(self):
        counter = DailyCounter(100, 0, Clock(NOW))
        counter.close_until_reset()
        take, _ = tpd_claim(counter, 1)

        assert take() is False


class TestSettleTpd:
    @pytest.mark.parametrize(("result", "used"), [
        (ChatResult(Outcome.OK, "x", 60, 40, 200, None, 5), 100),  # less than reserved: gives back
        (ChatResult(Outcome.OK, "x", 10, 3, 200, None, 5), 13),
        (ChatResult(Outcome.OK, "x", 800, 700, 200, None, 5), 1500),  # more than reserved: charges
        (ChatResult(Outcome.OK, "x", 128, 0, 200, None, 5), 128),  # exactly as reserved
        (ChatResult(Outcome.OK, "x", 0, 0, 200, None, 5), 128),  # no usage: the estimate stays
        (failure(Outcome.PROVIDER_ERROR, 5, 503), 128),
    ])
    def test_pemakaian_diganti_usage_asli(self, result, used):
        counter = DailyCounter(2000, 0, Clock(NOW))
        counter.try_take(128)
        settle_tpd(counter, 128, result)

        assert counter.try_take(2000 - used) is True
        assert counter.try_take(1) is False

    def test_usage_hanya_token_keluar_tetap_dihitung(self):
        counter = DailyCounter(2000, 0, Clock(NOW))
        counter.try_take(128)
        settle_tpd(counter, 128, ChatResult(Outcome.OK, "x", 0, 40, 200, None, 5))

        assert counter.try_take(2000 - 40) is True
        assert counter.try_take(1) is False


class TestTokensUsed:
    MODEL = fake_model()

    def row(self, tokens_in, tokens_out, **override) -> dict:
        values = {"provider": self.MODEL.provider, "model": self.MODEL.model,
                  "tokens_in": tokens_in, "tokens_out": tokens_out}
        return {**values, **override}

    def test_menjumlah_masuk_dan_keluar(self):
        rows = [self.row(100, 50), self.row(10, 3)]

        assert tokens_used(rows, self.MODEL) == 163

    def test_tanpa_baris_nol(self):
        assert tokens_used([], self.MODEL) == 0

    def test_field_null_atau_hilang_dianggap_nol(self):
        rows = [self.row(None, None), self.row(7, None), self.row(None, 5),
                {"provider": self.MODEL.provider, "model": self.MODEL.model}]

        assert tokens_used(rows, self.MODEL) == 12

    def test_usage_nol(self):
        assert tokens_used([self.row(0, 0), self.row(0, 0)], self.MODEL) == 0

    def test_baris_model_lain_diabaikan(self):
        rows = [
            self.row(100, 50),
            self.row(900, 900, model="@cf/uji/model-lain"),
            self.row(900, 900, provider="groq"),
            {"tokens_in": 900, "tokens_out": 900},
        ]

        assert tokens_used(rows, self.MODEL) == 150
