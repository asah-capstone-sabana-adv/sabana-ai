"""A message that is only a greeting is answered with what the assistant can do, and one that is
only thanks or an acknowledgement with a short closing line, instead of being refused by the
router as out of scope."""

import pytest

from app.intent.policy import is_greeting, is_thanks


@pytest.mark.parametrize(
    "text",
    [
        "halo",
        "hai",
        "hi kak",
        "selamat pagi",
        "selamat malam",
        "pagi kak",
        "malam min",
        "halo kak",
        "permisi",
        "assalamualaikum",
        "assalamu'alaikum",
    ],
)
def test_sapaan_saja(text):
    assert is_greeting(text)


@pytest.mark.parametrize("text", ["HALO", "Selamat Malam", "Halo kak!", "  halo   kak  ", "pagi, kak.", "Permisi!!"])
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
        "permisi mau nanya",
    ],
)
def test_ada_permintaan_bukan_sapaan(text):
    assert not is_greeting(text)


@pytest.mark.parametrize("text", ["makasih ya", "terima kasih", "oke sip", "selamat malam, makasih kak"])
def test_terima_kasih_bukan_sapaan(text):
    assert not is_greeting(text)


@pytest.mark.parametrize("text", ["kak", "ya", "min kak"])
def test_kata_sapa_orang_saja_bukan_sapaan(text):
    assert not is_greeting(text)


@pytest.mark.parametrize("text", ["", "   ", "!!!", "?"])
def test_kosong_atau_tanda_baca_saja_bukan_sapaan(text):
    assert not is_greeting(text)


@pytest.mark.parametrize(
    "text",
    [
        "makasih",
        "makasih ya",
        "terima kasih",
        "thanks",
        "thank you",
        "thx kak",
        "tq min",
        "oke sip",
        "oke noted",
        "ok siap",
        "mantap thanks",
        "mantap",
        "siap makasih infonya",
        "terima kasih infonya kak",
    ],
)
def test_terima_kasih_saja(text):
    assert is_thanks(text)


@pytest.mark.parametrize("text", ["selamat malam, makasih kak", "halo makasih", "pagi kak, oke sip"])
def test_sapaan_bersama_terima_kasih_tetap_terima_kasih(text):
    assert is_thanks(text)


@pytest.mark.parametrize("text", ["MAKASIH", "Terima Kasih!", "  oke   sip  ", "makasih ya!!", "oke, noted."])
def test_terima_kasih_huruf_besar_spasi_dan_tanda_baca_diabaikan(text):
    assert is_thanks(text)


@pytest.mark.parametrize(
    "text",
    [
        "makasih, rekap hari ini",
        "makasih, cek ORD-202612-0007 ya",
        "oke stok tenda berapa",
        "siap, briefing pagi",
        "terima kasih sudah dicek, stok carrier berapa",
        "permisi mau nanya",
    ],
)
def test_ada_permintaan_bukan_terima_kasih(text):
    assert not is_thanks(text)


@pytest.mark.parametrize("text", ["halo", "selamat pagi", "permisi", "kak", "ya", "min kak"])
def test_tanpa_kata_terima_kasih_bukan_terima_kasih(text):
    assert not is_thanks(text)


@pytest.mark.parametrize("text", ["", "   ", "!!!", "?"])
def test_kosong_atau_tanda_baca_saja_bukan_terima_kasih(text):
    assert not is_thanks(text)


# Stretched letters (S39): "halooo" is "halo", "makasihhh" is "makasih".
@pytest.mark.parametrize("text", ["halooo", "haiii", "Halooo kakkk", "pagiii min"])
def test_sapaan_huruf_dipanjangkan(text):
    assert is_greeting(text)


@pytest.mark.parametrize("text", ["makasihhh", "makasihhh kak", "okeee siappp"])
def test_terima_kasih_huruf_dipanjangkan(text):
    assert is_thanks(text)
    assert not is_greeting(text)


@pytest.mark.parametrize("text", ["halooo stok tenda", "tendaaa", "haloo rekappp"])
def test_huruf_dipanjangkan_bukan_sapaan_saja(text):
    assert not is_greeting(text)
    assert not is_thanks(text)
