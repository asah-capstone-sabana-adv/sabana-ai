from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_tanpa_kunci_mengembalikan_200():
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UP"
    assert body["model_loaded"] is True
