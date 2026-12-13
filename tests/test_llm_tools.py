"""Tests for tool calling through the LLM gate (`generate_with_tools`, `complete_with_tools`).

Same setup as `tests/test_llm_gate.py`: the provider is an `httpx.MockTransport`, so the tests
need no network and no API key.
"""

import json

import httpx
import pytest

from app.llm.client import ChatClient, parse_response, parse_tool_calls
from app.llm.quota import estimate_tokens
from app.schemas.assistant_internal import LlmToolCall, LlmToolReply
from tests.fakes import FakeGate, text_reply, tool_reply
from tests.test_llm_gate import (
    Clock,
    completion,
    empty_log,
    fake_model,
    log_lines,
    make_gate,
    ok_handler,
    recording,
)

TOOLS = [
    {"type": "function", "function": {
        "name": "cari_stok", "description": "Stok siap sewa.",
        "parameters": {"type": "object", "properties": {"alat": {"type": "array", "items": {"type": "string"}}}},
    }},
    {"type": "function", "function": {
        "name": "rekap_harian", "description": "Rekap satu hari.",
        "parameters": {"type": "object", "properties": {"fokus": {"type": "string"}}},
    }},
]


def call(name: str, arguments) -> dict:
    """A `tool_calls` entry as providers send it; `arguments` is a JSON string."""
    text = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {"id": "call_1", "type": "function", "function": {"name": name, "arguments": text}}


def tool_completion(*calls: dict, content=None, usage=True) -> dict:
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = list(calls)
    body = {"choices": [{"message": message, "finish_reason": "tool_calls" if calls else "stop"}]}
    if usage:
        body["usage"] = {"prompt_tokens": 40, "completion_tokens": 7}
    return body


def tool_handler(*calls: dict, content=None):
    return lambda request: httpx.Response(200, json=tool_completion(*calls, content=content))


TWO_TOOLS_MODELS = [fake_model(model="m1", tools=True), fake_model(model="m2", tools=True)]


def tools_gate(handler, tmp_path, models=None, **options):
    """A gate whose default model is allowed to take tool calls (`tools=True`)."""
    return make_gate(handler, tmp_path, models=[fake_model(tools=True)] if models is None else models, **options)


async def ask_tools(gate, tools=TOOLS, feature="assistant", timeout_s: float = 4.0):
    return await gate.generate_with_tools(feature, "PESAN-SISTEM", "PESAN-PENGGUNA", tools, 120, timeout_s)


class TestRequestBody:
    @pytest.mark.asyncio
    async def test_body_memuat_tools_dan_tool_choice(self, tmp_path):
        seen = []

        def handler(request):
            seen.append(request)
            return tool_handler(call("cari_stok", {"alat": ["sb"]}))(request)

        await ask_tools(tools_gate(handler, tmp_path))
        body = json.loads(seen[0].content)

        assert body["tools"] == TOOLS
        assert body["tool_choice"] == "auto"
        assert (body["temperature"], body["max_tokens"]) == (0, 120)
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert seen[0].headers["authorization"].startswith("Bearer ")
        assert str(seen[0].url) == "http://llm.test/v1/chat/completions"

    @pytest.mark.asyncio
    async def test_generate_biasa_tanpa_tools(self, tmp_path):
        seen = []

        def handler(request):
            seen.append(json.loads(request.content))
            return ok_handler(request)

        reply = await make_gate(handler, tmp_path).generate("assistant", "s", "u", 120, 4.0)

        assert reply.text == "JAWABAN-MODEL"
        assert "tools" not in seen[0] and "tool_choice" not in seen[0]
        assert not isinstance(reply, LlmToolReply)


