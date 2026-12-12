"""
LLM untuk chat bebas di ekstraksi pesanan (POST-09).

Gerbang LLM diganti `FakeGate` yang mencatat setiap panggilan, jadi tes tidak memakai jaringan
atau kunci API. Ranker diganti `FixedRanker` (skor tetap per nama barang) kecuali di tes endpoint,
yang memakai ranker sungguhan.
"""

import asyncio
import json
import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.matching.ranker import Ranker, get_ranker
from app.request_context import request_id_var
from app.routers.extract import get_extraction_gate
from app.schemas.assistant_internal import LlmReply
from app.schemas.extract import (
    DraftWarning,
    ExtractOrderRequest,
    ExtractOrderResponse,
    ItemFlag,
)
from app.services import extract_llm, extractor
from app.services.extract_llm import (
    LlmItem,
    build_prompt,
    items_in_chat,
    mask_phone,
    parse_llm_draft,
    sane_pickup,
    sane_return,
)
from app.services.extractor import extract_draft

TODAY = date(2026, 12, 9)
MODEL = "@cf/uji/model-1"
PHONE = "089876543210"

CATALOG = [
    {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Alat Tidur"},
    {"item_id": "LMP-02", "name": "Senter Kepala Headlamp (Exclude Baterai)", "category": "Penerangan"},
]
FREE_CHAT = (
    "Halo mas, mau sewa tenda dome kapasitas 4 orang x1 buat besok. "
    f"Sama SB 2 biji sama sepatu ya atas nama Siti Rahma {PHONE}."
)
LLM_JSON = {
    "customer_name": "Siti Rahma",
    "pickup_date": "2026-12-10",
    "return_date": "2026-12-12",
    "duration_days": 2,
    "items": [
        {"raw_name": "tenda dome kapasitas 4 orang", "quantity": 1},
        {"raw_name": "SB", "quantity": 2},
        {"raw_name": "sepatu", "quantity": None},
    ],
}
SCORES = {
    "tenda dome kapasitas 4 orang": [("TND-04", 0.95), ("TDR-01", 0.02)],
    "SB": [("TDR-01", 0.62), ("TND-04", 0.05)],
    "sepatu": [("LMP-02", 0.05)],
}


class FakeGate:
    """Gerbang tiruan: membalas `reply` (teks, dict, None, atau exception) dan mencatat panggilannya."""

    def __init__(self, reply: object = None, delay_s: float = 0.0):
        self.reply = reply
        self.delay_s = delay_s
        self.calls: list[dict] = []

    async def generate(self, feature, system, user, max_tokens, timeout_s):
        self.calls.append({
            "feature": feature, "system": system, "user": user, "max_tokens": max_tokens,
            "timeout_s": timeout_s, "request_id": request_id_var.get(),
        })
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if isinstance(self.reply, Exception):
            raise self.reply
        if self.reply is None:
            return None
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return LlmReply(text=text, model=MODEL, tokens_in=100, tokens_out=50)


def fixed_ranker(scores: dict[str, list[tuple[str, float]]]) -> Ranker:
    class FixedRanker(Ranker):
        def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
            return scores.get(raw_name, [])

    return FixedRanker(model=None, t_auto=0.90, t_review=0.30, top_k=10, version="test")


def request(chat_text: str, today: str | None = "2026-12-09") -> ExtractOrderRequest:
    return ExtractOrderRequest.model_validate(
        {"chat_text": chat_text, "today": today, "catalog_version": "2026-12-09T00:00:00Z", "catalog": CATALOG}
    )


def run(chat_text: str, gate: FakeGate | None, scores: dict | None = None):
    ranker = fixed_ranker(SCORES if scores is None else scores)
    return asyncio.run(extract_draft(request(chat_text), ranker, gate))


# ---------- mask_phone ----------
@pytest.mark.parametrize(
    "phone",
    ["081234567890", "0812-3456-7890", "0812 3456 7890", "0812.3456.7890", "+6281234567890",
     "+62 812 3456 7890", "+62-812-3456-7890", "6281234567890", "08123456789012"],
)
def test_nomor_telepon_disamarkan(phone):
    assert mask_phone(f"atas nama Rani {phone} ya") == "atas nama Rani [telepon] ya"


@pytest.mark.parametrize(
    "text",
    ["tenda x2 sampai 1 Desember", "ambil 08-12-2026 10.00", "ambil 08/12/2026 jam 10", "sewa 3 hari, SB 2 biji, uk 40"],
)
def test_teks_biasa_tidak_disamarkan(text):
    assert mask_phone(text) == text


def test_beberapa_nomor_disamarkan_semua():
    assert mask_phone("0812-3456-7890 atau 0877 1234 5678") == "[telepon] atau [telepon]"


# ---------- parse_llm_draft ----------
def valid_json(**changes) -> str:
    return json.dumps({**LLM_JSON, **changes})


def test_json_valid_dibaca():
    draft = parse_llm_draft(valid_json())

    assert draft is not None
    assert draft.customer_name == "Siti Rahma"
    assert draft.pickup_date == date(2026, 12, 10)
    assert draft.duration_days == 2
    assert [(i.raw_name, i.quantity) for i in draft.items] == [
        ("tenda dome kapasitas 4 orang", 1), ("SB", 2), ("sepatu", None)
    ]


@pytest.mark.parametrize(
    "wrap",
    [
        "```json\n{}\n```",
        "```\n{}\n```",
        "Berikut hasilnya:\n```json\n{}\n```\nSemoga membantu.",
        "{}\nCatatan: tanggal dihitung dari hari ini",
    ],
)
def test_pembungkus_kode_dan_teks_luar_dibuang(wrap):
    draft = parse_llm_draft(wrap.replace("{}", valid_json()))

    assert draft is not None and len(draft.items) == 3


def test_nama_kosong_menjadi_none():
    assert parse_llm_draft(valid_json(customer_name="  ")).customer_name is None


def test_asal_dibaca_dan_asal_kosong_menjadi_none():
    assert parse_llm_draft(valid_json(customer_city="Klaten")).customer_city == "Klaten"
    assert parse_llm_draft(valid_json(customer_city="  ")).customer_city is None
    assert parse_llm_draft(valid_json()).customer_city is None  # kunci boleh tidak ada


def test_asal_terlalu_panjang_ditolak():
    assert parse_llm_draft(valid_json(customer_city="x" * 61)) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "tidak ada json di sini",
        "[1, 2, 3]",
        '{"customer_name": "Siti", "items": [',  # terpotong
        '{"customer_name": "Siti"}',  # tanpa items
        "{}",
    ],
)
def test_keluaran_rusak_ditolak(text):
    assert parse_llm_draft(text) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"items": [{"raw_name": "tenda", "quantity": 0}]},
        {"items": [{"raw_name": "tenda", "quantity": -1}]},
        {"items": [{"raw_name": "tenda", "quantity": 51}]},
        {"items": [{"raw_name": "tenda", "quantity": "2"}]},
        {"items": [{"raw_name": "tenda", "quantity": 2.5}]},
        {"items": [{"raw_name": "tenda", "quantity": True}]},
        {"items": [{"raw_name": "", "quantity": 1}]},
        {"items": [{"raw_name": "  ", "quantity": 1}]},
        {"items": [{"raw_name": "x" * 81, "quantity": 1}]},
        {"items": [{"quantity": 1}]},
        {"items": [{"raw_name": "tenda", "quantity": 1}] * 21},
        {"items": "tenda"},
        {"pickup_date": "besok"},
        {"pickup_date": 20261210},
        {"return_date": "2026-13-40"},
        {"duration_days": 0},
        {"duration_days": 61},
        {"duration_days": "3"},
        {"customer_name": 5},
    ],
)
def test_bentuk_tidak_valid_ditolak(changes):
    assert parse_llm_draft(valid_json(**changes)) is None


