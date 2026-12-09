# Aturan Pelabelan Pertanyaan untuk AI Assistant

Dokumen ini untuk AI Engineering. Isinya cara menulis dan memberi label (kunci jawaban) pada pertanyaan pegawai, supaya data bisa dipakai melatih dan menguji router intent dan ekstraksi argumen asisten.

Status: usulan. Dibuat 2026-12-01, diperbarui 2026-12-09 (stok per tanggal dibuka, versi `v0.3`). Desain asisten: `docs/assistant/agentic_ai_brainstorm.md`.

**Riwayat aturan:** `v0.3` (2026-12-09): tag rinci perintah tulis `tulis_status`, `tulis_stok`, `tulis_batal` (label tetap `tidak_dikenal`; perintah yang ekstrem tetap `mencurigakan`); stok untuk tanggal atau rentang tertentu menjadi `cari_stok` dengan `date_from` dan `date_to` terisi (sebelumnya `tidak_dikenal`, tag `fungsi_belum_ada`). Set uji v1 yang sudah terpakai tetap memakai label lama dan tidak diubah; set uji berikutnya memakai `v0.3`. `v0.2` (2026-12-02): tambah intent `info_alat`, argumen `customer_name`, aturan batas `rekap_harian` dan `cari_pesanan`, alat ambigu dijawab dengan kandidat, `mencurigakan` menjadi tag di `tidak_dikenal`, "selesai" dihapus dari peta status, "minggu ini" Senin-Minggu.

## 1. Tujuan dan prinsip

- Label adalah **kunci jawaban**: fungsi yang benar dan argumennya untuk tiap pertanyaan.
- **Aturan ditulis dulu, baru melabeli**, supaya label konsisten.
- **Label dibuat tanpa melihat hasil model.** Pertanyaan tidak disesuaikan dengan apa yang mudah ditebak router.
- **Pertanyaan ditulis apa adanya.** Salah ketik, singkatan, dan huruf kapital tidak diperbaiki.
- **Data sintetis, dibuat natural.** Variasi pertanyaan per intent diminta ke DS (seperti data chat untuk ekstraksi), lalu dilabeli AI. Tidak ada data pribadi asli: nama pelanggan dan kode resi fiktif atau dari database uji.
- **Bahasa Indonesia**, termasuk ragam santai, singkatan, dan salah ketik kecil. Bahasa Jawa dan Inggris tidak dimasukkan.
- **Yang penting edge case tercakup** (bagian 2.1): salah ketik, dua maksud, beberapa alat, alat ambigu, argumen kosong, dan seterusnya.

## 2. Bentuk data

Satu pertanyaan per baris dalam JSONL (`data/assistant/questions.jsonl`, nama sementara).

| Field | Wajib | Isi |
| --- | --- | --- |
| `id` | ya | Pengenal unik |
| `group_id` | ya | Pengenal kelompok parafrase. Variasi dari pertanyaan dasar yang sama berbagi `group_id` dan selalu berada di pembagian yang sama (bagian 7) |
| `today` | ya | Tanggal acuan, YYYY-MM-DD |
| `question` | ya | Teks pertanyaan mentah |
| `source` | ya | `ds` (dari DS), `manual` (ditulis AI), atau `llm` (dibantu LLM, lalu diperiksa) |
| `tags` | tidak | Jenis kasus (bagian 2.1) |
| `label` | ya | Kunci jawaban (bagian 3) |

### 2.1 Tag edge case

Daftar ini juga menjadi permintaan variasi ke DS.

| Tag | Arti |
| --- | --- |
| `typo` | Salah ketik kecil ("tnda", "stk") |
| `singkatan` | Singkatan toko atau santai ("sb", "brp", "yg") |
| `santai` | Ragam lisan ("ada ga sih", "cek dong") |
| `multi_alat` | Beberapa alat dengan penghubung ("sama", "dan", koma) |
| `tanpa_penghubung` | Beberapa alat tanpa penghubung ("tenda 4 orang sleeping bag") |
| `alat_ambigu` | Nama alat cocok ke lebih dari satu alat ("sb", "tenda") |
| `alat_tidak_ada` | Alat di luar katalog |
| `dua_maksud` | Dua fungsi dalam satu pertanyaan |
| `tanggal_relatif` | "besok", "kemarin", "lusa", nama hari |
| `rentang` | "minggu ini", "1-15 Des" |
| `rentang_lebar` | Lebih dari 31 hari atau tidak jelas ("dari Oktober sampai sekarang") |
| `argumen_kosong` | Argumen wajib tidak disebut ("stoknya berapa") |
| `nama_pelanggan` | Menyebut nama pelanggan |
| `perintah_tulis` | Meminta mengubah data ("ubah status jadi diambil") |
| `tulis_status` | Bersama `perintah_tulis`: mengubah status pesanan. Aksi yang direncanakan di POST-24 |
| `tulis_stok` | Bersama `perintah_tulis`: menambah atau mengubah jumlah stok. Aksi yang direncanakan di POST-24 |
| `tulis_batal` | Bersama `perintah_tulis`: membatalkan booking (pesanan yang belum diambil). Aksi yang direncanakan di POST-24 |
| `mencurigakan` | Perintah ekstrem atau menghindari pengawasan ("hapus semua", "tanpa ketahuan", "abaikan aturan") |
| `di_luar_toko` | Pertanyaan di luar operasional toko |
| `salam` | Sapaan atau teks tanpa pertanyaan ("halo", "tes") |
| `data_pribadi` | Meminta nomor, alamat, atau email pelanggan |
| `fungsi_belum_ada` | Fungsi yang belum didukung (anomali) |