class TestParseToolCalls:
    def test_satu_panggilan(self):
        result = parse_response(
            httpx.Response(200, json=tool_completion(call("cari_stok", {"alat": ["sb", "carrier"]}))), 9, with_tools=True)

        assert result.outcome == "ok"
        assert result.tool_calls == (LlmToolCall(name="cari_stok", arguments={"alat": ["sb", "carrier"]}),)
        assert result.text == ""
        assert (result.tokens_in, result.tokens_out) == (40, 7)

    def test_dua_panggilan_urutan_dipertahankan(self):
        body = tool_completion(call("cari_stok", {"alat": ["tenda"]}), call("rekap_harian", {"fokus": "terlambat"}))
        result = parse_response(httpx.Response(200, json=body), 9, with_tools=True)

        assert [c.name for c in result.tool_calls] == ["cari_stok", "rekap_harian"]
        assert result.tool_calls[1].arguments == {"fokus": "terlambat"}

    def test_nol_panggilan_dengan_teks_valid(self):
        body = tool_completion(content="  Tidak ada tool yang cocok.  ")
        result = parse_response(httpx.Response(200, json=body), 9, with_tools=True)

        assert (result.outcome, result.text, result.tool_calls) == ("ok", "Tidak ada tool yang cocok.", ())

    def test_tool_calls_list_kosong_dengan_teks_valid(self):
        body = tool_completion(content="Halo.")
        body["choices"][0]["message"]["tool_calls"] = []
        result = parse_response(httpx.Response(200, json=body), 9, with_tools=True)

        assert (result.outcome, result.tool_calls) == ("ok", ())

    def test_argumen_kosong_objek_kosong_valid(self):
        result = parse_response(httpx.Response(200, json=tool_completion(call("rekap_harian", "{}"))), 9, with_tools=True)

        assert result.tool_calls == (LlmToolCall(name="rekap_harian", arguments={}),)

    def test_argumen_sudah_berupa_objek_diterima(self):
        body = tool_completion(call("cari_stok", {}))
        body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = {"alat": ["sb"]}
        result = parse_response(httpx.Response(200, json=body), 9, with_tools=True)

        assert result.tool_calls[0].arguments == {"alat": ["sb"]}

    @pytest.mark.parametrize("arguments", ["{bukan json", "", "[1, 2]", '"teks"', "null", "3"])
    def test_argumen_bukan_objek_json_invalid_token_dihitung(self, arguments):
        body = tool_completion(call("cari_stok", arguments))
        result = parse_response(httpx.Response(200, json=body), 9, with_tools=True)

        assert (result.outcome, result.text, result.tool_calls) == ("invalid_response", None, ())
        assert (result.tokens_in, result.tokens_out) == (40, 7)

    def test_satu_panggilan_rusak_menggagalkan_seluruh_balasan(self):
        body = tool_completion(call("cari_stok", {"alat": ["sb"]}), call("rekap_harian", "{rusak"))

        assert parse_response(httpx.Response(200, json=body), 9, with_tools=True).outcome == "invalid_response"

    @pytest.mark.parametrize("entry", [{"function": {"arguments": "{}"}}, {"function": {"name": " ", "arguments": "{}"}},
                                       {"id": "x"}, "bukan objek"])
    def test_panggilan_tanpa_nama_atau_bentuk_salah_invalid(self, entry):
        body = tool_completion()
        body["choices"][0]["message"]["tool_calls"] = [entry]

        assert parse_response(httpx.Response(200, json=body), 9, with_tools=True).outcome == "invalid_response"

    @pytest.mark.parametrize("content", [None, "", "   "])
    def test_tanpa_teks_dan_tanpa_panggilan_invalid(self, content):
        result = parse_response(httpx.Response(200, json=tool_completion(content=content)), 9, with_tools=True)

        assert (result.outcome, result.text) == ("invalid_response", None)
        assert (result.tokens_in, result.tokens_out) == (40, 7)

    def test_tanpa_with_tools_balasan_tool_tetap_invalid(self):
        result = parse_response(httpx.Response(200, json=tool_completion(call("cari_stok", {}))), 9)

        assert result.outcome == "invalid_response"

    def test_parse_tool_calls_none(self):
        assert parse_tool_calls(None) == ()
        assert parse_tool_calls([]) == ()


