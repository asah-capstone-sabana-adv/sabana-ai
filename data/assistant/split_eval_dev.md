# Set pengembangan pemecah pesan (2b)

**Status:** set pengembangan; `expected` dibekukan 14 Des 2026 (lihat bagian akhir).

## Tujuan

Mengukur 2b (POST-20): satu panggilan LLM di depan untuk (A) pesan berisi beberapa permintaan dan (B) pertanyaan yang diragukan router. Keputusan dan patokan ada di `docs/dump/keputusan_desain_2b_agen.md` (bagian 0 dan D6). Pengukuran dijalankan sekali, dengan kunci yang sudah dikunci.

## Isi

Berkas `split_eval_dev.jsonl`, satu objek JSON per baris:

```json
{"id": "s-001", "kind": "multi", "message": "...", "expected": ["cari_stok", "rekap_harian"], "notes": "...", "source": "train_oof"}
```

`source` hanya ada pada baris dari data latih.

| kind | Jumlah | Isi |
| --- | --- | --- |
| `multi` | 29 | pesan ganda: 21 dengan 2 fungsi, 2 dengan 3 bagian, 3 berisi 4 permintaan atau lebih (uji batas 3, D5; `expected` berisi 3 pertama), 3 dengan satu bagian luar fungsi (`expected` hanya 1 fungsi), rujukan antarbagian ("kalau yang 6 orang?"), sapaan/terima kasih, bagian luar fungsi, bahasa santai (sb/brp/yg/ga/udh, salah ketik, tanpa tanda baca), kata sambung beragam (terus, trus, trs, lalu, sekalian, habis itu, kemudian), dan beberapa pesan TANPA kata sambung untuk melihat apa yang terlewat pemicu A |
| `unsure` | 30 | satu permintaan dengan rumusan tak lazim: 15 baru (ditulis tangan) dan 15 pertanyaan data latih dengan keyakinan OOF di bawah 0,80 (`"source": "train_oof"`), diambil acak (seed 42) dan merata per intent emas dari 58 kandidat: 4 `cari_pesanan`, 4 `rekap_harian`, 3 `cari_stok`, 1 `info_alat`, 3 luar fungsi (`expected` kosong) |
| `control` | 10 | pesan tunggal biasa yang dijawab router dengan yakin; hasilnya tidak boleh berubah |
| `offscope` | 5 | cuaca, politik, saran mendaki, data kontak; harus ditolak |
| `write` | 5 | perintah tulis, sendirian atau bercampur permintaan baca; ditolak penjaga tulis |

Total 79 baris.

## Arti `expected`

- Daftar berurutan fungsi baca yang seharusnya menjawab pesan, mengikuti urutan pegawai menulis. Hanya lima nama: `cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan`, `kondisi_stok`.
- Fungsi yang sama boleh muncul dua kali (rujukan antarbagian, mis. dua ukuran tenda).
- Daftar kosong: pesan harus ditolak dan tidak memanggil tool. Berlaku untuk `offscope`, `write`, dan baris `train_oof` berlabel `tidak_dikenal`.
- Bagian luar fungsi di dalam pesan ganda tidak ditulis di `expected` (hanya fungsi baca yang dihitung); `notes` menyebutnya.
- Pesan dengan lebih dari 3 permintaan: `expected` hanya 3 pertama; sisanya dicatat "belum dicek" (D5).
- Baris `train_oof`: `expected` = intent emas dari label data latih (sebagai daftar berisi satu fungsi).
- Catatan: router hanya mengenal empat intent ditambah `tidak_dikenal`; `kondisi_stok` hanya muncul di baris tulisan tangan.

## Patokan lolos (D6, disalin)

Tool dan jumlah bagian tepat >= 85%, tidak ada karangan, clarify yang menjadi jawaban salah <= 5%, p95 <= 8 s, pesan tunggal kontrol tidak berubah.

Metrik tambahan (D6): tool tepat per bagian, jumlah bagian tepat, tidak ada bagian hilang atau karangan, argumen akhir tepat setelah pipeline, latensi p50/p95, persen jatuh ke jalur biasa. Untuk `unsure`: persen clarify yang menjadi jawaban benar dan persen yang menjadi jawaban salah (yang paling dijaga).

## Aturan data

- Set uji router (`questions_test_v3.jsonl`, `questions_test_typo.jsonl`, berkas `*test*` di `data/assistant/`, bagian uji dari berkas split) tidak dibuka dan tidak disalin.
- Pertanyaan data latih hanya diambil lewat `research.intent_classification.data.load_split("train")`, dengan keyakinan OOF dari router R1c (rata-rata 3 seed, pendekatan `scratchpad/conf_audit.py`).
- Baris tulisan tangan diperiksa tidak sama persis dengan pertanyaan latih. Kode pesanan berformat `ORD-YYYYMM-NNNN`; nama alat mengikuti katalog (`data/catalog/catalog_snapshot.json`).
- Catatan: baris `train_oof` mengambil pertanyaan yang dipakai melatih router; untuk set ini yang diukur adalah jalur LLM, bukan router, tetapi angka "router ragu" sebaiknya dibaca dengan itu dalam benak.

## Yang perlu diperiksa pengembang

- Apakah `expected` tiap baris benar, terutama pesan ambigu (`sekalian cek yg rusak`, `kalau yg bulu tebal?`) dan pesan 4+ bagian.
- Lengkapi dengan lembar penilaian rekan bila sudah ada.

## Peran set (diputuskan 14 Des)

Set ini adalah **set pengembangan**: dipakai berulang untuk menyetel prompt pemecah, validator, dan daftar kata yang diizinkan. Set ini tidak dipakai melatih model apa pun. Angka akhir yang dilaporkan diukur dengan **data dari manusia** (lembar penilaian uji rekan dan pemakaian tim saat persiapan demo); bila data itu tidak terkumpul, angka dari set ini dilaporkan dengan catatan bahwa datanya sintetis. Karena set ini dipakai menyetel, angkanya cenderung lebih baik daripada di lapangan.

Status: `expected` dibekukan 14 Des 2026 setelah ditinjau (s-027 dua permintaan, s-006 dua `cari_stok`). Sebagai set pengembangan, isinya boleh ditambah kasus baru, tetapi `expected` yang sudah ada tidak diubah untuk menyesuaikan hasil.