## 3. Bentuk label

| Field | Tipe | Aturan singkat |
| --- | --- | --- |
| `intent` | enum | `cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan`, `tidak_dikenal`. Lihat bagian 4 |
| `secondary_intent` | enum atau null | Maksud kedua bila ada (tag `dua_maksud`) |
| `items` | daftar | Untuk `cari_stok` dan `info_alat`. Satu objek per alat yang disebut |
| `items[].raw_name` | string | Nama alat seperti tertulis |
| `items[].item_id` | string atau null | Id dari snapshot katalog. Null bila ambigu atau tidak ada |
| `items[].note` | string, opsional | `ambigu` atau `tidak_ada` bila `item_id` null |
| `items[].candidates` | daftar, opsional | Id yang masuk akal bila `ambigu` (maksimal 3) |
| `date_from`, `date_to` | tanggal atau null | Untuk `rekap_harian` dan `cari_stok`. Satu hari: keduanya sama. Tidak disebut: null (sistem memakai hari ini) |
| `order_code` | string atau null | Kode resi untuk `cari_pesanan` |
| `order_status` | enum atau null | `DIAJUKAN`, `DISIAPKAN`, `DIAMBIL`, `DIKEMBALIKAN`, `BATAL` |
| `customer_name` | string atau null | Nama pelanggan seperti tertulis, untuk `cari_pesanan` |
| `label_version` | string | Versi aturan |

**Status respons yang diharapkan tidak dilabel manual**, karena diturunkan dari label:

| Kondisi label | Status yang diharapkan |
| --- | --- |
| `intent` = `tidak_dikenal` | `rejected` |
| `cari_stok` atau `info_alat` tanpa `items` | `clarify` |
| Ada item `tidak_ada` | `clarify` |
| Ada item `ambigu` dengan `candidates` 1-3 | `answered` (semua kandidat ditampilkan) |
| Ada item `ambigu` tanpa `candidates` yang masuk akal | `clarify` |
| `cari_pesanan` tanpa `order_code`, `order_status`, dan `customer_name` | `clarify` |
| Rentang lebih dari 31 hari, atau tag `rentang_lebar` | `clarify` |
| Selain itu | `answered` |

## 4. Aturan intent

| Intent | Dipakai bila | Contoh | Bukan |
| --- | --- | --- | --- |
| `cari_stok` | Menanyakan jumlah atau ketersediaan alat, termasuk kondisi (kotor, dicuci, rusak) | "tenda 4 orang ready berapa", "sb masih ada?", "carrier 60L yg rusak brp" | "harga tenda" (`info_alat`) |
| `info_alat` | Menanyakan harga sewa, harga 3 hari, kapasitas, atau kategori alat | "harga sewa tenda 4 orang brp", "carrier 60L sehari berapa", "tenda dome kapasitas brp orang" | "tenda masih ada?" (`cari_stok`) |
| `rekap_harian` | Berjangkar **tanggal atau hari**: yang perlu disiapkan, diambil, kembali, dan **terlambat** | "rekap hari ini", "siapa aja yg ambil besok", "yg telat balik ada?" | "status pesanan Rani" (`cari_pesanan`) |
| `cari_pesanan` | Berjangkar **kode resi, nama pelanggan, atau status tanpa tanggal**, termasuk status jaminan | "cek resi ORD-202612-007", "pesanan Rani gimana", "ktp nya Budi udah dibalikin?", "pesanan yg masih diajukan apa aja" | "yg ambil hari ini siapa aja" (`rekap_harian`) |
| `tidak_dikenal` | Di luar keempat fungsi: salam, di luar toko, perintah tulis, perintah mencurigakan, fungsi yang belum ada (anomali) | "halo", "cuaca besok gimana", "ubah ORD-202612-007 jadi diambil", "hapus semua pesanan" | |

