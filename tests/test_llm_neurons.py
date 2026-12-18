"""Tests for the daily neuron quota of the Cloudflare models: reserve before a call, settle with
the real usage after, shared by the models of one group, per feature, restored from the metering log.

Same setup as `tests/test_llm_gate.py`: the provider is an `httpx.MockTransport`, so the tests
need no network and no API key.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import Settings
from app.llm.buckets import DailyCounter
from app.llm.client import ChatResult, Outcome, failure, parse_response, settled_neurons
from app.llm.config import ModelConfig, load_models
from app.llm.quota import (
    estimate_neurons,
    estimate_prompt_tokens,
    row_neurons,
    settle_npd,
)
from tests.test_llm_gate import (
    NOW,
    Clock,
    completion,
    empty_log,
    fake_model,
    log_lines,
    make_gate,
    ok_handler,
    recording,
    replies,
)

# 1 neuron per input token and 5 per output token, so every figure below is easy to follow.
RATES = {"neurons_per_m_in": 1_000_000, "neurons_per_m_out": 5_000_000}
PROMPT_TOKENS = estimate_prompt_tokens("PESAN-SISTEM", "PESAN-PENGGUNA")  # 8
RESERVED = PROMPT_TOKENS + 5 * 120  # neurons that `replies` and `ask` reserve: 608


def npd_model(limit: int | None, model: str = "@cf/uji/model-1", **override) -> ModelConfig:
    limits = {"npd": limit, "npd_group": "cloudflare", **RATES}
    return fake_model(model=model, limits=limits, **override)


def without_usage(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=completion(usage=False))


def with_neurons(neurons: float, tokens_in: int = 10, tokens_out: int = 3):
    """A provider handler that reports `usage.neurons` next to the token counts."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = completion("JAWABAN-MODEL")
        body["usage"] = {"prompt_tokens": tokens_in, "completion_tokens": tokens_out, "neurons": neurons}
        return httpx.Response(200, json=body)

    return handler


def result(tokens_in=0, tokens_out=0, neurons=None) -> ChatResult:
    return ChatResult(Outcome.OK, "x", tokens_in, tokens_out, 200, None, 5, neurons=neurons)


class TestNeuronCost:
    def test_harga_per_juta_token(self):
        model = fake_model(limits={"neurons_per_m_in": 9091, "neurons_per_m_out": 27273})

        assert model.neuron_cost(1_000_000, 0) == 9091
        assert model.neuron_cost(0, 1_000_000) == 27273
        assert model.neuron_cost(1000, 500) == pytest.approx(9.091 + 13.6365)

    def test_tanpa_tarif_nol(self):
        model = fake_model(limits={"rpm": 30})

        assert (model.bills_neurons, model.neuron_cost(5000, 5000)) == (False, 0)
        assert fake_model(limits=RATES).bills_neurons is True

    def test_perkiraan_dibulatkan_ke_atas(self):
        model = fake_model(limits={"neurons_per_m_in": 9091, "neurons_per_m_out": 27273})

        assert estimate_neurons(model, 1000, 500) == 23  # 22.73
        assert estimate_neurons(fake_model(limits={"rpm": 30}), 1000, 500) == 0

    def test_perkiraan_memuat_skema_tools(self):
        tools = [{"type": "function", "function": {"name": "cari_stok", "description": "x" * 400}}]
        plain = estimate_prompt_tokens("s", "u")
        with_tools = estimate_prompt_tokens("s", "u", tools)

        assert estimate_neurons(npd_model(100), with_tools, 10) > estimate_neurons(npd_model(100), plain, 10)


class TestPemakaianBerkas:
    def test_tarif_cloudflare_dan_groq_dari_models_json(self):
        settings = Settings(_env_file=None, AI_API_KEY="k" * 40, CLOUDFLARE_ACCOUNT_ID="akun1",
                            CLOUDFLARE_API_TOKEN="cf", GROQ_API_KEY="g")
        models = {m.model: m.limits for m in load_models(settings)}

        assert models["@cf/google/gemma-4-26b-a4b-it"] == {
            "rpm": None, "tpm": None, "npd": 10000, "npd_group": "cloudflare",
            "neurons_per_m_in": 9091, "neurons_per_m_out": 27273}
        assert models["@cf/zai-org/glm-4.7-flash"] == {
            "rpm": None, "tpm": None, "npd": 10000, "npd_group": "cloudflare",
            "neurons_per_m_in": 5500, "neurons_per_m_out": 36400}
        assert models["qwen/qwen3.8-27b"] == {"rpm": 30, "tpm": 8000, "rpd": 1000, "tpd": 200000}


