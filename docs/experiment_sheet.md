# Rencana Eksperimen: Ekstraksi Chat dan Pencocokan Nama Alat

Dokumen ini melengkapi "Draf Implementasi AI di MVP". Isinya cara membandingkan pendekatan pencocokan nama alat dan ekstraksi chat pada data Sabana, supaya keputusan model diambil dari hasil uji, bukan dari penilaian teori.

Status: usulan, belum disepakati. Bagian bertanda **(isi tim)** diisi oleh pemiliknya, karena belum ada dasar untuk menebaknya.

## 1. Tujuan

1. Memilih pendekatan pencocokan nama alat yang akurasinya layak untuk MVP.
2. Memastikan ekstraksi chat secara keseluruhan (nama alat, jumlah, tanggal) menghasilkan draf yang cukup benar sehingga pegawai hanya perlu mengoreksi sedikit.
3. Mengisi tabel perbandingan model di README sabana-ai dengan angka yang bisa dipertanggungjawabkan.

"Layak" harus punya angka. Target di bagian 5 disepakati **sebelum** eksperimen dimulai, supaya hasilnya bisa dibaca sebagai lolos atau belum.

## 2. Yang dibandingkan

### 2.1 Pencocokan nama alat

| Kode | Pendekatan | Catatan |
| --- | --- | --- |
| F | Fuzzy matching (rapidfuzz) | Baseline termurah, tanpa training |
| A | Model A: TF-IDF karakter + regresi logistik | Dilatih dari contoh berlabel, himpunan item tertutup |
| B | Model B: pemeringkat berfitur | Kandidat dari fuzzy dan TF-IDF, classifier biner menilai pasangan. Pilihan classifier: regresi logistik, random forest, gradient boosting |
| E | Embedding (side quest) | Dikerjakan hanya jika waktu cukup. Model kandidat ada di dokumen utama |

### 2.2 Ekstraksi chat secara keseluruhan

| Kode | Konfigurasi | Tujuan perbandingan |
| --- | --- | --- |
| P | Parser aturan saja | Seberapa jauh aturan tanpa LLM |
| P+L | Parser aturan, LLM gratis hanya untuk bagian yang tidak terbaca | Seberapa besar LLM menambah akurasi, dan seberapa sering dipanggil |

Pencocokan nama alat pada 2.2 memakai pendekatan terbaik dari 2.1.

Catatan: pencocokan lewat LLM dengan katalog di prompt dan rekomendasi alat sedang ditahan, jadi tidak diuji di sini.

## 3. Data

### 3.1 Aturan data

- Tidak ada data pribadi pelanggan (nama, nomor WhatsApp, alamat) di data uji, repo, notebook, maupun log.
- Chat asli hanya boleh dipakai setelah dianonimkan. Jika izin data belum jelas, gunakan data sintetis dulu.
- Data uji disimpan terpisah dari data latih dan **tidak** dipakai untuk melatih atau menyetel parameter.

### 3.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah |
| --- | --- | --- | --- |
| Daftar alat | Nama item dari master data admin | Target pencocokan | (isi tim, dari Full Stack) |
| Contoh nama berlabel | Nama mentah dan item yang benar, termasuk alias, singkatan, salah ketik | Melatih A dan B, menyetel F | (isi tim) |
| Chat berlabel | Teks chat, lalu nama alat, jumlah, dan tanggal yang benar | Menguji ekstraksi end-to-end | (isi tim) |
| Chat sulit | Format tidak biasa, beberapa pesanan dalam satu chat, barang di luar daftar | Menguji batas | (isi tim) |

Usulan: mulai dari beberapa puluh chat berlabel dan tambah bertahap. Jumlah akhir ditentukan tim.

### 3.3 Pembagian data

1. **Data latih:** melatih dan menyetel A dan B (boleh pakai validasi silang di dalamnya).
2. **Data uji:** dipisah sejak awal dan dipakai sekali di tahap akhir untuk membandingkan pendekatan.
3. **Uji item baru:** sebagian item sengaja tidak dimasukkan ke data latih, lalu diuji. Ini membedakan A (perlu latih ulang untuk item baru) dari B (bisa menilai item baru).
4. **Uji barang di luar daftar:** nama yang memang tidak ada di daftar alat, untuk mengukur kemampuan menolak (ITEM_NOT_FOUND).

## 4. Metrik

### 4.1 Pencocokan nama alat

| Metrik | Arti |
| --- | --- |
| Akurasi top-1 | Kandidat teratas benar |
| Akurasi top-3 | Jawaban benar ada di 3 kandidat teratas (pegawai melihat 3 kandidat) |
| Presisi "cocok otomatis" | Dari yang diputuskan cocok tanpa dicek, berapa persen benar. Ini yang paling mahal jika salah |
| Persentase "perlu dicek" | Seberapa sering pegawai harus memilih dari kandidat. Terlalu tinggi berarti fitur tidak menghemat kerja |
| Recall dan presisi barang di luar daftar | Apakah nama yang tidak ada di daftar ditolak, dan nama yang ada tidak ikut ditolak |
| Akurasi item baru | Hasil pada item yang tidak ada di data latih |

