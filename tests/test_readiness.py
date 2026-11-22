import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

# Tanpa `with`, lifespan tidak jalan, jadi config rusak tidak membuat startup gagal.
client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_settings_cache():
    """lru_cache menyimpan Settings; kosongkan sebelum dan sesudah tiap tes."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_ready_config_valid_mengembalikan_200_up():
    response = client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["dependencies"]["config"] == "UP"
    # model masih mock, selalu UP
    assert body["dependencies"]["model"] == "UP"
    assert body["status"] == "UP"


def test_ready_kunci_terlalu_pendek_mengembalikan_503(monkeypatch):
    # env var menimpa .env, jadi hasil tidak bergantung ada atau tidaknya .env
    monkeypatch.setenv("AI_API_KEY", "terlalu-pendek")

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "DOWN"
    assert body["dependencies"]["config"] == "DOWN"


def test_ready_get_settings_melempar_error_tetap_503_terstruktur(monkeypatch):
    def boom():
        raise RuntimeError("config rusak")

    monkeypatch.setattr("app.services.health_check.get_settings", boom)

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["dependencies"]["config"] == "DOWN"
