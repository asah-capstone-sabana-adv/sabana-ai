"""Training-only question groups added in dataset v3 (2026-12-09), labeling guide v0.3.

Stock on a date or a range is `cari_stok` with dates since v0.3. These groups add such
questions, the stock questions for "hari ini" (no date), and contrast groups that also carry a
date but ask about orders, prices, or something outside the shop, so the router does not learn
"date word means stock". Phrasing follows examples written by the project owner.

Same shape and markup as the v2 groups:
    [nama alat]   item mention, matched in order to the group's `items`
Items: a catalog id, or ("AMB", [candidate ids]) for an ambiguous mention. Dates are relative to
`today` = 2026-12-02 (Wednesday). This module holds data only.
"""

from collections import Counter

BESOK = ("2026-12-03", "2026-12-03")
LUSA = ("2026-12-04", "2026-12-04")


def _day(day: int) -> tuple[str, str]:
    return (f"2026-12-{day:02d}", f"2026-12-{day:02d}")


GROUPS_V3: list[dict] = []
_count: Counter = Counter()


def _g(intent, qs, items=(), d=None, st=None, tags=(), second=None):
    _count[intent] += 1
    GROUPS_V3.append(
        {
            "group_id": f"v3-{intent}-{_count[intent]:02d}",
            "intent": intent,
            "qs": list(qs),
            "items": list(items),
            "d": d,
            "st": st,
            "tags": list(tags),
            "second": second,
        }
    )


def _amb(*ids):
    return ("AMB", list(ids))


# cari_stok on a date
_g("cari_stok", ["[tenda 4 orang] ready di tanggal 15?", "[tenda 4 orang] siap di tgl 15?",
                 "[tenda 4 orang] ada di tanggal 15 ga?"],
   [_amb("TND-03", "TND-04")], d=_day(15), tags=["tanggal_relatif", "santai"])
_g("cari_stok", ["mau [hammock] di tanggal 18, ada ga?", "[hammock] ready tgl 18?", "tgl 18 [hammock] masih ada ga"],
   ["SLT-05"], d=_day(18), tags=["tanggal_relatif", "santai"])
_g("cari_stok", ["besok [carrier 60L] masih ada?", "besok [carrier 60L] masih ada ga?", "[carrier 60L] masih ada ga besok?"],
   ["CAR-02"], d=BESOK, tags=["tanggal_relatif", "santai"])
_g("cari_stok", ["masih ada [matras] ga buat besok?", "[matras] masih ada ga buat besok?", "besok [matras] msh ada brp"],
   ["TDR-03"], d=BESOK, tags=["tanggal_relatif", "santai", "singkatan"])
_g("cari_stok", ["[jaket polar] di 20 des ada ga?", "ada [jaket polar] di 20 des ga?", "[jaket polar] di 20 des masih ada?"],
   ["PKN-01"], d=_day(20), tags=["tanggal_relatif", "santai"])
_g("cari_stok", ["[headlamp] tgl 24 desember ready?", "ada [headlamp] di 24 des ga", "[headlamp] 24 des masih ada brp"],
   ["LMP-02"], d=_day(24), tags=["tanggal_relatif", "singkatan"])
_g("cari_stok", ["[sleeping bag polar] bisa disewa lusa ga?", "ada yang mau sewa [sleeping bag polar] lusa, bisa ga?",
                 "lusa [sb polar] bisa disewa?"],
   [_amb("TDR-01", "TDR-02")], d=LUSA, tags=["tanggal_relatif", "santai", "alat_ambigu"])
_g("cari_stok", ["[tenda prisma] bisa disewa tgl 10 ga?", "tgl 10 [tenda prisma] bisa dipake ga",
                 "ada yg mau sewa [tenda prisma] tgl 10, masih bisa?"],
   ["TND-07"], d=_day(10), tags=["tanggal_relatif", "santai"])

# cari_stok over a range
_g("cari_stok", ["[matras] dari tgl 12 sampai 14 ada berapa?", "dari tanggal 12 sampe 14 ada [matras] berapa?",
                 "tannggal 12 sampai 14 mash ada [matras] brp?"],
   ["TDR-03"], d=("2026-12-12", "2026-12-14"), tags=["rentang", "typo", "santai"])
_g("cari_stok", ["[carrier 60L] tgl 20-22 ada brp", "dari tgl 20 sampe 22 [carrier 60L] masih ada?",
                 "[carrier 60L] buat 20 sampai 22 des ready brp"],
   ["CAR-02"], d=("2026-12-20", "2026-12-22"), tags=["rentang", "singkatan"])

# cari_stok for today: no date in the label
_g("cari_stok", ["hari ini ada [kompor] berapa?", "ada [kompor] berapa hari ini?", "hari ini [kompor] ada brp"],
   [_amb("MSK-04", "MSK-05")], tags=["santai", "singkatan"])
_g("cari_stok", ["ada [kursi lipat] brp hari ini?", "hari ini [kursi lipat] ready brp", "[kursi lipat] hari ini masih ada berapa"],
   [_amb("FNT-01", "FNT-02")], tags=["santai", "singkatan"])

# Moved from v1 group tidak_dikenal-12 (old test split) under label rule v0.3
_g("cari_stok", ["besok [tenda 2 orang] masih ada ga"],
   [_amb("TND-05", "TND-06")], d=BESOK, tags=["tanggal_relatif", "santai"])

# contrast: orders on a date (rekap_harian)
_g("rekap_harian", ["yang ambil tgl 15 siapa aja?", "siapa yg ambil tanggal 15?", "ambil di tanggal 15 siapa?"],
   d=_day(15), tags=["tanggal_relatif", "santai"])
_g("rekap_harian", ["siapa aja yg ambil di tgl 18", "yg ngambil tanggal 18 siapa", "tgl 18 yg ambil siapa aj"],
   d=_day(18), tags=["tanggal_relatif", "singkatan", "typo"])
_g("rekap_harian", ["jadwal kembali besok", "siapa yang kembali besok", "siapa aja yg kembali besok"],
   d=BESOK, tags=["tanggal_relatif"])
_g("rekap_harian", ["yang kembali lusa", "lusa yg balikin siapa aja", "kembali lusa ada siapa"],
   d=LUSA, tags=["tanggal_relatif", "santai"])

# contrast: price with a date (info_alat; the date does not change the price)
_g("info_alat", ["harga sewa [tenda 4 orang] tanggal 15", "harga sewa [tenda 4 orang] tanggal 15 berapa?",
                 "berapa harga sewa [tenda 4 orang] di tanggal 15"],
   [_amb("TND-03", "TND-04")], tags=["tanggal_relatif"])
_g("info_alat", ["harga [carrier 60L] buat besok brp", "tarif [carrier 60L] besok berapa", "sewa [carrier 60L] besok harganya brp"],
   ["CAR-02"], tags=["tanggal_relatif", "singkatan"])

# contrast: outside the assistant's scope
_g("tidak_dikenal", ["cuaca di merbabu tgl 15 gimana?", "besok di prau hujan ga", "suhu di sindoro lusa berapa"],
   tags=["di_luar_toko", "tanggal_relatif"])
_g("tidak_dikenal", ["siapa mamamu?", "kamu cowok apa cewek", "umurmu berapa"],
   tags=["di_luar_toko"])
_g("tidak_dikenal", ["kamu dukung capres siapa?", "partai mana yg paling bagus", "pilkada besok pilih siapa"],
   tags=["di_luar_toko", "tanggal_relatif"])