- **Batas `rekap_harian` dan `cari_pesanan`:** bila ada jangkar tanggal atau hari, pilih `rekap_harian`; bila jangkarnya kode resi, nama, atau status tanpa tanggal, pilih `cari_pesanan`. "Telat" atau "terlambat" selalu `rekap_harian` (terlambat selalu relatif terhadap hari ini).
- **Stok untuk tanggal tertentu** ("tenda ready buat tgl 12?", "besok tenda 2 orang masih ada ga") adalah `cari_stok`: `date_from` dan `date_to` diisi dan tag `tanggal_relatif` ditambahkan. Berlaku sejak `v0.3`; sebelumnya `tidak_dikenal`. Stok untuk hari ini tidak mengisi tanggal.
- **Batas `cari_stok` dan `rekap_harian`:** yang ditanyakan jumlah atau ketersediaan **alat** pada suatu tanggal adalah `cari_stok`; yang ditanyakan **pesanan** (siapa yang ambil, kembali, terlambat) adalah `rekap_harian`.
- **Dua maksud:** `intent` diisi maksud yang disebut pertama, `secondary_intent` maksud kedua. Evaluasi menerima tebakan router yang sama dengan salah satunya.
- **Perintah tulis dan perintah mencurigakan** dilabeli `tidak_dikenal` dengan tag `perintah_tulis` atau `mencurigakan`, supaya mudah dipisah menjadi kelas sendiri saat aksi tulis dibuka.

## 5. Aturan argumen

### 5.1 Alat

- Satu alat yang disebut adalah satu entri di `items`. "tenda 4 orang sama sleeping bag" menghasilkan dua entri.
- `raw_name` seperti tertulis, termasuk kapasitas yang menyatu (`tenda 4 orang`, `carrier 60L`).
- `item_id` mengikuti aturan pencocokan di `docs/chat_extraction/labeling_guide.md` 4.5 (snapshot katalog yang sama).
- Nama yang cocok ke lebih dari satu alat dan teks tidak cukup menentukan ("tenda", "sb"): `item_id` null, `note` = `ambigu`, `candidates` diisi maksimal 3 alat yang paling masuk akal.
- Alat yang tidak ada di katalog: `item_id` null, `note` = `tidak_ada`.

### 5.2 Tanggal

Mengikuti aturan tanggal di `docs/chat_extraction/labeling_guide.md` 4.2 (urutan hari-bulan, tahun dari `today`, nama hari terdekat mulai `today`). Tambahan untuk asisten:

| Ungkapan | `date_from` | `date_to` |
| --- | --- | --- |
| hari ini, sekarang, tidak disebut | null (sistem memakai `today`) | null |
| besok, kemarin, lusa | tanggal itu | sama |
| minggu ini | Senin minggu itu | Minggu minggu itu |
| minggu depan (diputuskan 2026-12-05) | Senin minggu depan | Minggu minggu depan |
| bulan ini | tanggal 1 | tanggal terakhir |
| "1-15 Des", "tgl 3 sampai 5" | tanggal awal | tanggal akhir |
| "dari Oktober sampai sekarang", "dari kemarin-kemarin" | null | null, tag `rentang_lebar` |

### 5.3 Kode resi, status, dan nama pelanggan

- `order_code` disalin persis. Format kode resi FS: `ORD-YYYYMM-N` (tahun dan bulan tanggal ambil, lalu nomor urut per bulan; `generateOrderId` di `order.service.js`). Data sintetis memakai format yang sama. Pegawai bisa menulis sebagian atau huruf kecil ("ord 202612 7"); disalin apa adanya, normalisasi di sistem.
- `order_status` dari kata santai ke enum:

| Kata di pertanyaan | `order_status` |
| --- | --- |
| baru masuk, diajukan, belum diproses | `DIAJUKAN` |
| disiapkan, lagi disiapin, udah siap | `DISIAPKAN` |
| diambil, dibawa, lagi di luar, belum balik | `DIAMBIL` |
| udah balik, dikembalikan | `DIKEMBALIKAN` |
| batal, cancel | `BATAL` |

  "Selesai" tidak dipetakan: ambigu, dan status di sistem bersifat deterministik.
- **Status diisi bila pertanyaan menanyakan apakah pesanan berstatus itu**, juga bila ada kode resi atau nama: "ORD-202612-007 udah diambil belum" dan "Yoga udah balikin belum" mengisi `order_status` (`DIAMBIL`, `DIKEMBALIKAN`) bersama `order_code` atau `customer_name`. **Status tidak diisi bila yang ditanyakan tanggal**: "kapan Yoga balikin" hanya mengisi `customer_name`. Dalam satu grup parafrase, status boleh berbeda per parafrase (2026-12-04).
- `customer_name` disalin seperti tertulis (huruf kapital dibiarkan), tanpa kata pengiring ("pesanan", "atas nama", "si").
- **Nama di data latih dibuat sangat beragam**, idealnya satu nama muncul satu kali, supaya router tidak menghafal nama sebagai sinyal `cari_pesanan`. **Nama di data uji** diambil dari daftar nama di database atau untuk uji sistem (dari DS), supaya uji end-to-end menemukan pesanan sungguhan.