class TestParseNeurons:
    def test_neurons_dibaca_dari_usage(self):
        body = {**completion(), "usage": {"prompt_tokens": 10, "completion_tokens": 3, "neurons": 12.75}}

        assert parse_response(httpx.Response(200, json=body), 5).neurons == 12.75

    @pytest.mark.parametrize("usage", [
        {"prompt_tokens": 10, "completion_tokens": 3},
        {"prompt_tokens": 10, "neurons": None},
        {"neurons": "banyak"},
        {"neurons": True},
    ])
    def test_tanpa_neurons_yang_valid_none(self, usage):
        body = {**completion(), "usage": usage}

        assert parse_response(httpx.Response(200, json=body), 5).neurons is None

    def test_tanpa_usage_none(self):
        assert parse_response(httpx.Response(200, json=completion(usage=False)), 5).neurons is None

    def test_balasan_invalid_tetap_membawa_neurons(self):
        body = {**completion(""), "usage": {"prompt_tokens": 10, "completion_tokens": 3, "neurons": 4.5}}
        parsed = parse_response(httpx.Response(200, json=body), 5)

        assert (parsed.outcome, parsed.neurons) == (Outcome.INVALID_RESPONSE, 4.5)


class TestSettledNeurons:
    MODEL = npd_model(1000)

    def test_usage_neurons_didahulukan(self):
        assert settled_neurons(self.MODEL, result(10, 3, neurons=7.5)) == 7.5

    def test_tanpa_usage_neurons_dihitung_dari_token(self):
        assert settled_neurons(self.MODEL, result(10, 3)) == 25  # 10 + 3 * 5

    def test_hanya_token_keluar(self):
        assert settled_neurons(self.MODEL, result(0, 40)) == 200

    def test_tanpa_usage_none(self):
        assert settled_neurons(self.MODEL, result()) is None
        assert settled_neurons(self.MODEL, failure(Outcome.TIMEOUT, 5)) is None

    def test_model_tanpa_tarif_none_walau_ada_token(self):
        assert settled_neurons(fake_model(limits={"rpm": 30}), result(10, 3)) is None


class TestSettleNpd:
    @pytest.mark.parametrize(("outcome", "used"), [
        (result(10, 3, neurons=100.5), 100.5),  # usage.neurons wins over the token count
        (result(10, 3), 25),  # priced from the tokens
        (result(800, 700), 4300),  # more than reserved: charges
        (result(10, 3, neurons=608), 608),  # exactly as reserved
        (result(), 608),  # no usage: the estimate stays
        (failure(Outcome.PROVIDER_ERROR, 5, 503), 608),
    ])
    def test_pemakaian_diganti_usage_asli(self, outcome, used):
        counter = DailyCounter(10_000, 0, Clock(NOW))
        counter.try_take(608)
        settle_npd(counter, 608, npd_model(10_000), outcome)

        assert counter.try_take(10_000 - used) is True
        assert counter.try_take(1) is False

    def test_model_tanpa_tarif_mempertahankan_perkiraan(self):
        counter = DailyCounter(1000, 0, Clock(NOW))
        counter.try_take(300)
        settle_npd(counter, 300, fake_model(limits={"rpm": 30}), result(10, 3))

        assert counter.try_take(700) is True
        assert counter.try_take(1) is False


class TestRowNeurons:
    MODEL = npd_model(1000)

    def test_field_neurons_dipakai(self):
        assert row_neurons({"neurons": 12.5, "tokens_in": 999, "tokens_out": 999}, self.MODEL) == 12.5

    @pytest.mark.parametrize("row", [
        {"tokens_in": 10, "tokens_out": 3},  # a line from before the field existed
        {"tokens_in": 10, "tokens_out": 3, "neurons": None},
        {"tokens_in": 10, "tokens_out": 3, "neurons": "x"},
    ])
    def test_tanpa_neurons_dihitung_dari_token(self, row):
        assert row_neurons(row, self.MODEL) == 25

    def test_tanpa_neurons_dan_token_nol(self):
        assert row_neurons({"tokens_in": None, "tokens_out": None}, self.MODEL) == 0
        assert row_neurons({}, self.MODEL) == 0