Ambang skor (batas cocok, perlu dicek, tidak ditemukan) disetel di data latih, lalu dikunci sebelum menyentuh data uji.

### 4.2 Ekstraksi chat end-to-end

| Metrik | Arti |
| --- | --- |
| Akurasi per bidang | Nama alat, jumlah, tanggal mulai, tanggal selesai diukur terpisah |
| Draf tepat | Persentase chat yang seluruh bidangnya benar tanpa koreksi |
| Jumlah koreksi per chat | Rata-rata bidang yang harus diubah pegawai |
| Persentase fallback LLM | Seberapa sering LLM dipanggil di konfigurasi P+L |
| Persentase gagal | Chat yang menghasilkan kegagalan layanan atau jalur manual |

### 4.3 Operasional (dicatat, bukan penentu utama)

- Waktu respons per permintaan, termasuk saat LLM dipanggil (batas 10 detik dari backend).
- Ukuran dependensi dan image Docker per pendekatan, terutama jika embedding memakai PyTorch.
- Sisa kuota LLM gratis dan perilaku saat kuota habis.

## 5. Target kelayakan

Disepakati bersama sebelum eksperimen dimulai. Angka belum diisi karena belum ada dasarnya.

| Metrik | Target minimum | Disepakati oleh | Tanggal |
| --- | --- | --- | --- |
| Akurasi top-3 pencocokan nama | (isi tim) | | |
| Presisi "cocok otomatis" | (isi tim) | | |
| Draf tepat end-to-end | (isi tim) | | |
| Persentase "perlu dicek" maksimum | (isi tim) | | |
| Waktu respons maksimum | (isi tim) | | |

## 6. Urutan pengerjaan

1. Buat data uji dan data latih, lalu kunci data uji.
2. Jalankan F lalu A sebagai baseline. Catat hasil di tabel bagian 7.
3. Jalankan B dengan regresi logistik, lalu gradient boosting atau random forest bila hasilnya kurang.
4. Pilih pendekatan pencocokan nama terbaik, lalu uji ekstraksi end-to-end konfigurasi P dan P+L.
5. Jika waktu cukup, uji E (embedding) sebagai side quest dan bandingkan dengan pilihan terbaik.
6. Isi tabel perbandingan di README dan perbarui bagian keputusan di dokumen utama.

Setiap pendekatan dijalankan pada data uji yang sama, dengan fitur dan data pasangan latih dibuat sekali untuk semua pilihan B.

## 7. Tabel hasil (diisi saat eksperimen)

### 7.1 Pencocokan nama alat

| Pendekatan | Top-1 | Top-3 | Presisi cocok otomatis | % perlu dicek | Item baru | Barang di luar daftar | Waktu per nama | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F: fuzzy | | | | | | | | |
| A: TF-IDF + regresi logistik | | | | | | | | |
| B: regresi logistik | | | | | | | | |
| B: random forest | | | | | | | | |
| B: gradient boosting | | | | | | | | |
| E: embedding (side quest) | | | | | | | | |

### 7.2 Ekstraksi end-to-end

| Konfigurasi | Draf tepat | Nama alat | Jumlah | Tanggal | Koreksi per chat | % fallback LLM | % gagal | Waktu |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P: parser aturan | | | | | | | | |
| P+L: parser dan LLM | | | | | | | | |

## 8. Risiko dan hal yang perlu dijaga

- **Data berlabel sedikit.** Hasil bisa naik turun besar. Laporkan jumlah data uji di samping tiap angka dan hindari menarik kesimpulan dari selisih kecil.
- **Kebocoran data.** Contoh yang sama atau hampir sama di data latih dan uji membuat hasil terlalu bagus. Pisahkan sebelum menyetel apa pun.
- **Data sintetis tidak sama dengan chat asli.** Hasil pada data sintetis perlu diuji ulang pada chat anonim yang nyata bila memungkinkan.
- **Daftar alat belum final.** Jika daftar berubah, A perlu dilatih ulang dan semua angka diukur ulang.
- **Kuota LLM gratis.** Konfigurasi P+L bisa terhenti saat kuota habis. Catat perilaku jalur manualnya.
- **Angka kapasitas dan jumlah.** "Kap 4" bisa tertukar dengan jumlah 4. Sediakan contoh khusus untuk kasus ini.

## 9. Pemilik dan jadwal

| Pekerjaan | Pemilik | Perkiraan waktu |
| --- | --- | --- |
| Daftar alat dan master data | Full Stack | (isi pemilik) |
| Data berlabel dan set uji | AI Engineering, bantuan DS | (isi pemilik) |
| Eksperimen F, A, B | AI Engineering | (isi pemilik) |
| Eksperimen embedding (side quest) | AI Engineering | (isi pemilik) |
| Ekstraksi end-to-end | AI Engineering | (isi pemilik) |
| Kesepakatan target di bagian 5 | Tim dan mentor | (isi tim) |

## 10. Keputusan yang masih perlu diambil

- [ ] Target angka kelayakan (bagian 5).
- [ ] Sumber dan izin data chat untuk set uji.
- [ ] Jumlah data berlabel yang cukup untuk set uji.
- [ ] Apakah embedding tetap side quest atau naik prioritas setelah hasil baseline.
