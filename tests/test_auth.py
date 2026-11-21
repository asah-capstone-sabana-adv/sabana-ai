import os

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.security import require_api_key

# App kecil khusus tes: satu route yang dilindungi require_api_key.
# Kita tidak pakai app utama supaya tes ini hanya menguji auth.
probe = FastAPI()


@probe.get("/protected", dependencies=[Depends(require_api_key)])
def protected():
    return {"ok": True}


client = TestClient(probe)
KEY = os.environ["AI_API_KEY"]  # sudah di-set di conftest.py


def test_tanpa_header_ditolak():
    response = client.get("/protected")

    assert response.status_code == 401


def test_kunci_salah_ditolak():
    response = client.get("/protected", headers={"X-API-Key": "salah"})

    assert response.status_code == 401


def test_kunci_kosong_ditolak():
    response = client.get("/protected", headers={"X-API-Key": ""})

    assert response.status_code == 401


def test_kunci_benar_diterima():
    response = client.get("/protected", headers={"X-API-Key": KEY})

    assert response.status_code == 200


def test_non_ascii_ditolak_bukan_500():
    # Byte non-ASCII mentah, supaya benar-benar sampai ke server.
    # Dulu ini menghasilkan 500 karena compare_digest melempar TypeError.
    response = client.get(
        "/protected",
        headers=[(b"x-api-key", "ü".encode("latin-1"))],
    )

    assert response.status_code == 401
