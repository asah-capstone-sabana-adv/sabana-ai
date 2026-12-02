import os

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
KEY = os.environ["AI_API_KEY"]  # sudah di-set di conftest.py
URL = "/v1/assistant/ask"
HEADERS = {"X-API-Key": KEY}

BODY = {
    "question": "stok tenda 4 orang",
    "catalog_version": "2026-12-02T00:00:00Z",
    "catalog": [
        {"item_id": "TND-03", "name": "Tenda Kapasitas 4", "category": "Tenda"},
    ],
}


def test_tanpa_kunci_ditolak():
    response = client.post(URL, json=BODY)

    assert response.status_code == 401


def test_kunci_salah_ditolak():
    response = client.post(URL, json=BODY, headers={"X-API-Key": "salah"})

    assert response.status_code == 401


def test_pertanyaan_wajar_dijawab_templat_tetap():
    response = client.post(URL, json=BODY, headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["answer"] == "Asisten belum aktif."
    assert body["data"] is None
    assert body["options"] == []
    assert body["meta"]["answered_by"] == "template"


def test_respons_selalu_memuat_field_nullable():
    body = client.post(URL, json=BODY, headers=HEADERS).json()

    # Field wajib tapi boleh null harus tetap muncul di JSON.
    assert "data" in body
    assert body["meta"]["function"] is None
    assert body["meta"]["router_confidence"] is None
    assert body["meta"]["args"] == {}


def test_request_id_dari_header_diteruskan():
    response = client.post(URL, json=BODY, headers={**HEADERS, "X-Request-ID": "abc-1"})

    assert response.json()["meta"]["request_id"] == "abc-1"


def test_request_id_dibuat_bila_header_tidak_ada():
    body = client.post(URL, json=BODY, headers=HEADERS).json()

    assert len(body["meta"]["request_id"]) > 0


def test_pertanyaan_500_karakter_diterima():
    body = {**BODY, "question": "a" * 500}

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 200


def test_pertanyaan_501_karakter_ditolak():
    body = {**BODY, "question": "a" * 501}

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422


def test_pertanyaan_kosong_ditolak():
    body = {**BODY, "question": ""}

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422


def test_katalog_kosong_ditolak():
    body = {**BODY, "catalog": []}

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422


def test_catalog_version_wajib():
    body = {k: v for k, v in BODY.items() if k != "catalog_version"}

    response = client.post(URL, json=body, headers=HEADERS)

    assert response.status_code == 422

def test_dokumentasi_api_mati_secara_default():
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path