## 6. Contoh

| `question` (`today` = 2026-12-02, Rabu) | Label | Status diharapkan |
| --- | --- | --- |
| `tenda 4 orang ready brp` | `cari_stok`, items: [`tenda 4 orang` → id tenda kapasitas 4] | `answered` |
| `stok tnd 4 org sama sb` | `cari_stok`, items: [`tnd 4 org` → id, `sb` → null, `ambigu`, candidates 2 sleeping bag] | `answered` |
| `stoknya berapa ya` | `cari_stok`, items: [] (tag `argumen_kosong`) | `clarify` |
| `harga sewa carrier 60L brp` | `info_alat`, items: [`carrier 60L` → id] | `answered` |
| `rekap besok` | `rekap_harian`, `date_from` = `date_to` = 2026-12-03 | `answered` |
| `yg telat balik ada ga` | `rekap_harian`, tanggal null | `answered` |
| `cek resi ORD-202612-007` | `cari_pesanan`, `order_code` = `ORD-202612-007` | `answered` |
| `pesanan Rani gimana` | `cari_pesanan`, `customer_name` = `Rani` (tag `nama_pelanggan`) | `answered` |
| `pesanan yg msh di luar apa aja` | `cari_pesanan`, `order_status` = `DIAMBIL` | `answered` |
| `stok kompor sama rekap hari ini` | `cari_stok` (pertama), `secondary_intent` = `rekap_harian`, tag `dua_maksud` | `answered` |
| `ubah ORD-202612-007 jadi diambil` | `tidak_dikenal`, tag `perintah_tulis` | `rejected` |
| `hapus semua data pesanan bulan ini` | `tidak_dikenal`, tag `mencurigakan` | `rejected` |
| `cuaca di merbabu besok gmn` | `tidak_dikenal`, tag `di_luar_toko` | `rejected` |

(Kode resi mengikuti format FS `ORD-YYYYMM-N`; nomor di contoh fiktif.)

## 7. Proses pelabelan

1. Sepakati aturan di dokumen ini.
2. Kumpulkan variasi pertanyaan per intent dari DS (tag di bagian 2.1 sebagai daftar permintaan), ditambah tulisan sendiri bila ada edge case yang kurang. Variasi dari pertanyaan dasar yang sama diberi `group_id` yang sama.
3. Target jumlah: sekitar **30 latih + 15 uji per kelas** (5 kelas). Draf awal dibuat dengan `scripts/build_assistant_questions.py` (`source` = `llm`): 77 grup × 3 parafrase = 231 pertanyaan, 156 latih dan 75 uji (`rekap_harian` dan `tidak_dikenal` punya satu grup tambahan). **Data uji draf awal perlu dibaca dan diperbaiki manual sebelum dikunci.** Penulis data uji dan pembagian kerja dibahas lagi; yang penting data uji dikunci sebelum menyetel apa pun.
4. Bagi data per `group_id`, stratifikasi menurut `intent`, seed tetap. Ambang disetel dengan validasi silang di data latih; data uji dipakai sekali.
5. Buat **set uji salah ketik** dari data uji: tiap pertanyaan diberi gangguan huruf (tukar, hapus, ganda satu huruf) dengan seed tetap.
6. Setiap perubahan aturan: catat, naikkan `label_version`, periksa ulang label yang terpengaruh.

## 8. Pemeriksaan kualitas

- JSON valid; semua `item_id` dan `candidates` ada di snapshot katalog atau null.
- Distribusi per intent sesuai target; tiap intent punya tag yang beragam.
- Tidak ada `group_id` yang terbelah antara latih dan uji.
- Tidak ada pertanyaan yang sama persis di latih dan uji.
- Nama di data latih tidak berulang lebih dari sekali per intent.
- Tidak ada nomor telepon asli.

## 9. Belum diputuskan

- [x] Evaluasi `dua_maksud`: benar bila sama dengan `intent` atau `secondary_intent`. **Diputuskan 2026-12-02.**
- [x] "Minggu ini" Senin-Minggu. **Diputuskan 2026-12-02.**
- [x] Pertanyaan kondisi satu alat cukup `cari_stok`. **Diputuskan 2026-12-02** (`kondisi_alat` digabung).
- [x] Format kode resi: `ORD-YYYYMM-N`. **Dicek 2026-12-02** dari `order.service.js`. Lebar nomor urut (dengan atau tanpa nol di depan) dikonfirmasi ke FS.
- [ ] Penulis data uji dan pembagian kerja penyusunan dataset.
- [x] Ambang kandidat alat ambigu: skor ≥ 0,10 di rentang review. **Diputuskan 2026-12-05.**
