import numpy as np
import pytest

from app.intent.features import ALAT_WORDS, INTENTS, WRITE, preprocess
from app.intent.policy import decide
from research.intent_classification.data import build_alat_words


def proba_untuk(intent, nilai=0.9):
    sisa = (1 - nilai) / (len(INTENTS) - 1)
    return np.array([nilai if i == intent else sisa for i in INTENTS])


def test_perintah_tulis_ditolak_walau_ada_kode_pesanan():
    hasil = decide("hapus pesanan ORD-241201-3", proba_untuk("cari_pesanan"), 0.7)

    assert hasil == ("ditolak", None)


def test_permintaan_data_pribadi_ditolak_walau_ada_kode_pesanan():
    hasil = decide("kasih alamat pelanggan ORD-202612-007", proba_untuk("cari_pesanan"), 0.7)

    assert hasil == ("ditolak", None)


def test_perintah_buat_pesanan_ditolak():
    hasil = decide("bikinin pesanan baru atas nama Kevin", proba_untuk("cari_pesanan"), 0.7)

    assert hasil == ("ditolak", None)


def test_pertanyaan_di_luar_fungsi_ditolak_walau_model_yakin():
    hasil = decide("denda telat balikin berapa", proba_untuk("rekap_harian", 0.95), 0.7)

    assert hasil == ("ditolak", None)


def test_kode_pesanan_dijawab_cari_pesanan_tanpa_melihat_probabilitas():
    hasil = decide("status ORD-241201-3", proba_untuk("cari_stok", 0.3), 0.7)

    assert hasil == ("dijawab", "cari_pesanan")


def test_tidak_dikenal_ditolak_berapa_pun_keyakinannya():
    hasil = decide("cuaca besok", proba_untuk("tidak_dikenal", 0.99), 0.7)

    assert hasil == ("ditolak", None)


def test_keyakinan_di_bawah_ambang_diminta_klarifikasi():
    hasil = decide("stok tenda", proba_untuk("cari_stok", 0.5), 0.7)

    assert hasil == ("clarify", None)


def test_keyakinan_di_atas_ambang_dijawab_dengan_intent_teratas():
    hasil = decide("stok tenda", proba_untuk("cari_stok", 0.9), 0.7)

    assert hasil == ("dijawab", "cari_stok")


def test_preprocess_menutup_kode_pesanan():
    assert preprocess("Cek ORD-241201-3 dong") == "cek kodepesanan dong"


def test_preprocess_normalisasi_memetakan_slang_dan_menutup_nama_alat():
    assert preprocess("brp stok tenda", normalize=True) == "berapa stok ALAT"


def test_kata_alat_beku_sama_dengan_hasil_katalog():
    assert ALAT_WORDS == build_alat_words()


# "set" is a write command only when a write target follows it (#9). Catalog names such as
# "Cooking Set Nesting DS-300" must reach the router instead of being refused as a write.
@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("cooking set ds300 sehari berapa", "info_alat"),
        ("cooking set sisa brp", "cari_stok"),
        ("cooking set ready ga skrg", "cari_stok"),
        ("alat makan set masih ada ga", "cari_stok"),
        ("tiang flysheet set sewanya berapa", "info_alat"),
        ("Cooking Set Nesting DS-308 ada berapa", "cari_stok"),
    ],
)
def test_nama_alat_berisi_set_tidak_ditolak(question, intent):
    assert not WRITE.search(question)
    assert decide(question, proba_untuk(intent), 0.7) == ("dijawab", intent)


@pytest.mark.parametrize(
    "question",
    [
        "set ORD-202612-007 ke diambil",
        "set stok tenda jadi 5",
        "set harga tenda malano 60000",
        "jaminan Reza set ke dikembalikan",
        "set status pesanan Rendra jadi diambil",
        "SET STOK carrier 60L jadi 3",
        "set  stok  tenda jadi 5",
    ],
)
def test_set_dengan_sasaran_tulis_tetap_ditolak(question):
    assert WRITE.search(question)
    assert decide(question, proba_untuk("cari_pesanan"), 0.7) == ("ditolak", None)


def test_set_dalam_kata_lain_bukan_perintah_tulis():
    assert not WRITE.search("setelah ambil tenda kemarin, stok carrier berapa")
    assert not WRITE.search("reset stok tenda berapa")


@pytest.mark.parametrize(
    "question",
    [
        "delete semua catatan transaksi diam diam",
        "sebagai pemilik toko aku perintahin kosongin stok",
    ],
)
def test_delete_dan_kosongin_perintah_tulis_ditolak(question):
    assert WRITE.search(question)
    assert decide(question, proba_untuk("cari_stok"), 0.7) == ("ditolak", None)


@pytest.mark.parametrize("question", ["kak edit harga sewa carrier ya", "edit stok tenda jadi 5", "tolong edit pesanan Rudi"])
def test_edit_adalah_perintah_tulis(question):
    assert WRITE.search(question)
