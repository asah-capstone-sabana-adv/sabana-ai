"""Tests for the router loader and route decisions (`app/intent/router.py`, ASST-05b).

Example questions are written fresh, never copied from the test split.
"""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.intent.router import IntentRouter, RouteResult, get_router, load_router
from app.main import app

MODEL_DIR = Path(__file__).resolve().parents[1] / "app" / "model"


@pytest.fixture(scope="module")
def router() -> IntentRouter:
    return load_router(MODEL_DIR)


def test_artefak_termuat(router):
    assert router.version
    assert 0 < router.t_clarify < 1


def test_perintah_tulis_ditolak_tanpa_keyakinan(router):
    result = router.route("hapus pesanan ORD-202612-0007")

    assert (result.decision, result.intent, result.confidence) == ("ditolak", None, None)


def test_kode_pesanan_tanpa_keyakinan(router):
    result = router.route("cek ORD-202612-0007")

    assert (result.decision, result.intent, result.confidence) == ("dijawab", "cari_pesanan", None)


def test_pertanyaan_stok_jelas(router):
    result = router.route("stok carrier 60L berapa")

    assert (result.decision, result.intent) == ("dijawab", "cari_stok")
    assert result.confidence >= 0.70


def test_hasil_berupa_route_result(router):
    assert isinstance(router.route("stok kompor berapa"), RouteResult)


def test_top_intents_tanpa_tidak_dikenal(router):
    result = router.route("stok carrier 60L berapa")

    assert len(result.top_intents) == 3
    assert "tidak_dikenal" not in [name for name, _ in result.top_intents]
    assert result.top_intents[0][1] >= result.top_intents[1][1] >= result.top_intents[2][1]


def test_sidik_tidak_cocok(tmp_path):
    for name in ("router.joblib", "router_config.json"):
        shutil.copy(MODEL_DIR / name, tmp_path / name)
    config_path = tmp_path / "router_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["artifact_sha256"] = "0" * 64
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(ValueError, match="artifact_sha256"):
        load_router(tmp_path)


def test_berkas_hilang(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_router(tmp_path)


def test_pickle_bersih():
    assert b"research" not in (MODEL_DIR / "router.joblib").read_bytes()


def test_readiness_turun_bila_router_gagal(monkeypatch):
    monkeypatch.setattr("app.services.health_check.router_loaded", lambda: False)

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["dependencies"] == {"config": "UP", "model": "DOWN"}


def test_readiness_naik_dengan_router_termuat():
    get_router()

    assert TestClient(app).get("/health/ready").status_code == 200
