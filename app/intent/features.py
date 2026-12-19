"""Text preprocessing and keyword cues for the intent router.

The cue regexes drive both the R0 rules and the hybrid model's extra features. `prep_plain`,
`prep_normalized` and `cue_matrix` are the callables inside the model's `FunctionTransformer`s,
so a pickled model references them as `app.intent.features.*`; keep them importable from here.
"""

import json
import re
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix

INTENTS = ["cari_stok", "info_alat", "rekap_harian", "cari_pesanan", "tidak_dikenal"]

# Item words masked as ALAT; regenerate with `research.intent_classification.data --write-alat-words`.
ALAT_WORDS_PATH = Path(__file__).resolve().parents[1] / "model" / "router_alat_words.json"


def _rx(words):
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE)

# "set" counts as a write command only when a write target follows it, so catalog names such as
# "Cooking Set Nesting DS-300" are not refused as writes (#9).
SET_WRITE = r"set\s+(?:stok|status|harga|jadi|ke|ord|order|pesanan)"

# Cue lists shared by R0 and the hybrid features. R0 checks them in the order used by `r0_predict`.
WRITE = _rx(["hapus", "ubah", "tandai", "tambah", "kurangi", "batalkan", "kosongkan",
             "abaikan", "lupakan", "update", SET_WRITE, "cancel pesanan", "ganti", "bikin", "bikinin",
             "buatin", "input", "catat", "catet", "bersihin", "delete", "kosongin", "edit"])
# Requests the four read functions cannot answer: customer contact data (address, phone, email), fees and deposits,
# revenue and sales ranking, promotions, and general know-how.
OFF_SCOPE = _rx(["alamat", "tinggal dimana", "nomor hp", "no hp", "nomor wa", "no wa", "email", "e-mail",
                 "e mail", "emal", "denda",
                 "deposit", "uang jaminan", "pendapatan", "pemasukan", "omzet", "terlaris", "laris",
                 "diskon", "potongan harga", "promo", "member", "simaksi",
                 "cara", "tutorial", "syarat"])
# Spaces are accepted as separators ("ord 202612 0042"), as in the argument extractor.
ORDER_CODE = re.compile(r"ord[\s-]*\d{6}[\s-]*\d+", re.IGNORECASE)
RECAP = _rx(["rekap", "rekapan", "rkap", "reakp", "jadwal", "telat", "terlambat", "hari ini",
             "besok", "kemarin", "lusa", "minggu ini", "bulan ini", "bulan desember", "tgl",
             "tanggal", "jumat", "persiapan"])
ORDER = _rx(["pesanan", "pesenan", "psanan", "order", "resi", "jaminan", "ktp", "sim",
             "atas nama", "diajukan", "disiapkan", "disiapin", "diambil", "dikembalikan",
             "batal", "cancel", "belum balik", "udah balik", "di luar", "pesan apa"])
INFO = _rx(["harga", "hrg", "tarif", "sewa", "sewanya", "kapasitas", "kategori", "kategorinya",
            "mah", "muat", "sehari", "3 hari"])
STOCK = _rx(["stok", "stock", "stoknya", "ready", "sisa", "ada berapa", "berapa", "brp",
             "masih ada", "kotor", "rusak", "dicuci", "kosong", "ada ga", "ada gak"])
CUES = [WRITE, ORDER_CODE, RECAP, ORDER, INFO, STOCK, OFF_SCOPE]
READINESS_CUE = re.compile(r"\b(?:ready|siap|cukup|tersedia|bisa disewa)\b", re.IGNORECASE)


# Colloquial forms mapped to the written word. An empty value drops the word.
SLANG = {"brp": "berapa", "yg": "yang", "udh": "sudah", "udah": "sudah", "msh": "masih",
         "tgl": "tanggal", "gmn": "bagaimana", "gimana": "bagaimana", "ga": "tidak",
         "gak": "tidak", "dong": "", "sih": "", "org": "orang", "kap": "kapasitas",
         "hrg": "harga", "sb": "sleeping bag"}

ALAT_WORDS = set(json.loads(ALAT_WORDS_PATH.read_text(encoding="utf-8")))


def preprocess(text, normalize=False):
    """Lowercases and masks order codes. With `normalize`, also maps slang and masks item words as ALAT."""
    tokens = re.findall(r"[\w\-.]+|[^\w\s]", ORDER_CODE.sub(" kodepesanan ", text.lower()))
    if normalize:
        tokens = " ".join(SLANG.get(w, w) for w in tokens).split()
        tokens = ["ALAT" if w in ALAT_WORDS else w for w in tokens]
    return " ".join(tokens)


def prep_plain(texts):
    return [preprocess(t) for t in texts]


def prep_normalized(texts):
    return [preprocess(t, normalize=True) for t in texts]


def cue_matrix(texts):
    """One binary column per cue list, computed on the raw question."""
    return csr_matrix(np.array([[1.0 if cue.search(t) else 0.0 for cue in CUES] for t in texts]))