def test_dua_puluh_barang_masih_lolos():
    items = [{"raw_name": f"alat {n}", "quantity": 1} for n in range(20)]

    assert len(parse_llm_draft(valid_json(items=items)).items) == 20


# ---------- items_in_chat ----------
def test_barang_yang_ada_di_chat_dipertahankan_dan_karangan_dibuang():
    items = [LlmItem(raw_name="SB", quantity=2), LlmItem(raw_name="drone", quantity=1), LlmItem(raw_name="Tenda  Dome")]

    kept = items_in_chat(items, "Mau sewa tenda dome, SB 2 biji")

    assert [i.raw_name for i in kept] == ["SB", "Tenda  Dome"]


def test_barang_dicocokkan_per_kata_bukan_potongan_kata():
    assert items_in_chat([LlmItem(raw_name="sb")], "ada kasbon dulu ya") == []


def test_tanda_baca_diabaikan_saat_mencocokkan():
    assert len(items_in_chat([LlmItem(raw_name="flysheet 3x3")], "Flysheet-3x3, 2 ya!")) == 1


# ---------- tanggal ----------
def test_tanggal_ambil_wajar():
    assert sane_pickup(date(2026, 12, 9), TODAY) == (date(2026, 12, 9), False)
    assert sane_pickup(None, TODAY) == (None, False)


