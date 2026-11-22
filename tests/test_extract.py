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


def test_mock_menampilkan_tiga_kondisi_item(body):
    items = client.post(URL, json=body, headers=HEADERS).json()["data"]["draft"]["items"]

    matched, low_conf, missing_qty = items
    assert matched["item_id"] == "TND-04" and matched["needs_review"] is False
    assert low_conf["item_id"] is None and low_conf["flags"] == ["LOW_CONFIDENCE"]
    assert [c["item_id"] for c in low_conf["candidates"]] == ["TDR-01", "TDR-02"]
    assert missing_qty["quantity"] is None
    assert missing_qty["flags"] == ["QUANTITY_MISSING", "ATTRIBUTE_MISSING"]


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

    def boom(_body):
        raise RuntimeError(secret)

    monkeypatch.setattr("app.routers.extract.build_mock_draft", boom)

    response = safe_client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_SERVER_ERROR"
    assert secret not in response.text  # isi exception tidak bocor ke client
