"""A message that is only a greeting or a thank-you is answered with what the assistant can do,
instead of being refused by the router as out of scope."""

import pytest

from app.intent.policy import is_greeting


@pytest.mark.parametrize(
    "text",
    [
        "halo",
        "hai",
        "selamat pagi",
        "selamat malam",
        "pagi kak",
        "malam min",
        "halo kak",
        "makasih ya",
        "terima kasih",
        "assalamualaikum",
    ],
)
def test_sapaan_saja(text):
    assert is_greeting(text)


@pytest.mark.parametrize("text", ["HALO", "Selamat Malam", "Halo kak!", "  halo   kak  ", "makasih ya!!", "pagi, kak."])
def test_huruf_besar_spasi_dan_tanda_baca_diabaikan(text):
    assert is_greeting(text)


@pytest.mark.parametrize(
    "text",
    [
        "halo, stok tenda berapa",
        "selamat pagi, briefing dong",
        "pagi kak rekap hari ini",
        "makasih, cek ORD-202612-0007 ya",
        "rekap pagi ini",
        "malam ini ada yang kembali?",
        "pagi ini siapa yang ambil",
        "stok tenda 4 orang",
    ],
)
def test_ada_permintaan_bukan_sapaan(text):
    assert not is_greeting(text)


@pytest.mark.parametrize("text", ["", "   ", "!!!", "?"])
def test_kosong_atau_tanda_baca_saja_bukan_sapaan(text):
    assert not is_greeting(text)