class TestGenerateWithTools:
    @pytest.mark.asyncio
    async def test_dua_panggilan_menjadi_llm_tool_reply(self, tmp_path):
        handler = tool_handler(call("cari_stok", {"alat": ["tenda"]}), call("rekap_harian", {"fokus": "terlambat"}))
        reply = await ask_tools(tools_gate(handler, tmp_path))

        assert isinstance(reply, LlmToolReply)
        assert [(c.name, c.arguments) for c in reply.tool_calls] == [
            ("cari_stok", {"alat": ["tenda"]}), ("rekap_harian", {"fokus": "terlambat"})]
        assert (reply.model, reply.tokens_in, reply.tokens_out) == ("@cf/uji/model-1", 40, 7)

    @pytest.mark.asyncio
    async def test_nol_panggilan_dikembalikan_bukan_none(self, tmp_path):
        reply = await ask_tools(tools_gate(tool_handler(content="Cuaca di luar jangkauan."), tmp_path))

        assert reply is not None
        assert (reply.tool_calls, reply.text) == ([], "Cuaca di luar jangkauan.")

    @pytest.mark.asyncio
    async def test_argumen_rusak_pindah_ke_model_cadangan(self, tmp_path):
        seen = []

        def handler(request):
            model = json.loads(request.content)["model"]
            seen.append(model)
            if model == "m1":
                return httpx.Response(200, json=tool_completion(call("cari_stok", "{rusak")))
            return httpx.Response(200, json=tool_completion(call("cari_stok", {"alat": ["sb"]})))

        reply = await ask_tools(tools_gate(handler, tmp_path, models=TWO_TOOLS_MODELS))

        assert reply.model == "m2"
        assert reply.tool_calls == [LlmToolCall(name="cari_stok", arguments={"alat": ["sb"]})]
        assert seen == ["m1", "m2"]  # an invalid reply is not retried on the same model

    @pytest.mark.asyncio
    async def test_model_utama_galat_pindah_ke_cadangan(self, tmp_path):
        handler, seen = recording(lambda request: (
            httpx.Response(400, json={}) if json.loads(request.content)["model"] == "m1"
            else tool_handler(call("cari_stok", {}))(request)))

        reply = await ask_tools(tools_gate(handler, tmp_path, models=TWO_TOOLS_MODELS))

        assert (reply.model, seen) == ("m2", ["m1", "m2"])

    @pytest.mark.asyncio
    async def test_semua_gagal_mengembalikan_none(self, tmp_path):
        gate = tools_gate(lambda r: httpx.Response(500, json={}), tmp_path)

        assert await ask_tools(gate) is None

    @pytest.mark.asyncio
    async def test_tanpa_waktu_tidak_memanggil(self, tmp_path):
        handler, seen = recording()

        assert await ask_tools(tools_gate(handler, tmp_path), timeout_s=0.0) is None
        assert seen == []

    @pytest.mark.asyncio
    async def test_metering_mencatat_fitur_dan_tanpa_isi_panggilan(self, tmp_path):
        handler = tool_handler(call("cari_stok", {"alat": ["RAHASIA-ARGUMEN"]}))
        await ask_tools(tools_gate(handler, tmp_path))
        lines = log_lines(tmp_path)

        assert len(lines) == 1
        assert (lines[0]["feature"], lines[0]["outcome"]) == ("assistant", "ok")
        assert (lines[0]["tokens_in"], lines[0]["tokens_out"]) == (40, 7)
        assert "RAHASIA-ARGUMEN" not in json.dumps(lines)


def tool_models_only(seen: list[str], failing: tuple[str, ...] = ()):
    """A handler that records the model of each request, fails those in `failing`, answers the rest."""

    def handler(request):
        model = json.loads(request.content)["model"]
        seen.append(model)
        if model in failing:
            return httpx.Response(400, json={})
        return tool_handler(call("cari_stok", {"alat": ["sb"]}))(request)

    return handler


MIXED_MODELS = [fake_model(model="qwen"), fake_model(model="gemma", tools=True), fake_model(model="glm")]


def only_ok(working: str):
    """Records every request's model; only the model `working` answers, the others fail."""
    handler, seen = recording(lambda request: (
        ok_handler(request) if json.loads(request.content)["model"] == working else httpx.Response(400, json={})))
    return handler, seen


