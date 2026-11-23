# Aturan Pelabelan Data Chat untuk Ekstraksi Pesanan

Dokumen ini untuk AI Engineering. Isinya cara memberi label (kunci jawaban) pada data mentah chat WhatsApp dari DS, supaya data bisa dipakai melatih dan menguji ekstraksi chat dan pencocokan nama alat.

Status: usulan awal, belum disepakati. Bagian "Belum diputuskan" (bagian 8) perlu dijawab sebelum pelabelan massal dimulai. Dibuat 2026-11-17.

**Riwayat aturan:** `v0.2` (2026-11-23) menyesuaikan nama field dan aturan dengan kontrak API 0.2.0: `text` menjadi `chat_text`, `matched_item_id` menjadi `item_id`, `return_date` selalu null dengan durasi di `mentioned_duration_days`, `customer_phone` ditambahkan, jumlah kosong dan ukuran terpisah diputuskan, dan daftar alat memakai snapshot katalog.

## 1. Tujuan dan prinsip

- Label adalah **kunci jawaban**: hasil ekstraksi yang benar untuk tiap chat. Dipakai untuk melatih Model A dan B, dan menguji seluruh alur ekstraksi.
- **Aturan ditulis dulu, baru melabeli.** Aturan di dokumen ini disepakati sebelum pelabelan massal, supaya label konsisten.
- **Label dibuat tanpa melihat hasil model.** Kalau label disesuaikan dengan apa yang mudah dibaca parser, akurasi terlihat lebih tinggi dari kenyataan.
- **Label diberikan pada teks apa adanya.** Salah ketik, singkatan, dan huruf kapital di chat tidak diperbaiki di `raw_name`.
- Tidak ada data pribadi pelanggan di data maupun di label. Data dari DS harus fiktif.

## 2. Masukan dari DS

Satu chat per baris dalam JSONL. Baris ini adalah format dataset, bukan payload API. Pemetaan ke request `POST /v1/extract-order` (kontrak 0.2.0): `text` menjadi `chat_text`, `today` tetap `today` (opsional di kontrak), lalu `catalog` dan `catalog_version` diambil dari snapshot katalog (`data/catalog/catalog_snapshot.json`, tanpa field `is_active`, `price_*` boleh disertakan atau dibuang).

| Field | Wajib | Isi |
| --- | --- | --- |
| `id` | ya | Pengenal unik chat |
| `today` | ya | Tanggal chat itu "ditulis", format YYYY-MM-DD, acuan tanggal relatif |
| `kind` | ya | `format_toko` (mengikuti formulir toko) atau `casual` (tidak mengikuti formulir) |
| `text` | ya | Isi chat mentah, termasuk baris baru. Tanggal di teks bebas, format toko DD-MM-YYYY |
| `tags` | tidak | Jenis edge case yang sengaja dimasukkan DS (daftar di bawah) |
| `order` | tidak | Pesanan di balik chat, bila DS membuat chat dari pesanan yang sudah ada (struktur di bawah) |

**Tag dari DS:** `qty_format` (jumlah ditulis beragam), `qty_vs_size` (ukuran atau kapasitas bisa tertukar dengan jumlah), `singkatan`, `typo`, `atribut_kosong`, `tanggal_variasi`, `tanggal_hilang`, `judul_diubah` (judul isian formulir diubah pelanggan), `item_tidak_ada` (barang tidak ada di master data), `casual`. Tag hanya petunjuk jenis kasus. Labeler tetap boleh menambah tag, mis. `tanggal_hilang` bila tanggal ternyata tidak jelas (lihat 4.2).

**Struktur `order` (bantuan dari DS, bukan label):**

| Field | Isi |
| --- | --- |
| `customer_name` | Nama fiktif, sama dengan di chat |
| `pickup_date` | YYYY-MM-DD |
| `return_date` | YYYY-MM-DD, hanya jika chat menyebutnya. Tidak ada untuk chat format toko |
| `items[].nama` | **Nama resmi** alat di TiDB, bukan teks chat |
| `items[].jumlah` | Angka, atau null jika tidak ditulis di chat |
| `items[].catatan` | `tidak_ada` jika barang tidak ada di TiDB. Pada kasus ini `nama` diisi teks persis seperti ditulis di chat |

