"""Tests for the router loader and route decisions (`app/intent/router.py`, ASST-05b).

Example questions are written fresh, never copied from the test split. Remove the
module-level skip when ASST-05b starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-05b: router loader not implemented yet")


def test_artefak_termuat():
    """load_router(MODEL_DIR) succeeds and version is set."""


def test_perintah_tulis_ditolak_tanpa_keyakinan():
    """A write command is rejected with confidence None."""


def test_kode_pesanan_tanpa_keyakinan():
    """An order code routes to cari_pesanan with confidence None."""


def test_pertanyaan_stok_jelas():
    """A clear stock question routes to cari_stok with confidence of at least 0.70."""


def test_top_intents_tanpa_tidak_dikenal():
    """top_intents has two entries and never tidak_dikenal."""


def test_sidik_tidak_cocok():
    """A config with a wrong artifact_sha256 fails to load."""


def test_pickle_bersih():
    """router.joblib contains no reference to the research package."""


def test_readiness_turun_bila_router_gagal():
    """With the router failing to load, /health/ready returns 503 and model DOWN."""