def test_tanggal_ambil_lampau_atau_terlalu_jauh_menjadi_none():
    assert sane_pickup(date(2026, 12, 8), TODAY) == (None, True)
    assert sane_pickup(date(2028, 1, 1), TODAY) == (None, False)


def test_tanggal_kembali_tidak_wajar_menjadi_none():
    assert sane_return(date(2026, 12, 12), date(2026, 12, 10), TODAY) == date(2026, 12, 12)
    assert sane_return(date(2026, 12, 8), None, TODAY) is None
    assert sane_return(date(2026, 12, 9), date(2026, 12, 10), TODAY) is None
    assert sane_return(date(2028, 1, 1), None, TODAY) is None


# ---------- prompt ----------
def test_prompt_memuat_tanggal_hari_ini_dan_menyamarkan_telepon():
    system, user = build_prompt(FREE_CHAT, TODAY)

    assert "2026-12-09 (Rabu)" in user
    assert PHONE not in user and PHONE not in system
    assert "[telepon]" in user


# ---------- extract_draft: kapan LLM dipanggil ----------
STORE_CHAT = (
    "CONTOH format boking lewat whatsapp\n"
    "Nama (nama sesuai nomor yg wa): Rani\n"
    "tanggal ambil dan kisaran jam ambil barang: 11-12-2026\n"
    "kirim list barang yang mau disewa:\n\n"
    "1 senter kepala 1x\n"
    "2 kaleng gas baru"
)
STORE_SCORES = {"senter kepala": [("LMP-02", 0.98)], "kaleng gas baru": [("TDR-01", 0.01)]}


def test_chat_format_toko_tidak_memanggil_llm():
    gate = FakeGate(LLM_JSON)

    result = run(STORE_CHAT, gate, STORE_SCORES)

    assert gate.calls == []
    assert result.llm_model is None
    assert [i.raw_name for i in result.draft.items] == ["senter kepala", "kaleng gas baru"]
    assert result.draft.customer_name == "Rani"
    assert result.draft.warnings == []


def test_chat_bebas_memanggil_llm_sekali_dan_barang_dicocokkan_ranker():
    gate = FakeGate(LLM_JSON)

    result = run(FREE_CHAT, gate)
    draft = result.draft

    assert len(gate.calls) == 1
    call = gate.calls[0]
    assert call["feature"] == "extraction"
    assert call["max_tokens"] == 300
    assert 0 < call["timeout_s"] <= 15.0
    assert result.llm_model == MODEL
    assert draft.customer_name == "Siti Rahma"
    assert draft.pickup_date == date(2026, 12, 10)
    assert draft.return_date == date(2026, 12, 12)
    assert draft.mentioned_duration_days == 2
    assert draft.customer_phone == PHONE  # dibaca parser dari chat asli, bukan dari LLM
    assert draft.customer_city is None
    assert draft.warnings == []

    tenda, sb, sepatu = draft.items
    assert (tenda.raw_name, tenda.item_id, tenda.quantity, tenda.needs_review) == (
        "tenda dome kapasitas 4 orang", "TND-04", 1, False
    )
    assert (sb.item_id, sb.flags) == (None, [ItemFlag.LOW_CONFIDENCE])
    assert sb.candidates[0].item_id == "TDR-01"
    assert set(sepatu.flags) == {ItemFlag.QUANTITY_MISSING, ItemFlag.ITEM_NOT_FOUND}


def test_ranker_menentukan_item_id_walau_llm_menyebut_id():
    answer = {**LLM_JSON, "items": [{"raw_name": "SB", "quantity": 2, "item_id": "MSK-11"}]}
    scores = {"SB": [("LMP-02", 0.97)]}

    draft = run(FREE_CHAT, FakeGate(answer), scores).draft

    assert [i.item_id for i in draft.items] == ["LMP-02"]