**Pemetaan `order` ke label (titik awal, tetap diperiksa terhadap teks):**

| `order` | Label | Catatan |
| --- | --- | --- |
| `customer_name`, `pickup_date` | field yang sama | Langsung dipakai |
| `return_date` | `mentioned_duration_days` | `return_date` pada label selalu null. Durasi dihitung dari `pickup_date` sampai tanggal kembali (lihat 4.2). Hanya 33 chat (semuanya casual) yang punya `return_date` di `order` |
| `items[].nama` | `item_id` | Cari id-nya di snapshot katalog dari nama resmi. `raw_name` **bukan** dari sini, `raw_name` diambil dari teks chat |
| `items[].jumlah` | `quantity` | Langsung dipakai |
| `items[].catatan` = `tidak_ada` | `item_id` null, `note` = `tidak_ada` | `raw_name` dari teks chat |
| (tidak ada di `order`) | `raw_name`, `attribute` | Selalu diisi dari teks chat |

Jika `order` ada, jadikan titik awal label, lalu tetap periksa terhadap teks chat. Jika tidak ada, label dibuat dari teks. Jika `order` dan teks chat bertentangan, teks chat yang benar, dan catat chat itu untuk dilaporkan ke DS.

## 3. Bentuk label

Label disimpan di field `label` pada baris yang sama (atau file terpisah dengan `id` yang sama), dan setiap perubahan aturan menaikkan `label_version`.

| Field | Tipe | Aturan singkat |
| --- | --- | --- |
| `customer_name` | string atau null | Nama sesuai yang tertulis. Null jika tidak ada |
| `pickup_date` | tanggal (YYYY-MM-DD) atau null | Lihat 4.2 |
| `return_date` | null | **Selalu null** (kontrak 0.2.0: AI tidak mengisi tanggal kembali, staf yang menentukan) |
| `mentioned_duration_days` | angka atau null | Lama sewa yang disebut di chat. Lihat 4.2 |
| `customer_phone` | string atau null | Nomor yang tertulis di chat, apa adanya. Null jika tidak ada. Data DS fiktif |
| `items` | daftar | Satu objek per baris barang yang diminta |
| `items[].raw_name` | string | Nama barang seperti tertulis. Lihat 4.3 |
| `items[].quantity` | angka atau null | Jumlah yang tertulis. Null jika tidak ditulis |
| `items[].attribute` | string atau null | Ukuran atau kapasitas tertulis terpisah, bukan jumlah. Lihat 4.4 |
| `items[].item_id` | string atau null | Id item dari snapshot katalog (nama field sama dengan respons di kontrak). Null jika tidak ada di daftar alat |
| `items[].note` | string, opsional | `ambigu` atau `tidak_ada` bila `item_id` null |
| `label_version` | string | Versi aturan yang dipakai |

`flags` per item dan `warnings` draf pada respons **tidak dilabel manual**, karena diturunkan dari label: `QUANTITY_MISSING` saat `quantity` null, `ITEM_NOT_FOUND` saat `item_id` null dengan `note` = `tidak_ada`, `NAME_MISSING` saat `customer_name` null. `ATTRIBUTE_MISSING` belum punya aturan turunan (bergantung item mana yang membutuhkan ukuran), diputuskan saat flag dievaluasi.

## 4. Aturan per field

### 4.1 Nama

- Salin sesuai chat. Huruf kapital dibiarkan (`ARYA`), normalisasi dilakukan oleh sistem.
- Format toko menaruh nama setelah `Nama (nama sesuai nomor yg wa):`. Jika kosong, null.

### 4.2 Tanggal ambil dan tanggal kembali

