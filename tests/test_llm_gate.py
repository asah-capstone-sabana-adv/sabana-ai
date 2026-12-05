"""Tests for the shared LLM gate (`app/llm/`, ASST-10).

The gate implements `LlmGate` from `app/schemas/assistant_internal.py`: it returns an
`LlmReply` on success and None whenever the call is skipped or fails. Design: section 4.3
of `docs/assistant/agentic_ai_brainstorm.md`.

The provider is replaced with `httpx.MockTransport` and the clock with a fixed time, so the
tests need no network and no API key. ASST-10a covers response parsing, the basic call,
metering, and model loading; ASST-10b adds buckets, retry, fallback models, concurrency,
and the restart rules, whose tests stay skipped until then.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from loguru import logger

from app.config import Settings
from app.llm.client import ChatClient, ChatResult, Outcome, failure, parse_response
from app.llm.config import ModelConfig, load_models
from app.llm.gate import Gate
from app.llm.metering import MeteringLog
from app.request_context import request_id_var

NOW = datetime(2026, 12, 5, 3, 0, tzinfo=UTC)
API_KEY = "kunci-rahasia-uji-123"
LOG_KEYS = {"ts", "request_id", "feature", "provider", "model", "outcome", "status_code",
            "latency_ms", "tokens_in", "tokens_out"}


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


def make_gate(handler, tmp_path, models=None) -> Gate:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    metering = MeteringLog(tmp_path / "llm" / "metering.jsonl", now=lambda: NOW)
    return Gate([fake_model()] if models is None else models, ChatClient(http), metering, now=lambda: NOW)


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

    def test_penyedia_tanpa_kunci_dilewati(self):
        models = load_models(self.settings(GROQ_API_KEY="g", CLOUDFLARE_API_TOKEN=""))

        assert [m.provider for m in models] == ["groq"]

    def test_tanpa_kunci_daftar_kosong(self):
        assert load_models(self.settings()) == []


# ASST-10b: buckets
@pytest.mark.skip(reason="ASST-10b: quota buckets not implemented yet")
class TestEmber:
    def test_ember_rpm_kosong_tanpa_memanggil_penyedia(self):
        """RPM bucket empty: None, and the provider receives no request."""

    def test_ember_tpm_kosong_tanpa_memanggil_penyedia(self):
        """Estimated tokens exceed the TPM bucket: None, and the provider receives no request."""

    def test_ember_rpd_kosong_tanpa_memanggil_penyedia(self):
        """RPD bucket empty: None, and the provider receives no request."""

    def test_ember_dikoreksi_dengan_usage_asli(self):
        """After a call, the token estimate is replaced by the provider `usage` numbers."""

    def test_jatah_per_fitur(self):
        """The assistant feature cannot use more than its share (40% to start) of the daily quota."""

    def test_rpd_diisi_ulang_pada_pergantian_hari_penyedia(self):
        """RPD refills at the provider day boundary (Cloudflare: 00:00 UTC), not at midnight WIB."""


# ASST-10b: retry
@pytest.mark.skip(reason="ASST-10b: retry not implemented yet")
class TestRetry:
    def test_429_dengan_retry_after_dan_tenggat_cukup(self):
        """429 with `Retry-After` shorter than the remaining deadline: one retry, then the reply."""

    def test_429_dengan_tenggat_tidak_cukup(self):
        """429 with `Retry-After` longer than the remaining deadline: None, no retry."""

    def test_429_kuota_harian_menutup_ember_rpd(self):
        """429 that names the daily quota: RPD bucket closed until the provider day boundary."""

    def test_galat_4xx_lain_tidak_diulang(self):
        """400, 401, 403: None, no retry."""


# ASST-10b: fallback models
@pytest.mark.skip(reason="ASST-10b: fallback models not implemented yet")
class TestModelCadangan:
    def test_model_utama_gagal_pindah_ke_cadangan(self):
        """The main model fails: the next model in the configured order is tried within the deadline."""

    def test_urutan_tetap_bukan_round_robin(self):
        """Successful calls always go to the main model first."""

    def test_semua_model_gagal_mengembalikan_none(self):
        """Every configured model fails: None."""


# ASST-10b: concurrency
@pytest.mark.skip(reason="ASST-10b: concurrency limit not implemented yet")
class TestSemaphore:
    def test_maksimal_tiga_panggilan_bersamaan(self):
        """Four concurrent calls: at most three reach the provider at the same time."""


# ASST-10b: restart
@pytest.mark.skip(reason="ASST-10b: restart rules not implemented yet")
class TestRestart:
    def test_rpd_dibangun_ulang_dari_log_metering(self):
        """On start, used RPD is the sum of metering lines from the same provider day."""

    def test_restart_berulang_tidak_mengembalikan_kuota(self):
        """Restarting several times on the same provider day keeps the same used count."""

    def test_tanpa_log_mulai_dari_empat_puluh_persen(self):
        """No metering log on start: 40% of the daily share is treated as already used."""