def test_katalog_tidak_ikut_ke_prompt():
    gate = FakeGate(LLM_JSON)

    run(FREE_CHAT, gate)

    prompt = gate.calls[0]["system"] + gate.calls[0]["user"]
    assert not any(item["name"] in prompt or item["item_id"] in prompt for item in CATALOG)


def test_barang_sampah_parser_diganti_hasil_llm_di_chat_bebas():
    chat = "Halo kak\n2 hari ya\nmau sewa tenda dome"
    answer = {**LLM_JSON, "items": [{"raw_name": "tenda dome", "quantity": None}]}

    result = run(chat, FakeGate(answer), {"tenda dome": [("TND-04", 0.95)]})

    assert [i.raw_name for i in result.draft.items] == ["tenda dome"]


def test_chat_berformat_toko_tanpa_barang_memanggil_llm():
    chat = "Nama: Rani\nTanggal: 11-12-2026\nmau sewa tenda dome 2"
    answer = {**LLM_JSON, "customer_name": None, "items": [{"raw_name": "tenda dome", "quantity": 2}]}
    gate = FakeGate(answer)

    result = run(chat, gate, {"tenda dome": [("TND-04", 0.95)]})

    assert len(gate.calls) == 1
    assert result.draft.customer_name == "Rani"  # nama dan tanggal parser didahulukan
    assert result.draft.pickup_date == date(2026, 12, 11)
    assert [i.item_id for i in result.draft.items] == ["TND-04"]


def test_telepon_di_chat_tidak_sampai_ke_gerbang():
    gate = FakeGate(LLM_JSON)

    run(FREE_CHAT, gate)

    sent = gate.calls[0]["system"] + gate.calls[0]["user"]
    assert PHONE not in sent and "9876543210" not in sent


def test_barang_karangan_llm_dibuang():
    answer = {**LLM_JSON, "items": [{"raw_name": "SB", "quantity": 2}, {"raw_name": "drone dji", "quantity": 1}]}

    result = run(FREE_CHAT, FakeGate(answer))

    assert [i.raw_name for i in result.draft.items] == ["SB"]
    assert result.llm_model == MODEL


def test_semua_barang_karangan_menghasilkan_items_not_extracted():
    answer = {**LLM_JSON, "items": [{"raw_name": "drone dji", "quantity": 1}]}

    result = run(FREE_CHAT, FakeGate(answer))

    assert result.draft.items == []
    assert result.llm_model == MODEL
    assert result.draft.warnings == [DraftWarning.ITEMS_NOT_EXTRACTED]


def test_keluaran_berpembungkus_kode_dibaca():
    gate = FakeGate("```json\n" + json.dumps(LLM_JSON) + "\n```")

    result = run(FREE_CHAT, gate)

    assert result.llm_model == MODEL
    assert len(result.draft.items) == 3


# ---------- rantai cadangan ----------
@pytest.mark.parametrize(
    "reply",
    ["maaf, saya tidak bisa", '{"items": [{"raw_name": "SB", "quantity": 0}]}', "```json\n{\n```"],
)
def test_json_rusak_memakai_draf_parser_dan_llm_skipped(reply):
    result = run(FREE_CHAT, FakeGate(reply))

    assert result.llm_model is None
    assert DraftWarning.LLM_SKIPPED in result.draft.warnings
    assert result.draft.pickup_date is None


def test_gerbang_none_memakai_draf_parser_dan_llm_skipped():
    gate = FakeGate(None)

    result = run(FREE_CHAT, gate)

    assert len(gate.calls) == 1
    assert result.llm_model is None
    assert result.draft.warnings == [
        DraftWarning.NAME_MISSING, DraftWarning.LLM_SKIPPED, DraftWarning.ITEMS_NOT_EXTRACTED
    ]
    assert result.draft.items == []


def test_gerbang_none_mempertahankan_barang_parser():
    chat = "Halo kak\n1 senter kepala 1x\nterima kasih"

    result = run(chat, FakeGate(None), STORE_SCORES)

    assert [i.raw_name for i in result.draft.items] == ["senter kepala"]
    assert DraftWarning.LLM_SKIPPED in result.draft.warnings
    assert DraftWarning.ITEMS_NOT_EXTRACTED not in result.draft.warnings