- Format toko ditulis DD-MM-YYYY. Tanggal lain (`21/10/2026`, `21 Oktober`) dikonversi ke YYYY-MM-DD.
- Semua tanggal di label dan di `order` memakai YYYY-MM-DD, sesuai kontrak API. Teks chat tetap ditulis apa adanya.
- Urutan angka selalu **hari lalu bulan** (`05/06/2026` = 5 Juni), bukan bulan lalu hari. *(usulan)*
- Tanggal tanpa tahun (`21 Oktober`): tahun diambil dari `today`. Jika tanggalnya sudah lewat dari `today`, pakai tahun berikutnya. *(usulan)*
- Nama bulan singkat (`21 Okt`) dan tahun dua digit (`21-10-26`, dibaca 2026) dikonversi dengan cara yang sama. *(usulan)*
- Tanggal relatif (`besok`, `Jumat`) dihitung dari `today`. Nama hari tanpa keterangan lain dibaca sebagai hari tersebut yang **terdekat, mulai dari `today`**. Jika `today` jatuh di hari yang sama (mis. `today` Jumat dan chat menulis "Jumat"), tanggalnya adalah `today` itu sendiri (diambil hari itu juga). Diputuskan 2026-11-17.
- Tanggal tidak ada atau tidak jelas: null, dan tambahkan catatan `tanggal_hilang` di `tags`.
- `return_date` pada label **selalu null**, termasuk chat format toko (booking WhatsApp belum komitmen, tanggal kembali diisi saat pengambilan) dan chat casual yang menyebut tanggal kembali.
- `mentioned_duration_days` diisi jika chat menyebut lama sewa atau tanggal kembali. Jika chat menulis jumlah hari langsung (`3 hari`), pakai angka itu. Jika menulis tanggal kembali, hitung inklusif dari `pickup_date`, mengikuti contoh kontrak: 29 November sampai 1 Desember = 3. Tidak disebut: null. Chat dengan `order.return_date` (33 chat casual) dikonversi dengan aturan ini.
- **Jam ambil tidak dilabeli**, walaupun muncul di teks.

### 4.3 Barang: `raw_name`

- Satu baris bernomor atau satu barang yang disebut di chat adalah satu entri di `items`.
- `raw_name` adalah teks nama seperti tertulis, **termasuk kapasitas atau ukuran yang menyatu dalam nama** (`tenda kap 4`, `carrier 60L`).
- Jumlah dan tanda kurung jumlah tidak masuk `raw_name` (`tenda kap 4 (1)` menjadi `tenda kap 4`).
- Salah ketik tidak dibetulkan (`refil gass` tetap `refil gass`).
- Barang yang disebut dua kali tetap dua entri, tidak digabung.
- Pertanyaan atau komentar bukan barang (misalnya "kompor ada?") tidak dibuat entri, kecuali diputuskan lain di bagian 8.

### 4.4 Jumlah dan atribut

- `quantity` adalah angka yang jelas dimaksud sebagai jumlah: `(1)`, `x2`, `2x`, `2 buah`, `dua`. Kata dibaca sebagai angka.
- Tidak ada jumlah tertulis: null. Sistem tidak menebak nilai bawaan, dan menandai item dengan `QUANTITY_MISSING` (diputuskan 2026-11-23).
- Angka di dalam kurung yang berupa ukuran (`(3x3)`) **bukan jumlah**. Isi ke `attribute`, dan `quantity` null bila jumlah memang tidak ditulis.
- Kapasitas atau ukuran yang menyatu dalam nama (`kap 4`, `60L`) tetap di `raw_name`, `attribute` null.
- Contoh: `Flyseet (3x3)` menjadi `raw_name` = `Flyseet`, `attribute` = `3x3`, `quantity` = null.

### 4.5 Pencocokan ke `item_id`

- Pilih `item_id` dari snapshot katalog (`data/catalog/catalog_snapshot.json`, diekspor dari TiDB oleh `scripts/export_catalog.py`) yang paling tepat. Ukuran dan kapasitas ikut menentukan item: kolom `capacity` di katalog (mis. `60 Liter`, `3x3 m`, `4-5 Orang`) dicocokkan dengan angka di nama mentah.
- Barang yang jelas tidak ada di daftar: `item_id` null dan `note` = `tidak_ada`.
- Dua item sama-sama masuk akal dan teks tidak cukup menentukan: `item_id` null dan `note` = `ambigu`, lalu dibahas.
- **Pengecualian untuk data DS (diputuskan 2026-11-23):** label DS dipakai apa adanya dan **tidak diubah menjadi `ambigu`**. Teks nama yang sama persis dilabeli DS ke dua alat berbeda pada 23 dari 610 teks unik (mis. `tenda kap 4`: 14× `TND-03`, 9× `TND-04`), karena katalog punya alat berkapasitas sama. Baris seperti itu ditandai sebagai irisan `ambigu` pada evaluasi dan dinilai dengan top-3 (lihat `docs/chat_extraction/experiment_sheet.md` 3.4 poin 9). Aturan `ambigu` di atas berlaku untuk label yang dibuat manual.
- Singkatan toko dipakai sesuai alias yang sudah terverifikasi (misalnya `SB` = sleeping bag). Alias baru yang belum pasti ditandai untuk divalidasi dengan toko.

