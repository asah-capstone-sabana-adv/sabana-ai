import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.extract import ExtractOrderResponse

client = TestClient(app)
# raise_server_exceptions=False: bug di server harus jadi respons 500, bukan exception di tes
safe_client = TestClient(app, raise_server_exceptions=False)

URL = "/v1/extract-order"
HEADERS = {"X-API-Key": os.environ["AI_API_KEY"]}  # sudah di-set di conftest.py


@pytest.fixture
def body() -> dict:
    return {
        "chat_text": "Halo mas, mau sewa tenda molucas besok, SB 2, sama sepatu ya",
        "catalog_version": "2026-11-14T09:30:00Z",
        "catalog": [
            {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"},
            {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Alat Tidur"},
        ],
    }


# ---------- sukses ----------
def test_valid_request_mengembalikan_200_sesuai_kontrak(body):
    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 200
    # lolos validasi skema respons = bentuknya sesuai kontrak
    parsed = ExtractOrderResponse.model_validate(response.json())
    assert parsed.data.meta.catalog_version.isoformat().startswith("2026-11-14T09:30:00")


STORE_FORMAT_CHAT = (
    "CONTOH format boking lewat whatsapp\n"
    "Nama (nama sesuai nomor yg wa): Rani\n"
    "tanggal ambil dan kisaran jam ambil barang: 03-12-2026\n"
    "kirim list barang yang mau disewa:\n\n"
    "1 senter kepala 1x\n"
    "2 sleeping bag 2x\n"
    "3 kaleng gas baru\n"
    "4 drone dji mini 1x"
)

SMALL_CATALOG = [
    {"item_id": "LMP-02", "name": "Senter Kepala Headlamp (Exclude Baterai)", "category": "Penerangan"},
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Alat Tidur"},
    {"item_id": "TDR-02", "name": "Sleeping Bag Polar Bulu Tebal", "category": "Alat Tidur"},
    {"item_id": "MSK-11", "name": "Gas Kaleng Baru (Isi Penuh)", "category": "Masak & Makan"},
    {"item_id": "AKS-02", "name": "Sekop Lipat Mini Survival", "category": "Furnitur & Aksesori"},
    {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"},
]


def test_pipeline_nyata_mengikuti_aturan_keputusan(body):
    """
    Chat format toko lewat parser aturan dan ranker sungguhan. Yang diuji adalah aturan
    keputusan per barang, bukan skor model, kecuali satu jangkar dengan selisih besar
    (senter kepala, skor sekitar 0,98) yang membuktikan model benar-benar terpasang.
    """
    body = {**body, "chat_text": STORE_FORMAT_CHAT, "today": "2026-11-27", "catalog": SMALL_CATALOG}

    data = client.post(URL, json=body, headers=HEADERS).json()["data"]
    draft = data["draft"]
    items = draft["items"]

    assert data["meta"]["model"].startswith("rule-parser+")
    assert draft["customer_name"] == "Rani"
    assert draft["pickup_date"] == "2026-12-03"
    assert draft["warnings"] == []
    assert [i["raw_name"] for i in items] == ["senter kepala", "sleeping bag", "kaleng gas baru", "drone dji mini"]
    assert items[0]["item_id"] == "LMP-02" and items[0]["needs_review"] is False

    for item in items:
        assert item["needs_review"] == bool(item["flags"])
        assert (item["quantity"] is None) == ("QUANTITY_MISSING" in item["flags"])
        if item["item_id"] is not None:  # auto
            assert item["matched_name"] is not None
            assert not {"LOW_CONFIDENCE", "ITEM_NOT_FOUND"} & set(item["flags"])
            assert item["candidates"] == []
        elif "LOW_CONFIDENCE" in item["flags"]:  # review
            assert item["matched_name"] is None
            assert 1 <= len(item["candidates"]) <= 3
            scores = [c["confidence"] for c in item["candidates"]]
            assert scores == sorted(scores, reverse=True)
        else:  # not_found
            assert item["matched_name"] is None
            assert "ITEM_NOT_FOUND" in item["flags"]
            assert item["candidates"] == []


def test_chat_bebas_tanpa_baris_barang_menghasilkan_items_kosong(body):
    # fixture `body` berisi chat bebas (bukan format toko): parser tidak menemukan baris barang
    draft = client.post(URL, json=body, headers=HEADERS).json()["data"]["draft"]

    assert draft["items"] == []
    assert "NAME_MISSING" in draft["warnings"]


def test_return_date_selalu_null(body):
    draft = client.post(URL, json=body, headers=HEADERS).json()["data"]["draft"]

    assert draft["return_date"] is None


def test_x_request_id_dikembalikan_di_meta(body):
    response = client.post(URL, json=body, headers={**HEADERS, "X-Request-ID": "abc-123"})

    assert response.json()["data"]["meta"]["request_id"] == "abc-123"


def test_tanpa_x_request_id_dibuatkan_otomatis(body):
    response = client.post(URL, json=body, headers=HEADERS)

    assert response.json()["data"]["meta"]["request_id"]


def test_today_dan_harga_katalog_opsional(body):
    body["today"] = "2026-11-28"
    body["catalog"][0]["price_per_day"] = 50000

    assert client.post(URL, json=body, headers=HEADERS).status_code == 200

def test_capacity_angka_diterima(body):
    body["catalog"][0]["capacity"] = "6"
    assert client.post(URL, json=body, headers=HEADERS).status_code == 200


# ---------- 401 ----------
def test_tanpa_api_key_401_format_datar(body):
    response = client.post(URL, json=body)

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    assert "error" not in response.json()  # bukan format bersarang


def test_api_key_salah_401(body):
    response = client.post(URL, json=body, headers={"X-API-Key": "salah"})

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


# ---------- 422 ----------
def test_chat_text_terlalu_pendek_422_min_length(body):
    body["chat_text"] = "pendek"

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422
    data = response.json()
    assert data["code"] == "VALIDATION_ERROR"
    assert data["details"][0]["field"] == "chat_text"
    assert data["details"][0]["code"] == "MIN_LENGTH"


def test_chat_text_terlalu_panjang_422_max_length(body):
    body["chat_text"] = "x" * 8001

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422
    assert response.json()["details"][0]["code"] == "MAX_LENGTH"


def test_katalog_kosong_422(body):
    body["catalog"] = []

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422
    detail = response.json()["details"][0]
    assert detail["field"] == "catalog"
    assert detail["code"] == "MIN_ITEMS"


def test_field_wajib_hilang_422_required(body):
    del body["catalog_version"]

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422
    detail = response.json()["details"][0]
    assert detail["field"] == "catalog_version"
    assert detail["code"] == "REQUIRED"


def test_isi_chat_tidak_ikut_di_respons_error(body):
    secret = "RAHASIA-PELANGGAN-0812"
    body["chat_text"] = secret
    body["catalog"] = []  # paksa error validasi

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422
    assert secret not in response.text


# ---------- 400 dan 500 ----------
def test_json_rusak_400():
    response = client.post(
        URL, content=b"{bukan json", headers={**HEADERS, "content-type": "application/json"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_bug_tak_terduga_jadi_500_terstruktur(body, monkeypatch):
    secret = "RAHASIA-DARI-EXCEPTION"

    def boom(*_args):
        raise RuntimeError(secret)

    monkeypatch.setattr("app.routers.extract.extract_draft", boom)

    response = safe_client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_SERVER_ERROR"
    assert secret not in response.text  # isi exception tidak bocor ke client