def test_gerbang_melempar_exception_tidak_sampai_ke_pemanggil():
    result = run(FREE_CHAT, FakeGate(RuntimeError("provider rusak")))

    assert result.llm_model is None
    assert DraftWarning.LLM_SKIPPED in result.draft.warnings


def test_gerbang_macet_dihentikan_setelah_tenggat(monkeypatch):
    monkeypatch.setattr(extractor, "DEADLINE_S", 0.05)
    monkeypatch.setattr(extract_llm, "GATE_GRACE_S", 0.0)
    gate = FakeGate(LLM_JSON, delay_s=5.0)

    result = run(FREE_CHAT, gate)

    assert result.llm_model is None
    assert DraftWarning.LLM_SKIPPED in result.draft.warnings


# ---------- kewajaran tanggal ----------
def test_tanggal_ambil_lampau_dari_llm_menjadi_none_dengan_warning():
    answer = {**LLM_JSON, "pickup_date": "2026-12-01", "return_date": "2026-12-12"}

    draft = run(FREE_CHAT, FakeGate(answer)).draft

    assert draft.pickup_date is None
    assert DraftWarning.PICKUP_DATE_PAST in draft.warnings
    assert draft.return_date == date(2026, 12, 12)


def test_tanggal_kembali_sebelum_tanggal_ambil_menjadi_none_dengan_warning():
    answer = {**LLM_JSON, "pickup_date": "2026-12-12", "return_date": "2026-12-10"}

    draft = run(FREE_CHAT, FakeGate(answer)).draft

    assert draft.pickup_date == date(2026, 12, 12)
    assert draft.return_date is None
    assert draft.warnings == [DraftWarning.DURATION_UNCLEAR]


def test_tanggal_lebih_dari_setahun_ke_depan_ditolak():
    answer = {**LLM_JSON, "pickup_date": "2028-01-01", "return_date": "2028-01-03"}

    draft = run(FREE_CHAT, FakeGate(answer)).draft

    assert draft.pickup_date is None
    assert draft.return_date is None


# ---------- saklar mati ----------
@pytest.mark.parametrize(
    ("chat", "warnings", "items"),
    [
        (FREE_CHAT, [DraftWarning.NAME_MISSING], 0),
        ("Halo kak\n1 senter kepala 1x", [DraftWarning.NAME_MISSING], 1),
        (STORE_CHAT, [], 2),
    ],
)
def test_tanpa_gerbang_hasil_sama_dengan_sebelum_llm(chat, warnings, items):
    """Gerbang None = saklar mati: parser saja, tanpa warning baru dan tanpa model LLM."""
    result = run(chat, None, STORE_SCORES)

    assert result.llm_model is None
    assert result.draft.warnings == warnings
    assert len(result.draft.items) == items
    assert result.draft.return_date is None
    assert result.draft.mentioned_duration_days is None


# ---------- endpoint ----------
client = TestClient(app)
URL = "/v1/extract-order"
HEADERS = {"X-API-Key": os.environ["AI_API_KEY"]}  # sudah di-set di conftest.py
ENDPOINT_CHAT = "Halo mas, mau sewa senter kepala 1 buat besok ya atas nama Siti"
ENDPOINT_JSON = {**LLM_JSON, "items": [{"raw_name": "senter kepala", "quantity": 1}]}


def endpoint_body(chat_text: str) -> dict:
    return {**request(chat_text).model_dump(mode="json"), "catalog": CATALOG}


@pytest.fixture
def use_gate():
    def install(gate: FakeGate) -> FakeGate:
        app.dependency_overrides[get_extraction_gate] = lambda: gate
        return gate

    yield install
    app.dependency_overrides.pop(get_extraction_gate, None)


def test_endpoint_dengan_llm_memakai_ranker_sungguhan_dan_meta_model(use_gate):
    gate = use_gate(FakeGate(ENDPOINT_JSON))

    response = client.post(URL, json=endpoint_body(ENDPOINT_CHAT), headers={**HEADERS, "X-Request-ID": "req-9"})

    assert response.status_code == 200
    parsed = ExtractOrderResponse.model_validate(response.json())
    assert parsed.data.meta.model == f"llm-{MODEL}+{get_ranker().version}"
    assert parsed.data.draft.items[0].item_id == "LMP-02"
    assert parsed.data.draft.customer_name == "Siti Rahma"
    assert gate.calls[0]["request_id"] == "req-9"  # gerbang mencatat metering dengan id request ini