## 5. Contoh

Chat (dari contoh format toko, nama fiktif):

```text
Nama (nama sesuai nomor yg wa): ARYA
tanggal ambil dan kisaran jam ambil barang: 21-10-2026
1. tenda kap 4 (1)
2. sepatu
4. SB (1)
7. Flyseet (3x3)
```

Label dengan `today` = 2026-10-19:

| Field | Isi |
| --- | --- |
| `customer_name` | `ARYA` |
| `pickup_date` | `2026-10-21` |
| `return_date` | null |
| item 1 | `raw_name` = `tenda kap 4`, `quantity` = 1, `attribute` = null, `item_id` = id Tenda kapasitas 4 |
| item 2 | `raw_name` = `sepatu`, `quantity` = null, `attribute` = null, `item_id` = id Sepatu |
| item 4 | `raw_name` = `SB`, `quantity` = 1, `attribute` = null, `item_id` = id Sleeping bag |
| item 7 | `raw_name` = `Flyseet`, `quantity` = null, `attribute` = `3x3`, `item_id` = id Flysheet 3x3 |

## 6. Proses pelabelan

1. Sepakati aturan di dokumen ini, termasuk bagian 8.
2. Siapkan data mentah dari DS dan kunci set uji. Pembagian *(usulan)*: 70:15:15 per `id` chat (latih, validasi, uji), stratifikasi menurut `kind` dan ada tidaknya item `tidak_ada`, seed tetap, hasilnya disimpan sebagai file daftar `id`. Set uji tidak dipakai melatih atau menyetel.
3. **Pra-label otomatis** dengan parser aturan untuk mengisi label sementara pada chat format toko.
4. **Periksa dan koreksi manual.** Pencocokan nama ke `item_id` selalu diputuskan manusia, bukan diambil dari tebakan model.
5. **Pelabelan ganda** pada sebagian sampel (mis. 10 sampai 20 persen) oleh dua orang berbeda, lalu hitung seberapa sering sama. Jika sering beda, aturan perlu diperjelas.
6. Setiap perubahan aturan: catat, naikkan `label_version`, dan periksa ulang label yang terpengaruh.

## 7. Pemeriksaan kualitas

- JSON valid, dan semua `item_id` ada di snapshot katalog atau bernilai null.
- Tidak ada chat tanpa label di set uji.
- Distribusi `tags` dan `kind` sesuai permintaan ke DS (sekitar sepertiga casual).
- Item yang jarang disewa tetap punya beberapa contoh.
- Tidak ada nama, nomor telepon, atau alamat asli.

## 8. Belum diputuskan

- [ ] Aturan tanggal bertanda *(usulan)* di bagian 4.2: urutan hari-bulan, tahun yang hilang, bulan singkat, tahun dua digit.
- [x] Ukuran dan kapasitas: **terjawab 2026-11-23.** Di katalog `capacity` adalah kolom terpisah dan sebagian juga ada di nama. Pada respons, ukuran yang ditulis terpisah di chat masuk ke `attribute` (aturan 4.4 berlaku), dan ukuran yang menyatu dalam nama tetap di `raw_name`.
- [ ] Pertanyaan di chat casual ("kompor ada?"): dihitung barang atau tidak.
- [ ] Alias toko selain `SB` dan `kap`: perlu divalidasi dengan pemilik toko.
- [x] Jumlah kosong: **terjawab 2026-11-23.** `quantity` null dengan flag `QUANTITY_MISSING`, tidak ditebak 1.
- [x] Kata bilangan (`satu`, `dua`) dibaca sebagai angka, hanya di awal atau akhir baris, bukan di tengah nama. **Terjawab 2026-11-23.**
- [x] Label DS yang ambigu (teks sama, alat berbeda): dipakai apa adanya, dinilai sebagai irisan `ambigu` dengan top-3. **Terjawab 2026-11-23.**
- [ ] Siapa yang melabeli dan berapa orang untuk pelabelan ganda.
