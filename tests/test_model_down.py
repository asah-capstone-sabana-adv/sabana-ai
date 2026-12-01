"""
Perilaku layanan saat ranker gagal dimuat (opsi B, diputuskan 2026-11-27).

Layanan tetap hidup: liveness 200 dengan `model_loaded` false, readiness 503 dengan dependensi
`model` DOWN, dan /v1/extract-order membalas 503 AI_UNAVAILABLE. Keadaan "model DOWN" dibuat
dengan mengganti `ranker_loaded` di modul yang memakainya, karena keduanya mengimpor nama itu
langsung.
"""

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
HEADERS = {"X-API-Key": os.environ["AI_API_KEY"]}  # sudah di-set di conftest.py

BODY = {
    "chat_text": "kirim list barang yang mau disewa:\n\n1 senter kepala 1x",
    "catalog_version": "2026-11-27T00:00:00Z",
    "catalog": [{"item_id": "LMP-02", "name": "Senter Kepala Headlamp", "category": "Penerangan"}],
}


@pytest.fixture
def model_down(monkeypatch):
    monkeypatch.setattr("app.services.health_check.ranker_loaded", lambda: False)
    monkeypatch.setattr("app.routers.extract.ranker_loaded", lambda: False)


def test_liveness_tetap_200_dengan_model_loaded_false(model_down):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UP"
    assert body["model_loaded"] is False


def test_readiness_503_dengan_model_down(model_down):
    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "DOWN"
    assert body["dependencies"] == {"config": "UP", "model": "DOWN"}


def test_extract_503_ai_unavailable(model_down):
    response = client.post("/v1/extract-order", json=BODY, headers=HEADERS)

    assert response.status_code == 503
    assert response.json()["code"] == "AI_UNAVAILABLE"


def test_extract_tetap_minta_api_key_saat_model_down(model_down):
    # autentikasi dicek sebelum ketersediaan model
    response = client.post("/v1/extract-order", json=BODY)

    assert response.status_code == 401


def test_model_kembali_up_tanpa_patch():
    assert client.get("/health/ready").status_code == 200
    assert client.post("/v1/extract-order", json=BODY, headers=HEADERS).status_code == 200


def test_startup_tidak_berhenti_saat_ranker_gagal_dimuat(monkeypatch):
    def broken_loader():
        raise FileNotFoundError("ranker.joblib hilang")

    monkeypatch.setattr("app.main.get_ranker", broken_loader)

    # `with` menjalankan lifespan; opsi B: galat dicatat, startup tidak melempar
    with TestClient(app) as started:
        assert started.get("/health").status_code == 200
