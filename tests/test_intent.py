import numpy as np

from app.intent.features import ALAT_WORDS, INTENTS, preprocess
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