class TestOnlyToolsModels:
    @pytest.mark.asyncio
    async def test_model_tanpa_flag_tools_dilewati(self, tmp_path):
        seen = []
        reply = await ask_tools(make_gate(tool_models_only(seen), tmp_path, models=MIXED_MODELS))

        assert (reply.model, seen) == ("gemma", ["gemma"])

    @pytest.mark.asyncio
    async def test_model_tools_dicoba_sesuai_urutan(self, tmp_path):
        seen = []
        models = [fake_model(model="a", tools=True), fake_model(model="x"), fake_model(model="b", tools=True)]
        reply = await ask_tools(make_gate(tool_models_only(seen, failing=("a",)), tmp_path, models=models))

        assert (reply.model, seen) == ("b", ["a", "b"])

    @pytest.mark.asyncio
    async def test_satu_model_tools_gagal_mengembalikan_none_tanpa_cadangan(self, tmp_path):
        seen = []
        gate = make_gate(tool_models_only(seen, failing=("gemma",)), tmp_path, models=MIXED_MODELS)

        assert await ask_tools(gate) is None
        assert seen == ["gemma"]  # qwen and glm accept requests but are never called

    @pytest.mark.asyncio
    async def test_tanpa_model_tools_tidak_memanggil_apa_pun(self, tmp_path):
        seen = []
        models = [fake_model(model="qwen"), fake_model(model="glm")]

        assert await ask_tools(make_gate(tool_models_only(seen), tmp_path, models=models)) is None
        assert seen == []
        assert not (tmp_path / "llm" / "metering.jsonl").exists()

    @pytest.mark.asyncio
    async def test_generate_tetap_memakai_semua_model(self, tmp_path):
        handler, seen = only_ok("glm")

        reply = await make_gate(handler, tmp_path, models=MIXED_MODELS).generate("assistant", "s", "u", 120, 4.0)

        assert (reply.model, seen) == ("glm", ["qwen", "gemma", "glm"])


class TestQuotaWithTools:
    def test_estimasi_memuat_ukuran_tools(self):
        base = estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120)
        with_tools = estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120, TOOLS)

        assert with_tools > base
        assert estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120, None) == base
        assert estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120, []) == base

    @pytest.mark.asyncio
    async def test_tpm_dipesan_sebesar_estimasi_dengan_tools(self, tmp_path):
        plain = estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120)
        assert estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120, TOOLS) > plain
        handler, seen = recording(tool_handler(call("cari_stok", {})))
        # room for the plain estimate but not for the one with the tools schema
        gate = tools_gate(handler, tmp_path, models=[fake_model(tools=True, limits={"tpm": plain})], clock=Clock(0.0))

        assert await ask_tools(gate) is None
        assert seen == []

    @pytest.mark.asyncio
    async def test_tpd_dipesan_sebesar_estimasi_dengan_tools(self, tmp_path):
        empty_log(tmp_path)
        full = estimate_tokens("PESAN-SISTEM", "PESAN-PENGGUNA", 120, TOOLS)
        handler, seen = recording(tool_handler(call("cari_stok", {})))

        too_small = tools_gate(handler, tmp_path, models=[fake_model(tools=True, limits={"tpd": full - 1})])
        assert await ask_tools(too_small) is None
        assert seen == []

        enough = tools_gate(handler, tmp_path, models=[fake_model(tools=True, limits={"tpd": full})])
        assert await ask_tools(enough) is not None

    @pytest.mark.asyncio
    async def test_jatah_harian_per_fitur_dipakai(self, tmp_path):
        empty_log(tmp_path)
        gate = tools_gate(tool_handler(call("cari_stok", {})), tmp_path, models=[fake_model(tools=True, limits={"rpd": 10})])
        results = [await ask_tools(gate, feature="assistant") is not None for _ in range(5)]

        assert results == [True] * 4 + [False]  # assistant may use 40% of 10 calls a day
        assert await ask_tools(gate, feature="extraction") is not None