class TestNpdGerbang:
    @pytest.mark.asyncio
    async def test_perkiraan_melebihi_sisa_neuron_tanpa_memanggil_penyedia(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording()
        gate = make_gate(handler, tmp_path, models=[npd_model(RESERVED - 1)])

        assert await replies(gate, 1) == [False]
        assert seen == []

    @pytest.mark.asyncio
    async def test_perkiraan_pas_sisa_diterima(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(ok_handler, tmp_path, models=[npd_model(RESERVED)])

        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_neuron_habis_setelah_dipakai_tanpa_memanggil_penyedia(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(with_neurons(500))
        gate = make_gate(handler, tmp_path, models=[npd_model(1200)])

        assert await replies(gate, 3) == [True, True, False]  # 500 used, 1108 reserved, then 1608 > 1200
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_usage_neurons_menggantikan_perkiraan(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(with_neurons(100.5), tmp_path, models=[npd_model(1000)])

        # 100.5 used per call, not 608 reserved: four calls leave 402 used and room for the next reservation
        assert await replies(gate, 4) == [True] * 4

    @pytest.mark.asyncio
    async def test_tanpa_usage_neurons_dihitung_dari_token(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(ok_handler, tmp_path, models=[npd_model(800)])  # usage 10/3 is 25 neurons

        assert await replies(gate, 5) == [True] * 5

    @pytest.mark.asyncio
    async def test_tanpa_usage_perkiraan_tetap_dipesan(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(without_usage)
        gate = make_gate(handler, tmp_path, models=[npd_model(1300)])

        assert await replies(gate, 3) == [True, True, False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_usage_melebihi_perkiraan_menambah_pemakaian(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(with_neurons(900))
        gate = make_gate(handler, tmp_path, models=[npd_model(1500)])
        # a small reservation (1 + 5 * 10 = 51 neurons) for a call that really uses 900
        results = [await gate.generate("lain", "s", "u", 10, 4.0) is not None for _ in range(3)]

        assert results == [True, True, False]
        assert len(seen) == 2

    @pytest.mark.asyncio
    async def test_dua_model_cloudflare_berbagi_satu_anggaran(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(lambda request: (
            httpx.Response(400, json={}) if json.loads(request.content)["model"] == "m1" else ok_handler(request)))
        gate = make_gate(handler, tmp_path, models=[npd_model(1300, "m1"), npd_model(1300, "m2")])

        # m1 fails and keeps its 608 reserved, m2 reserves 608 and settles at 25: 633 of 1300 used
        assert await replies(gate, 1) == [True]
        # m1 reserves 608 again (1241); there is no room left for m2's 608
        assert await replies(gate, 1) == [False]
        assert seen == ["m1", "m2", "m1"]

    @pytest.mark.asyncio
    async def test_model_dengan_grup_berbeda_tidak_berbagi(self, tmp_path):
        empty_log(tmp_path)
        other = fake_model(model="m2", limits={"npd": 1000, "npd_group": "lain", **RATES})
        handler, seen = recording(lambda request: (
            httpx.Response(400, json={}) if json.loads(request.content)["model"] == "m1" else ok_handler(request)))
        gate = make_gate(handler, tmp_path, models=[npd_model(700, "m1"), other])

        assert await replies(gate, 2) == [True, True]  # m1 holds 608 of its own 700; m2 has its own 1000
        assert seen == ["m1", "m2", "m2"]

    @pytest.mark.asyncio
    async def test_jatah_per_fitur(self, tmp_path):
        empty_log(tmp_path)
        gate = make_gate(without_usage, tmp_path, models=[npd_model(10_000)])  # assistant share: 4000

        assert await replies(gate, 7, feature="assistant") == [True] * 6 + [False]
        assert await replies(gate, 1, feature="lain") == [True]  # only the group's 10000 applies

    @pytest.mark.asyncio
    async def test_jatah_fitur_dibagi_antar_model_grup(self, tmp_path):
        empty_log(tmp_path)
        handler, seen = recording(without_usage)
        gate = make_gate(handler, tmp_path, models=[npd_model(2000, "m1"), npd_model(2000, "m2")])

        # the extraction share is 800: 608 fit once, the second reservation fails on m1 and on m2
        assert await replies(gate, 2, feature="extraction") == [True, False]
        assert seen == ["m1"]

    @pytest.mark.asyncio
    async def test_neuron_diisi_ulang_pada_pergantian_hari_penyedia(self, tmp_path):
        empty_log(tmp_path)
        day = Clock(NOW)
        gate = make_gate(without_usage, tmp_path, models=[npd_model(1000)], now=day)

        assert await replies(gate, 2) == [True, False]
        day.value = datetime(2026, 12, 5, 17, 30, tzinfo=UTC)  # past midnight WIB, same provider day
        assert await replies(gate, 1) == [False]
        day.value = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_429_harian_cloudflare_menutup_grup_sampai_hari_berikutnya(self, tmp_path):
        empty_log(tmp_path)
        day = Clock(NOW)
        pending = [httpx.Response(429, json={"errors": [{"code": 3036, "message": "daily free allocation"}]})]
        handler, seen = recording(lambda request: pending.pop(0) if pending else ok_handler(request))
        gate = make_gate(handler, tmp_path, models=[npd_model(100_000)], now=day)

        assert await replies(gate, 3) == [False, False, False]
        assert len(seen) == 1
        day.value = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
        assert await replies(gate, 1) == [True]

    @pytest.mark.asyncio
    async def test_neuron_menolak_mengembalikan_ember_lain(self, tmp_path):
        empty_log(tmp_path)
        model = fake_model(limits={"rpm": 1, "npd": 300, "npd_group": "cloudflare", **RATES})
        gate = make_gate(ok_handler, tmp_path, models=[model], clock=Clock(0.0))

        assert await gate.generate("lain", "s", "u", 200, 4.0) is None  # 1001 neurons > 300
        assert await gate.generate("lain", "s", "u", 20, 4.0) is not None  # the one rpm call is still there

    @pytest.mark.asyncio
    async def test_model_tanpa_npd_tidak_dibatasi_walau_log_hilang(self, tmp_path):
        handler, seen = recording(with_neurons(5000))
        gate = make_gate(handler, tmp_path, models=[fake_model(limits={"rpm": None, "tpm": None})])

        assert await replies(gate, 20) == [True] * 20
        assert len(seen) == 20

    @pytest.mark.asyncio
    async def test_groq_tanpa_tarif_tidak_terpengaruh(self, tmp_path):
        empty_log(tmp_path)
        groq = fake_model(provider="groq", model="qwen/uji", limits={"rpm": 100, "tpm": 100_000, "rpd": 1000,
                                                                      "tpd": 200_000})
        gate = make_gate(with_neurons(5000), tmp_path, models=[groq], clock=Clock(0.0))

        assert await replies(gate, 10) == [True] * 10
        assert log_lines(tmp_path)[0]["tokens_in"] == 10


class TestRestoreNpd:
    MODEL = npd_model(2500)
    OTHER = npd_model(2500, "@cf/uji/model-2")

    def write_log(self, tmp_path, rows: list[dict]) -> None:
        empty_log(tmp_path)
        text = "".join(json.dumps(row) + "\n" for row in rows)
        (tmp_path / "llm" / "metering.jsonl").write_text(text, encoding="utf-8")

    def rows(self) -> list[dict]:
        today = NOW.isoformat()
        yesterday = (NOW - timedelta(days=1)).isoformat()
        cloudflare = {"provider": "cloudflare", "ts": today}
        return [
            {**cloudflare, "model": self.MODEL.model, "feature": "assistant", "neurons": 1000.0,
             "tokens_in": 1, "tokens_out": 1},
            # a line from before `neurons` existed: priced from its tokens, 100 + 50 * 5
            {**cloudflare, "model": self.MODEL.model, "feature": "assistant", "tokens_in": 100, "tokens_out": 50},
            {**cloudflare, "model": self.OTHER.model, "feature": "extraction", "neurons": 500.0},
            {**cloudflare, "model": self.MODEL.model, "feature": "assistant", "neurons": None,
             "tokens_in": None, "tokens_out": None},
            {**cloudflare, "model": self.MODEL.model, "feature": "assistant", "ts": yesterday, "neurons": 9000.0},
            {"provider": "groq", "model": "qwen/uji", "feature": "assistant", "ts": today,
             "tokens_in": 900, "tokens_out": 900},
            {"provider": "cloudflare", "model": "@cf/tidak/dikenal", "feature": "assistant", "ts": today,
             "neurons": 9000.0},
        ]

    @pytest.mark.asyncio
    async def test_neuron_dibangun_ulang_dari_log_metering(self, tmp_path):
        self.write_log(tmp_path, self.rows())  # 1000 + 350 + 500 = 1850 used today, 650 left
        handler, seen = recording(without_usage)
        gate = make_gate(handler, tmp_path, models=[self.MODEL, self.OTHER])

        # 1 prompt token + 5 per reply token: 651 neurons do not fit, 646 do
        assert await gate.generate("lain", "s", "u", 130, 4.0) is None
        assert seen == []
        assert await gate.generate("lain", "s", "u", 129, 4.0) is not None

    @pytest.mark.asyncio
    async def test_jatah_fitur_dibangun_ulang_dari_log(self, tmp_path):
        self.write_log(tmp_path, self.rows())  # assistant used 1350 of its 1000, extraction 500
        handler, seen = recording(without_usage)
        gate = make_gate(handler, tmp_path, models=[self.MODEL, self.OTHER])

        assert await gate.generate("assistant", "s", "u", 20, 4.0) is None
        assert await gate.generate("extraction", "s", "u", 20, 4.0) is not None
        assert len(seen) == 1

    @pytest.mark.asyncio
    async def test_restart_berulang_tidak_mengembalikan_kuota(self, tmp_path):
        self.write_log(tmp_path, self.rows())
        make_gate(ok_handler, tmp_path, models=[self.MODEL, self.OTHER])
        gate = make_gate(ok_handler, tmp_path, models=[self.MODEL, self.OTHER])

        assert await gate.generate("lain", "s", "u", 130, 4.0) is None

    @pytest.mark.asyncio
    async def test_tanpa_log_empat_puluh_persen_terpakai(self, tmp_path):
        handler, seen = recording(without_usage)
        gate = make_gate(handler, tmp_path, models=[npd_model(10_000)])

        # 4000 of the group and 1600 of the assistant share assumed spent, 608 reserved per call
        assert await replies(gate, 4, feature="assistant") == [True, True, True, False]
        assert len(seen) == 3

    @pytest.mark.asyncio
    async def test_tanpa_npd_log_hilang_tidak_diasumsikan_terpakai(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path, models=[fake_model(limits={"rpm": None})])

        assert await replies(gate, 3) == [True] * 3


class TestMeteringNeurons:
    @pytest.mark.asyncio
    async def test_usage_neurons_dicatat(self, tmp_path):
        gate = make_gate(with_neurons(12.75), tmp_path, models=[npd_model(10_000)])
        await replies(gate, 1)

        assert log_lines(tmp_path)[0]["neurons"] == 12.75

    @pytest.mark.asyncio
    async def test_tanpa_usage_neurons_dicatat_dari_token(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path, models=[npd_model(10_000)])
        await replies(gate, 1)

        assert log_lines(tmp_path)[0]["neurons"] == 25

    @pytest.mark.asyncio
    async def test_penyedia_tanpa_tarif_mencatat_null(self, tmp_path):
        gate = make_gate(ok_handler, tmp_path, models=[fake_model(provider="groq", limits={"rpm": 30})])
        await replies(gate, 1)

        assert log_lines(tmp_path)[0]["neurons"] is None

    @pytest.mark.asyncio
    async def test_panggilan_tanpa_usage_mencatat_null(self, tmp_path):
        gate = make_gate(without_usage, tmp_path, models=[npd_model(10_000)])
        await replies(gate, 1)

        assert log_lines(tmp_path)[0]["neurons"] is None