def test_endpoint_llm_gagal_tetap_200_dengan_meta_parser(use_gate):
    use_gate(FakeGate(None))

    response = client.post(URL, json=endpoint_body(ENDPOINT_CHAT), headers=HEADERS)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["meta"]["model"] == f"rule-parser+{get_ranker().version}"
    assert "LLM_SKIPPED" in data["draft"]["warnings"]
    assert "ITEMS_NOT_EXTRACTED" in data["draft"]["warnings"]


def test_endpoint_saklar_mati_tidak_memakai_llm_dan_tanpa_warning_baru():
    # tanpa lifespan dan tanpa override tidak ada gerbang, sama dengan EXTRACTION_LLM_ENABLED=false
    response = client.post(URL, json=endpoint_body(ENDPOINT_CHAT), headers=HEADERS)

    data = response.json()["data"]
    assert data["meta"]["model"] == f"rule-parser+{get_ranker().version}"
    assert data["draft"]["items"] == []
    assert data["draft"]["warnings"] == ["NAME_MISSING"]


# ---------- lifespan ----------
@pytest.fixture
def lifespan_gate(monkeypatch):
    """Menjalankan lifespan dengan saklar tertentu; `build_gate` diganti gerbang tiruan."""
    fake = FakeGate(LLM_JSON)
    built = []

    def start(**flags):
        settings = get_settings().model_copy(update=flags)
        monkeypatch.setattr("app.main.get_settings", lambda: settings)
        monkeypatch.setattr("app.main.build_gate", lambda *_args: built.append(1) or fake)
        return TestClient(app)

    yield start, fake, built
    app.state.extraction_gate = None


def test_lifespan_saklar_ekstraksi_mati_tanpa_gerbang(lifespan_gate):
    start, _fake, built = lifespan_gate

    with start(extraction_llm_enabled=False, assistant_llm_enabled=False):
        assert app.state.extraction_gate is None
    assert built == []


def test_lifespan_saklar_ekstraksi_hidup_membangun_gerbang(lifespan_gate):
    start, fake, built = lifespan_gate

    with start(extraction_llm_enabled=True, assistant_llm_enabled=False):
        assert app.state.extraction_gate is fake
        assert app.state.assistant.gate is None
    assert built == [1]


def test_lifespan_saklar_asisten_saja_tidak_membuka_llm_untuk_ekstraksi(lifespan_gate):
    start, fake, built = lifespan_gate

    with start(extraction_llm_enabled=False, assistant_llm_enabled=True):
        assert app.state.extraction_gate is None
        assert app.state.assistant.gate is fake
    assert built == [1]


def test_lifespan_dua_saklar_hidup_berbagi_satu_gerbang(lifespan_gate):
    start, fake, built = lifespan_gate

    with start(extraction_llm_enabled=True, assistant_llm_enabled=True):
        assert app.state.extraction_gate is fake
        assert app.state.assistant.gate is fake
    assert built == [1]


# ---------- nomor telepon dan asal ----------
def test_prompt_meminta_asal_pemesan():
    system, _ = build_prompt(FREE_CHAT, TODAY)

    assert '"customer_city"' in system


def test_asal_dari_llm_dipakai_di_chat_bebas():
    result = run(FREE_CHAT, FakeGate({**LLM_JSON, "customer_city": "Klaten"}))

    assert result.draft.customer_city == "Klaten"


def test_asal_dari_parser_menang_atas_llm():
    chat = "Halo mas, aku dari luar kota.\nAsal: Solo\nmau sewa tenda dome kapasitas 4 orang x1 buat besok"
    result = run(chat, FakeGate({**LLM_JSON, "customer_city": "Klaten"}))

    assert result.draft.customer_city == "Solo"


def test_telepon_dan_asal_chat_format_toko_tanpa_llm():
    chat = STORE_CHAT + f"\nNo hp : {PHONE}\nAsal : Solo"
    gate = FakeGate(LLM_JSON)

    result = run(chat, gate, STORE_SCORES)

    assert gate.calls == []
    assert result.draft.customer_phone == PHONE
    assert result.draft.customer_city == "Solo"


def test_telepon_tidak_sampai_ke_gerbang_walau_dibaca_parser():
    gate = FakeGate(LLM_JSON)

    result = run(FREE_CHAT, gate)

    assert PHONE not in gate.calls[0]["user"]
    assert result.draft.customer_phone == PHONE