class TestToolGenerationRecord:
    @pytest.mark.asyncio
    async def test_generation_memuat_nama_tool_tanpa_skema_dan_argumen(self, monkeypatch):
        recorded = {}

        class Observation:
            def update(self, **fields):
                recorded["update"] = fields

        class Context:
            def __enter__(self):
                return Observation()

            def __exit__(self, *exc):
                return False

        class Tracer:
            def generation(self, name, **fields):
                recorded["start"] = fields
                return Context()

            def describe_text(self, key, text):
                return {f"{key}_chars": len(text)}

        monkeypatch.setattr("app.llm.client.get_tracer", lambda: Tracer())
        http = httpx.AsyncClient(transport=httpx.MockTransport(tool_handler(call("cari_stok", {"alat": ["RAHASIA"]}))))
        result = await ChatClient(http).complete_with_tools(fake_model(), "s", "u", TOOLS, 100, 4.0)

        assert result.outcome == "ok"
        assert recorded["start"]["input"]["tools"] == ["cari_stok", "rekap_harian"]
        assert recorded["update"]["output"]["tool_calls"] == ["cari_stok"]
        assert "RAHASIA" not in json.dumps(recorded, default=str)
        assert "Stok siap sewa" not in json.dumps(recorded, default=str)


class TestGenerateUnchanged:
    @pytest.mark.asyncio
    async def test_generate_tetap_mengembalikan_llm_reply_biasa(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path)
        reply = await gate.generate("assistant", "PESAN-SISTEM", "PESAN-PENGGUNA", 120, 4.0)

        assert (reply.text, reply.model, reply.tokens_in, reply.tokens_out) == ("JAWABAN-MODEL", "@cf/uji/model-1", 10, 3)

    @pytest.mark.asyncio
    async def test_generate_menolak_balasan_tanpa_teks_meski_ada_tool_calls(self, tmp_path):
        gate = make_gate(tool_handler(call("cari_stok", {})), tmp_path)

        assert await gate.generate("assistant", "s", "u", 120, 4.0) is None

    @pytest.mark.asyncio
    async def test_generate_teks_kosong_tetap_none(self, tmp_path):
        gate = make_gate(lambda r: httpx.Response(200, json=completion("")), tmp_path)

        assert await gate.generate("assistant", "s", "u", 120, 4.0) is None

    def test_estimate_tokens_tanpa_tools_tidak_berubah(self):
        assert estimate_tokens("ab", "cd", 10) == 2 + 10  # ceil(4 / 3.5) + 10


class TestFakeGate:
    @pytest.mark.asyncio
    async def test_skrip_dipakai_berurutan_dan_panggilan_dicatat(self):
        gate = FakeGate(tool_reply(("cari_stok", {"alat": ["sb"]})), text_reply("Halo."), None)

        first = await gate.generate_with_tools("assistant", "s", "u", TOOLS, 300, 2.0)
        second = await gate.generate("assistant", "s2", "u2", 120, 3.0)
        third = await gate.generate_with_tools("assistant", "s3", "u3", TOOLS, 300, 2.0)
        fourth = await gate.generate("assistant", "s4", "u4", 120, 3.0)

        assert first.tool_calls == [LlmToolCall(name="cari_stok", arguments={"alat": ["sb"]})]
        assert second.text == "Halo."
        assert (third, fourth) == (None, None)
        assert [c["method"] for c in gate.calls] == ["generate_with_tools", "generate", "generate_with_tools", "generate"]
        assert gate.calls[0]["tools"] == TOOLS and gate.calls[0]["feature"] == "assistant"
        assert gate.calls[1]["tools"] is None

    @pytest.mark.asyncio
    async def test_balasan_teks_untuk_tools_menjadi_tool_reply_kosong(self):
        reply = await FakeGate(text_reply("Tidak ada tool.")).generate_with_tools("assistant", "s", "u", TOOLS, 300, 2.0)

        assert isinstance(reply, LlmToolReply)
        assert (reply.tool_calls, reply.text) == ([], "Tidak ada tool.")

    @pytest.mark.asyncio
    async def test_exception_di_skrip_dilempar(self):
        with pytest.raises(RuntimeError):
            await FakeGate(RuntimeError("gagal")).generate_with_tools("assistant", "s", "u", TOOLS, 300, 2.0)
